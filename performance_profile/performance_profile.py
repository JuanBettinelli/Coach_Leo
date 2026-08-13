#!/usr/bin/env python3
"""Maintain an append-only, time-series athlete performance profile."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
ENTRIES = ROOT / "entries"
CURRENT = ROOT / "current.json"
HISTORY = ROOT / "history.csv"
DISCIPLINES = {"bike", "run", "swim", "general"}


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
    args = parser.parse_args()
    try:
        if args.command == "add":
            print(f"Added: {add_entry(args.file)}")
        elif args.command == "rebuild":
            current, history = write_outputs()
            print(f"Generated: {current}\nGenerated: {history}")
        else:
            show_current()
        return 0
    except ProfileError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
