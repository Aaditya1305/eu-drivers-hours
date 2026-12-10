# Scenario fixtures

Golden test vectors for Regulation (EC) No 561/2006 checks, stored as plain JSON so that other
implementations (ports to other languages, other engines) can reuse them.

## Format

```json
{
  "id": "s13_break_4h45",
  "title": "...",
  "legal_basis": ["Art. 7", "Annex III C1"],
  "derivation": "how the expected result follows from the legal text",
  "options": {"international_goods": false},
  "now": null,
  "input": {"start": "2025-01-04T00:00:00Z", "sequence": [["rest", "48h"], ["driving", "4h45m"], ...]},
  "expected": {
    "infringements": [{"rule": "break", "annex_iii": "C1", "severity": "MI", "measured_hours": 4.75}],
    "remaining": {"...": "subset of remaining() fields, optional"},
    "daily_periods": [{"...": "subset of fields, optional, in order"}],
    "compensations": [{"...": "optional"}],
    "weekly_driving_hours": {"<Monday ISO>": 0.0},
    "warnings": 0,
    "error": "substring of the expected validation error (instead of infringements)"
  }
}
```

`input` uses the input formats of the library: `sequence` entries are `[type, duration]`
(`"4h30m"`, `"45m"`), `{"type", "duration", "weekly"}` objects, or `{"repeat": n, "sequence": [...]}`.
`expected.infringements` is the complete list (order-independent); `measured_hours` is compared
with a tolerance of 0.01 h. Most scenarios start with a 48h rest from Saturday 2025-01-04 00:00
UTC, i.e. a regular weekly rest ending on Monday 2025-01-06 00:00 UTC.

## How the expectations were derived

Each file's `derivation` field explains the result step by step. The expectations were worked
out by hand from:

* the consolidated text of Regulation (EC) No 561/2006 (CELEX 02006R0561-20241231): Art. 4
  definitions, Art. 6 driving times, Art. 7 breaks, Art. 8 rest periods;
* Annex III to Directive 2006/22/EC as replaced by Delegated Directive (EU) 2024/846 for the
  row (B1..D22) and severity band of each measured value;
* Commission Guidance Note 7 ("each period of 24 hours", 2021): scenarios `s22` and `s23`
  re-create the time charts of its examples 3 and 2 (the activity types between the rests are
  not given in the chart and were chosen so as not to create other infringements);
* the assumptions listed in the main README (e.g. A4 for `s31`, A6/A7 for `s25`-`s30`).

No official machine-readable test vectors exist for this regulation. Two expectations were
corrected during development because the first hand calculation was wrong, not the engine:
`s29`/`s30` originally exceeded 90h in two weeks (fixed by using 6h days).

## Scenarios

