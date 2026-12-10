"""Command line interface: ``eu-drivers-hours check|remaining|validate``."""

from __future__ import annotations

import argparse
import errno
import io
import json
import os
import sys
from collections.abc import Sequence

from . import __version__
from .engine import Options, analyze, remaining
from .model import Activity, ValidationError, load_bytes, load_file, normalise, parse_time

DISCLAIMER = (
    "Not legal advice. Results are an automated reading of Regulation (EC) No 561/2006; "
    "only competent authorities and courts decide on infringements."
)
SEVERITY_ORDER = {"MI": 1, "SI": 2, "VSI": 3, "MSI": 4}


def _fmt_h(hours: float | None) -> str:
    if hours is None:
        return "-"
    minutes = round(hours * 60)
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    return f"{sign}{minutes // 60}h{minutes % 60:02d}"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="eu-drivers-hours",
        description=(
            "Check a driver's activity timeline against the EU drivers' hours rules "
            "(Regulation (EC) No 561/2006 as amended by Regulation (EU) 2020/1054) and "
            "classify infringements per Annex III of Directive 2006/22/EC (MSI/VSI/SI/MI). "
            + DISCLAIMER
        ),
        epilog=(
            "Input: JSON (list of {start,end,type} or {'activities': [...]} or "
            "{'start': ..., 'sequence': [[type, '4h30m'], ...]}) or CSV with header "
            "start,end,type[,weekly][,ferry]. Types: driving, work, availability, rest (break). "
            "Timestamps are ISO 8601 with UTC offset (years 1900-8999). FILE '-' reads "
            "standard input (JSON if it starts with [ or {, otherwise CSV). Exit codes: 0 ok, "
            "1 infringements found (check), 2 invalid input or unreadable file, "
            "3 internal error (a bug), 4 output could not be written, 130 interrupted."
        ),
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("file", help="activity file (.json or .csv), or - for standard input")
        sp.add_argument("--format", choices=["text", "json"], default="text")
        sp.add_argument(
            "--international",
            action="store_true",
            help="international goods transport: allow two consecutive reduced weekly rests "
            "(Art. 8(6) 3rd subpara)",
        )
        sp.add_argument(
            "--multi-manning",
            action="store_true",
            help="the driver is engaged in multi-manning: daily rest of 9h within 30h "
            "(Art. 8(5)) instead of the 24h rules",
        )
        sp.add_argument(
            "--gaps",
            choices=["rest", "error"],
            default="rest",
            help="treat gaps between activities as rest (default) or reject them",
        )

    c = sub.add_parser("check", help="list infringements with severity")
    common(c)
    c.add_argument(
        "--min-severity",
        choices=["MI", "SI", "VSI", "MSI"],
        help="only report infringements of at least this severity (uncategorised are kept)",
    )
    c.add_argument(
        "--details", action="store_true", help="also print daily periods and weekly rests"
    )
    r = sub.add_parser("remaining", help="driving time left and next break/rest due")
    common(r)
    r.add_argument("--now", help="reference time (ISO 8601, default: end of data)")
    v = sub.add_parser("validate", help="validate and normalise the input only")
    common(v)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the exit code.

    0 ok, 1 infringements found, 2 bad input, 3 bug, 4 output not writable, 130 interrupted.
    The report is built in memory first, so an input error never leaves partial output and
    an output error is never reported as a problem with the input file.
    """
    args = _parser().parse_args(argv)
    buf = io.StringIO()
    try:
        code = _run(args, buf)
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(
            f"error: cannot read {exc.filename or args.file}: {exc.strerror or exc}",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        print(
            f"internal error: {type(exc).__name__}: {exc}\n"
            "This is a bug in eu-drivers-hours; please report it with the input file at "
            "https://github.com/Xeltic69/eu-drivers-hours/issues",
            file=sys.stderr,
        )
        return 3
    return _emit(buf.getvalue(), code)


def _emit(text: str, code: int) -> int:
    """Write the report to stdout; a reader that stops early (``| head``) is not an error."""
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except OSError as exc:
        # Windows reports a closed pipe as EINVAL instead of EPIPE.
        closed = isinstance(exc, BrokenPipeError) or (os.name == "nt" and exc.errno == errno.EINVAL)
        _detach_stdout()
        if closed:
            return code
        print(f"error: cannot write output: {exc.strerror or exc}", file=sys.stderr)
        return 4
    return code


def _detach_stdout() -> None:
    """Point stdout at devnull so the interpreter's final flush cannot fail again
    (the recipe in the Python ``signal`` module documentation, note on SIGPIPE)."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (OSError, ValueError, io.UnsupportedOperation):
        pass


def _load(path: str) -> list[Activity]:
    if path == "-":
        return load_bytes(sys.stdin.buffer.read(), "standard input")
    return load_file(path)


