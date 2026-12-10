"""Golden scenario tests: testdata/scenarios/*.json (see testdata/README.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eu_drivers_hours import Options, ValidationError, analyze, normalise, remaining
from eu_drivers_hours.model import activities_from_obj, parse_time

SCENARIOS = sorted((Path(__file__).parent.parent / "testdata" / "scenarios").glob("*.json"))


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _cmp(actual: object, expected: object) -> bool:
    if isinstance(expected, float) and isinstance(actual, (int, float)):
        return abs(actual - expected) < 0.01
    return actual == expected


def test_enough_scenarios() -> None:
    assert len(SCENARIOS) >= 25


@pytest.mark.parametrize("path", SCENARIOS, ids=[p.stem for p in SCENARIOS])
def test_scenario(path: Path) -> None:
    sc = _load(path)
    exp = sc["expected"]
    opts = Options(**sc.get("options", {}))
    if "error" in exp:
        with pytest.raises(ValidationError, match=exp["error"]):
            normalise(activities_from_obj(sc["input"]))
        return
    tl = normalise(activities_from_obj(sc["input"]), opts.gap_policy)
    rep = analyze(tl, opts)

    got = sorted(
        (i.rule, i.annex_iii or "", i.severity or "", round(i.measured_hours or 0, 2))
        for i in rep.infringements
    )
    want = sorted(
        (e["rule"], e["annex_iii"] or "", e["severity"] or "", round(e["measured_hours"] or 0, 2))
        for e in exp["infringements"]
    )
    assert got == want, f"{sc['id']}: {got} != {want}"

    if "warnings" in exp:
        assert len(rep.warnings) == exp["warnings"]
    if "weekly_driving_hours" in exp:
        assert rep.weekly_driving_hours == pytest.approx(exp["weekly_driving_hours"], abs=0.01)
    for key in ("daily_periods", "compensations"):
        if key in exp:
            items = [x.to_dict() for x in getattr(rep, key)]
            assert len(items) >= len(exp[key])
            for item, want_item in zip(items, exp[key], strict=False):
                for k, v in want_item.items():
                    assert _cmp(item[k], v), f"{key}.{k}: {item[k]!r} != {v!r}"
    if "remaining" in exp:
        now = parse_time(sc["now"]) if sc.get("now") else None
        rem = remaining(tl, now, opts).to_dict()
        for k, v in exp["remaining"].items():
            assert _cmp(rem[k], v), f"remaining.{k}: {rem[k]!r} != {v!r}"
