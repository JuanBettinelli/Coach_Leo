# Performance profile archive

This directory stores thresholds, training zones and performance parameters as an append-only time series.

## Structure

- `entries/`: immutable, dated source records. Add corrections as new entries; do not edit history.
- `current.json`: generated latest value for every metric and latest complete version of each zone system.
- `history.csv`: generated flat metric history for plots and spreadsheet analysis.
- `example_entry.json`: input example only; its example values are not part of the athlete profile.

Disciplines are `bike`, `run`, `swim` and `general`. Metrics are deliberately extensible. Useful keys include:

- Bike: `ftp`, `lthr`, `max_hr`, `max_5s_power`, `max_1min_power`, `max_5min_power`, `max_20min_power`, `critical_power`, `w_prime`, `vo2max`
- Run: `threshold_pace` (store consistently as `s/km`), `lthr`, `max_hr`, `critical_speed`, `max_aerobic_speed`, `vo2max`
- Swim: `css` (store consistently as `s/100m`), `critical_speed`, `max_hr`, `stroke_rate`, `swolf`
- General: `weight`, `resting_hr`, `hrv_baseline`, and sport-specific physiological test results

Use explicit `conditions` for factors that affect comparability, such as indoor/outdoor, aero/upright position, pool length, running surface, altitude, temperature, equipment and test protocol.

## Add a measurement

Copy `example_entry.json` outside the archive, replace the example data and run:

```sh
python3 performance_profile/performance_profile.py add /path/to/new_entry.json
```

This validates the entry, creates a new dated file and regenerates both derived views. Existing entries are never overwritten.

Show the latest profile:

```sh
python3 performance_profile/performance_profile.py show
```

Regenerate derived files after resolving a Git merge or manually adding a valid entry:

```sh
python3 performance_profile/performance_profile.py rebuild
```

## Import historical Garmin estimates

Preview historical FTP, sport-specific LTHR, running threshold pace and VO2max changes found in the local Garmin account archive:

```sh
python3 performance_profile/performance_profile.py import-garmin
```

After reviewing the preview, append only previously unseen records:

```sh
python3 performance_profile/performance_profile.py import-garmin --confirm
```

The importer distinguishes running and cycling thresholds from the activity sport, converts Garmin threshold speed to consistent `s/km`, records Garmin/Firstbeat estimates with `medium` confidence, and is idempotent. It reconstructs FTP and LTHR zones with an explicitly named percentage model and `low` confidence because the archive does not retain the historical zone formula for every threshold date. Activity-level maximum power and 20-minute power are deliberately not treated as athlete thresholds: easy-session maxima would create a misleading fitness history. These can later feed a separate rolling power-duration model.
