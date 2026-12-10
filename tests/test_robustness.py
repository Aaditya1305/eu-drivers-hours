"""Hostile and malformed input: property tests (hypothesis) and crash regressions.

Contract: bad input raises ``ValidationError`` in the library and gives exit code 2 with a
one-line ``error:`` message in the CLI. No other exception type may escape.
"""

from __future__ import annotations

import contextlib
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from eu_drivers_hours import (
    Activity,
    Kind,
    Options,
    ValidationError,
    analyze,
    load_csv,
    load_json,
    normalise,
    remaining,
)
from eu_drivers_hours.cli import main
from eu_drivers_hours.model import (
    MAX_SEQUENCE_ENTRIES,
    MAX_TIME,
    MIN_TIME,
    parse_duration,
    parse_time,
)

# Profiles: "ci" (default) is fast and deterministic; HYPOTHESIS_PROFILE=deep runs a long
# randomised search locally.
_COMMON = {
    "deadline": None,
    "suppress_health_check": [HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
}
settings.register_profile("ci", max_examples=200, derandomize=True, **_COMMON)
settings.register_profile("deep", max_examples=5000, **_COMMON)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci"))
UTC = timezone.utc

# ---------------------------------------------------------------- regression corpus
SEQ = '{"start": "2025-01-06T00:00:00Z", "sequence": [%s]}'
ONE = '[{"start": "%s", "end": "%s", "type": "driving"}]'
CASES: list[tuple[str, str | bytes, str]] = [
    ("nan.json", SEQ % '["driving", NaN]', "NaN is not a valid JSON number"),
    ("inf.json", SEQ % '["driving", Infinity]', "Infinity is not a valid JSON number"),
    ("ninf.json", SEQ % '["driving", -Infinity]', "-Infinity is not a valid JSON number"),
    ("big.json", SEQ % '["driving", 1e30]', "longer than the supported maximum"),
    ("bigint.json", SEQ % '["rest", 99999999999999999999]', "longer than the supported"),
    ("bigh.json", SEQ % '["rest", "99999999999h"]', "longer than the supported"),
    ("neg.json", SEQ % '["driving", -5]', "duration must be positive"),
    ("zero.json", SEQ % '["driving", "0m"]', "duration must be positive"),
    ("off_max.json", ONE % ("9999-12-31T20:00:00-05:00", "x"), "out of range"),
    ("off_min.json", ONE % ("0001-01-01T00:00:00+05:00", "x"), "out of range"),
    ("min.json", ONE % ("0001-01-01T00:00:00Z", "0001-01-01T03:00:00Z"), "supported range"),
    ("max.json", ONE % ("9999-12-31T20:00:00Z", "9999-12-31T21:00:00Z"), "supported range"),
    (
        "span.json",
        '[{"start": "2025-01-06T00:00:00Z", "end": "2025-01-06T01:00:00Z", "type": "work"},'
        ' {"start": "2525-01-06T00:00:00Z", "end": "2525-01-06T01:00:00Z", "type": "work"}]',
        "spans more than",
    ),
    ("deep.json", "[" * 100_000 + "]" * 100_000, "nested too deeply"),
    (
        "deeprep.json",
        SEQ % ('{"repeat": 1, "sequence": [' * 40 + '["rest", "1h"]' + "]}" * 40),
        "nested more than",
    ),
    (
        "hugerep.json",
        SEQ % '{"repeat": 1000000000, "sequence": [["driving", "1m"], ["rest", "1m"]]}',
        "more than 1,000,000 entries",
    ),
    ("startnum.json", '{"start": 20250106, "sequence": [["driving", "1h"]]}', "ISO 8601 string"),
    ("tsobj.json", ONE.replace('"%s"', "{}", 1) % "x", "ISO 8601 string"),
    ("typenum.json", ONE.replace('"driving"', "1") % ("a", "b"), "activity #1"),
    ("bigdigits.json", SEQ % ('["rest", ' + "9" * 5000 + "]"), "invalid JSON"),
    ("nul.csv", "start,end,type\n2025-01-06T00:00:00Z,2025-01-06T01:00:00Z,dr\x00ive\n", "CSV"),
    ("field.csv", 'start,end,type\n"' + "a" * 200_000 + '",x,y\n', "field larger"),
    ("line.csv", "start,end,type\n2025-01-06T00:00:00Z,nope,driving\n", "CSV line 2"),
    ("latin1.json", b'[{"start": "\xe9"}]', "not UTF-8 text"),
    ("utf16.csv", "start,end,type\n".encode("utf-16"), "not UTF-8 text"),
    ("empty.json", "", "invalid JSON"),
]


@pytest.mark.parametrize(("name", "content", "expected"), CASES, ids=[c[0] for c in CASES])
def test_cli_hostile_input_exit_2(tmp_path, capsys, name, content, expected) -> None:
    p = tmp_path / name
    if isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(content, encoding="utf-8")
    for command in ("check", "remaining", "validate"):
        assert main([command, str(p)]) == 2
        err = capsys.readouterr().err
        assert err.startswith("error: ")
        assert expected in err
        assert "Traceback" not in err
        assert len(err) < 600  # long input values are truncated in messages


def test_cli_missing_file_and_directory(tmp_path, capsys) -> None:
    assert main(["check", str(tmp_path / "nope.json")]) == 2
    assert "nope.json" in capsys.readouterr().err
    assert main(["check", str(tmp_path)]) == 2
    assert capsys.readouterr().err.startswith("error: ")


def test_cli_bad_now(tmp_path, capsys) -> None:
    p = tmp_path / "a.json"
    p.write_text(SEQ % '["driving", "1h"]', encoding="utf-8")
    for now, expected in (
        ("yesterday", "--now: invalid timestamp"),
        ("2025-01-06T00:00:00", "--now: timestamp"),
        ("9999-01-01T00:00:00Z", "--now: timestamp"),
        ("2025-01-05T00:00:00Z", "must be after the first activity"),
        ("2900-01-01T00:00:00Z", "spans more than"),
    ):
        assert main(["remaining", str(p), "--now", now]) == 2
        assert expected in capsys.readouterr().err


def test_cli_internal_error_exit_3(tmp_path, capsys, monkeypatch) -> None:
    p = tmp_path / "a.json"
    p.write_text(SEQ % '["driving", "1h"]', encoding="utf-8")

    def boom(*_a, **_k):
        raise RuntimeError("synthetic")

    monkeypatch.setattr("eu_drivers_hours.cli.analyze", boom)
    assert main(["check", str(p)]) == 3
    err = capsys.readouterr().err
    assert err.startswith("internal error: RuntimeError: synthetic")
    assert "issues" in err


def test_long_values_are_truncated_in_messages() -> None:
    with pytest.raises(ValidationError) as info:
        load_json(ONE % ("x" * 10_000, "y"))
    assert len(str(info.value)) < 200


def test_sequence_limit_is_exact() -> None:
    ok = SEQ % f'{{"repeat": {MAX_SEQUENCE_ENTRIES // 2}, "sequence": [["work", 1], ["rest", 1]]}}'
    assert len(load_json(ok)) == MAX_SEQUENCE_ENTRIES
    over = SEQ % f'["work", 1], {{"repeat": {MAX_SEQUENCE_ENTRIES}, "sequence": [["rest", 1]]}}'
    with pytest.raises(ValidationError, match="more than"):
        load_json(over)


# ---------------------------------------------------------------- library input checks
T0 = datetime(2025, 1, 6, tzinfo=UTC)


def test_naive_and_foreign_activities_rejected() -> None:
    naive = datetime(2025, 1, 6)
    with pytest.raises(ValidationError, match="naive"):
        normalise([Activity(naive, naive + timedelta(hours=1), Kind.DRIVING)])
    with pytest.raises(ValidationError, match="must be a datetime"):
        normalise([Activity("2025-01-06", T0, Kind.DRIVING)])  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="expected an Activity"):
        normalise([("2025", "2026", "driving")])  # type: ignore[list-item]
    with pytest.raises(ValidationError, match="unknown activity type"):
        normalise([Activity(T0, T0 + timedelta(hours=1), "flying")])  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="supported range"):
        normalise([Activity(datetime(1800, 1, 1, tzinfo=UTC), T0, Kind.REST)])


