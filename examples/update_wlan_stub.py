#!/usr/bin/env python3
"""Safely preview, apply, or roll back one Mist WLAN SSID change.

The script is read-only unless ``--apply`` is present.  A write additionally
requires ``--confirm-target SITE_ID/WLAN_ID``.  PUT requests are never retried
automatically, the request body contains only ``ssid``, and rollback records do
not contain the full WLAN object or any authentication material.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mist_changes import (
    MAX_ROLLBACK_RECORD_BYTES as MAX_ROLLBACK_RECORD_BYTES,
    ChangeError as WlanUpdateError,
    FieldChange,
    atomic_write_private_json as atomic_write_private_json,
    object_sha256 as object_sha256,
    read_rollback_record,
    require_confirmation,
)
from mist_client import DEFAULT_BASE_URL, MistAPIError, MistClient, api_path_segment

ROLLBACK_RECORD_VERSION = 1


def validate_ssid(ssid: str) -> str:
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode("utf-8")) <= 32:
        raise ValueError("SSID must contain between 1 and 32 UTF-8 bytes")
    if any(ord(character) < 32 or ord(character) == 127 for character in ssid):
        raise ValueError("SSID must not contain control characters")
    return ssid


def wlan_path(site_id: str, wlan_id: str) -> str:
    return f"/sites/{api_path_segment(site_id)}/wlans/{api_path_segment(wlan_id)}"


def read_wlan(client: MistClient, path: str) -> dict[str, Any]:
    payload = client.request_json("GET", path)
    if not isinstance(payload, dict):
        raise WlanUpdateError("Mist returned a non-object WLAN response")
    ssid = payload.get("ssid")
    if not isinstance(ssid, str):
        raise WlanUpdateError("Mist WLAN response did not contain a string ssid")
    return payload


def expected_confirmation(site_id: str, wlan_id: str) -> str:
    return f"{site_id}/{wlan_id}"


def require_target_confirmation(
    confirmation: str | None, site_id: str, wlan_id: str
) -> None:
    require_confirmation(confirmation, expected_confirmation(site_id, wlan_id))


def create_rollback_record(
    client: MistClient,
    site_id: str,
    wlan_id: str,
    before_ssid: str,
    applied_ssid: str,
) -> dict[str, Any]:
    return {
        "version": ROLLBACK_RECORD_VERSION,
        "base_url": client.base_url,
        "site_id": site_id,
        "wlan_id": wlan_id,
        "before_ssid": before_ssid,
        "applied_ssid": applied_ssid,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def load_rollback_record(path: Path) -> dict[str, Any]:
    required = {
        "version",
        "base_url",
        "site_id",
        "wlan_id",
        "before_ssid",
        "applied_ssid",
        "created_at",
    }
    payload = read_rollback_record(path, required)
    if payload["version"] != ROLLBACK_RECORD_VERSION:
        raise WlanUpdateError("Rollback record version is not supported")
    for key in ("base_url", "site_id", "wlan_id", "created_at"):
        if not isinstance(payload[key], str) or not payload[key]:
            raise WlanUpdateError(f"Rollback record contains an invalid {key}")
    validate_ssid(payload["before_ssid"])
    validate_ssid(payload["applied_ssid"])
    return payload


def print_change_preview(
    site_id: str, wlan_id: str, before_ssid: str, after_ssid: str
) -> None:
    _SSIDChange(site_id, wlan_id).preview(before_ssid, after_ssid)


class _SSIDChange(FieldChange):
    """Retain the WLAN CLI confirmation target and version 1 record format."""

    def __init__(self, site_id: str, wlan_id: str):
        super().__init__(wlan_path(site_id, wlan_id), "ssid", validate_ssid)
        self.site_id = site_id
        self.wlan_id = wlan_id
        self.label = "SSID"

    @property
    def target(self) -> str:
        return expected_confirmation(self.site_id, self.wlan_id)

    def _read(self, client: MistClient) -> dict[str, Any]:
        return read_wlan(client, self.path)

    def _record(self, client: MistClient, before: str, desired: str) -> dict:
        return create_rollback_record(
            client, self.site_id, self.wlan_id, before, desired
        )


def apply_ssid_change(
    client: MistClient,
    *,
    site_id: str,
    wlan_id: str,
    desired_ssid: str,
    apply: bool,
    confirmation: str | None,
    rollback_file: Path | None,
    expected_current_ssid: str | None = None,
) -> bool:
    """Preview or perform a race-checked, minimal-body WLAN update."""

    return _SSIDChange(site_id, wlan_id)._run(
        client, desired_ssid, apply, confirmation, rollback_file, expected_current_ssid
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Dry-run or apply one Mist WLAN SSID update."
    )
    parser.add_argument(
        "--site-id", default=os.environ.get("SITE_ID"), help="Mist site ID"
    )
    parser.add_argument(
        "--wlan-id", default=os.environ.get("WLAN_ID"), help="Mist WLAN ID"
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("MIST_BASE_URL"),
        help=f"Mist API base URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--allow-custom-base-url",
        action="store_true",
        help="Allow an explicitly supplied non-Mist HTTPS API host",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--new-ssid", help="Proposed WLAN SSID")
    action.add_argument(
        "--rollback", type=Path, metavar="FILE", help="Use a saved rollback record"
    )
    parser.add_argument(
        "--rollback-file",
        type=Path,
        default=Path("wlan_rollback.json"),
        help="Where a successful apply can be rolled back from",
    )
    parser.add_argument("--apply", action="store_true", help="Actually send one PUT")
    parser.add_argument(
        "--confirm-target",
        help="Required with --apply; must exactly equal SITE_ID/WLAN_ID",
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args()
    token = os.environ.get("MIST_API_TOKEN")
    if not token:
        raise SystemExit("Set MIST_API_TOKEN in your environment.")

    rollback_record: dict[str, Any] | None = None
    if args.rollback is not None:
        rollback_record = load_rollback_record(args.rollback)
        site_id = args.site_id or rollback_record["site_id"]
        wlan_id = args.wlan_id or rollback_record["wlan_id"]
        if (
            site_id != rollback_record["site_id"]
            or wlan_id != rollback_record["wlan_id"]
        ):
            raise WlanUpdateError(
                "CLI target does not match the rollback record target"
            )
        base_url = args.base_url or rollback_record["base_url"]
        desired_ssid = rollback_record["before_ssid"]
        expected_current_ssid = rollback_record["applied_ssid"]
        output_rollback_file = None
    else:
        site_id = args.site_id
        wlan_id = args.wlan_id
        base_url = args.base_url or DEFAULT_BASE_URL
        desired_ssid = args.new_ssid
        expected_current_ssid = None
        output_rollback_file = args.rollback_file

    if not site_id:
        raise SystemExit("Set SITE_ID or pass --site-id.")
    if not wlan_id:
        raise SystemExit("Set WLAN_ID or pass --wlan-id.")
    if desired_ssid is None:
        raise WlanUpdateError("No desired SSID was supplied")

    with MistClient(
        token,
        base_url=base_url,
        allow_custom_base_url=args.allow_custom_base_url,
    ) as client:
        if (
            rollback_record is not None
            and client.base_url != rollback_record["base_url"]
        ):
            raise WlanUpdateError(
                "Selected base URL does not match the rollback record"
            )
        apply_ssid_change(
            client,
            site_id=site_id,
            wlan_id=wlan_id,
            desired_ssid=desired_ssid,
            apply=args.apply,
            confirmation=args.confirm_target,
            rollback_file=output_rollback_file,
            expected_current_ssid=expected_current_ssid,
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (MistAPIError, OSError, ValueError, WlanUpdateError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
