"""Single-field changes use synthetic responses and never contact a tenant."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import Mock, call

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

from mist_changes import ChangeError, FieldChange  # noqa: E402
from mist_client import DEFAULT_BASE_URL, MistAPIError, MistClient  # noqa: E402
from mist_testing import FakeSession, response  # noqa: E402

TARGET = "/objects/fixture"
OLD = {"name": "old", "private": "exclude-me"}
NEW = {**OLD, "name": "new"}


def validate_name(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Expected a nonempty name")


@pytest.fixture
def change():
    return FieldChange(TARGET, "name", validate_name)


def fake(*responses, retry=False):
    return Mock(
        base_url=DEFAULT_BASE_URL,
        retry_unsafe_methods=retry,
        request_json=Mock(side_effect=responses),
    )


@pytest.fixture
def args(tmp_path):
    return dict(
        apply=True, confirmation=TARGET, rollback_file=tmp_path / "rollback.json"
    )


def test_preview_and_noop_are_read_only(change, args, capsys):
    client = fake(OLD, OLD)
    assert not change.run(client, "new")
    assert not change.run(client, "old", **args)
    assert client.request_json.call_args_list == [call("GET", TARGET)] * 2
    assert not args["rollback_file"].exists()
    preview = capsys.readouterr().out
    assert TARGET in preview and "new" in preview and "old" in preview
    assert "exclude-me" not in preview


@pytest.mark.parametrize("path", ["/a/../b", "//host/a", "/a/%2e", "/a?value=hidden"])
def test_ambiguous_paths_are_rejected(path):
    with pytest.raises(ValueError):
        FieldChange(path, "name", validate_name)


@pytest.mark.parametrize("field", ["password", "psk", "api_token", "shared_secret"])
def test_obvious_sensitive_fields_are_rejected(field):
    with pytest.raises(ValueError, match="sensitive"):
        FieldChange(TARGET, field, validate_name)


def test_apply_and_rollback_preserve_the_original_record(change, args, capsys):
    record = args["rollback_file"]
    client = fake(OLD, OLD, None, NEW, NEW, NEW, NEW, None, OLD)
    assert change.run(client, "new", **args)
    undo_data = record.read_bytes()
    assert json.loads(undo_data) == {
        "version": 1,
        "base_url": DEFAULT_BASE_URL,
        "path": TARGET,
        "field": "name",
        "before": "old",
        "applied": "new",
    }
    assert not change.rollback(client, record)
    assert change.rollback(client, **args)
    assert record.read_bytes() == undo_data
    assert "exclude-me" not in capsys.readouterr().out
    get = call("GET", TARGET)
    assert client.request_json.call_args_list == [
        get,
        get,
        call("PUT", TARGET, json_body={"name": "new"}),
        get,
        get,
        get,
        get,
        call("PUT", TARGET, json_body={"name": "old"}),
        get,
    ]


@pytest.mark.parametrize(
    "key, value",
    [
        ("base_url", "other"),
        ("path", "/objects/other"),
        ("field", "other"),
        ("version", True),
    ],
)
def test_wrong_record_never_reaches_client(change, args, key, value):
    assert change.run(fake(OLD, OLD, None, NEW), "new", **args)
    record = args["rollback_file"]
    record.write_text(json.dumps({**json.loads(record.read_bytes()), key: value}))
    client = fake()
    with pytest.raises(ChangeError, match="does not match"):
        change.rollback(client, **args)
    client.request_json.assert_not_called()


def test_rollback_checks_live_value_and_confirmation(change, args):
    assert change.run(fake(OLD, OLD, None, NEW), "new", **args)
    client = fake({"name": "later"}, NEW)
    with pytest.raises(ChangeError, match="no longer matches"):
        change.rollback(client, **args)
    with pytest.raises(ChangeError, match="confirm-target"):
        change.rollback(client, **{**args, "confirmation": "other"})
    assert client.request_json.call_args_list == [call("GET", TARGET)] * 2


def test_preflight_checks_no_retry_rollback_size_and_concurrency(change, args):
    client = fake(OLD, {"name": ""}, OLD, OLD, {**OLD, "private": "changed"})
    with pytest.raises(ChangeError, match="supply a rollback"):
        change.run(client, "new", apply=True, confirmation=TARGET)
    with pytest.raises(ChangeError, match="confirm-target"):
        change.run(client, "new", **{**args, "confirmation": TARGET + " "})
    with pytest.raises(ChangeError, match="cannot be restored"):
        change.run(client, "new", **args)
    with pytest.raises(ChangeError, match="16 KiB"):
        change.run(client, "x" * 16384, **args)
    with pytest.raises(ChangeError, match="changed after"):
        change.run(client, "new", **args)
    assert client.request_json.call_args_list == [call("GET", TARGET)] * 5
    retrying = fake(OLD, retry=True)
    with pytest.raises(ChangeError, match="disable automatic"):
        change.run(retrying, "new", **args)
    retrying.request_json.assert_called_once_with("GET", TARGET)
    assert not args["rollback_file"].exists()


def test_boolean_is_distinct_from_integer_during_verification(args):
    change = FieldChange(TARGET, "flag", lambda value: None)
    current = {"flag": 1}
    client = fake(current, current, None, current)
    with pytest.raises(ChangeError, match="Verification failed"):
        change.run(client, True, **args)
    assert not args["rollback_file"].exists()


@pytest.mark.parametrize("status", [None, 408, 503])
def test_uncertain_write_uses_single_attempt_and_reconciles(change, args, status):
    uncertainty = requests.Timeout() if status is None else response(status)
    session = FakeSession(
        [response(200, OLD), response(200, OLD), uncertainty, response(200, NEW)]
    )
    with MistClient("synthetic", session=session) as client:
        assert change.run(client, "new", **args)
    session.assert_consumed()
    assert args["rollback_file"].is_file()
    assert [c.method for c in session.calls] == ["GET", "GET", "PUT", "GET"]
    assert session.calls[2].json_body == {"name": "new"}


def test_failed_verification_keeps_pending_separate_and_unusable(change, args):
    record = args["rollback_file"]
    record.write_bytes(b"prior")
    client = fake(
        OLD, OLD, MistAPIError("uncertain"), {"name": {"private": "exclude-me"}}
    )
    with pytest.raises(ChangeError, match="outcome is unknown"):
        change.run(client, "new", **args)
    pending = record.with_name(record.name + ".pending.json")
    assert record.read_bytes() == b"prior"
    assert b"exclude-me" not in pending.read_bytes()
    assert json.loads(pending.read_bytes())["outcome"] == "indeterminate"
    with pytest.raises(ChangeError, match="unexpected schema"):
        change.rollback(client, pending, apply=True, confirmation=TARGET)
