"""Offline source review with synthetic OpenAPI and generated Python samples."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import validate_tool as validator


@pytest.fixture
def spec():
    model = {
        "type": "object",
        "required": ["id", "name"],
        "properties": {
            "name": {"type": "string"},
            "id": {"readOnly": True},
            "old": {"deprecated": True},
            "mode": {"enum": ["a", "b"]},
            "options": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["active"],
                    "properties": {"active": {"type": "boolean"}},
                },
            },
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {"title": "Mist test", "version": "1"},
        "components": {
            "schemas": {"row": model},
            "parameters": {"page": {"in": "query", "name": "page"}},
            "requestBodies": {
                "row": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "allOf": [
                                    {"$ref": "#/components/schemas/row"},
                                    {
                                        "properties": {
                                            "band": {
                                                "anyOf": [
                                                    {"type": "integer"},
                                                    {"type": "string"},
                                                ]
                                            }
                                        }
                                    },
                                ]
                            }
                        }
                    },
                }
            },
        },
        "paths": {
            "/api/v1/orgs/{org_id}/sites": {
                "parameters": [{"in": "query", "name": "scope", "required": True}],
                "get": {
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "array",
                                        "items": {"$ref": "#/components/schemas/row"},
                                    }
                                }
                            }
                        }
                    },
                    "parameters": [
                        {"$ref": "#/components/parameters/page"},
                        {"in": "query", "name": "limit"},
                        {"in": "query", "name": "scope", "required": False},
                    ],
                },
                "post": {"requestBody": {"$ref": "#/components/requestBodies/row"}},
            },
            "/api/v1/self": {"get": {}},
            "/api/v1/legacy": {"delete": {"deprecated": True}},
        },
    }


def codes(source, spec):
    return {issue.code for issue in validator.review(source, spec)}


def test_read_only_example_and_named_paths(spec):
    root = Path(__file__).resolve().parents[1]
    assert not codes((root / "examples/list_sites.py").read_text(), spec)
    assert not codes('path = f"/orgs/{org}/sites"\nc.paginate(path)', spec)
    assert not codes('c.request_json(method="GET", path="/self")', spec)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('c.request_json("GET", "/orgs/abc/sites")', {"pagination"}),
        ('c.request_json("DELETE", "/legacy")', {"write", "deprecated"}),
        ('c.request_json("DELETE", "/self")', {"write", "method"}),
        ('c.paginate("/self")', {"page-mode"}),
        ('c.request_json("GET", "/api/v1/self")', {"path"}),
        ('c.request_json("GET", "/bad")', {"path"}),
        ("c.request_json(method, path)", {"dynamic-call"}),
        ('c.request("GET", "/self", **opts)', {"dynamic-call"}),
        ('c.request("GET", "/self", params=options)', {"dynamic-query"}),
        ('c.paginate("/orgs/x/sites", params={"typo": 1})', {"unknown-query"}),
        (
            'c.request("POST", "/orgs/x/sites")',
            {"required-query", "missing-body", "write"},
        ),
        ('c.request("GET", "/self", json_body=[])', {"unexpected-body"}),
        ("import mistapi as sdk\nsdk.APISession()", {"sdk", "no-calls"}),
        (
            'import requests as r\nr.get("http://api.mist.com/api/v1/self")',
            {"transport", "timeout", "tls"},
        ),
        ('requests.get("https://api.mist.com/api/v1/self", timeout=3)', {"transport"}),
        ("MistClient(key, retry_unsafe_methods=True)", {"no-calls", "retries"}),
        ('Retry(allowed_methods=["POST"])', {"no-calls", "retries"}),
        ("print(api_token)", {"no-calls", "exposure"}),
        ('c = MistClient("dummy")', {"no-calls", "credentials"}),
        ('headers = {"Authorization": "dummy"}', {"no-calls", "credentials"}),
    ],
)
def test_checks(source, expected, spec):
    assert codes(source, spec) == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ('{"name":"example", "band":5}', set()),
        ('{"name":"example", "mode":"x"}', {"body-choice"}),
        ('{"Name":"example", "id":5}', {"missing-field", "read-only", "unknown-field"}),
        ('{"name":5, "old":True}', {"body-type", "deprecated-field"}),
        ('{"name":"n", "options":[{"active":1}]}', {"body-type"}),
        ('{"name":"n", "options":[{}]}', {"missing-field"}),
        ('{"name":"n", "band":[]}', {"schema-review"}),
        ('{"name":name}', {"dynamic-body"}),
        ("{**options}", {"dynamic-body"}),
        ("[]", {"body-type"}),
        ("build_payload()", {"dynamic-body"}),
    ],
)
def test_composed_request_body(body, expected, spec):
    src = f'body = {body}\nc.request_json("POST","/orgs/id/sites",params={{"scope":1}},json_body=body)'
    assert codes(src, spec) == expected | {"write"}


@pytest.mark.parametrize(
    "ref", ["#/components/schemas/row", "https://example.invalid/schema"]
)
def test_cycle_or_external_ref_requires_review(spec, ref):
    spec["components"]["schemas"]["row"] = {"$ref": ref}
    assert "schema-review" in codes(
        'c.request_json("POST","/orgs/id/sites",json_body={})', spec
    )


def test_cli_does_not_execute_input_or_echo_values(tmp_path, capsys, spec):
    cache = tmp_path / "spec.json"
    cache.write_text(json.dumps(spec))
    source = tmp_path / "tool.py"
    marker = tmp_path / "touched"
    source.write_text(
        f'open({str(marker)!r}, "w")\nMistClient("hidden-value")\nc.request("GET","/self")'
    )
    args = [str(source), "--spec", str(cache), "--json"]
    assert validator.main(args) == 1
    output = capsys.readouterr()
    assert not marker.exists()
    assert "hidden-value" not in output.out + output.err
    assert [(x["line"], x["code"]) for x in json.loads(output.out)] == [
        (2, "credentials")
    ]
    source.write_text('c.request_json("GET", "/self")')
    assert validator.main(args) == 0
    assert json.loads(capsys.readouterr().out) == []
    for malformed in [b'"hidden-value', b"\xff", b" " * (validator.MAX_BYTES + 1)]:
        source.write_bytes(malformed)
        assert validator.main(args) == 2
        assert "hidden-value" not in capsys.readouterr().err
    cache.unlink()
    assert validator.main(args) == 2


@pytest.mark.parametrize(
    "source, expected",
    [
        ('print(os.environ["MIST_API_TOKEN"])', "exposure"),
        ('logger.info("%s", self.token)', "exposure"),
        ('os.getenv("MIST_API_TOKEN", "dummy")', "credentials"),
        ('client.request_json("GET", "/self", json={})', "arguments"),
        ("Retry(allowed_methods=[])", "retries"),
        (
            'path = "/self"\nif other:\n    path = "/fake"\nc.request_json("GET", path)',
            "dynamic-call",
        ),
    ],
)
def test_mixed_script(source, expected, spec):
    assert expected in codes('client.request_json("GET", "/self")\n' + source, spec)


@pytest.mark.parametrize(
    "setup",
    [
        "s = requests.Session()\ns.delete",
        "requests.Session().delete",
        "from requests import Session as S\ns = S()\ns.delete",
        "from requests import delete as remove\nremove",
    ],
)
def test_direct_http_methods(setup, spec):
    source = setup + '("https://api.mist.com/api/v1/legacy", verify=False)'
    assert codes(source, spec) == {"deprecated", "write", "transport", "timeout", "tls"}


@pytest.mark.parametrize(
    "schema",
    [
        {"allOf": [{"$ref": "#/components/schemas/row"}]},
        {"type": "array", "items": {"type": "string"}},
        {"type": "object", "properties": {"results": {"type": "array"}}},
    ],
)
def test_paginate_requires_object_array(spec, schema):
    op = spec["paths"]["/api/v1/orgs/{org_id}/sites"]["get"]
    op["responses"]["200"]["content"]["application/json"]["schema"] = schema
    assert codes('client.paginate("/orgs/id/sites")', spec) == {"page-mode"}


def test_scalar_limits_and_boolean_choices(spec):
    props = spec["components"]["schemas"]["row"]["properties"]
    props["flag"] = {"const": True}
    props["count"] = {"minimum": 1}
    assert codes(
        'c.request_json("POST", "/orgs/id/sites", params={"scope": 1}, json_body={"name":"x","flag":1,"count":0})',
        spec,
    ) == {"write", "body-choice", "body-range"}


def test_polymorphic_device_arrays(spec):
    op = spec["paths"]["/api/v1/orgs/{org_id}/sites"]["get"]
    schema = op["responses"]["200"]["content"]["application/json"]["schema"]
    variants = [{"$ref": "#/components/schemas/row"}, {"type": "object"}]
    schema["items"] = {"oneOf": variants}
    assert not codes('client.paginate("/orgs/id/sites")', spec)
    variants.append({"type": "integer"})
    assert codes('client.paginate("/orgs/id/sites")', spec) == {"page-mode"}


def test_field_change_requires_review_of_both_methods_and_payload(spec):
    item = spec["paths"]["/api/v1/self"]
    item["put"] = {"requestBody": {"$ref": "#/components/requestBodies/row"}}
    source = (
        'from mist_changes import FieldChange as Edit\nEdit("/self", "name", validate)'
    )
    assert codes(source, spec) == {"write", "dynamic-body"}
    del item["get"]
    assert codes(source.replace('"name"', '"bogus"'), spec) == {
        "write",
        "method",
        "unknown-field",
        "missing-field",
    }


def test_context_managed_session(spec):
    source = 'with requests.Session() as s:\n    s.delete("https://api.mist.com/api/v1/legacy")'
    assert codes(source, spec) == {"transport", "timeout", "write", "deprecated"}
