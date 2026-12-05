import datetime as dt
import tempfile
import unittest
from pathlib import Path

from coach_analytics.engine import build_dataset, ensure_runtime_layout, ewma_load, load_focus, load_planned_events, load_season_plan, normalize_activity, pearson, rolling_best, weekly


class EngineTests(unittest.TestCase):
    def test_fresh_clone_builds_empty_dataset_and_runtime_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            layout = ensure_runtime_layout(root)
            self.assertTrue(all(path.is_dir() for path in layout.values()))
            dataset = build_dataset(root)
            self.assertEqual(dataset["activities"], [])
            self.assertEqual(dataset["wellness"], [])
            self.assertEqual(dataset["totals"]["activities"], 0)

    def test_normalize_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "2026" / "2026-01-01_example"
            folder.mkdir(parents=True)
            path = folder / "summary.json"
            activity = normalize_activity(path, {"id": "a1", "start_date_local": "2026-01-01T10:00:00", "type": "VirtualRide", "moving_time": 3600, "distance": 30000, "icu_training_load": 50})
            self.assertEqual(activity["sport"], "Ride")
            self.assertEqual(activity["load"], 50)

    def test_normalize_strava_nested_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "2022" / "2022-06-01_example"
            folder.mkdir(parents=True)
            activity = normalize_activity(folder / "strava_summary.json", {
                "strava_id": "s1", "start_date_local": "2022-06-01T08:00:00",
                "type": "Ride", "name": "Historical ride",
                "data": {"Moving Time": "7200", "Distance": "60000", "Relative Effort": "82", "Average Heart Rate": "142"},
            })
            self.assertEqual(activity["duration_s"], 7200)
            self.assertEqual(activity["distance_m"], 60000)
            self.assertEqual(activity["load"], 82)
            self.assertEqual(activity["load_source"], "Strava Relative Effort")

    def test_load_and_weekly(self):
        activities = [{"date": "2026-01-01", "sport": "Run", "load": 70, "duration_s": 3600, "distance_m": 10000, "elevation_m": 100, "pace_zones": [600, 1800, 1200]}]
        trend = ewma_load(activities)
        self.assertGreater(trend[0]["ctl"], 0)
        self.assertGreater(trend[0]["atl"], trend[0]["ctl"])
        self.assertEqual(weekly(activities)[0]["sessions"], 1)
        self.assertEqual(weekly(activities)[0]["zones_h"], [0.167, 0.5, 0.333, 0.0, 0.0, 0.0, 0.0])
        self.assertEqual(weekly(activities)[0]["unclassified_zone_h"], 0.0)

    def test_weekly_missing_zones_are_unclassified_not_zone_one(self):
        activity = {"date": "2025-01-01", "sport": "Ride", "load": 50, "duration_s": 7200, "distance_m": 50000, "elevation_m": 0}
        result = weekly([activity])[0]
        self.assertEqual(result["zones_h"], [0.0] * 7)
        self.assertEqual(result["unclassified_zone_h"], 2.0)

    def test_load_focus_classifies_training_effect(self):
        activities = [
            {"date": "2026-01-01", "sport": "Ride", "load": 40, "duration_s": 3600, "aerobic_training_effect": 2.0, "anaerobic_training_effect": 0.0},
            {"date": "2026-01-02", "sport": "Run", "load": 60, "duration_s": 3600, "aerobic_training_effect": 3.5, "anaerobic_training_effect": 1.0},
            {"date": "2026-01-03", "sport": "Ride", "load": 30, "duration_s": 1800, "aerobic_training_effect": 2.0, "anaerobic_training_effect": 3.0},
        ]
        self.assertEqual([row["load"] for row in load_focus(activities)["categories"]], [40.0, 60.0, 30.0])

    def test_load_focus_treats_small_upper_zone_share_as_high_aerobic(self):
        activities = [{
            "date": "2026-01-01", "sport": "Run", "load": 80, "duration_s": 3600,
            "pace_zones": [600, 300, 600, 1080, 720, 180, 120],
        }]
        result = load_focus(activities, as_of=dt.date(2026, 1, 1))
        self.assertEqual([row["load"] for row in result["categories"]], [0.0, 80.0, 0.0])

    def test_load_focus_window_ages_on_rest_days(self):
        activities = [{"date": "2026-01-01", "sport": "Ride", "load": 50, "duration_s": 3600}]
        result = load_focus(activities, window_days=28, as_of=dt.date(2026, 1, 29))
        self.assertEqual(result["total"], 0.0)
        self.assertEqual(result["as_of"], "2026-01-29")

    def test_statistics(self):
        result = pearson([(1, 2), (2, 4), (3, 6), (4, 8), (5, 10)])
        self.assertEqual(result["r"], 1.0)
        times = [x * 1000 for x in range(11)]
        self.assertEqual(rolling_best([100.0] * 11, times, 5), 100.0)

    def test_rolling_best_rejects_timestamp_gaps(self):
        values = [200.0] * 5 + [1000.0] + [200.0] * 5
        times = [x * 1000 for x in range(5)] + [100_000] + [200_000 + x * 1000 for x in range(5)]
        self.assertEqual(rolling_best(values, times, 5), 200.0)

    def test_load_planned_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "plans"
            folder.mkdir()
            (folder / "week.json").write_text(
                '{"events":[{"date":"2026-11-02","start_time":"18:00","type":"Run","name":"Z2 run","external_id":"e1","duration_s":3600,"description":"- Easy run 1h Z2 HR"},{"date":"2026-11-03","name":"Calendar note"}]}',
                encoding="utf-8",
            )
            events = load_planned_events(root)
            self.assertEqual(1, len(events))
            self.assertEqual("Run", events[0]["sport"])
            self.assertEqual(3600, events[0]["duration_s"])
            self.assertEqual("week.json", events[0]["source_plan"])

    def test_revised_local_plan_overrides_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "plans"
            folder.mkdir()
            original = '{"events":[{"date":"2026-11-02","type":"Run","name":"Original","external_id":"same-id","description":"- Run 1h"}]}'
            revised = '{"supersedes":"z_original.json","events":[{"date":"2026-11-02","type":"Run","name":"Revised","external_id":"same-id","description":"- Run 45m"}]}'
            (folder / "z_original.json").write_text(original, encoding="utf-8")
            (folder / "a_revised.json").write_text(revised, encoding="utf-8")
            events = load_planned_events(Path(tmp))
            self.assertEqual(1, len(events))
            self.assertEqual("Revised", events[0]["name"])

    def test_load_season_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "plans"
            folder.mkdir()
            (folder / "season.json").write_text(
                '{"plan_id":"season","title":"Annual plan","horizon":{"start":"2026-10-01","end":"2027-09-30"},"phases":[{"id":"base","start":"2026-10-01","end":"2026-12-31","focus":"Aerobic base","hours_range":[8,10]}],"events":[{"date":"2027-09-30","name":"A race","priority":"A"}]}',
                encoding="utf-8",
            )
            plan = load_season_plan(Path(tmp))
            self.assertEqual("Annual plan", plan["title"])
            self.assertEqual("Aerobic base", plan["phases"][0]["focus"])
            self.assertEqual("A race", plan["milestones"][0]["name"])


if __name__ == "__main__":
    unittest.main()
