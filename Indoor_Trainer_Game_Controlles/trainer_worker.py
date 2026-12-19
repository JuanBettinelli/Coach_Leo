#!/usr/bin/env python3
"""Non-interactive browser worker for one normal structured indoor workout."""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
import threading
from pathlib import Path

from activity_recording import WorkoutRecorder, require_fit_export
from device_config import configured_address, configured_addresses, configured_devices, load_device_config
from erg_workout_runner import WorkoutTimeline
from intervals_workout import WorkoutError, workout_from_event
from project_paths import DEVICE_CONFIG_PATH, RECORDINGS_DIR


def emit(kind: str, **payload) -> None:
    print("COACH_JSON " + json.dumps({"kind": kind, **payload}, ensure_ascii=False, default=str), flush=True)


def load_runtime_module():
    path = Path(__file__).with_name("9_MarioKart_Intervals_Workout.py")
    spec = importlib.util.spec_from_file_location("coach_normal_workout_runtime", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load workout runtime: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def listen_for_stop(stop_event: threading.Event) -> None:
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if message.get("command") == "stop":
            stop_event.set()
            emit("event", event="stopping")
            return


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser()
    result.add_argument("--plan", type=Path, required=True)
    result.add_argument("--date", required=True)
    result.add_argument("--event-id", required=True)
    result.add_argument("--workout-name", required=True)
    result.add_argument("--ftp", type=int, required=True)
    result.add_argument("--max-watts", type=int, default=600)
    result.add_argument("--devices", type=Path, default=DEVICE_CONFIG_PATH)
    result.add_argument("--recordings-dir", type=Path, default=RECORDINGS_DIR)
    result.add_argument("--wheel-circumference-mm", type=int, default=2105)
    return result


def main() -> int:
    args = parser().parse_args()
    stop_event = threading.Event()
    threading.Thread(target=listen_for_stop, args=(stop_event,), daemon=True).start()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        event = next((item for item in plan.get("events", []) if str(item.get("external_id") or item.get("id") or "") == args.event_id and str(item.get("date") or "") == args.date and str(item.get("name") or "") == args.workout_name), None)
        if event is None:
            raise WorkoutError(f"Workout {args.event_id!r} was not found in {args.plan.name}")
        normalized = dict(event)
        normalized.setdefault("start_date_local", f"{event.get('date', '')}T{event.get('start_time', '00:00')}:00")
        workout = workout_from_event(normalized)
        timeline = WorkoutTimeline(workout, args.ftp, args.max_watts)
        require_fit_export()
        config = load_device_config(args.devices)
        trainer_address = configured_address(config, "indoor_trainer")
        if not trainer_address:
            raise WorkoutError("No indoor trainer is configured")
        trainer_records = configured_devices(config, "indoor_trainer")
        trainer_name = str(trainer_records[0].get("name") or "") or None if trainer_records else None
        sensors = {
            "power_meter": configured_address(config, "power_meter"),
            "cadence_sensor": configured_address(config, "cadence_sensor"),
            "speed_sensor": configured_address(config, "speed_sensor"),
            "heart_rate_sensor": configured_address(config, "heart_rate_sensor"),
        }
        controllers = [("play", value) for value in configured_addresses(config, "zwift_play")]
        controllers.extend(("click", value) for value in configured_addresses(config, "zwift_click"))
        controllers.extend(("ride", value) for value in configured_addresses(config, "zwift_ride"))
        recorder = WorkoutRecorder(workout.name, workout.event_id, args.recordings_dir)
        runtime = load_runtime_module()
        emit("event", event="connecting", workout=workout.name, duration_seconds=timeline.duration_seconds)
        last_emit = 0.0

        def status(values):
            nonlocal last_emit
            elapsed = float(values.get("elapsed_seconds") or 0)
            if elapsed - last_emit >= 0.24 or not last_emit:
                emit("status", **values)
                last_emit = elapsed

        fit_path, ended_early = asyncio.run(runtime.run_trainer(
            timeline, trainer_address, sensors, controllers, recorder,
            args.wheel_circumference_mm / 1000.0, trainer_name,
            stop_event=stop_event, status_callback=status, keyboard_finish=False,
        ))
        emit("result", ok=True, ended_early=ended_early, fit_path=str(fit_path), raw_path=str(recorder.raw_path))
        return 0
    except Exception as exc:
        emit("result", ok=False, error=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
