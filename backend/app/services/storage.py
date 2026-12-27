"""Uploaded files: a working copy on disk, and the lasting copy in an S3-compatible bucket when one is configured.

With READVIBE_S3_* set, a file counts as saved only once the bucket has it, and `fetch` brings it back after a host has wiped its disk.
Without a bucket the disk copy is the only one. Paths are "owner/folder/name" and serve as the bucket keys unchanged.
"""
from __future__ import annotations

import logging
import re
import shutil
import uuid
from functools import lru_cache
from pathlib import Path

from starlette.concurrency import run_in_threadpool

from ..config import get_settings


log = logging.getLogger("readvibe.storage")


class StorageError(Exception):
    """The bucket could not be reached or refused. The message is safe to show."""


class Missing(FileNotFoundError):
    """The file is in neither place, e.g. it was uploaded before a bucket was set up and the disk has been wiped since."""


def remote() -> bool:
    s = get_settings()
    return all((s.s3_endpoint_url, s.s3_bucket, s.s3_access_key_id, s.s3_secret_access_key))


@lru_cache(maxsize=1)
def _s3():
    import boto3  # only loaded when a bucket is used: it is large
    from boto3.s3.transfer import TransferConfig
    from botocore.config import Config

    s = get_settings()
    client = boto3.client(
        "s3", endpoint_url=s.s3_endpoint_url, region_name=s.s3_region, aws_access_key_id=s.s3_access_key_id, aws_secret_access_key=s.s3_secret_access_key,
        # Supabase and R2 need path-style URLs and do not all accept the checksum headers newer SDKs add by default
        config=Config(s3={"addressing_style": "path"}, request_checksum_calculation="when_required", response_checksum_validation="when_required",
                      connect_timeout=10, read_timeout=60, retries={"max_attempts": 4, "mode": "standard"}),
    )
    return client, TransferConfig(multipart_threshold=16 * 1024 * 1024, multipart_chunksize=8 * 1024 * 1024, max_concurrency=2)


def _put(path: Path, key: str) -> None:
    """Copy a saved file to the bucket. A file the bucket did not take is removed here too: it must not look saved and then vanish."""
    if not remote():
        return
    try:
        client, transfer = _s3()
        client.upload_file(str(path), get_settings().s3_bucket, key, Config=transfer)
    except Exception as exc:  # noqa: BLE001 - boto raises many unrelated types
        path.unlink(missing_ok=True)
        log.error("could not store %s: %s", key, exc)
        if "EntityTooLarge" in str(exc) or "exceeded the maximum allowed size" in str(exc):
            raise StorageError("This file is larger than the server’s file storage accepts. Try a smaller file.") from exc
        raise StorageError("The file couldn’t be stored just now. Please try again in a minute.") from exc


def fetch(relative: str) -> Path:
    """The file on disk, brought back from the bucket first if needed. Raises Missing when it is in neither."""
    path = resolve(relative)
    if path.exists():
        return path
    if not remote():
        raise Missing(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.part")  # two requests may fetch the same file at once
    try:
        client, transfer = _s3()
        client.download_file(get_settings().s3_bucket, relative, str(partial), Config=transfer)
        partial.replace(path)
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            raise Missing(relative) from exc
        log.error("could not fetch %s: %s", relative, exc)
        raise StorageError("The file couldn’t be loaded just now. Please try again in a minute.") from exc
    finally:
        partial.unlink(missing_ok=True)
    return path


def _root() -> Path:
    return get_settings().storage_dir


def safe_name(filename: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "file"
    return name[-120:]


def save(owner_id: str, folder: str, filename: str, data: bytes) -> str:
    directory = _root() / owner_id / folder
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / safe_name(filename)
    path.write_bytes(data)
    key = path.relative_to(_root()).as_posix()
    _put(path, key)
    return key


class TooLarge(Exception):
    pass


CHUNK_BYTES = 4 * 1024 * 1024


async def save_stream(owner_id: str, folder: str, filename: str, upload, max_bytes: int) -> tuple[str, int]:
    """Stream an UploadFile to disk in chunks (never holds the whole file in memory).

    Raises TooLarge (and removes the partial file) once `max_bytes` is exceeded.
    Returns (relative path, size in bytes).
    """
    directory = _root() / owner_id / folder
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / safe_name(filename)
    partial = path.with_name(path.name + ".part")
    size = 0
    try:
        with partial.open("wb") as fh:
            while chunk := await upload.read(CHUNK_BYTES):
                size += len(chunk)
                if size > max_bytes:
                    raise TooLarge
                fh.write(chunk)
        await _retrying(lambda: partial.replace(path))
    except BaseException:
        try:
            await _retrying(lambda: partial.unlink(missing_ok=True))
        except OSError:
            pass  # never mask the original error; a stale .part file is harmless
        raise
    key = path.relative_to(_root()).as_posix()
    await run_in_threadpool(_put, path, key)
    return key, size


async def _retrying(fn, attempts: int = 12):
    """Windows antivirus/indexers briefly lock freshly written large files; retry with backoff."""
    import asyncio

    for i in range(attempts):
        try:
            return fn()
        except PermissionError:
            if i == attempts - 1:
                raise
            await asyncio.sleep(min(2.0, 0.1 * 2**i))


def resolve(relative: str) -> Path:
    path = (_root() / relative).resolve()
    if _root().resolve() not in path.parents:
        raise ValueError("Invalid storage path")
    return path


def delete(relative: str | None) -> None:
    if not relative:
        return
    try:
        resolve(relative).unlink(missing_ok=True)
    except ValueError:
        return
    except OSError:
        pass
    if remote():
        try:
            _s3()[0].delete_object(Bucket=get_settings().s3_bucket, Key=relative)
        except Exception as exc:  # noqa: BLE001 - a leftover file must not block deleting its record
            log.error("could not delete %s: %s", relative, exc)


def delete_owner(owner_id: str) -> None:
    """Everything an account ever stored (deleting the account)."""
    if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", owner_id):
        raise ValueError("Invalid owner id")
    shutil.rmtree(_root() / owner_id, ignore_errors=True)
    if not remote():
        return
    try:
        client, bucket = _s3()[0], get_settings().s3_bucket
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{owner_id}/"):
            for item in page.get("Contents", []):
                client.delete_object(Bucket=bucket, Key=item["Key"])
    except Exception as exc:  # noqa: BLE001
        log.error("could not delete the files of %s: %s", owner_id, exc)
        raise StorageError("Your files couldn’t be deleted just now, so your account was kept. Please try again in a minute.") from exc
