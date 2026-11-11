from __future__ import annotations

import argparse
import bisect
import csv
import datetime as dt
import json
import signal
from pathlib import Path
from typing import Any

from .engine import fit_records, load_activities, number, zone_seconds

POWER_RATIOS = (0.55, 0.75, 0.90, 1.05, 1.20, 1.50)
LTHR_RATIOS = (0.80, 0.89, 0.95, 1.00)


def threshold_history(root: Path) -> dict[tuple[str, str], list[tuple[dt.date, float]]]:
    result: dict[tuple[str, str], list[tuple[dt.date, float]]] = {}
    with (root / "performance_profile" / "history.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                date = dt.date.fromisoformat(str(row.get("measured_at") or "")[:10])
                value = float(row["value"])
            except (ValueError, TypeError, KeyError):
                continue
            result.setdefault((str(row.get("discipline")), str(row.get("metric"))), []).append((date, value))
    for values in result.values():
        values.sort()
    return result


def effective_threshold(history: dict[tuple[str, str], list[tuple[dt.date, float]]], discipline: str, metric: str, date: dt.date) -> tuple[dt.date, float] | None:
    values = history.get((discipline, metric), [])
    index = bisect.bisect_right([item[0] for item in values], date) - 1
    return values[index] if index >= 0 else None


def zone_index(value: float, threshold: float, ratios: tuple[float, ...]) -> int:
    return bisect.bisect_left([threshold * ratio for ratio in ratios], value)


def integrate_records(records: list[dict[str, Any]], field: str, threshold: float, ratios: tuple[float, ...], duration_s: float) -> tuple[list[float], float]:
    zones = [0.0] * (len(ratios) + 1)
    covered = 0.0
    for current, following in zip(records, records[1:]):
        stamp, next_stamp, value = number(current.get("timestamp")), number(following.get("timestamp")), number(current.get(field))
        if stamp is None or next_stamp is None or value is None or value <= 0:
            continue
        seconds = (next_stamp - stamp) / 1000
        if seconds <= 0 or seconds > 10:
            continue
        zones[zone_index(value, threshold, ratios)] += seconds
        covered += seconds
    coverage = covered / duration_s if duration_s > 0 else 0.0
    return [round(value, 1) for value in zones], round(min(1.0, coverage), 4)


def reconstruct_activity(activity: dict[str, Any], history: dict[tuple[str, str], list[tuple[dt.date, float]]]) -> dict[str, Any] | None:
    fit_path = Path(str(activity.get("fit_path") or ""))
    if not fit_path.is_file():
        return None
    records = fit_records(fit_path)
    if len(records) < 2:
        return None
    date, sport, duration = dt.date.fromisoformat(activity["date"]), str(activity.get("sport") or ""), float(activity.get("duration_s") or 0)
    discipline = "bike" if sport == "Ride" else "run" if sport == "Run" else "swim" if sport == "Swim" else ""
    if sport == "Ride":
        threshold = effective_threshold(history, "bike", "ftp", date)
        if threshold:
            zones, coverage = integrate_records(records, "power", threshold[1], POWER_RATIOS, duration)
            if sum(zones) >= 300 and coverage >= 0.25:
                return {"power_zones": zones, "coverage": coverage, "method": "FIT power reconstructed with date-effective FTP and Coggan 7-zone model", "threshold": {"metric": "ftp", "value": threshold[1], "date": threshold[0].isoformat()}}
    if discipline:
        threshold = effective_threshold(history, discipline, "lthr", date)
        if threshold:
            zones, coverage = integrate_records(records, "heart_rate", threshold[1], LTHR_RATIOS, duration)
            if sum(zones) >= 300 and coverage >= 0.25:
                return {"hr_zones": zones, "coverage": coverage, "method": "FIT heart rate reconstructed with date-effective sport LTHR and Garmin-style 5-zone model", "threshold": {"metric": "lthr", "value": threshold[1], "date": threshold[0].isoformat()}}
    return None


def write_cache(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconstruct historical time in zones from archived FIT files.")
    parser.add_argument("--confirm", action="store_true", help="Decode FIT files and write the resumable cache")
    parser.add_argument("--force", action="store_true", help="Recalculate activities already present in the cache")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    root, data_dir = args.root.resolve(), args.root.resolve() / "3_Intervals_Download"
    cache_path = data_dir / ".coach_analytics" / "reconstructed_zones.json"
    existing = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"schema": 1, "activities": {}}
    cached = existing.setdefault("activities", {})
    activities = load_activities(data_dir)
    candidates = [a for a in activities if a.get("fit_path") and (a.get("reconstructed_zone_method") or not any(zone_seconds(a.get(key)) for key in ("power_zones", "hr_zones", "pace_zones")))]
    pending = [a for a in candidates if args.force or a["id"] not in cached]
    print(f"Activities: {len(activities)} | missing native zones with FIT: {len(candidates)} | pending: {len(pending)}")
    if not args.confirm:
        print("Preview only. Run with --confirm to reconstruct and cache zone times.")
        return 0
    history, stopped = threshold_history(root), False
    def request_stop(_signum, _frame):
        nonlocal stopped
        stopped = True
        print("\nStop requested; finishing the current activity and saving the checkpoint ...")
    signal.signal(signal.SIGINT, request_stop)
    reconstructed = skipped = 0
    for index, activity in enumerate(pending, 1):
        result = reconstruct_activity(activity, history)
        cached[activity["id"]] = result or {"unavailable": True, "reason": "No applicable historical threshold or insufficient sensor coverage"}
        reconstructed += bool(result); skipped += not bool(result)
        existing["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        write_cache(cache_path, existing)
        print(f"[{index}/{len(pending)}] {activity['date']} {activity['name']}: {'reconstructed' if result else 'unclassified'}")
        if stopped:
            break
    print(f"Saved {cache_path}")
    print(f"Reconstructed: {reconstructed} | still unclassified: {skipped} | cached total: {len(cached)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
