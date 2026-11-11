#!/usr/bin/env python3
"""Preview or upload locally recorded FIT activities not yet confirmed remotely."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from intervals_workout import api_request, upload_activity_file, uploaded_activity_id
from project_paths import RECORDINGS_DIR


LOCAL_TIMEZONE = ZoneInfo("Europe/Berlin")
STATE_FILE = RECORDINGS_DIR / "upload_queue.json"


def atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_state(path: Path, today: dt.date) -> dict[str, Any]:
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if state.get("auto_upload_since"):
                return state
        except (OSError, json.JSONDecodeError):
            pass
    state = {
        "version": 1,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "auto_upload_since": (today - dt.timedelta(days=2)).isoformat(),
    }
    atomic_json(path, state)
    return state


def receipt_path(fit_path: Path) -> Path:
    return fit_path.with_suffix(".upload.json")


def recording_date(path: Path) -> dt.date | None:
    try:
        return dt.date.fromisoformat(path.parent.name)
    except ValueError:
        return None


def pending_fits(root: Path, since: dt.date) -> list[Path]:
    return [
        path for path in sorted(root.glob("????-??-??/*.fit"))
        if recording_date(path) is not None and recording_date(path) >= since and not receipt_path(path).exists()
    ]


def recording_metadata(fit_path: Path) -> dict[str, str]:
    raw_path = fit_path.with_suffix(".raw.jsonl")
    if raw_path.exists():
        try:
            first = json.loads(raw_path.open(encoding="utf-8").readline())
            data = first.get("data") if isinstance(first, dict) else {}
            if isinstance(data, dict):
                return {"name": str(data.get("workout_name") or fit_path.stem), "event_id": str(data.get("event_id") or "")}
        except (OSError, json.JSONDecodeError):
            pass
    return {"name": fit_path.stem.replace("_", " "), "event_id": ""}


def upload_pending(
    root: Path = RECORDINGS_DIR,
    *,
    confirmed: bool,
    today: dt.date | None = None,
    upload: Callable[..., Any] = upload_activity_file,
    verify: Callable[[str], Any] = api_request,
) -> dict[str, Any]:
    today = today or dt.datetime.now(LOCAL_TIMEZONE).date()
    state = load_state(root / STATE_FILE.name, today)
    since = dt.date.fromisoformat(state["auto_upload_since"])
    candidates = pending_fits(root, since)
    print(f"Local FIT upload queue: {len(candidates)} pending (automatic uploads since {since})")
    for path in candidates:
        print(f"  {path.relative_to(root)}")
    if not confirmed:
        print("Preview only. Use --confirm to upload these activities.")
        return {"pending": [str(path) for path in candidates], "uploaded": []}
    uploaded = []
    for fit_path in candidates:
        metadata = recording_metadata(fit_path)
        result = upload(
            fit_path,
            name=metadata["name"],
            description=f"Recorded locally by Coach Leo. Planned workout ID: {metadata['event_id'] or 'not available'}.",
            external_id=fit_path.stem,
        )
        activity_id = uploaded_activity_id(result)
        if not activity_id:
            raise RuntimeError(f"Intervals.icu did not return an activity ID for {fit_path.name}")
        remote = verify(f"/activity/{activity_id}")
        if not isinstance(remote, dict) or str(remote.get("id") or "") != activity_id:
            raise RuntimeError(f"Intervals.icu activity {activity_id} could not be verified")
        receipt = {
            "uploaded_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "activity_id": activity_id,
            "external_id": fit_path.stem,
            "fit_file": fit_path.name,
            "workout_name": metadata["name"],
            "planned_event_id": metadata["event_id"],
            "verified": True,
            "response": result,
        }
        atomic_json(receipt_path(fit_path), receipt)
        uploaded.append(receipt)
        print(f"Uploaded and verified: {fit_path.name} -> {activity_id}")
    return {"pending": [str(path) for path in candidates], "uploaded": uploaded}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recordings", type=Path, default=RECORDINGS_DIR)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    try:
        upload_pending(args.recordings, confirmed=args.confirm)
        return 0
    except Exception as exc:
        print(f"Upload queue failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
