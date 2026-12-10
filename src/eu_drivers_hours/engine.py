"""Rule engine for Regulation (EC) No 561/2006 (as amended by Regulation (EU) 2020/1054).

Article references are to the consolidated text CELEX 02006R0561-20241231.
Interpretation of "each period of 24 hours" (Art. 8(2)) follows Commission
Guidance Note 7 (20 July 2021). All other interpretation choices are listed in the
README under "Assumptions".
"""

from __future__ import annotations

import bisect
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from .model import Activity, Kind, Timeline, ValidationError, normalise
from .severity import classify

HOUR = 3600
MIN = 60
DAY = 24 * HOUR

DAILY_DRIVING = 9 * HOUR  # Art. 6(1)
DAILY_DRIVING_EXT = 10 * HOUR  # Art. 6(1) 2nd subpara
EXTENSIONS_PER_WEEK = 2  # Art. 6(1)
WEEKLY_DRIVING = 56 * HOUR  # Art. 6(2)
FORTNIGHT_DRIVING = 90 * HOUR  # Art. 6(3)
DRIVING_PERIOD = 4 * HOUR + 30 * MIN  # Art. 7
BREAK_FULL = 45 * MIN  # Art. 7
BREAK_SPLIT_1 = 15 * MIN  # Art. 7 2nd subpara
BREAK_SPLIT_2 = 30 * MIN  # Art. 7 2nd subpara
DAILY_REST = 11 * HOUR  # Art. 4(g)
DAILY_REST_REDUCED = 9 * HOUR  # Art. 4(g)
SPLIT_FIRST = 3 * HOUR  # Art. 4(g)
MAX_REDUCED_DAILY = 3  # Art. 8(4)
WEEKLY_REST = 45 * HOUR  # Art. 4(h)
WEEKLY_REST_REDUCED = 24 * HOUR  # Art. 4(h), 8(6)
WEEKLY_INTERVAL = 6 * DAY  # Art. 8(6) 2nd subpara
FERRY_MAX_INTERRUPTIONS = 2  # Art. 9(1)
FERRY_MAX_TOTAL = 1 * HOUR  # Art. 9(1)
MULTI_WINDOW = 30 * HOUR  # Art. 8(5)
MULTI_DAILY_REST = 9 * HOUR  # Art. 8(5)
FOUR_WEEKS_RESTS = 4  # Art. 8(6) 3rd subpara
FOUR_WEEKS_REGULAR = 2  # Art. 8(6) 3rd subpara


@dataclass(frozen=True)
class Options:
    """Analysis options."""

    international_goods: bool = False
    """Allow two consecutive reduced weekly rests (Art. 8(6) 3rd subpara)."""
    gap_policy: str = "rest"
    """How gaps between activities are handled: 'rest' or 'error'."""
    multi_manning: bool = False
    """The driver is engaged in multi-manning (Art. 4(o)) for the whole timeline: a daily
    rest of at least 9h is required within 30h of the end of the previous daily or weekly
    rest (Art. 8(5)) instead of the 24-hour rules of Art. 8(2) and 8(4)."""


@dataclass
class Infringement:
    rule: str
    article: str
    start: datetime
    end: datetime
    measured_hours: float | None
    limit_hours: float | None
    annex_iii: str | None
    severity: str | None
    description: str
    ongoing: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["start"] = _iso(self.start)
        d["end"] = _iso(self.end)
        return d


@dataclass
class DailyPeriod:
    """A daily working period and the daily rest that closed it (Guidance Note 7)."""

    start: datetime
    end: datetime
    driving_hours: float
    rest_start: datetime | None
    rest_end: datetime | None
    rest_hours: float
    """Rest counted within the 24-hour reference period."""
    rest_type: str
    """'regular', 'split', 'reduced', 'multi_manning' (9h-11h rest under Art. 8(5)),
    'insufficient' (no qualifying rest) or 'open'."""
    weekly_rest: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("start", "end", "rest_start", "rest_end"):
            d[k] = _iso(d[k])
        return d


@dataclass
class WeeklyRest:
    start: datetime
    end: datetime
    hours: float
    type: str
    """'regular', 'reduced', 'insufficient' or 'unknown' (cut off by the data range)."""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["start"] = _iso(self.start)
        d["end"] = _iso(self.end)
        return d


