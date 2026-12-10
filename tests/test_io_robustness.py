"""Input/output robustness: standard input, closed pipes, unwritable output, strict CSV
columns, and worst-case running time on long timelines (round 2 of the hostile-input work).
"""

from __future__ import annotations

import errno
import io
import json
import subprocess
import sys
import time

import pytest

from eu_drivers_hours import Options, ValidationError, analyze, load_bytes, load_csv
from eu_drivers_hours.cli import main
from eu_drivers_hours.model import activities_from_obj

JSON_DOC = b'{"start": "2025-01-06T00:00:00Z", "sequence": [["driving", "5h"], ["rest", "11h"]]}'
CSV_DOC = b"start,end,type\n2025-01-06T00:00:00Z,2025-01-06T05:00:00Z,driving\n"


def _stdin(monkeypatch, data: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))


@pytest.mark.parametrize("data", [JSON_DOC, b"\xef\xbb\xbf \n" + JSON_DOC, CSV_DOC])
def test_cli_reads_standard_input(monkeypatch, capsys, data) -> None:
    _stdin(monkeypatch, data)
    assert main(["check", "-"]) == 1  # 4h30 driving without a break
    out = capsys.readouterr().out
    assert "Art. 7" in out


def test_cli_standard_input_errors_name_the_source(monkeypatch, capsys) -> None:
    _stdin(monkeypatch, b"\xff\xfe")
    assert main(["validate", "-"]) == 2
    assert "standard input is not UTF-8" in capsys.readouterr().err
    _stdin(monkeypatch, b"")
    assert main(["validate", "-"]) == 2
    assert capsys.readouterr().err.startswith("error: CSV needs a header")


def test_load_bytes_sniffs_and_accepts_explicit_format() -> None:
    assert len(load_bytes(JSON_DOC)) == 2
    assert len(load_bytes(CSV_DOC)) == 1
    with pytest.raises(ValidationError, match="invalid JSON"):
        load_bytes(CSV_DOC, fmt="json")
    with pytest.raises(ValueError, match="unknown input format"):
        load_bytes(CSV_DOC, fmt="xml")


def test_cli_directory_message(tmp_path, capsys) -> None:
    assert main(["check", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: cannot read ") and "is a directory" in err


class _FailingStdout:
    def __init__(self, exc: OSError) -> None:
        self.exc = exc

    def write(self, _text: str) -> int:
        raise self.exc

    def flush(self) -> None:
        raise self.exc

    def fileno(self) -> int:
        raise io.UnsupportedOperation("fileno")


def _week(tmp_path):
    p = tmp_path / "a.json"
    p.write_bytes(JSON_DOC)
    return str(p)


def test_closed_pipe_is_not_an_input_error(tmp_path, monkeypatch, capsys) -> None:
    path = _week(tmp_path)
    monkeypatch.setattr(sys, "stdout", _FailingStdout(BrokenPipeError(errno.EPIPE, "x")))
    assert main(["check", path]) == 1  # the analysis result, not 2
    assert capsys.readouterr().err == ""


def test_unwritable_output_exit_4(tmp_path, monkeypatch, capsys) -> None:
    path = _week(tmp_path)
    monkeypatch.setattr(sys, "stdout", _FailingStdout(OSError(errno.ENOSPC, "No space left")))
    assert main(["check", path]) == 4
    err = capsys.readouterr().err
    assert err.startswith("error: cannot write output: No space left")
    assert path not in err


def test_real_closed_pipe_no_traceback(tmp_path) -> None:
    # Enough output to overflow the pipe buffer, then the reader goes away (like `| head`).
    p = tmp_path / "long.json"
    seq = [["driving", "1h"], ["rest", "30h"], ["driving", "1h"], ["rest", "46h"]]
    doc = {"start": "2025-01-06T00:00:00Z", "sequence": [{"repeat": 3000, "sequence": seq}]}
    p.write_text(json.dumps(doc), encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "eu_drivers_hours", "check", str(p)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    proc.stdout.read(100)
    proc.stdout.close()
    err = proc.stderr.read().decode()
    proc.wait(timeout=120)
    assert proc.returncode == 1, err
    assert "Traceback" not in err and "error" not in err and "Exception ignored" not in err


@pytest.mark.parametrize("value", ["x", "ja", "maybe", "2"])
@pytest.mark.parametrize("column", ["weekly", "ferry"])
def test_csv_rejects_unknown_flag_values(column, value) -> None:
    text = f"start,end,type,{column}\n2025-01-06T00:00:00Z,2025-01-06T05:00:00Z,rest,{value}\n"
    with pytest.raises(ValidationError, match=f"CSV line 2: '{column}' must be one of"):
        load_csv(text)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("", False), ("0", False), ("No", False), ("n", False), ("TRUE", True), ("y", True)],
)
def test_csv_accepts_documented_flag_values(value, expected) -> None:
    text = f"start,end,type,weekly\n2025-01-06T00:00:00Z,2025-01-08T05:00:00Z,rest,{value}\n"
    assert load_csv(text)[0].weekly is expected


def test_csv_rejects_surplus_fields() -> None:
    text = "start,end,type\n2025-01-06T00:00:00Z,2025-01-06T05:00:00Z,driving,extra\n"
    with pytest.raises(ValidationError, match="CSV line 2: more fields than the header"):
        load_csv(text)


def test_compensation_search_is_linear() -> None:
    # ~100 years of alternating 30h (reduced) and 46h (regular) weekly rests: 11,000
    # compensation obligations. v0.3.1 scanned every rest block per obligation (42 s on a
    # laptop); the bounded search takes about 2 s.
    seq = [["driving", "1h"], ["rest", "30h"], ["driving", "1h"], ["rest", "46h"]]
    acts = activities_from_obj(
        {"start": "1990-01-01T00:00:00Z", "sequence": [{"repeat": 11000, "sequence": seq}]}
    )
    t = time.perf_counter()
    report = analyze(acts, Options(international_goods=True))
    assert time.perf_counter() - t < 20
    assert len(report.compensations) == 11000  # same result as the old full scan
