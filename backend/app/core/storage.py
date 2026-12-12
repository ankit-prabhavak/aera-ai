"""Object storage abstraction.

Production uses an S3-compatible store (Cloudflare R2, AWS S3, MinIO). The local backend
exists for development and tests only: it writes to the container's disk, which is
ephemeral on hosts such as Render, so it is refused when ENVIRONMENT=production.
"""

import asyncio
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import Settings, get_settings


class ObjectStorage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...


class StorageError(Exception):
    pass


class S3Storage:
    """boto3 is synchronous, so calls run in a worker thread to keep the event loop free."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.object_storage_bucket
        config = Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=10, read_timeout=60)
        if settings.object_storage_use_iam_role:
            # No explicit keys: boto3 finds the pod's IAM role credentials (IRSA) on its own.
            self._client = boto3.client(
                "s3",
                endpoint_url=settings.object_storage_endpoint,
                region_name=settings.object_storage_region,
                config=config,
            )
            return
        if not (settings.object_storage_access_key and settings.object_storage_secret_key):
            raise StorageError("OBJECT_STORAGE_ACCESS_KEY and OBJECT_STORAGE_SECRET_KEY are required for s3 storage")
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.object_storage_endpoint,
            aws_access_key_id=settings.object_storage_access_key.get_secret_value(),
            aws_secret_access_key=settings.object_storage_secret_key.get_secret_value(),
            region_name=settings.object_storage_region,
            config=config,
        )

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            await asyncio.to_thread(
                self._client.put_object,
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
                ServerSideEncryption="AES256",
            )
        except ClientError as exc:
            raise StorageError("Failed to store object") from exc

    async def get(self, key: str) -> bytes:
        try:
            response = await asyncio.to_thread(self._client.get_object, Bucket=self._bucket, Key=key)
            body: bytes = await asyncio.to_thread(response["Body"].read)
            return body
        except ClientError as exc:
            raise StorageError("Failed to read object") from exc

    async def delete(self, key: str) -> None:
        try:
            await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)
        except ClientError as exc:
            raise StorageError("Failed to delete object") from exc


class LocalStorage:
    def __init__(self, root: str) -> None:
        self._root = Path(root).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root):  # defence in depth: keys are server-generated
            raise StorageError("Invalid storage key")
        return path

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)

    async def get(self, key: str) -> bytes:
        try:
            return await asyncio.to_thread(self._path(key).read_bytes)
        except FileNotFoundError as exc:
            raise StorageError("Object not found") from exc

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, missing_ok=True)


def build_storage(settings: Settings) -> ObjectStorage:
    if settings.storage_backend == "s3":
        return S3Storage(settings)
    if settings.environment == "production":
        raise StorageError("STORAGE_BACKEND=local is not allowed in production; configure S3-compatible storage")
    return LocalStorage(settings.local_storage_path)


@lru_cache
def get_storage() -> ObjectStorage:
    return build_storage(get_settings())
