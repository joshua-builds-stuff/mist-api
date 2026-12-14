from __future__ import annotations

import sys
from itertools import count
from pathlib import Path
from threading import Barrier, Lock
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
import mist_bulk  # noqa: E402
from mist_bulk import run_bulk  # noqa: E402


@pytest.mark.parametrize(
    "targets", ["site", [], [" "], ["a", "a"], ["a", "b", "c"], ["a", "b "]]
)
def test_scope_checked_before_start(targets) -> None:
    worker = Mock()
    with pytest.raises(ValueError):
        run_bulk(targets, worker, max_targets=2)
    worker.assert_not_called()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_targets": True},
        {"max_targets": 1001},
        {"max_workers": 0},
        {"max_workers": 17},
        {"starts_per_second": float("nan")},
        {"starts_per_second": float("inf")},
        {"starts_per_second": 0},
    ],
)
def test_invalid_limits(kwargs) -> None:
    with pytest.raises(ValueError):
        run_bulk(["site"], str, **{"max_targets": 1, **kwargs})


def test_overflow_consumes_only_one_extra_item() -> None:
    source = (str(i) for i in count())
    with pytest.raises(ValueError):
        run_bulk(source, str, max_targets=2)
    assert next(source) == "3"


def test_global_pacing_and_failure_isolation(monkeypatch) -> None:
    clock = Mock()
    clock.monotonic.return_value = 0.0

    def sleep(seconds):
        clock.monotonic.return_value += seconds
        return False

    stopped = Mock()
    stopped.wait.side_effect = sleep
    monkeypatch.setattr(mist_bulk, "Event", lambda: stopped)
    monkeypatch.setattr(mist_bulk, "time", clock)
    calls = []

    def worker(target):
        calls.append(target)
        if target == "b":
            raise RuntimeError("sensitive details")
        return "sensitive data"

    results = run_bulk(
        ["a", "b", "c"], worker, max_targets=3, starts_per_second=2, max_workers=2
    )
    assert sorted(calls) == ["a", "b", "c"]
    assert [r.target for r in results] == ["a", "b", "c"]
    assert [r.ok for r in results] == [True, False, True]
    assert results[1].error_type == "RuntimeError"
    assert results[2].value == "sensitive data"
    assert "sensitive" not in repr(results)
    assert [call.args[0] for call in stopped.wait.call_args_list] == [0, 0.5, 0.5]


def test_bounded_parallel_workers() -> None:
    lock, barrier = Lock(), Barrier(2, timeout=3)
    active = peak = 0

    def worker(_):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        barrier.wait()
        with lock:
            active -= 1

    results = run_bulk(
        ["a", "b", "c", "d"],
        worker,
        max_targets=4,
        max_workers=2,
        starts_per_second=100,
    )
    assert peak == 2
    assert all(r.ok and r.value is None for r in results)
