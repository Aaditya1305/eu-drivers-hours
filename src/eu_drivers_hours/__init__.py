"""EU drivers' hours rule engine (Regulation (EC) No 561/2006 as amended by (EU) 2020/1054).

Not legal advice. See README for scope, assumptions and limitations.
"""

from .engine import (
    Compensation,
    DailyPeriod,
    Infringement,
    Options,
    Remaining,
    Report,
    WeeklyRest,
    analyze,
    remaining,
)
from .model import (
    Activity,
    Kind,
    Timeline,
    ValidationError,
    activities_from_sequence,
    load_bytes,
    load_csv,
    load_file,
    load_json,
    normalise,
)

__version__ = "0.4.0"

__all__ = [
    "Activity",
    "Compensation",
    "DailyPeriod",
    "Infringement",
    "Kind",
    "Options",
    "Remaining",
    "Report",
    "Timeline",
    "ValidationError",
    "WeeklyRest",
    "__version__",
    "activities_from_sequence",
    "analyze",
    "load_bytes",
    "load_csv",
    "load_file",
    "load_json",
    "normalise",
    "remaining",
]
