#!/usr/bin/env python3
"""Connect configured indoor-cycling devices without controlling or recording a workout."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time

from bleak import BleakClient
from pycycling.fitness_machine_service import FitnessMachineService

from bluetooth_connection import resolve_ble_device
from device_config import configured_address, configured_addresses, configured_devices, load_device_config
from project_paths import DEVICE_CONFIG_PATH
from workout_sensors import WorkoutSensorHub
from zwift_play_to_keyboard import ZwiftHapticHub, run_zwift_play_mapper_forever


def emit(kind: str, **payload) -> None:
    print("COACH_JSON " + json.dumps({"kind": kind, **payload}, ensure_ascii=False, default=str), flush=True)


def listen(stop_event: threading.Event) -> None:
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if message.get("command") == "stop":
            stop_event.set()
            emit("event", event="stopping")
            return


async def monitor(stop_event: threading.Event) -> None:
    config = load_device_config(DEVICE_CONFIG_PATH)
    trainer_address = configured_address(config, "indoor_trainer")
    if not trainer_address:
        raise RuntimeError("No indoor trainer is configured")
    records = configured_devices(config, "indoor_trainer")
    trainer_name = (str(records[0].get("name") or "") or None) if records else None
    device = await resolve_ble_device(trainer_address, trainer_name, attempts=3, scan_timeout=6.0)
    async with BleakClient(device) as client:
        trainer = FitnessMachineService(client)
        hub = WorkoutSensorHub()
        hub.connections["indoor_trainer"] = True
        trainer.set_indoor_bike_data_handler(hub.update_trainer)
        await trainer.enable_indoor_bike_data_notify()
        hub.start(
            power_meter=configured_address(config, "power_meter"),
            cadence_sensor=configured_address(config, "cadence_sensor"),
            speed_sensor=configured_address(config, "speed_sensor"),
            heart_rate_sensor=configured_address(config, "heart_rate_sensor"),
        )
        haptic_hub = ZwiftHapticHub()
        controllers = [("play", value) for value in configured_addresses(config, "zwift_play")]
        controllers.extend(("click", value) for value in configured_addresses(config, "zwift_click"))
        controllers.extend(("ride", value) for value in configured_addresses(config, "zwift_ride"))
        tasks = [asyncio.create_task(run_zwift_play_mapper_forever(target_address=address, max_controllers=1, controller_type=kind, rescan_interval_seconds=5.0, haptic_hub=haptic_hub)) for kind, address in controllers]
        emit("event", event="monitoring")
        try:
            while not stop_event.is_set():
                snapshot = hub.snapshot()
                emit("status", elapsed_seconds=0, target_power=None, step_name="Bluetooth device check", step_remaining_seconds=0, next_step_name=None, **snapshot)
                await asyncio.sleep(0.5)
        finally:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await hub.stop()
            try:
                await trainer.disable_indoor_bike_data_notify()
            except Exception:
                pass


def main() -> int:
    stop_event = threading.Event()
    threading.Thread(target=listen, args=(stop_event,), daemon=True).start()
    try:
        emit("event", event="connecting", workout="Bluetooth device check")
        asyncio.run(monitor(stop_event))
        emit("result", ok=True, monitor=True)
        return 0
    except Exception as exc:
        emit("result", ok=False, error=str(exc), monitor=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
