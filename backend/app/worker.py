"""Per-file conversion task. Runs in a local worker process or in a Modal container.

Each call is self-contained: it reads the manifest from storage, converts the file inside a private
temp directory, uploads the result and records its status. Failures are stored on the item rather
than raised, so one bad file never fails a batch.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from . import jobs
from .config import Settings
from .converters import convert_file
from .errors import ERR_CONVERSION_FAILED, ERR_INTERNAL, ERR_STORAGE, ConversionError, StorageError
from .storage import ObjectStorage, make_storage

log = logging.getLogger("converter.worker")

_settings: Settings | None = None
_storage: ObjectStorage | None = None


def init_worker(settings: Settings) -> None:
    """Runs once in each worker process; the storage client is reused across tasks in that process."""
    global _settings, _storage
    _settings = settings
    _storage = make_storage(settings)
    settings.work_dir.mkdir(parents=True, exist_ok=True)


def _context() -> tuple[Settings, ObjectStorage]:
    if _settings is None or _storage is None:
        init_worker(Settings.from_env())
    assert _settings is not None and _storage is not None
    return _settings, _storage


def process_item(job_id: str, file_id: str) -> dict[str, Any]:
    settings, storage = _context()
    started = time.monotonic()
    manifest = jobs.load_manifest(storage, job_id)
    item = jobs.find_file(manifest, file_id)
    state: dict[str, Any] = {
        "file_id": file_id,
        "status": jobs.STATUS_PROCESSING,
        "error": None,
        "output_size": None,
        "duration_ms": None,
    }
    jobs.save_item_state(storage, job_id, file_id, state)

    try:
        _convert(settings, storage, item)
        state["status"] = jobs.STATUS_DONE
        state["output_size"] = storage.head_size(item["output_key"])
    except ConversionError as exc:
        state["status"] = jobs.STATUS_FAILED
        state["error"] = {"code": exc.code, "message": exc.message}
    except StorageError as exc:
        log.error("storage failure for %s/%s: %s", job_id, file_id, exc)
        state["status"] = jobs.STATUS_FAILED
        state["error"] = {"code": ERR_STORAGE, "message": str(exc)}
    except MemoryError:
        log.error("out of memory converting %s/%s", job_id, file_id)
        state["status"] = jobs.STATUS_FAILED
        state["error"] = {
            "code": "OUT_OF_MEMORY",
            "message": "The file needs more memory than is available. Try a smaller file.",
        }
    except Exception as exc:  # every failure must be reported to the user, not lost in a worker log
        log.exception("unexpected failure converting %s/%s", job_id, file_id)
        state["status"] = jobs.STATUS_FAILED
        state["error"] = {"code": ERR_INTERNAL, "message": f"Unexpected error: {type(exc).__name__}"}

    state["duration_ms"] = int((time.monotonic() - started) * 1000)
    jobs.save_item_state(storage, job_id, file_id, state)
    return state


def _convert(settings: Settings, storage: ObjectStorage, item: dict[str, Any]) -> None:
    with tempfile.TemporaryDirectory(prefix="job-", dir=settings.work_dir) as tmp:
        tmp_dir = Path(tmp)
        # Local storage: convert straight from the stored file. R2: stream the object to temp disk.
        src_path = storage.local_path(item["upload_key"])
        if src_path is None:
            src_path = tmp_dir / f"input.{item['source_ext']}"
            storage.download_file(item["upload_key"], src_path)
        dst_path = tmp_dir / f"output.{item['output_ext']}"
        try:
            convert_file(src_path, item["source_format"], dst_path, item["target_format"])
        except ConversionError:
            raise
        except Exception as exc:
            raise ConversionError(ERR_CONVERSION_FAILED, f"Conversion failed: {type(exc).__name__}: {exc}") from exc
        if not dst_path.is_file() or dst_path.stat().st_size == 0:
            raise ConversionError(ERR_CONVERSION_FAILED, "The converter produced an empty file.")
        storage.upload_file(item["output_key"], dst_path, jobs.output_mime(item["target_format"]))
    # The temp directory is removed by the context manager above, even on failure.
