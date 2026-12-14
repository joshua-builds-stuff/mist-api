"""Regression tests for the Git object protocol used by the secret scanner."""

from unittest.mock import call, patch

import pytest

from tools import check_secrets as scanner


def test_history_batches_binary_and_deleted_content_without_printing_values(capsys):
    dummy = b'"https://' + b"user" + b":" + b"password" + b'@api.mist.com/api/v1",'
    payload = b"old\n" + dummy
    header = b"c blob " + str(len(payload)).encode() + b"\n"
    outputs = [
        b"",  # Empty working tree
        b"commit\nroot \nt tests\na image.bin\nb empty\nc deleted file.py\n",
        b"t tree 42\na blob 4\nb blob 0\n" + header,
        b"a blob 4\n\xff\n\0\n\nb blob 0\n\n" + header + payload + b"\n",
    ]
    with patch.object(scanner, "git", side_effect=outputs) as git:
        assert scanner.main() == 1
    assert git.call_args_list == [
        call("ls-files", "-z"),
        call("rev-list", "--objects", "--all"),
        call("cat-file", "--batch-check", input_bytes=b"t\na\nb\nc\n"),
        call("cat-file", "--batch", input_bytes=b"a\nb\nc\n"),
    ]
    output = capsys.readouterr()
    assert "deleted file.py:2: Basic Auth Credentials" in output.out
    assert "password" not in output.out + output.err


def test_batch_limits_keep_large_blobs_separate(monkeypatch):
    monkeypatch.setattr(scanner, "_BATCH_BYTES", 3)
    monkeypatch.setattr(scanner, "_BATCH_OBJECTS", 2)
    outputs = [
        b"a one\nb two\nc three\nd four\n",
        b"a blob 1\nb blob 1\nc blob 1\nd blob 4\n",
        b"a blob 1\nx\nb blob 1\ny\n",
        b"c blob 1\nz\n",
        b"d blob 4\nlong\n",
    ]
    with patch.object(scanner, "git", side_effect=outputs):
        assert list(scanner.history_blobs()) == [
            ("one", b"x"),
            ("two", b"y"),
            ("three", b"z"),
            ("four", b"long"),
        ]


@pytest.mark.parametrize(
    "response",
    [
        b"oid missing\n",
        b"other blob 3\nabc\n",
        b"oid blob 3\na\n",
        b"oid blob 3\nabc",
        b"oid blob 3\nabc\nextra",
    ],
)
def test_invalid_batch_fails_closed_without_echoing_data(response):
    with patch.object(
        scanner, "git", side_effect=[b"oid file\n", b"oid blob 3\n", response]
    ):
        with pytest.raises(RuntimeError) as error:
            list(scanner.history_blobs())
    assert "abc" not in str(error.value)


@pytest.mark.parametrize("metadata", [b"oid missing\n", b"oid invalid 3\n"])
def test_invalid_object_metadata_fails_scan(metadata):
    with patch.object(scanner, "git", side_effect=[b"oid file\n", metadata]):
        with pytest.raises(RuntimeError, match="metadata"):
            list(scanner.history_blobs())
