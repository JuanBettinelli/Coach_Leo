import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from pending_activity_uploads import pending_fits, upload_pending


class PendingActivityUploadTests(unittest.TestCase):
    def test_first_run_uploads_recent_fit_once_and_excludes_legacy_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            recent_dir = root / "2026-11-03"
            old_dir = root / "2026-10-20"
            recent_dir.mkdir()
            old_dir.mkdir()
            recent = recent_dir / "recent.fit"
            recent.write_bytes(b"fit")
            (recent_dir / "recent.raw.jsonl").write_text(json.dumps({"data": {"workout_name": "Indoor Ride", "event_id": "event-1"}}) + "\n")
            (old_dir / "old.fit").write_bytes(b"old")
            calls = []

            def upload(path, **kwargs):
                calls.append((path, kwargs))
                return {"id": "i123"}

            result = upload_pending(root, confirmed=True, today=dt.date(2026, 11, 4), upload=upload, verify=lambda path: {"id": "i123"})
            self.assertEqual(1, len(result["uploaded"]))
            self.assertEqual(recent, calls[0][0])
            self.assertEqual("Indoor Ride", calls[0][1]["name"])
            receipt = json.loads((recent_dir / "recent.upload.json").read_text())
            self.assertEqual("i123", receipt["activity_id"])
            self.assertEqual([], pending_fits(root, dt.date(2026, 11, 2)))
            second = upload_pending(root, confirmed=True, today=dt.date(2026, 11, 4), upload=upload, verify=lambda path: {"id": "i123"})
            self.assertEqual([], second["uploaded"])
            self.assertEqual(1, len(calls))


if __name__ == "__main__":
    unittest.main()
