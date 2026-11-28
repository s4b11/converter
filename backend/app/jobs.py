"""Job model persisted in object storage (R2 or local disk).

Key layout:
    uploads/{job}/{file}.{ext}     original upload
    outputs/{job}/{file}.{ext}     converted result
    jobs/{job}/manifest.json       job header and file declarations (written by the API)
    jobs/{job}/items/{file}.json   per-file status (written by workers)

Storage is the source of truth, so no database is needed and any container can serve any request.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from .errors import ERR_NOT_FOUND, ConversionError
from .formats import MIME_TYPES, canonical
from .storage import ObjectStorage, get_json, put_json

STATUS_UPLOADING = "uploading"
STATUS_QUEUED = "queued"
STATUS_PROCESSING = "processing"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_LOST = "failed"  # a processing item that went stale is reported as failed


def new_id() -> str:
    return uuid.uuid4().hex


def manifest_key(job_id: str) -> str:
    return f"jobs/{job_id}/manifest.json"


def item_key(job_id: str, file_id: str) -> str:
    return f"jobs/{job_id}/items/{file_id}.json"


def upload_key(job_id: str, file_id: str, ext: str) -> str:
    return f"uploads/{job_id}/{file_id}.{ext}"


def output_key(job_id: str, file_id: str, ext: str) -> str:
    return f"outputs/{job_id}/{file_id}.{ext}"


def output_mime(target: str) -> str:
    return MIME_TYPES.get(canonical(target), "application/octet-stream")


def load_manifest(storage: ObjectStorage, job_id: str) -> dict[str, Any]:
    manifest = get_json(storage, manifest_key(job_id))
    if manifest is None:
        raise ConversionError(ERR_NOT_FOUND, "Job not found or expired.", status=404)
    return manifest


def save_manifest(storage: ObjectStorage, manifest: dict[str, Any]) -> None:
    put_json(storage, manifest_key(manifest["job_id"]), manifest)


def find_file(manifest: dict[str, Any], file_id: str) -> dict[str, Any]:
    for item in manifest["files"]:
        if item["id"] == file_id:
            return item
    raise ConversionError(ERR_NOT_FOUND, "File not found in this job.", status=404)


def save_item_state(storage: ObjectStorage, job_id: str, file_id: str, state: dict[str, Any]) -> None:
    state["updated_at"] = time.time()
    put_json(storage, item_key(job_id, file_id), state)


def load_item_state(storage: ObjectStorage, job_id: str, file_id: str) -> dict[str, Any] | None:
    return get_json(storage, item_key(job_id, file_id))


def effective_status(state: dict[str, Any] | None, stale_after: float, now: float | None = None) -> str:
    """Report a processing item as failed when no progress was recorded for `stale_after` seconds."""
    if state is None:
        return STATUS_UPLOADING  # no state is written until the client confirms the upload
    status = state["status"]
    if status == STATUS_PROCESSING:
        now = time.time() if now is None else now
        if now - state.get("updated_at", now) > stale_after:
            return STATUS_LOST
    return status


def file_view(
    item: dict[str, Any],
    state: dict[str, Any] | None,
    storage: ObjectStorage,
    stale_after: float,
) -> dict[str, Any]:
    status = effective_status(state, stale_after)
    error = state.get("error") if state else None
    if status == STATUS_LOST and error is None:
        error = {"code": "WORKER_LOST", "message": "Processing stopped unexpectedly. Please retry this file."}
    view: dict[str, Any] = {
        "id": item["id"],
        "name": item["name"],
        "source_format": item["source_format"],
        "target_format": item["target_format"],
        "size": item["size"],
        "status": status,
        "error": error,
        "output_name": item["output_name"],
        "output_size": state.get("output_size") if state else None,
        "duration_ms": state.get("duration_ms") if state else None,
        "download_url": None,
    }
    if status == STATUS_DONE:
        view["download_url"] = storage.presign_download(item["output_key"], item["output_name"])
    return view


def job_summary(files: list[dict[str, Any]]) -> dict[str, int]:
    summary = {"total": len(files), "uploading": 0, "queued": 0, "processing": 0, "done": 0, "failed": 0}
    for file in files:
        summary[file["status"]] += 1
    return summary


def job_status(summary: dict[str, int]) -> str:
    if summary["uploading"]:
        return STATUS_UPLOADING
    if summary["done"] + summary["failed"] == summary["total"]:
        return STATUS_FAILED if summary["failed"] == summary["total"] else STATUS_DONE
    return STATUS_PROCESSING
