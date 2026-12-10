"""Minimal library usage: analyse a timeline and ask what is left."""

from datetime import datetime, timezone
from pathlib import Path

from eu_drivers_hours import Options, analyze, load_file, remaining

acts = load_file(Path(__file__).parent / "week.json")
report = analyze(acts, Options(international_goods=False))
for i in report.infringements:
    print(i.article, i.annex_iii, i.severity, i.measured_hours, i.description)

rem = remaining(acts, now=datetime(2025, 1, 12, 12, 0, tzinfo=timezone.utc))
print(
    "driving left:",
    rem.driving_left_hours,
    "h; next break after",
    rem.driving_until_break_hours,
    "h",
)
