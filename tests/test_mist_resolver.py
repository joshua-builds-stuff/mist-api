from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from mist_client import MistAPIError, MistClient  # noqa: E402
from mist_resolver import (  # noqa: E402
    find_device_id,
    find_org_id,
    find_site_id,
    find_template_id,
)
from mist_testing import FakeSession, response  # noqa: E402


def test_scoped_chain() -> None:
    session = FakeSession(
        [
            response(
                200,
                {
                    "privileges": [
                        {"scope": "site", "name": "West", "org_id": "other"},
                        {"scope": "org", "name": "West", "org_id": "org"},
                    ]
                },
            ),
            response(200, [{"name": " HQ ", "id": "site", "org_id": "org"}]),
            response(
                200,
                [
                    {"type": "switch", "name": "core", "id": "switch"},
                    {"type": "gateway", "name": "core", "id": "gw", "site_id": "site"},
                ],
            ),
            response(200, [{"name": "WiFi", "id": "template"}]),
        ]
    )
    client = MistClient("synthetic", session=session)
    org = find_org_id(client, " west ")
    assert org == "org"
    site = find_site_id(client, org, "hq")
    assert site == "site"
    assert find_device_id(client, site, "CORE", device_type="gateway") == "gw"
    assert find_template_id(client, org, "wifi") == "template"
    assert [call.url.removeprefix(client.base_url) for call in session.calls] == [
        "/self",
        "/orgs/org/sites",
        "/sites/site/devices",
        "/orgs/org/templates",
    ]
    assert session.calls[2].params == {"type": "gateway", "page": 1, "limit": 100}
    session.assert_consumed()


def test_ambiguity_across_pages_and_escaping() -> None:
    session = FakeSession(
        [
            response(200, [{"name": "Lab", "id": "1"}] + [{}] * 99),
            response(200, [{"name": " lab", "id": "2"}]),
        ]
    )
    with pytest.raises(ValueError, match="ambiguous"):
        find_site_id(MistClient("synthetic", session=session), "a/b", "LAB")
    assert session.calls[0].url.endswith("/orgs/a%2Fb/sites")
    session.assert_consumed()


@pytest.mark.parametrize(
    "row",
    [
        {"name": "HQ"},
        {"name": "HQ", "id": ".."},
        {"name": "HQ", "id": "site", "org_id": "other"},
    ],
)
def test_invalid_or_cross_scope_match_rejected(row) -> None:
    session = FakeSession([response(200, [row])])
    with pytest.raises(MistAPIError):
        find_site_id(MistClient("synthetic", session=session), "org", "HQ")


def test_missing_exact_match_and_bad_input() -> None:
    session = FakeSession([response(200, [{"name": "HQ-1", "id": "site"}])])
    client = MistClient("synthetic", session=session)
    with pytest.raises(ValueError, match="not found"):
        find_site_id(client, "org", "HQ")
    with pytest.raises(ValueError):
        find_device_id(client, "site", "ap", device_type="all")
    with pytest.raises(ValueError):
        find_site_id(client, "..", "hq")
    with pytest.raises(ValueError):
        find_template_id(client, "org", " ")
    assert len(session.calls) == 1


def test_malformed_self_response() -> None:
    client = MistClient("synthetic", session=FakeSession([response(200, {})]))
    with pytest.raises(MistAPIError):
        find_org_id(client, "HQ")
