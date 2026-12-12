from __future__ import annotations

import csv
import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from mist_export import atomic_write_csv, atomic_write_json  # noqa: E402


def test_csv_allowlist_and_formula_headers(tmp_path) -> None:
    path = tmp_path / "report.csv"
    rows = [{"@field": " \t-1", "other": "secret", "missing": None}]
    assert atomic_write_csv(path, rows, fieldnames=["@field", "missing"]) == 1
    with path.open(encoding="utf-8", newline="") as f:
        assert list(csv.reader(f)) == [["'@field", "missing"], ["' \t-1", ""]]
    assert "secret" not in path.read_text()


@pytest.mark.parametrize("fields", [[], ["a", "a"], ["   "], "name", ["=a", "'=a"]])
def test_invalid_headers_rejected(tmp_path, fields) -> None:
    path = tmp_path / "report.csv"
    with pytest.raises(ValueError):
        atomic_write_csv(path, [], fieldnames=fields)
    assert not path.exists()


def test_json_unicode_and_private_permissions(tmp_path) -> None:
    path = tmp_path / "report.json"
    body = {"sites": ["café", "東京"], "count": 2}
    atomic_write_json(path, body)
    assert json.loads(path.read_text(encoding="utf-8")) == body
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("bad_value", [float("nan"), set()])
def test_json_partial_failure_leaves_original(tmp_path, bad_value) -> None:
    path = tmp_path / "report.json"
    path.write_text("original")
    with pytest.raises((TypeError, ValueError)):
        atomic_write_json(path, ["first", bad_value])
    assert path.read_text() == "original"
    assert list(tmp_path.iterdir()) == [path]
