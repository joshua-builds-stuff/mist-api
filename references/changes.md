# Preview, apply and restore a field

Copy [mist_changes.py](../examples/mist_changes.py) and [mist_client.py](../examples/mist_client.py) beside a generated Python tool. Use `FieldChange` when the same object supports GET and a partial PUT, and one non-sensitive top-level string, integer or boolean can be restored independently. Check this against the operation and vendor guidance first. For an inherited setting, a list replacement, an asynchronous operation or a change involving multiple enable flags, use a purpose-built plan from the [cookbook](cookbook.md).

The preview displays the selected field's values. The rollback file stores them in plaintext. Choose a fixed, reviewed field and a path without secrets. The helper rejects several common credential names but cannot detect all sensitive data. Keep records outside the source tree in a private directory. Use a unique path per target and change.

## Example using a site WLAN

The caller supplies a configured `MistClient`, resolved IDs and user options. The validator must raise `ValueError` for any invalid value, including a previous value that cannot be restored. The helper ignores its return value.

```python
from pathlib import Path
from mist_changes import FieldChange
from mist_client import api_path_segment


def check_ssid(value):
    if not isinstance(value, str) or not 1 <= len(value.encode("utf-8")) <= 32:
        raise ValueError("Expected 1–32 UTF-8 bytes")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Control character in SSID")


def rename(
    client,
    site_id,
    wlan_id,
    record: Path,
    new_ssid=None,
    *,
    apply=False,
    confirmation=None,
    undo=False,
):
    path = f"/sites/{api_path_segment(site_id)}/wlans/{api_path_segment(wlan_id)}"
    change = FieldChange(path, "ssid", check_ssid)
    if undo:
        return change.rollback(client, record, apply=apply, confirmation=confirmation)
    return change.run(
        client, new_ssid, rollback_file=record, apply=apply, confirmation=confirmation
    )
```

1. Preview with `rename(client, site_id, wlan_id, record, "Guest")`. This reads live state. No PUT or file write occurs.
2. Review the change, including its impact on clients. For an authorized live change, pass `apply=True` and the exact displayed relative path as `confirmation` from a fresh operator decision. Never synthesize confirmation from the IDs.
3. Preview reversal with `rename(client, site_id, wlan_id, record, undo=True)`. Applying a reversal requires fresh confirmation too. The live value must still equal the recorded applied value. The client origin, path and field must match. Rollback leaves the input record intact.

The [WLAN CLI](../examples/update_wlan_stub.py) adapts the same write logic for its existing `SITE_ID/WLAN_ID` confirmation and version 1 WLAN record. Keep the two record formats separate.

## Handling results

A verified change returns `True`. A dry run or an already matching value returns `False`. Handle `ChangeError`, `MistAPIError`, `ValueError` and `OSError` as failures. A failure after PUT can still mean the tenant changed.

The helper checks the complete object again before one PUT. This narrows the race window but cannot prevent changes between GET and PUT. Leave write retries off, including in any injected transport. A rejected write or a mismatched read-back leaves the previous rollback file in place. A matching read-back saves a minimal record, even after a timeout. A successful PUT followed by a failed verification read also saves the record and raises an error.

When both the write outcome and verification are uncertain, inspect live state before proceeding. A forward change saves a separate `<record>.pending.json` for reconciliation. Rollback rejects pending files. During reversal the original record already contains both values. See [recovery guidance](safety-and-troubleshooting.md).