@dataclass
class Compensation:
    reduced_rest_start: datetime
    deficit_hours: float
    deadline: datetime
    status: str
    """'compensated', 'pending' or 'missing'."""
    compensated_by: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("reduced_rest_start", "deadline", "compensated_by"):
            d[k] = _iso(d[k])
        return d


@dataclass
class Remaining:
    """What the driver may still do as of ``as_of`` (see :func:`remaining`)."""

    as_of: datetime
    driving_left_hours: float
    """Minimum of the daily, weekly and two-week allowances."""
    daily_driving_hours: float
    daily_limit_hours: float
    daily_left_hours: float
    extensions_left_this_week: int
    weekly_driving_hours: float
    weekly_left_hours: float
    fortnight_driving_hours: float
    fortnight_left_hours: float
    driving_until_break_hours: float
    break_needed_minutes: int
    reduced_daily_rests_left: int
    daily_rest_latest_start: datetime | None
    weekly_rest_latest_start: datetime | None
    pending_compensations: list[Compensation] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("as_of", "daily_rest_latest_start", "weekly_rest_latest_start"):
            d[k] = _iso(d[k])
        d["pending_compensations"] = [c.to_dict() for c in self.pending_compensations]
        return d


@dataclass
class Report:
    timeline: Timeline
    infringements: list[Infringement]
    daily_periods: list[DailyPeriod]
    weekly_rests: list[WeeklyRest]
    weekly_driving_hours: dict[str, float]
    compensations: list[Compensation]
    warnings: list[str]
    # state at the end of the data, used by remaining()
    _open_start: datetime | None = None
    _reductions: int = 0
    _ext_used: dict[datetime, int] = field(default_factory=dict)
    _break_acc: int = 0
    _break_first_part: bool = False
    _last_weekly_end: datetime | None = None
    _open_ext_consumed: bool = False
    _drive_start: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "period": {"start": _iso(self.timeline.start), "end": _iso(self.timeline.end)},
            "infringements": [i.to_dict() for i in self.infringements],
            "daily_periods": [p.to_dict() for p in self.daily_periods],
            "weekly_rests": [w.to_dict() for w in self.weekly_rests],
            "weekly_driving_hours": self.weekly_driving_hours,
            "compensations": [c.to_dict() for c in self.compensations],
            "warnings": self.warnings,
        }


def _iso(dt: Any) -> Any:
    if isinstance(dt, datetime):
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return dt


def _h(seconds: float) -> float:
    return round(seconds / HOUR, 4)


def week_start(t: datetime) -> datetime:
    """Monday 00:00 UTC of the week containing ``t`` (Art. 4(i))."""
    d = t.astimezone(timezone.utc)
    monday = d - timedelta(days=d.weekday())
    return monday.replace(hour=0, minute=0, second=0, microsecond=0)


class _DrivingIndex:
    """Prefix sums of driving time for fast interval queries."""

    def __init__(self, acts: list[Activity]) -> None:
        self.acts = acts
        self.starts = [a.start for a in acts]
        self.prefix = [0]
        for a in acts:
            self.prefix.append(self.prefix[-1] + (a.seconds if a.kind == Kind.DRIVING else 0))

    def before(self, t: datetime) -> int:
        i = bisect.bisect_right(self.starts, t) - 1
        if i < 0:
            return 0
        a = self.acts[i]
        part = 0
        if a.kind == Kind.DRIVING:
            part = int((min(t, a.end) - a.start).total_seconds())
        return self.prefix[i] + part

    def between(self, a: datetime, b: datetime) -> int:
        return max(0, self.before(b) - self.before(a))

    def first_driving(self, a: datetime, b: datetime) -> datetime | None:
        i = max(0, bisect.bisect_right(self.starts, a) - 1)
        while i < len(self.acts) and self.acts[i].start < b:
            act = self.acts[i]
            if act.kind == Kind.DRIVING and act.end > a:
                return max(act.start, a)
            i += 1
        return None


