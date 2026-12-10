"""Multi-manning (Art. 8(5)) and the four-week condition (Art. 8(6) 3rd subpara)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from eu_drivers_hours import Activity, Kind, Options, analyze, remaining
from eu_drivers_hours.cli import main

ROOT = Path(__file__).parent.parent
T0 = datetime(2025, 1, 4, tzinfo=timezone.utc)  # Saturday


def _build(spec: list[tuple[str, float]]) -> list[Activity]:
    t, out = T0, []
    for kind, hours in spec:
        end = t + timedelta(hours=hours)
        out.append(Activity(t, end, Kind(kind)))
        t = end
    return out


def _cycle(rest: float) -> list[tuple[str, float]]:
    # 4h30 driving, 45 min break, 4h30 driving, availability, rest; 30h in total
    return [
        ("driving", 4.5),
        ("rest", 0.75),
        ("driving", 4.5),
        ("availability", 20.25 - rest),
        ("rest", rest),
    ]


def test_multi_manning_9h_rest_inside_30h_window() -> None:
    acts = _build([("rest", 48), *_cycle(9), *_cycle(9), ("rest", 45)])
    assert analyze(acts, Options(multi_manning=True)).infringements == []
    single = analyze(acts).infringements
    assert {i.article for i in single} == {"Art. 8(2)"}


def test_multi_manning_rest_after_30h_is_infringement() -> None:
    # 9h rest that ends 31h after the previous rest: only 8h fall inside the 30h window
    spec = [("rest", 48), *_cycle(9), ("driving", 4.5), ("rest", 0.75), ("driving", 4.5)]
    spec += [("availability", 12.25), ("rest", 9), ("driving", 2), ("rest", 50)]
    rep = analyze(_build(spec), Options(multi_manning=True))
    d = [i for i in rep.infringements if i.rule == "daily_rest"]
    assert [(i.article, i.annex_iii, i.measured_hours) for i in d] == [("Art. 8(5)", "D10", 8.0)]


def test_multi_manning_does_not_consume_reductions() -> None:
    # Five 9h rests in a row: no Art. 8(4) infringement in multi-manning
    spec = [("rest", 48)]
    for _ in range(5):
        spec += _cycle(9)
    spec += [("rest", 45)]
    rep = analyze(_build(spec), Options(multi_manning=True))
    assert rep.infringements == []
    assert all(p.rest_type in ("multi_manning", "regular") for p in rep.daily_periods)


def test_multi_manning_remaining_deadline() -> None:
    acts = _build([("rest", 48), *_cycle(9), ("driving", 2)])
    rem = remaining(acts, options=Options(multi_manning=True))
    open_start = T0 + timedelta(hours=48 + 30)
    assert rem.daily_rest_latest_start == open_start + timedelta(hours=21)
    rem_single = remaining(acts)
    assert rem_single.daily_rest_latest_start != rem.daily_rest_latest_start


def _week(rest: float) -> list[tuple[str, float]]:
    day = [("driving", 3), ("rest", 0.75), ("driving", 3), ("rest", 17.25)]
    return [*day * 4, ("driving", 3), ("rest", 0.75), ("driving", 3), ("rest", rest)]


def _four_week(rests: list[float]) -> list[Activity]:
    spec: list[tuple[str, float]] = [("rest", 48)]
    for r in rests:
        spec += _week(r)
    spec += [("driving", 3), ("rest", 0.75), ("driving", 3), ("rest", 17.25)] * 6
    return _build(spec)


def _four_week_rules(acts: list[Activity], international: bool = True) -> list[str]:
    rep = analyze(acts, Options(international_goods=international))
    return [i.rule for i in rep.infringements]


def test_four_week_condition_met_with_two_regular_after_pair() -> None:
    # G R R G G R R G: every four-week window around a pair has two regular rests
    acts = _four_week([45, 24, 24, 87, 45, 24, 24, 87])
    assert _four_week_rules(acts) == []


def test_four_week_condition_broken() -> None:
    acts = _four_week([45, 24, 24, 87, 24, 24, 87])
    rules = _four_week_rules(acts)
    assert rules.count("four_week_weekly_rests") == 1
    rep = analyze(acts, Options(international_goods=True))
    inf = next(i for i in rep.infringements if i.rule == "four_week_weekly_rests")
    assert inf.severity is None and inf.annex_iii is None
    assert inf.start.weekday() == 0 and inf.end - inf.start == timedelta(weeks=4)


def test_four_week_condition_only_when_pair_taken() -> None:
    # Without the derogation the second reduced rest is D16-D18; no four-week report
    acts = _four_week([45, 24, 24, 87, 24, 24, 87])
    assert "four_week_weekly_rests" not in _four_week_rules(acts, international=False)
    # Alternating reduced/regular never uses the derogation
    acts = _four_week([45, 24, 66, 24, 66, 24, 66])
    assert "four_week_weekly_rests" not in _four_week_rules(acts)


@pytest.mark.parametrize("cmd", ["check", "remaining"])
def test_cli_multi_manning_flag(cmd: str, capsys: pytest.CaptureFixture[str]) -> None:
    f = str(ROOT / "examples" / "multi_manning.json")
    assert main([cmd, f, "--multi-manning"]) == 0
    capsys.readouterr()
    if cmd == "check":
        assert main([cmd, f]) == 1
