# Intervals.icu calendar uploader

This local tool validates, previews, uploads, updates and deletes planned workouts in a personal Intervals.icu calendar. It uses native Intervals.icu workout text, so heart-rate, pace and power zones are parsed by Intervals.icu itself.

## One-time setup

Generate an API key in Intervals.icu under **Settings → Developer Settings**. Do not paste the key into a chat or save it in a plan file.

On macOS, save it in Keychain with hidden input:

```sh
python3 intervals_icu_tool/intervals_icu.py setup-key
```

Alternatively, provide it for one terminal session:

```sh
export INTERVALS_ICU_API_KEY='your-key-here'
```

## Plan format

Use `example_week.json` as the template. Required event fields are:

- `date`: `YYYY-MM-DD`
- `type`: `Run`, `Ride`, `Swim`, `WeightTraining`, `Yoga`, `Walk`, `Hike` or `Other`
- `name`
- `description`: native Intervals.icu workout text

Optional fields are `start_time`, `external_id` and `color`. Keep an explicitly assigned `external_id` unchanged when editing a workout. This lets an upload update the existing event instead of creating a duplicate.

## Safe workflow

Validate locally:

```sh
python3 intervals_icu_tool/intervals_icu.py validate intervals_icu_tool/example_week.json
```

Preview an upload without changing Intervals.icu:

```sh
python3 intervals_icu_tool/intervals_icu.py upload intervals_icu_tool/example_week.json
```

Upload or update after reviewing the preview:

```sh
python3 intervals_icu_tool/intervals_icu.py upload intervals_icu_tool/example_week.json --confirm
```

List a calendar range:

```sh
python3 intervals_icu_tool/intervals_icu.py list --from 2026-08-03 --to 2026-08-10
```

Preview and then confirm deletion of one tool-managed event:

```sh
python3 intervals_icu_tool/intervals_icu.py delete codex-sport-2026-08-05-run-heat-z2
python3 intervals_icu_tool/intervals_icu.py delete codex-sport-2026-08-05-run-heat-z2 --confirm
```

## Safety properties

- Upload is preview-only unless `--confirm` is supplied.
- Delete is preview-only unless `--confirm` is supplied.
- The API key is never included in plan files or command output.
- Bulk uploads use `upsert=true` and stable `external_id` values to avoid duplicates.
- Athlete ID `0` scopes requests to the account belonging to the API key.

## Incremental synchronization without entering dates

Preview missing or incomplete data:

```sh
python3 intervals_icu_tool/intervals_icu.py sync
```

Download after reviewing the preview:

```sh
python3 intervals_icu_tool/intervals_icu.py sync --confirm
```

The sync window starts 14 days before the oldest recent activity/wellness download marker. This overlap detects interrupted downloads and late-arriving Garmin data. It compares remote activity IDs with complete local bundles, retries wellness records with no recovery fields, and always refreshes today because steps, hydration and other daily totals are necessarily incomplete before midnight. It also imports previously unseen performance changes from the local Garmin archive. Existing training diaries and historical profile entries are preserved.

Use `--since YYYY-MM-DD` for a one-time audit farther back, or `--lookback-days N` to change the overlap.

## Manually downloading completed activities

Downloads only run when this command is explicitly invoked. A call without
`--confirm` is a read-only preview:

```sh
python3 intervals_icu_tool/intervals_icu.py download \
  --from 2026-08-01 --to 2026-08-05
```

After reviewing the listed activities, confirm the download:

```sh
python3 intervals_icu_tool/intervals_icu.py download \
  --from 2026-08-01 --to 2026-08-05 --confirm
```

The default destination is `AI_Coach/3_Intervals_Download`. Each activity gets
its own directory containing:

- `summary.json`: full Intervals.icu activity metadata and calculated metrics
- `messages.json`: raw post-workout messages/comments
- `intervals_notes.md`: readable description, RPE, feel and messages
- `original.fit.gz` (or original source format): original activity file
- `training_diary.md`: editable diary template that is never overwritten

Re-downloading a date range refreshes Intervals metadata and messages while
preserving the original raw activity file and all text in `training_diary.md`.
The Garmin and Strava bulk-download directories are never modified.

## Importing the Strava archive

Preview the local archive import:

```sh
python3 intervals_icu_tool/intervals_icu.py import-strava
```

Run the import after reviewing the preview:

```sh
python3 intervals_icu_tool/intervals_icu.py import-strava --confirm
```

Each Strava activity is stored by its Berlin local date. The bundle includes
`strava_summary.json`, readable `strava_notes.md`, a persistent
`training_diary.md`, and—when present—the original activity file. Raw files are
hard-linked from the archive, so they use no additional file-data space and the
source archive remains unchanged. If hard-linking is not supported, the tool
falls back to copying that file.

When a later Intervals.icu download contains the same `strava_id`, its metadata,
messages and raw file are added to the existing Strava activity directory. The
training diary is never overwritten.

## Manually downloading wellness data

Wellness downloads are manual, just like activity downloads. Preview a date
range first:

```sh
python3 intervals_icu_tool/intervals_icu.py download-wellness \
  --from 2026-08-01 --to 2026-08-06
```

Then confirm the download:

```sh
python3 intervals_icu_tool/intervals_icu.py download-wellness \
  --from 2026-08-01 --to 2026-08-06 --confirm
```

The files are stored under `3_Intervals_Download/Wellness/YYYY/YYYY-MM-DD/`:

- `wellness.json`: complete Intervals.icu wellness record
- `wellness.md`: readable recovery summary

Available fields can include sleep duration and score, resting heart rate, HRV,
average sleeping heart rate, readiness, stress, fatigue, soreness, weight,
steps, SpO2, hydration, CTL and ATL. Availability depends on what Garmin and
other connected sources have populated in Intervals.icu. Re-downloading a date
range refreshes these generated files.

## Importing wellness data from the Garmin archive

Preview the archive import:

```sh
python3 intervals_icu_tool/intervals_icu.py import-garmin-wellness
```

Confirm it with:

```sh
python3 intervals_icu_tool/intervals_icu.py import-garmin-wellness --confirm
```

Garmin records are added to the same daily wellness directories as Intervals.icu:

- `garmin_wellness.json`: complete daily Garmin records with source provenance
- `garmin_wellness.md`: readable Garmin recovery summary
- `wellness_combined.md`: Garmin and Intervals.icu side by side

The importer includes sleep stages and scores, resting heart rate, HRV health
status, respiration, Training Readiness, Body Battery, all-day stress, steps,
hydration logs and estimated sweat loss when available. Multiple intraday
Training Readiness records are preserved; the latest record is used in the
readable daily summary. The original Garmin archive is never modified.