def merge_ferry_interruptions(acts: list[Activity]) -> tuple[list[Activity], list[str]]:
    """Fold ferry/train interruptions (Art. 9(1)) into the rest block they interrupt.

    A rest may be interrupted not more than twice by other activities not exceeding one
    hour in total. Interruptions are the activities flagged ``ferry`` (work or availability)
    that lie between two rest activities. Following Guidance Note 6 the interruption time is
    not counted as rest: the merged block spans the whole period but its duration
    (``Activity.seconds``) excludes the interruptions. Art. 9(1) covers only a regular daily
    rest or a reduced weekly rest, so a merge is accepted only when the net rest is at least
    11h (a regular daily rest). Interruptions beyond the limits, and merged blocks with
    less net rest (a reduced or split daily rest may not be interrupted), are left as
    ordinary activities. Returns the new list and informational warnings.
    """
    out: list[Activity] = []
    notes: list[str] = []
    n = len(acts)
    i = 0
    while i < n:
        a = acts[i]
        if a.kind != Kind.REST:
            out.append(a)
            i += 1
            continue
        end, j, total, gaps = a.end, i + 1, 0, []
        while j < n and acts[j].ferry:
            k = j
            while k < n and acts[k].ferry:
                k += 1
            if k >= n or acts[k].kind != Kind.REST:
                break
            length = int((acts[k - 1].end - acts[j].start).total_seconds())
            if len(gaps) >= FERRY_MAX_INTERRUPTIONS or total + length > FERRY_MAX_TOTAL:
                break
            gaps.append((acts[j].start, acts[k - 1].end))
            total += length
            end, j = acts[k].end, k + 1
        merged = replace(a, end=end, gaps=tuple(gaps), weekly=any(x.weekly for x in acts[i:j]))
        if gaps and merged.seconds >= DAILY_REST:
            out.append(merged)
            note = (
                f"ferry/train: rest {a.start.isoformat()} - {end.isoformat()} interrupted "
                f"{len(gaps)}x for {total // MIN} min in total (Art. 9(1)); interruption time not "
                "counted as rest"
            )
            if merged.seconds >= WEEKLY_REST_REDUCED:
                note += (
                    "; a regular weekly rest may only be interrupted on a journey scheduled for "
                    "8h or more with a sleeper cabin (not verified)"
                )
            notes.append(note)
            i = j
        else:
            out.append(a)
            i += 1
    return out, notes


def _infr(
    rule: str,
    article: str,
    group: str,
    start: datetime,
    end: datetime,
    measured: float | None,
    limit: float | None,
    description: str,
    ongoing: bool = False,
    severity_value: float | None = None,
) -> Infringement:
    value = severity_value if severity_value is not None else (measured or 0.0)
    code, sev = classify(group, value) if group else (None, None)
    return Infringement(rule, article, start, end, measured, limit, code, sev, description, ongoing)


def _four_week_condition(
    report: Report,
    pairs: list[tuple[datetime, datetime]],
    data_start: datetime,
    data_end: datetime,
) -> None:
    """Art. 8(6) 3rd subpara: the derogation for two consecutive reduced weekly rests is
    available only if the driver, in any four consecutive weeks, takes at least four weekly
    rests, of which at least two are regular.

    Checked for every window of four calendar weeks (Monday 00:00 UTC, Art. 4(i)) that lies
    completely inside the data and overlaps one of the two consecutive reduced weekly rests.
    A weekly rest that overlaps the window counts once for that window (Art. 8(9): a weekly
    rest falling in two weeks may be counted in either week); rests of at least 24h count,
    and rests of at least 45h count as regular. Annex III does not categorise this rule.
    """
    if not pairs:
        return
    rests = [w for w in report.weekly_rests if w.hours * HOUR >= WEEKLY_REST_REDUCED]
    # Weekly rests are sorted and disjoint, so their ends are sorted too: bisect finds the
    # first rest ending after the window start (a full scan per window was quadratic).
    rest_ends = [w.end for w in rests]
    four = timedelta(weeks=4)
    seen: set[datetime] = set()
    for first_start, second_end in pairs:
        wk = week_start(first_start) - timedelta(weeks=3)
        last = week_start(second_end - timedelta(seconds=1))
        while wk <= last:
            w_end = wk + four
            if wk not in seen and wk >= data_start and w_end <= data_end:
                seen.add(wk)
                inside = []
                k = bisect.bisect_right(rest_ends, wk)
                while k < len(rests) and rests[k].start < w_end:
                    inside.append(rests[k])
                    k += 1
                regular = sum(1 for w in inside if w.hours * HOUR >= WEEKLY_REST)
                if len(inside) < FOUR_WEEKS_RESTS or regular < FOUR_WEEKS_REGULAR:
                    report.infringements.append(
                        Infringement(
                            "four_week_weekly_rests",
                            "Art. 8(6) 3rd subpara",
                            wk,
                            w_end,
                            None,
                            None,
                            None,
                            None,
                            f"Two consecutive reduced weekly rests taken, but the four weeks "
                            f"from {wk:%Y-%m-%d} contain {len(inside)} weekly rest(s), "
                            f"{regular} regular; at least {FOUR_WEEKS_RESTS} with "
                            f"{FOUR_WEEKS_REGULAR} regular are required (not categorised in "
                            "Annex III)",
                        )
                    )
            wk += timedelta(weeks=1)


