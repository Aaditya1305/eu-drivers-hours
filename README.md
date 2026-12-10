# eu-drivers-hours

[![CI](https://github.com/Xeltic69/eu-drivers-hours/actions/workflows/ci.yml/badge.svg)](https://github.com/Xeltic69/eu-drivers-hours/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xeltic69/eu-drivers-hours?sort=semver)](https://github.com/Xeltic69/eu-drivers-hours/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Language](https://img.shields.io/github/languages/top/Xeltic69/eu-drivers-hours)
[![Last commit](https://img.shields.io/github/last-commit/Xeltic69/eu-drivers-hours)](https://github.com/Xeltic69/eu-drivers-hours/commits/main)

A Python library and CLI that checks a truck or bus driver's activity timeline (driving,
other work, availability, break/rest) against the EU drivers' hours rules of
**Regulation (EC) No 561/2006 as amended by the Mobility Package (Regulation (EU) 2020/1054)**.
It reports each infringement with the article, period, measured value, limit and severity
class (MSI / VSI / SI / MI per Annex III of Directive 2006/22/EC). A `remaining()` helper
tells you how much driving is left today, this week and this fortnight, and when the next
break and rests are due. No runtime dependencies; Python 3.10+.

**Status: alpha (v0.4.0).**

> **Not legal advice.** This is an automated reading of the legal texts with documented
> assumptions. It can be wrong. Only the competent enforcement authorities and courts decide
> whether an infringement occurred. Do not rely on it as your only compliance control.

## Why this exists / what exists already

Tachograph data is easy to parse with open-source tools, but there is no maintained
open-source *rule engine* that turns activities into infringements:

* Parsers only (no rule checking): [traconiq/tachoparser](https://github.com/traconiq/tachoparser),
  [way-platform/tachograph-go](https://github.com/way-platform/tachograph-go),
  [jugglingcats/tachograph-reader](https://github.com/jugglingcats/tachograph-reader),
  [baekgaard/readesm](https://github.com/baekgaard/readesm).
* Earlier rule attempts, unmaintained: [Axxiss/driving-time](https://github.com/Axxiss/driving-time)
  (last push 2014), [drivtime on PyPI](https://pypi.org/project/drivtime/) (v0.0.3).
* Rule checks are otherwise bundled in commercial tachograph analysis and fleet software.

This project is the missing middle piece: feed it activities (from a parser, a telematics
feed or a planner) and get infringements and remaining time back. The scenario fixtures in
[`testdata/`](testdata/) are plain JSON so other implementations can reuse them.

## Install

```bash
pip install git+https://github.com/Xeltic69/eu-drivers-hours
```

## Quickstart (CLI)

```bash
eu-drivers-hours check examples/week.json
eu-drivers-hours check examples/week.json --format json --min-severity SI
eu-drivers-hours remaining examples/day.csv --now 2025-01-06T18:00:00Z
eu-drivers-hours validate examples/day.csv
cat examples/week.json | eu-drivers-hours check -   # standard input
eu-drivers-hours check drivers/*.json --format csv > infringements.csv   # a fleet
eu-drivers-hours schema input   # JSON Schema of the input format
```

```text
Period 2025-01-04T00:00:00+00:00 - 2025-01-12T08:45:00+00:00: 2 infringement(s)
  [ SI] C2   Art. 7                 2025-01-08 06:00 - 2025-01-08 11:00  measured 5h00 limit 4h30  Driving period of 4h30 exceeded before a qualifying break
  [ MI] D4   Art. 8(2)              2025-01-09 02:15 - 2025-01-10 02:15  measured 8h00 limit 9h00  Insufficient daily rest (less than 9h)
```

Exit codes: `0` no infringement, `1` infringements found (`check`), `2` invalid input or
unreadable file (one `error:` line on stderr, with the activity number or CSV line; with
several files: in at least one of them), `3`
internal error (a bug: please report it with the input), `4` the report could not be
written (e.g. disk full), `130` interrupted. The report is built in memory before it is
printed, so an input error never leaves partial output, and a reader that stops early
(`| head`) is not reported as an error (the exit code stays `0`/`1`).
`FILE` may be `-` to read standard input: JSON if the first non-blank character is `[` or
`{`, CSV otherwise.
Options: `--international` (allow two consecutive reduced weekly rests, Art. 8(6) 3rd
subparagraph), `--multi-manning` (daily rest of 9h within 30h, Art. 8(5)), `--gaps error` (reject gaps instead of treating them as rest),
`--details` (print daily periods and weekly rests).

### Try a week of CSV input

[The example week](examples/week.csv) contains 20 synthetic activities. Each row has a
`start` and `end` timestamp in UTC and a `type` such as `driving` or `rest`. Run this
command from the repository root after installing the CLI.

```bash
eu-drivers-hours check examples/week.csv
```

```text
Period 2025-01-06T08:00:00+00:00 - 2025-01-13T08:00:00+00:00: 1 infringement(s)
  [ SI] C2   Art. 7                 2025-01-08 08:00 - 2025-01-08 13:00  measured 5h00 limit 4h30  Driving period of 4h30 exceeded before a qualifying break
Not legal advice. Results are an automated reading of Regulation (EC) No 561/2006; only competent authorities and courts decide on infringements.
```

The CSV is valid. The example intentionally includes a five-hour drive before a break,
so `check` reports one infringement and exits with status `1`.

### Several drivers, CSV and NDJSON output (v0.5.0)

`check` and `validate` take several files, one driver per file (the shell expands
`drivers/*.json`; on Windows `cmd` pass the names). The options apply to every file.

* `--format csv` (`check` only): one header row and one row per infringement with the
  columns `file,rule,article,annex_iii,severity,start,end,measured_hours,limit_hours,ongoing,description`
  (RFC 4180 quoting; empty cell = null; times in UTC with `Z`; hours as decimals). It opens
  in a spreadsheet and needs no JSON tooling. `--min-severity` filters the rows.
* `--format ndjson`: one compact JSON report per file and line, with a `"file"` key first;
  each line validates against the `check-report` / `validate-report` schema.
* `--format text`: a `== FILE ==` header before each file's report.
* `--format json` keeps its single-object shape and therefore takes one file.

A file that cannot be read or parsed does not stop the run: its `error: FILE: ...` line goes to
stderr, the other files are reported, and the exit code is `2`. With a single file the
behaviour is unchanged (no partial output on an input error). Standard input `-` may appear once.

### JSON Schemas (v0.5.0)

The package ships [JSON Schemas](https://json-schema.org/draft/2020-12) (draft 2020-12) for the
input format and the three JSON reports, so exporters and consumers in any language can check
their data without this library:

| Name | Describes |
|---|---|
| [`input`](src/eu_drivers_hours/schemas/input.schema.json) | the JSON input (list, `activities` object, compact `sequence`) |
| [`check-report`](src/eu_drivers_hours/schemas/check-report.schema.json) | `check --format json` / `ndjson` |
| [`remaining-report`](src/eu_drivers_hours/schemas/remaining-report.schema.json) | `remaining --format json` |
| [`validate-report`](src/eu_drivers_hours/schemas/validate-report.schema.json) | `validate --format json` / `ndjson` |

Print one with `eu-drivers-hours schema NAME`, or load it with
`eu_drivers_hours.load_schema(NAME)` (names in `SCHEMA_NAMES`). Every JSON report carries
`"schema_version": 1`; it is raised only on incompatible changes (new optional fields are
not incompatible). The input schema checks the shape only: the loader also checks calendar
dates, the 1900-9000 range, ordering, overlaps and the limits below, and it accepts activity
types in any letter case. Timestamps in the schema are RFC 3339 with an offset; fractional
seconds need 3 or 6 digits (what `datetime.fromisoformat` reads on Python 3.10).

## Input formats

All timestamps are ISO 8601 **with a UTC offset** (`Z` or `+01:00`); they are converted to
UTC. Activity types: `driving`, `work` (other work), `availability`, `rest` (alias `break`).

* JSON list: `[{"start": "...", "end": "...", "type": "driving"}, ...]`
* JSON object: `{"activities": [...]}` (other keys are ignored)
* Compact JSON: `{"start": "2025-01-06T00:00:00Z", "sequence": [["driving", "4h30m"], ["rest", "45m"], ...]}`;
  `{"repeat": n, "sequence": [...]}` entries repeat a block.
* CSV: header `start,end,type` and optional `weekly` and `ferry` columns (`weekly` = `true` declares a rest as an intended weekly rest).
  Flag values are `true`/`yes`/`y`/`1` or `false`/`no`/`n`/`0`/empty (any case); other values
  and rows with more fields than the header are rejected with the CSV line number.
* Ferry/train interruptions (Art. 9(1)): flag work or availability that interrupts a rest on a ferry or
  train with `"ferry": true` (JSON objects, compact `{"type": ..., "duration": ..., "ferry": true}`
  entries, a third `"ferry"` element in `[type, duration, "ferry"]` (trailing markers other than `"weekly"` and `"ferry"` are rejected), or a CSV `ferry` column). See below.

Validation: zero-length activities and overlaps are errors; gaps are filled with rest and
reported as warnings (or rejected with `--gaps error`); adjacent activities of the same type
are merged.

Input limits (tool limits, not legal values; they keep date arithmetic in range and bound
time and memory on hostile input): timestamps from 1900-01-01 to before 9000-01-01 UTC; a
timeline and any single duration at most 100 years (36,525 days); durations must be
positive and finite (`NaN`/`Infinity` are rejected); a compact `sequence` expands to at most
1,000,000 entries with `repeat` blocks nested at most 32 deep; files must be UTF-8 (a BOM
is accepted). Library callers get the same checks in `normalise()`: datetimes must be
timezone-aware and are converted to UTC, and `kind` may be a `Kind` or one of the type
strings. `load_bytes(data, name, fmt)` parses raw bytes (`fmt` `"json"`, `"csv"` or `None` to
sniff). Running time is linear in the number of activities: the largest allowed timeline
(100 years of alternating reduced and regular weekly rests, 44,000 activities) is analysed
in about 2 s. Every input problem raises `ValidationError` (a `ValueError`), including invalid
JSON.

`examples/convert_card_activity.py` converts decoded driver-card activity records
(`EF Driver_Activity_Data` as JSON, e.g. from tachograph-go) into this format.

## Library usage

```python
from datetime import datetime, timezone
from eu_drivers_hours import Options, analyze, load_file, remaining

acts = load_file("examples/week.json")
report = analyze(acts, Options(international_goods=False, multi_manning=False))
for i in report.infringements:
    print(i.article, i.annex_iii, i.severity, i.measured_hours, i.limit_hours, i.start, i.end)

rem = remaining(acts, now=datetime(2025, 1, 12, 12, tzinfo=timezone.utc))
print(rem.driving_left_hours, rem.driving_until_break_hours, rem.daily_rest_latest_start)
```

`Report` also exposes `daily_periods`, `weekly_rests`, `weekly_driving_hours`,
`compensations` and `to_dict()` for JSON output.

## Rules implemented (v0.3.0)

| Rule | Article (Reg. 561/2006) | Annex III rows |
|---|---|---|
| Daily driving 9h, 10h at most twice per week | Art. 6(1) | B1-B8 |
| Weekly driving 56h | Art. 6(2) | B9-B12 |
| 90h in any two consecutive weeks | Art. 6(3) | B13-B16 |
| Break of 45 min after 4h30 driving, or 15 + 30 min split | Art. 7 (1st, 2nd subpara) | C1-C3 |
| Daily rest 11h within 24h; reduced 9h; split 3h + 9h | Art. 4(g), 8(2) | D1-D9 |
| At most 3 reduced daily rests between weekly rests | Art. 8(4) | D1-D3 |
| Weekly rest 45h / reduced 24h; reduced not twice in a row | Art. 4(h), 8(6) | D13-D18 |
| Weekly rest at the latest after six 24h periods | Art. 8(6) 2nd subpara | D19-D21 |
| Compensation of a reduced weekly rest en bloc, attached to >= 9h rest, before end of the third following week | Art. 8(6b) 1st subpara, 8(7) | not categorised |
| Two consecutive reduced weekly rests in international goods transport (`--international`) and their compensation before the next weekly rest | Art. 8(6) 3rd subpara, 8(6b) 2nd subpara | D22 |
| Four-week condition for two consecutive reduced weekly rests: at least 4 weekly rests, 2 of them regular, in any four consecutive weeks (`--international`) | Art. 8(6) 3rd subpara, 8(9) | not categorised |
| Multi-manning: daily rest of at least 9h within 30h of the end of the previous daily or weekly rest (`--multi-manning`) | Art. 4(o), 8(5) | D10-D12 |
| Rest on a ferry or train interrupted at most twice by other activities, at most 1h in total (`ferry` flag) | Art. 9(1), Guidance Note 6 | as for the interrupted rest |

`remaining()` returns: driving left now (minimum of daily / weekly / two-week allowance),
daily driving so far and limit (9h or 10h), extensions left this week, weekly and two-week
totals, driving until the next break and the break length needed (45 or 30 min), reduced
daily rests left, latest start of the daily rest (30h - 9h after the period start with `multi_manning`) and of
the weekly rest, and pending compensations.

## Multi-manning (Art. 8(5))

With `--multi-manning` (`Options(multi_manning=True)`) the whole timeline is treated as
multi-manning in the sense of Art. 4(o) (at least two drivers in the vehicle to do the
driving). The 24-hour daily rest rules are replaced by Art. 8(5): within 30 hours of the end
of a daily or weekly rest a new daily rest of at least 9 hours must have been taken. A rest of
9h to 11h is reported as `multi_manning` in the daily periods, a shortfall as D10-D12. Breaks
taken in the moving vehicle while the other driver drives (Art. 7 4th subparagraph) must be
recorded as `rest`/`break`; `availability` (the usual co-driver recording) is not a break. An
example is in [`examples/multi_manning.json`](examples/multi_manning.json). Timelines that mix
single-driver and multi-manning days have to be split and checked separately.


## Ferry and train interruptions (Art. 9(1))

A driver who accompanies a vehicle on a ferry or train may take a regular daily rest or a reduced
weekly rest and have it interrupted not more than twice by other activities (e.g. embarking or
disembarking) not exceeding one hour in total, provided a sleeper cabin, bunk or couchette is available.
Flag those activities with `ferry` (type `work` or `availability`; a flag on driving is ignored with
a warning). Example: [`examples/ferry.json`](examples/ferry.json). The engine then folds the flagged
activities into the surrounding rest block:

* The interruption time is **not counted as rest** (Guidance Note 6: it must not reduce the rest), so
  11h of rest plus a 40 min interruption needs an 11h40 block to count as a regular daily rest.
* A third interruption, or one that would exceed one hour in total, stays an ordinary activity
  and ends the block. Interruptions at the start/end of data or next to driving are not merged.
* A merged block needs at least 11h of net rest (a regular daily rest; Art. 9(1) covers only a
  regular daily rest or a reduced weekly rest). A reduced (9h) or split daily rest may not be
  interrupted, so below 11h net the flagged activities stay ordinary and the usual daily rest
  rules report an infringement.
* `ferry` (like `weekly`) must be a JSON boolean; other values are rejected with exit code 2. A
  `ferry` flag on rest is ignored with a warning.
* The engine cannot verify bunk/cabin access. The flag is your declaration that the conditions
  of Art. 9(1) are met, and a warning is added to the report for every merged block. For a regular
  weekly rest the text of Art. 9(1) additionally requires a journey scheduled for 8h or more with a
  sleeper cabin; this is also not verifiable and is flagged in the warning. Guidance Note 6 (as
  published) says the derogation does not apply to weekly rests, which predates the current consolidated
  text; this implementation follows the consolidated Regulation text.

## Legal sources (read for this version)

* Regulation (EC) No 561/2006, consolidated text of 31.12.2024 (CELEX
  [02006R0561-20241231](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02006R0561-20241231)),
  including Regulation (EU) 2020/1054 and (EU) 2024/1258.
* Severity: Annex III to Directive 2006/22/EC as replaced by Commission Delegated Directive
  (EU) 2024/846, consolidated text CELEX
  [02006L0022-20240620](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02006L0022-20240620).
  The MSI/VSI/SI levels match Annex I of Commission Regulation (EU) 2016/403 as amended by
  Commission Implementing Regulation (EU) 2022/694 (CELEX
  [02016R0403-20220523](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02016R0403-20220523));
  Annex III additionally defines the MI bands. (The older C(2011)3759 list is superseded.)
* Commission [Guidance Note 7](https://transport.ec.europa.eu/transport-modes/road/social-provisions/driving-time-and-rest-periods/guidance-notes-implementation-community-rules-driving-times-and-rest-periods-professional-drivers_en)
  "The meaning of 'each period of 24 hours'" (20 July 2021) for daily rest assessment, and
  [Guidance Note 6](https://transport.ec.europa.eu/document/download/0084e7e3-abd9-4e0d-afc1-aa1dcd49621f_en?filename=guidance_6_en.pdf)
  (time on a ferry or train with a bunk or couchette, Art. 9(1)).

## Assumptions

Where the text leaves room, the engine uses these documented choices:

1. **Time base.** Everything is UTC; a week is Monday 00:00 to Sunday 24:00 UTC (Art. 4(i);
   tachographs record UTC).
2. **Daily rest (GN7).** Each 24h period starts at the end of the previous qualifying daily or
   weekly rest. The first rest with at least 9h inside the period qualifies (11h+ regular,
   3h + 9h split, 9-11h reduced). If none qualifies, one infringement is reported for the
   period, measured as the longest rest portion inside it, and the next period starts at its
   end, or at the end of a rest that straddles that instant and reaches 9h in total (GN7).
3. **Driving days without a qualifying rest** are separated at that straddling rest, otherwise
   at the longest rest in the period (for the daily driving time of Art. 4(k)).
4. **Extensions** (10h days) count in the week of the first driving of the daily period.
5. **Insufficient daily rests** (not split) consume one of the three reductions of Art. 8(4).
6. **Weekly rest detection.** A rest of 24h or more is a weekly rest; shorter rests are weekly
   only if flagged (`"weekly": true`). A reduced weekly rest is allowed if the previous weekly
   rest was not reduced (sequential reading of "any two consecutive weeks"); with
   `--international`, two in a row are allowed.
7. **Compensation** must be one block: credit is rest length minus 11h (rests under 24h) or
   minus 45h (regular weekly rests); deadline is the end of the third week following the week
   in which the reduced rest ends. A missing compensation is reported with severity `null`
   because Annex III does not categorise it.
8. **Two consecutive reduced weekly rests (international):** the next weekly rest must be at
   least 45h plus both deficits ("preceded by" compensation), otherwise D22.
9. **Breaks.** Other work and availability are not breaks (Art. 4(d)). The 15 min first part of
   a split break only counts after driving has started in the driving period. The measured
   value is the driving accumulated before the qualifying break.
10. **Data edges.** A leading rest of 24h+ is taken as the previous weekly rest; otherwise
    weekly-rest timing starts at the first weekly rest found. A trailing weekly rest under 45h
    that runs to the end of the data is not classified. Periods still open at the end are
    reported as `ongoing` when a limit is already exceeded.
11. **Multi-manning.** The 9h-within-30h rule of Art. 8(5) is evaluated with the GN7 method
    (period start, qualifying rest, continuation) on a 30h window. A 9h rest under Art. 8(5)
    does not count as one of the three reduced daily rests of Art. 8(4), because Art. 8(5)
    derogates from Art. 8(2) and sets 9h as the required daily rest.
12. **Four-week condition.** Checked only when two consecutive reduced weekly rests were
    taken under `--international`, for every window of four calendar weeks that lies
    completely inside the data and overlaps one of the two rests. A weekly rest of at least
    24h that overlaps the window counts once for it (Art. 8(9) lets a rest falling in two
    weeks count in either week); at least 45h counts as regular. Each window is evaluated on
    its own, so a rest that straddles two windows may count for both (lenient). Annex III
    does not categorise this rule, so the severity is `null`.

## Limitations / out of scope (v0.3.0)

Not implemented: multi-manning for only part of a timeline (the option applies to all of
it), Art. 9(2) travel time
to a vehicle, the 12-day derogation and other occasional passenger service rules (Art. 8(6a),
8(2a), Art. 7 3rd subpara), Art. 12 deviations, national exemptions (Art. 13), AETR, working
time (Directive 2002/15/EC), place-of-rest and return-home rules (Art. 8(8), 8(8a)), a
calendar-week check of "two weekly rests in any two consecutive weeks" (the sequential
reduced/regular check and the six-24-hour-period check are implemented), out-of-scope driving, and parsing of tachograph files (.ddd). Severity
values are those of Annex III; national penalty schemes differ.

## Tested against

* **45 hand-derived scenario fixtures** (`testdata/scenarios/`, derivations in
  [testdata/README.md](testdata/README.md)), including GN7 examples 2 and 3, Monday 00:00
  boundaries, every severity band, multi-manning (s44-s46) and the four-week condition (s47),
  plus band-boundary, ferry, multi-manning and input-validation unit tests: 931 tests pass.
* **Generated multi-week schedules** (`examples/generate_schedule.py`, a planner written
  separately from the engine, shifts crossing Monday 00:00):
  * strict mode, 200 drivers x 8 weeks (1,743 driver-weeks, 90,679 activities): **0
    infringements reported**, 3.6-12 s on a laptop; v0.3.0 re-run with the default options,
    `multi_manning=True` and `international_goods=True`: 0 infringements in each case (a
    timeline compliant with 11h/9h in 24h also meets 9h in 30h);
  * noisy mode with injected violations (200 drivers, 1,426 injections): detected within
    30h of the injection: breaks 881/881, daily driving 284/299, daily rest 216/232, weekly
    rest 8/10, weekly-rest interval 4/4. Spot-checked misses were generator artefacts
    (e.g. an injected short rest followed within the same 24h period by a weekly rest, which
    the law accepts; a weekly rest cut off by the end of data). Extra findings are mostly
    knock-on effects (e.g. a long injected day pushes the next rest out of its 24h window).
* **Public driver-card sample:** 17 anonymised `EF Driver_Activity_Data` records from the
  test data of [way-platform/tachograph-go](https://github.com/way-platform/tachograph-go)
  (MIT), converted with `examples/convert_card_activity.py`: 69,544 activities (~741
  driver-weeks) analysed in 1.6 s without errors. The anonymisation puts activities on a
  30-minute grid, so the 5,418 infringements found are not meaningful compliance results;
  this run only shows the format path and robustness.

* **Robustness:** `tests/test_fuzz.py` runs seeded random timelines (odd lengths, boundary
  durations, ferry flags; all four combinations of `international_goods` and `multi_manning`),
  corrupted JSON and CSV through the engine, `remaining()` and the CLI (550 cases).
  `tests/test_robustness.py` adds property tests with
  [Hypothesis](https://hypothesis.readthedocs.io/) (arbitrary JSON values, arbitrary text as
  JSON and CSV, arbitrary bytes as input files, timestamps, durations, library activities
  with any offset between 1899 and 9000) and a corpus of 26 hostile files run through
  `check`, `remaining` and `validate`. Before v0.3.1 these inputs crashed with a traceback:
  NaN/Infinity/huge durations, timestamps near year 1 or 9999, deeply nested JSON, huge
  integers, non-UTF-8 files, NUL bytes, oversized or carriage-return-separated CSV fields,
  durations that round to zero, and a `repeat` of 10^9 (memory exhaustion). Now: no
  traceback, only `ValidationError` / exit code 2. A local run with
  `HYPOTHESIS_PROFILE=deep` (5,000 examples per property, 30,000 in total) found nothing
  further.
* **I/O and worst-case running time (v0.4.0):** `tests/test_io_robustness.py` covers
  standard input, a reader closing the pipe early (v0.3.1 printed `error: Invalid
  argument: <input file>` on Windows, blaming the input, plus an `Exception ignored`
  message), unwritable output, unknown CSV flag values (silently read as `false` before)
  and surplus CSV fields. A scaling probe over 9 timeline shapes found two quadratic loops
  within the input limits: the compensation search for reduced weekly rests (100 years of
  alternating 30h/46h weekly rests: 42 s in v0.3.1, 2.3 s now) and the four-week window scan
  (6.0 s to 1.0 s). A differential run of the old and new engine on 6,000 random timelines
  (all option combinations) gave identical reports.
* **Schemas and batch output (v0.5.0):** `tests/test_schema_batch.py` validates every
  shipped example and scenario input against the input schema, the `check`/`remaining`/
  `validate` JSON reports of all 44 non-error scenarios and of 40 random timelines against
  the report schemas, and checks 12 malformed inputs that both the schema and the loader
  reject. Writing the schema found one silent acceptance: a trailing marker other than
  `weekly`/`ferry` in a compact `[type, duration, ...]` entry (e.g. `"Weekly"`) was
  ignored, so the rest was not declared weekly; it is now rejected.

There are no official test vectors for Regulation 561/2006; results have not been compared
with a certified analysis tool.

## Development

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .[dev]
ruff check . && ruff format --check . && pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Licence: [MIT](LICENSE).
