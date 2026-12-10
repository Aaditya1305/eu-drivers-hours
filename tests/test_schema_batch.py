"""JSON Schemas (input and reports), several input files per run, ndjson and CSV output."""

from __future__ import annotations

import csv
import io
import json
import random
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from test_fuzz import _opts, _random_activities

from eu_drivers_hours import (
    SCHEMA_NAMES,
    ValidationError,
    analyze,
    load_json,
    load_schema,
    remaining,
)
from eu_drivers_hours.cli import CSV_COLUMNS, main
from eu_drivers_hours.model import activities_from_obj

ROOT = Path(__file__).parent.parent
SCENARIOS = sorted((ROOT / "testdata" / "scenarios").glob("*.json"))
VALID = [p for p in SCENARIOS if "error" not in json.loads(p.read_text("utf-8"))["expected"]]
EXAMPLES = sorted((ROOT / "examples").glob("*.json"))


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(load_schema(name), format_checker=FormatChecker())


def _errors(name: str, instance: object) -> list[str]:
    return [e.message for e in _validator(name).iter_errors(instance)]


def _flags(options: dict[str, object]) -> list[str]:
    out = []
    if options.get("international_goods"):
        out.append("--international")
    if options.get("multi_manning"):
        out.append("--multi-manning")
    if options.get("gap_policy") == "error":
        out += ["--gaps", "error"]
    return out


# --- the schema files themselves -------------------------------------------------------------


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schemas_are_valid_draft_2020_12(name: str) -> None:
    schema = load_schema(name)
    Draft202012Validator.check_schema(schema)
    assert schema["$id"].endswith(f"/src/eu_drivers_hours/schemas/{name}.schema.json")


def test_unknown_schema_name() -> None:
    with pytest.raises(ValueError, match="unknown schema"):
        load_schema("nope")


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_cli_schema_prints_the_file(name: str, capsys) -> None:
    assert main(["schema", name]) == 0
    assert json.loads(capsys.readouterr().out) == load_schema(name)


# --- input schema ------------------------------------------------------------------------------


@pytest.mark.parametrize("path", VALID + EXAMPLES, ids=lambda p: p.stem)
def test_shipped_inputs_match_input_schema(path: Path) -> None:
    obj = json.loads(path.read_text("utf-8"))
    data = obj["input"] if path.parent.name == "scenarios" else obj
    assert _errors("input", data) == []
    assert activities_from_obj(data)


@pytest.mark.parametrize(
    "data",
    [
        [{"start": "2025-01-06T08:00:00", "end": "2025-01-06T09:00:00Z", "type": "driving"}],
        [{"start": "2025-01-06T08:00:00Z", "end": "2025-01-06T09:00:00Z", "type": "sleeping"}],
        [
            {
                "start": "2025-01-06T08:00:00Z",
                "end": "2025-01-06T09:00:00Z",
                "type": "rest",
                "weekly": "yes",
            }
        ],
        [{"start": "2025-01-06T08:00:00Z", "type": "driving"}],
        {"start": "2025-01-06T08:00:00Z", "sequence": [["driving", "4h30x"]]},
        {"start": "2025-01-06T08:00:00Z", "sequence": [["driving", 0]]},
        {"start": "2025-01-06T08:00:00Z", "sequence": [["rest", "45h", "Weekly"]]},
        {"start": "2025-01-06T08:00:00Z", "sequence": [{"repeat": -1, "sequence": []}]},
        {"start": "2025-01-06T08:00:00Z", "sequence": [{"type": "rest"}]},
        {"sequence": [["rest", "45h"]]},
        {"activities": "none"},
        "driving",
    ],
)
def test_input_schema_and_loader_both_reject(data: object) -> None:
    assert _errors("input", data), "schema accepted invalid input"
    with pytest.raises(ValidationError):
        activities_from_obj(data)


def test_input_schema_accepts_compact_forms() -> None:
    data = {
        "start": "2025-01-06T08:00:00+01:00",
        "sequence": [
            ["driving", "4h30m"],
            ["rest", 45],
            {"repeat": 2, "sequence": [["work", "1.5h"], {"type": "break", "duration": "15min"}]},
            ["availability", "30m", "ferry"],
            ["rest", "45h", "weekly"],
        ],
        "driver": "extra keys are ignored",
    }
    assert _errors("input", data) == []
    assert len(activities_from_obj(data)) == 8


def test_unknown_sequence_marker_is_rejected() -> None:
    # Before 0.5.0 any trailing string other than 'weekly'/'ferry' was ignored silently.
    with pytest.raises(ValidationError, match="marker must be 'weekly' or 'ferry'"):
        load_json('{"start": "2025-01-06T00:00:00Z", "sequence": [["rest", "45h", "Weekly"]]}')


# --- report schemas ------------------------------------------------------------------------------


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_cli_json_reports_match_schemas(path: Path, tmp_path: Path, capsys) -> None:
    sc = json.loads(path.read_text("utf-8"))
    f = tmp_path / "in.json"
    f.write_text(json.dumps(sc["input"]), "utf-8")
    flags = _flags(sc.get("options", {}))

    assert main(["check", str(f), "--format", "json", *flags]) in (0, 1)
    assert _errors("check-report", json.loads(capsys.readouterr().out)) == []
    now = ["--now", sc["now"]] if sc.get("now") else []
    assert main(["remaining", str(f), "--format", "json", *flags, *now]) == 0
    assert _errors("remaining-report", json.loads(capsys.readouterr().out)) == []
    assert main(["validate", str(f), "--format", "json", *flags]) == 0
    assert _errors("validate-report", json.loads(capsys.readouterr().out)) == []