def analyze(activities: Iterable[Activity] | Timeline, options: Options | None = None) -> Report:
    """Check a driver's activity timeline against Regulation (EC) No 561/2006."""
    opts = options or Options()
    tl = activities if isinstance(activities, Timeline) else normalise(activities, opts.gap_policy)
    acts, ferry_notes = merge_ferry_interruptions(tl.activities)
    idx = _DrivingIndex(acts)
    data_start, data_end = tl.start, tl.end
    blocks = [a for a in acts if a.kind == Kind.REST]
    lead = acts[0] if acts[0].kind == Kind.REST else None
    trail = acts[-1] if acts[-1].kind == Kind.REST else None

    def is_weekly(b: Activity) -> bool:
        return b.weekly or b.seconds >= WEEKLY_REST_REDUCED

    report = Report(tl, [], [], [], {}, [], [*tl.warnings, *ferry_notes])
    infr = report.infringements

    # ---- daily rest (Art. 8(2), 8(4)) per Guidance Note 7 -----------------------------
    # In multi-manning, Art. 8(5) replaces the 24h window by 30h and requires 9h (D10-D12);
    # the GN7 method is applied to the 30h window by analogy (README, assumption 11).
    multi = opts.multi_manning
    window = MULTI_WINDOW if multi else DAY
    t0 = lead.end if lead else data_start
    drive_start = t0
    reductions = 0
    j = 0
    while t0 < data_end:
        w_end = t0 + timedelta(seconds=window)
        while j < len(blocks) and blocks[j].end <= t0:
            j += 1
        cands: list[tuple[Activity, datetime, int]] = []
        k = j
        while k < len(blocks) and blocks[k].start < w_end:
            b = blocks[k]
            s = max(b.start, t0)
            cands.append((b, s, b.net_between(s, w_end)))
            k += 1

        def split_before(s: datetime, cands: list[tuple[Activity, datetime, int]] = cands) -> bool:
            return any(c.end <= s and c.net_between(cs, c.end) >= SPLIT_FIRST for c, cs, _ in cands)

        qual = next((c for c in cands if c[2] >= DAILY_REST_REDUCED), None)
        if qual is not None:
            b, s, portion = qual
            b_start, b_end, next_t0, rest_b = s, b.end, b.end, b
            if portion >= DAILY_REST:
                rest_type = "regular"
            elif multi:
                rest_type = "multi_manning"
            elif split_before(s):
                rest_type = "split"
            else:
                rest_type = "reduced"
                if reductions >= MAX_REDUCED_DAILY:
                    infr.append(
                        _infr(
                            "daily_rest",
                            "Art. 8(2), 8(4)",
                            "daily_rest_11",
                            s,
                            min(b.end, w_end),
                            _h(portion),
                            11.0,
                            "Reduced daily rest taken although three reduced daily rests were "
                            "already taken since the last weekly rest",
                        )
                    )
                reductions += 1
        elif w_end <= data_end:
            # No qualifying rest within the 24-hour period -> infringement (GN7).
            best = max(cands, key=lambda c: c[2], default=None)
            portion = best[2] if best else 0
            rest_type = "insufficient"
            article = "Art. 8(5)" if multi else "Art. 8(2)"
            if multi:
                group, limit, desc = (
                    "daily_rest_multi",
                    9.0,
                    "Insufficient daily rest in multi-manning (less than 9h within 30h)",
                )
            elif best is not None and split_before(best[1]):
                group, limit, desc = (
                    "daily_rest_split",
                    9.0,
                    "Insufficient split daily rest (3h + 9h)",
                )
            elif reductions < MAX_REDUCED_DAILY:
                group, limit, desc = "daily_rest_9", 9.0, "Insufficient daily rest (less than 9h)"
                reductions += 1
            else:
                group, limit, desc = (
                    "daily_rest_11",
                    11.0,
                    "Insufficient daily rest (less than 11h; no reduction left)",
                )
                reductions += 1
            infr.append(_infr("daily_rest", article, group, t0, w_end, _h(portion), limit, desc))
            # GN7: the next 24h period starts at the end of the 24h period, unless that
            # instant falls within a rest which reaches 9h in total (then: at its end).
            cont = next((c for c, _, _ in cands if c.start < w_end < c.end), None)
            if cont is not None and cont.seconds >= DAILY_REST_REDUCED:
                next_t0 = cont.end
                b_start, b_end, rest_b = max(cont.start, t0), cont.end, cont
            elif best is not None:
                # Assumption: the longest rest in the period separates the driving days.
                next_t0 = w_end
                b_start, b_end, rest_b = best[1], best[0].end, best[0]
            else:
                next_t0 = w_end
                b_start, b_end, rest_b = w_end, w_end, None
        else:
            break
        weekly_flag = rest_b is not None and is_weekly(rest_b)
        day_end = max(drive_start, b_start)
        report.daily_periods.append(
            DailyPeriod(
                drive_start,
                day_end,
                _h(idx.between(drive_start, day_end)),
                rest_b.start if rest_b else None,
                rest_b.end if rest_b else None,
                _h(portion),
                rest_type,
                weekly_flag,
            )
        )
        if weekly_flag:
            reductions = 0
        drive_start = max(drive_start, b_end)
        t0 = next_t0
    open_start = t0 if t0 < data_end else None
    if open_start is not None:
        drive_start = min(drive_start, data_end)
        report.daily_periods.append(
            DailyPeriod(
                drive_start,
                data_end,
                _h(idx.between(drive_start, data_end)),
                None,
                None,
                0.0,
                "open",
            )
        )
    report._open_start = open_start
    report._drive_start = drive_start if open_start is not None else None
    report._reductions = reductions

    # ---- daily driving (Art. 6(1)) ------------------------------------------------------
    ext_used: dict[datetime, int] = {}
    for p in report.daily_periods:
        driving = idx.between(p.start, p.end)
        first = idx.first_driving(p.start, p.end)
        if driving <= DAILY_DRIVING or first is None:
            continue
        wk = week_start(first)
        ongoing = p.rest_type == "open"
        if ext_used.get(wk, 0) < EXTENSIONS_PER_WEEK:
            ext_used[wk] = ext_used.get(wk, 0) + 1
            report._open_ext_consumed = ongoing
            if driving > DAILY_DRIVING_EXT:
                infr.append(
                    _infr(
                        "daily_driving",
                        "Art. 6(1)",
                        "daily_driving_10",
                        p.start,
                        p.end,
                        _h(driving),
                        10.0,
                        "Extended daily driving time of 10h exceeded",
                        ongoing,
                    )
                )
        else:
            infr.append(
                _infr(
                    "daily_driving",
                    "Art. 6(1)",
                    "daily_driving_9",
                    p.start,
                    p.end,
                    _h(driving),
                    9.0,
                    "Daily driving time of 9h exceeded (both extensions of the week already used)",
                    ongoing,
                )
            )
    report._ext_used = ext_used

    # ---- weekly and two-week driving (Art. 6(2), 6(3)) --------------------------------
    weeks: dict[datetime, int] = {}
    wk = week_start(data_start)
    while wk < data_end:
        nxt = wk + timedelta(days=7)
        weeks[wk] = idx.between(max(wk, data_start), min(nxt, data_end))
        wk = nxt
    report.weekly_driving_hours = {_iso(k): _h(v) for k, v in weeks.items()}
    wlist = sorted(weeks)
    for i, wk in enumerate(wlist):
        nxt = wk + timedelta(days=7)
        if weeks[wk] > WEEKLY_DRIVING:
            infr.append(
                _infr(
                    "weekly_driving",
                    "Art. 6(2)",
                    "weekly_driving",
                    wk,
                    nxt,
                    _h(weeks[wk]),
                    56.0,
                    "Weekly driving time of 56h exceeded",
                    nxt > data_end,
                )
            )
        if i + 1 < len(wlist):
            total = weeks[wk] + weeks[wlist[i + 1]]
            end2 = nxt + timedelta(days=7)
            if total > FORTNIGHT_DRIVING:
                infr.append(
                    _infr(
                        "fortnightly_driving",
                        "Art. 6(3)",
                        "fortnightly_driving",
                        wk,
                        end2,
                        _h(total),
                        90.0,
                        "Driving time of 90h in two consecutive weeks exceeded",
                        end2 > data_end,
                    )
                )

    # ---- breaks (Art. 7) -----------------------------------------------------------------
    acc = 0
    first_part = False
    period_start: datetime | None = None
    last_drive_end: datetime | None = None
    for a in acts:
        if a.kind == Kind.DRIVING:
            if acc == 0:
                period_start = a.start
            acc += a.seconds
            last_drive_end = a.end
        elif a.kind == Kind.REST:
            length = a.seconds
            if length >= BREAK_FULL or (first_part and length >= BREAK_SPLIT_2):
                if acc > DRIVING_PERIOD and period_start and last_drive_end:
                    infr.append(
                        _infr(
                            "break",
                            "Art. 7",
                            "break",
                            period_start,
                            last_drive_end,
                            _h(acc),
                            4.5,
                            "Driving period of 4h30 exceeded before a qualifying break",
                        )
                    )
                acc, first_part = 0, False
            elif length >= BREAK_SPLIT_1 and acc > 0:
                first_part = True
    if acc > DRIVING_PERIOD and period_start and last_drive_end:
        infr.append(
            _infr(
                "break",
                "Art. 7",
                "break",
                period_start,
                last_drive_end,
                _h(acc),
                4.5,
                "Driving period of 4h30 exceeded (no qualifying break yet)",
                ongoing=True,
            )
        )
    report._break_acc, report._break_first_part = acc, first_part

    # ---- weekly rest (Art. 8(6), 8(6b), 8(7)) --------------------------------------------
    prev_end: datetime | None = None
    prev_type = "unknown"
    consecutive_reduced = 0
    pending_double: tuple[int, list[datetime]] | None = None
    obligations: list[tuple[Activity, int]] = []
    double_pairs: list[tuple[datetime, datetime]] = []
    prev_block: Activity | None = None
    weekly_blocks = [b for b in blocks if is_weekly(b)]
    for b in weekly_blocks:
        hours = _h(b.seconds)
        if b is lead:
            report.weekly_rests.append(
                WeeklyRest(
                    b.start, b.end, hours, "regular" if b.seconds >= WEEKLY_REST else "unknown"
                )
            )
            prev_end = b.end
            prev_type = "regular" if b.seconds >= WEEKLY_REST else "unknown"
            prev_block = b
            continue
        if prev_end is not None and b.start > prev_end + timedelta(seconds=WEEKLY_INTERVAL):
            deadline = prev_end + timedelta(seconds=WEEKLY_INTERVAL)
            excess = (b.start - deadline).total_seconds()
            infr.append(
                _infr(
                    "weekly_rest_interval",
                    "Art. 8(6)",
                    "weekly_rest_interval",
                    deadline,
                    b.start,
                    _h(excess),
                    0.0,
                    "Weekly rest started after the end of six 24-hour periods "
                    "(measured: hours exceeded)",
                )
            )
        if b is trail and b.seconds < WEEKLY_REST:
            report.weekly_rests.append(WeeklyRest(b.start, b.end, hours, "unknown"))
            prev_end = b.end
            break
        if pending_double is not None:
            needed, starts = pending_double
            if b.seconds - WEEKLY_REST < needed:
                infr.append(
                    _infr(
                        "consecutive_reduced_compensation",
                        "Art. 8(6b) 2nd subpara",
                        "consecutive_reduced_compensation",
                        b.start,
                        b.end,
                        _h(max(0, b.seconds - WEEKLY_REST)),
                        _h(needed),
                        "Weekly rest after two consecutive reduced weekly rests not preceded "
                        "by their compensation (measured: compensation attached, hours)",
                    )
                )
            for st in starts:
                report.compensations.append(
                    Compensation(
                        st,
                        0.0,
                        b.start,
                        "compensated" if b.seconds - WEEKLY_REST >= needed else "missing",
                        b.start,
                    )
                )
            pending_double = None
        if b.seconds >= WEEKLY_REST:
            wtype = "regular"
            consecutive_reduced = 0
        else:
            allowed = prev_type != "reduced" or (
                opts.international_goods and consecutive_reduced == 1
            )
            if not allowed:
                wtype = "insufficient"
                infr.append(
                    _infr(
                        "weekly_rest",
                        "Art. 8(6)",
                        "weekly_rest_45",
                        b.start,
                        b.end,
                        hours,
                        45.0,
                        "Weekly rest of less than 45h where a reduced weekly rest is not allowed",
                    )
                )
            else:
                wtype = "reduced"
                if b.seconds < WEEKLY_REST_REDUCED:
                    infr.append(
                        _infr(
                            "weekly_rest",
                            "Art. 8(6)",
                            "weekly_rest_24",
                            b.start,
                            b.end,
                            hours,
                            24.0,
                            "Reduced weekly rest of less than 24h",
                        )
                    )
                deficit = WEEKLY_REST - b.seconds
                if consecutive_reduced == 1 and opts.international_goods:
                    prev_ob = obligations.pop() if obligations else None
                    prev_def = prev_ob[1] if prev_ob else 0
                    starts = [prev_ob[0].start] if prev_ob else []
                    pending_double = (prev_def + deficit, [*starts, b.start])
                    double_pairs.append((prev_block.start if prev_block else b.start, b.end))
                else:
                    obligations.append((b, deficit))
            consecutive_reduced += 1
        report.weekly_rests.append(WeeklyRest(b.start, b.end, hours, wtype))
        prev_end = b.end
        prev_type = "reduced" if wtype in ("reduced", "insufficient") else wtype
        prev_block = b
    report._last_weekly_end = prev_end
    _four_week_condition(report, double_pairs, data_start, data_end)

    # Compensation of single reduced weekly rests: en bloc, attached to a rest of at least
    # 9h, before the end of the third week following the week in question.
    # Rest blocks are sorted and disjoint, so the search starts at the first block after b
    # (bisect) and stops at the first block ending after the deadline; scanning every block
    # for every obligation was quadratic (minutes on long timelines of reduced weekly rests).
    used: set[int] = set()
    block_starts = [c.start for c in blocks]
    for b, deficit in obligations:
        deadline = week_start(b.end - timedelta(seconds=1)) + timedelta(weeks=4)
        found = None
        for i in range(bisect.bisect_left(block_starts, b.end), len(blocks)):
            c = blocks[i]
            if c.end > deadline:
                break
            if i in used or c is b:
                continue
            credit = c.seconds - (WEEKLY_REST if is_weekly(c) else DAILY_REST)
            if is_weekly(c) and c.seconds < WEEKLY_REST:
                credit = 0
            if credit >= deficit:
                found = (i, c)
                break
        if found:
            used.add(found[0])
            report.compensations.append(
                Compensation(b.start, _h(deficit), deadline, "compensated", found[1].start)
            )
        elif data_end >= deadline:
            report.compensations.append(Compensation(b.start, _h(deficit), deadline, "missing"))
            infr.append(
                Infringement(
                    "weekly_rest_compensation",
                    "Art. 8(6b), 8(7)",
                    b.start,
                    deadline,
                    _h(deficit),
                    None,
                    None,
                    None,
                    "Reduced weekly rest not compensated en bloc before the end of the third "
                    "following week (not categorised in Annex III; measured: deficit hours)",
                )
            )
        else:
            report.compensations.append(Compensation(b.start, _h(deficit), deadline, "pending"))

    infr.sort(key=lambda x: (x.start, x.rule))
    return report


