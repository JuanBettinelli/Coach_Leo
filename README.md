# Coach Leo

> **Privacy:** Personal calendar events, season plans and generated athlete performance history are local-only. Git ignores `plans/*`, `performance_profile/entries/*`, `performance_profile/current.json`, `performance_profile/history.csv`, and all downloaded Strava, Garmin and Intervals.icu data. Only empty directory placeholders, example data and program code belong in the repository.

Coach Leo is a local, privacy-conscious toolkit for triathlon coaching. It connects structured training plans with Intervals.icu, maintains a searchable workout catalog, downloads activity and recovery data on demand, and records thresholds and training zones as an append-only history.

The repository contains the tooling and reusable training content. Personal activity files, health data, location histories, and credentials remain local and are excluded from Git.

LLMs and coding assistants should read [`AL_Handshake.json`](AL_Handshake.json) first. It is the machine-readable operating contract for installing and using Coach Leo safely.

## Capabilities

- Create, validate, preview, upload, and update structured Intervals.icu workouts.
- Schedule reusable workouts from a local catalog using stable identifiers.
- Search separate 25 m and 50 m variants of 180 authorized DocSwim sessions.
- Download completed activities, workout notes, and original activity files manually.
- Download wellness and recovery data from Intervals.icu.
- Import historical activities and comments from a Strava bulk archive.
- Import wellness and performance data from a Garmin account archive.
- Detect missing or incomplete recent data without entering a date range.
- Maintain FTP, LTHR, pace, CSS, zones, and other performance metrics as a dated history.
- Preserve manually written training diaries when downloaded data is refreshed.
- Analyze the complete offline archive in a local interactive dashboard.
- Calculate fitness, fatigue, form, weekly volume, sport distribution, activity peaks, FIT streams, and recovery relationships.
- Browse completed activities and locally stored Coach Leo plans together in a monthly calendar, with direct links to activity analysis.
- Trigger the existing manual Intervals.icu synchronization from the dashboard and rebuild analytics afterward.

## Requirements

- macOS for the default Keychain-based credential storage
- Python 3.9 or newer
- Git
- An Intervals.icu account and API key for remote operations

The core Coach Leo tools use the Python standard library and do not require a package installation.

Detailed FIT-stream analysis is enabled automatically when the optional `fit-tool` package is available. The dashboard remains usable without it; activity summaries, load, volume, zones, wellness and diary analysis use the locally downloaded JSON data.

## Installation

Clone the private repository and enter its directory:

```sh
git clone https://github.com/JuanBettinelli/Coach_Leo.git
cd Coach_Leo
```

Run the test suite:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s intervals_icu_tool -p 'test_*.py' -q
PYTHONDONTWRITEBYTECODE=1 python3 \
  performance_profile/test_performance_profile.py -q
```

## Intervals.icu setup

Create an API key under **Intervals.icu → Settings → Developer Settings**. Store it in macOS Keychain using hidden input:

```sh
python3 intervals_icu_tool/intervals_icu.py setup-key
```

The alternative for a single terminal session is:

```sh
export INTERVALS_ICU_API_KEY='your-key-here'
```

Never place the API key in a plan, configuration file, chat message, or Git commit.

Verify the connection with a read-only synchronization preview:

```sh
python3 intervals_icu_tool/intervals_icu.py sync
```

## Safety model

Coach Leo separates previews from external changes:

- Commands without `--confirm` preview the intended operation.
- Uploads, downloads, imports, and deletions only execute when explicitly confirmed.
- Calendar uploads use stable `external_id` values and upsert behavior to update existing entries without creating duplicates.
- Training diaries and historical performance entries are preserved.
- API credentials are never printed or stored in repository files.

The recommended sequence is always:

1. Validate locally.
2. Preview the operation.
3. Review dates, names, steps, targets, and identifiers.
4. Run the same command with `--confirm`.

## Planning and uploading workouts

Training plans use JSON with an `events` array. See [`intervals_icu_tool/example_week.json`](intervals_icu_tool/example_week.json).

### Long-term season planning

The active strategic plan is stored in two tracked files:

- [`plans/MASTER_PLAN_2026_2027.md`](plans/MASTER_PLAN_2026_2027.md): human-readable goals, phases, constraints and adaptation rules.
- [`plans/season_plan_2026_2027.json`](plans/season_plan_2026_2027.json): machine-readable source for future planning agents and tools.

Read the machine-readable season plan before creating or extending a detailed calendar block. Reconcile it with the latest synchronized training, wellness, performance, health and work information. Keep only the next two to five weeks fully prescribed in Intervals.icu; do not treat missed sessions as training debt.

Validate a plan locally:

```sh
python3 intervals_icu_tool/intervals_icu.py validate plans/PLAN.json
```

Preview and then upload it:

```sh
python3 intervals_icu_tool/intervals_icu.py upload plans/PLAN.json
python3 intervals_icu_tool/intervals_icu.py upload plans/PLAN.json --confirm
```

List existing calendar entries:

```sh
python3 intervals_icu_tool/intervals_icu.py list \
  --from YYYY-MM-DD --to YYYY-MM-DD
