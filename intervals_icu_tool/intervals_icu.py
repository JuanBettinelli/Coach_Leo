#!/usr/bin/env python3
"""Safely manage planned workouts in an Intervals.icu calendar."""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import getpass
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


API_BASE = "https://intervals.icu/api/v1"
KEYCHAIN_SERVICE = "codex.intervals.icu"
KEYCHAIN_ACCOUNT = "api-key"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DOWNLOAD_DIR = PROJECT_ROOT / "3_Intervals_Download"
DEFAULT_STRAVA_ARCHIVE_ROOT = PROJECT_ROOT / "1_Strava_Bulk_Download"
DEFAULT_GARMIN_ARCHIVE = PROJECT_ROOT / "2_Garmin_Bulk_Download"
DEFAULT_SYNC_LOOKBACK_DAYS = 14
DEFAULT_CATALOG_DIR = PROJECT_ROOT / "workout_catalog"
DOCSWIM_CATALOG_URL = "https://docswim.de/trainingsplaene/"
LOCAL_TIMEZONE = ZoneInfo("Europe/Berlin")
ALLOWED_TYPES = {
    "Ride",
    "Run",
    "Swim",
    "WeightTraining",
    "Yoga",
    "Walk",
    "Hike",
    "Other",
}
ZONE_STEP_RE = re.compile(
    r"^\s*-\s+.*?(?:\d+(?:\.\d+)?(?:\s*(?:meters?|mtr)|km|mi|h|m|s)\b|\d+['\"])", re.I
)


class ToolError(RuntimeError):
    pass


class NoOriginalActivityFile(ToolError):
    """Intervals.icu has activity metadata, but no downloadable source file."""

    pass


def default_strava_archive(root: Path = DEFAULT_STRAVA_ARCHIVE_ROOT) -> Path:
    """Locate a Strava export without depending on its account-specific folder name."""
    if (root / "activities.csv").is_file():
        return root
    matches = sorted(root.rglob("activities.csv")) if root.is_dir() else []
    return matches[0].parent if matches else root


def archive_has_files(path: Path) -> bool:
    try:
        return path.is_dir() and next(path.iterdir(), None) is not None
    except OSError:
        return False


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ToolError(f"Plan file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ToolError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ToolError("The plan root must be a JSON object")
    return data


def slug(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:48] or "workout"


def stable_external_id(event: dict[str, Any]) -> str:
    if event.get("external_id"):
        return str(event["external_id"])
    seed = "|".join(
        [str(event.get("date", "")), str(event.get("type", "")), str(event.get("name", ""))]
    )
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]
    return f"codex-sport-{event['date']}-{slug(str(event['type']))}-{digest}"


def parse_local_start(event: dict[str, Any]) -> str:
    raw_date = str(event.get("date", ""))
    try:
        date_value = dt.date.fromisoformat(raw_date)
    except ValueError as exc:
        raise ToolError(f"Invalid date {raw_date!r}; expected YYYY-MM-DD") from exc

    raw_time = str(event.get("start_time", "00:00"))
    try:
        time_value = dt.time.fromisoformat(raw_time)
    except ValueError as exc:
        raise ToolError(f"Invalid start_time {raw_time!r}; expected HH:MM") from exc
    return dt.datetime.combine(date_value, time_value).isoformat(timespec="seconds")


def validate_description(description: str) -> list[str]:
    warnings: list[str] = []
    step_lines = [line for line in description.splitlines() if line.lstrip().startswith("-")]
    if not step_lines:
        warnings.append("description contains no structured workout steps")
    for line in step_lines:
        if not ZONE_STEP_RE.search(line):
            warnings.append(f"step may not contain a valid duration: {line.strip()}")
    return warnings


def normalize_event(event: dict[str, Any], index: int) -> tuple[dict[str, Any], list[str]]:
    missing = [key for key in ("date", "type", "name", "description") if not event.get(key)]
    if missing:
        raise ToolError(f"Event {index}: missing required fields: {', '.join(missing)}")
    workout_type = str(event["type"])
    if workout_type not in ALLOWED_TYPES:
        raise ToolError(
            f"Event {index}: unsupported type {workout_type!r}. "
            f"Allowed: {', '.join(sorted(ALLOWED_TYPES))}"
        )
    description = str(event["description"]).strip()
    payload = {
        "category": "WORKOUT",
        "start_date_local": parse_local_start(event),
        "type": workout_type,
        "name": str(event["name"]).strip(),
        "description": description,
        "external_id": stable_external_id(event),
    }
    if event.get("color"):
        payload["color"] = str(event["color"])
    return payload, validate_description(description)


