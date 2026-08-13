import json
import tempfile
import unittest
from pathlib import Path

from performance_profile import ProfileError, add_entry, build_current, garmin_profile_candidates, import_garmin, load_entries


class PerformanceProfileTests(unittest.TestCase):
    def entry(self, date, ftp):
        return {"measured_at": date, "discipline": "bike", "source": "test", "metrics": {"ftp": {"value": ftp, "unit": "W"}}, "zones": []}

    def test_history_is_preserved_and_current_uses_latest_metric(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index, (date, ftp) in enumerate((("2026-01-01", 250), ("2026-03-01", 270))):
                source = root / f"source-{index}.json"
                source.write_text(json.dumps(self.entry(date, ftp)))
                add_entry(source, root)
            entries = load_entries(root)
            self.assertEqual([250, 270], [item["metrics"]["ftp"]["value"] for item in entries])
            self.assertEqual(270, build_current(entries)["disciplines"]["bike"]["metrics"]["ftp"]["value"])
            self.assertTrue((root / "history.csv").exists())

    def test_rejects_inconsistent_metric_shape(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "bad.json"
            source.write_text(json.dumps({"measured_at": "2026-01-01", "discipline": "run", "metrics": {"lthr": {"value": 170}}}))
            with self.assertRaises(ProfileError):
                add_entry(source, root)

    def test_garmin_import_is_sport_specific_and_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "garmin"
            data = archive / "DI-Connect-Fitness"
            data.mkdir(parents=True)
            summaries = [
                {"beginTimestamp": 1704067200000, "sportType": "RUNNING", "activityId": 1, "lactateThresholdBpm": 175, "lactateThresholdSpeed": 0.4},
                {"beginTimestamp": 1704153600000, "sportType": "CYCLING", "activityId": 2, "lactateThresholdBpm": 165, "maxFtp": 250},
                {"beginTimestamp": 1704240000000, "sportType": "CYCLING", "activityId": 3, "lactateThresholdBpm": 165, "maxFtp": 250},
            ]
            (data / "athlete_summarizedActivities.json").write_text(json.dumps(summaries))
            candidates = garmin_profile_candidates(archive)
            self.assertEqual(2, len(candidates))
            run = next(item for item in candidates if item["discipline"] == "run")
            bike = next(item for item in candidates if item["discipline"] == "bike")
            self.assertEqual(250.0, run["metrics"]["threshold_pace"]["value"])
            self.assertEqual(250, bike["metrics"]["ftp"]["value"])
            self.assertEqual(12, len(bike["zones"]))
            self.assertTrue(all(zone["confidence"] == "low" for zone in bike["zones"]))
            import_garmin(archive, True, root)
            self.assertEqual(2, len(load_entries(root)))
            import_garmin(archive, True, root)
            self.assertEqual(2, len(load_entries(root)))


if __name__ == "__main__":
    unittest.main()
