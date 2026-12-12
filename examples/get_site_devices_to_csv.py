#!/usr/bin/env python3
"""Export Mist site device statistics to an injection-safe CSV (Python 3.10+).

The export defaults to APs, matching the endpoint's normal use.  Select a
different supported device type with ``--device-type``.  Output is written to a
temporary file and atomically moved into place only after the export succeeds.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Iterable, Mapping
from typing import Any

from mist_client import DEFAULT_BASE_URL, MistAPIError, MistClient, api_path_segment

from mist_export import FORMULA_PREFIXES as FORMULA_PREFIXES, safe_csv_cell
from mist_export import atomic_write_csv as _write_csv
from mist_resolver import find_site_id as find_site_id

logger = logging.getLogger("mist-devices-export")
FIELDNAMES = ["name", "hostname", "serial", "model", "type", "status", "site_id"]


def device_csv_row(device: Mapping[str, Any], site_id: str) -> dict[str, str]:
    values = {
        "name": device.get("name"),
        "hostname": device.get("hostname") or device.get("name"),
        "serial": device.get("serial"),
        "model": device.get("model"),
        "type": device.get("type"),
        "status": device.get("status"),
        "site_id": site_id,
    }
    return {key: safe_csv_cell(value) for key, value in values.items()}


def atomic_write_csv(
    output: str | os.PathLike[str],
    devices: Iterable[Mapping[str, Any]],
    site_id: str,
) -> int:
    """Write CSV completely, fsync it, then atomically replace the destination."""

    rows = (device_csv_row(device, site_id) for device in devices)
    return _write_csv(output, rows, fieldnames=FIELDNAMES)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export Mist site device stats to CSV."
    )
    parser.add_argument(
        "--org-id", default=os.environ.get("ORG_ID"), help="Mist org ID"
    )
    parser.add_argument(
        "--site-name",
        default=os.environ.get("TARGET_SITE_NAME"),
        help="Target site name (must be unique ignoring case)",
    )
    parser.add_argument(
        "--device-type",
        choices=("ap", "switch", "gateway"),
        default="ap",
        help="Device type to export (default: ap)",
    )
    parser.add_argument(
        "--output",
        default=os.environ.get("OUTPUT_CSV", "mist_site_devices.csv"),
        help="Output CSV path",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("MIST_BASE_URL", DEFAULT_BASE_URL),
        help="Mist API base URL",
    )
    parser.add_argument(
        "--allow-custom-base-url",
        action="store_true",
        help="Allow an explicitly supplied non-Mist HTTPS API host",
    )
    parser.add_argument(
        "--page-size", type=int, default=100, help="Results per API page"
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args()

    token = os.environ.get("MIST_API_TOKEN")
    if not token:
        raise SystemExit("Set MIST_API_TOKEN in your environment.")
    if not args.org_id:
        raise SystemExit("Set ORG_ID or pass --org-id.")
    if not args.site_name:
        raise SystemExit("Set TARGET_SITE_NAME or pass --site-name.")

    with MistClient(
        token,
        base_url=args.base_url,
        allow_custom_base_url=args.allow_custom_base_url,
    ) as client:
        site_id = find_site_id(client, args.org_id, args.site_name)
        devices = client.paginate(
            f"/sites/{api_path_segment(site_id)}/stats/devices",
            params={"type": args.device_type},
            page_size=args.page_size,
        )
        count = atomic_write_csv(args.output, devices, site_id)

    logger.info("Wrote %s device rows to %s", count, args.output)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (MistAPIError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