def normalize_plan(plan: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    events = plan.get("events")
    if not isinstance(events, list) or not events:
        raise ToolError("Plan must contain a non-empty 'events' array")
    normalized: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for index, raw in enumerate(events, start=1):
        if not isinstance(raw, dict):
            raise ToolError(f"Event {index} must be a JSON object")
        event, event_warnings = normalize_event(raw, index)
        external_id = event["external_id"]
        if external_id in seen:
            raise ToolError(f"Duplicate external_id in plan: {external_id}")
        seen.add(external_id)
        normalized.append(event)
        warnings.extend(f"Event {index}: {warning}" for warning in event_warnings)
    normalized.sort(key=lambda item: item["start_date_local"])
    return normalized, warnings


def print_preview(events: list[dict[str, Any]], warnings: list[str]) -> None:
    print(f"Planned Intervals.icu changes: {len(events)} workout(s)\n")
    for event in events:
        print(f"{event['start_date_local']}  {event['type']:<14} {event['name']}")
        print(f"  external_id: {event['external_id']}")
        for line in event["description"].splitlines():
            if line.lstrip().startswith("-"):
                print(f"  {line.strip()}")
    if warnings:
        print("\nWarnings:")
        for warning in warnings:
            print(f"- {warning}")


def keychain_get() -> str | None:
    if sys.platform != "darwin":
        return None
    result = subprocess.run(
        [
            "security",
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def get_api_key() -> str:
    key = os.environ.get("INTERVALS_ICU_API_KEY") or keychain_get()
    if not key:
        raise ToolError(
            "No API key found. Run 'setup-key' or set INTERVALS_ICU_API_KEY."
        )
    return key


def setup_key() -> None:
    if sys.platform != "darwin":
        raise ToolError("setup-key currently supports macOS Keychain; use INTERVALS_ICU_API_KEY")
    key = getpass.getpass("Intervals.icu API key (input hidden): ").strip()
    if not key:
        raise ToolError("No API key entered")
    subprocess.run(
        [
            "security",
            "add-generic-password",
            "-U",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
            key,
        ],
        check=True,
    )
    print("API key saved in macOS Keychain.")


def api_request(method: str, path: str, body: Any | None = None) -> Any:
    raw, _headers = api_request_raw(method, path, body)
    return json.loads(raw) if raw else None


def api_request_raw(
    method: str, path: str, body: Any | None = None
) -> tuple[bytes, dict[str, str]]:
    key = get_api_key()
    token = base64.b64encode(f"API_KEY:{key}".encode("utf-8")).decode("ascii")
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"{API_BASE}{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Basic {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "codex-intervals-icu/1.0",
        },
    )
    verify_paths = ssl.get_default_verify_paths()
    system_ca = Path("/etc/ssl/cert.pem")
    ssl_context = (
        ssl.create_default_context(cafile=str(system_ca))
        if verify_paths.cafile is None and system_ca.exists()
        else ssl.create_default_context()
    )
    try:
        with urllib.request.urlopen(request, timeout=30, context=ssl_context) as response:
            return response.read(), dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        if exc.code == 422 and path.endswith("/file") and "no original file" in detail.lower():
            raise NoOriginalActivityFile(detail) from exc
        raise ToolError(f"Intervals.icu API returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ToolError(f"Could not reach Intervals.icu: {exc.reason}") from exc


def validate_date_range(oldest: str, newest: str) -> None:
    try:
        oldest_date = dt.date.fromisoformat(oldest)
        newest_date = dt.date.fromisoformat(newest)
    except ValueError as exc:
        raise ToolError("--from and --to must use YYYY-MM-DD") from exc
    if newest_date < oldest_date:
        raise ToolError("--to must not be earlier than --from")


def get_activities(oldest: str, newest: str) -> list[dict[str, Any]]:
    validate_date_range(oldest, newest)
    query = urllib.parse.urlencode({"oldest": oldest, "newest": newest})
    result = api_request("GET", f"/athlete/0/activities?{query}")
    return result if isinstance(result, list) else []


def activity_folder_name(activity: dict[str, Any]) -> str:
    local_start = str(activity.get("start_date_local") or activity.get("start_date") or "")
    date_part = local_start[:10] if len(local_start) >= 10 else "unknown-date"
    activity_id = str(activity.get("id") or "unknown-id")
    return f"{date_part}_{activity_id}_{slug(str(activity.get('name') or activity.get('type') or 'activity'))}"


def activity_folder(output_dir: Path, activity: dict[str, Any]) -> Path:
    local_start = str(activity.get("start_date_local") or activity.get("start_date") or "")
    year = local_start[:4] if len(local_start) >= 4 else "unknown-year"
    year_dir = output_dir / year
    activity_id = str(activity.get("id") or "")
    if activity_id and year_dir.exists():
        # Names and dates can be edited in Intervals.icu. Resolve an existing
        # bundle by its stable activity ID before constructing a new folder,
        # otherwise a renamed activity would be duplicated locally.
        for candidate in year_dir.iterdir():
            summary = candidate / "summary.json"
            if not candidate.is_dir() or not summary.exists():
                continue
            try:
                if str(json.loads(summary.read_text(encoding="utf-8")).get("id") or "") == activity_id:
                    return candidate
            except (OSError, json.JSONDecodeError):
                continue
    strava_id = activity.get("strava_id")
    if strava_id and year_dir.exists():
        matches = sorted(year_dir.glob(f"????-??-??_strava-{strava_id}_*"))
        if matches:
            return matches[0]
    return year_dir / activity_folder_name(activity)


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def render_intervals_notes(activity: dict[str, Any], messages: list[dict[str, Any]]) -> str:
    lines = [
        f"# {activity.get('name') or 'Training session'}",
        "",
        f"- Date: {str(activity.get('start_date_local') or '')[:10]}",
        f"- Sport: {activity.get('type') or ''}",
        f"- Intervals.icu ID: {activity.get('id') or ''}",
        f"- RPE: {activity.get('icu_rpe') if activity.get('icu_rpe') is not None else ''}",
        f"- Feel: {activity.get('feel') if activity.get('feel') is not None else ''}",
        "",
        "## Activity description",
        "",
        str(activity.get("description") or "No description stored in Intervals.icu."),
        "",
        "## Intervals.icu messages",
        "",
    ]
    if messages:
        for message in messages:
            created = message.get("created") or message.get("timestamp") or ""
            content = message.get("content") or message.get("message") or ""
            lines.extend([f"### {created}".rstrip(), "", str(content), ""])
    else:
        lines.extend(["No messages stored in Intervals.icu.", ""])
    return "\n".join(lines)


def render_diary_template(activity: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"# Training diary – {activity.get('name') or 'Training session'}",
            "",
            f"Date: {str(activity.get('start_date_local') or '')[:10]}",
            f"Intervals.icu ID: {activity.get('id') or ''}",
            "",
            "Intervals metadata and imported messages are stored in `intervals_notes.md`.",
            "This file is never overwritten by later downloads.",
            "",
            "## Session report",
            "",
            "RPE: ",
            "",
            "Feeling before training:",
            "",
            "Execution and pacing:",
            "",
            "Pain or discomfort:",
            "",
            "Hydration and nutrition:",
            "",
            "Equipment and position:",
            "",
            "Recovery after training:",
            "",
            "## Coach analysis",
            "",
            "",
        ]
    )


def write_activity_bundle(
    activity: dict[str, Any],
    messages: list[dict[str, Any]],
    original_file: bytes,
    output_dir: Path,
    original_unavailable: bool = False,
) -> Path:
    folder = activity_folder(output_dir, activity)
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(folder / "summary.json", json_bytes(activity))
    atomic_write(folder / "messages.json", json_bytes(messages))
    atomic_write(
        folder / "intervals_notes.md",
        render_intervals_notes(activity, messages).encode("utf-8"),
    )
    diary = folder / "training_diary.md"
    if not diary.exists():
        atomic_write(diary, render_diary_template(activity).encode("utf-8"))
    if original_file:
        file_type = slug(str(activity.get("file_type") or "fit"))
        raw_path = folder / f"original.{file_type}.gz"
        if not raw_path.exists():
            atomic_write(raw_path, original_file)
    elif original_unavailable:
        marker = folder / "no_original_file.json"
        if not marker.exists():
            atomic_write(
                marker,
                json_bytes(
                    {
                        "activity_id": activity.get("id"),
                        "status": "accepted_metadata_only",
                        "reason": "Intervals.icu reports that this activity has no original file",
                    }
                ),
            )
    return folder


def download_activity_original(activity_id: str) -> tuple[bytes, bool]:
    try:
        original_file, _headers = api_request_raw("GET", f"/activity/{activity_id}/file")
        return original_file, False
    except NoOriginalActivityFile:
        return b"", True


def parse_strava_date(value: str) -> dt.datetime:
    try:
        parsed = dt.datetime.strptime(value.strip(), "%b %d, %Y, %I:%M:%S %p")
    except ValueError as exc:
        raise ToolError(f"Invalid Strava activity date: {value!r}") from exc
    return parsed.replace(tzinfo=dt.timezone.utc).astimezone(LOCAL_TIMEZONE)


def read_strava_activities(archive_dir: Path) -> list[dict[str, Any]]:
    csv_path = archive_dir / "activities.csv"
    if not csv_path.exists():
        raise ToolError(f"Strava activities.csv not found: {csv_path}")
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return rows


def strava_folder(output_dir: Path, row: dict[str, Any]) -> Path:
    local_start = parse_strava_date(str(row.get("Activity Date") or ""))
    date_part = local_start.date().isoformat()
    activity_id = str(row.get("Activity ID") or "unknown-id")
    name = str(row.get("Activity Name") or row.get("Activity Type") or "activity")
    return output_dir / str(local_start.year) / f"{date_part}_strava-{activity_id}_{slug(name)}"


def render_strava_notes(row: dict[str, Any], local_start: dt.datetime) -> str:
    description = str(row.get("Activity Description") or "").strip()
    private_note = str(row.get("Activity Private Note") or "").strip()
    return "\n".join(
        [
            f"# {row.get('Activity Name') or 'Training session'}",
            "",
            f"- Date: {local_start.isoformat(timespec='seconds')}",
            f"- Sport: {row.get('Activity Type') or ''}",
            f"- Strava ID: {row.get('Activity ID') or ''}",
            f"- Perceived exertion: {row.get('Perceived Exertion') or ''}",
            "",
            "## Activity description",
            "",
            description or "No description stored in Strava.",
            "",
            "## Private training note",
            "",
            private_note or "No private note stored in Strava.",
            "",
        ]
    )


def strava_summary(row: dict[str, Any], local_start: dt.datetime) -> dict[str, Any]:
    return {
        "source": "strava_archive",
        "strava_id": str(row.get("Activity ID") or ""),
        "start_date_export_utc": row.get("Activity Date") or "",
        "start_date_local": local_start.isoformat(timespec="seconds"),
        "name": row.get("Activity Name") or "",
        "type": row.get("Activity Type") or "",
        "description": row.get("Activity Description") or "",
        "private_note": row.get("Activity Private Note") or "",
        "filename": row.get("Filename") or "",
        "data": row,
    }


def import_raw_file(source: Path, destination: Path) -> str:
    if destination.exists():
        return "existing"
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, destination)
        return "hardlink"
    except OSError:
        shutil.copy2(source, destination)
        return "copy"


