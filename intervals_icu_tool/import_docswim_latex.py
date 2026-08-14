#!/usr/bin/env python3
"""Convert an authorized DocSwim LaTeX table export into pool-specific workouts."""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "4_DocSwim" / "docswim_trainingsplaene.tex"
DEFAULT_CATALOG = ROOT / "workout_catalog"


@dataclass
class SwimRow:
    count: int
    distance: int
    pause: str
    content: str
    intensity: str
    stated_volume: int | None


@dataclass
class SwimPlan:
    source_id: str
    label: str
    title: str
    url: str
    distance: int
    rows: list[SwimRow]

    @property
    def generated_distance(self) -> int:
        return sum(row.count * row.distance for row in self.rows)


def latex_text(value: str) -> str:
    replacements = {
        r"\&": "&", r"\#": "#", r"\%": "%", r"\_": "_",
        r"\textgreater": ">", r"\textless": "<", "~": " ",
    }
    for old, new in replacements.items():
        value = value.replace(old, new)
    value = re.sub(r"\\(?:textbf|textit|emph|texttt)\{([^{}]*)\}", r"\1", value)
    value = value.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", value).strip()


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-")


def split_cells(line: str) -> list[str] | None:
    if not line.rstrip().endswith(r"\\"):
        return None
    cells = [latex_text(cell) for cell in line.rstrip()[:-2].split("&")]
    return cells if len(cells) == 7 else None


def parse_pause(value: str) -> int | None:
    value = value.strip()
    if re.fullmatch(r"\d+", value):
        return int(value)
    match = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", value)
    if match:
        return round((int(match.group(1)) + int(match.group(2))) / 2)
    return None


def parse_distance_from_header(header: str) -> int | None:
    matches = re.findall(r"(\d{1,2})[. ](\d{3})\s*(?:m|Meter)\b", header, flags=re.I)
    return int("".join(matches[-1])) if matches else None


def title_without_distance(header: str) -> str:
    header = header.replace("#", "").strip()
    header = re.sub(r"^\d+\s*:\s*", "", header)
    header = re.sub(r"\s*(?:/|,)\s*\d{1,2}[. ]\d{3}\s*(?:m|Meter)\s*$", "", header, flags=re.I)
    return header.strip(" ,/")


def parse_latex(source: Path) -> list[SwimPlan]:
    text = source.read_text(encoding="utf-8")
    chunks = re.split(r"\\clearpage\s*", text)
    plans: list[SwimPlan] = []
    special_index = 0
    for chunk in chunks:
        header_match = re.search(r"\\section\*\{Trainingsplan (.*?)\}\s*", chunk)
        table_match = re.search(r"\\begin\{longtable\}.*?\\end\{longtable\}", chunk, flags=re.S)
        if not header_match or not table_match:
            continue
        header = latex_text(header_match.group(1))
        number_match = re.match(r"#?(\d+)\s*:", header)
        if number_match:
            number = int(number_match.group(1))
            source_id = f"docswim-{number:03d}"
            label = f"#{number:02d}"
        else:
            special_index += 1
            special_title = re.sub(r"^[„\"]?Special[“\"]?\s*:\s*", "", header, flags=re.I)
            source_id = f"docswim-special-{slugify(special_title)}"
            label = "Special"
        url_match = re.search(r"\\texttt\{(https?://[^}]+)\}", chunk)
        url = latex_text(url_match.group(1)) if url_match else ""

        rows: list[SwimRow] = []
        standalone_notes: list[str] = []
        total: int | None = None
        for raw_line in table_match.group(0).splitlines():
            cells = split_cells(raw_line)
            if not cells:
                continue
            count, distance, pause, content, intensity, volume = cells[0], cells[2], cells[3], cells[4], cells[5], cells[6]
            if "Gesamtumfang" in content:
                if volume.isdigit():
                    total = int(volume)
                continue
            if count.isdigit() and distance.isdigit():
                prefix = " | ".join(standalone_notes)
                standalone_notes.clear()
                full_content = " | ".join(part for part in (prefix, content) if part)
                rows.append(SwimRow(int(count), int(distance), pause, full_content, intensity, int(volume) if volume.isdigit() else None))
            elif content and not content.startswith(("www.", ">>>", "<<<")):
                structural_note = bool(
                    re.search(r"Durchg[aä]nge", content, flags=re.I)
                    or re.fullmatch(r"(?:HAUPT)?BLOCK:?|SERIE:?", content, flags=re.I)
                )
                if rows and not structural_note:
                    rows[-1].content = " | ".join(part for part in (rows[-1].content, content) if part)
                else:
                    standalone_notes.append(content)
        if not rows:
            continue
        declared = total or parse_distance_from_header(header) or sum(row.count * row.distance for row in rows)
        plans.append(SwimPlan(source_id, label, title_without_distance(header), url, declared, rows))
    return plans


