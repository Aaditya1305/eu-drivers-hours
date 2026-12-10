"""Activity model, input parsing (JSON / CSV) and timeline normalisation.

Activities follow the four tachograph activity types of Regulation (EU) No 165/2014
(driving, other work, availability, break/rest). Rest and break are the same
recorded activity; Regulation (EC) No 561/2006 distinguishes them only by
duration and purpose (Art. 4(d), 4(f)).
"""

from __future__ import annotations

import csv
import errno
import io
import json
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any


class Kind(str, Enum):
    """Activity kind."""

    DRIVING = "driving"
    WORK = "work"
    AVAILABILITY = "availability"
    REST = "rest"


_ALIASES: dict[str, Kind] = {
    "driving": Kind.DRIVING,
    "drive": Kind.DRIVING,
    "d": Kind.DRIVING,
    "work": Kind.WORK,
    "other_work": Kind.WORK,
    "other work": Kind.WORK,
    "w": Kind.WORK,
    "availability": Kind.AVAILABILITY,
    "available": Kind.AVAILABILITY,
    "poa": Kind.AVAILABILITY,
    "a": Kind.AVAILABILITY,
    "rest": Kind.REST,
    "break": Kind.REST,
    "break/rest": Kind.REST,
    "break_rest": Kind.REST,
    "r": Kind.REST,
}


class ValidationError(ValueError):
    """Raised when an activity timeline is invalid."""


# Input limits. They are tool limits (not legal values): they keep every date computation
# inside Python's datetime range and bound memory/time on hostile input.
MIN_TIME = datetime(1900, 1, 1, tzinfo=timezone.utc)
"""Earliest accepted timestamp (inclusive)."""
MAX_TIME = datetime(9000, 1, 1, tzinfo=timezone.utc)
"""Latest accepted timestamp (exclusive)."""
MAX_SPAN = timedelta(days=36525)
"""Longest accepted timeline and longest single duration (100 years)."""
MAX_SEQUENCE_ENTRIES = 1_000_000
"""Most entries a compact ``sequence`` may expand to (``repeat`` included)."""
MAX_NESTING = 32
"""Deepest accepted nesting of ``repeat`` blocks."""
_SHOW = 80


def _short(value: Any) -> str:
    """``repr`` of an input value, truncated so error messages stay readable."""
    text = repr(value)
    return text if len(text) <= _SHOW else text[: _SHOW - 3] + "..."


def _context(where: str, exc: ValidationError) -> ValidationError:
    """Prefix a validation error with its location (activity index, CSV line)."""
    return ValidationError(f"{where}: {exc}")


def _check_range(dt: datetime, what: str) -> datetime:
    if not MIN_TIME <= dt < MAX_TIME:
        raise ValidationError(
            f"{what} {dt.isoformat()} is outside the supported range "
            f"{MIN_TIME.year}-01-01 to {MAX_TIME.year}-01-01 (UTC)"
        )
    return dt


@dataclass(frozen=True)
class Activity:
    """One activity interval [start, end) in UTC."""

    start: datetime
    end: datetime
    kind: Kind
    weekly: bool = False
    """Explicit declaration that this rest is (intended as) a weekly rest period."""
    ferry: bool = False
    """Other work / availability that interrupts a rest on a ferry or train (Art. 9(1))."""
    gaps: tuple[tuple[datetime, datetime], ...] = ()
    """Ferry/train interruptions inside a rest block (set by the engine, not by input)."""

    @property
    def seconds(self) -> int:
        """Duration in seconds; interruptions inside a rest block (``gaps``) do not count."""
        return self.net_between(self.start, self.end)

    def net_between(self, start: datetime, end: datetime) -> int:
        """Seconds of ``[start, end)`` inside this activity, minus its interruptions."""
        lo, hi = max(start, self.start), min(end, self.end)
        total = max(0, int((hi - lo).total_seconds()))
        for g_start, g_end in self.gaps:
            total -= max(0, int((min(hi, g_end) - max(lo, g_start)).total_seconds()))
        return total


@dataclass
class Timeline:
    """A normalised, validated, gap-free sequence of activities."""

    activities: list[Activity]
    warnings: list[str] = field(default_factory=list)

    @property
    def start(self) -> datetime:
        return self.activities[0].start

    @property
    def end(self) -> datetime:
        return self.activities[-1].end


def parse_kind(value: Any) -> Kind:
    if isinstance(value, Kind):
        return value
    if not isinstance(value, str):
        raise ValidationError(f"activity type must be a string, got {_short(value)}")
    key = value.strip().lower()
    if key not in _ALIASES:
        raise ValidationError(f"unknown activity type {_short(value)}")
    return _ALIASES[key]


