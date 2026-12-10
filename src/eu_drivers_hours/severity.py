"""Severity classification of infringements of Regulation (EC) No 561/2006.

Source: Annex III to Directive 2006/22/EC ("List of infringements of Regulation (EC)
No 561/2006 and Regulation (EU) No 165/2014 and their weighting of gravity"), as
replaced by Commission Delegated Directive (EU) 2024/846 (consolidated version
CELEX 02006L0022-20240620). The MSI/VSI/SI levels are identical to Annex I, section 1,
of Commission Regulation (EU) 2016/403 as amended by Commission Implementing
Regulation (EU) 2022/694; Annex III additionally defines the MI (minor) bands.

MSI = most serious infringement, VSI = very serious infringement,
SI = serious infringement, MI = minor infringement.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

INF = math.inf


@dataclass(frozen=True)
class Band:
    code: str
    """Row identifier in Annex III to Directive 2006/22/EC (e.g. 'B2')."""
    low: float
    low_inclusive: bool
    high: float
    high_inclusive: bool
    severity: str

    def contains(self, hours: float) -> bool:
        lo_ok = hours >= self.low if self.low_inclusive else hours > self.low
        hi_ok = hours <= self.high if self.high_inclusive else hours < self.high
        return lo_ok and hi_ok


def _b(code: str, low: float, li: bool, high: float, severity: str) -> Band:
    return Band(code, low, li, high, False, severity)


# Values are hours. For "exceed" groups the value is the measured time; for
# "insufficient" groups it is the measured rest. Where Annex III rows overlap
# (e.g. B3 "11h <= ..." and B4 "13h30 <= ..."), the most serious row is listed
# so that the bands are disjoint.
BANDS: dict[str, tuple[Band, ...]] = {
    # Art. 6(1): daily driving time 9h, extension to 10h not allowed
    "daily_driving_9": (
        _b("B1", 9, False, 10, "MI"),
        _b("B2", 10, True, 11, "SI"),
        _b("B3", 11, True, 13.5, "VSI"),
        _b("B4", 13.5, True, INF, "MSI"),
    ),
    # Art. 6(1): extended daily driving time of 10h
    "daily_driving_10": (
        _b("B5", 10, False, 11, "MI"),
        _b("B6", 11, True, 12, "SI"),
        _b("B7", 12, True, 15, "VSI"),
        _b("B8", 15, True, INF, "MSI"),
    ),
    # Art. 6(2): weekly driving time 56h
    "weekly_driving": (
        _b("B9", 56, False, 60, "MI"),
        _b("B10", 60, True, 65, "SI"),
        _b("B11", 65, True, 70, "VSI"),
        _b("B12", 70, True, INF, "MSI"),
    ),
    # Art. 6(3): two consecutive weeks 90h
    "fortnightly_driving": (
        _b("B13", 90, False, 100, "MI"),
        _b("B14", 100, True, 105, "SI"),
        _b("B15", 105, True, 112.5, "VSI"),
        _b("B16", 112.5, True, INF, "MSI"),
    ),
    # Art. 7: uninterrupted driving before the break
    "break": (
        _b("C1", 4.5, False, 5, "MI"),
        _b("C2", 5, True, 6, "SI"),
        _b("C3", 6, True, INF, "VSI"),
    ),
    # Art. 8(2): daily rest < 11h where a reduced daily rest is not allowed
    "daily_rest_11": (
        _b("D1", 10, True, 11, "MI"),
        _b("D2", 8.5, True, 10, "SI"),
        _b("D3", -INF, False, 8.5, "VSI"),
    ),
    # Art. 8(2): reduced daily rest < 9h where reduction is allowed
    "daily_rest_9": (
        _b("D4", 8, True, 9, "MI"),
        _b("D5", 7, True, 8, "SI"),
        _b("D6", -INF, False, 7, "VSI"),
    ),
    # Art. 8(2): split daily rest 3h + [second part] < 3h + 9h
    "daily_rest_split": (
        _b("D7", 8, True, 9, "MI"),
        _b("D8", 7, True, 8, "SI"),
        _b("D9", -INF, False, 7, "VSI"),
    ),
    # Art. 8(5): daily rest < 9h in multi-manning
    "daily_rest_multi": (
        _b("D10", 8, True, 9, "MI"),
        _b("D11", 7, True, 8, "SI"),
        _b("D12", -INF, False, 7, "VSI"),
    ),
    # Art. 8(6): reduced weekly rest < 24h
    "weekly_rest_24": (
        _b("D13", 22, True, 24, "MI"),
        _b("D14", 20, True, 22, "SI"),
        _b("D15", -INF, False, 20, "VSI"),
    ),
    # Art. 8(6): weekly rest < 45h where a reduced weekly rest is not allowed
    "weekly_rest_45": (
        _b("D16", 42, True, 45, "MI"),
        _b("D17", 36, True, 42, "SI"),
        _b("D18", -INF, False, 36, "VSI"),
    ),
    # Art. 8(6) 2nd subpara: hours by which the six 24-hour periods are exceeded
    "weekly_rest_interval": (
        _b("D19", 0, False, 3, "MI"),
        _b("D20", 3, True, 12, "SI"),
        _b("D21", 12, True, INF, "VSI"),
    ),
}

# Fixed-severity rows.
FIXED: dict[str, tuple[str, str]] = {
    # Art. 8(6b) 2nd subpara: no compensation rest for two consecutive reduced weekly rests
    "consecutive_reduced_compensation": ("D22", "VSI"),
}


def classify(group: str, hours: float) -> tuple[str | None, str | None]:
    """Return ``(annex_iii_code, severity)`` for a measured value, or ``(None, None)``."""
    if group in FIXED:
        return FIXED[group]
    for band in BANDS[group]:
        if band.contains(hours):
            return band.code, band.severity
    return None, None
