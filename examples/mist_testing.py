"""Offline, ordered HTTP fixtures for MistClient tests. Use synthetic data only."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import requests


def response(
    status: int, payload: Any = None, *, headers: Mapping[str, str] | None = None
) -> requests.Response:
    """Build a buffered JSON response. Omit payload for an empty body."""
    result = requests.Response()
    result.status_code = status
    result.headers.update(headers or {})
    result._content = b"" if payload is None else json.dumps(payload).encode()
    result._content_consumed = True
    return result


@dataclass(frozen=True)
class Request:
    method: str
    url: str = field(repr=False)
    params: Mapping[str, Any] | None = field(repr=False)
    json_body: Any = field(repr=False)


class FakeSession(requests.Session):
    """Inject canned responses or request failures. Never fall back to networking."""

    def __init__(
        self, outcomes: Iterable[requests.Response | requests.RequestException]
    ) -> None:
        super().__init__()
        self._outcomes = deque(outcomes)
        self.calls: list[Request] = []

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        self.calls.append(
            Request(method, url, kwargs.get("params"), kwargs.get("json"))
        )
        if not self._outcomes:
            raise AssertionError("Unexpected HTTP request")
        outcome = self._outcomes.popleft()
        if isinstance(outcome, requests.RequestException):
            raise outcome
        return outcome

    def send(
        self, request: requests.PreparedRequest, **kwargs: Any
    ) -> requests.Response:
        raise AssertionError("Direct HTTP sends are disabled")

    def assert_consumed(self) -> None:
        if self._outcomes:
            raise AssertionError(f"{len(self._outcomes)} unused HTTP fixtures")
