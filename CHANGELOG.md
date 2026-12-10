# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow semantic versioning.

## [0.2.1] - 2026-12-10

### Fixed
- Ferry/train interruptions are merged only when the net rest is at least 11h (a regular daily
  rest). Art. 9(1) covers only a regular daily rest or a reduced weekly rest, so a reduced (9h)
  or split daily rest that is interrupted is no longer accepted silently; the flagged activities
  stay ordinary and the daily rest rules report an infringement. Previously the threshold was 3h.
  Scenarios s41-s43 updated accordingly.
- JSON `ferry` and `weekly` flags must be booleans; values such as `"false"`, `"no"`, lists or
  objects are rejected with a `ValidationError` (CLI exit code 2) instead of being read as true.
- A `ferry` flag on a rest now produces a warning (it is ignored) like the flag on driving.
- README: the ferry row is part of the rules table again.

## [0.2.0] - 2026-12-10

### Added
- Ferry/train interruptions of rest periods (Art. 9(1) of Regulation 561/2006, Commission
  Guidance Note 6): activities flagged `ferry` (JSON `"ferry": true`, `[type, duration, "ferry"]`,
  CSV `ferry` column) that interrupt a rest at most twice and for at most one hour in total are
  folded into that rest. The interruption time is not counted as rest. Every merge adds a report
  warning (bunk/cabin access and, for regular weekly rests, the 8h journey condition are
  declarations that cannot be verified). New example `examples/ferry.json`, scenarios s40-s43.
- Seeded fuzz tests (random timelines, corrupted JSON/CSV, CLI exit codes).
- `Activity.ferry`, `Activity.gaps`, `Activity.net_between()` and `engine.merge_ferry_interruptions()`.

## [0.1.1] - 2026-12-10

### Fixed
- JSON input with an unexpected shape (e.g. a top-level list of `[type, duration]` pairs or of
  non-objects, a non-list `activities`/`sequence`, short sequence entries, a non-integer
  `repeat`, a sequence without `start`) now raises a clean `ValidationError` (CLI exit code 2)
  instead of a `TypeError`/`IndexError` traceback. A top-level list of activity objects
  remains supported.

## [0.1.0] - 2026-12-10

### Added
- Rule engine for Regulation (EC) No 561/2006 as amended by (EU) 2020/1054: daily, weekly and
  two-week driving (Art. 6), breaks incl. 15 + 30 split (Art. 7), daily rest incl. reduced and
  3h + 9h split with the 24-hour period method of Commission Guidance Note 7 (Art. 8(2), 8(4)),
  weekly rest, six 24-hour periods, compensation, two consecutive reduced weekly rests for
  international goods transport (Art. 8(6), 8(6b), 8(7)).
- Severity classification (MSI/VSI/SI/MI) per Annex III to Directive 2006/22/EC as replaced by
  Delegated Directive (EU) 2024/846.
- `remaining()` helper: driving left today / this week / this fortnight, next break, latest
  daily and weekly rest start, pending compensations.
- JSON and CSV input with validation (overlaps, gaps, zero-length activities).
- CLI `eu-drivers-hours check|remaining|validate` with text and JSON output.
- 37 hand-derived JSON scenario fixtures, schedule generator and real-world check scripts,
  converter for decoded driver-card activity records.
