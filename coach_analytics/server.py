from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .engine import activity_detail, build_dataset, ensure_runtime_layout, load_planned_events, load_season_plan, write_cache
from .trainer_portal import TrainerPortal


def intervals_credentials_available() -> bool:
    if os.environ.get("INTERVALS_ICU_API_KEY"):
        return True
    security = shutil.which("security")
    if sys.platform != "darwin" or not security:
        return False
    result = subprocess.run(
        [security, "find-generic-password", "-s", "codex.intervals.icu", "-a", "api-key", "-w"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0 and bool(result.stdout.strip())


class CoachServer(ThreadingHTTPServer):
    def __init__(self, address, handler, root: Path, auto_sync: bool = True):
        super().__init__(address, handler)
        self.root = root
        ensure_runtime_layout(root)
        self.static = Path(__file__).parent / "static"
        self.token = secrets.token_urlsafe(24)
        self.sync_lock = threading.Lock()
        self.sync_state = {"running": False, "ok": None, "output": "", "error": ""}
        self.dataset = build_dataset(root)
        self.trainer = TrainerPortal(root)
        if auto_sync and intervals_credentials_available():
            self.start_sync()
        elif auto_sync:
            self.sync_state = {
                "running": False,
                "ok": None,
                "skipped": True,
                "output": "",
                "error": "Intervals.icu is not configured yet. Coach Leo is running with local data only.",
            }

    def rebuild(self):
        write_cache(self.root)
        self.dataset = build_dataset(self.root)

    def start_sync(self) -> bool:
        """Start one background sync, returning False when one is already active."""
        if self.sync_state["running"]:
            return False
        if not intervals_credentials_available():
            self.sync_state = {
                "running": False,
                "ok": None,
                "skipped": True,
                "output": "",
                "error": "Intervals.icu is not configured. Run intervals_icu_tool/intervals_icu.py setup-key first.",
            }
            return False
        self.sync_state = {"running": True, "ok": None, "output": "", "error": ""}
        threading.Thread(target=self.run_sync, daemon=True, name="coach-leo-sync").start()
        return True

    def run_sync(self):
        with self.sync_lock:
            upload_command = [sys.executable, str(self.root / "Indoor_Trainer_Game_Controlles" / "pending_activity_uploads.py"), "--confirm"]
            sync_command = [sys.executable, str(self.root / "intervals_icu_tool" / "intervals_icu.py"), "sync", "--confirm"]
            try:
                upload = subprocess.run(upload_command, cwd=self.root, text=True, capture_output=True, timeout=600)
                if upload.returncode == 0:
                    sync = subprocess.run(sync_command, cwd=self.root, text=True, capture_output=True, timeout=1800)
                else:
                    sync = None
                local_ok = upload.returncode == 0 and sync is not None and sync.returncode == 0
                ok = local_ok
                if local_ok:
                    self.rebuild()
                output = "Local activity uploads\n" + upload.stdout
                error = upload.stderr
                if sync is not None:
                    output += "\nIntervals.icu download sync\n" + sync.stdout
                    error += sync.stderr
                self.sync_state = {"running": False, "ok": ok, "output": output[-16000:], "error": error[-8000:]}
            except Exception as exc:
                self.sync_state = {"running": False, "ok": False, "output": "", "error": str(exc)}


class Handler(SimpleHTTPRequestHandler):
    server: CoachServer

    def end_headers(self):
        # The local UI changes together with the Python backend. Avoid serving
        # an older app.js or stylesheet after Coach Leo has been updated.
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):
        if not self.path.startswith("/api/status"):
            super().log_message(fmt, *args)

    def json_response(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def html_response(self, body: str, status=HTTPStatus.OK):
        content = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/data":
            self.server.dataset["planned_events"] = load_planned_events(self.server.root)
            self.server.dataset["season_plan"] = load_season_plan(self.server.root)
            return self.json_response({**self.server.dataset, "csrf": self.server.token})
        if parsed.path == "/api/status":
            return self.json_response(self.server.sync_state)
        if parsed.path == "/api/activity":
            activity_id = parse_qs(parsed.query).get("id", [""])[0]
            activity = next((item for item in self.server.dataset["activities"] if item["id"] == activity_id), None)
            return self.json_response(activity_detail(activity), HTTPStatus.OK) if activity else self.json_response({"error": "Activity not found"}, HTTPStatus.NOT_FOUND)
        if parsed.path == "/api/trainer":
            return self.json_response(self.server.trainer.state())
        if parsed.path == "/api/trainer/session":
            return self.json_response(self.server.trainer.session_state())
        if parsed.path == "/api/trainer/preview":
            query = parse_qs(parsed.query)
            try:
                return self.json_response(self.server.trainer.workout_preview(query.get("program_id", [""])[0], int(query.get("ftp", ["0"])[0])))
            except (ValueError, RuntimeError) as exc:
                return self.json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        if parsed.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        if self.path not in {"/api/sync","/api/quit","/api/trainer/scan","/api/trainer/device","/api/trainer/control-profiles","/api/trainer/start","/api/trainer/stop","/api/trainer/monitor","/api/trainer/mario-kart"}:
            return self.json_response({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        if self.headers.get("X-Coach-Token") != self.server.token:
            return self.json_response({"error": "Invalid local session token"}, HTTPStatus.FORBIDDEN)
        length=int(self.headers.get("Content-Length") or 0); payload=json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/quit":
            self.json_response({"ok": True, "message": "Coach Leo is stopping"}, HTTPStatus.ACCEPTED)
            def stop_server():
                time.sleep(0.2)
                self.server.shutdown()
            threading.Thread(target=stop_server, daemon=True).start()
            return
        if self.path == "/api/trainer/scan":
            try:return self.json_response({"devices":self.server.trainer.scan()})
            except Exception as exc:return self.json_response({"error":str(exc)},HTTPStatus.INTERNAL_SERVER_ERROR)
        if self.path == "/api/trainer/mario-kart":
            try:return self.json_response(self.server.trainer.launch_mario_kart(), HTTPStatus.ACCEPTED)
            except (ValueError, RuntimeError, OSError) as exc:return self.json_response({"error":str(exc)},HTTPStatus.BAD_REQUEST)
        if self.path == "/api/trainer/device":
            self.server.trainer.remove_device(str(payload.get("address"))) if payload.get("action")=="delete" else self.server.trainer.save_device(payload)
            return self.json_response(self.server.trainer.state())
        if self.path == "/api/trainer/control-profiles":
            try:
                self.server.trainer.save_control_profiles(payload)
                return self.json_response(self.server.trainer.state())
            except (ValueError, TypeError) as exc:
                return self.json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        if self.path == "/api/trainer/start":
            try:
                return self.json_response(self.server.trainer.start_workout(str(payload.get("program_id") or ""), int(payload.get("ftp") or 0)), HTTPStatus.ACCEPTED)
            except (ValueError, RuntimeError) as exc:
                return self.json_response({"error": str(exc)}, HTTPStatus.CONFLICT)
        if self.path == "/api/trainer/monitor":
            try:
                return self.json_response(self.server.trainer.start_monitor(), HTTPStatus.ACCEPTED)
            except RuntimeError as exc:
                return self.json_response({"error": str(exc)}, HTTPStatus.CONFLICT)
        if self.path == "/api/trainer/stop":
            try:
                return self.json_response(self.server.trainer.stop_workout(), HTTPStatus.ACCEPTED)
            except RuntimeError as exc:
                return self.json_response({"error": str(exc)}, HTTPStatus.CONFLICT)
        if not self.server.start_sync():
            return self.json_response(self.server.sync_state, HTTPStatus.CONFLICT)
        return self.json_response({"running": True}, HTTPStatus.ACCEPTED)

    def translate_path(self, path):
        parsed = urlparse(path).path.lstrip("/") or "index.html"
        return str(self.server.static / parsed)


def serve(root: Path, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True):
    server = CoachServer((host, port), Handler, root)
    url = f"http://{host}:{port}"
    print(f"Coach Leo Analytics: {url}")
    print("Press Ctrl+C to stop. Data is served only on this computer.")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.trainer.shutdown()
        server.server_close()
