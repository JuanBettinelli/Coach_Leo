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