def import_strava_archive(
    archive_dir: Path, output_dir: Path, confirmed: bool
) -> None:
    rows = read_strava_activities(archive_dir)
    dated = [(row, parse_strava_date(str(row.get("Activity Date") or ""))) for row in rows]
    private_notes = sum(bool(str(row.get("Activity Private Note") or "").strip()) for row in rows)
    descriptions = sum(bool(str(row.get("Activity Description") or "").strip()) for row in rows)
    raw_files = sum(bool(str(row.get("Filename") or "").strip()) for row in rows)
    dates = [local_start.date() for _row, local_start in dated]
    print(f"Strava activities found: {len(rows)}")
    print(f"Date range: {min(dates)} to {max(dates)}")
    print(f"Private training notes: {private_notes}")
    print(f"Activity descriptions: {descriptions}")
    print(f"Referenced raw files: {raw_files}")
    print(f"Import directory: {output_dir}")
    print("Raw-file mode: hardlink (copy fallback only if required)")
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to import the archive.")
        return

    records: list[dict[str, Any]] = []
    modes: dict[str, int] = {"hardlink": 0, "copy": 0, "existing": 0, "missing": 0}
    for row, local_start in dated:
        folder = strava_folder(output_dir, row)
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write(folder / "strava_summary.json", json_bytes(strava_summary(row, local_start)))
        atomic_write(folder / "strava_notes.md", render_strava_notes(row, local_start).encode("utf-8"))
        diary = folder / "training_diary.md"
        if not diary.exists():
            diary_activity = {
                "name": row.get("Activity Name") or "Training session",
                "start_date_local": local_start.isoformat(timespec="seconds"),
                "id": "",
            }
            atomic_write(diary, render_diary_template(diary_activity).encode("utf-8"))
        filename = str(row.get("Filename") or "").strip()
        mode = "missing"
        if filename:
            source = archive_dir / filename
            if source.exists():
                raw_name = f"strava_original{''.join(source.suffixes)}"
                mode = import_raw_file(source, folder / raw_name)
        modes[mode] += 1
        records.append(
            {
                "strava_id": row.get("Activity ID") or "",
                "start_date_local": local_start.isoformat(timespec="seconds"),
                "folder": str(folder.relative_to(output_dir)),
                "raw_file_mode": mode,
            }
        )
    manifest = {
        "imported_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "archive": str(archive_dir),
        "activities": records,
        "raw_file_modes": modes,
    }
    atomic_write(output_dir / "strava_import_manifest.json", json_bytes(manifest))
    print(f"\nImported {len(records)} Strava activity bundle(s).")
    print(f"Raw files: {modes}")


def print_activity_preview(activities: list[dict[str, Any]], output_dir: Path) -> None:
    print(f"Intervals.icu activities found: {len(activities)}")
    print(f"Download directory: {output_dir}\n")
    for activity in sorted(activities, key=lambda item: str(item.get("start_date_local"))):
        print(
            f"{activity.get('start_date_local', ''):<20} "
            f"{activity.get('type', ''):<14} {activity.get('name', '')} "
            f"[{activity.get('id', '')}]"
        )


def download_activities(
    oldest: str,
    newest: str,
    output_dir: Path,
    confirmed: bool,
) -> None:
    activities = get_activities(oldest, newest)
    print_activity_preview(activities, output_dir)
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to download files.")
        return
    manifest_records: list[dict[str, Any]] = []
    for activity in activities:
        activity_id = str(activity.get("id") or "")
        if not activity_id:
            continue
        messages = api_request("GET", f"/activity/{activity_id}/messages") or []
        if not isinstance(messages, list):
            messages = []
        original_file, original_unavailable = download_activity_original(activity_id)
        folder = write_activity_bundle(
            activity, messages, original_file, output_dir, original_unavailable
        )
        manifest_records.append(
            {
                "id": activity_id,
                "start_date_local": activity.get("start_date_local"),
                "name": activity.get("name"),
                "folder": str(folder.relative_to(output_dir)),
            }
        )
        print(f"Downloaded: {folder}")
    manifest = {
        "downloaded_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "oldest": oldest,
        "newest": newest,
        "activities": manifest_records,
    }
    atomic_write(output_dir / "last_download.json", json_bytes(manifest))
    print(f"\nDownloaded {len(manifest_records)} activity bundle(s).")


def get_wellness(oldest: str, newest: str) -> list[dict[str, Any]]:
    validate_date_range(oldest, newest)
    query = urllib.parse.urlencode({"oldest": oldest, "newest": newest})
    result = api_request("GET", f"/athlete/0/wellness?{query}")
    return result if isinstance(result, list) else []


def format_duration(seconds: Any) -> str:
    if seconds is None:
        return ""
    try:
        total = int(round(float(seconds)))
    except (TypeError, ValueError):
        return str(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, _seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d} h"


def wellness_value(day: dict[str, Any], key: str, suffix: str = "") -> str:
    value = day.get(key)
    if value is None:
        return "not available"
    return f"{value}{suffix}"


def render_wellness(day: dict[str, Any]) -> str:
    quality_names = {1: "excellent", 2: "good", 3: "average", 4: "poor"}
    quality = day.get("sleepQuality")
    quality_text = quality_names.get(quality, str(quality) if quality is not None else "not available")
    lines = [
        f"# Wellness – {day.get('id') or 'unknown date'}",
        "",
        "## Recovery",
        "",
        f"- Sleep duration: {format_duration(day.get('sleepSecs')) or 'not available'}",
        f"- Sleep score: {wellness_value(day, 'sleepScore')}",
        f"- Sleep quality: {quality_text}",
        f"- Resting heart rate: {wellness_value(day, 'restingHR', ' bpm')}",
        f"- Average sleeping heart rate: {wellness_value(day, 'avgSleepingHR', ' bpm')}",
        f"- HRV rMSSD: {wellness_value(day, 'hrv', ' ms')}",
        f"- HRV SDNN: {wellness_value(day, 'hrvSDNN', ' ms')}",
        f"- Readiness: {wellness_value(day, 'readiness')}",
        f"- SpO2: {wellness_value(day, 'spO2', ' %')}",
        "",
        "## Subjective wellness",
        "",
        f"- Fatigue: {wellness_value(day, 'fatigue')}",
        f"- Soreness: {wellness_value(day, 'soreness')}",
        f"- Stress: {wellness_value(day, 'stress')}",
        f"- Mood: {wellness_value(day, 'mood')}",
        f"- Motivation: {wellness_value(day, 'motivation')}",
        "",
        "## Daily context",
        "",
        f"- Weight: {wellness_value(day, 'weight', ' kg')}",
        f"- Steps: {wellness_value(day, 'steps')}",
        f"- Hydration: {wellness_value(day, 'hydration')}",
        f"- Hydration volume: {wellness_value(day, 'hydrationVolume', ' L')}",
        f"- Fitness (CTL): {wellness_value(day, 'ctl')}",
        f"- Fatigue (ATL): {wellness_value(day, 'atl')}",
        f"- Ramp rate: {wellness_value(day, 'rampRate')}",
        "",
        "## Comments",
        "",
        str(day.get("comments") or "No wellness comments stored in Intervals.icu."),
        "",
    ]
    return "\n".join(lines)


