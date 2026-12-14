"""Exercise Requests' real preparation and streaming logic without a network."""

from __future__ import annotations

import gzip
import sys
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from urllib3.response import HTTPResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

from mist_client import (  # noqa: E402
    MAX_CONFIGURABLE_RESPONSE_BYTES,
    MistAPIError,
    MistClient,
)


def response(body: bytes = b"{}", status: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result.raw = BytesIO(body)
    result.close = Mock(wraps=result.close)
    return result


@pytest.fixture
def session(monkeypatch):
    with requests.Session() as session:
        adapter = session.get_adapter("https://")
        monkeypatch.setattr(adapter, "send", Mock())
        yield session, adapter.send


@pytest.mark.parametrize("session_auth", [None, ("fixture", "ignored")])
def test_explicit_auth_preserves_session_settings(session, monkeypatch, session_auth):
    transport, send = session
    netrc = Mock(return_value=("ambient", "ignored"))
    monkeypatch.setattr(requests.sessions, "get_netrc_auth", netrc)
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "fixture-ca.pem")
    transport.auth = session_auth
    hook = Mock(return_value=None)
    transport.hooks["response"].append(hook)
    send.return_value = response()

    assert MistClient("fixture", session=transport).request_json("GET", "/self") == {}
    netrc.assert_not_called()
    assert send.call_args.args[0].headers["Authorization"] == "Token fixture"
    assert send.call_args.kwargs["verify"] == "fixture-ca.pem"
    assert send.call_args.kwargs["stream"] is True
    hook.assert_called_once()
    assert transport.auth == session_auth
    assert transport.trust_env


@pytest.mark.parametrize(
    "limit", [0, -1, True, 1.5, MAX_CONFIGURABLE_RESPONSE_BYTES + 1]
)
def test_invalid_response_limit(limit):
    with pytest.raises(ValueError, match="max_response_bytes"):
        MistClient("fixture", max_response_bytes=limit)


def test_exact_limit_preserves_buffered_response_api(session):
    transport, send = session
    body = b'{"ok":true}'
    send.return_value = response(body)
    client = MistClient("fixture", session=transport, max_response_bytes=len(body))
    with client.request("GET", "/self") as result:
        assert result.content == body
        assert result.json() == {"ok": True}
        assert b"".join(result.iter_content(3)) == body


def test_limit_counts_decoded_bytes_before_json_parsing(session):
    transport, send = session
    hook = Mock(return_value=None)
    transport.hooks["response"].append(hook)
    data = gzip.compress(b'{"value":"' + b"a" * 4096 + b'"}')
    assert len(data) < 100
    result = send.return_value = response()
    result.headers.update(
        {"Content-Encoding": "gzip", "Content-Length": str(len(data))}
    )
    result.raw = HTTPResponse(
        body=BytesIO(data), headers=result.headers, preload_content=False
    )
    result.json = Mock(side_effect=AssertionError("must not parse oversized response"))
    client = MistClient("fixture", session=transport, max_response_bytes=100)
    with pytest.raises(MistAPIError, match="size limit") as error:
        client.request_json("PUT", "/self")
    assert error.value.outcome_indeterminate
    hook.assert_not_called()
    result.close.assert_called_once()
    send.assert_called_once()


def test_limit_accumulates_chunks_and_stops_reading(session):
    transport, send = session
    result = send.return_value = response()
    result.raw.read = Mock(side_effect=[b"12", b"34", AssertionError("read too far")])
    client = MistClient("fixture", session=transport, max_response_bytes=3)
    with pytest.raises(MistAPIError, match="size limit"):
        client.request("GET", "/self")
    result.close.assert_called_once()
    send.assert_called_once()


@pytest.mark.parametrize("status", [302, 401, 503])
def test_error_and_redirect_bodies_are_never_read(session, status):
    transport, send = session
    result = send.return_value = response(status=status)
    result.headers["Location"] = "https://example.invalid/"
    result.raw.read = Mock(side_effect=AssertionError("unexpected body read"))
    client = MistClient("fixture", session=transport, max_retries=0)
    with pytest.raises(MistAPIError) as error:
        client.request_json("GET", "/self")
    assert error.value.status_code == status
    result.close.assert_called_once()
    send.assert_called_once()


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_stream_failures_keep_retry_policy_and_close(session, method):
    transport, send = session
    failed = response()
    failed.raw.read = Mock(side_effect=requests.ConnectionError("private diagnostic"))
    send.side_effect = [failed, response()]
    client = MistClient("fixture", session=transport, sleep=lambda _: None)
    if method == "GET":
        assert client.request_json(method, "/self") == {}
        assert send.call_count == 2
    else:
        with pytest.raises(MistAPIError) as error:
            client.request_json(method, "/self")
        assert "private diagnostic" not in str(error.value)
        assert error.value.outcome_indeterminate
        send.assert_called_once()
    failed.close.assert_called_once()