| id | title | legal basis | expected |
|---|---|---|---|
| `s01_compliant_day` | One compliant day | Art. 6(1); Art. 7; Art. 8(2) | none |
| `s02_one_extension` | Daily driving 9h30 using an extension | Art. 6(1) 2nd subpara | none |
| `s03_third_extension` | Third day over 9h in one week | Art. 6(1); Dir 2006/22 Annex III B1 | B1 MI (9.5h) |
| `s04_extended_10h30` | Extended day of 10h30 | Art. 6(1); Annex III B5 | B5 MI (10.5h) |
| `s05_extended_11h30` | Extended day of 11h30 | Art. 6(1); Annex III B6 | B6 SI (11.5h) |
| `s06_extended_12h` | Extended day of 12h | Art. 6(1); Annex III B7 | B7 VSI (12h) |
| `s07_13h30` | 13h30 after both extensions used | Art. 6(1); Annex III B4 | B4 MSI (13.5h) |
| `s08_weekly_58h20` | Seven days of 8h20 in one week | Art. 6(2); Art. 8(6) 2nd subpara; Annex III B9, D20 | B9 MI (58.3333h), D20 SI (9.0833h) |
| `s10_fortnight_92h` | 92h in two consecutive weeks | Art. 6(3); Annex III B13 | B13 MI (92h) |
| `s11_split_break_ok` | Break split 15 + 30 minutes | Art. 7 2nd subpara | none |
| `s12_split_wrong_order` | Break split 30 then 15 minutes | Art. 7; Annex III C2 | C2 SI (5.5h) |
| `s13_break_4h45` | Driving 4h45 before the break | Art. 7; Annex III C1 | C1 MI (4.75h) |
| `s14_break_6h` | Driving 6h before the break | Art. 7; Annex III C3 | C3 VSI (6h) |
| `s15_work_not_break` | Other work does not interrupt the driving period | Art. 4(d); Art. 7; Annex III C2 | C2 SI (5h) |
| `s16_avail_not_break` | Availability does not count as break | Art. 4(d); Art. 7; Annex III C2 | C2 SI (5h) |
| `s17_split_daily_rest_ok` | Split daily rest 3h + 9h | Art. 4(g); Art. 8(2) | none |
| `s19_fourth_reduced` | Fourth reduced daily rest between weekly rests | Art. 8(4); Annex III D2 | D2 SI (9.5h) |
| `s20_daily_rest_8h` | Only 8h daily rest in 24h | Art. 8(2); Guidance Note 7; Annex III D4 | D4 MI (8h) |
| `s21_split_rest_short` | Split rest 3h + 8h | Art. 4(g); Art. 8(2); Annex III D7 | D7 MI (8h) |
| `s22_gn7_example_3` | GN7 example 3: rest straddling 24:00 reaching 11h | Art. 8(2); Guidance Note 7 example 3; Annex III D4 | D4 MI (8h) |
| `s23_gn7_example_2` | GN7 example 2: 7h rest straddling 24:00 | Art. 8(2); Guidance Note 7 example 2; Annex III D6 | D6 VSI (4h) |
| `s24_six_periods_2h` | Weekly rest 2h late | Art. 8(6) 2nd subpara; Annex III D19 | D19 MI (2h) |
| `s25_reduced_comp` | Reduced weekly rest compensated with the next weekly rest | Art. 8(6); Art. 8(6b); Art. 8(7) | none |
| `s26_reduced_no_comp` | Reduced weekly rest never compensated | Art. 8(6b); Art. 8(7) | weekly_rest_compensation n/c (15h) |
| `s27_weekly_22h` | Declared weekly rest of only 22h | Art. 8(6); Annex III D13 | D13 MI (22h) |
| `s28_2x_reduced_nat` | Two consecutive reduced weekly rests without derogation | Art. 8(6); Annex III D18 | D18 VSI (30h) |
| `s29_2x_reduced_intl` | Two consecutive reduced weekly rests, international, compensated | Art. 8(6) 3rd subpara; Art. 8(6b) 2nd subpara | none |
| `s30_2x_reduced_no_comp` | Two consecutive reduced weekly rests, compensation missing | Art. 8(6b) 2nd subpara; Annex III D22 | D22 VSI (5h) |
| `s31_monday_midnight` | Driving day crossing Monday 00:00 | Art. 4(i); Art. 6(1); Art. 6(2); Annex III B1 | B1 MI (9.5h) |
| `s32_remaining_mid` | remaining() during a shift after a 15 min break | Art. 6; Art. 7; Art. 8 | none |
| `s33_remaining_later` | remaining() at a later time (gap treated as rest) | Art. 8(2); Art. 8(4) | none |
| `s34_overlap_rejected` | Overlapping activities are rejected | input validation | error: overlap |
| `s35_gap_is_rest` | Gap between activities treated as rest | input validation; Art. 7 | none |
| `s36_three_weeks_90h` | Three compliant weeks, 90h per fortnight | Art. 6(2); Art. 6(3); Art. 8(6) | none |
| `s37_rest_at_24h` | 11h rest ending exactly at 24h, then a late rest | Art. 8(2) | none |
| `s38_third_10h_day` | Third 10h day in one week | Art. 6(1); Annex III B2 | B2 SI (10h) |
| `s39_no_lead_rest` | Data starting with driving (no weekly rest reference) | Art. 8(6) | none |
| `s40_ferry_daily_regular` | Ferry: regular daily rest interrupted twice (40 min total) | Art. 9(1); Guidance Note 6 | none |
| `s41_ferry_reduced_not_interruptible` | Ferry: net rest below 11h is not merged (a reduced daily rest cannot be interrupted) | Art. 9(1); Guidance Note 6 | B6 SI (11h), D9 VSI (5.5h) |
| `s42_ferry_third_interruption` | Ferry: third interruption not merged | Art. 9(1) | none |
| `s43_ferry_over_one_hour` | Ferry: interruptions over 1h in total not merged | Art. 9(1) | none |
| `s44_multi_manning_ok` | Multi-manning: 9h daily rests within 30h, remaining() deadline | Art. 4(o); Art. 8(5); Art. 7 4th subpara | none |
| `s45_multi_manning_without_option` | The s44 timeline checked as a single driver | Art. 8(2); Art. 8(4); Guidance Note 7; Annex III D6, D3 | 3 x D6 VSI (3h), D3 VSI (3h) |
| `s46_multi_manning_short_rest` | Multi-manning: only 8h rest within 30h | Art. 8(5); Annex III D10 | D10 MI (8h) |
| `s47_four_week_condition` | International: R R G R R G leaves a four-week window with one regular weekly rest | Art. 8(6) 3rd subpara; Art. 8(9) | four_week_weekly_rests n/c |
