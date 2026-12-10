"""Generate realistic multi-week driver schedules (stdlib only, independent of the engine).

The planner below is written separately from the rule engine so it can serve as a
cross-check: in ``strict`` mode it plans every day to respect the limits of
Regulation (EC) No 561/2006 (conservatively), so the engine should report nothing.
In ``noisy`` mode it additionally injects known violations and records them in the
output, so detections can be compared with what was injected.

Usage:
    python examples/generate_schedule.py OUT_DIR --drivers 50 --weeks 8 --mode strict --seed 1
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

H = timedelta(hours=1)
M = timedelta(minutes=1)


def monday(t: datetime) -> datetime:
    d = t - timedelta(days=t.weekday())
    return d.replace(hour=0, minute=0, second=0, microsecond=0)


class Planner:
    def __init__(self, rng: random.Random, start: datetime, mode: str, p_violation: float) -> None:
        self.rng = rng
        self.t = start
        self.mode = mode
        self.p = p_violation
        self.acts: list[dict[str, str]] = []
        self.injected: list[dict[str, str]] = []
        self.week_drive: dict[datetime, timedelta] = {}
        self.ext_used: dict[datetime, int] = {}
        self.last_weekly_end = start
        self.reduced_daily = 0
        self.last_weekly_reduced = False
        self.comp_owed = timedelta(0)

    def add(self, kind: str, dur: timedelta) -> None:
        if dur <= timedelta(0):
            return
        end = self.t + dur
        if kind == "driving":
            t = self.t
            while t < end:  # split at Monday 00:00 for weekly bookkeeping
                nxt = min(end, monday(t) + timedelta(days=7))
                wk = monday(t)
                self.week_drive[wk] = self.week_drive.get(wk, timedelta(0)) + (nxt - t)
                t = nxt
        if self.acts and self.acts[-1]["type"] == kind:
            self.acts[-1]["end"] = end.isoformat().replace("+00:00", "Z")
        else:
            self.acts.append(
                {
                    "start": self.t.isoformat().replace("+00:00", "Z"),
                    "end": end.isoformat().replace("+00:00", "Z"),
                    "type": kind,
                }
            )
        self.t = end

    def acts_end(self) -> str:
        return self.t.isoformat().replace("+00:00", "Z")

    def inject(self, what: str) -> bool:
        if self.mode == "noisy" and self.rng.random() < self.p:
            self.injected.append({"at": self.t.isoformat().replace("+00:00", "Z"), "type": what})
            return True
        return False

    def weekly_left(self, t: datetime) -> timedelta:
        wk = monday(t)
        nxt = wk + timedelta(days=7)
        prev = wk - timedelta(days=7)
        cur = self.week_drive.get(wk, timedelta(0))
        left_w = 56 * H - cur
        left_f1 = 90 * H - cur - self.week_drive.get(prev, timedelta(0))
        left_f2 = 90 * H - cur - self.week_drive.get(nxt, timedelta(0))
        return min(left_w, left_f1, left_f2)

    def day(self, deadline: datetime) -> None:
        """One duty period followed by a daily rest; never runs past ``deadline``."""
        rng = self.rng
        start = self.t
        wk = monday(start)
        allow_ext = self.ext_used.get(wk, 0) < 2
        target = timedelta(minutes=rng.choice(range(300, 541, 15)))  # 5h - 9h
        if allow_ext and rng.random() < 0.3:
            target = timedelta(minutes=rng.choice(range(555, 601, 15)))  # 9h15 - 10h
        # conservative weekly / fortnight cap (count the whole day in both weeks)
        cap = min(self.weekly_left(start), self.weekly_left(start + 16 * H))
        target = max(timedelta(0), min(target, cap))
        if target > 9 * H:
            self.ext_used[wk] = self.ext_used.get(wk, 0) + 1
        no_clamp = False
        if self.inject("daily_driving"):
            # guaranteed excess over the applicable daily limit
            base = 10 * H if allow_ext else 9 * H
            target = base + timedelta(minutes=rng.choice(range(30, 121, 15)))
            no_clamp = True
        rest_reduced = self.reduced_daily < 3 and rng.random() < 0.3
        rest = timedelta(minutes=rng.choice(range(540, 600, 15))) if rest_reduced else 11 * H
        if rest_reduced:
            self.reduced_daily += 1
        max_duty = 24 * H - rest
        driven = timedelta(0)
        since_break = timedelta(0)
        self.add("work", timedelta(minutes=rng.choice([15, 30, 45])))
        while driven < target:
            block = min(target - driven, 4 * H + 30 * M - since_break)
            block = min(block, timedelta(minutes=rng.choice(range(60, 271, 15))))
            if self.inject("break"):
                block = (
                    4 * H + 30 * M - since_break + timedelta(minutes=rng.choice(range(15, 91, 15)))
                )
                no_clamp = True
            if not no_clamp and self.t + block - start > max_duty - H:
                block = max(timedelta(0), max_duty - H - (self.t - start))
                if block <= timedelta(0):
                    break
            self.add("driving", block)
            driven += block
            since_break += block
            if driven >= target:
                break
            if rng.random() < 0.25 and since_break <= 3 * H:
                # first part of a split break, then keep driving
                self.add("rest", 15 * M)
                more = min(target - driven, 4 * H + 30 * M - since_break)
                more = max(timedelta(0), min(more, max_duty - H - (self.t - start)))
                self.add("driving", more)
                driven += more
                self.add("rest", 30 * M)
            else:
                self.add("rest", timedelta(minutes=rng.choice([45, 45, 60, 90])))
            since_break = timedelta(0)
            extra = timedelta(minutes=rng.choice(range(15, 91, 15)))
            if rng.random() < 0.4 and self.t + extra - start <= max_duty - H:
                self.add(rng.choice(["work", "availability"]), extra)
        extra = timedelta(minutes=rng.choice([15, 30]))
        if self.t + extra - start <= max_duty:
            self.add("work", extra)
        if self.inject("daily_rest"):
            rest = 9 * H - timedelta(minutes=rng.choice(range(30, 181, 30)))
        if self.t + rest > deadline:
            rest = max(timedelta(0), deadline - self.t)
        self.add("rest", rest)

    def weekly_rest(self) -> None:
        rng = self.rng
        reduced = not self.last_weekly_reduced and rng.random() < 0.4
        if reduced:
            length = timedelta(hours=rng.choice(range(24, 44)))
            self.comp_owed += 45 * H - length
        else:
            length = 45 * H + self.comp_owed + timedelta(hours=rng.choice([0, 0, 3, 8, 14]))
            self.comp_owed = timedelta(0)
        if not reduced and self.last_weekly_reduced and self.inject("weekly_rest"):
            length = timedelta(hours=rng.choice(range(30, 44)))
            self.comp_owed = timedelta(0)
        # merge with the preceding daily rest: the weekly rest replaces it
        if self.acts and self.acts[-1]["type"] == "rest":
            prev_start = datetime.fromisoformat(self.acts[-1]["start"].replace("Z", "+00:00"))
            self.t = prev_start
            self.acts.pop()
            # a daily-rest violation injected here is replaced by the weekly rest
            self.injected = [
                i
                for i in self.injected
                if not (i["type"] == "daily_rest" and i["at"] == self.acts_end())
            ]
        self.add("rest", length)
        self.last_weekly_end = self.t
        self.last_weekly_reduced = reduced
        self.reduced_daily = 0

    def run(self, weeks: int) -> None:
        end = self.t + timedelta(weeks=weeks)
        while self.t < end:
            days = self.rng.choice([5, 5, 6])
            deadline = self.last_weekly_end + timedelta(days=6)
            for _ in range(days):
                if self.t + 24 * H > deadline:
                    break
                self.day(deadline)
            if deadline - self.t <= 12 * H and self.inject("weekly_interval"):
                # rest until 1h before the deadline, then drive past it by 1-3h
                if self.t < deadline - H:
                    self.add("rest", deadline - H - self.t)
                self.add("driving", H + timedelta(hours=self.rng.choice([1, 2, 3])))
                self.add("work", 30 * M)
            self.weekly_rest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--drivers", type=int, default=20)
    ap.add_argument("--weeks", type=int, default=8)
    ap.add_argument("--mode", choices=["strict", "noisy"], default="strict")
    ap.add_argument("--p-violation", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    for i in range(a.drivers):
        # start Saturday-Sunday at varying hours so shifts cross Monday 00:00
        start = datetime(2025, 1, 4, tzinfo=timezone.utc) + timedelta(
            minutes=rng.choice(range(0, 48 * 60, 15))
        )
        p = Planner(rng, start, a.mode, a.p_violation)
        p.add("rest", 45 * H)
        p.last_weekly_end = p.t
        p.run(a.weeks)
        doc = {
            "driver": f"synthetic-{i:03d}",
            "mode": a.mode,
            "injected": p.injected,
            "activities": p.acts,
        }
        (a.out / f"driver_{i:03d}.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(f"wrote {a.drivers} schedules to {a.out}")


if __name__ == "__main__":
    main()
