"""Activity model, input parsing (JSON / CSV) and timeline normalisation.

Activities follow the four tachograph activity types of Regulation (EU) No 165/2014
(driving, other work, availability, break/rest). Rest and break are the same
recorded activity; Regulation (EC) No 561/2006 distinguishes them only by
duration and purpose (Art. 4(d), 4(f)).
"""

from __future__ import annotations

import csv
import io
import json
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


def parse_kind(value: str) -> Kind:
    key = value.strip().lower()
    if key not in _ALIASES:
        raise ValidationError(f"unknown activity type {value!r}")
    return _ALIASES[key]


def parse_time(value: str) -> datetime:
    """Parse an ISO 8601 timestamp; it must carry a UTC offset ('Z' or '+hh:mm')."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(f"invalid timestamp {value!r}") from exc
    if dt.tzinfo is None:
        raise ValidationError(f"timestamp {value!r} has no UTC offset; use e.g. 'Z'")
    return dt.astimezone(timezone.utc)


_DUR = re.compile(r"^\s*(?:(\d+(?:\.\d+)?)h)?\s*(?:(\d+(?:\.\d+)?)m(?:in)?)?\s*$")


def parse_duration(value: str | int | float) -> timedelta:
    """Parse '4h30m', '45m', '11h' or a number of minutes."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return timedelta(minutes=value)
    if not isinstance(value, str):
        raise ValidationError(f"invalid duration {value!r}")
    m = _DUR.match(value)
    if not m or not (m.group(1) or m.group(2)):
        raise ValidationError(f"invalid duration {value!r}")
    hours = float(m.group(1) or 0)
    minutes = float(m.group(2) or 0)
    return timedelta(hours=hours, minutes=minutes)


def _flag(item: dict[str, Any], name: str) -> bool:
    """Read an optional boolean flag from a JSON object; non-booleans are rejected."""
    value = item.get(name, False)
    if not isinstance(value, bool):
        raise ValidationError(f"'{name}' must be true or false, got {value!r}")
    return value


def _activity_from_dict(item: Any) -> Activity:
    if not isinstance(item, dict):
        raise ValidationError(
            f"activity {item!r} must be an object with 'start', 'end' and 'type' "
            "(a list of [type, duration] pairs needs the form {'start': ..., 'sequence': [...]})"
        )
    try:
        start = parse_time(str(item["start"]))
        end = parse_time(str(item["end"]))
        kind = parse_kind(str(item["type"]))
    except KeyError as exc:
        raise ValidationError(f"activity {item!r} is missing field {exc}") from exc
    return Activity(start, end, kind, _flag(item, "weekly"), _flag(item, "ferry"))


def activities_from_sequence(start: str, sequence: Sequence[Any]) -> list[Activity]:
    """Expand a compact sequence ``[[type, duration], ...]`` starting at ``start``."""
    t = parse_time(start)
    out: list[Activity] = []
    for entry in _expand(sequence):
        if isinstance(entry, dict):
            if "type" not in entry or "duration" not in entry:
                raise ValidationError(f"sequence entry {entry!r} needs 'type' and 'duration'")
            kind = parse_kind(str(entry["type"]))
            dur = parse_duration(entry["duration"])
            weekly = _flag(entry, "weekly")
            ferry = _flag(entry, "ferry")
        elif not isinstance(entry, (list, tuple)) or len(entry) < 2:
            raise ValidationError(f"sequence entry {entry!r} must be [type, duration] or an object")
        else:
            kind = parse_kind(str(entry[0]))
            dur = parse_duration(entry[1])
            flags = entry[2:]
            weekly = "weekly" in flags
            ferry = "ferry" in flags
        out.append(Activity(t, t + dur, kind, weekly, ferry))
        t += dur
    return out


def _expand(sequence: Sequence[Any]) -> list[Any]:
    """Expand ``{"repeat": n, "sequence": [...]}`` entries (nesting allowed)."""
    if not isinstance(sequence, (list, tuple)):
        raise ValidationError("'sequence' must be a list")
    out: list[Any] = []
    for entry in sequence:
        if isinstance(entry, dict) and "repeat" in entry:
            count = entry["repeat"]
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValidationError(f"'repeat' must be a non-negative integer, got {count!r}")
            inner = _expand(entry.get("sequence", []))
            out.extend(inner * count)
        else:
            out.append(entry)
    return out


def activities_from_obj(obj: Any) -> list[Activity]:
    """Build activities from decoded JSON (see README for the accepted shapes)."""
    if isinstance(obj, list):
        return [_activity_from_dict(x) for x in obj]
    if isinstance(obj, dict):
        if "sequence" in obj:
            if "start" not in obj:
                raise ValidationError("a 'sequence' needs a 'start' timestamp")
            return activities_from_sequence(str(obj["start"]), obj["sequence"])
        if "activities" in obj:
            if not isinstance(obj["activities"], list):
                raise ValidationError("'activities' must be a list")
            return [_activity_from_dict(x) for x in obj["activities"]]
    raise ValidationError(
        "JSON must be a list of activities or an object with 'activities' or 'sequence'"
    )


def load_json(text: str) -> list[Activity]:
    return activities_from_obj(json.loads(text))


def load_csv(text: str) -> list[Activity]:
    """CSV with header ``start,end,type`` and optional ``weekly`` and ``ferry`` columns."""
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or not {"start", "end", "type"} <= {
        f.strip() for f in reader.fieldnames
    }:
        raise ValidationError("CSV needs a header with columns start,end,type")
    out = []
    for row in reader:
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if not any(row.values()):
            continue
        weekly = row.get("weekly", "").lower() in {"1", "true", "yes", "y"}
        ferry = row.get("ferry", "").lower() in {"1", "true", "yes", "y"}
        out.append(
            Activity(
                parse_time(row["start"]),
                parse_time(row["end"]),
                parse_kind(row["type"]),
                weekly,
                ferry,
            )
        )
    return out


def load_file(path: str | Path) -> list[Activity]:
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".csv":
        return load_csv(text)
    return load_json(text)


def normalise(activities: Iterable[Activity], gap_policy: str = "rest") -> Timeline:
    """Sort, validate and merge activities into a gap-free timeline.

    * zero/negative length activities -> error
    * overlapping activities -> error
    * gaps -> filled with rest (``gap_policy='rest'``, default, with a warning) or error
    * adjacent activities of the same kind (and ferry flag) are merged
    """
    if gap_policy not in {"rest", "error"}:
        raise ValueError("gap_policy must be 'rest' or 'error'")
    items = sorted(activities, key=lambda a: (a.start, a.end))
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
    return Timeline(out, warnings)
