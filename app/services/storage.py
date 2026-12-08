"""Blob storage for (already encrypted) evidence files."""

import asyncio
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import settings

_KEY_RE = re.compile(r"^[0-9a-f]{32}$")  # opaque ids only: blocks path traversal by construction


class StorageError(Exception):
    pass


class EvidenceStorage(Protocol):
    async def put(self, key: str, data: bytes) -> None: ...

    async def get(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...


def _check_key(key: str) -> None:
    if not _KEY_RE.match(key):
        raise StorageError("Invalid storage key")


class LocalStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        _check_key(key)
        return self.root / key[:2] / key

    def _put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)  # atomic
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def put(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._put, key, data)

    async def get(self, key: str) -> bytes:
        try:
            return await asyncio.to_thread(self._path(key).read_bytes)
        except FileNotFoundError:
            raise StorageError("Stored object not found") from None

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)


class S3Storage:
    def __init__(self, bucket: str, prefix: str, endpoint_url: str | None) -> None:
        import boto3

        self.bucket = bucket
        self.prefix = prefix
        self.client = boto3.client("s3", endpoint_url=endpoint_url)

    def _k(self, key: str) -> str:
        _check_key(key)
        return f"{self.prefix}{key}"

    async def put(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket,
            Key=self._k(key),
            Body=data,
            ServerSideEncryption="AES256",
        )

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            try:
                return self.client.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()
            except self.client.exceptions.NoSuchKey:
                raise StorageError("Stored object not found") from None

        return await asyncio.to_thread(_get)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=self._k(key))


@lru_cache
def get_storage() -> EvidenceStorage:
    if settings.EVIDENCE_STORAGE_BACKEND == "s3":
        return S3Storage(
            settings.EVIDENCE_S3_BUCKET,
            settings.EVIDENCE_S3_PREFIX,
            settings.EVIDENCE_S3_ENDPOINT_URL,
        )
    return LocalStorage(settings.EVIDENCE_LOCAL_DIR)
