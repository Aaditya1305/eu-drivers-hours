"""JSON Schemas (draft 2020-12) for the input format and the CLI's JSON reports.

The schema files ship inside the package (``eu_drivers_hours/schemas/*.schema.json``) so
integrators can validate data without this library, e.g. in another language.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

SCHEMA_NAMES = ("input", "check-report", "remaining-report", "validate-report")
"""Names accepted by :func:`load_schema` and ``eu-drivers-hours schema NAME``."""

REPORT_SCHEMA_VERSION = 1
"""Value of ``schema_version`` in the CLI's JSON reports; raised on incompatible changes."""


def schema_text(name: str) -> str:
    """Return the schema file ``name`` (one of :data:`SCHEMA_NAMES`) as JSON text."""
    if name not in SCHEMA_NAMES:
        raise ValueError(f"unknown schema {name!r} (expected one of {', '.join(SCHEMA_NAMES)})")
    # one joinpath() argument per call: several arguments need Python 3.11
    path = resources.files("eu_drivers_hours").joinpath("schemas").joinpath(f"{name}.schema.json")
    return path.read_text(encoding="utf-8")


def load_schema(name: str) -> dict[str, Any]:
    """Return the schema ``name`` (one of :data:`SCHEMA_NAMES`) as a dict."""
    result: dict[str, Any] = json.loads(schema_text(name))
    return result