def effort_label(intensity: str, content: str) -> str:
    token = intensity.upper().replace(" ", "")
    content_upper = content.upper()
    has_speed = "SA" in token or token == "S"
    if "REKOM" in token and has_speed:
        return "RPE 1-10/10 wechselnd"
    if "REKOM" in token:
        return "RPE 1-2/10"
    if has_speed or re.search(r"\bSPRINT|\bSPURT|\bVOLL", content, flags=re.I):
        return "RPE 9-10/10"
    if "GA2" in token:
        return "RPE 7-8/10" if "GA1" not in token else "RPE 4-8/10"
    if "GA1-2" in token or "GA1>GA2" in token:
        return "RPE 5-7/10"
    if "GA1" in token:
        return "RPE 3-4/10"
    if "TECH" in content.upper() or "TÜ" in content.upper() or intensity.upper() == "T":
        return "RPE 2-3/10"
    if "LOCKER" in content_upper or "AUSSCHWIMMEN" in content_upper:
        return "RPE 1-2/10"
    return "RPE nach Vorgabe"


def safe_instruction(value: str) -> str:
    value = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:m|Meter)\b", r"\1‑m", value, flags=re.I)
    value = re.sub(r"(\d+)\s*(?:Sekunden?|sek)\b", r"\1‑s", value, flags=re.I)
    return value.replace("|", "/").strip(" ,")


def row_lines(row: SwimRow, index: int) -> list[str]:
    instruction = safe_instruction(row.content or "Schwimmen nach Vorgabe")
    intensity = safe_instruction(row.intensity)
    parts = [instruction]
    if intensity:
        parts.append(f"Intensität {intensity}")
    parts.append(effort_label(row.intensity, row.content))
    step = f"- {' | '.join(parts)} {row.distance} meters"
    lowered = row.content.lower()
    if "einschwimmen" in lowered:
        step += " intensity=warmup"
    elif "ausschwimmen" in lowered:
        step += " intensity=cooldown"
    elif "techn" in lowered or "tü" in lowered:
        step += " drill"
    pause_seconds = parse_pause(row.pause)
    if row.count > 1:
        lines = [f"Serie {index} {row.count}x", step]
        if pause_seconds:
            lines.append(f"- Serienpause {pause_seconds}s intensity=rest")
        elif row.pause:
            lines[1] = lines[1].replace(f" {row.distance} meters", f" | Pause {safe_instruction(row.pause)} {row.distance} meters")
        return lines
    lines = [step]
    if pause_seconds:
        lines.append(f"- Pause {pause_seconds}s intensity=rest")
    return lines


def make_workout(plan: SwimPlan, pool_length: int) -> dict:
    description_lines = [f"pool length: {pool_length}m", ""]
    for index, row in enumerate(plan.rows, 1):
        description_lines.extend(row_lines(row, index))
        description_lines.append("")
    generated = plan.generated_distance
    mismatch = generated != plan.distance
    formatted_distance = f"{plan.distance:,}".replace(",", ".")
    name = f"{plan.label}: {plan.title}, Umfang: {formatted_distance} Meter, {pool_length}m"
    notes = [
        f"Authorized LaTeX catalog supplied by the DocSwim owner. {pool_length}m-pool variant.",
        "Rest ranges use their midpoint. Intensity labels are retained and supplemented with estimated RPE cues.",
    ]
    if mismatch:
        notes.append(f"Review flag: visible table rows generate {generated}m, while the source declares {plan.distance}m; complex alternatives or implicit repeats may require manual normalization.")
    workout_id = plan.source_id if pool_length == 50 else f"{plan.source_id}-25m"
    tags = ["docswim", "swim", f"pool-{pool_length}m", "owner-authorized"]
    if mismatch:
        tags.append("needs-review")
    return {
        "schema_version": 1,
        "id": workout_id,
        "type": "Swim",
        "name": name,
        "tags": sorted(tags),
        "goals": [],
        "duration_minutes": None,
        "distance_m": plan.distance,
        "description": "\n".join(description_lines).strip(),
        "notes": " ".join(notes),
        "source_url": plan.url,
        "content_status": "structured_owner_authorized_needs_review" if mismatch else "structured_owner_authorized",
        "generated_distance_m": generated,
    }


def write_catalog(plans: list[SwimPlan], destination: Path, confirm: bool) -> None:
    workouts = [make_workout(plan, pool) for plan in plans for pool in (50, 25)]
    mismatches = [plan for plan in plans if plan.generated_distance != plan.distance]
    print(f"LaTeX plans parsed: {len(plans)}")
    print(f"Pool-specific workouts: {len(workouts)}")
    print(f"Distance-verified plans: {len(plans) - len(mismatches)}")
    print(f"Plans flagged for review: {len(mismatches)}")
    print(f"Destination: {destination}")
    if not confirm:
        print("\nPreview only. Re-run with --confirm to write catalog files.")
        return
    destination.mkdir(parents=True, exist_ok=True)
    preserved = 0
    written = 0
    for workout in workouts:
        path = destination / f"{workout['id']}.json"
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                existing = {}
            if existing.get("content_status") == "structured_user_provided":
                preserved += 1
                continue
        path.write_text(json.dumps(workout, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written += 1
    print(f"\nWrote {written} workout files; preserved {preserved} manually curated files.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--catalog-dir", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    write_catalog(parse_latex(args.source), args.catalog_dir, args.confirm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
