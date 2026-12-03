"""Storage backends for raw documents and extracted text."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, BinaryIO, Protocol, runtime_checkable

import boto3


@runtime_checkable
class Storage(Protocol):
    """Minimal object-storage interface used by crawler and processing."""

    def put(
        self,
        key: str,
        data: bytes | Path | BinaryIO,
        *,
        metadata: Mapping[str, str] | None = None,
        content_type: str | None = None,
    ) -> str:
        """Store ``data`` under ``key``. Returns the key."""

    def get(self, key: str) -> bytes:
        """Return object bytes for ``key``."""

    def get_to_path(self, key: str, dest: Path) -> Path:
        """Download ``key`` to ``dest`` and return ``dest``."""

    def exists(self, key: str) -> bool:
        """Return True if ``key`` exists."""

    def delete(self, key: str) -> None:
        """Delete ``key`` if present (no error if missing)."""

    def presigned_url(self, key: str, *, expires_in: int = 3600) -> str:
        """Return a URL suitable for downloading ``key``."""


def raw_object_key(sha256: str, ext: str) -> str:
    """Canonical S3/local key for a raw document blob."""
    cleaned = ext.lstrip(".")
    return f"raw/{sha256[:2]}/{sha256}.{cleaned}"


def text_object_key(sha256: str) -> str:
    """Canonical key for extracted text JSON."""
    return f"text/{sha256}.json"


def _read_payload(data: bytes | Path | BinaryIO) -> bytes:
    if isinstance(data, bytes):
        return data
    if isinstance(data, Path):
        return data.read_bytes()
    return data.read()


class LocalStorage:
    """Filesystem-backed storage under a root directory."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path_for(self, key: str) -> Path:
        # Reject path traversal
        cleaned = key.lstrip("/")
        path = (self.root / cleaned).resolve()
        if not str(path).startswith(str(self.root.resolve())):
            raise ValueError(f"invalid storage key: {key}")
        return path

    def put(
        self,
        key: str,
        data: bytes | Path | BinaryIO,
        *,
        metadata: Mapping[str, str] | None = None,
        content_type: str | None = None,
    ) -> str:
        path = self._path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = _read_payload(data)
        path.write_bytes(payload)
        if metadata:
            meta_path = path.with_suffix(path.suffix + ".meta")
            lines = [f"{k}={v}" for k, v in metadata.items()]
            if content_type:
                lines.append(f"content_type={content_type}")
            meta_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        elif content_type:
            meta_path = path.with_suffix(path.suffix + ".meta")
            meta_path.write_text(f"content_type={content_type}\n", encoding="utf-8")
        return key

    def get(self, key: str) -> bytes:
        return self._path_for(key).read_bytes()

    def get_to_path(self, key: str, dest: Path) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.get(key))
        return dest

    def exists(self, key: str) -> bool:
        return self._path_for(key).is_file()

    def delete(self, key: str) -> None:
        path = self._path_for(key)
        if path.is_file():
            path.unlink()
        meta = path.with_suffix(path.suffix + ".meta")
        if meta.is_file():
            meta.unlink()

    def presigned_url(self, key: str, *, expires_in: int = 3600) -> str:
        del expires_in  # unused for local
        path = self._path_for(key)
        return path.resolve().as_uri()


class S3Storage:
    """S3-compatible object storage via boto3."""

    def __init__(
        self,
        *,
        bucket: str,
        region: str = "ap-south-1",
        endpoint_url: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
    ) -> None:
        self.bucket = bucket
        self._client: Any = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
        )

    def put(
        self,
        key: str,
        data: bytes | Path | BinaryIO,
        *,
        metadata: Mapping[str, str] | None = None,
        content_type: str | None = None,
    ) -> str:
        payload = _read_payload(data)
        extra: dict[str, object] = {}
        if metadata:
            # S3 metadata values must be ASCII strings
            extra["Metadata"] = {k: str(v) for k, v in metadata.items()}
        if content_type:
            extra["ContentType"] = content_type
        self._client.put_object(Bucket=self.bucket, Key=key, Body=payload, **extra)
        return key

    def get(self, key: str) -> bytes:
        resp = self._client.get_object(Bucket=self.bucket, Key=key)
        body = resp["Body"].read()
        assert isinstance(body, bytes)
        return body

    def get_to_path(self, key: str, dest: Path) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.get(key))
        return dest

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def presigned_url(self, key: str, *, expires_in: int = 3600) -> str:
        url: str = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )
        return url