```

Detailed plan syntax and deletion commands are documented in [`intervals_icu_tool/README.md`](intervals_icu_tool/README.md).

## Workout catalog

Search reusable workouts by text, sport, or tag:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog search threshold
python3 intervals_icu_tool/intervals_icu.py catalog search \
  --type Swim --tag pool-25m
python3 intervals_icu_tool/intervals_icu.py catalog search \
  --type Swim --tag pool-50m
```

Inspect a complete workout:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog show docswim-001-25m
```

Preview and schedule it:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog schedule \
  docswim-001-25m --date YYYY-MM-DD --start-time HH:MM
python3 intervals_icu_tool/intervals_icu.py catalog schedule \
  docswim-001-25m --date YYYY-MM-DD --start-time HH:MM --confirm
```

The authorized DocSwim source contains 180 plans and generates 360 pool-specific workouts. Plans tagged `needs-review` contain an implicit repeat, alternative set, or source-table total that requires manual normalization before dependable Garmin use:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog search \
  --type Swim --tag needs-review
```

See [`workout_catalog/README.md`](workout_catalog/README.md) for catalog schemas and DocSwim regeneration.

## Downloading training and recovery data

Coach Leo synchronizes automatically once whenever the local dashboard starts. It uses the last successful incremental synchronization as its starting point and reuses unchanged local activity bundles. Preview the same incremental synchronization manually with:

On a fresh clone, Coach Leo creates its ignored runtime folders automatically and opens with an empty local dataset. Strava and Garmin bulk archives are optional. Automatic Intervals.icu synchronization starts only after an API key has been configured; until then, the dashboard remains fully available in local-only mode.

```sh
python3 intervals_icu_tool/intervals_icu.py sync
```

Download missing or incomplete recent data:

```sh
python3 intervals_icu_tool/intervals_icu.py sync --confirm
```

Download a specific range of completed activities or wellness records:

```sh
python3 intervals_icu_tool/intervals_icu.py download \
  --from YYYY-MM-DD --to YYYY-MM-DD
python3 intervals_icu_tool/intervals_icu.py download-wellness \
  --from YYYY-MM-DD --to YYYY-MM-DD
