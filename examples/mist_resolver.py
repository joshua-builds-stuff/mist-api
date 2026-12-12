"""Read-only Mist name lookups. Never select the first of multiple matches."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

if __package__:
    from .mist_client import MistAPIError, MistClient, api_path_segment
else:
    from mist_client import MistAPIError, MistClient, api_path_segment


def _valid_id(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and value not in {".", ".."}
    )


def _scope_id(value: str) -> str:
    if not _valid_id(value):
        raise ValueError("Invalid scope id")
    return api_path_segment(value)


def _unique_id(
    rows: Iterable[Mapping[str, Any]],
    name: str,
    kind: str,
    *,
    id_key: str = "id",
    scope: Mapping[str, str] | None = None,
) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{kind} name is required")
    target = name.strip().casefold()
    match = None
    for row in rows:
        candidate = row.get("name")
        if not isinstance(candidate, str) or candidate.strip().casefold() != target:
            continue
        if scope and any(row.get(k, v) != v for k, v in scope.items()):
            raise MistAPIError(f"Matched {kind} outside the requested scope")
        if match is not None:
            raise ValueError(f"{kind} name is ambiguous")
        match = row.get(id_key)
        if not _valid_id(match):
            raise MistAPIError(f"Matched {kind} did not contain a valid id")
    if match is None:
        raise ValueError(f"{kind} not found")
    return match


def find_org_id(client: MistClient, org_name: str) -> str:
    """Search direct organization privileges only, excluding sites and MSPs."""
    account = client.request_json("GET", "/self")
    privileges = account.get("privileges") if isinstance(account, dict) else None
    if not isinstance(privileges, list) or not all(
        isinstance(row, dict) for row in privileges
    ):
        raise MistAPIError("Expected a list of account privileges")
    return _unique_id(
        (row for row in privileges if row.get("scope") == "org"),
        org_name,
        "Organization",
        id_key="org_id",
    )


def find_site_id(client: MistClient, org_id: str, site_name: str) -> str:
    """Find one site within an organization."""
    return _unique_id(
        client.paginate(f"/orgs/{_scope_id(org_id)}/sites"),
        site_name,
        "Site",
        scope={"org_id": org_id},
    )


def find_device_id(
    client: MistClient, site_id: str, device_name: str, *, device_type: str
) -> str:
    """Find one configured device of the selected type within a site."""
    if device_type not in ("ap", "switch", "gateway"):
        raise ValueError("Select ap, switch or gateway")
    devices = client.paginate(
        f"/sites/{_scope_id(site_id)}/devices", params={"type": device_type}
    )
    return _unique_id(
        (row for row in devices if row.get("type") == device_type),
        device_name,
        "Device",
        scope={"site_id": site_id},
    )


def find_template_id(client: MistClient, org_id: str, template_name: str) -> str:
    """Find one WLAN template within an organization."""
    return _unique_id(
        client.paginate(f"/orgs/{_scope_id(org_id)}/templates"),
        template_name,
        "WLAN template",
        scope={"org_id": org_id},
    )
