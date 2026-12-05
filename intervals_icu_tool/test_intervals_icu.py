import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import intervals_icu


class PlanTests(unittest.TestCase):
    def test_default_storage_paths_follow_repository_location(self):
        repository = Path(intervals_icu.__file__).resolve().parents[1]
        self.assertEqual(repository / "3_Intervals_Download", intervals_icu.DEFAULT_DOWNLOAD_DIR)
        self.assertEqual(repository / "2_Garmin_Bulk_Download", intervals_icu.DEFAULT_GARMIN_ARCHIVE)

    def test_strava_archive_folder_is_discovered_without_account_id(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            export = root / "some-other-export-id"
            export.mkdir()
            (export / "activities.csv").write_text("Activity ID\n", encoding="utf-8")
            self.assertEqual(export, intervals_icu.default_strava_archive(root))

    def test_empty_optional_archive_is_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertFalse(intervals_icu.archive_has_files(root))
            (root / "archive.json").write_text("[]", encoding="utf-8")
            self.assertTrue(intervals_icu.archive_has_files(root))

    def test_example_plan_normalizes(self):
        plan = {
            "events": [
                {
                    "date": "2026-08-05",
                    "start_time": "19:00",
                    "type": "Run",
                    "name": "Heat Run",
                    "description": "- 75m Z2 HR",
                }
            ]
        }
        events, warnings = intervals_icu.normalize_plan(plan)
        self.assertEqual(1, len(events))
        self.assertEqual([], warnings)
        self.assertEqual("Run", events[0]["type"])
        self.assertEqual("2026-08-05T19:00:00", events[0]["start_date_local"])

    def test_swim_meter_steps_are_valid_but_bare_m_remains_minutes(self):
        self.assertEqual([], intervals_icu.validate_description("- 300 meters Z1 Pace"))
        self.assertEqual([], intervals_icu.validate_description("- 150mtr Z2 Pace"))
        self.assertEqual([], intervals_icu.validate_description("- 20s intensity=rest"))

    def test_generated_external_id_is_stable(self):
        event = {
            "date": "2026-08-08",
            "type": "Run",
            "name": "Heat Z2",
            "description": "- 60m Z2 HR",
        }
        first = intervals_icu.stable_external_id(event)
        second = intervals_icu.stable_external_id(dict(event))
        self.assertEqual(first, second)

    def test_catalog_add_search_and_schedule(self):
        workout = {
            "id": "run-threshold-3x10",
            "type": "Run",
            "name": "Threshold 3 x 10 min",
            "tags": ["Threshold", "Intervals"],
            "goals": ["Lactate threshold"],
            "duration_minutes": 55,
            "description": "Main 3x\n- Threshold 10m Z4 HR\n- Recovery 3m Z1 HR",
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.json"
            catalog = root / "catalog"
            source.write_text(json.dumps(workout))
            intervals_icu.add_catalog_workout(source, catalog, False)
            loaded = intervals_icu.load_catalog(catalog)
            self.assertEqual(["intervals", "threshold"], loaded[workout["id"]]["tags"])
            self.assertTrue(intervals_icu.catalog_matches(loaded[workout["id"]], "lactate 3x", "Run", "threshold"))
            self.assertFalse(intervals_icu.catalog_matches(loaded[workout["id"]], "recovery", "Ride", None))
            with patch.object(intervals_icu, "api_request", return_value=[{"id": "e1"}]) as request:
                intervals_icu.schedule_catalog_workout(workout["id"], "2026-08-20", "18:30", catalog, True)
            body = request.call_args.args[2][0]
            self.assertEqual("2026-08-20T18:30:00", body["start_date_local"])
            self.assertEqual("coach-leo-catalog-run-threshold-3x10-2026-08-20-1830", body["external_id"])

    def test_catalog_rejects_duplicate_without_replace(self):
        workout = {"id": "run-easy", "type": "Run", "name": "Easy", "description": "Main\n- Easy 30m Z2 HR"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.json"
            catalog = root / "catalog"
            source.write_text(json.dumps(workout))
            intervals_icu.add_catalog_workout(source, catalog, False)
            with self.assertRaises(intervals_icu.ToolError):
                intervals_icu.add_catalog_workout(source, catalog, False)

    def test_docswim_catalog_parser_preserves_number_title_distance_and_link(self):
        html = '''<p><strong>TRAININGSPLAN #01:</strong> Grundlagen-Fundament (GA1), Umfang: 3.700 Meter <a href="https://docswim.example/1">&gt;&gt;&gt; KLICK</a></p>
        <p><strong>TRAININGSPLAN #190:</strong> KURZSTRECKEN-FOKUS, Tempo und Technik, 3.100m &gt;&gt;&gt; demnächst</p>'''
        workouts = intervals_icu.parse_docswim_catalog(html)
        self.assertEqual(["docswim-001", "docswim-190"], [item["id"] for item in workouts])
        self.assertEqual("#01: Grundlagen-Fundament (GA1), Umfang: 3.700 Meter", workouts[0]["name"])
        self.assertEqual(3700, workouts[0]["distance_m"])
        self.assertEqual("https://docswim.example/1", workouts[0]["source_url"])
        self.assertEqual("external_reference", workouts[0]["content_status"])
        self.assertEqual("upcoming", workouts[1]["content_status"])

    def test_docswim_refresh_preserves_structured_user_steps(self):
        html = '<p><strong>TRAININGSPLAN #01:</strong> Plan, 3.000m <a href="https://example/1">&gt;&gt;&gt; KLICK</a></p>'
        with tempfile.TemporaryDirectory() as temp:
            catalog = Path(temp)
            existing = {
                "id": "docswim-001", "type": "Swim", "name": "#01: Plan, 3.000m, 50m",
                "description": "Main\n- Supplied step 3000m", "tags": ["custom"],
                "goals": ["User goal"], "content_status": "structured_user_provided",
                "notes": "Provided by user", "distance_m": 3000,
            }
            (catalog / "docswim-001.json").write_text(json.dumps(existing))
            with patch.object(intervals_icu, "download_public_text", return_value=html):
                intervals_icu.import_docswim_catalog(catalog, "https://example", True)
            refreshed = json.loads((catalog / "docswim-001.json").read_text())
            self.assertEqual("Main\n- Supplied step 3000m", refreshed["description"])
            self.assertEqual("#01: Plan, 3.000m, 50m", refreshed["name"])
            self.assertEqual(3000, refreshed["distance_m"])
            self.assertEqual("structured_user_provided", refreshed["content_status"])
            self.assertIn("custom", refreshed["tags"])

    def test_structured_docswim_workout_uses_unambiguous_swim_distance_and_rest_syntax(self):
        catalog = intervals_icu.load_catalog(intervals_icu.DEFAULT_CATALOG_DIR)
        workout = catalog["docswim-001"]
        description = workout["description"]
        self.assertEqual("#01: Grundlagen-Fundament (GA1), Umfang: 3.700 Meter, 50m", workout["name"])
        self.assertIn("pool length: 50m", description)
        self.assertIn("Einschwimmen locker | RPE 2-3/10 300 meters", description)
        self.assertIn("Serienpause 25s intensity=rest", description)
        self.assertIn("GA2 zügig-kontrolliert | RPE 7-8/10 50 meters", description)
        self.assertNotIn(" Pace", description)
        self.assertNotRegex(description, r"^- .*\b\d+m\b", msg="Bare m is parsed as minutes by Intervals.icu")
        self.assertNotIn("rest=", description)

        short_course = catalog["docswim-001-25m"]
        self.assertEqual("#01: Grundlagen-Fundament (GA1), Umfang: 3.700 Meter, 25m", short_course["name"])
        self.assertIn("pool length: 25m", short_course["description"])
        self.assertEqual(3700, short_course["distance_m"])

    def test_duplicate_external_id_is_rejected(self):
        event = {
            "date": "2026-08-08",
            "type": "Run",
            "name": "Heat Z2",
            "description": "- 60m Z2 HR",
            "external_id": "same",
        }
        with self.assertRaises(intervals_icu.ToolError):
            intervals_icu.normalize_plan({"events": [event, dict(event)]})

    def test_invalid_date_is_rejected(self):
        event = {
            "date": "08/08/2026",
            "type": "Run",
            "name": "Heat Z2",
            "description": "- 60m Z2 HR",
        }
        with self.assertRaises(intervals_icu.ToolError):
            intervals_icu.normalize_plan({"events": [event]})

    def test_activity_bundle_preserves_diary(self):
        activity = {
            "id": "i123",
            "start_date_local": "2026-08-05T19:00:00",
            "type": "Run",
            "name": "Heat Run",
            "file_type": "fit",
            "description": "Easy and controlled",
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = intervals_icu.write_activity_bundle(
                activity,
                [{"content": "First note"}],
                b"raw-one",
                root,
            )
            diary = folder / "training_diary.md"
            diary.write_text("my permanent diary", encoding="utf-8")
            intervals_icu.write_activity_bundle(
                activity,
                [{"content": "Updated note"}],
                b"raw-two",
                root,
            )
            self.assertEqual("my permanent diary", diary.read_text(encoding="utf-8"))
            self.assertIn("Updated note", (folder / "intervals_notes.md").read_text())
            self.assertEqual(b"raw-one", (folder / "original.fit.gz").read_bytes())

    def test_activity_folder_is_reused_after_remote_name_change(self):
        original = {
            "id": "i-renamed",
            "start_date_local": "2026-08-05T19:00:00",
            "type": "Run",
            "name": "Original name",
        }
        changed = {**original, "name": "Edited in Intervals"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = intervals_icu.write_activity_bundle(original, [], b"raw", root)
            self.assertEqual(folder, intervals_icu.activity_folder(root, changed))
            updated = intervals_icu.write_activity_bundle(changed, [{"content": "New note"}], b"", root)
            self.assertEqual(folder, updated)
            self.assertEqual("Edited in Intervals", json.loads((folder / "summary.json").read_text())["name"])
            self.assertIn("New note", (folder / "intervals_notes.md").read_text())
            self.assertEqual(1, len(list((root / "2026").iterdir())))

    def test_invalid_date_range_is_rejected(self):
        with self.assertRaises(intervals_icu.ToolError):
            intervals_icu.validate_date_range("2026-08-10", "2026-08-01")

    def test_strava_utc_date_is_converted_to_berlin_time(self):
        value = intervals_icu.parse_strava_date("Aug 3, 2026, 4:14:32 PM")
        self.assertEqual("2026-08-03T18:14:32+02:00", value.isoformat())

    def test_intervals_bundle_reuses_matching_strava_folder(self):
        activity = {
            "id": "i123",
            "strava_id": 456,
            "start_date_local": "2026-08-05T19:00:00",
            "type": "Run",
            "name": "Intervals name",
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            strava = root / "2026" / "2026-08-05_strava-456_strava-name"
            strava.mkdir(parents=True)
            folder = intervals_icu.write_activity_bundle(activity, [], b"", root)
            self.assertEqual(strava, folder)
            self.assertTrue((strava / "summary.json").exists())

    def test_raw_import_uses_hardlink_and_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.fit.gz"
            target = root / "target.fit.gz"
            source.write_bytes(b"original")
            self.assertEqual("hardlink", intervals_icu.import_raw_file(source, target))
            self.assertEqual(source.stat().st_ino, target.stat().st_ino)
            source.write_bytes(b"changed")
            self.assertEqual("existing", intervals_icu.import_raw_file(source, target))

    def test_wellness_day_writes_json_and_readable_summary(self):
        day = {
            "id": "2026-08-06",
            "sleepSecs": 22852,
            "sleepScore": 76.0,
            "sleepQuality": 3,
            "restingHR": 43,
            "hrv": 92.0,
            "steps": 2275,
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = intervals_icu.write_wellness_day(day, root)
            self.assertEqual(root / "Wellness" / "2026" / "2026-08-06", folder)
            self.assertEqual(day, json.loads((folder / "wellness.json").read_text()))
            summary = (folder / "wellness.md").read_text()
            self.assertIn("Sleep duration: 6:20 h", summary)
            self.assertIn("Sleep quality: average", summary)
            self.assertIn("HRV rMSSD: 92.0 ms", summary)

    def test_format_duration(self):
        self.assertEqual("7:25 h", intervals_icu.format_duration(26700))
        self.assertEqual("", intervals_icu.format_duration(None))

    def test_sync_start_uses_oldest_marker_with_overlap(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "last_download.json").write_text(json.dumps({"newest": "2026-08-12"}))
            (root / "last_wellness_download.json").write_text(json.dumps({"newest": "2026-08-10"}))
            start = intervals_icu.sync_start_date(root, None, intervals_icu.dt.date(2026, 8, 13), 14)
            self.assertEqual(intervals_icu.dt.date(2026, 7, 27), start)

    def test_sync_start_prefers_last_successful_incremental_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "last_download.json").write_text(json.dumps({"newest": "2026-08-12"}))
            (root / "last_incremental_sync.json").write_text(json.dumps({"newest": "2026-11-11"}))
            start = intervals_icu.sync_start_date(root, None, intervals_icu.dt.date(2026, 11, 12), 14)
            self.assertEqual(intervals_icu.dt.date(2026, 10, 28), start)

    def test_activity_metadata_cache_detects_remote_changes(self):
        activity = {"id": "i1", "start_date_local": "2026-11-01T10:00:00", "type": "Run", "name": "Original", "description": "Easy"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            intervals_icu.write_activity_bundle(activity, [], b"raw", root)
            self.assertFalse(intervals_icu.activity_metadata_changed(activity, root))
            self.assertTrue(intervals_icu.activity_metadata_changed({**activity, "description": "Updated"}, root))

    def test_activity_and_wellness_completeness_detection(self):
        activity = {"id": "i1", "start_date_local": "2026-08-12T10:00:00", "name": "Run"}
        day = {"id": "2026-08-12", "sleepSecs": 25000}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertFalse(intervals_icu.activity_bundle_complete(activity, root))
            folder = intervals_icu.activity_folder(root, activity)
            folder.mkdir(parents=True)
            for name in ("summary.json", "messages.json", "intervals_notes.md", "original.fit.gz"):
                (folder / name).write_text("x")
            self.assertTrue(intervals_icu.activity_bundle_complete(activity, root))
            self.assertTrue(intervals_icu.wellness_record_incomplete(day, root, intervals_icu.dt.date(2026, 8, 13)))
            intervals_icu.write_wellness_day(day, root)
            self.assertFalse(intervals_icu.wellness_record_incomplete(day, root, intervals_icu.dt.date(2026, 8, 13)))
            self.assertTrue(intervals_icu.wellness_record_incomplete(day, root, intervals_icu.dt.date(2026, 8, 12)))

    def test_metadata_only_activity_is_complete_when_original_is_unavailable(self):
        activity = {
            "id": "i2",
            "start_date_local": "2026-08-12T10:00:00",
            "name": "Manual workout",
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = intervals_icu.write_activity_bundle(
                activity, [], b"", root, original_unavailable=True
            )
            marker = json.loads((folder / "no_original_file.json").read_text())
            self.assertEqual("accepted_metadata_only", marker["status"])
            self.assertTrue(intervals_icu.activity_bundle_complete(activity, root))

    def test_garmin_archive_records_are_grouped_and_latest_readiness_is_selected(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "archive"
            connect = archive / "export" / "DI_CONNECT"
            wellness = connect / "DI-Connect-Wellness"
            metrics = connect / "DI-Connect-Metrics"
            aggregator = connect / "DI-Connect-Aggregator"
            for folder in (wellness, metrics, aggregator):
                folder.mkdir(parents=True)
            (wellness / "sample_sleepData.json").write_text(
                json.dumps([{"calendarDate": "2026-08-04", "deepSleepSeconds": 3600}])
            )
            (aggregator / "UDSFile_sample.json").write_text(
                json.dumps([{"calendarDate": "2026-08-04", "currentDayRestingHeartRate": 41}])
            )
            (metrics / "TrainingReadinessDTO_sample.json").write_text(
                json.dumps(
                    [
                        {"calendarDate": "2026-08-04", "timestampLocal": "2026-08-04T08:00:00", "score": 60},
                        {"calendarDate": "2026-08-04", "timestampLocal": "2026-08-04T12:00:00", "score": 75},
                    ]
                )
            )
            days = intervals_icu.garmin_wellness_days(archive)
            self.assertEqual(["2026-08-04"], sorted(days))
            self.assertEqual(41, days["2026-08-04"]["daily_summary"]["currentDayRestingHeartRate"])
            self.assertEqual(75, days["2026-08-04"]["training_readiness_latest"]["score"])

    def test_garmin_wellness_and_intervals_summary_are_combined(self):
        garmin_day = {
            "date": "2026-08-04",
            "sleep": {
                "deepSleepSeconds": 3600,
                "lightSleepSeconds": 14400,
                "remSleepSeconds": 5400,
                "awakeSleepSeconds": 600,
                "sleepScores": {"overallScore": 89},
            },
            "daily_summary": {"currentDayRestingHeartRate": 41},
        }
        intervals_day = {"id": "2026-08-04", "sleepSecs": 23400, "restingHR": 41}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            intervals_icu.write_garmin_wellness_day(garmin_day, root)
            folder = intervals_icu.write_wellness_day(intervals_day, root)
            combined = (folder / "wellness_combined.md").read_text()
            self.assertIn("## Garmin archive", combined)
            self.assertIn("Sleep score: 89", combined)
            self.assertIn("## Intervals.icu", combined)


if __name__ == "__main__":
    unittest.main()