def parse_time(value: Any) -> datetime:
    """Parse an ISO 8601 timestamp; it must carry a UTC offset ('Z' or '+hh:mm').

    The result is in UTC and must lie in ``[MIN_TIME, MAX_TIME)``.
    """
    if not isinstance(value, str):
        raise ValidationError(f"timestamp must be an ISO 8601 string, got {_short(value)}")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(f"invalid timestamp {_short(value)}") from exc
    if dt.tzinfo is None:
        raise ValidationError(f"timestamp {_short(value)} has no UTC offset; use e.g. 'Z'")
    try:
        utc = dt.astimezone(timezone.utc)
    except OverflowError as exc:
        raise ValidationError(f"timestamp {_short(value)} is out of range") from exc
    return _check_range(utc, "timestamp")


_DUR = re.compile(r"^\s*(?:(\d+(?:\.\d+)?)h)?\s*(?:(\d+(?:\.\d+)?)m(?:in)?)?\s*$")


def parse_duration(value: str | int | float) -> timedelta:
    """Parse '4h30m', '45m', '11h' or a number of minutes.

    The duration must be positive, finite and at most ``MAX_SPAN``.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minutes = float(value)
    elif isinstance(value, str):
        m = _DUR.match(value)
        if not m or not (m.group(1) or m.group(2)):
            raise ValidationError(f"invalid duration {_short(value)}")
        minutes = float(m.group(1) or 0) * 60 + float(m.group(2) or 0)
    else:
        raise ValidationError(f"invalid duration {_short(value)}")
    if not math.isfinite(minutes):
        raise ValidationError(f"duration must be a finite number, got {_short(value)}")
    if minutes <= 0:
        raise ValidationError(f"duration must be positive, got {_short(value)}")
    if minutes > MAX_SPAN.total_seconds() / 60:
        raise ValidationError(
            f"duration {_short(value)} is longer than the supported maximum of {MAX_SPAN.days} days"
        )
    result = timedelta(minutes=minutes)
    if result <= timedelta(0):
        raise ValidationError(f"duration {_short(value)} rounds to zero")
    return result


def _flag(item: dict[str, Any], name: str) -> bool:
    """Read an optional boolean flag from a JSON object; non-booleans are rejected."""
    value = item.get(name, False)
    if not isinstance(value, bool):
        raise ValidationError(f"'{name}' must be true or false, got {_short(value)}")
    return value


def _activity_from_dict(item: Any) -> Activity:
    if not isinstance(item, dict):
        raise ValidationError(
            f"activity {_short(item)} must be an object with 'start', 'end' and 'type' "
            "(a list of [type, duration] pairs needs the form {'start': ..., 'sequence': [...]})"
        )
    try:
        start = parse_time(item["start"])
        end = parse_time(item["end"])
        kind = parse_kind(item["type"])
    except KeyError as exc:
        raise ValidationError(f"activity {_short(item)} is missing field {exc}") from exc
    return Activity(start, end, kind, _flag(item, "weekly"), _flag(item, "ferry"))


def activities_from_sequence(start: str, sequence: Sequence[Any]) -> list[Activity]:
    """Expand a compact sequence ``[[type, duration], ...]`` starting at ``start``."""
    try:
        t = parse_time(start)
    except ValidationError as exc:
        raise _context("sequence start", exc) from None
    out: list[Activity] = []
    for n, entry in enumerate(_expand(sequence)):
        try:
            if isinstance(entry, dict):
                if "type" not in entry or "duration" not in entry:
                    raise ValidationError(
                        f"sequence entry {_short(entry)} needs 'type' and 'duration'"
                    )
                kind = parse_kind(entry["type"])
                dur = parse_duration(entry["duration"])
                weekly = _flag(entry, "weekly")
                ferry = _flag(entry, "ferry")
            elif not isinstance(entry, (list, tuple)) or len(entry) < 2:
                raise ValidationError(
                    f"sequence entry {_short(entry)} must be [type, duration] or an object"
                )
            else:
                kind = parse_kind(entry[0])
                dur = parse_duration(entry[1])
                flags = entry[2:]
                for flag in flags:
                    if flag not in ("weekly", "ferry"):
                        raise ValidationError(
                            f"sequence entry marker must be 'weekly' or 'ferry', got {_short(flag)}"
                        )
                weekly = "weekly" in flags
                ferry = "ferry" in flags
            end = _check_range(t + dur, "sequence reaches")
        except ValidationError as exc:
            raise _context(f"sequence entry #{n + 1}", exc) from None
        out.append(Activity(t, end, kind, weekly, ferry))
        t = end
    return out


def _expand(sequence: Sequence[Any], depth: int = 0) -> list[Any]:
    """Expand ``{"repeat": n, "sequence": [...]}`` entries (nesting allowed).

    At most ``MAX_NESTING`` levels and ``MAX_SEQUENCE_ENTRIES`` expanded entries.
    """
    if not isinstance(sequence, (list, tuple)):
        raise ValidationError("'sequence' must be a list")
    if depth > MAX_NESTING:
        raise ValidationError(f"'repeat' blocks are nested more than {MAX_NESTING} levels deep")
    out: list[Any] = []
    for entry in sequence:
        if isinstance(entry, dict) and "repeat" in entry:
            count = entry["repeat"]
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValidationError(
                    f"'repeat' must be a non-negative integer, got {_short(count)}"
                )
            inner = _expand(entry.get("sequence", []), depth + 1)
            if len(out) + len(inner) * count > MAX_SEQUENCE_ENTRIES:
                raise ValidationError(
                    f"sequence expands to more than {MAX_SEQUENCE_ENTRIES:,} entries"
                )
            out.extend(inner * count)
        else:
            out.append(entry)
            if len(out) > MAX_SEQUENCE_ENTRIES:
                raise ValidationError(
                    f"sequence expands to more than {MAX_SEQUENCE_ENTRIES:,} entries"
                )
    return out


def activities_from_obj(obj: Any) -> list[Activity]:
    """Build activities from decoded JSON (see README for the accepted shapes)."""
    if isinstance(obj, list):
        return _activities_from_list(obj)
    if isinstance(obj, dict):
        if "sequence" in obj:
            if "start" not in obj:
                raise ValidationError("a 'sequence' needs a 'start' timestamp")
            return activities_from_sequence(obj["start"], obj["sequence"])
        if "activities" in obj:
            if not isinstance(obj["activities"], list):
                raise ValidationError("'activities' must be a list")
            return _activities_from_list(obj["activities"])
    raise ValidationError(
        "JSON must be a list of activities or an object with 'activities' or 'sequence'"
    )


def _activities_from_list(items: list[Any]) -> list[Activity]:
    out = []
    for n, item in enumerate(items):
        try:
            out.append(_activity_from_dict(item))
        except ValidationError as exc:
            raise _context(f"activity #{n + 1}", exc) from None
    return out


def _reject_constant(name: str) -> Any:
    raise ValidationError(f"invalid JSON: {name} is not a valid JSON number")


def load_json(text: str) -> list[Activity]:
    """Parse activities from JSON text; every input problem raises ``ValidationError``."""
    try:
        obj = json.loads(text, parse_constant=_reject_constant)
    except ValidationError:
        raise
    except RecursionError:
        raise ValidationError("invalid JSON: nested too deeply") from None
    except ValueError as exc:  # JSONDecodeError, integer string conversion limit
        raise ValidationError(f"invalid JSON: {exc}") from None
    return activities_from_obj(obj)


_CSV_TRUE = {"1", "true", "yes", "y"}
_CSV_FALSE = {"", "0", "false", "no", "n"}


def _csv_flag(row: dict[str, str], name: str) -> bool:
    """Read an optional boolean CSV column; unknown values are rejected, not read as false."""
    value = row.get(name, "")
    if value.lower() in _CSV_TRUE:
        return True
    if value.lower() in _CSV_FALSE:
        return False
    raise ValidationError(
        f"'{name}' must be one of true/false, yes/no, y/n, 1/0 or empty, got {_short(value)}"
    )


def load_csv(text: str) -> list[Activity]:
    """CSV with header ``start,end,type`` and optional ``weekly`` and ``ferry`` columns."""
    # newline="" lets the csv module handle all line ends itself (csv module docs)
    reader = csv.DictReader(io.StringIO(text, newline=""))
    out = []
    try:
        if reader.fieldnames is None or not {"start", "end", "type"} <= {
            f.strip() for f in reader.fieldnames
        }:
            raise ValidationError("CSV needs a header with columns start,end,type")
        for row in reader:
            if row.get(None):  # DictReader puts surplus fields under the key None
                raise ValidationError(
                    f"CSV line {reader.line_num}: more fields than the header has columns "
                    "(unquoted comma?)"
                )
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            if not any(row.values()):
                continue
            try:
                weekly = _csv_flag(row, "weekly")
                ferry = _csv_flag(row, "ferry")
                out.append(
                    Activity(
                        parse_time(row["start"]),
                        parse_time(row["end"]),
                        parse_kind(row["type"]),
                        weekly,
                        ferry,
                    )
                )
            except ValidationError as exc:
                raise _context(f"CSV line {reader.line_num}", exc) from None
    except csv.Error as exc:
        raise ValidationError(f"invalid CSV after line {reader.line_num}: {exc}") from None
    return out


def load_bytes(data: bytes, name: str = "input", fmt: str | None = None) -> list[Activity]:
    """Parse activities from raw bytes (UTF-8, BOM accepted).

    ``fmt`` is ``"json"`` or ``"csv"``; ``None`` sniffs the first non-blank character
    (``[`` or ``{`` means JSON, anything else CSV). Every problem raises ``ValidationError``.
    """
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError(
            f"{name} is not UTF-8 text (byte {exc.start}: {exc.reason})"
        ) from None
    if fmt is None:
        fmt = "json" if text.lstrip()[:1] in ("[", "{") else "csv"
    if fmt == "csv":
        return load_csv(text)
    if fmt == "json":
        return load_json(text)
    raise ValueError(f"unknown input format {fmt!r} (expected 'json' or 'csv')")


def load_file(path: str | Path) -> list[Activity]:
    """Load a ``.csv`` or JSON file (any other suffix is read as JSON).

    Undecodable or malformed content raises ``ValidationError``; a missing or unreadable
    file raises ``OSError``.
    """
    p = Path(path)
    if p.is_dir():
        raise IsADirectoryError(errno.EISDIR, "is a directory, not a file", str(p))
    return load_bytes(p.read_bytes(), p.name, "csv" if p.suffix.lower() == ".csv" else "json")


def normalise(activities: Iterable[Activity], gap_policy: str = "rest") -> Timeline:
    """Sort, validate and merge activities into a gap-free timeline.

    * zero/negative length activities -> error
    * overlapping activities -> error
    * gaps -> filled with rest (``gap_policy='rest'``, default, with a warning) or error
    * adjacent activities of the same kind (and ferry flag) are merged
    """
    if gap_policy not in {"rest", "error"}:
        raise ValueError("gap_policy must be 'rest' or 'error'")
    items = sorted((_checked(a) for a in activities), key=lambda a: (a.start, a.end))
    if not items:
        raise ValidationError("no activities")
    warnings: list[str] = []
    out: list[Activity] = []
    for a in items:
        if a.ferry and a.kind == Kind.DRIVING:
            warnings.append(
                f"ferry flag ignored on driving at {a.start.isoformat()} "
                "(only work and availability can interrupt a rest, Art. 9(1))"
            )
        if a.ferry and a.kind == Kind.REST:
            warnings.append(
                f"ferry flag ignored on rest at {a.start.isoformat()} "
                "(only work and availability can interrupt a rest, Art. 9(1))"
            )
        if a.ferry and a.kind not in (Kind.WORK, Kind.AVAILABILITY):
            a = replace(a, ferry=False)
        if a.end <= a.start:
            raise ValidationError(
                f"activity {a.kind.value} at {a.start.isoformat()} has no positive duration"
            )
        if out:
            prev = out[-1]
            if a.start < prev.end:
                raise ValidationError(
                    f"overlap: {prev.kind.value} {prev.start.isoformat()}-{prev.end.isoformat()} and "
                    f"{a.kind.value} {a.start.isoformat()}-{a.end.isoformat()}"
                )
            if a.start > prev.end:
                if gap_policy == "error":
                    raise ValidationError(
                        f"gap from {prev.end.isoformat()} to {a.start.isoformat()}"
                    )
                warnings.append(
                    f"gap {prev.end.isoformat()} - {a.start.isoformat()} treated as rest"
                )
                if prev.kind == Kind.REST:
                    out[-1] = replace(prev, end=a.start)
                else:
                    out.append(Activity(prev.end, a.start, Kind.REST))
                prev = out[-1]
            if prev.kind == a.kind and prev.ferry == a.ferry:
                out[-1] = Activity(prev.start, a.end, a.kind, prev.weekly or a.weekly, a.ferry)
                continue
        out.append(a)
    if out[-1].end - out[0].start > MAX_SPAN:
        raise ValidationError(
            f"timeline {out[0].start.isoformat()} - {out[-1].end.isoformat()} spans more "
            f"than the supported maximum of {MAX_SPAN.days} days"
        )
    return Timeline(out, warnings)


def _checked(a: Any) -> Activity:
    """Validate an ``Activity`` built by library code: aware datetimes in range, UTC."""
    if not isinstance(a, Activity):
        raise ValidationError(f"expected an Activity, got {_short(a)}")
    times = []
    for name, dt in (("start", a.start), ("end", a.end)):
        if not isinstance(dt, datetime):
            raise ValidationError(f"activity {name} must be a datetime, got {_short(dt)}")
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValidationError(
                f"activity {name} {dt.isoformat()} is naive; use a timezone-aware datetime"
            )
        try:
            utc = dt.astimezone(timezone.utc)
        except OverflowError:
            raise ValidationError(f"activity {name} {dt.isoformat()} is out of range") from None
        times.append(_check_range(utc, f"activity {name}"))
    kind = parse_kind(a.kind)
    if (
        a.kind is kind
        and a.start.tzinfo is timezone.utc
        and a.end.tzinfo is timezone.utc
        and type(a.start) is datetime
        and type(a.end) is datetime
    ):
        return a
    return replace(a, start=times[0], end=times[1], kind=kind)