def remaining(
    activities: Iterable[Activity] | Timeline,
    now: datetime | None = None,
    options: Options | None = None,
) -> Remaining:
    """Driving time left and next obligations as of ``now`` (default: end of data).

    If ``now`` is after the last activity, the time in between is treated as rest.
    Activities after ``now`` are ignored.
    """
    opts = options or Options()
    tl = activities if isinstance(activities, Timeline) else normalise(activities, opts.gap_policy)
    acts = list(tl.activities)
    if now is not None:
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValidationError(f"'now' must be a timezone-aware datetime, got {now!r}")
        try:
            now = now.astimezone(timezone.utc)
        except OverflowError:
            raise ValidationError(f"'now' ({now.isoformat()}) is out of range") from None
        if now <= tl.start:
            raise ValidationError(
                f"'now' ({now.isoformat()}) must be after the first activity "
                f"({tl.start.isoformat()})"
            )
        if now > tl.end:
            acts.append(Activity(tl.end, now, Kind.REST))
        elif now < tl.end:
            acts = [replace(a, end=min(a.end, now)) for a in acts if a.start < now]
    tl2 = normalise(acts, "rest")
    rep = analyze(tl2, opts)
    as_of = tl2.end
    idx = _DrivingIndex(tl2.activities)

    open_start = rep._open_start
    drive_start = rep._drive_start
    day_driving = idx.between(drive_start, as_of) if drive_start else 0
    first = idx.first_driving(drive_start, as_of) if drive_start else None
    wk = week_start(first or as_of)
    # extensions left after counting the current day if it already exceeds 9h
    ext_left = max(0, EXTENSIONS_PER_WEEK - rep._ext_used.get(wk, 0))
    can_extend = rep._open_ext_consumed or ext_left > 0
    daily_limit = DAILY_DRIVING_EXT if can_extend else DAILY_DRIVING
    daily_left = max(0, daily_limit - day_driving)

    this_week = week_start(as_of)
    prev_week = this_week - timedelta(days=7)
    week_driving = idx.between(max(this_week, tl2.start), as_of)
    prev_driving = idx.between(max(prev_week, tl2.start), max(this_week, tl2.start))
    weekly_left = max(0, WEEKLY_DRIVING - week_driving)
    fortnight = week_driving + prev_driving
    fortnight_left = max(0, FORTNIGHT_DRIVING - fortnight)

    until_break = max(0, DRIVING_PERIOD - rep._break_acc)
    break_needed = BREAK_SPLIT_2 if rep._break_first_part else BREAK_FULL
    reductions_left = max(0, MAX_REDUCED_DAILY - rep._reductions)
    if opts.multi_manning:
        window, rest_needed = MULTI_WINDOW, MULTI_DAILY_REST
    else:
        window = DAY
        rest_needed = DAILY_REST_REDUCED if reductions_left > 0 else DAILY_REST
    daily_rest_latest = (
        open_start + timedelta(seconds=window - rest_needed) if open_start is not None else None
    )
    weekly_latest = (
        rep._last_weekly_end + timedelta(seconds=WEEKLY_INTERVAL) if rep._last_weekly_end else None
    )
    return Remaining(
        as_of=as_of,
        driving_left_hours=_h(min(daily_left, weekly_left, fortnight_left)),
        daily_driving_hours=_h(day_driving),
        daily_limit_hours=_h(daily_limit),
        daily_left_hours=_h(daily_left),
        extensions_left_this_week=ext_left,
        weekly_driving_hours=_h(week_driving),
        weekly_left_hours=_h(weekly_left),
        fortnight_driving_hours=_h(fortnight),
        fortnight_left_hours=_h(fortnight_left),
        driving_until_break_hours=_h(until_break),
        break_needed_minutes=break_needed // MIN,
        reduced_daily_rests_left=reductions_left,
        daily_rest_latest_start=daily_rest_latest,
        weekly_rest_latest_start=weekly_latest,
        pending_compensations=[c for c in rep.compensations if c.status == "pending"],
    )
