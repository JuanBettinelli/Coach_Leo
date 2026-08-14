# AI Coach

Local tooling for planning triathlon training in Intervals.icu and maintaining a structured archive of activities, training notes, and recovery data.

LLMs and automated coding assistants should read `AL_Handshake.json` first. It contains the machine-oriented setup procedure, capabilities, data contracts, safety rules, and verification commands for this repository.

## Repository contents

- `intervals_icu_tool/`: command-line tool, tests, examples, and detailed usage documentation
- `plans/`: planned workouts in the JSON format accepted by the uploader
- `performance_profile/`: append-only history of thresholds, zones and performance parameters, plus generated current and CSV views
- `workout_catalog/`: searchable, reusable workout templates that can be scheduled in Intervals.icu

## Private local data

The following directories intentionally remain local and are excluded from Git:

- `1_Strava_Bulk_Download/`
- `2_Garmin_Bulk_Download/`
- `3_Intervals_Download/`

They contain sensitive health information, training notes, raw activity files, and location histories. Back them up separately using encrypted storage. Do not force-add them to Git.

## Intervals.icu credentials

The API key is stored in macOS Keychain by default and is never committed to this repository. Configure it with:

```sh
python3 intervals_icu_tool/intervals_icu.py setup-key
```

## Common commands

Validate a training plan locally:

```sh
python3 intervals_icu_tool/intervals_icu.py validate plans/PLAN.json
```

Preview and upload a plan:

```sh
python3 intervals_icu_tool/intervals_icu.py upload plans/PLAN.json
python3 intervals_icu_tool/intervals_icu.py upload plans/PLAN.json --confirm
```

Preview and download completed activities:

```sh
python3 intervals_icu_tool/intervals_icu.py download \
  --from YYYY-MM-DD --to YYYY-MM-DD
```

Preview and download daily wellness data:

```sh
python3 intervals_icu_tool/intervals_icu.py download-wellness \
  --from YYYY-MM-DD --to YYYY-MM-DD
```

Find and download missing recent activities, incomplete wellness days and new Garmin performance-profile values without entering dates:

```sh
python3 intervals_icu_tool/intervals_icu.py sync
python3 intervals_icu_tool/intervals_icu.py sync --confirm
```

Search and schedule reusable workouts:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog search threshold
python3 intervals_icu_tool/intervals_icu.py catalog schedule bike-ftp-test-20min-aero --date YYYY-MM-DD --start-time HH:MM
```

See [`intervals_icu_tool/README.md`](intervals_icu_tool/README.md) for all commands, archive import workflows, and safety details.

## Testing

```sh
python3 intervals_icu_tool/test_intervals_icu.py -v
python3 performance_profile/test_performance_profile.py -v
```
