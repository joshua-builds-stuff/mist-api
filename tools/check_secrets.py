#!/usr/bin/env python3
"""Scan tracked files and reachable Git history without printing secret values.

Requires development dependencies. Verification is disabled: discovered values
are never sent to a provider. Only one exact, reviewed invalid-URL fixture is
excluded, including historical copies; entire test files are never allowlisted.
"""

from __future__ import annotations

import io
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

from detect_secrets.core.scan import scan_file
from detect_secrets.settings import default_settings


_BATCH_BYTES = 8 * 1024 * 1024
_BATCH_OBJECTS = 1024


def git(*args: str, input_bytes: bytes | None = None) -> bytes:
    return subprocess.check_output(  # noqa: S603
        ["git", *args], input=input_bytes, timeout=60
    )


def _read_blobs(batch: list[tuple[bytes, str, int]]) -> Iterator[tuple[str, bytes]]:
    request = b"".join(oid + b"\n" for oid, _, _ in batch)
    stream = io.BytesIO(git("cat-file", "--batch", input_bytes=request))
    for oid, name, size in batch:
        # Verify the header against --batch-check before consuming arbitrary
        # binary data. Git adds a single LF after each size-delimited payload.
        expected = oid + b" blob " + str(size).encode() + b"\n"
        if stream.readline() != expected:
            raise RuntimeError("Unexpected Git blob header")
        content = stream.read(size)
        if len(content) != size or stream.read(1) != b"\n":
            raise RuntimeError("Incomplete Git blob response")
        yield name, content
    if stream.read(1):
        raise RuntimeError("Unexpected trailing Git data")


def history_blobs() -> Iterator[tuple[str, bytes]]:
    """Read reachable blobs in bounded batches, keeping oversized blobs separate."""
    objects = []
    for entry in git("rev-list", "--objects", "--all").split(b"\n"):
        oid, _, name = entry.partition(b" ")
        if name:
            objects.append((oid, name.decode()))
    if not objects:
        return

    request = b"".join(oid + b"\n" for oid, _ in objects)
    headers = git("cat-file", "--batch-check", input_bytes=request).splitlines()
    batch: list[tuple[bytes, str, int]] = []
    total = 0
    for (oid, name), header in zip(objects, headers, strict=True):
        fields = header.split()
        if (
            len(fields) != 3
            or fields[0] != oid
            or fields[1] not in (b"blob", b"tree", b"tag", b"commit")
            or not fields[2].isdigit()
        ):
            raise RuntimeError("Missing or malformed Git object metadata")
        if fields[1] != b"blob":
            continue
        size = int(fields[2])
        if batch and (total + size > _BATCH_BYTES or len(batch) >= _BATCH_OBJECTS):
            yield from _read_blobs(batch)
            batch.clear()
            total = 0
        batch.append((oid, name, size))
        total += size
    if batch:
        yield from _read_blobs(batch)


def known_fixture(path: str, line: str, detector: str) -> bool:
    dummy = '"https://' + "user" + ":" + "password" + '@api.mist.com/api/v1",'
    return (
        path == "tests/test_examples.py"
        and detector == "Basic Auth Credentials"
        and line.strip() == dummy
    )


def scan_content(path: str, content: bytes, scratch: Path) -> list[str]:
    try:
        lines = content.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return []
    scratch.write_bytes(content)
    return [
        f"{path}:{secret.line_number}: {secret.type}"
        for secret in scan_file(str(scratch))
        if not known_fixture(path, lines[secret.line_number - 1], secret.type)
    ]


def main() -> int:
    findings: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="mist-secret-scan-") as directory:
        scratch = Path(directory) / "source.txt"
        with default_settings() as settings:
            settings.disable_filters(
                "detect_secrets.filters.common.is_ignored_due_to_verification"
            )
            for name in git("ls-files", "-z").decode().split("\0"):
                if name and Path(name).is_file():
                    findings.update(
                        scan_content(name, Path(name).read_bytes(), scratch)
                    )
            for name, content in history_blobs():
                findings.update(scan_content(name, content, scratch))
    if findings:
        print("Potential secrets found (values omitted):")
        print("\n".join(sorted(findings)))
        return 1
    print("Tracked files and reachable Git history: no unexpected secret candidates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
