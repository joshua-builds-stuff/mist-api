from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from mist_client import MistAPIError, MistClient  # noqa: E402
from mist_testing import FakeSession, response  # noqa: E402


def test_session_records_only_requests_and_exhausts_without_network() -> None:
    session = FakeSession([response(204)])
    with pytest.raises(AssertionError, match="unused"):
        session.assert_consumed()
    client = MistClient("synthetic", session=session)
    assert (
        client.request_json(
            "PUT", "/sites/site", params={"a": "b"}, json_body={"name": "sample"}
        )
        is None
    )
    session.assert_consumed()
    call = session.calls[0]
    assert call.method == "PUT"
    assert call.url.endswith("/api/v1/sites/site")
    assert call.params == {"a": "b"}
    assert call.json_body == {"name": "sample"}
    assert "sample" not in repr(call)
    with pytest.raises(AssertionError, match="Unexpected"):
        client.request_json("GET", "/self")
    with pytest.raises(AssertionError, match="disabled"):
        session.send(requests.PreparedRequest())


def test_rate_limit_then_success_and_single_write_attempt() -> None:
    session = FakeSession(
        [
            response(429, headers={"Retry-After": "2"}),
            response(200, {"id": "site"}),
            requests.Timeout("private"),
        ]
    )
    delays = []
    client = MistClient(
        "synthetic", session=session, sleep=delays.append, retry_jitter=0
    )
    assert client.request_json("GET", "/self") == {"id": "site"}
    assert delays == [2]
    with pytest.raises(MistAPIError) as failure:
        client.request_json("DELETE", "/sites/site")
    assert failure.value.outcome_indeterminate
    assert [call.method for call in session.calls] == ["GET", "GET", "DELETE"]
    session.assert_consumed()
