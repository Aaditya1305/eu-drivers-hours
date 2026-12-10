"""Convert decoded driver-card activity records (CardDriverActivity, EF Driver_Activity_Data,
Annex IC of Regulation (EU) 2016/799) to the eu-drivers-hours JSON input format.

Input: JSON as produced by the golden test files of way-platform/tachograph-go
(``dailyRecords[].activityRecordDate`` + ``activityChangeInfo[]`` with ``slot``,
``inserted``, ``activity`` and ``timeOfChangeMinutes``). Only the driver slot is used.
Periods recorded while the card was not inserted are taken as rest (an assumption;
real analysis should use the driver's manual entries).

Usage:
    python examples/convert_card_activity.py IN.json OUT.json
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta

KIND = {"DRIVING": "driving", "WORK": "work", "AVAILABILITY": "availability", "BREAK_REST": "rest"}


def convert(doc: dict) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for rec in sorted(doc["dailyRecords"], key=lambda r: r["activityRecordDate"]):
        if not rec.get("valid", True):
            continue
        day = datetime.fromisoformat(rec["activityRecordDate"].replace("Z", "+00:00"))
        changes = [
            c
            for c in rec.get("activityChangeInfo", [])
            if c.get("slot", "DRIVER_SLOT") == "DRIVER_SLOT"
        ]
        changes.sort(key=lambda c: c["timeOfChangeMinutes"])
        for i, c in enumerate(changes):
            start = c["timeOfChangeMinutes"]
            end = changes[i + 1]["timeOfChangeMinutes"] if i + 1 < len(changes) else 1440
            if end <= start:
                continue
            kind = KIND.get(c["activity"], "rest") if c.get("inserted", True) else "rest"
            out.append(
                {
                    "start": (day + timedelta(minutes=start)).isoformat().replace("+00:00", "Z"),
                    "end": (day + timedelta(minutes=end)).isoformat().replace("+00:00", "Z"),
                    "type": kind,
                }
            )
    return out


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as fh:
        src = json.load(fh)
    acts = convert(src)
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump({"activities": acts}, f)
    print(f"{len(acts)} activities")
