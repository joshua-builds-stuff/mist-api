"""Bound and pace independent operations on an explicit list of target IDs."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from concurrent.futures import CancelledError, ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import islice
from threading import Event, Lock
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class BulkResult(Generic[T]):
    """One outcome. Keep target IDs, return values and exception text out of repr."""

    target: str = field(repr=False)
    value: T | None = field(default=None, repr=False)
    error_type: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_type is None


def run_bulk(
    targets: Iterable[str],
    worker: Callable[[str], T],
    *,
    max_targets: int,
    max_workers: int = 1,
    starts_per_second: float = 1,
) -> list[BulkResult[T]]:
    """Validate all targets first, then call worker once per ID in a bounded pool.

    Results follow input order. Pacing covers task starts across the whole pool,
    not individual HTTP requests made inside a worker. Use a separate client per
    worker. The caller must confirm writes and handle recovery inside the worker.
    """
    if type(max_targets) is not int or not 1 <= max_targets <= 1000:
        raise ValueError("max_targets must be an integer from 1 to 1000")
    if type(max_workers) is not int or not 1 <= max_workers <= 16:
        raise ValueError("max_workers must be an integer from 1 to 16")
    if (
        type(starts_per_second) not in (int, float)
        or not 0.01 <= starts_per_second <= 100
    ):
        raise ValueError("starts_per_second must be from 0.01 to 100")
    if isinstance(targets, (str, bytes)) or not callable(worker):
        raise ValueError("Pass a collection of target IDs and a callable worker")
    ids = list(islice(targets, max_targets + 1))
    if not ids or len(ids) > max_targets:
        raise ValueError("Expected 1 to max_targets targets")
    if not all(
        isinstance(t, str) and t not in {"", ".", ".."} and t.strip() == t for t in ids
    ):
        raise ValueError("Invalid target ID")
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate target IDs")

    gate = Lock()
    stopped = Event()
    next_start = time.monotonic()

    def execute(target: str) -> BulkResult[T]:
        nonlocal next_start
        with gate:
            delay = next_start - time.monotonic()
            if stopped.wait(max(0, delay)):
                raise CancelledError
            next_start = time.monotonic() + 1 / starts_per_second
        try:
            return BulkResult(target, value=worker(target))
        except Exception as exc:
            return BulkResult(target, error_type=type(exc).__name__)

    pool = ThreadPoolExecutor(max_workers=max_workers)
    try:
        return list(pool.map(execute, ids))
    finally:
        stopped.set()
        pool.shutdown(wait=True, cancel_futures=True)
