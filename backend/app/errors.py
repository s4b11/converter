"""Error types carrying stable, machine-readable codes."""

from __future__ import annotations

from typing import Any

ERR_INVALID_REQUEST = "INVALID_REQUEST"
ERR_UNAUTHORIZED = "UNAUTHORIZED"
ERR_NOT_FOUND = "NOT_FOUND"
ERR_UNSUPPORTED = "UNSUPPORTED_CONVERSION"
ERR_FILE_TOO_LARGE = "FILE_TOO_LARGE"
ERR_UPLOAD_INCOMPLETE = "UPLOAD_INCOMPLETE"
ERR_INVALID_INPUT = "INVALID_INPUT"
ERR_CONVERSION_FAILED = "CONVERSION_FAILED"
ERR_DEPENDENCY_MISSING = "DEPENDENCY_MISSING"
ERR_TIMEOUT = "TIMEOUT"
ERR_STORAGE = "STORAGE_ERROR"
ERR_WORKER_CRASHED = "WORKER_CRASHED"
ERR_INTERNAL = "INTERNAL_ERROR"


class ConversionError(Exception):
    """A user-facing failure. `status` is the HTTP status used when raised inside a request."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or []


class StorageError(Exception):
    """Raised when the object storage backend (R2 or local disk) fails."""
