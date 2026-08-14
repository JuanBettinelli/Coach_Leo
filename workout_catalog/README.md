# Workout catalog

This directory contains reusable workout templates without calendar dates. Each `.json` file is versioned in Git and has a stable catalog ID.

List or search the catalog:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog list
python3 intervals_icu_tool/intervals_icu.py catalog search threshold
python3 intervals_icu_tool/intervals_icu.py catalog search --type Run --tag zone-2
```

Show one complete template:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog show bike-ftp-test-20min-aero
```

Preview and schedule it in Intervals.icu:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog schedule bike-ftp-test-20min-aero --date 2026-08-20 --start-time 18:00
python3 intervals_icu_tool/intervals_icu.py catalog schedule bike-ftp-test-20min-aero --date 2026-08-20 --start-time 18:00 --confirm
```

Add a template prepared elsewhere:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog add /path/to/workout.json
```

Use `--replace` only when intentionally updating an existing template. Scheduling uses a stable external ID made from catalog ID, date and start time, so repeating the same command updates instead of duplicating that planned workout.

## DocSwim metadata catalog

Preview and import the public DocSwim catalog metadata:

```sh
python3 intervals_icu_tool/intervals_icu.py catalog import-docswim
python3 intervals_icu_tool/intervals_icu.py catalog import-docswim --confirm
```

This imports plan number, original title, stated distance, search tags, availability and source URL. It does not copy the copyrighted workout steps or PDF contents. Entries have `content_status: external_reference` until a complete plan is added from material the athlete is permitted to reproduce.
