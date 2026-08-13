#!/usr/bin/env python3
"""Maintain an append-only, time-series athlete performance profile."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
import glob
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
ENTRIES = ROOT / "entries"
CURRENT = ROOT / "current.json"
HISTORY = ROOT / "history.csv"
DISCIPLINES = {"bike", "run", "swim", "general"}
DEFAULT_GARMIN_ARCHIVE = Path("/Users/juanbettinelli/Documents/AI_Coach/2_Garmin_Bulk_Download")


class ProfileError(RuntimeError):
    pass


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ProfileError(f"File not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ProfileError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ProfileError("Entry must be a JSON object")
    return value


def validate_entry(entry: dict[str, Any]) -> dict[str, Any]:
    try:
        measured_at = dt.datetime.fromisoformat(str(entry["measured_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError) as exc:
        raise ProfileError("measured_at must be an ISO date or datetime") from exc
    discipline = str(entry.get("discipline") or "").lower()
    if discipline not in DISCIPLINES:
        raise ProfileError(f"discipline must be one of: {', '.join(sorted(DISCIPLINES))}")
    metrics = entry.get("metrics")
    if not isinstance(metrics, dict) or not metrics:
        raise ProfileError("metrics must be a non-empty object")
    normalized_metrics: dict[str, dict[str, Any]] = {}
    for key, metric in metrics.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*", str(key)):
            raise ProfileError(f"Invalid metric key: {key!r}")
        if not isinstance(metric, dict) or "value" not in metric or not metric.get("unit"):
            raise ProfileError(f"Metric {key!r} needs value and unit")
        if not isinstance(metric["value"], (int, float)) or isinstance(metric["value"], bool):
            raise ProfileError(f"Metric {key!r} value must be numeric")
        normalized_metrics[str(key)] = {
            "value": metric["value"],
            "unit": str(metric["unit"]),
            **({"method": str(metric["method"])} if metric.get("method") else {}),
            **({"confidence": str(metric["confidence"])} if metric.get("confidence") else {}),
        }
    zones = entry.get("zones") or []
    if not isinstance(zones, list):
        raise ProfileError("zones must be an array")
    normalized_zones = []
    for index, zone in enumerate(zones, 1):
        if not isinstance(zone, dict) or not zone.get("system") or not zone.get("name") or not zone.get("unit"):
            raise ProfileError(f"Zone {index} needs system, name and unit")
        low, high = zone.get("low"), zone.get("high")
        if low is not None and not isinstance(low, (int, float)):
            raise ProfileError(f"Zone {index} low must be numeric or null")
        if high is not None and not isinstance(high, (int, float)):
            raise ProfileError(f"Zone {index} high must be numeric or null")
        if low is not None and high is not None and low > high:
            raise ProfileError(f"Zone {index} low is greater than high")
        normalized_zones.append({
            "system": str(zone["system"]), "name": str(zone["name"]),
            "low": low, "high": high, "unit": str(zone["unit"]),
            **({"method": str(zone["method"])} if zone.get("method") else {}),
            **({"confidence": str(zone["confidence"])} if zone.get("confidence") else {}),
        })
    return {
        "schema_version": 1,
        "measured_at": measured_at.isoformat(),
        "discipline": discipline,
        "source": str(entry.get("source") or "manual"),
        "source_activity_id": str(entry.get("source_activity_id") or ""),
        "conditions": entry.get("conditions") if isinstance(entry.get("conditions"), dict) else {},
        "metrics": normalized_metrics,
        "zones": normalized_zones,
        "notes": str(entry.get("notes") or ""),
    }


def entry_files(root: Path = ROOT) -> list[Path]:
    return sorted((root / "entries").glob("*.json"))


def load_entries(root: Path = ROOT) -> list[dict[str, Any]]:
    entries = [validate_entry(read_json(path)) for path in entry_files(root)]
    return sorted(entries, key=lambda item: item["measured_at"])


def build_current(entries: list[dict[str, Any]]) -> dict[str, Any]:
    current: dict[str, Any] = {"schema_version": 1, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "disciplines": {}}
    for entry in entries:
        target = current["disciplines"].setdefault(entry["discipline"], {"metrics": {}, "zone_systems": {}})
        for key, metric in entry["metrics"].items():
            target["metrics"][key] = {**metric, "measured_at": entry["measured_at"], "source": entry["source"], "source_activity_id": entry["source_activity_id"]}
        systems: dict[str, list[dict[str, Any]]] = {}
        for zone in entry["zones"]:
            systems.setdefault(zone["system"], []).append({key: value for key, value in zone.items() if key != "system"})
        for system, zones in systems.items():
            target["zone_systems"][system] = {"measured_at": entry["measured_at"], "zones": zones}
    return current


def write_outputs(root: Path = ROOT) -> tuple[Path, Path]:
    entries = load_entries(root)
    current_path, history_path = root / "current.json", root / "history.csv"
    current_path.write_text(json.dumps(build_current(entries), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["measured_at", "discipline", "metric", "value", "unit", "method", "confidence", "source", "source_activity_id"])
        writer.writeheader()
        for entry in entries:
            for key, metric in entry["metrics"].items():
                writer.writerow({"measured_at": entry["measured_at"], "discipline": entry["discipline"], "metric": key, "value": metric["value"], "unit": metric["unit"], "method": metric.get("method", ""), "confidence": metric.get("confidence", ""), "source": entry["source"], "source_activity_id": entry["source_activity_id"]})
    return current_path, history_path


def add_entry(source: Path, root: Path = ROOT) -> Path:
    entry = validate_entry(read_json(source))
    stamp = entry["measured_at"][:10]
    label = re.sub(r"[^a-z0-9]+", "-", f"{entry['discipline']}-{entry['source']}".lower()).strip("-")[0:48]
    destination = root / "entries" / f"{stamp}_{label}.json"
    counter = 2
    while destination.exists():
        destination = root / "entries" / f"{stamp}_{label}-{counter}.json"
        counter += 1
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_outputs(root)
    return destination


def _walk_objects(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_objects(child)


def _garmin_files(archive: Path, pattern: str) -> list[Path]:
    return sorted(Path(path) for path in glob.glob(str(archive / "**" / pattern), recursive=True))


def _garmin_records(archive: Path, pattern: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in _garmin_files(archive, pattern):
        try:
            records.extend(_walk_objects(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProfileError(f"Could not parse Garmin file {path}: {exc}") from exc
    return records


def _activity_date(record: dict[str, Any]) -> str | None:
    for key in ("calendarDate", "startTimeLocal", "startTimeGmt"):
        value = record.get(key)
        if isinstance(value, str) and len(value) >= 10:
            return value[:10]
    timestamp = record.get("beginTimestamp")
    if isinstance(timestamp, (int, float)):
        return dt.datetime.fromtimestamp(timestamp / 1000, dt.timezone.utc).date().isoformat()
    return None


def _zones_from_ftp(ftp: float) -> list[dict[str, Any]]:
    floors = [0, round(ftp * 0.55), round(ftp * 0.75), round(ftp * 0.90), round(ftp * 1.05), round(ftp * 1.20), round(ftp * 1.50)]
    return [{"system": "derived_ftp_7_zone", "name": f"Z{index + 1}", "low": low, "high": floors[index + 1] - 1 if index < 6 else None, "unit": "W", "method": "Garmin/Coggan-style FTP percentages: 55/75/90/105/120/150%", "confidence": "low"} for index, low in enumerate(floors)]


def _zones_from_lthr(lthr: float) -> list[dict[str, Any]]:
    floors = [round(lthr * fraction) for fraction in (0.65, 0.80, 0.89, 0.95, 1.00)]
    return [{"system": "derived_lthr_5_zone", "name": f"Z{index + 1}", "low": low, "high": floors[index + 1] - 1 if index < 4 else None, "unit": "bpm", "method": "Garmin-style LTHR percentages: 65/80/89/95/100%", "confidence": "low"} for index, low in enumerate(floors)]


def _candidate(date: str, discipline: str, activity_id: Any, metrics: dict[str, dict[str, Any]], notes: str = "") -> dict[str, Any]:
    zones: list[dict[str, Any]] = []
    if "ftp" in metrics:
        zones.extend(_zones_from_ftp(float(metrics["ftp"]["value"])))
    if "lthr" in metrics:
        zones.extend(_zones_from_lthr(float(metrics["lthr"]["value"])))
    return validate_entry({
        "measured_at": date,
        "discipline": discipline,
        "source": "garmin_archive",
        "source_activity_id": str(activity_id or ""),
        "conditions": {},
        "metrics": metrics,
        "zones": zones,
        "notes": notes,
    })


def garmin_profile_candidates(archive: Path) -> list[dict[str, Any]]:
    summaries = _garmin_records(archive, "*summarizedActivities.json")
    candidates: list[dict[str, Any]] = []
    previous: dict[tuple[str, str], float] = {}
    for record in sorted(summaries, key=lambda item: _activity_date(item) or ""):
        date = _activity_date(record)
        sport = str(record.get("sportType") or "").upper()
        discipline = "run" if sport == "RUNNING" else "bike" if sport == "CYCLING" else None
        if not date or not discipline:
            continue
        metrics: dict[str, dict[str, Any]] = {}
        mappings = (("maxFtp", "ftp", "W"), ("lactateThresholdBpm", "lthr", "bpm"))
        for garmin_key, profile_key, unit in mappings:
            value = record.get(garmin_key)
            if not isinstance(value, (int, float)) or value <= 0 or previous.get((discipline, profile_key)) == value:
                continue
            previous[(discipline, profile_key)] = value
            metrics[profile_key] = {"value": value, "unit": unit, "method": "Garmin stored estimate", "confidence": "medium"}
        speed = record.get("lactateThresholdSpeed")
        if discipline == "run" and isinstance(speed, (int, float)) and speed > 0:
            pace = round(100 / speed, 1)  # Garmin archive uses 0.1 m/s units.
            if previous.get((discipline, "threshold_pace")) != pace:
                previous[(discipline, "threshold_pace")] = pace
                metrics["threshold_pace"] = {"value": pace, "unit": "s/km", "method": "Converted from Garmin lactateThresholdSpeed", "confidence": "medium"}
        if metrics:
            candidates.append(_candidate(date, discipline, record.get("activityId"), metrics))

    # Running VO2max history and cycling VO2max use different Garmin exports.
    vo2_sources = (
        ("MetricsMaxMetData_*.json", "run", lambda row: str(row.get("sport") or "").upper() == "RUNNING"),
        ("ActivityVo2Max_*.json", "bike", lambda row: str(row.get("sport") or "").upper() == "CYCLING"),
    )
    for pattern, discipline, accepts in vo2_sources:
        last_value = None
        records = sorted(_garmin_records(archive, pattern), key=lambda item: _activity_date(item) or "")
        for record in records:
            value, date = record.get("vo2MaxValue"), _activity_date(record)
            if not date or not accepts(record) or not isinstance(value, (int, float)) or value <= 0 or value == last_value:
                continue
            last_value = value
            candidates.append(_candidate(date, discipline, record.get("activityId"), {
                "vo2max": {"value": value, "unit": "ml/kg/min", "method": "Garmin Firstbeat estimate", "confidence": "medium"}
            }))
    return sorted(candidates, key=lambda item: (item["measured_at"], item["discipline"], item["source_activity_id"]))


def _entry_identity(entry: dict[str, Any]) -> tuple[str, str, str, tuple[tuple[str, float, str], ...]]:
    metrics = tuple(sorted((key, float(value["value"]), value["unit"]) for key, value in entry["metrics"].items()))
    return entry["measured_at"][:10], entry["discipline"], entry["source_activity_id"], metrics


def import_garmin(archive: Path, confirmed: bool, root: Path = ROOT) -> None:
    candidates = garmin_profile_candidates(archive)
    existing = {_entry_identity(entry) for entry in load_entries(root)}
    new = [entry for entry in candidates if _entry_identity(entry) not in existing]
    print(f"Garmin performance changes found: {len(candidates)}")
    print(f"New archive entries: {len(new)}\n")
    for entry in new:
        values = ", ".join(f"{key}={metric['value']} {metric['unit']}" for key, metric in entry["metrics"].items())
        print(f"{entry['measured_at'][:10]}  {entry['discipline']:<4}  {values}  [confidence: medium]")
    if not confirmed:
        print("\nPreview only. Re-run with --confirm to add these entries.")
        return
    for entry in new:
        temporary = root / ".garmin-profile-entry.json"
        temporary.write_text(json.dumps(entry), encoding="utf-8")
        try:
            add_entry(temporary, root)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"\nImported {len(new)} Garmin profile entries.")


def show_current(root: Path = ROOT) -> None:
    current = build_current(load_entries(root))
    disciplines = current["disciplines"]
    if not disciplines:
        print("No performance entries stored yet.")
        return
    for discipline, values in disciplines.items():
        print(f"\n{discipline.upper()}")
        for name, metric in sorted(values["metrics"].items()):
            print(f"  {name}: {metric['value']} {metric['unit']} ({metric['measured_at'][:10]})")
        for system, zone_data in sorted(values["zone_systems"].items()):
            rendered = [f"{zone['name']} {zone['low'] if zone['low'] is not None else ''}-{zone['high'] if zone['high'] is not None else ''} {zone['unit']}" for zone in zone_data["zones"]]
            print(f"  {system}: " + "; ".join(rendered))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="Validate and append a JSON performance entry")
    add.add_argument("file", type=Path)
    sub.add_parser("rebuild", help="Regenerate current.json and history.csv")
    sub.add_parser("show", help="Show the latest known values")
    garmin = sub.add_parser("import-garmin", help="Preview or import historical Garmin performance estimates")
    garmin.add_argument("archive", nargs="?", type=Path, default=DEFAULT_GARMIN_ARCHIVE)
    garmin.add_argument("--confirm", action="store_true", help="Write new append-only entries")
    args = parser.parse_args()
    try:
        if args.command == "add":
            print(f"Added: {add_entry(args.file)}")
        elif args.command == "rebuild":
            current, history = write_outputs()
            print(f"Generated: {current}\nGenerated: {history}")
        elif args.command == "show":
            show_current()
        elif args.command == "import-garmin":
            import_garmin(args.archive, args.confirm)
        return 0
    except ProfileError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
