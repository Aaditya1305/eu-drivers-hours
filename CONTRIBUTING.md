# Contributing

Thanks for helping. Issues and pull requests are welcome.

* **Legal basis first.** Every rule change must cite the article (Regulation (EC) No 561/2006,
  consolidated text) or the official guidance it relies on. Never invent limits; if the text is
  ambiguous, add the chosen reading to the "Assumptions" list in the README.
* **Add a scenario.** New behaviour needs a JSON fixture in `testdata/scenarios/` with a
  `derivation` that explains the expected result by hand (see `testdata/README.md`).
* **Checks.** `pip install -e .[dev]`, then `ruff check .`, `ruff format --check .` and `pytest`
  must pass. CI runs them on Linux and Windows with Python 3.10 and 3.13.
* **Robustness.** Bad input must raise `ValidationError` (CLI exit code 2), never another
  exception. When you touch parsing, run the property tests longer:
  `HYPOTHESIS_PROFILE=deep pytest tests/test_robustness.py` (a few minutes).
* Keep the library free of runtime dependencies and keep public functions type-hinted.
* Do not commit real driver data. Use synthetic or anonymised schedules only.
