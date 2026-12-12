"""Preview, update and restore one non-sensitive scalar on a partial PUT endpoint."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote

if __package__:
    from .mist_client import MistAPIError, MistClient
else:
    from mist_client import MistAPIError, MistClient

MAX_ROLLBACK_RECORD_BYTES = 16 * 1024
Scalar = str | int | bool
logger = logging.getLogger("mist-changes")


class ChangeError(RuntimeError):
    """A safe-to-display validation, concurrency or verification failure."""


def object_sha256(value: dict[str, Any]) -> str:
    """Fingerprint the entire object without copying its fields to disk."""
    canonical = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def require_confirmation(confirmation: str | None, target: str) -> None:
    if not isinstance(target, str) or not target.strip() or confirmation != target:
        raise ChangeError(
            "Write blocked: --confirm-target must exactly equal the displayed target"
        )


def _check_destination(path: Path) -> None:
    if path.is_dir():
        raise ValueError(f"Rollback path is a directory: {path}")
    if not path.parent.is_dir():
        raise ValueError(f"Rollback directory does not exist: {path.parent}")


def _encode_record(value: dict[str, Any]) -> bytes:
    encoded = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    if len(encoded) > MAX_ROLLBACK_RECORD_BYTES:
        raise ChangeError("Rollback record exceeds the 16 KiB safety limit")
    return encoded


def atomic_write_private_json(path: Path, value: dict[str, Any]) -> None:
    """Publish a small record in one replace, with mode 0600 on POSIX."""
    _check_destination(path)
    data = _encode_record(value)
    fd, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            os.chmod(temporary_name, 0o600)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def read_rollback_record(path: Path, keys: set[str]) -> dict[str, Any]:
    """Limit reads even if the file grows. Pending records have an extra key."""
    try:
        if path.stat().st_size > MAX_ROLLBACK_RECORD_BYTES:
            raise ChangeError("Rollback record exceeds the 16 KiB safety limit")
        with path.open("rb") as stream:
            raw = stream.read(MAX_ROLLBACK_RECORD_BYTES + 1)
        if len(raw) > MAX_ROLLBACK_RECORD_BYTES:
            raise ChangeError("Rollback record exceeds the 16 KiB safety limit")
        payload = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        raise ChangeError(f"Rollback record not found: {path}") from None
    except (OSError, ValueError, RecursionError):
        raise ChangeError("Rollback record could not be read as valid JSON") from None
    if not isinstance(payload, dict) or set(payload) != keys:
        raise ChangeError("Rollback record has an unexpected schema")
    return payload


def _same(a: Scalar, b: Scalar) -> bool:
    # Python considers True and 1 equal. Mist JSON distinguishes them.
    return type(a) is type(b) and a == b


def _check_scalar(value: Any) -> None:
    if type(value) not in (str, int, bool):
        raise ChangeError("Expected a string, integer or boolean field")


class FieldChange:
    """One reversible field with a validator that raises ValueError on invalid input.

    The field must be safe to display and persist. Verify partial PUT support
    and the absence of dependent fields before selecting this operation.
    """

    def __init__(self, path: str, field: str, validate: Callable[[Any], Any]):
        if not field or not field.isidentifier():
            raise ValueError("Expected a single field name")
        if any(
            part in field.casefold()
            for part in (
                "password",
                "passphrase",
                "secret",
                "psk",
                "token",
                "key",
                "cookie",
            )
        ):
            raise ValueError("Cannot preview or persist a potentially sensitive field")
        if (
            not path.startswith("/")
            or not path.isprintable()
            or any(c in path for c in "\\?#")
            or any(unquote(p) in ("", ".", "..") for p in path.split("/")[1:])
        ):
            raise ValueError("Expected an unambiguous, origin-relative API path")
        self.path = path
        self.field = field
        self.validate = validate
        self.label = field

    @property
    def target(self) -> str:
        return self.path

    def _read(self, client: MistClient) -> dict[str, Any]:
        data = client.request_json("GET", self.path)
        if not isinstance(data, dict) or self.field not in data:
            raise ChangeError("Response is missing the selected field")
        _check_scalar(data[self.field])
        return data

    def preview(self, before: Scalar, desired: Scalar) -> None:
        """Show only the selected non-sensitive field."""
        print(f"Target: {self.target}")
        print(f"Current {self.label}:  {json.dumps(before, ensure_ascii=False)}")
        print(f"Proposed {self.label}: {json.dumps(desired, ensure_ascii=False)}")
        print(f'PUT body: {{"{self.field}": <proposed {self.label}>}}')

    def _record(self, client: MistClient, before: Scalar, desired: Scalar) -> dict:
        return {
            "version": 1,
            "base_url": client.base_url,
            "path": self.path,
            "field": self.field,
            "before": before,
            "applied": desired,
        }

    def rollback(
        self,
        client: MistClient,
        rollback_file: Path,
        *,
        apply: bool = False,
        confirmation: str | None = None,
    ) -> bool:
        """Restore only the recorded value on the same origin, path and field."""
        record = read_rollback_record(
            rollback_file, {"version", "base_url", "path", "field", "before", "applied"}
        )
        if (
            not _same(record["version"], 1)
            or record["base_url"] != client.base_url
            or record["path"] != self.path
            or record["field"] != self.field
        ):
            raise ChangeError("Rollback record version or target does not match")
        _check_scalar(record["applied"])
        self.validate(record["applied"])
        return self._run(
            client, record["before"], apply, confirmation, None, record["applied"]
        )

    def run(
        self,
        client: MistClient,
        desired: Scalar,
        *,
        apply: bool = False,
        confirmation: str | None = None,
        rollback_file: Path | None = None,
    ) -> bool:
        """Preview by default. Return True only after a verified update."""
        if apply and rollback_file is None:
            raise ChangeError("Write blocked: supply a rollback file")
        return self._run(client, desired, apply, confirmation, rollback_file, None)

    def _run(
        self,
        client: MistClient,
        desired: Scalar,
        apply: bool,
        confirmation: str | None,
        rollback_file: Path | None,
        expected_current: Scalar | None,
    ) -> bool:
        _check_scalar(desired)
        self.validate(desired)
        initial = self._read(client)
        before = initial[self.field]
        if expected_current is not None and not _same(before, expected_current):
            raise ChangeError(
                f"Rollback blocked: current {self.label} no longer matches the state recorded after apply"
            )
        if apply:
            try:
                self.validate(before)
            except ValueError:
                raise ChangeError(
                    f"Write blocked: current {self.label} cannot be restored by rollback"
                ) from None
        fingerprint = object_sha256(initial)
        self.preview(before, desired)
        if _same(before, desired):
            print("No change is needed.")
            return False
        if apply is not True:
            print(
                "Dry run complete; no changes applied. Add --apply and exact target confirmation to write."
            )
            return False

        require_confirmation(confirmation, self.target)
        if getattr(client, "retry_unsafe_methods", False):
            raise ChangeError("Write blocked: disable automatic write retries")
        record = None
        if rollback_file is not None:
            _check_destination(rollback_file)
            record = self._record(client, before, desired)
            # Both possible recovery records must fit before sending the PUT.
            _encode_record({**record, "outcome": "indeterminate"})
        if object_sha256(self._read(client)) != fingerprint:
            raise ChangeError(
                "Write blocked: object changed after the initial read; start over"
            )

        self._put_and_verify(client, desired, rollback_file, record)
        print("Update verified.")
        return True

    def _put_and_verify(
        self,
        client: MistClient,
        desired: Scalar,
        rollback_file: Path | None,
        record: dict | None,
    ) -> None:
        write_error = None
        try:
            client.request_json("PUT", self.path, json_body={self.field: desired})
        except MistAPIError as exc:
            if not exc.outcome_indeterminate:
                raise
            write_error = exc

        try:
            verified = self._read(client)
        except (MistAPIError, ChangeError) as exc:
            if write_error is not None:
                note = "inspect the live object before attempting another write"
                if rollback_file is not None and record is not None:
                    pending = rollback_file.with_name(
                        f"{rollback_file.name}.pending.json"
                    )
                    try:
                        atomic_write_private_json(
                            pending, {**record, "outcome": "indeterminate"}
                        )
                    except (OSError, ValueError) as save_exc:
                        raise ChangeError(
                            "Write outcome is unknown and pending recovery could not be saved; "
                            "use the preview and inspect the live object"
                        ) from save_exc
                    note += f"; pending recovery saved to {pending}"
                raise ChangeError(f"Write outcome is unknown; {note}") from None
            # The write succeeded but read-back failed. Retain undo data.
            if rollback_file is not None and record is not None:
                self._publish(rollback_file, record)
            raise ChangeError(
                f"{self.label} was updated but verification could not be completed; "
                f"the previous {self.label} is shown in the preview above"
            ) from exc

        if not _same(verified[self.field], desired):
            if write_error is not None:
                raise write_error
            raise ChangeError(
                f"Verification failed: {self.label} does not match the requested value"
            )
        if rollback_file is not None and record is not None:
            self._publish(rollback_file, record)

    def _publish(self, path: Path, record: dict) -> None:
        try:
            atomic_write_private_json(path, record)
        except (OSError, ValueError) as exc:
            raise ChangeError(
                f"{self.label} was updated but the rollback record could not be saved; "
                f"the previous {self.label} is shown in the preview above"
            ) from exc
        logger.info("Saved minimal rollback record to %s", path)
