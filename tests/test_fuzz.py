"""Seeded randomised robustness tests: arbitrary input must never crash the engine."""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from eu_drivers_hours import (
    Activity,
    Kind,
    ValidationError,
    analyze,
    load_csv,
    load_json,
    remaining,
)
from eu_drivers_hours.cli import main

KINDS = list(Kind)
EPOCH = datetime(2025, 1, 1, tzinfo=timezone.utc)


def _random_activities(rng: random.Random) -> list[Activity]:
    """Random gap-free activities with odd lengths, flags and boundary-aligned durations."""
    t = EPOCH + timedelta(minutes=rng.choice([0, 7, 1440 * 3 + 1]))
    out = []
    for _ in range(rng.randint(1, 60)):
        kind = rng.choice(KINDS)
        if rng.random() < 0.3:
            minutes = rng.choice([1, 15, 30, 45, 180, 540, 660, 1440, 2700, 3000, 9000])
        else:
            minutes = rng.randint(1, 1500)
        end = t + timedelta(minutes=minutes)
        out.append(
            Activity(
                t,
                end,
                kind,
                weekly=kind == Kind.REST and rng.random() < 0.1,
                ferry=kind in (Kind.WORK, Kind.AVAILABILITY) and rng.random() < 0.5,
            )
        )
        t = end
    return out


@pytest.mark.parametrize("seed", range(150))
def test_random_timelines_never_crash(seed: int) -> None:
    rng = random.Random(seed)
    acts = _random_activities(rng)
    for international, multi in ((False, False), (True, False), (False, True), (True, True)):
        rep = analyze(acts, _opts(international, multi))
        assert rep.infringements == sorted(rep.infringements, key=lambda x: (x.start, x.rule))
        for i in rep.infringements:
            assert i.start <= i.end
            assert i.measured_hours is None or i.measured_hours >= 0
        json.dumps(rep.to_dict())
    end = acts[-1].end
    mid = max(acts[0].start + timedelta(minutes=1), end - timedelta(minutes=rng.randint(1, 600)))
    for now in (end, mid, end + timedelta(hours=30)):
        rem = remaining(acts, now=now)
        assert rem.driving_left_hours >= 0
        rem_mm = remaining(acts, now=now, options=_opts(True, True))
        assert rem_mm.daily_left_hours >= 0
        assert rem.daily_left_hours >= 0
        json.dumps(rem.to_dict())


def _opts(international: bool, multi_manning: bool = False):
    from eu_drivers_hours import Options

    return Options(international_goods=international, multi_manning=multi_manning)


def _mutate(rng: random.Random, value: object, depth: int = 0) -> object:
    """Randomly corrupt a JSON-like value (wrong types, missing keys, odd numbers)."""
    junk = [None, True, -1, 0, 1.5, 10**30, "", "x", "4h30m", "2025-01-01", [], {}, [1, 2], "\x00"]
    r = rng.random()
    if r < 0.15 or depth > 4:
        return rng.choice(junk)
    if isinstance(value, dict):
        out = {k: _mutate(rng, v, depth + 1) if rng.random() < 0.4 else v for k, v in value.items()}
        if out and rng.random() < 0.2:
            out.pop(rng.choice(list(out)))
        return out
    if isinstance(value, list):
        out = [_mutate(rng, v, depth + 1) if rng.random() < 0.4 else v for v in value]
        if out and rng.random() < 0.2:
            out.pop(rng.randrange(len(out)))
        return out
    return rng.choice(junk) if r < 0.5 else value


BASE_OBJECTS = [
    {
        "activities": [
            {"start": "2025-01-06T00:00:00Z", "end": "2025-01-06T04:30:00Z", "type": "driving"},
            {"start": "2025-01-06T04:30:00Z", "end": "2025-01-06T05:15:00Z", "type": "rest"},
        ]
    },
    {
        "start": "2025-01-06T00:00:00Z",
        "sequence": [
            ["driving", "4h30m"],
            ["rest", "45m"],
            {"repeat": 2, "sequence": [["work", "1h"]]},
        ],
    },
    [{"start": "2025-01-06T00:00:00Z", "end": "2025-01-06T01:00:00Z", "type": "work", "ferry": 1}],
]


@pytest.mark.parametrize("seed", range(300))
def test_malformed_json_gives_validation_error_only(seed: int) -> None:
    rng = random.Random(seed)
    obj = _mutate(rng, rng.choice(BASE_OBJECTS))
    try:
        acts = load_json(json.dumps(obj))
        if acts:
            analyze(acts)
    except (ValidationError, OverflowError):
        pass


@pytest.mark.parametrize("seed", range(100))
def test_malformed_csv_gives_validation_error_only(seed: int) -> None:
    rng = random.Random(seed)
    rows = ["start,end,type,weekly,ferry"]
    for _ in range(rng.randint(0, 5)):
        cells = [
            rng.choice(["2025-01-06T00:00:00Z", "2025-01-06T01:00:00+01:00", "nope", "", "2025"]),
            rng.choice(["2025-01-06T02:00:00Z", "2025-01-06T00:00:00Z", "nope", ""]),
            rng.choice(["driving", "rest", "work", "availability", "x", ""]),
            rng.choice(["", "true", "0", "maybe"]),
            rng.choice(["", "yes", "no"]),
        ]
        rows.append(",".join(cells[: rng.randint(2, 5)]))
    try:
        acts = load_csv("\n".join(rows))
        if acts:
            analyze(acts)
    except (ValidationError, OverflowError):
        pass


def test_cli_rejects_garbage_with_exit_code_2(tmp_path, capsys) -> None:
    for name, text in (("a.json", "{not json"), ("b.json", "[1, 2]"), ("c.csv", "a,b\n1,2\n")):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        assert main(["check", str(p)]) == 2
    capsys.readouterr()
