"""Object storage: Cloudflare R2 (S3-compatible) in production, local disk for development.

Both backends expose the same operations. Browser transfers use short-lived signed URLs:
- R2: presigned PUT (Content-Length is signed, so the size is enforced) and presigned GET.
- Local: HMAC-signed `/api/transfer/...` URLs served by this app.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import time
import urllib.parse
import uuid
from pathlib import Path
from collections.abc import Iterator
from typing import Any, Protocol

from .config import Settings
from .errors import StorageError


class ObjectStorage(Protocol):
    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None: ...
    def get_bytes(self, key: str) -> bytes | None: ...
    def upload_file(self, key: str, path: Path, content_type: str | None = None) -> None: ...
    def download_file(self, key: str, path: Path) -> None: ...
    def head_size(self, key: str) -> int | None: ...
    def delete_prefix(self, prefix: str) -> int: ...
    def list_keys(self, prefix: str) -> Iterator[str]: ...
    def presign_upload(self, key: str, max_bytes: int) -> dict[str, Any]: ...
    def presign_download(self, key: str, filename: str) -> str: ...
    def local_path(self, key: str) -> Path | None: ...


def content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "replace").decode().replace('"', "")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(filename)}"


def put_json(storage: ObjectStorage, key: str, obj: Any) -> None:
    storage.put_bytes(key, json.dumps(obj).encode("utf-8"), "application/json")


def get_json(storage: ObjectStorage, key: str) -> Any | None:
    raw = storage.get_bytes(key)
    return None if raw is None else json.loads(raw)


class R2Storage:
    """Cloudflare R2 via boto3. Large files use threaded multipart transfers."""

    MULTIPART_CHUNK = 64 * 1024 * 1024

    def __init__(self, settings: Settings) -> None:
        import boto3
        from boto3.s3.transfer import TransferConfig
        from botocore.config import Config

        self._client = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint_url,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name="auto",
            config=Config(
                signature_version="s3v4",
                retries={"max_attempts": 5, "mode": "standard"},
                max_pool_connections=32,
            ),
        )
        self._bucket = settings.r2_bucket
        self._expiry = settings.url_expiry_seconds
        self._transfer = TransferConfig(
            multipart_threshold=self.MULTIPART_CHUNK,
            multipart_chunksize=self.MULTIPART_CHUNK,
            max_concurrency=8,
            use_threads=True,
        )

    @staticmethod
    def _error(exc: Exception) -> StorageError:
        return StorageError(f"R2 request failed: {exc}")

    def _is_missing(self, exc: Exception) -> bool:
        from botocore.exceptions import ClientError

        return isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") in (
            "404",
            "NoSuchKey",
            "NotFound",
        )

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        extra = {"ContentType": content_type} if content_type else {}
        try:
            self._client.put_object(Bucket=self._bucket, Key=key, Body=data, **extra)
        except (ClientError, BotoCoreError) as exc:
            raise self._error(exc) from exc

    def get_bytes(self, key: str) -> bytes | None:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return self._client.get_object(Bucket=self._bucket, Key=key)["Body"].read()
        except ClientError as exc:
            if self._is_missing(exc):
                return None
            raise self._error(exc) from exc
        except BotoCoreError as exc:
            raise self._error(exc) from exc

    def upload_file(self, key: str, path: Path, content_type: str | None = None) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        extra = {"ContentType": content_type} if content_type else None
        try:
            self._client.upload_file(str(path), self._bucket, key, ExtraArgs=extra, Config=self._transfer)
        except (ClientError, BotoCoreError) as exc:
            raise self._error(exc) from exc

    def download_file(self, key: str, path: Path) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            self._client.download_file(self._bucket, key, str(path), Config=self._transfer)
        except (ClientError, BotoCoreError) as exc:
            raise self._error(exc) from exc

    def head_size(self, key: str) -> int | None:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return int(self._client.head_object(Bucket=self._bucket, Key=key)["ContentLength"])
        except ClientError as exc:
            if self._is_missing(exc):
                return None
            raise self._error(exc) from exc
        except BotoCoreError as exc:
            raise self._error(exc) from exc

    def delete_prefix(self, prefix: str) -> int:
        from botocore.exceptions import BotoCoreError, ClientError

        removed = 0
        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                objects = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                if objects:
                    self._client.delete_objects(Bucket=self._bucket, Delete={"Objects": objects})
                    removed += len(objects)
        except (ClientError, BotoCoreError) as exc:
            raise self._error(exc) from exc
        return removed

    def list_keys(self, prefix: str) -> Iterator[str]:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    yield obj["Key"]
        except (ClientError, BotoCoreError) as exc:
            raise self._error(exc) from exc

    def presign_upload(self, key: str, max_bytes: int) -> dict[str, Any]:
        # R2 does not support presigned POST policies. Signing ContentLength makes R2 reject any
        # upload whose size differs from the declared size, which enforces the limit.
        url = self._client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self._bucket, "Key": key, "ContentLength": max_bytes},
            ExpiresIn=self._expiry,
        )
        return {"url": url, "method": "PUT"}

    def presign_download(self, key: str, filename: str) -> str:
        return self._client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self._bucket,
                "Key": key,
                "ResponseContentDisposition": content_disposition(filename),
            },
            ExpiresIn=self._expiry,
        )

    def local_path(self, key: str) -> Path | None:
        return None


class LocalStorage:
    """Development storage on disk using the same key layout as R2.

    Transfers use HMAC-signed URLs served by this app, so the browser flow matches production.
    """

    def __init__(self, settings: Settings) -> None:
        self.root = settings.local_storage_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._secret = settings.session_secret.encode()
        self._base = settings.public_base_url.rstrip("/")
        self._expiry = settings.url_expiry_seconds

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise StorageError(f"Invalid storage key: {key!r}")
        return path

    @staticmethod
    def _replace_atomically(dest: Path, write) -> None:
        # Readers never see a partially written object: write to a sibling temp file, then rename.
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.tmp")
        try:
            write(tmp)
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        self._replace_atomically(self._path(key), lambda tmp: tmp.write_bytes(data))

    def get_bytes(self, key: str) -> bytes | None:
        path = self._path(key)
        return path.read_bytes() if path.is_file() else None

    def upload_file(self, key: str, path: Path, content_type: str | None = None) -> None:
        self._replace_atomically(self._path(key), lambda tmp: shutil.copyfile(path, tmp))

    def download_file(self, key: str, path: Path) -> None:
        src = self._path(key)
        if not src.is_file():
            raise StorageError(f"Missing object: {key}")
        shutil.copyfile(src, path)

    def head_size(self, key: str) -> int | None:
        path = self._path(key)
        return path.stat().st_size if path.is_file() else None

    def delete_prefix(self, prefix: str) -> int:
        target = self._path(prefix.rstrip("/"))
        if not target.exists():
            return 0
        if target.is_dir():
            count = sum(1 for p in target.rglob("*") if p.is_file())
            shutil.rmtree(target)
        else:
            count = 1
            target.unlink()
        return count

    def _sign(self, method: str, key: str, expires: int, max_bytes: int) -> str:
        message = f"{method}\n{key}\n{expires}\n{max_bytes}".encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def verify(self, method: str, key: str, expires: int, max_bytes: int, signature: str) -> bool:
        if time.time() >= expires:
            return False
        return hmac.compare_digest(self._sign(method, key, expires, max_bytes), signature)

    def list_keys(self, prefix: str) -> Iterator[str]:
        base = self._path(prefix.rstrip("/"))
        if base.is_dir():
            for path in base.rglob("*"):
                if path.is_file():
                    yield path.relative_to(self.root).as_posix()

    def presign_upload(self, key: str, max_bytes: int) -> dict[str, Any]:
        expires = int(time.time()) + self._expiry
        sig = self._sign("PUT", key, expires, max_bytes)
        query = urllib.parse.urlencode({"expires": expires, "max": max_bytes, "sig": sig})
        return {"url": f"{self._base}/api/transfer/{key}?{query}", "method": "PUT"}

    def presign_download(self, key: str, filename: str) -> str:
        expires = int(time.time()) + self._expiry
        sig = self._sign("GET", key, expires, 0)
        query = urllib.parse.urlencode({"expires": expires, "sig": sig, "name": filename})
        return f"{self._base}/api/transfer/{key}?{query}"

    def local_path(self, key: str) -> Path | None:
        path = self._path(key)
        return path if path.is_file() else None


def make_storage(settings: Settings) -> ObjectStorage:
    if settings.storage_backend == "r2":
        return R2Storage(settings)
    return LocalStorage(settings)

