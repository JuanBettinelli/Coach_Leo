from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any


class TrainerPortal:
    def __init__(self, root: Path):
        self.root = root
        self.module = root / "Indoor_Trainer_Game_Controlles"
        if str(self.module) not in sys.path:
            sys.path.insert(0, str(self.module))
        from device_config import ALL_DEVICE_ROLES, ROLE_LABELS, load_device_config
        from game_control_profiles import load_profiles
        self.load_devices = load_device_config
        self.load_control_profiles = load_profiles
        self.roles = ALL_DEVICE_ROLES
        self.labels = ROLE_LABELS
        self.last_scan: dict[str, dict[str, Any]] = {}
        self._program_index: dict[str, dict[str, Any]] = {}
        self._session_lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._reader_thread: threading.Thread | None = None
        self._session: dict[str, Any] = {"state": "idle", "status": {}, "samples": [], "profile": [], "result": None}
        self._controller_connections: dict[str, set[str]] = {"zwift_play": set(), "zwift_click": set(), "zwift_ride": set()}
        self._controller_event: dict[str, Any] | None = None
        self._controller_event_id = 0

    @staticmethod
    def _resolve_local_path(value: str, repository_root: Path) -> Path:
        path = Path(os.path.expandvars(value)).expanduser()
        return path if path.is_absolute() else repository_root / path

    def launch_mario_kart(self) -> dict[str, Any]:
        config_path = self.module / "game_launcher_config.json"
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not read {config_path.name}") from exc
        game = config.get("mario_kart") if isinstance(config, dict) else None
        if not isinstance(game, dict):
            raise ValueError("Mario Kart is not configured")
        rom = self._resolve_local_path(str(game.get("rom_path") or ""), self.root)
        application = str(game.get("application") or "Dolphin").strip()
        if not rom.is_file():
            raise ValueError(f"Mario Kart ROM not found: {rom}")
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-a", application, str(rom)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen([str(game.get("executable") or "dolphin-emu"), str(rom)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "message": f"Opening Mario Kart in {application}"}

    def state(self) -> dict[str, Any]:
        config = self.load_devices()
        devices = []
        seen = set()
        for role in self.roles:
            value = config["devices"].get(role)
            records = value if isinstance(value, list) else [value] if isinstance(value, dict) else []
            for record in records:
                key = (record.get("address"), role)
                if key in seen:
                    continue
                seen.add(key)
                scan = self.last_scan.get(str(record.get("address")), {})
                devices.append({**record, "role": role, "role_label": self.labels[role], "available": bool(scan), "rssi": scan.get("rssi"), "battery": scan.get("battery")})
        return {"devices": devices, "roles": [{"id": r, "label": self.labels[r]} for r in self.roles], "control_profiles": self.load_control_profiles(), "programs": self.programs()}

    def programs(self) -> list[dict[str, Any]]:
        from intervals_workout import WorkoutError, workout_from_event
        result = []
        index: dict[str, dict[str, Any]] = {}
        for path in sorted((self.root / "plans").glob("*.json")):
            try:
                payload=json.loads(path.read_text(encoding="utf-8"))
            except Exception: continue
            events = [event for event in payload.get("events", []) if isinstance(event, dict) and str(event.get("type") or "").lower() == "ride"]
            for event in events:
                normalized = dict(event)
                normalized.setdefault("start_date_local", f"{event.get('date', '')}T{event.get('start_time', '00:00')}:00")
                try:
                    workout = workout_from_event(normalized)
                except WorkoutError:
                    continue
                date = str(event.get("date") or workout.start_date_local[:10] or "")
                key = hashlib.sha1(f"{path}:{workout.event_id}:{date}:{workout.name}".encode()).hexdigest()[:16]
                program_id = f"workout-{key}"
                record = {"id": program_id, "name": workout.name, "kind": "structured", "date": date, "source": path.name}
                result.append(record)
                index[program_id] = {"path": path, "event_id": workout.event_id, "date": date, "workout": workout}
        self._program_index = index
        result.sort(key=lambda item: (item.get("date") or "", item.get("name") or ""), reverse=True)
        recommended = self._recommended_program_id(result, dt.datetime.now().astimezone().date())
        for program in result:
            program["recommended"] = program["id"] == recommended
        return result

    @staticmethod
    def _recommended_program_id(programs: list[dict[str, Any]], today: dt.date) -> str | None:
        dated = []
        for program in programs:
            try:
                date_value = dt.date.fromisoformat(str(program.get("date") or ""))
            except ValueError:
                continue
            dated.append((date_value, str(program.get("id") or "")))
        same_day = [item for item in dated if item[0] == today]
        if same_day:
            return same_day[0][1]
        upcoming = [item for item in dated if item[0] > today]
        if upcoming:
            return min(upcoming, key=lambda item: item[0])[1]
        previous = [item for item in dated if item[0] < today]
        if previous:
            return max(previous, key=lambda item: item[0])[1]
        return str(programs[0].get("id") or "") if programs else None

    def _profile(self, descriptor: dict[str, Any], ftp: int) -> list[dict[str, Any]]:
        from erg_workout_runner import WorkoutTimeline, step_power
        timeline = WorkoutTimeline(descriptor["workout"], ftp)
        points = []
        elapsed = 0
        for index, step in enumerate(timeline.workout.steps):
            start = step_power(step, ftp, 0)
            end = step_power(step, ftp, 1)
            points.append({"time": elapsed, "power": start, "cadence_min": step.cadence_min, "cadence_max": step.cadence_max, "step": index, "name": step.name})
            elapsed += step.duration_seconds
            points.append({"time": elapsed, "power": end, "cadence_min": step.cadence_min, "cadence_max": step.cadence_max, "step": index, "name": step.name})
        return points

    def workout_preview(self, program_id: str, ftp: int) -> dict[str, Any]:
        from erg_workout_runner import WorkoutTimeline, step_power
        self.programs()
        descriptor = self._program_index.get(program_id)
        if descriptor is None:
            raise ValueError("Select a saved structured cycling workout")
        timeline = WorkoutTimeline(descriptor["workout"], ftp)
        controlled_seconds = 0
        weighted_power = 0.0
        weighted_fourth_power = 0.0
        maximum = 0
        cadence_steps = 0
        for step in timeline.workout.steps:
            start = step_power(step, ftp, 0)
            end = step_power(step, ftp, 1)
            if start is not None and end is not None:
                average = (start + end) / 2
                controlled_seconds += step.duration_seconds
                weighted_power += average * step.duration_seconds
                weighted_fourth_power += ((start ** 4 + end ** 4) / 2) * step.duration_seconds
                maximum = max(maximum, start, end)
            if step.cadence_min is not None:
                cadence_steps += 1
        average_power = round(weighted_power / controlled_seconds) if controlled_seconds else None
        intensity = (weighted_fourth_power / controlled_seconds) ** 0.25 / ftp if controlled_seconds else None
        if intensity is None:
            effort = "Unstructured"
        elif intensity < 0.60:
            effort = "Recovery"
        elif intensity < 0.76:
            effort = "Endurance"
        elif intensity < 0.91:
            effort = "Tempo"
        elif intensity < 1.06:
            effort = "Threshold"
        else:
            effort = "High intensity"
        return {
            "id": program_id,
            "name": timeline.workout.name,
            "date": descriptor["date"],
            "ftp": ftp,
            "duration_seconds": timeline.duration_seconds,
            "step_count": len(timeline.workout.steps),
            "cadence_step_count": cadence_steps,
            "average_target_power": average_power,
            "maximum_target_power": maximum or None,
            "intensity_percent": round(intensity * 100) if intensity is not None else None,
            "effort": effort,
            "profile": self._profile(descriptor, ftp),
        }

    def start_workout(self, program_id: str, ftp: int) -> dict[str, Any]:
        self.programs()
        descriptor = self._program_index.get(program_id)
        if descriptor is None:
            raise ValueError("Select a saved structured cycling workout")
        if not 50 <= ftp <= 600:
            raise ValueError("FTP must be between 50 and 600 W")
        monitor_process: subprocess.Popen[str] | None = None
        monitor_reader: threading.Thread | None = None
        with self._session_lock:
            if self._process is not None and self._process.poll() is None:
                if self._session.get("mode") != "monitor":
                    raise RuntimeError("An indoor workout is already running")
                if self._process.stdin is None:
                    raise RuntimeError("The Bluetooth check could not be stopped safely")
                self._process.stdin.write(json.dumps({"command": "stop"}) + "\n")
                self._process.stdin.flush()
                self._session["state"] = "handover"
                monitor_process = self._process
                monitor_reader = self._reader_thread
        if monitor_process is not None:
            try:
                monitor_process.wait(timeout=20)
                if monitor_reader is not None:
                    monitor_reader.join(timeout=2)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Bluetooth devices did not disconnect in time; please try again") from exc
        with self._session_lock:
            if self._process is not None and self._process.poll() is None:
                raise RuntimeError("An indoor workout is already running")
            command = [sys.executable, str(self.module / "trainer_worker.py"), "--plan", str(descriptor["path"]), "--date", descriptor["date"] or "today", "--event-id", descriptor["event_id"], "--workout-name", descriptor["workout"].name, "--ftp", str(ftp)]
            self._session = {"state": "starting", "mode": "workout", "program_id": program_id, "name": descriptor["workout"].name, "ftp": ftp, "status": {}, "samples": [], "profile": self._profile(descriptor, ftp), "result": None, "started_at": time.time()}
            self._controller_connections = {"zwift_play": set(), "zwift_click": set(), "zwift_ride": set()}
            self._controller_event = None
            self._process = subprocess.Popen(command, cwd=self.module, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            self._reader_thread = threading.Thread(target=self._read_worker, args=(self._process,), daemon=True)
            self._reader_thread.start()
        return self.session_state()

    def start_monitor(self) -> dict[str, Any]:
        with self._session_lock:
            if self._process is not None and self._process.poll() is None:
                raise RuntimeError("A Bluetooth check or workout is already running")
            command = [sys.executable, str(self.module / "trainer_monitor_worker.py")]
            self._session = {"state": "starting", "mode": "monitor", "name": "Bluetooth device check", "status": {}, "samples": [], "profile": [], "result": None, "started_at": time.time()}
            self._controller_connections = {"zwift_play": set(), "zwift_click": set(), "zwift_ride": set()}
            self._controller_event = None
            self._process = subprocess.Popen(command, cwd=self.module, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            self._reader_thread = threading.Thread(target=self._read_worker, args=(self._process,), daemon=True)
            self._reader_thread.start()
        return self.session_state()

    def _read_worker(self, process: subprocess.Popen[str]) -> None:
        assert process.stdout is not None
        log: list[str] = []
        for line in process.stdout:
            line = line.rstrip()
            if line.startswith("CONTROLLER_JSON "):
                try:
                    controller_input = json.loads(line[len("CONTROLLER_JSON "):])
                except json.JSONDecodeError:
                    continue
                side = str(controller_input.get("side") or "")
                button = str(controller_input.get("button") or "")
                controller = {"left": "zwift_play_left", "right": "zwift_play_right", "click": "zwift_click", "ride": "zwift_ride"}.get(side)
                if controller and button:
                    with self._session_lock:
                        self._controller_event_id += 1
                        self._controller_event = {"id": self._controller_event_id, "controller": controller, "button": button}
                continue
            if not line.startswith("COACH_JSON "):
                log.append(line)
                log = log[-80:]
                match = re.search(r"\[(Zwift (?:Play|Click|Ride)) ([^\]]+)\].*\b(Ready|Disconnected)\.", line)
                if match:
                    role = {"Zwift Click": "zwift_click", "Zwift Ride": "zwift_ride"}.get(match.group(1), "zwift_play")
                    with self._session_lock:
                        if match.group(3) == "Ready":
                            self._controller_connections[role].add(match.group(2))
                        else:
                            self._controller_connections[role].discard(match.group(2))
                continue
            try:
                message = json.loads(line[len("COACH_JSON "):])
            except json.JSONDecodeError:
                continue
            with self._session_lock:
                if message.get("kind") == "status":
                    self._session["state"] = "completed" if message.get("workout_completed") else "running"
                    self._session["status"] = {key: value for key, value in message.items() if key != "kind"}
                    connections = self._session["status"].setdefault("connections", {})
                    connections["zwift_play"] = bool(self._controller_connections["zwift_play"])
                    connections["zwift_click"] = bool(self._controller_connections["zwift_click"])
                    connections["zwift_ride"] = bool(self._controller_connections["zwift_ride"])
                    if self._controller_event is not None:
                        self._session["status"]["controller_event"] = dict(self._controller_event)
                    sample = {key: message.get(key) for key in ("elapsed_seconds", "power", "cadence", "heart_rate", "target_power")}
                    self._session["samples"].append(sample)
                    self._session["samples"] = self._session["samples"][-7200:]
                elif message.get("kind") == "event":
                    self._session["state"] = message.get("event") or self._session["state"]
                elif message.get("kind") == "result":
                    self._session["state"] = "finished" if message.get("ok") else "error"
                    self._session["result"] = message
        return_code = process.wait()
        with self._session_lock:
            self._session["log"] = log
            if self._session.get("result") is None:
                self._session["state"] = "error"
                detail = next((line for line in reversed(log) if line.strip()), "")
                error = f"Workout process ended with code {return_code}"
                if detail:
                    error += f": {detail}"
                self._session["result"] = {"ok": False, "error": error}

    def stop_workout(self) -> dict[str, Any]:
        with self._session_lock:
            if self._process is None or self._process.poll() is not None:
                raise RuntimeError("No indoor workout is running")
            assert self._process.stdin is not None
            self._process.stdin.write(json.dumps({"command": "stop"}) + "\n")
            self._process.stdin.flush()
            self._session["state"] = "stopping"
        return self.session_state()

    def session_state(self) -> dict[str, Any]:
        with self._session_lock:
            return json.loads(json.dumps(self._session, default=str))

    def shutdown(self) -> None:
        """Ask an active workout to finish safely before the dashboard exits."""
        with self._session_lock:
            process = self._process
            if process is None or process.poll() is not None or process.stdin is None:
                return
            try:
                process.stdin.write(json.dumps({"command": "stop"}) + "\n")
                process.stdin.flush()
            except (BrokenPipeError, OSError):
                return
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.terminate()

    def scan(self, seconds: float = 6.0) -> list[dict[str, Any]]:
        setup_path = self.module / "0_Setup_Devices.py"
        spec = importlib.util.spec_from_file_location("coach_trainer_setup", setup_path)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        found = asyncio.run(module.scan_devices(seconds))
        rows=[]
        for item in found:
            row={**item.as_config_record(),"rssi":item.rssi,"suggested_roles":sorted(module.suggested_roles(item))}
            self.last_scan[item.address]=row
            rows.append(row)
        return rows

    def save_device(self, payload: dict[str, Any]) -> None:
        from device_config import DEFAULT_CONFIG_PATH
        setup_path=self.module / "0_Setup_Devices.py"
        spec=importlib.util.spec_from_file_location("coach_trainer_setup_save",setup_path); module=importlib.util.module_from_spec(spec); assert spec and spec.loader; sys.modules[spec.name]=module; spec.loader.exec_module(module)
        config=self.load_devices(); address=str(payload.get("address") or ""); roles=set(payload.get("roles") or [])
        source=self.last_scan.get(address) or payload
        device=module.ScannedDevice(
            str(source.get("name") or "Unknown device"),
            address,
            tuple(source.get("service_uuids") or ()),
            source.get("rssi"),
            source.get("zwift_device_id"),
        )
        module.assign_device(config,device,roles); config["updated_at"]=__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(); module.atomic_write(DEFAULT_CONFIG_PATH,config)

    def remove_device(self, address: str) -> None:
        from device_config import DEFAULT_CONFIG_PATH
        setup_path=self.module / "0_Setup_Devices.py"; spec=importlib.util.spec_from_file_location("coach_trainer_setup_remove",setup_path); module=importlib.util.module_from_spec(spec); assert spec and spec.loader; sys.modules[spec.name]=module; spec.loader.exec_module(module)
        config=self.load_devices(); module.remove_address(config,address); module.atomic_write(DEFAULT_CONFIG_PATH,config)

    def save_control_profiles(self, payload: dict[str, Any]) -> None:
        from game_control_profiles import save_profiles
        save_profiles(payload)