def _run(args: argparse.Namespace, out: io.StringIO) -> int:
    opts = Options(
        international_goods=args.international,
        gap_policy=args.gaps,
        multi_manning=args.multi_manning,
    )
    tl = normalise(_load(args.file), opts.gap_policy)
    if getattr(args, "now", None):
        try:
            now = parse_time(args.now)
        except ValidationError as exc:
            raise ValidationError(f"--now: {exc}") from None
    else:
        now = None

    if args.command == "validate":
        if args.format == "json":
            json.dump(
                {
                    "activities": len(tl.activities),
                    "start": tl.start.isoformat(),
                    "end": tl.end.isoformat(),
                    "warnings": tl.warnings,
                },
                out,
                indent=2,
            )
            out.write("\n")
        else:
            out.write(f"OK: {len(tl.activities)} activities, {tl.start} - {tl.end}\n")
            for w in tl.warnings:
                out.write(f"warning: {w}\n")
        return 0

    if args.command == "remaining":
        rem = remaining(tl, now, opts)
        if args.format == "json":
            d = rem.to_dict()
            d["disclaimer"] = DISCLAIMER
            json.dump(d, out, indent=2)
            out.write("\n")
            return 0
        out.write(f"As of {rem.as_of.isoformat()}\n")
        out.write(f"  Driving left now:      {_fmt_h(rem.driving_left_hours)}\n")
        out.write(
            f"  Today:                 {_fmt_h(rem.daily_driving_hours)} of "
            f"{_fmt_h(rem.daily_limit_hours)} (left {_fmt_h(rem.daily_left_hours)}, "
            f"extensions left this week: {rem.extensions_left_this_week})\n"
        )
        out.write(
            f"  This week:             {_fmt_h(rem.weekly_driving_hours)} of 56h00 "
            f"(left {_fmt_h(rem.weekly_left_hours)})\n"
        )
        out.write(
            f"  This + last week:      {_fmt_h(rem.fortnight_driving_hours)} of 90h00 "
            f"(left {_fmt_h(rem.fortnight_left_hours)})\n"
        )
        out.write(
            f"  Next break:            after {_fmt_h(rem.driving_until_break_hours)} driving, "
            f"{rem.break_needed_minutes} min\n"
        )
        if rem.daily_rest_latest_start:
            out.write(f"  Daily rest start by:   {rem.daily_rest_latest_start.isoformat()}\n")
        out.write(f"  Reduced daily rests left: {rem.reduced_daily_rests_left}\n")
        if rem.weekly_rest_latest_start:
            out.write(f"  Weekly rest start by:  {rem.weekly_rest_latest_start.isoformat()}\n")
        for c in rem.pending_compensations:
            out.write(
                f"  Compensation pending:  {_fmt_h(c.deficit_hours)} for reduced weekly rest of "
                f"{c.reduced_rest_start.isoformat()}, due by {c.deadline.isoformat()}\n"
            )
        out.write(DISCLAIMER + "\n")
        return 0

    rep = analyze(tl, opts)
    items = rep.infringements
    if args.min_severity:
        floor = SEVERITY_ORDER[args.min_severity]
        items = [i for i in items if i.severity is None or SEVERITY_ORDER[i.severity] >= floor]
    if args.format == "json":
        d = rep.to_dict()
        d["infringements"] = [i.to_dict() for i in items]
        d["disclaimer"] = DISCLAIMER
        json.dump(d, out, indent=2)
        out.write("\n")
    else:
        out.write(
            f"Period {tl.start.isoformat()} - {tl.end.isoformat()}: {len(items)} infringement(s)\n"
        )
        for i in items:
            sev = i.severity or "n/c"
            code = i.annex_iii or "-"
            tag = " (ongoing)" if i.ongoing else ""
            out.write(
                f"  [{sev:>3}] {code:<4} {i.article:<22} {i.start:%Y-%m-%d %H:%M} - "
                f"{i.end:%Y-%m-%d %H:%M}  measured {_fmt_h(i.measured_hours)} "
                f"limit {_fmt_h(i.limit_hours)}  {i.description}{tag}\n"
            )
        if args.details:
            out.write("Daily periods:\n")
            for p in rep.daily_periods:
                out.write(
                    f"  {p.start:%Y-%m-%d %H:%M} - {p.end:%Y-%m-%d %H:%M}  driving "
                    f"{_fmt_h(p.driving_hours)}  rest {_fmt_h(p.rest_hours)} {p.rest_type}"
                    f"{' (weekly)' if p.weekly_rest else ''}\n"
                )
            out.write("Weekly rests:\n")
            for w in rep.weekly_rests:
                out.write(
                    f"  {w.start:%Y-%m-%d %H:%M} - {w.end:%Y-%m-%d %H:%M}  {_fmt_h(w.hours)} {w.type}\n"
                )
        for w in rep.warnings:
            out.write(f"warning: {w}\n")
        out.write(DISCLAIMER + "\n")
    return 1 if items else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
