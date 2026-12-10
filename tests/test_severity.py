"""Band boundaries of Annex III to Directive 2006/22/EC (as replaced by (EU) 2024/846)."""

from __future__ import annotations

import pytest

from eu_drivers_hours.severity import classify

CASES = [
    # group, hours, code, severity
    ("daily_driving_9", 9.0, None, None),
    ("daily_driving_9", 9.01, "B1", "MI"),
    ("daily_driving_9", 10.0, "B2", "SI"),
    ("daily_driving_9", 11.0, "B3", "VSI"),
    ("daily_driving_9", 13.49, "B3", "VSI"),
    ("daily_driving_9", 13.5, "B4", "MSI"),
    ("daily_driving_10", 10.0, None, None),
    ("daily_driving_10", 10.5, "B5", "MI"),
    ("daily_driving_10", 11.0, "B6", "SI"),
    ("daily_driving_10", 12.0, "B7", "VSI"),
    ("daily_driving_10", 15.0, "B8", "MSI"),
    ("weekly_driving", 56.0, None, None),
    ("weekly_driving", 59.99, "B9", "MI"),
    ("weekly_driving", 60.0, "B10", "SI"),
    ("weekly_driving", 65.0, "B11", "VSI"),
    ("weekly_driving", 70.0, "B12", "MSI"),
    ("fortnightly_driving", 90.0, None, None),
    ("fortnightly_driving", 95.0, "B13", "MI"),
    ("fortnightly_driving", 100.0, "B14", "SI"),
    ("fortnightly_driving", 105.0, "B15", "VSI"),
    ("fortnightly_driving", 112.5, "B16", "MSI"),
    ("break", 4.5, None, None),
    ("break", 4.75, "C1", "MI"),
    ("break", 5.0, "C2", "SI"),
    ("break", 6.0, "C3", "VSI"),
    ("daily_rest_11", 11.0, None, None),
    ("daily_rest_11", 10.0, "D1", "MI"),
    ("daily_rest_11", 9.99, "D2", "SI"),
    ("daily_rest_11", 8.5, "D2", "SI"),
    ("daily_rest_11", 8.49, "D3", "VSI"),
    ("daily_rest_9", 9.0, None, None),
    ("daily_rest_9", 8.0, "D4", "MI"),
    ("daily_rest_9", 7.0, "D5", "SI"),
    ("daily_rest_9", 0.0, "D6", "VSI"),
    ("daily_rest_split", 8.5, "D7", "MI"),
    ("daily_rest_split", 7.5, "D8", "SI"),
    ("daily_rest_split", 6.0, "D9", "VSI"),
    ("daily_rest_multi", 9.0, None, None),
    ("daily_rest_multi", 8.0, "D10", "MI"),
    ("daily_rest_multi", 7.99, "D11", "SI"),
    ("daily_rest_multi", 7.0, "D11", "SI"),
    ("daily_rest_multi", 6.99, "D12", "VSI"),
    ("weekly_rest_24", 24.0, None, None),
    ("weekly_rest_24", 22.0, "D13", "MI"),
    ("weekly_rest_24", 20.0, "D14", "SI"),
    ("weekly_rest_24", 19.9, "D15", "VSI"),
    ("weekly_rest_45", 45.0, None, None),
    ("weekly_rest_45", 42.0, "D16", "MI"),
    ("weekly_rest_45", 36.0, "D17", "SI"),
    ("weekly_rest_45", 35.9, "D18", "VSI"),
    ("weekly_rest_interval", 0.0, None, None),
    ("weekly_rest_interval", 2.9, "D19", "MI"),
    ("weekly_rest_interval", 3.0, "D20", "SI"),
    ("weekly_rest_interval", 12.0, "D21", "VSI"),
    ("consecutive_reduced_compensation", 0.0, "D22", "VSI"),
]


@pytest.mark.parametrize(("group", "hours", "code", "severity"), CASES)
def test_bands(group: str, hours: float, code: str | None, severity: str | None) -> None:
    assert classify(group, hours) == (code, severity)
