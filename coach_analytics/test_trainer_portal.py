from pathlib import Path
import datetime as dt
import io

from coach_analytics.trainer_portal import TrainerPortal


ROOT = Path(__file__).resolve().parents[1]


def test_portal_exposes_only_structured_local_workouts():
    portal = TrainerPortal(ROOT)
    programs = portal.programs()
    assert programs
    assert {program["kind"] for program in programs} == {"structured"}
    assert not {"constant", "tabata", "pyramids", "sine", "chaos", "controller", "cadence"} & {program["id"] for program in programs}


def test_workout_profile_covers_full_duration():
    portal = TrainerPortal(ROOT)
    program = portal.programs()[0]
    descriptor = portal._program_index[program["id"]]
    profile = portal._profile(descriptor, 280)
    assert profile[0]["time"] == 0
    assert profile[-1]["time"] == sum(step.duration_seconds for step in descriptor["workout"].steps)
    assert all(point["power"] is None or 0 <= point["power"] <= 600 for point in profile)
    preview = portal.workout_preview(program["id"], 280)
    assert preview["duration_seconds"] == profile[-1]["time"]
    assert preview["step_count"] == len(descriptor["workout"].steps)
    assert preview["effort"] in {"Recovery", "Endurance", "Tempo", "Threshold", "High intensity", "Unstructured"}
    assert preview["maximum_target_power"] is None or preview["maximum_target_power"] >= preview["average_target_power"]


def test_workout_recommendation_prefers_today_then_next_then_latest_previous():
    programs = [
        {"id": "old", "date": "2026-11-01"},
        {"id": "today", "date": "2026-11-03"},
        {"id": "next", "date": "2026-11-05"},
        {"id": "later", "date": "2026-11-12"},
    ]
    choose = TrainerPortal._recommended_program_id
    assert choose(programs, dt.date(2026, 11, 3)) == "today"
    assert choose([programs[0], programs[2], programs[3]], dt.date(2026, 11, 3)) == "next"
    assert choose(programs[:1], dt.date(2026, 11, 3)) == "old"


def test_local_paths_can_be_relative_to_repository():
    assert TrainerPortal._resolve_local_path("games/mario-kart.rvz", ROOT) == ROOT / "games" / "mario-kart.rvz"


def test_controller_event_is_forwarded_to_browser_status():
    class FakeProcess:
        stdout = io.StringIO(
            'CONTROLLER_JSON {"side":"ride","button":"A"}\n'
            'COACH_JSON {"kind":"status","power":123}\n'
        )

        @staticmethod
        def wait():
            return 0

    portal = TrainerPortal(ROOT)
    portal._read_worker(FakeProcess())
    assert portal._session["status"]["controller_event"] == {
        "id": 1,
        "controller": "zwift_ride",
        "button": "A",
    }