def test_non_utc_and_string_kinds_are_normalised() -> None:
    cet = timezone(timedelta(hours=1))
    start = datetime(2025, 1, 6, 1, 0, tzinfo=cet)  # = 00:00 UTC
    tl = normalise([Activity(start, start + timedelta(hours=2), "driving")])  # type: ignore[arg-type]
    a = tl.activities[0]
    assert a.start == T0 and a.start.tzinfo is UTC and a.kind is Kind.DRIVING
    # week boundaries are Monday 00:00 UTC whatever offset the caller used
    assert (
        analyze(tl).to_dict()
        == analyze([Activity(T0, T0 + timedelta(hours=2), Kind.DRIVING)]).to_dict()
    )


def test_remaining_now_checks() -> None:
    acts = [Activity(T0, T0 + timedelta(hours=2), Kind.DRIVING)]
    with pytest.raises(ValidationError, match="timezone-aware"):
        remaining(acts, now=datetime(2025, 1, 6, 1))
    with pytest.raises(ValidationError, match="after the first activity"):
        remaining(acts, now=T0)
    with pytest.raises(ValidationError):
        remaining(acts, now=datetime.max.replace(tzinfo=timezone(timedelta(hours=-5))))
    assert remaining(acts, now=T0 + timedelta(hours=1)).daily_driving_hours == 1


