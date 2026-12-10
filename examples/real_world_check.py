"""Run the engine over a directory of schedules and summarise the results.

Usage:
    python examples/real_world_check.py DIR
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from eu_drivers_hours import analyze, normalise
from eu_drivers_hours.model import activities_from_obj

WINDOW = timedelta(hours=30)
RULE_OF_INJECTION = {
    "daily_driving": {"daily_driving"},
    "break": {"break"},
    "daily_rest": {"daily_rest"},
    "weekly_rest": {"weekly_rest", "weekly_rest_compensation"},
    "weekly_interval": {"weekly_rest_interval"},
}


def main() -> None:
    files = sorted(Path(sys.argv[1]).glob("*.json"))
    by_code: Counter[str] = Counter()
    by_sev: Counter[str] = Counter()
    injected: Counter[str] = Counter()
    hit: Counter[str] = Counter()
    unexplained: Counter[str] = Counter()
    n_acts = 0
    hours = 0.0
    t0 = time.perf_counter()
    for f in files:
        doc = json.loads(f.read_text("utf-8"))
        tl = normalise(activities_from_obj(doc))
        n_acts += len(tl.activities)
        hours += (tl.end - tl.start).total_seconds() / 3600
        rep = analyze(tl)
        for i in rep.infringements:
            by_code[f"{i.rule}:{i.annex_iii or '-'}"] += 1
            by_sev[i.severity or "n/c"] += 1
        explained = set()
        for inj in doc.get("injected", []):
            injected[inj["type"]] += 1
            at = datetime.fromisoformat(inj["at"].replace("Z", "+00:00"))
            for k, i in enumerate(rep.infringements):
                if i.rule in RULE_OF_INJECTION[inj["type"]] and (
                    i.start - WINDOW <= at <= i.end + WINDOW
                ):
                    hit[inj["type"]] += 1
                    explained.add(k)
                    break
        for k, i in enumerate(rep.infringements):
            if k not in explained:
                unexplained[i.rule] += 1
    dt = time.perf_counter() - t0
    summary = {
        "files": len(files),
        "activities": n_acts,
        "driver_weeks": round(hours / 168, 1),
        "seconds": round(dt, 3),
        "infringements_by_severity": dict(by_sev),
        "infringements_by_rule_code": dict(sorted(by_code.items())),
        "injected": dict(injected),
        "injected_detected_within_30h": dict(hit),
        "findings_not_matched_to_an_injection": dict(unexplained),
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
