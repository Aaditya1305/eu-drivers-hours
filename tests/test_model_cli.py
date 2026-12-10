from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from eu_drivers_hours import Kind, ValidationError, analyze, load_csv, load_json, normalise
from eu_drivers_hours.cli import main
from eu_drivers_hours.model import parse_duration, parse_time

ROOT = Path(__file__).parent.parent


def test_parse_time_requires_offset() -> None:
    assert parse_time("2025-01-06T01:00:00+01:00") == datetime(2025, 1, 6, tzinfo=timezone.utc)
    with pytest.raises(ValidationError, match="UTC offset"):
        parse_time("2025-01-06T00:00:00")


def test_parse_duration() -> None:
    assert parse_duration("4h30m") == timedelta(hours=4, minutes=30)
    assert parse_duration("45m") == timedelta(minutes=45)
    assert parse_duration(90) == timedelta(minutes=90)
    with pytest.raises(ValidationError):
        parse_duration("abc")


def test_unknown_type() -> None:
    with pytest.raises(ValidationError, match="unknown activity type"):
        load_json('[{"start": "2025-01-06T00:00:00Z", "end": "2025-01-06T01:00:00Z", "type": "x"}]')


def test_csv_and_merge() -> None:
    text = (
        "start,end,type\n"
        "2025-01-06T06:00:00Z,2025-01-06T08:00:00Z,driving\n"
        "2025-01-06T08:00:00Z,2025-01-06T10:00:00Z,drive\n"
        "2025-01-06T10:00:00Z,2025-01-06T10:45:00Z,break\n"
    )
    tl = normalise(load_csv(text))
    assert [a.kind for a in tl.activities] == [Kind.DRIVING, Kind.REST]
    assert tl.activities[0].seconds == 4 * 3600


def test_gap_policy_error() -> None:
    acts = load_json(
        '[{"start": "2025-01-06T06:00:00Z", "end": "2025-01-06T07:00:00Z", "type": "driving"},'
        ' {"start": "2025-01-06T08:00:00Z", "end": "2025-01-06T09:00:00Z", "type": "driving"}]'
    )
    with pytest.raises(ValidationError, match="gap"):
        normalise(acts, "error")


def test_zero_length_rejected() -> None:
    with pytest.raises(ValidationError, match="positive duration"):
        normalise(
            load_json(
                '[{"start": "2025-01-06T06:00:00Z", "end": "2025-01-06T06:00:00Z", "type": "rest"}]'
            )
        )


def test_report_json_roundtrip() -> None:
    sc = json.loads((ROOT / "testdata/scenarios/s12_split_wrong_order.json").read_text("utf-8"))
    from eu_drivers_hours.model import activities_from_obj

    d = analyze(activities_from_obj(sc["input"])).to_dict()
    json.dumps(d)
    assert d["infringements"][0]["article"] == "Art. 7"
    assert d["infringements"][0]["start"].endswith("Z")


def test_cli_check_and_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sc = json.loads((ROOT / "testdata/scenarios/s14_break_6h.json").read_text("utf-8"))
    f = tmp_path / "in.json"
    f.write_text(json.dumps(sc["input"]), "utf-8")
    assert main(["check", str(f)]) == 1
    out = capsys.readouterr().out
    assert "C3" in out and "VSI" in out and "Not legal advice" in out
    assert main(["check", str(f), "--format", "json", "--min-severity", "MSI"]) == 0
    assert json.loads(capsys.readouterr().out)["infringements"] == []
    assert main(["remaining", str(f), "--format", "json"]) == 0
    assert "driving_left_hours" in json.loads(capsys.readouterr().out)
    assert main(["remaining", str(f), "--now", "2025-01-08T00:00:00Z"]) == 0
    assert "Driving left now" in capsys.readouterr().out
    assert main(["validate", str(f)]) == 0
    bad = tmp_path / "bad.json"
    bad.write_text('{"nope": 1}', "utf-8")
    assert main(["check", str(bad)]) == 2


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert "561/2006" in capsys.readouterr().out


def test_examples_run() -> None:
    for f in sorted((ROOT / "examples").glob("*.json")) + sorted((ROOT / "examples").glob("*.csv")):
        assert main(["check", str(f), "--format", "json"]) in (0, 1)


MALFORMED = [
    '[["driving", "4h"]]',
    "[1, 2]",
    '["x"]',
    '{"activities": [["a"]]}',
    '{"activities": "x"}',
    '{"start": "2025-01-06T00:00:00Z", "sequence": [1]}',
    '{"start": "2025-01-06T00:00:00Z", "sequence": "x"}',
    '{"start": "2025-01-06T00:00:00Z", "sequence": [["driving"]]}',
    '{"start": "2025-01-06T00:00:00Z", "sequence": [["driving", null]]}',
    '{"start": "2025-01-06T00:00:00Z", "sequence": [{"type": "driving"}]}',
    '{"start": "2025-01-06T00:00:00Z", "sequence": [{"repeat": "x", "sequence": []}]}',
    '{"sequence": [["driving", "4h"]]}',
    "5",
]


@pytest.mark.parametrize("text", MALFORMED)
def test_malformed_json_is_a_clean_error(
    text: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Regression (v0.1.1): wrong JSON shapes gave a TypeError traceback instead of exit 2."""
    with pytest.raises(ValidationError):
        load_json(text)
    f = tmp_path / "bad.json"
    f.write_text(text, "utf-8")
    assert main(["check", str(f)]) == 2
    assert capsys.readouterr().err.startswith("error: ")


def test_top_level_list_of_activity_objects(tmp_path: Path) -> None:
    f = tmp_path / "list.json"
    f.write_text(
        '[{"start": "2025-01-06T06:00:00Z", "end": "2025-01-06T10:00:00Z", "type": "driving"}]',
        "utf-8",
    )
    assert main(["check", str(f)]) == 0
