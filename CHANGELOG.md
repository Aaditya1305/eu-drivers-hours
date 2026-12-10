# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow semantic versioning.

## [0.5.0] - 2026-12-10

### Added
- JSON Schemas (draft 2020-12) shipped in the package for the JSON input and the `check`,
  `remaining` and `validate` JSON reports (`src/eu_drivers_hours/schemas/`). New command
  `eu-drivers-hours schema {input,check-report,remaining-report,validate-report}` and library
  `load_schema(name)` / `SCHEMA_NAMES`.
- `"schema_version": 1` in every JSON report.
- `check` and `validate` take several files (one driver each). A file that cannot be read or
  parsed is reported on stderr (`error: FILE: ...`) without stopping the others; exit code 2.
- `--format csv` for `check`: one row per infringement with a `file` column, for
  spreadsheets. `--format ndjson` for `check` and `validate`: one compact report per file and
  line with a `file` key. Text output prints a `== FILE ==` header per file.
- `tests/test_schema_batch.py` (166 tests): shipped inputs and all scenario/random reports
  validate against the schemas; batch, CSV and NDJSON behaviour.

### Changed
- A trailing marker other than `weekly` or `ferry` in a compact `[type, duration, ...]`
  entry is rejected (previously ignored silently, so e.g. `"Weekly"` did not declare a weekly
  rest).
- `validate --format json` writes `start`/`end` as UTC with `Z`, like the other reports
  (previously `+00:00`).
- `--format json` with several files is an input error (exit 2); use `ndjson` or `csv`.

## [0.4.0] - 2026-12-10

### Added
- `FILE` may be `-` to read standard input (JSON if the first non-blank character is `[` or
  `{`, otherwise CSV), e.g. `some-exporter | eu-drivers-hours check -`.
  Library: `load_bytes(data, name, fmt)`.
- CLI exit code `4` when the report cannot be written (e.g. disk full).
- `tests/test_io_robustness.py`: standard input, closed pipes, unwritable output, strict CSV
  columns and a worst-case running-time regression test.

### Fixed
- A reader that closes the pipe early (`eu-drivers-hours check big.json | head`) no longer
  produces `error: Invalid argument: <input file>` (Windows) or `Broken pipe: <input file>`
  with exit code 2, which blamed the input file, plus an `Exception ignored` message. The
  report is now built in memory and written at the end; a closed pipe keeps the analysis
  exit code. Input errors therefore never leave partial output.
- Quadratic running time within the input limits: the search for the compensation of
  reduced weekly rests scanned every rest block for every reduced rest (100 years of
  alternating 30h/46h weekly rests: 42 s, now 2.3 s), and the four-week condition scanned all
  weekly rests per window (6.0 s, now 1.0 s). Results are unchanged (differential run on
  6,000 random timelines).
- A directory given as input is reported as "is a directory" (Windows said "Permission
  denied"); read errors start with `error: cannot read <file>:`.

### Changed
- CSV `weekly`/`ferry` values other than `true`/`yes`/`y`/`1`/`false`/`no`/`n`/`0`/empty are
  rejected with the line number (previously silently read as `false`, the same strictness as
  the JSON flags since v0.2.1). Rows with more fields than the header are rejected
  (previously the surplus fields were dropped silently).

## [0.3.1] - 2026-12-10

### Fixed
- Hostile or malformed input no longer crashes with a traceback; every case found by the new
  property tests now raises `ValidationError` (CLI exit code 2): `NaN`/`Infinity` and huge
  durations (`ValueError`/`OverflowError`), timestamps whose UTC conversion or week arithmetic
  leaves Python's date range (e.g. `0001-01-01T00:00:00+05:00`, `9999-12-31T20:00:00Z`),
  deeply nested JSON (`RecursionError`), integers over Python's digit limit, non-UTF-8 files
  (`UnicodeDecodeError`), CSV with NUL bytes, oversized fields or a lone carriage return
  (`csv.Error`), durations that round to zero, and `{"repeat": 1000000000, ...}` (memory
  exhaustion).
- CSV is read with `newline=""` as the `csv` module documentation requires, so carriage-return
  line ends work.
- `normalise()` checks activities built in code: naive datetimes and non-datetime values are
  rejected, aware datetimes in other offsets are converted to UTC (week boundaries were
  already computed in UTC, but timestamps were reported in the caller's offset), and `kind`
  may be given as a string.
- `remaining()` rejects a naive `now` and a `now` at or before the first activity with a clear
  message (previously "no activities" or a local-time reading).

### Changed
- Input limits (documented in the README): timestamps 1900-01-01 to before 9000-01-01 UTC,
  timelines and single durations at most 100 years, compact sequences at most 1,000,000
  entries and 32 nested `repeat` levels. Durations must be positive (previously a negative
  sequence duration failed later as "no positive duration").
- `load_json()` raises `ValidationError` for invalid JSON (previously `json.JSONDecodeError`;
  both are `ValueError`s).
- Error messages name the location (`activity #3:`, `sequence entry #2:`, `CSV line 5:`,
  `--now:`) and truncate long input values to 80 characters.
- CLI exit codes: `3` for an internal error (a bug, reported in one line with a link to the
  issue tracker) and `130` on Ctrl+C, instead of a traceback.

### Added
- `tests/test_robustness.py`: Hypothesis property tests and a 26-file hostile-input corpus
  (`hypothesis` added to the `dev` extra). `HYPOTHESIS_PROFILE=deep` runs a long search.

## [0.3.0] - 2026-12-10

### Added
- Multi-manning (Art. 8(5), Art. 4(o)): `Options(multi_manning=True)` / CLI `--multi-manning`
  replaces the 24-hour daily rest rules by "a new daily rest of at least 9h within 30h of the
  end of a daily or weekly rest". Shortfalls are classified as Annex III D10-D12 (8h-9h MI,
  7h-8h SI, under 7h VSI); 9h-11h rests are reported with `rest_type` `multi_manning` and do
  not consume the three reductions of Art. 8(4). `remaining()` gives the latest daily rest
  start as period start + 30h - 9h. New example `examples/multi_manning.json`, scenarios
  s44-s46.
- Four-week condition for two consecutive reduced weekly rests (Art. 8(6) 3rd subpara):
  with `--international`, every four-calendar-week window inside the data that overlaps a
  consecutive reduced pair must contain at least four weekly rests, two of them regular
  (rest counting per Art. 8(9)). Failures are reported as `four_week_weekly_rests` without
  severity (not categorised in Annex III). Scenario s47.
- Fuzz tests cover all combinations of `international_goods` and `multi_manning`.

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