def write_wellness_day(day: dict[str, Any], output_dir: Path) -> Path:
    date_value = str(day.get("id") or "")
    try:
        parsed = dt.date.fromisoformat(date_value)
    except ValueError as exc:
        raise ToolError(f"Wellness record has invalid date: {date_value!r}") from exc
    folder = output_dir / "Wellness" / str(parsed.year) / date_value
    atomic_write(folder / "wellness.json", json_bytes(day))
    atomic_write(folder / "wellness.md", render_wellness(day).encode("utf-8"))
    if (folder / "garmin_wellness.md").exists():
        atomic_write(
            folder / "wellness_combined.md",
            render_combined_wellness(folder, date_value).encode("utf-8"),
        )
    return folder


def print_wellness_preview(days: list[dict[str, Any]], output_dir: Path) -> None:
    print(f"Intervals.icu wellness days found: {len(days)}")
    print(f"Download directory: {output_dir / 'Wellness'}\n")
    for day in sorted(days, key=lambda item: str(item.get("id") or "")):
        print(
            f"{day.get('id', '')}  "
            f"sleep {format_duration(day.get('sleepSecs')) or '-':>7}  "
            f"score {str(day.get('sleepScore') if day.get('sleepScore') is not None else '-'):>4}  "
            f"RHR {str(day.get('restingHR') if day.get('restingHR') is not None else '-'):>3}  "
            f"HRV {str(day.get('hrv') if day.get('hrv') is not None else '-'):>4}"
        )


def download_wellness(
    oldest: str, newest: str, output_dir: Path, confirmed: bool
) -> None:
    days = get_wellness(oldest, newest)
    print_wellness_preview(days, output_dir)
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to download wellness data.")
        return
    records = []
    for day in days:
        folder = write_wellness_day(day, output_dir)
        records.append({"id": day.get("id"), "folder": str(folder.relative_to(output_dir))})
    manifest = {
        "downloaded_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "oldest": oldest,
        "newest": newest,
        "days": records,
    }
    atomic_write(output_dir / "last_wellness_download.json", json_bytes(manifest))
    print(f"\nDownloaded {len(records)} wellness day(s).")


def _manifest_newest(path: Path) -> dt.date | None:
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("newest")
        return dt.date.fromisoformat(str(value)) if value else None
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def sync_start_date(output_dir: Path, explicit_since: str | None, today: dt.date, lookback_days: int) -> dt.date:
    if explicit_since:
        try:
            return dt.date.fromisoformat(explicit_since)
        except ValueError as exc:
            raise ToolError("--since must use YYYY-MM-DD") from exc
    incremental = _manifest_newest(output_dir / "last_incremental_sync.json")
    if incremental is not None:
        return incremental - dt.timedelta(days=lookback_days)
    newest_dates = [
        value for value in (
            _manifest_newest(output_dir / "last_download.json"),
            _manifest_newest(output_dir / "last_wellness_download.json"),
        ) if value is not None
    ]
    anchor = min(newest_dates) if newest_dates else today
    return anchor - dt.timedelta(days=lookback_days)


