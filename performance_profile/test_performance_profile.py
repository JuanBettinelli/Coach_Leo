import json
import tempfile
import unittest
from pathlib import Path

from performance_profile import ProfileError, add_entry, build_current, load_entries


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


if __name__ == "__main__":
    unittest.main()
