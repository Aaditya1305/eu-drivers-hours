"""Ferry / train interruptions of rest periods (Art. 9(1), Guidance Note 6)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from eu_drivers_hours import (
    Activity,
    Kind,
    ValidationError,
    analyze,
    load_csv,
    load_json,
    normalise,
)
from eu_drivers_hours.cli import main as cli_main
from eu_drivers_hours.engine import merge_ferry_interruptions

T0 = datetime(2025, 1, 6, tzinfo=timezone.utc)


def _seq(*items: tuple[Kind, int, bool]) -> list[Activity]:
    t, out = T0, []
    for kind, minutes, ferry in items:
        end = t + timedelta(minutes=minutes)
        out.append(Activity(t, end, kind, ferry=ferry))
        t = end
    return out


R, W, A, D = Kind.REST, Kind.WORK, Kind.AVAILABILITY, Kind.DRIVING


def test_merge_excludes_interruption_from_rest() -> None:
    acts, notes = merge_ferry_interruptions(_seq((R, 400, False), (W, 30, True), (R, 300, False)))
    assert len(acts) == 1
    assert acts[0].seconds == 700 * 60
    assert acts[0].end - acts[0].start == timedelta(minutes=730)
    assert len(notes) == 1


def test_work_and_availability_form_one_interruption() -> None:
    acts, _ = merge_ferry_interruptions(
        _seq((R, 400, False), (W, 20, True), (A, 20, True), (R, 400, False), (W, 10, True),
             (R, 300, False))
    )  # fmt: skip
    assert len(acts) == 1
    assert acts[0].seconds == 1100 * 60


def test_limits_are_enforced() -> None:
    # 61 minutes in total: the second interruption is not merged
    acts, _ = merge_ferry_interruptions(
        _seq((R, 400, False), (W, 30, True), (R, 300, False), (W, 31, True), (R, 300, False))
    )
    assert [a.kind for a in acts] == [R, W, R]


def test_interruption_at_edge_or_without_rest_is_ordinary_work() -> None:
    for acts in (
        _seq((R, 300, False), (W, 30, True)),
        _seq((W, 30, True), (R, 300, False)),
        _seq((R, 300, False), (W, 30, True), (D, 60, False)),
    ):
        merged, notes = merge_ferry_interruptions(acts)
        assert merged == acts
        assert notes == []


def test_short_rest_around_interruption_is_not_merged() -> None:
    acts = _seq((R, 30, False), (W, 20, True), (R, 30, False))
    merged, _ = merge_ferry_interruptions(acts)
    assert merged == acts


def test_weekly_rest_note_mentions_conditions() -> None:
    _, notes = merge_ferry_interruptions(_seq((R, 1500, False), (W, 30, True), (R, 1500, False)))
    assert "8h or more" in notes[0]


def test_ferry_flag_on_driving_is_ignored_with_warning() -> None:
    tl = normalise([Activity(T0, T0 + timedelta(hours=1), D, ferry=True)])
    assert not tl.activities[0].ferry
    assert any("ignored" in w for w in tl.warnings)


def test_flagged_and_unflagged_work_are_not_merged() -> None:
    tl = normalise(_seq((R, 300, False), (W, 10, False), (W, 10, True), (R, 300, False)))
    assert [a.kind for a in tl.activities] == [R, W, W, R]


def test_input_formats_carry_the_flag() -> None:
    js = load_json(
        '{"start": "2025-01-06T00:00:00Z", "sequence": [["rest", "5h"], ["work", "20m", "ferry"],'
        ' {"type": "availability", "duration": "10m", "ferry": true}, ["rest", "5h"]]}'
    )
    assert [a.ferry for a in js] == [False, True, True, False]
    js2 = load_json(
        '[{"start": "2025-01-06T00:00:00Z", "end": "2025-01-06T00:30:00Z",'
        ' "type": "work", "ferry": true}]'
    )
    assert js2[0].ferry
    csv_text = (
        "start,end,type,ferry\n"
        "2025-01-06T00:00:00Z,2025-01-06T05:00:00Z,rest,\n"
        "2025-01-06T05:00:00Z,2025-01-06T05:30:00Z,work,yes\n"
    )
    assert [a.ferry for a in load_csv(csv_text)] == [False, True]


def test_report_warning_and_net_rest_in_daily_period() -> None:
    acts = _seq(
        (R, 48 * 60, False), (D, 270, False), (R, 45, False), (D, 270, False), (W, 30, False),
        (R, 330, False), (W, 60, True), (R, 390, False), (D, 120, False), (R, 720, False),
    )  # fmt: skip
    rep = analyze(acts)
    assert rep.daily_periods[0].rest_type == "regular"
    assert abs(rep.daily_periods[0].rest_hours - 12.0) < 0.01
    assert any("Art. 9(1)" in w for w in rep.warnings)


def test_reduced_daily_rest_is_not_merged() -> None:
    # net rest 9h20 (5h + 4h20) around a 20 min interruption: not a regular daily rest
    acts = _seq((R, 300, False), (W, 20, True), (R, 260, False))
    merged, notes = merge_ferry_interruptions(acts)
    assert merged == acts
    assert notes == []
    # exactly 11h net is merged, 10h59 is not
    assert (
        len(merge_ferry_interruptions(_seq((R, 360, False), (W, 20, True), (R, 300, False)))[0])
        == 1
    )
    assert (
        len(merge_ferry_interruptions(_seq((R, 360, False), (W, 20, True), (R, 299, False)))[0])
        == 3
    )


def test_reduced_daily_rest_with_ferry_reports_infringement() -> None:
    acts = _seq(
        (R, 48 * 60, False), (D, 270, False), (R, 45, False), (D, 270, False),
        (R, 300, False), (W, 20, True), (R, 260, False), (D, 120, False), (R, 720, False),
    )  # fmt: skip
    rep = analyze(acts)
    assert any(i.rule == "daily_rest" for i in rep.infringements)
    assert not any("Art. 9(1)" in w for w in rep.warnings)


def test_ferry_on_rest_is_ignored_with_warning() -> None:
    tl = normalise([Activity(T0, T0 + timedelta(minutes=30), R, ferry=True)])
    assert not tl.activities[0].ferry
    assert any("ignored on rest" in w for w in tl.warnings)


def test_json_flags_must_be_booleans() -> None:
    for bad in ('"false"', '"no"', '"true"', "1", "[]", "{}", "null"):
        for flag in ("ferry", "weekly"):
            objs = (
                '[{"start": "2025-01-06T00:00:00Z", "end": "2025-01-06T00:30:00Z", '
                f'"type": "work", "{flag}": {bad}}}]',
                '{"start": "2025-01-06T00:00:00Z", "sequence": '
                f'[{{"type": "work", "duration": "20m", "{flag}": {bad}}}]}}',
            )
            for text in objs:
                with pytest.raises(ValidationError, match=flag):
                    load_json(text)
    ok = load_json(
        '{"start": "2025-01-06T00:00:00Z", "sequence": '
        '[{"type": "work", "duration": "20m", "ferry": false, "weekly": false}]}'
    )
    assert not ok[0].ferry


def test_cli_rejects_non_boolean_ferry(tmp_path: Path) -> None:
    f = tmp_path / "b.json"
    f.write_text(
        '{"start": "2025-01-06T00:00:00Z", "sequence": '
        '[["rest", "5h"], {"type": "work", "duration": "20m", "ferry": "false"}, ["rest", "9h"]]}',
        encoding="utf-8",
    )
    assert cli_main(["validate", str(f)]) == 2
