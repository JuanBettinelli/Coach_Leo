# Coach Leo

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

## Requirements

- macOS for the default Keychain-based credential storage
- Python 3.9 or newer
- Git
- An Intervals.icu account and API key for remote operations

The core Coach Leo tools use the Python standard library and do not require a package installation.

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

Coach Leo downloads data only when requested. Preview an incremental synchronization:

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