@pytest.mark.parametrize("seed", range(40))
def test_random_reports_match_schemas(seed: int) -> None:
    rng = random.Random(seed)
    acts = _random_activities(rng)
    for international, multi in ((False, False), (True, True)):
        opts = _opts(international, multi)
        rep = analyze(acts, opts).to_dict()
        rep.update(schema_version=1, disclaimer="x")
        assert _errors("check-report", rep) == []
        rem = remaining(acts, options=opts).to_dict()
        rem.update(schema_version=1, disclaimer="x")
        assert _errors("remaining-report", rem) == []


def test_report_schema_rejects_unknown_severity() -> None:
    rep = {
        "schema_version": 1,
        "period": {"start": "2025-01-06T00:00:00Z", "end": "2025-01-07T00:00:00Z"},
        "infringements": [
            {
                "rule": "break",
                "article": "Art. 7",
                "start": "2025-01-06T00:00:00Z",
                "end": "2025-01-06T05:00:00Z",
                "measured_hours": 5.0,
                "limit_hours": 4.5,
                "annex_iii": "C2",
                "severity": "HIGH",
                "description": "x",
                "ongoing": False,
            }
        ],
        "daily_periods": [],
        "weekly_rests": [],
        "weekly_driving_hours": {},
        "compensations": [],
        "warnings": [],
        "disclaimer": "x",
    }
    assert _errors("check-report", rep)


# --- several files, ndjson, csv --------------------------------------------------------------


@pytest.fixture
def files(tmp_path: Path) -> dict[str, str]:
    ok = tmp_path / "ok.json"
    ok.write_text('{"start": "2025-01-06T00:00:00Z", "sequence": [["driving", "4h"]]}', "utf-8")
    bad = tmp_path / "late, break.csv"  # a comma in the name must be quoted in CSV output
    bad.write_text("start,end,type\n2025-01-06T00:00:00Z,2025-01-06T05:00:00Z,driving\n", "utf-8")
    broken = tmp_path / "broken.json"
    broken.write_text("[{", "utf-8")
    return {"ok": str(ok), "bad": str(bad), "broken": str(broken)}


def test_csv_rows_for_several_files(files: dict[str, str], capsys) -> None:
    assert main(["check", files["ok"], files["bad"], "--format", "csv"]) == 1
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(rows) == 1
    row = rows[0]
    assert tuple(row) == CSV_COLUMNS
    assert row["file"] == files["bad"]
    assert (row["rule"], row["annex_iii"], row["severity"]) == ("break", "C2", "SI")
    assert (row["measured_hours"], row["limit_hours"], row["ongoing"]) == ("5.0", "4.5", "true")
    assert row["start"] == "2025-01-06T00:00:00Z"


def test_csv_header_only_when_compliant(files: dict[str, str], capsys) -> None:
    assert main(["check", files["ok"], "--format", "csv"]) == 0
    assert capsys.readouterr().out == ",".join(CSV_COLUMNS) + "\n"


def test_csv_respects_min_severity(files: dict[str, str], capsys) -> None:
    assert main(["check", files["bad"], "--format", "csv", "--min-severity", "VSI"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_ndjson_one_report_per_line(files: dict[str, str], capsys) -> None:
    assert main(["check", files["ok"], files["bad"], "--format", "ndjson"]) == 1
    lines = capsys.readouterr().out.splitlines()
    reports = [json.loads(line) for line in lines]
    assert [r["file"] for r in reports] == [files["ok"], files["bad"]]
    assert [len(r["infringements"]) for r in reports] == [0, 1]
    for r in reports:
        assert _errors("check-report", r) == []


def test_validate_ndjson(files: dict[str, str], capsys) -> None:
    assert main(["validate", files["ok"], files["bad"], "--format", "ndjson"]) == 0
    reports = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [r["activities"] for r in reports] == [1, 1]
    assert reports[0]["start"] == "2025-01-06T00:00:00Z"
    for r in reports:
        assert _errors("validate-report", r) == []


def test_bad_file_does_not_stop_the_others(files: dict[str, str], capsys) -> None:
    missing = files["ok"] + ".missing"
    argv = ["check", files["broken"], files["bad"], missing, files["ok"], "--format", "ndjson"]
    assert main(argv) == 2
    cap = capsys.readouterr()
    assert [json.loads(x)["file"] for x in cap.out.splitlines()] == [files["bad"], files["ok"]]
    err = cap.err.splitlines()
    assert err[0].startswith(f"error: {files['broken']}: invalid JSON")
    assert err[1].startswith(f"error: cannot read {missing}:")


def test_text_output_has_a_header_per_file(files: dict[str, str], capsys) -> None:
    assert main(["check", files["ok"], files["bad"]]) == 1
    out = capsys.readouterr().out
    assert out.startswith(f"== {files['ok']} ==\n")
    assert f"== {files['bad']} ==\n" in out


def test_single_file_errors_unchanged(files: dict[str, str], capsys) -> None:
    assert main(["check", files["broken"], "--format", "csv"]) == 2
    cap = capsys.readouterr()
    assert cap.out == ""  # no CSV header before an input error
    assert cap.err.startswith("error: invalid JSON")


def test_json_format_needs_one_file(files: dict[str, str], capsys) -> None:
    assert main(["check", files["ok"], files["bad"], "--format", "json"]) == 2
    assert "use --format ndjson or csv" in capsys.readouterr().err


def test_stdin_only_once(files: dict[str, str], capsys) -> None:
    assert main(["validate", "-", "-"]) == 2
    assert "only once" in capsys.readouterr().err


def test_remaining_takes_one_file(files: dict[str, str], capsys) -> None:
    with pytest.raises(SystemExit):
        main(["remaining", files["ok"], files["bad"]])
    with pytest.raises(SystemExit):
        main(["remaining", files["ok"], "--format", "csv"])
    capsys.readouterr()