# ---------------------------------------------------------------- property tests
json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False)
    | st.text(max_size=30)
    | st.sampled_from(
        [
            "2025-01-06T00:00:00Z",
            "0001-01-01T00:00:00+05:00",
            "9999-12-31T23:59:59-23:59",
            "4h30m",
            "driving",
            "rest",
            "ferry",
            "weekly",
        ]
    ),
    lambda inner: (
        st.lists(inner, max_size=6)
        | st.dictionaries(
            st.sampled_from(
                ["start", "end", "type", "sequence", "activities", "repeat", "duration"]
            )
            | st.text(max_size=5),
            inner,
            max_size=6,
        )
    ),
    max_leaves=30,
)


def _engine_must_not_crash(acts: list[Activity]) -> None:
    for opts in (Options(), Options(international_goods=True, multi_manning=True)):
        json.dumps(analyze(acts, opts).to_dict())
    json.dumps(remaining(acts).to_dict())


@given(json_values)
def test_property_any_json_value(obj: object) -> None:
    try:
        acts = load_json(json.dumps(obj))
        if acts:
            _engine_must_not_crash(acts)
    except ValidationError:
        pass


@given(st.text(max_size=300))
def test_property_any_text_as_json_or_csv(text: str) -> None:
    for loader in (load_json, load_csv):
        try:
            acts = loader(text)
            if acts:
                _engine_must_not_crash(acts)
        except ValidationError:
            pass


@given(st.text(max_size=40))
def test_property_parse_time(text: str) -> None:
    try:
        dt = parse_time(text)
    except ValidationError:
        return
    assert dt.tzinfo is UTC and MIN_TIME <= dt < MAX_TIME


@given(st.one_of(st.floats(), st.integers(), st.text(max_size=20), st.none(), st.booleans()))
def test_property_parse_duration(value: object) -> None:
    try:
        d = parse_duration(value)  # type: ignore[arg-type]
    except ValidationError:
        return
    assert d > timedelta(0)


aware = st.datetimes(
    min_value=datetime(1899, 12, 1),
    max_value=datetime(9000, 2, 1),
    timezones=st.sampled_from([UTC, timezone(timedelta(hours=14)), timezone(-timedelta(hours=12))]),
)


@given(
    st.lists(
        st.tuples(aware, st.integers(1, 60 * 24 * 10), st.sampled_from(list(Kind))), max_size=8
    )
)
def test_property_library_activities(items) -> None:
    acts = [Activity(s, s + timedelta(minutes=m), k) for s, m, k in items]
    with contextlib.suppress(ValidationError):
        _engine_must_not_crash(acts)


@given(st.binary(max_size=200), st.sampled_from(["x.json", "x.csv"]))
def test_property_cli_any_bytes(tmp_path_factory, data: bytes, name: str) -> None:
    p = tmp_path_factory.mktemp("cli") / name
    p.write_bytes(data)
    assert main(["check", str(p)]) in (0, 1, 2)