```

Add `--confirm` after reviewing the preview.

Each activity bundle can contain Intervals.icu metadata, messages, a readable notes file, the original activity file, and `training_diary.md`. The diary is never overwritten during later synchronization.

## Offline analytics dashboard

Open the local Coach Leo dashboard:

```sh
python3 coach_dashboard.py dashboard
```

The dashboard is served only on `127.0.0.1` and normally opens at [http://127.0.0.1:8765](http://127.0.0.1:8765). It provides:

- Fitness/CTL, fatigue/ATL and form/TSB using 42-day and 7-day exponential models.
- Weekly duration, distance, load, elevation and sport distribution.
- Searchable activity history with training-diary context.
- Activity metrics, zones, decoupling, efficiency and variability.
- Interactive GPS routes on an OpenStreetMap basemap, with a local trace-only fallback when map tiles are unavailable.
- FIT-stream inspection and duration-specific power, heart-rate and speed peaks.
- Current threshold and performance-profile context.
- Sleep, HRV, resting-heart-rate, readiness and descriptive load relationships.

The download portion of **Sync data** performs the same confirmed manual operation as:

```sh
python3 intervals_icu_tool/intervals_icu.py sync --confirm
```

Before downloading Intervals.icu changes, the dashboard also processes the local indoor-trainer upload queue. New FIT files in `Indoor_Trainer_Game_Controlles/recordings/` are uploaded, verified through the returned Intervals.icu activity ID, and marked with a matching `.upload.json` receipt. Files with a receipt are never uploaded again. On first activation, automatic uploads start with recordings from the previous two days so that older untracked files are not duplicated accidentally.

After a successful download, the dashboard rebuilds its local analytics dataset and reloads. The startup synchronization runs once in the background for each dashboard process; **Sync data** remains available for an additional manual refresh. Older unchanged activity bundles are served from the local cache, while new activities, changed metadata and the latest two days are refreshed.

Rebuild the private analytics cache without opening the dashboard:

```sh
python3 coach_dashboard.py rebuild
```

The cache is stored inside `3_Intervals_Download/.coach_analytics/`, so it remains private and excluded from Git together with the source dataset.

### Reconstruct historical time in zones

Preview how many archived activities have an original FIT file but no native zone-time data:

```sh
python3 -m coach_analytics.reconstruct_zones
```

Run the resumable reconstruction:

```sh
python3 -m coach_analytics.reconstruct_zones --confirm
```

The migration uses the FTP or sport-specific LTHR that was valid on each activity date. Cycling prefers recorded power and falls back to cycling heart rate; running uses running heart rate. It never applies a future threshold to an older activity. At least five minutes and 25% sensor coverage are required. Activities without a matching threshold or sufficient sensor data remain unclassified.

Results are checkpointed after every activity in `3_Intervals_Download/.coach_analytics/reconstructed_zones.json`. Pressing `Ctrl+C` requests a clean stop after the current FIT file; running the same command later resumes the remaining activities. Native Intervals.icu zone times always take priority over reconstructed values. Use `--force` only when threshold history or the reconstruction model has changed and all cached results should be recalculated.

## Running structured indoor workouts

The dashboard's **Indoor trainer** page runs normal structured cycling workouts stored in `plans/`. Select a workout, confirm the FTP used to resolve percentage targets, and choose **Start workout**. Coach Leo then:

- connects to the configured trainer and sensors;
- applies the structured ERG targets through the shared workout runtime;
- displays the complete future power profile, current step, remaining time, target power, measured power, cadence, and heart rate;
- records raw sensor data and a FIT activity locally;
- safely releases trainer control when the workout completes or **Finish and save** is selected.

Only one workout can run at a time. Closing the dashboard server also requests a safe finish. Legacy game presets and sensor-only modes are intentionally not exposed in the browser; the integrated path is limited to ordinary structured workouts.

The device and game-control setup supports Zwift Play, Zwift Click, and Zwift Ride handlebars. For Ride, scan with both sides awake and save only the suggested left/relay controller. Ride profiles include all 16 digital controls plus both directions of the two orange analog paddles. **Copy Zwift Play mapping to Zwift Ride** transfers the active Play button layout to all Ride fields; review it and then select **Save and activate complete profile**.

Zwift Play profiles include all digital controls, both signed steering directions of each orange paddle, and the separate inward brake press. Steering and brake inputs use hysteresis so noisy analog values do not chatter between pressed and released states.

## Importing historical archives

Place extracted archives in the corresponding private directories:

- `1_Strava_Bulk_Download/`
- `2_Garmin_Bulk_Download/`

Preview and confirm a Strava import:

```sh
python3 intervals_icu_tool/intervals_icu.py import-strava
python3 intervals_icu_tool/intervals_icu.py import-strava --confirm
```

Preview and confirm Garmin wellness import:

```sh
python3 intervals_icu_tool/intervals_icu.py import-garmin-wellness
python3 intervals_icu_tool/intervals_icu.py import-garmin-wellness --confirm
```

Original archives are not modified.

## Performance profile

The performance profile stores thresholds, zones, power-duration values, physiological estimates, and their measurement conditions as an append-only time series.

Show the latest known values:

```sh
python3 performance_profile/performance_profile.py show
```

Add a validated measurement:

```sh
python3 performance_profile/performance_profile.py add /path/to/entry.json
```

Preview and import historical Garmin estimates:

```sh
python3 performance_profile/performance_profile.py import-garmin
python3 performance_profile/performance_profile.py import-garmin --confirm
```

See [`performance_profile/README.md`](performance_profile/README.md) for the metric schema, confidence model, and supported conditions.

## Repository structure

| Path | Purpose | Git policy |
|---|---|---|
| `AL_Handshake.json` | Machine-readable LLM bootstrap and operating contract | Tracked |
| `intervals_icu_tool/` | Calendar, catalog, synchronization, archive import, and tests | Tracked |
| `plans/` | Versioned planned-workout JSON files | Tracked |
| `workout_catalog/` | Searchable reusable workout templates | Tracked |
| `performance_profile/` | Append-only measurements and generated current/history views | Tracked |
| `coach_analytics/` | Native offline analysis engine, local server, dashboard and tests | Tracked |
| `coach_dashboard.py` | Dashboard and cache-rebuild command | Tracked |
| `Indoor_Trainer_Game_Controlles/` | Smart-trainer, sensor, controller and ERG workout runtime integrated with Coach Leo | Code tracked; device identities and recordings private |
| `4_DocSwim/` | Authorized DocSwim source material and related import resources | Source-dependent |
| `1_Strava_Bulk_Download/` | Raw Strava archive | Private, ignored |
| `2_Garmin_Bulk_Download/` | Raw Garmin archive | Private, ignored |
| `3_Intervals_Download/` | Downloaded activities, diaries, and wellness records | Private, ignored |

## Privacy and backups

The three private data directories contain sensitive health information, training notes, raw sensor files, and location histories. They are intentionally excluded from Git. Back them up separately using encrypted storage.

Before committing, verify that no private files or credentials are staged:

```sh
git status --short
```

## Testing

Run all current tests from the repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s intervals_icu_tool -p 'test_*.py' -q
PYTHONDONTWRITEBYTECODE=1 python3 \
  performance_profile/test_performance_profile.py -q
```
