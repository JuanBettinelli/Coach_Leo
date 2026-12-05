from __future__ import annotations

import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import statistics
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Iterable


SPORT_GROUPS = {
    "ride": "Ride", "virtualride": "Ride", "ebikeride": "Ride",
    "run": "Run", "virtualrun": "Run", "trailrun": "Run",
    "swim": "Swim", "openwaterswim": "Swim",
}


def number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def first(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return None


def source_value(data: dict[str, Any], *keys: str) -> Any:
    """Read Intervals JSON keys and Strava bulk-export column names."""
    value = first(data, *keys)
    if value is not None and str(value).strip() != "":
        return value
    nested = data.get("data")
    if isinstance(nested, dict):
        value = first(nested, *keys)
        if value is not None and str(value).strip() != "":
            return value
    return None


def estimated_duration_load(sport: str, duration_s: float) -> float:
    """Low-confidence fallback in TSS-like points per training hour."""
    points_per_hour = {
        "Ride": 45, "Run": 65, "Swim": 55, "WeightTraining": 35,
        "Workout": 35, "Yoga": 15, "Walk": 20, "Hike": 35,
    }
    return round(duration_s / 3600 * points_per_hour.get(sport, 35), 1)


def iso_date(value: Any) -> str | None:
    if not value:
        return None
    text = str(value)[:10]
    try:
        return dt.date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def sport_group(value: Any) -> str:
    key = str(value or "Other").replace("_", "").replace(" ", "").lower()
    return SPORT_GROUPS.get(key, str(value or "Other"))


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def diary_text(folder: Path) -> str:
    parts = []
    for name in ("training_diary.md", "intervals_notes.md", "strava_notes.md"):
        path = folder / name
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            if text and text not in parts:
                parts.append(text)
    return "\n\n".join(parts)


def normalize_activity(path: Path, raw: dict[str, Any]) -> dict[str, Any] | None:
    date = iso_date(source_value(raw, "start_date_local", "start_date", "start_date_export_utc"))
    if not date:
        date = iso_date(path.parent.name)
    if not date:
        return None
    activity_id = str(source_value(raw, "id", "strava_id", "external_id", "Activity ID") or path.parent.name)
    duration = number(source_value(raw, "moving_time", "elapsed_time", "duration", "Moving Time", "Elapsed Time")) or 0
    distance = number(source_value(raw, "distance", "icu_distance", "Distance")) or 0
    sport = sport_group(source_value(raw, "type", "sport", "activity_type", "Activity Type"))
    load = number(source_value(raw, "icu_training_load", "training_load", "tss", "hr_load", "pace_load", "power_load"))
    if load is not None:
        load_source, load_confidence = "Intervals.icu training load", "high"
    else:
        load = number(source_value(raw, "Relative Effort"))
        if load is not None:
            load_source, load_confidence = "Strava Relative Effort", "medium"
        else:
            load = number(source_value(raw, "Perceived Relative Effort"))
            if load is not None:
                load_source, load_confidence = "Strava perceived relative effort", "low"
            else:
                load = estimated_duration_load(sport, duration)
                load_source, load_confidence = "duration and sport estimate", "low"
    activity = {
        "id": activity_id,
        "date": date,
        "start": source_value(raw, "start_date_local", "start_date", "start_date_export_utc"),
        "name": str(source_value(raw, "name", "title", "Activity Name") or path.parent.name),
        "sport": sport,
        "sub_type": source_value(raw, "sub_type"),
        "duration_s": duration,
        "distance_m": distance,
        "elevation_m": number(source_value(raw, "total_elevation_gain", "elevation_gain", "Elevation Gain")),
        "load": load,
        "load_source": load_source,
        "load_confidence": load_confidence,
        "intensity": number(source_value(raw, "icu_intensity", "intensity", "Intensity")),
        "avg_hr": number(source_value(raw, "average_heartrate", "avg_hr", "Average Heart Rate")),
        "max_hr": number(source_value(raw, "max_heartrate", "max_hr", "Max Heart Rate")),
        "avg_power": number(source_value(raw, "icu_average_watts", "average_watts", "avg_power", "Average Watts")),
        "weighted_power": number(source_value(raw, "icu_weighted_avg_watts", "weighted_average_watts", "normalized_power")),
        "max_power": number(source_value(raw, "max_watts", "max_power", "p_max", "Max Watts")),
        "avg_speed": number(source_value(raw, "average_speed", "avg_speed", "Average Speed")),
        "avg_cadence": number(source_value(raw, "average_cadence", "avg_cadence", "Average Cadence")),
        "calories": number(source_value(raw, "calories", "Calories")),
        "decoupling": number(raw.get("decoupling")),
        "efficiency": number(first(raw, "icu_efficiency_factor", "efficiency_factor")),
        "variability": number(first(raw, "icu_variability_index", "variability_index")),
        "rpe": number(source_value(raw, "icu_rpe", "perceived_exertion", "session_rpe", "Perceived Exertion")),
        "feel": number(raw.get("feel")),
        "ftp": number(first(raw, "icu_ftp", "icu_pm_ftp", "icu_rolling_ftp")),
        "lthr": number(raw.get("lthr")),
        "threshold_pace": number(raw.get("threshold_pace")),
        "hr_zones": first(raw, "icu_hr_zone_times", "hr_zone_times"),
        "power_zones": first(raw, "icu_zone_times", "power_zone_times"),
        "pace_zones": first(raw, "pace_zone_times", "gap_zone_times"),
        "hr_zone_boundaries": source_value(raw, "icu_hr_zones", "hr_zones"),
        "power_zone_boundaries": source_value(raw, "icu_power_zones", "power_zones"),
        "pace_zone_boundaries": source_value(raw, "pace_zones", "gap_zones"),
        "interval_summary": source_value(raw, "interval_summary"),
        "pool_length": number(source_value(raw, "pool_length", "Pool Length")),
        "temperature": number(source_value(raw, "average_temp", "average_weather_temp", "Average Temperature")),
        "device": source_value(raw, "device_name", "device"),
        "vertical_oscillation": number(source_value(raw, "average_vertical_oscillation")),
        "vertical_ratio": number(source_value(raw, "average_vertical_ratio")),
        "stance_time": number(source_value(raw, "average_stance_time")),
        "stance_balance": number(source_value(raw, "average_stance_time_balance")),
        "step_length": number(source_value(raw, "average_step_length", "average_stride")),
        "leg_spring_stiffness": number(source_value(raw, "average_leg_spring_stiffness")),
        "impact_loading_rate": number(source_value(raw, "average_impact_loading_rate")),
        "aerobic_training_effect": number(source_value(raw, "aerobic_training_effect")),
        "anaerobic_training_effect": number(source_value(raw, "anaerobic_training_effect")),
        "diary": diary_text(path.parent),
        "source_path": str(path.relative_to(path.parents[2])) if len(path.parents) > 2 else str(path),
    }
    original = next(iter(sorted(path.parent.glob("*original*.fit*"))), None)
    activity["fit_path"] = str(original) if original else None
    return activity


def load_activities(data_dir: Path) -> list[dict[str, Any]]:
    reconstructed = read_json(data_dir / ".coach_analytics" / "reconstructed_zones.json") or {}
    reconstructed = reconstructed.get("activities", {}) if isinstance(reconstructed, dict) else {}
    candidates = list(data_dir.rglob("summary.json")) + list(data_dir.rglob("strava_summary.json"))
    by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for path in candidates:
        raw = read_json(path)
        if not isinstance(raw, dict):
            continue
        activity = normalize_activity(path, raw)
        if not activity:
            continue
        cached = reconstructed.get(activity["id"])
        if isinstance(cached, dict):
            if not zone_seconds(activity.get("power_zones")) and zone_seconds(cached.get("power_zones")):
                activity["power_zones"] = cached["power_zones"]
                activity["reconstructed_zone_method"] = cached.get("method")
                activity["reconstructed_zone_coverage"] = cached.get("coverage")
            if not zone_seconds(activity.get("hr_zones")) and zone_seconds(cached.get("hr_zones")):
                activity["hr_zones"] = cached["hr_zones"]
                activity["reconstructed_zone_method"] = cached.get("method")
                activity["reconstructed_zone_coverage"] = cached.get("coverage")
        key = (activity["date"], activity["sport"], str(activity["id"]))
        previous = by_key.get(key)
        if previous is None or path.name == "summary.json":
            by_key[key] = activity
    return sorted(by_key.values(), key=lambda item: (item["date"], item.get("start") or ""))


def ensure_runtime_layout(root: Path) -> dict[str, Path]:
    """Create clone-local runtime folders that are intentionally absent from Git."""
    paths = {
        "strava_archive": root / "1_Strava_Bulk_Download",
        "garmin_archive": root / "2_Garmin_Bulk_Download",
        "dataset": root / "3_Intervals_Download",
        "recordings": root / "Indoor_Trainer_Game_Controlles" / "recordings",
        "plans": root / "plans",
        "catalog": root / "workout_catalog",
        "performance_entries": root / "performance_profile" / "entries",
    }
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    return paths


def load_wellness(data_dir: Path) -> list[dict[str, Any]]:
    days = []
    for path in sorted((data_dir / "Wellness").rglob("wellness.json")):
        raw = read_json(path)
        if not isinstance(raw, dict):
            continue
        date = iso_date(raw.get("id") or path.parent.name)
        if not date:
            continue
        days.append({
            "date": date,
            "sleep_h": (number(raw.get("sleepSecs")) or 0) / 3600 if raw.get("sleepSecs") is not None else None,
            "sleep_score": number(raw.get("sleepScore")),
            "resting_hr": number(raw.get("restingHR")),
            "hrv": number(raw.get("hrv")),
            "readiness": number(raw.get("readiness")),
            "fatigue": number(raw.get("fatigue")),
            "soreness": number(raw.get("soreness")),
            "stress": number(raw.get("stress")),
            "mood": number(raw.get("mood")),
            "motivation": number(raw.get("motivation")),
            "weight": number(raw.get("weight")),
            "steps": number(raw.get("steps")),
            "ctl_remote": number(raw.get("ctl")),
            "atl_remote": number(raw.get("atl")),
        })
    return days


def ewma_load(activities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not activities:
        return []
    start = dt.date.fromisoformat(activities[0]["date"])
    end = max(dt.date.today(), dt.date.fromisoformat(activities[-1]["date"]))
    loads = defaultdict(float)
    sport_loads: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for activity in activities:
        load = activity.get("load")
        if load is not None:
            loads[activity["date"]] += load
            sport_loads[activity["sport"]][activity["date"]] += load
    ctl = atl = 0.0
    sport_state = defaultdict(lambda: [0.0, 0.0])
    result = []
    day = start
    while day <= end:
        key = day.isoformat()
        load = loads[key]
        ctl += (load - ctl) * (1 - math.exp(-1 / 42))
        atl += (load - atl) * (1 - math.exp(-1 / 7))
        row = {"date": key, "load": round(load, 2), "ctl": round(ctl, 2), "atl": round(atl, 2), "form": round(ctl - atl, 2), "sports": {}}
        for sport in sorted(sport_loads):
            state = sport_state[sport]
            value = sport_loads[sport][key]
            state[0] += (value - state[0]) * (1 - math.exp(-1 / 42))
            state[1] += (value - state[1]) * (1 - math.exp(-1 / 7))
            row["sports"][sport] = {"load": round(value, 2), "ctl": round(state[0], 2), "atl": round(state[1], 2)}
        result.append(row)
        day += dt.timedelta(days=1)
    return result


def weekly(activities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[tuple[int, int], dict[str, Any]] = {}
    for activity in activities:
        date = dt.date.fromisoformat(activity["date"])
        year, week, _ = date.isocalendar()
        key = (year, week)
        monday = date - dt.timedelta(days=date.weekday())
        row = buckets.setdefault(key, {"date": monday.isoformat(), "duration_h": 0.0, "distance_km": 0.0, "load": 0.0, "elevation_m": 0.0, "sessions": 0, "sports": {}, "zones_h": [0.0] * 7, "unclassified_zone_h": 0.0})
        row["duration_h"] += activity["duration_s"] / 3600
        row["distance_km"] += activity["distance_m"] / 1000
        row["load"] += activity.get("load") or 0
        row["elevation_m"] += activity.get("elevation_m") or 0
        row["sessions"] += 1
        sport = row["sports"].setdefault(activity["sport"], {"duration_h": 0.0, "distance_km": 0.0, "load": 0.0, "sessions": 0})
        sport["duration_h"] += activity["duration_s"] / 3600
        sport["distance_km"] += activity["distance_m"] / 1000
        sport["load"] += activity.get("load") or 0
        sport["sessions"] += 1
        zones = preferred_activity_zones(activity)
        if zones:
            for index, seconds in enumerate(zones[:7]):
                row["zones_h"][index] += seconds / 3600
        else:
            row["unclassified_zone_h"] += activity["duration_s"] / 3600
    for row in buckets.values():
        for field in ("duration_h", "distance_km", "load", "elevation_m"):
            row[field] = round(row[field], 2)
        for sport in row["sports"].values():
            for field in ("duration_h", "distance_km", "load"):
                sport[field] = round(sport[field], 2)
        row["zones_h"] = [round(value, 3) for value in row["zones_h"]]
        row["unclassified_zone_h"] = round(row["unclassified_zone_h"], 3)
    return [buckets[key] for key in sorted(buckets)]


def zone_seconds(value: Any) -> list[float]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        raw = item.get("seconds", item.get("time", 0)) if isinstance(item, dict) else item
        result.append(max(0.0, number(raw) or 0.0))
    return result


def preferred_activity_zones(activity: dict[str, Any]) -> list[float]:
    """Pick one zone system per activity so time is never counted twice."""
    sport = str(activity.get("sport") or "")
    order = ("power_zones", "hr_zones", "pace_zones") if sport == "Ride" else (("pace_zones", "hr_zones", "power_zones") if sport in {"Run", "Swim"} else ("hr_zones", "power_zones", "pace_zones"))
    for key in order:
        zones = zone_seconds(activity.get(key))
        if sum(zones) > 0:
            return zones
    return []


def load_focus(
    activities: list[dict[str, Any]],
    window_days: int = 28,
    as_of: dt.date | None = None,
) -> dict[str, Any]:
    """Estimate load focus from local load, training effect and zone distribution."""
    if not activities:
        return {"window_days": window_days, "as_of": None, "total": 0, "categories": [], "method": "Coach Leo estimate"}
    # The rolling window must continue to age on rest days. Callers rebuilding
    # historical snapshots can still supply their own reference date.
    as_of = as_of or max(dt.date.fromisoformat(activity["date"]) for activity in activities)
    start = as_of - dt.timedelta(days=window_days - 1)
    totals = {"low_aerobic": 0.0, "high_aerobic": 0.0, "anaerobic": 0.0}
    for activity in activities:
        date = dt.date.fromisoformat(activity["date"])
        if not start <= date <= as_of:
            continue
        load = max(0.0, number(activity.get("load")) or 0.0)
        aerobic = number(activity.get("aerobic_training_effect"))
        anaerobic = number(activity.get("anaerobic_training_effect"))
        zones = preferred_activity_zones(activity)
        high_fraction = sum(zones[3:5]) / sum(zones) if sum(zones) else 0.0
        anaerobic_fraction = sum(zones[5:]) / sum(zones) if sum(zones) else 0.0
        has_training_effect = aerobic is not None or anaerobic is not None
        if anaerobic is not None and anaerobic >= 2.5 and anaerobic >= (aerobic or 0):
            category = "anaerobic"
        elif aerobic is not None and aerobic >= 3.0:
            category = "high_aerobic"
        elif not has_training_effect and anaerobic_fraction >= 0.12 and anaerobic_fraction > high_fraction:
            # A few seconds above a zone boundary do not make an entire session
            # anaerobic. Without Garmin Training Effect, require a substantial,
            # dominant Z6/Z7 contribution before assigning all load here.
            category = "anaerobic"
        elif not has_training_effect and (high_fraction >= 0.18 or anaerobic_fraction >= 0.03):
            category = "high_aerobic"
        else:
            category = "low_aerobic"
        totals[category] += load
    total = sum(totals.values())
    fractions = {"low_aerobic": (0.30, 0.50), "high_aerobic": (0.35, 0.55), "anaerobic": (0.10, 0.25)}
    labels = {"low_aerobic": "Low aerobic", "high_aerobic": "High aerobic", "anaerobic": "Anaerobic"}
    return {"window_days": window_days, "as_of": as_of.isoformat(), "total": round(total, 1), "categories": [{"id": key, "label": labels[key], "load": round(value, 1), "recommended_min": round(total * fractions[key][0], 1), "recommended_max": round(total * fractions[key][1], 1)} for key, value in totals.items()], "method": "Coach Leo estimate from 28-day training load; Garmin Training Effect when available, otherwise conservative time-in-zone classification"}


def pearson(pairs: Iterable[tuple[float | None, float | None]]) -> dict[str, Any]:
    clean = [(x, y) for x, y in pairs if x is not None and y is not None]
    if len(clean) < 5:
        return {"r": None, "n": len(clean)}
    xs, ys = zip(*clean)
    mx, my = statistics.mean(xs), statistics.mean(ys)
    numerator = sum((x - mx) * (y - my) for x, y in clean)
    denominator = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return {"r": round(numerator / denominator, 3) if denominator else None, "n": len(clean)}


def correlations(wellness: list[dict[str, Any]], trend: list[dict[str, Any]]) -> list[dict[str, Any]]:
    trend_by_date = {row["date"]: row for row in trend}
    fields = ("sleep_h", "sleep_score", "resting_hr", "hrv", "readiness", "fatigue", "stress")
    result = []
    for field in fields:
        pairs = [(day.get(field), trend_by_date.get(day["date"], {}).get("load")) for day in wellness]
        value = pearson(pairs)
        result.append({"metric": field, **value, "target": "same_day_load"})
    return result


def load_profile(root: Path) -> dict[str, Any]:
    data = read_json(root / "performance_profile" / "current.json")
    return data if isinstance(data, dict) else {}


def load_profile_history(root: Path) -> list[dict[str, Any]]:
    path = root / "performance_profile" / "history.csv"
    if not path.exists():
        return []
    rows = []
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                value = number(row.get("value"))
                date = iso_date(row.get("measured_at"))
                if value is None or not date:
                    continue
                rows.append({
                    "date": date,
                    "measured_at": row.get("measured_at"),
                    "discipline": row.get("discipline") or "general",
                    "metric": row.get("metric") or "unknown",
                    "value": value,
                    "unit": row.get("unit") or "",
                    "method": row.get("method") or "",
                    "confidence": row.get("confidence") or "unknown",
                    "source": row.get("source") or "",
                    "source_activity_id": row.get("source_activity_id") or "",
                })
    except OSError:
        return []
    return sorted(rows, key=lambda row: (row["date"], row["discipline"], row["metric"]))


def load_zone_history(root: Path) -> list[dict[str, Any]]:
    snapshots = []
    entries_dir = root / "performance_profile" / "entries"
    for path in sorted(entries_dir.glob("*.json")):
        entry = read_json(path)
        if not isinstance(entry, dict) or not isinstance(entry.get("zones"), list):
            continue
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for zone in entry["zones"]:
            if not isinstance(zone, dict) or not zone.get("system"):
                continue
            grouped[str(zone["system"])].append({
                "name": zone.get("name"),
                "low": number(zone.get("low")),
                "high": number(zone.get("high")),
                "unit": zone.get("unit") or "",
                "method": zone.get("method") or "",
                "confidence": zone.get("confidence") or "unknown",
            })
        for system, zones in grouped.items():
            date = iso_date(entry.get("measured_at"))
            if date and zones:
                snapshots.append({
                    "date": date,
                    "measured_at": entry.get("measured_at"),
                    "discipline": entry.get("discipline") or "general",
                    "system": system,
                    "source": entry.get("source") or "",
                    "source_activity_id": entry.get("source_activity_id") or "",
                    "zones": zones,
                })
    return sorted(snapshots, key=lambda row: (row["date"], row["discipline"], row["system"]))


def load_planned_events(root: Path) -> list[dict[str, Any]]:
    """Load the local Coach Leo plans that are also used for Intervals uploads.

    Plan files are an append-only archive. If a revised plan reuses an external_id,
    the most recently modified local file is authoritative for that workout.
    """
    plan_dir = root / "plans"
    plans = [(path, read_json(path)) for path in plan_dir.glob("*.json")]
    plans.sort(key=lambda item: (bool(item[1].get("supersedes")) if isinstance(item[1], dict) else False, item[0].stat().st_mtime_ns, item[0].name))
    by_id: dict[str, dict[str, Any]] = {}
    for path, payload in plans:
        events = payload.get("events", []) if isinstance(payload, dict) else []
        for index, event in enumerate(events):
            if not isinstance(event, dict) or not event.get("type") or not event.get("description"):
                continue
            date = iso_date(event.get("date") or event.get("start_date_local") or event.get("start_date"))
            if not date:
                continue
            start_time = str(event.get("start_time") or "00:00")
            start = f"{date}T{start_time}"
            event_id = str(event.get("external_id") or f"{path.stem}-{date}-{index}")
            duration_s = number(first(event, "duration_s", "duration", "elapsed_time"))
            by_id[event_id] = {
                "id": event_id,
                "external_id": event.get("external_id"),
                "date": date,
                "start": start,
                "name": str(event.get("name") or "Planned workout"),
                "sport": sport_group(event.get("type")),
                "duration_s": duration_s,
                "distance_m": number(first(event, "distance_m", "distance")),
                "load": number(first(event, "icu_training_load", "training_load", "load")),
                "description": str(event.get("description") or ""),
                "color": event.get("color"),
                "source_plan": path.name,
            }
    return sorted(by_id.values(), key=lambda row: (row["start"], row["name"]))


def load_season_plan(root: Path) -> dict[str, Any] | None:
    """Load the latest structured long-term plan for the calendar roadmap."""
    candidates = []
    for path in (root / "plans").glob("*.json"):
        payload = read_json(path)
        if isinstance(payload, dict) and isinstance(payload.get("phases"), list) and payload.get("horizon"):
            candidates.append((path.stat().st_mtime_ns, path, payload))
    if not candidates:
        return None
    _mtime, path, payload = max(candidates, key=lambda item: (item[0], item[1].name))
    phases = []
    for phase in payload.get("phases", []):
        if not isinstance(phase, dict) or not iso_date(phase.get("start")) or not iso_date(phase.get("end")):
            continue
        phases.append({
            "id": str(phase.get("id") or f"phase-{len(phases)}"),
            "start": iso_date(phase.get("start")),
            "end": iso_date(phase.get("end")),
            "focus": str(phase.get("focus") or ""),
            "hours_range": phase.get("hours_range"),
            "run_km_range": phase.get("run_km_range"),
            "intensity": phase.get("intensity"),
            "condition": phase.get("condition"),
            "priority": phase.get("priority"),
            "adaptive": bool(phase.get("adaptive")),
        })
    milestones = []
    for index, event in enumerate(payload.get("events", [])):
        if not isinstance(event, dict) or not event.get("name"):
            continue
        milestones.append({
            "id": f"season-milestone-{index}",
            "name": str(event["name"]),
            "date": event.get("date"),
            "start": event.get("start"),
            "end": event.get("end"),
            "window": event.get("window"),
            "type": event.get("type"),
            "priority": event.get("priority"),
            "status": event.get("status"),
            "distance_km": number(event.get("distance_km")),
            "rule": event.get("rule"),
        })
    return {
        "id": payload.get("plan_id") or path.stem,
        "title": payload.get("title") or path.stem,
        "status": payload.get("status"),
        "last_reviewed": payload.get("last_reviewed"),
        "horizon": payload.get("horizon"),
        "priorities": payload.get("priorities", []),
        "phases": phases,
        "milestones": milestones,
        "testing": payload.get("testing", []),
        "source_plan": path.name,
    }


def build_dataset(root: Path) -> dict[str, Any]:
    data_dir = ensure_runtime_layout(root)["dataset"]
    activities = load_activities(data_dir)
    wellness = load_wellness(data_dir)
    trend = ewma_load(activities)
    totals = {
        "activities": len(activities),
        "duration_h": round(sum(a["duration_s"] for a in activities) / 3600, 1),
        "distance_km": round(sum(a["distance_m"] for a in activities) / 1000, 1),
        "load": round(sum((a.get("load") or 0) for a in activities), 1),
        "first_date": activities[0]["date"] if activities else None,
        "last_date": activities[-1]["date"] if activities else None,
    }
    return {
        "schema": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "totals": totals,
        "activities": activities,
        "wellness": wellness,
        "trend": trend,
        "weekly": weekly(activities),
        "load_focus": load_focus(activities, as_of=dt.datetime.now().astimezone().date()),
        "correlations": correlations(wellness, trend),
        "performance_profile": load_profile(root),
        "performance_history": load_profile_history(root),
        "zone_history": load_zone_history(root),
        "planned_events": load_planned_events(root),
        "season_plan": load_season_plan(root),
    }


def write_cache(root: Path) -> Path:
    private_dir = root / "3_Intervals_Download" / ".coach_analytics"
    private_dir.mkdir(parents=True, exist_ok=True)
    target = private_dir / "dataset.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(build_dataset(root), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(target)
    return target


def fit_messages(path: Path, message_type: str) -> list[dict[str, Any]]:
    try:
        from fit_tool.fit_file import FitFile
    except ImportError:
        return []
    try:
        raw = path.read_bytes()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        fit = FitFile.from_bytes(raw, allow_trailing_bytes=True)
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for record in fit.records:
        values = record.to_row()
        if len(values) < 4 or values[0] != "Data" or values[2] != message_type:
            continue
        item: dict[str, Any] = {}
        for index in range(3, len(values) - 2, 3):
            key, value = values[index], values[index + 1]
            parsed = number(value)
            item[str(key)] = parsed if parsed is not None else value
        rows.append(item)
    return rows


def fit_records(path: Path) -> list[dict[str, float]]:
    rows = [row for row in fit_messages(path, "record") if number(row.get("timestamp")) is not None]
    return sorted(rows, key=lambda row: row["timestamp"])


def fit_laps(path: Path) -> list[dict[str, Any]]:
    laps = []
    for index, row in enumerate(fit_messages(path, "lap"), 1):
        laps.append({
            "lap": index,
            "start": number(row.get("start_time")),
            "duration_s": number(first(row, "total_timer_time", "total_elapsed_time")),
            "distance_m": number(row.get("total_distance")),
            "avg_hr": number(row.get("avg_heart_rate")),
            "max_hr": number(row.get("max_heart_rate")),
            "avg_power": number(row.get("avg_power")),
            "normalized_power": number(row.get("normalized_power")),
            "max_power": number(row.get("max_power")),
            "avg_speed": number(first(row, "enhanced_avg_speed", "avg_speed")),
            "max_speed": number(first(row, "enhanced_max_speed", "max_speed")),
            "avg_cadence": number(first(row, "avg_cadence", "avg_running_cadence")),
            "ascent_m": number(row.get("total_ascent")),
            "calories": number(row.get("total_calories")),
        })
    return laps


def best_splits(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not records:
        return []
    times = [number(row.get("timestamp")) for row in records]
    power = [number(row.get("power")) for row in records]
    hr = [number(row.get("heart_rate")) for row in records]
    speed = [number(first(row, "enhanced_speed", "speed")) for row in records]
    cadence = [number(row.get("cadence")) for row in records]
    result = []
    total_seconds = max(0, (times[-1] - times[0]) / 1000) if times else 0
    for duration in (60, 300, 600, 1200):
        if duration <= total_seconds:
            result.append({
                "type": "time", "range": duration,
                "speed": rolling_best(speed, times, duration),
                "hr": rolling_best(hr, times, duration),
                "power": rolling_best(power, times, duration),
                "cadence": rolling_best(cadence, times, duration),
            })
    distance_rows = [(i, number(row.get("distance"))) for i, row in enumerate(records) if number(row.get("distance")) is not None]
    for target in (1000, 5000, 10000):
        best = None
        left = 0
        for right in range(len(distance_rows)):
            while left < right and distance_rows[right][1] - distance_rows[left][1] >= target:
                i0, i1 = distance_rows[left][0], distance_rows[right][0]
                elapsed = (times[i1] - times[i0]) / 1000
                if elapsed > 0 and (best is None or elapsed < best[0]):
                    best = (elapsed, i0, i1)
                left += 1
        if best:
            elapsed, i0, i1 = best
            average = lambda values: round(statistics.mean(v for v in values[i0:i1 + 1] if v is not None), 2) if any(v is not None for v in values[i0:i1 + 1]) else None
            result.append({"type": "distance", "range": target, "elapsed_s": round(elapsed, 1), "speed": round(target / elapsed, 3), "hr": average(hr), "power": average(power), "cadence": average(cadence)})
    return result


def rolling_best(values: list[float | None], times: list[float], duration: int, maximize: bool = True) -> float | None:
    if len(values) < 2 or duration <= 0:
        return None
    # FIT records are normally 1 Hz but can contain duplicates, pauses and large
    # timestamp discontinuities. Collapse to seconds and require 90% coverage so
    # a gap cannot leak stale samples into a best-effort window.
    samples: dict[int, float] = {}
    for stamp, value in zip(times, values):
        if value is not None:
            samples[round(stamp / 1000)] = value
    window: deque[tuple[int, float]] = deque()
    total = 0.0
    best = None
    for second, value in sorted(samples.items()):
        window.append((second, value))
        total += value
        first_second = second - duration + 1
        while window and window[0][0] < first_second:
            total -= window.popleft()[1]
        coverage = len(window)
        span = second - window[0][0] + 1
        if span >= duration and coverage >= duration * 0.9:
            avg = total / coverage
            if best is None or (avg > best if maximize else avg < best):
                best = avg
    return round(best, 2) if best is not None else None


def activity_detail(activity: dict[str, Any]) -> dict[str, Any]:
    result = dict(activity)
    path = Path(activity["fit_path"]) if activity.get("fit_path") else None
    records = fit_records(path) if path and path.exists() else []
    if not records:
        result["streams_available"] = False
        result["best_efforts"] = {}
        result["laps"] = []
        result["best_splits"] = []
        return result
    times = [row["timestamp"] for row in records]
    bounded = lambda value, low, high: value if value is not None and low <= value <= high else None
    power = [bounded(number(row.get("power")), 0, 3000) for row in records]
    hr = [bounded(number(row.get("heart_rate")), 20, 250) for row in records]
    speed = [bounded(number(first(row, "enhanced_speed", "speed")), 0, 50) for row in records]
    cadence = [number(first(row, "cadence", "fractional_cadence")) for row in records]
    durations = (5, 15, 30, 60, 300, 600, 1200, 3600)
    result["streams_available"] = True
    result["best_efforts"] = {
        "power": [{"seconds": d, "value": rolling_best(power, times, d)} for d in durations],
        "heart_rate": [{"seconds": d, "value": rolling_best(hr, times, d)} for d in durations],
        "speed": [{"seconds": d, "value": rolling_best(speed, times, d)} for d in durations],
    }
    result["laps"] = fit_laps(path)
    result["best_splits"] = best_splits(records)
    stride = max(1, len(records) // 1200)
    result["streams"] = [
        {"t": round((row["timestamp"] - times[0]) / 1000), "power": number(row.get("power")), "hr": number(row.get("heart_rate")), "speed": number(first(row, "enhanced_speed", "speed")), "cadence": number(row.get("cadence")), "altitude": number(first(row, "enhanced_altitude", "altitude")), "temperature": number(row.get("temperature")), "distance": number(row.get("distance")), "lat": number(row.get("position_lat")), "lon": number(row.get("position_long"))}
        for row in records[::stride]
    ]
    return result