def activity_metadata_changed(activity: dict[str, Any], output_dir: Path) -> bool:
    """Compare fields present in the activity-list response with the local summary."""
    summary = activity_folder(output_dir, activity) / "summary.json"
    try:
        local = json.loads(summary.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    fields = ("name", "description", "icu_rpe", "feel", "type", "start_date_local")
    return any(key in activity and activity.get(key) != local.get(key) for key in fields)


def activity_bundle_complete(activity: dict[str, Any], output_dir: Path) -> bool:
    folder = activity_folder(output_dir, activity)
    required = (folder / "summary.json", folder / "messages.json", folder / "intervals_notes.md")
    has_original = (
        any(folder.glob("original.*"))
        or any(folder.glob("strava_original*"))
        or (folder / "no_original_file.json").exists()
    )
    return all(path.exists() for path in required) and has_original


def wellness_record_incomplete(day: dict[str, Any], output_dir: Path, today: dt.date) -> bool:
    date_value = str(day.get("id") or "")
    path = output_dir / "Wellness" / date_value[:4] / date_value / "wellness.json"
    if not path.exists() or date_value == today.isoformat():
        return True
    try:
        local = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    # Recovery fields should be populated after the overnight Garmin sync. A day
    # with none of them is retained as incomplete and retried on every sync window.
    recovery = ("sleepSecs", "sleepScore", "restingHR", "hrv")
    return not any(local.get(key) is not None for key in recovery)


def sync_missing(
    output_dir: Path,
    confirmed: bool,
    since: str | None = None,
    lookback_days: int = DEFAULT_SYNC_LOOKBACK_DAYS,
    today: dt.date | None = None,
) -> None:
    today = today or dt.datetime.now(LOCAL_TIMEZONE).date()
    if lookback_days < 1:
        raise ToolError("--lookback-days must be positive")
    oldest = sync_start_date(output_dir, since, today, lookback_days)
    newest = today
    activities = get_activities(oldest.isoformat(), newest.isoformat())
    missing_activities = [item for item in activities if not activity_bundle_complete(item, output_dir)]
    recent_refresh_date = today - dt.timedelta(days=1)
    refresh_activities = []
    for item in activities:
        if item in missing_activities:
            continue
        try:
            item_date = dt.date.fromisoformat(str(item.get("start_date_local") or "")[:10])
        except ValueError:
            item_date = today
        if item_date >= recent_refresh_date or activity_metadata_changed(item, output_dir):
            refresh_activities.append(item)
    skipped_activities = [item for item in activities if item not in missing_activities and item not in refresh_activities]
    wellness_days = get_wellness(oldest.isoformat(), newest.isoformat())
    missing_wellness = [item for item in wellness_days if wellness_record_incomplete(item, output_dir, today)]

    print(f"Incremental sync window: {oldest} to {newest}")
    print(f"Remote activities checked: {len(activities)}")
    print(f"Missing/incomplete activity bundles: {len(missing_activities)}")
    for activity in missing_activities:
        print(f"  {str(activity.get('start_date_local') or '')[:10]}  {activity.get('type', ''):<12} {activity.get('name', '')} [{activity.get('id', '')}]")
    print(f"Existing activity bundles to refresh: {len(refresh_activities)}")
    print(f"Unchanged activity bundles served from local cache: {len(skipped_activities)}")
    print("  New or changed metadata and the latest two days are refreshed; unchanged older bundles use the local cache.")
    print(f"Remote wellness days checked: {len(wellness_days)}")
    print(f"Missing/incomplete wellness days: {len(missing_wellness)}")
    for day in missing_wellness:
        suffix = " (today: refreshed even if partially populated)" if day.get("id") == today.isoformat() else ""
        print(f"  {day.get('id', '')}{suffix}")
    profile_script = Path(__file__).resolve().parents[1] / "performance_profile" / "performance_profile.py"
    print("\nPerformance profile preview:")
    garmin_archive_available = archive_has_files(DEFAULT_GARMIN_ARCHIVE)
    if profile_script.exists() and garmin_archive_available:
        preview = subprocess.run([sys.executable, str(profile_script), "import-garmin", str(DEFAULT_GARMIN_ARCHIVE)], check=False)
        if preview.returncode != 0:
            raise ToolError("Could not preview Garmin performance-profile changes")
    elif not garmin_archive_available:
        print("  No Garmin bulk archive found; optional historical profile import skipped.")
    else:
        print("  Performance-profile tool not found; skipped.")
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to download missing data and import new Garmin profile values.")
        return

    refreshed_ids = []
    downloaded_ids = []
    missing_ids = {str(item.get("id") or "") for item in missing_activities}
    process_activities = [item for item in activities if item in missing_activities or item in refresh_activities]
    for activity in process_activities:
        activity_id = str(activity.get("id") or "")
        if not activity_id:
            continue
        detail = api_request("GET", f"/activity/{activity_id}") or {}
        if not isinstance(detail, dict):
            detail = {}
        current = {**activity, **detail}
        messages = api_request("GET", f"/activity/{activity_id}/messages") or []
        incomplete = activity_id in missing_ids
        if incomplete:
            original_file, original_unavailable = download_activity_original(activity_id)
        else:
            original_file, original_unavailable = b"", False
        folder = write_activity_bundle(
            current,
            messages if isinstance(messages, list) else [],
            original_file,
            output_dir,
            original_unavailable,
        )
        if incomplete:
            downloaded_ids.append(activity_id)
            suffix = " (metadata only; no original file)" if original_unavailable else ""
            print(f"Downloaded activity: {folder}{suffix}")
        else:
            refreshed_ids.append(activity_id)
            print(f"Refreshed activity metadata and notes: {folder}")
    for day in missing_wellness:
        folder = write_wellness_day(day, output_dir)
        print(f"Downloaded wellness: {folder}")

    manifest = {
        "synced_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "oldest": oldest.isoformat(), "newest": newest.isoformat(),
        "activities_checked": len(activities),
        "activities_downloaded": downloaded_ids,
        "activities_refreshed": refreshed_ids,
        "activities_cached": [str(item.get("id") or "") for item in skipped_activities],
        "wellness_checked": len(wellness_days),
        "wellness_downloaded": [item.get("id") for item in missing_wellness],
    }
    atomic_write(output_dir / "last_incremental_sync.json", json_bytes(manifest))

    if profile_script.exists() and garmin_archive_available:
        result = subprocess.run([sys.executable, str(profile_script), "import-garmin", str(DEFAULT_GARMIN_ARCHIVE), "--confirm"], check=False)
        if result.returncode != 0:
            raise ToolError("Activity and wellness sync completed, but Garmin performance-profile import failed")
    print("\nIncremental sync complete.")


def find_garmin_connect_root(archive_dir: Path) -> Path:
    matches = sorted(archive_dir.glob("*/DI_CONNECT"))
    if not matches:
        matches = sorted(archive_dir.rglob("DI_CONNECT"))
    if len(matches) != 1:
        raise ToolError(
            f"Expected one Garmin DI_CONNECT directory in {archive_dir}, found {len(matches)}"
        )
    return matches[0]


def load_json_lists(paths: list[Path]) -> list[tuple[dict[str, Any], Path]]:
    records: list[tuple[dict[str, Any], Path]] = []
    for path in sorted(paths):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ToolError(f"Could not read Garmin file {path}: {exc}") from exc
        if not isinstance(data, list):
            continue
        records.extend((item, path) for item in data if isinstance(item, dict))
    return records


def record_date(record: dict[str, Any]) -> str | None:
    value = record.get("calendarDate") or record.get("date")
    if not value:
        return None
    try:
        return dt.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        return None


def garmin_wellness_days(archive_dir: Path) -> dict[str, dict[str, Any]]:
    connect = find_garmin_connect_root(archive_dir)
    patterns = {
        "sleep": "DI-Connect-Wellness/*sleepData.json",
        "daily_summary": "DI-Connect-Aggregator/UDSFile_*.json",
        "health_status": "DI-Connect-Wellness/*healthStatusData.json",
        "training_readiness_records": "DI-Connect-Metrics/TrainingReadinessDTO_*.json",
        "hydration_records": "DI-Connect-Aggregator/HydrationLogFile_*.json",
    }
    days: dict[str, dict[str, Any]] = {}
    for category, pattern in patterns.items():
        for record, source in load_json_lists(list(connect.glob(pattern))):
            date_value = record_date(record)
            if not date_value:
                continue
            day = days.setdefault(
                date_value,
                {"date": date_value, "source": "garmin_archive", "source_files": {}},
            )
            sources = day["source_files"].setdefault(category, [])
            source_name = str(source.relative_to(archive_dir))
            if source_name not in sources:
                sources.append(source_name)
            if category.endswith("_records"):
                day.setdefault(category, []).append(record)
            else:
                day[category] = record
    for day in days.values():
        readiness = day.get("training_readiness_records") or []
        if readiness:
            day["training_readiness_latest"] = max(
                readiness,
                key=lambda item: str(item.get("timestampLocal") or item.get("timestamp") or ""),
            )
    return days


def nested_value(value: Any, *keys: str) -> Any:
    current = value
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def display_value(value: Any, suffix: str = "") -> str:
    return "not available" if value is None else f"{value}{suffix}"


def body_battery_stats(summary: dict[str, Any]) -> dict[str, Any]:
    records = nested_value(summary, "bodyBattery", "bodyBatteryStatList") or []
    return {
        str(item.get("bodyBatteryStatType")): item.get("statsValue")
        for item in records
        if isinstance(item, dict) and item.get("bodyBatteryStatType")
    }


def stress_stats(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    records = nested_value(summary, "allDayStress", "aggregatorList") or []
    return {
        str(item.get("type")): item
        for item in records
        if isinstance(item, dict) and item.get("type")
    }


def health_metrics(day: dict[str, Any]) -> dict[str, Any]:
    metrics = nested_value(day, "health_status", "metrics") or []
    return {
        str(item.get("type")): item.get("value")
        for item in metrics
        if isinstance(item, dict) and item.get("type") and item.get("value") is not None
    }


def render_garmin_wellness(day: dict[str, Any]) -> str:
    sleep = day.get("sleep") or {}
    summary = day.get("daily_summary") or {}
    readiness = day.get("training_readiness_latest") or {}
    battery = body_battery_stats(summary)
    stress = stress_stats(summary)
    health = health_metrics(day)
    hydration = day.get("hydration_records") or []
    sleep_seconds = (
        sum(
            float(sleep.get(key) or 0)
            for key in ("deepSleepSeconds", "lightSleepSeconds", "remSleepSeconds")
        )
        if sleep
        else None
    )
    sleep_window = (
        sum(
            float(sleep.get(key) or 0)
            for key in ("deepSleepSeconds", "lightSleepSeconds", "remSleepSeconds", "awakeSleepSeconds")
        )
        if sleep
        else None
    )
    consumed_ml = sum(max(0.0, float(item.get("valueInML") or 0)) for item in hydration)
    sweat_ml = sum(max(0.0, float(item.get("estimatedSweatLossInML") or 0)) for item in hydration)
    total_stress = stress.get("TOTAL") or {}
    awake_stress = stress.get("AWAKE") or {}
    score = nested_value(sleep, "sleepScores", "overallScore")
    coverage_ms = summary.get("durationInMilliseconds")
    coverage = format_duration(float(coverage_ms) / 1000) if coverage_ms is not None else ""
    partial_day = coverage_ms is not None and float(coverage_ms) < 20 * 3600 * 1000
    lines = [
        f"# Garmin wellness – {day.get('date')}",
        "",
        "## Sleep and recovery",
        "",
        f"- Sleep time: {format_duration(sleep_seconds) or 'not available'}",
        f"- Sleep window including awake time: {format_duration(sleep_window) or 'not available'}",
        f"- Sleep score: {score if score is not None else 'not available'}",
        f"- Deep sleep: {format_duration(sleep.get('deepSleepSeconds')) or 'not available'}",
        f"- REM sleep: {format_duration(sleep.get('remSleepSeconds')) or 'not available'}",
        f"- Awake time: {format_duration(sleep.get('awakeSleepSeconds')) or 'not available'}",
        f"- Resting heart rate: {display_value(summary.get('currentDayRestingHeartRate'), ' bpm')}",
        f"- HRV: {display_value(health.get('HRV'), ' ms')}",
        f"- Average sleep stress: {sleep.get('avgSleepStress', 'not available')}",
        f"- Average sleep respiration: {display_value(sleep.get('averageRespiration'), ' brpm')}",
        "",
        "## Readiness and Body Battery",
        "",
        f"- Training readiness: {readiness.get('score', 'not available')}",
        f"- Readiness level: {readiness.get('level', 'not available')}",
        f"- HRV weekly average: {display_value(readiness.get('hrvWeeklyAverage'), ' ms')}",
        f"- Acute Garmin load: {readiness.get('acuteLoad', 'not available')}",
        f"- Body Battery start of day: {battery.get('STARTOFDAY', 'not available')}",
        f"- Body Battery after sleep: {battery.get('SLEEPEND', 'not available')}",
        f"- Body Battery charged: {nested_value(summary, 'bodyBattery', 'chargedValue') if nested_value(summary, 'bodyBattery', 'chargedValue') is not None else 'not available'}",
        "",
        "## Daily load and health",
        "",
        f"- Garmin daily-summary coverage: {coverage or 'not available'}",
        f"- Partial-day warning: {'yes — daily totals are incomplete' if partial_day else 'no'}",
        f"- Steps: {summary.get('totalSteps', 'not available')}",
        f"- Average total stress: {total_stress.get('averageStressLevel', 'not available')}",
        f"- Average awake stress: {awake_stress.get('averageStressLevel', 'not available')}",
        f"- Respiration health status: {display_value(health.get('RESPIRATION'), ' brpm')}",
        f"- SpO2: {display_value(health.get('SPO2'), ' %')}",
        f"- Hydration logged: {f'{consumed_ml / 1000:.2f} L' if hydration else 'not available'}",
        f"- Estimated sweat loss: {f'{sweat_ml / 1000:.2f} L' if hydration else 'not available'}",
        "",
        "Garmin raw records and source-file provenance are stored in `garmin_wellness.json`.",
        "",
    ]
    return "\n".join(lines)


def render_combined_wellness(folder: Path, date_value: str) -> str:
    lines = [f"# Combined wellness – {date_value}", ""]
    for title, filename in (
        ("Garmin archive", "garmin_wellness.md"),
        ("Intervals.icu", "wellness.md"),
    ):
        path = folder / filename
        lines.extend([f"## {title}", ""])
        if path.exists():
            content = path.read_text(encoding="utf-8").splitlines()
            if content and content[0].startswith("# "):
                content = content[1:]
            lines.extend(content)
        else:
            lines.extend(["No data from this source is stored locally.", ""])
    return "\n".join(lines)


def write_garmin_wellness_day(day: dict[str, Any], output_dir: Path) -> Path:
    date_value = str(day.get("date") or "")
    parsed = dt.date.fromisoformat(date_value)
    folder = output_dir / "Wellness" / str(parsed.year) / date_value
    atomic_write(folder / "garmin_wellness.json", json_bytes(day))
    atomic_write(folder / "garmin_wellness.md", render_garmin_wellness(day).encode("utf-8"))
    atomic_write(
        folder / "wellness_combined.md",
        render_combined_wellness(folder, date_value).encode("utf-8"),
    )
    return folder


def import_garmin_wellness(
    archive_dir: Path, output_dir: Path, confirmed: bool
) -> None:
    days = garmin_wellness_days(archive_dir)
    dates = sorted(days)
    if not dates:
        print(f"No Garmin wellness records found in {archive_dir}. Nothing to import.")
        return
    sleep_days = sum("sleep" in day for day in days.values())
    summary_days = sum("daily_summary" in day for day in days.values())
    readiness_days = sum("training_readiness_latest" in day for day in days.values())
    health_days = sum("health_status" in day for day in days.values())
    hydration_days = sum(bool(day.get("hydration_records")) for day in days.values())
    print(f"Garmin wellness days found: {len(days)}")
    print(f"Date range: {dates[0]} to {dates[-1]}")
    print(f"Sleep days: {sleep_days}")
    print(f"Daily summary days: {summary_days}")
    print(f"Training readiness days: {readiness_days}")
    print(f"Health-status/HRV days: {health_days}")
    print(f"Hydration-log days: {hydration_days}")
    print(f"Import directory: {output_dir / 'Wellness'}")
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to import Garmin wellness data.")
        return
    records = []
    for date_value in dates:
        folder = write_garmin_wellness_day(days[date_value], output_dir)
        records.append({"id": date_value, "folder": str(folder.relative_to(output_dir))})
    manifest = {
        "imported_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "archive": str(archive_dir),
        "days": records,
    }
    atomic_write(output_dir / "garmin_wellness_import_manifest.json", json_bytes(manifest))
    print(f"\nImported {len(records)} Garmin wellness day(s).")


def upload_plan(path: Path, confirmed: bool) -> None:
    events, warnings = normalize_plan(load_json(path))
    print_preview(events, warnings)
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to upload.")
        return
    response = api_request("POST", "/athlete/0/events/bulk?upsert=true", events)
    count = len(response) if isinstance(response, list) else len(events)
    print(f"\nUploaded or updated {count} workout(s).")


def list_events(oldest: str, newest: str) -> None:
    validate_date_range(oldest, newest)
    query = urllib.parse.urlencode({"oldest": oldest, "newest": newest})
    events = api_request("GET", f"/athlete/0/events?{query}")
    for event in events or []:
        print(
            f"{event.get('start_date_local', ''):<20} "
            f"{event.get('type', ''):<14} {event.get('name', '')} "
            f"[{event.get('external_id') or event.get('id')}]"
        )


def delete_event(external_id: str, confirmed: bool) -> None:
    if not confirmed:
        print(f"Would delete workout with external_id: {external_id}")
        print("Preview only. Re-run with --confirm to delete.")
        return
    api_request("PUT", "/athlete/0/events/bulk-delete", [{"external_id": external_id}])
    print(f"Delete request completed for: {external_id}")


def normalize_catalog_workout(value: dict[str, Any], source: Path | None = None) -> dict[str, Any]:
    missing = [key for key in ("id", "type", "name", "description") if not value.get(key)]
    if missing:
        raise ToolError(f"Catalog workout missing required fields: {', '.join(missing)}")
    workout_id = str(value["id"]).strip().lower()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", workout_id):
        raise ToolError("Catalog id must contain lowercase letters, numbers and single hyphens")
    workout_type = str(value["type"])
    if workout_type not in ALLOWED_TYPES:
        raise ToolError(f"Unsupported catalog workout type {workout_type!r}")
    tags = value.get("tags") or []
    if not isinstance(tags, list) or any(not isinstance(tag, str) or not tag.strip() for tag in tags):
        raise ToolError("Catalog tags must be an array of non-empty strings")
    duration = value.get("duration_minutes")
    if duration is not None and (not isinstance(duration, (int, float)) or duration <= 0):
        raise ToolError("duration_minutes must be positive")
    description = str(value["description"]).strip()
    return {
        "schema_version": 1,
        "id": workout_id,
        "type": workout_type,
        "name": str(value["name"]).strip(),
        "tags": sorted({tag.strip().lower() for tag in tags}),
        "goals": [str(goal).strip() for goal in (value.get("goals") or []) if str(goal).strip()],
        "duration_minutes": duration,
        "description": description,
        "notes": str(value.get("notes") or "").strip(),
        "distance_m": int(value["distance_m"]) if isinstance(value.get("distance_m"), (int, float)) else None,
        "source_url": str(value.get("source_url") or "").strip(),
        "content_status": str(value.get("content_status") or "structured").strip(),
        "source_file": str(source) if source else "",
        "warnings": validate_description(description),
    }


def load_catalog(catalog_dir: Path = DEFAULT_CATALOG_DIR) -> dict[str, dict[str, Any]]:
    catalog: dict[str, dict[str, Any]] = {}
    for path in sorted(catalog_dir.glob("*.json")):
        workout = normalize_catalog_workout(load_json(path), path)
        if workout["id"] in catalog:
            raise ToolError(f"Duplicate catalog id {workout['id']!r}: {path}")
        catalog[workout["id"]] = workout
    return catalog


def catalog_matches(workout: dict[str, Any], query: str = "", workout_type: str | None = None, tag: str | None = None) -> bool:
    if workout_type and workout["type"].lower() != workout_type.lower():
        return False
    if tag and tag.lower() not in workout["tags"]:
        return False
    terms = [term for term in query.lower().split() if term]
    haystack = " ".join([workout["id"], workout["type"], workout["name"], *workout["tags"], *workout["goals"], workout["description"], workout["notes"]]).lower()
    return all(term in haystack for term in terms)


def print_catalog(workouts: list[dict[str, Any]]) -> None:
    print(f"Catalog workouts: {len(workouts)}\n")
    for workout in sorted(workouts, key=lambda item: (item["type"], item["name"].lower())):
        duration = f"{workout['duration_minutes']:g} min" if workout["duration_minutes"] else "duration from steps"
        print(f"{workout['id']:<34} {workout['type']:<15} {duration:<20} {workout['name']}")
        if workout["tags"]:
            print(f"  tags: {', '.join(workout['tags'])}")


def add_catalog_workout(source: Path, catalog_dir: Path, replace: bool) -> None:
    workout = normalize_catalog_workout(load_json(source), source)
    destination = catalog_dir / f"{workout['id']}.json"
    if destination.exists() and not replace:
        raise ToolError(f"Catalog workout already exists: {destination}. Use --replace to update it.")
    stored = {key: value for key, value in workout.items() if key not in {"source_file", "warnings"}}
    atomic_write(destination, json_bytes(stored))
    action = "Updated" if replace else "Added"
    print(f"{action}: {destination}")
    for warning in workout["warnings"]:
        print(f"Warning: {warning}")


class DocSwimCatalogParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_paragraph = False
        self.text: list[str] = []
        self.links: list[str] = []
        self.rows: list[tuple[int, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "p":
            self.in_paragraph = True
            self.text, self.links = [], []
        elif self.in_paragraph and tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)

    def handle_data(self, data: str) -> None:
        if self.in_paragraph:
            self.text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "p" or not self.in_paragraph:
            return
        text = " ".join("".join(self.text).split())
        match = re.search(r"TRAININGSPLAN\s*#(\d+)\s*:\s*(.*?)(?:\s*>+\s*KLICK)?$", text, re.I)
        if match:
            self.rows.append((int(match.group(1)), match.group(2).strip(), self.links[-1] if self.links else ""))
        self.in_paragraph = False


def docswim_tags(title: str) -> list[str]:
    lowered = title.lower()
    tag_text = lowered.replace("grundlagen", "")
    mapping = {
        "ga1": "ga1", "ga2": "ga2", "technik": "technique", "tempo": "speed",
        "speed": "speed", "sprint": "sprint", "ausdauer": "endurance", "regeneration": "recovery",
        "rekom": "recovery", "lagen": "individual-medley", "atem": "breathing", "hypox": "breathing",
        "kraft": "strength", "test": "test", "wettkampf": "race-preparation", "race": "race-preparation",
        "kraul": "freestyle", "paddles": "equipment", "flossen": "equipment",
    }
    return sorted({tag for needle, tag in mapping.items() if needle in tag_text} | ({"ga1"} if "ga1" in lowered else set()) | {"docswim", "swim"})


def parse_docswim_catalog(html: str) -> list[dict[str, Any]]:
    parser = DocSwimCatalogParser()
    parser.feed(html)
    latest: dict[int, tuple[str, str]] = {}
    for number, title, url in parser.rows:
        latest[number] = (title, url)
    workouts = []
    for number, (raw_title, url) in sorted(latest.items()):
        upcoming = "demnächst" in raw_title.lower() or not url
        title = re.sub(r"\s*>+\s*demnächst\s*$", "", raw_title, flags=re.I).strip()
        distance_match = re.search(r"(?<!\d)(\d{1,2})[. ]?(\d{3})\s*(?:m|meter)\b", title, re.I)
        if not distance_match:
            distance_match = re.search(r"(?<!\d)(\d{1,2})[. ](\d{3})\s*$", title)
        distance = int(distance_match.group(1) + distance_match.group(2)) if distance_match else None
        name = f"#{number:02d}: {title}"
        description = (
            f"External DocSwim workout reference. Original plan: {url}"
            if url else "External DocSwim workout reference. The source page marks this plan as upcoming."
        )
        workouts.append(normalize_catalog_workout({
            "id": f"docswim-{number:03d}", "type": "Swim", "name": name,
            "tags": docswim_tags(title), "goals": [], "distance_m": distance,
            "description": description, "notes": "Metadata only. Full workout steps remain with the original publisher.",
            "source_url": url, "content_status": "upcoming" if upcoming else "external_reference",
        }))
    return workouts


def download_public_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Coach-Leo-workout-catalog/1.0"})
    verify_paths = ssl.get_default_verify_paths()
    system_ca = Path("/etc/ssl/cert.pem")
    context = ssl.create_default_context(cafile=str(system_ca)) if verify_paths.cafile is None and system_ca.exists() else ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            return response.read().decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError) as exc:
        raise ToolError(f"Could not download DocSwim catalog: {exc}") from exc


def import_docswim_catalog(catalog_dir: Path, url: str, confirmed: bool) -> None:
    workouts = parse_docswim_catalog(download_public_text(url))
    if not workouts:
        raise ToolError("No DocSwim workouts found; the source-page structure may have changed")
    available = sum(item["content_status"] == "external_reference" for item in workouts)
    upcoming = len(workouts) - available
    existing = sum((catalog_dir / f"{item['id']}.json").exists() for item in workouts)
    print(f"DocSwim catalog entries found: {len(workouts)}")
    print(f"Available source links: {available}")
    print(f"Marked upcoming: {upcoming}")
    print(f"Existing entries to update: {existing}")
    print(f"Destination: {catalog_dir}")
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to write metadata entries.")
        return
    for workout in workouts:
        destination = catalog_dir / f"{workout['id']}.json"
        if destination.exists():
            existing_workout = normalize_catalog_workout(load_json(destination), destination)
            if existing_workout["content_status"].startswith("structured"):
                # Refresh public metadata without replacing legitimately supplied steps.
                workout["name"] = existing_workout["name"]
                workout["description"] = existing_workout["description"]
                workout["content_status"] = existing_workout["content_status"]
                workout["notes"] = existing_workout["notes"]
                workout["goals"] = existing_workout["goals"]
                workout["distance_m"] = existing_workout["distance_m"]
                workout["tags"] = sorted(set(workout["tags"]) | set(existing_workout["tags"]))
        stored = {key: value for key, value in workout.items() if key not in {"source_file", "warnings"}}
        atomic_write(destination, json_bytes(stored))
    print(f"\nImported or updated {len(workouts)} DocSwim metadata entries.")


def show_catalog_workout(workout_id: str, catalog_dir: Path) -> None:
    workout = load_catalog(catalog_dir).get(workout_id)
    if not workout:
        raise ToolError(f"Catalog workout not found: {workout_id}")
    print(f"{workout['name']} [{workout['id']}]")
    print(f"Type: {workout['type']}")
    print(f"Duration: {workout['duration_minutes'] or 'from structured steps'}")
    print(f"Tags: {', '.join(workout['tags']) or '-'}")
    print(f"Goals: {', '.join(workout['goals']) or '-'}\n")
    print(workout["description"])
    if workout["notes"]:
        print(f"\nNotes:\n{workout['notes']}")


def schedule_catalog_workout(workout_id: str, date_value: str, start_time: str, catalog_dir: Path, confirmed: bool) -> None:
    workout = load_catalog(catalog_dir).get(workout_id)
    if not workout:
        raise ToolError(f"Catalog workout not found: {workout_id}")
    time_slug = start_time.replace(":", "")
    raw_event = {
        "date": date_value,
        "start_time": start_time,
        "type": workout["type"],
        "name": workout["name"],
        "description": workout["description"],
        "external_id": f"coach-leo-catalog-{workout_id}-{date_value}-{time_slug}",
    }
    event, warnings = normalize_event(raw_event, 1)
    print_preview([event], warnings)
    print(f"Catalog source: {workout_id}")
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to schedule this workout.")
        return
    response = api_request("POST", "/athlete/0/events/bulk?upsert=true", [event])
    uploaded = response[0] if isinstance(response, list) and response else response
    event_id = uploaded.get("id") if isinstance(uploaded, dict) else None
    print(f"\nScheduled in Intervals.icu{f' as {event_id}' if event_id else ''}.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("setup-key", help="Save the API key in macOS Keychain")

    validate = sub.add_parser("validate", help="Validate and preview a plan without network access")
    validate.add_argument("plan", type=Path)

    upload = sub.add_parser("upload", help="Preview or upload a JSON plan")
    upload.add_argument("plan", type=Path)
    upload.add_argument("--confirm", action="store_true", help="Perform the upload")

    listing = sub.add_parser("list", help="List calendar entries in a date range")
    listing.add_argument("--from", dest="oldest", required=True)
    listing.add_argument("--to", dest="newest", required=True)

    delete = sub.add_parser("delete", help="Delete one tool-managed workout")
    delete.add_argument("external_id")
    delete.add_argument("--confirm", action="store_true", help="Perform the deletion")

    download = sub.add_parser(
        "download",
        help="Preview or manually download completed activities and notes",
    )
    download.add_argument("--from", dest="oldest", required=True)
    download.add_argument("--to", dest="newest", required=True)
    download.add_argument("--output", type=Path, default=DEFAULT_DOWNLOAD_DIR)
    download.add_argument("--confirm", action="store_true", help="Write downloaded files")

    wellness = sub.add_parser(
        "download-wellness",
        help="Preview or manually download daily wellness and recovery data",
    )
    wellness.add_argument("--from", dest="oldest", required=True)
    wellness.add_argument("--to", dest="newest", required=True)
    wellness.add_argument("--output", type=Path, default=DEFAULT_DOWNLOAD_DIR)
    wellness.add_argument("--confirm", action="store_true", help="Write downloaded files")

    strava_import = sub.add_parser(
        "import-strava", help="Preview or import a Strava bulk archive"
    )
    strava_import.add_argument("--archive", type=Path, default=default_strava_archive())
    strava_import.add_argument("--output", type=Path, default=DEFAULT_DOWNLOAD_DIR)
    strava_import.add_argument("--confirm", action="store_true", help="Write imported files")

    garmin_wellness = sub.add_parser(
        "import-garmin-wellness",
        help="Preview or import wellness data from a Garmin account archive",
    )
    garmin_wellness.add_argument("--archive", type=Path, default=DEFAULT_GARMIN_ARCHIVE)
    garmin_wellness.add_argument("--output", type=Path, default=DEFAULT_DOWNLOAD_DIR)
    garmin_wellness.add_argument("--confirm", action="store_true", help="Write imported files")

    sync = sub.add_parser("sync", help="Find and download missing or incomplete recent data")
    sync.add_argument("--since", help="Override automatic start date (YYYY-MM-DD)")
    sync.add_argument("--lookback-days", type=int, default=DEFAULT_SYNC_LOOKBACK_DAYS)
    sync.add_argument("--output", type=Path, default=DEFAULT_DOWNLOAD_DIR)
    sync.add_argument("--confirm", action="store_true", help="Download and import detected data")

    catalog = sub.add_parser("catalog", help="Manage and schedule reusable workout templates")
    catalog.add_argument("--catalog-dir", type=Path, default=DEFAULT_CATALOG_DIR)
    catalog_sub = catalog.add_subparsers(dest="catalog_command", required=True)
    catalog_sub.add_parser("list", help="List all catalog workouts")
    search = catalog_sub.add_parser("search", help="Search catalog text, tags and goals")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--type", dest="workout_type")
    search.add_argument("--tag")
    show = catalog_sub.add_parser("show", help="Show a complete workout template")
    show.add_argument("id")
    add_workout = catalog_sub.add_parser("add", help="Validate and save a workout JSON file")
    add_workout.add_argument("file", type=Path)
    add_workout.add_argument("--replace", action="store_true")
    docswim = catalog_sub.add_parser("import-docswim", help="Import DocSwim names, distances and source links")
    docswim.add_argument("--url", default=DOCSWIM_CATALOG_URL)
    docswim.add_argument("--confirm", action="store_true")
    schedule = catalog_sub.add_parser("schedule", help="Preview or schedule a catalog workout")
    schedule.add_argument("id")
    schedule.add_argument("--date", required=True)
    schedule.add_argument("--start-time", default="18:00")
    schedule.add_argument("--confirm", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "setup-key":
            setup_key()
        elif args.command == "validate":
            events, warnings = normalize_plan(load_json(args.plan))
            print_preview(events, warnings)
        elif args.command == "upload":
            upload_plan(args.plan, args.confirm)
        elif args.command == "list":
            list_events(args.oldest, args.newest)
        elif args.command == "delete":
            delete_event(args.external_id, args.confirm)
        elif args.command == "download":
            download_activities(args.oldest, args.newest, args.output, args.confirm)
        elif args.command == "download-wellness":
            download_wellness(args.oldest, args.newest, args.output, args.confirm)
        elif args.command == "import-strava":
            import_strava_archive(args.archive, args.output, args.confirm)
        elif args.command == "import-garmin-wellness":
            import_garmin_wellness(args.archive, args.output, args.confirm)
        elif args.command == "sync":
            sync_missing(args.output, args.confirm, args.since, args.lookback_days)
        elif args.command == "catalog":
            if args.catalog_command == "list":
                print_catalog(list(load_catalog(args.catalog_dir).values()))
            elif args.catalog_command == "search":
                matches = [workout for workout in load_catalog(args.catalog_dir).values() if catalog_matches(workout, args.query, args.workout_type, args.tag)]
                print_catalog(matches)
            elif args.catalog_command == "show":
                show_catalog_workout(args.id, args.catalog_dir)
            elif args.catalog_command == "add":
                add_catalog_workout(args.file, args.catalog_dir, args.replace)
            elif args.catalog_command == "import-docswim":
                import_docswim_catalog(args.catalog_dir, args.url, args.confirm)
            elif args.catalog_command == "schedule":
                schedule_catalog_workout(args.id, args.date, args.start_time, args.catalog_dir, args.confirm)
        return 0
    except (ToolError, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
