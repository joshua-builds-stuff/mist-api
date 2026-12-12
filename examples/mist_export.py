"""Atomic UTF-8 reports with explicit CSV columns. Pass only approved data."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TextIO

FORMULA_PREFIXES = frozenset({"=", "+", "-", "@"})


def safe_csv_cell(value: Any) -> str:
    """Neutralize values that spreadsheet programs may interpret as formulas."""
    if value is None:
        return ""
    text = str(value)
    candidate = text.lstrip(" \t\r\n")
    if (candidate and candidate[0] in FORMULA_PREFIXES) or text.startswith(
        ("\t", "\r", "\n")
    ):
        return f"'{text}"
    return text


@contextmanager
def _atomic_text(output: str | os.PathLike[str]) -> Iterator[TextIO]:
    destination = Path(output)
    if not destination.parent.is_dir():
        raise ValueError(f"Output directory does not exist: {destination.parent}")
    fd, temporary_name = tempfile.mkstemp(
        dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            yield handle
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, destination)
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def atomic_write_csv(
    output: str | os.PathLike[str],
    rows: Iterable[Mapping[str, Any]],
    *,
    fieldnames: Sequence[str],
) -> int:
    """Stream only the selected columns, escaping both headings and data."""
    if isinstance(fieldnames, str):
        raise ValueError("Pass a sequence of column names")
    columns = tuple(fieldnames)
    if not columns or not all(isinstance(k, str) and k.strip() for k in columns):
        raise ValueError("Pass nonempty column names")
    headers = [safe_csv_cell(key) for key in columns]
    if len(set(headers)) != len(headers):
        raise ValueError("CSV column names must be unique after escaping")
    count = 0
    with _atomic_text(output) as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(safe_csv_cell(row.get(key)) for key in columns)
            count += 1
    return count


def atomic_write_json(output: str | os.PathLike[str], value: Any) -> None:
    """Write a JSON value, rejecting non-finite numbers and preserving Unicode."""
    with _atomic_text(output) as handle:
        json.dump(value, handle, allow_nan=False, ensure_ascii=False, indent=2)
        handle.write("\n")
