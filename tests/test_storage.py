"""Tests for LocalStorage and hashing helpers."""

from __future__ import annotations

from pathlib import Path

from govdocs.core.hashing import sha256_bytes, sha256_file
from govdocs.core.storage import LocalStorage, raw_object_key, text_object_key


def test_sha256_bytes_and_file(tmp_path: Path) -> None:
    data = b"hello-govdocs"
    expected = sha256_bytes(data)
    path = tmp_path / "blob.bin"
    path.write_bytes(data)
    assert sha256_file(path) == expected


def test_raw_and_text_keys() -> None:
    sha = "abcdef0123456789" + "0" * 48
    assert raw_object_key(sha, "pdf") == f"raw/ab/{sha}.pdf"
    assert text_object_key(sha) == f"text/{sha}.json"


def test_local_storage_roundtrip(tmp_path: Path) -> None:
    store = LocalStorage(root=tmp_path / "storage")
    key = raw_object_key("aa" + "b" * 62, "pdf")
    payload = b"%PDF-1.4 fake"
    store.put(
        key,
        payload,
        metadata={"source_url": "https://ex.gov/a.pdf", "site": "example"},
        content_type="application/pdf",
    )
    assert store.exists(key)
    assert store.get(key) == payload

    dest = tmp_path / "out.pdf"
    store.get_to_path(key, dest)
    assert dest.read_bytes() == payload

    url = store.presigned_url(key)
    assert url.startswith("file://")

    store.delete(key)
    assert not store.exists(key)


def test_local_storage_rejects_traversal(tmp_path: Path) -> None:
    store = LocalStorage(root=tmp_path / "storage")
    try:
        store.put("../escape.txt", b"nope")
        raised = False
    except ValueError:
        raised = True
    assert raised
