"""Runtime configuration, read from environment variables (and an optional backend/.env file)."""

from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
load_dotenv(BACKEND_DIR / ".env")

MIB = 1024**2
GIB = 1024**3
DEFAULT_TOKEN_TTL_SECONDS = 30 * 24 * 3600  # 30 days


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


def _str_env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def _normalize_r2_endpoint(url: str, bucket: str) -> str:
    """Strip an accidental trailing `/{bucket}` path pasted from the R2 dashboard."""
    url = url.rstrip("/")
    if bucket and url.endswith(f"/{bucket}"):
        parsed = urllib.parse.urlsplit(url)
        if parsed.path == f"/{bucket}":
            return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    return url


@dataclass(frozen=True)
class Settings:
    app_password: str
    session_secret: str
    token_ttl_seconds: int
    max_upload_bytes: int
    retention_days: int
    url_expiry_seconds: int
    workers: int
    max_tasks_per_child: int  # worker processes are recycled after this many files, releasing memory
    max_files_per_job: int
    stale_item_seconds: int  # a "processing" item older than this is treated as lost (worker killed)
    dispatch_mode: str  # "local" (process pool) or "modal" (Modal functions)
    storage_backend: str  # "r2" or "local"
    local_storage_dir: Path
    work_dir: Path
    frontend_dist: Path
    public_base_url: str  # prefix for local-storage transfer URLs; empty = same-origin relative URLs
    ffmpeg_bin: str
    soffice_bin: str
    r2_endpoint_url: str
    r2_access_key_id: str
    r2_secret_access_key: str
    r2_bucket: str

    @classmethod
    def from_env(cls) -> "Settings":
        password = os.environ.get("APP_PASSWORD", "")
        bucket = _str_env("R2_BUCKET")
        backend = _str_env("STORAGE_BACKEND", "r2" if bucket else "local")
        # The signing secret must be stable across containers. Derive it from the password when
        # SESSION_SECRET is not set; set SESSION_SECRET explicitly in production.
        secret = _str_env("SESSION_SECRET") or hashlib.sha256(
            f"session:{password}".encode()
        ).hexdigest()
        default_workers = min(8, max(1, (os.cpu_count() or 2) - 1))
        return cls(
            app_password=password,
            session_secret=secret,
            token_ttl_seconds=_int_env("TOKEN_TTL_SECONDS", DEFAULT_TOKEN_TTL_SECONDS),
            max_upload_bytes=_int_env("MAX_UPLOAD_MB", 2048) * MIB,
            retention_days=_int_env("RETENTION_DAYS", 10),
            url_expiry_seconds=_int_env("URL_EXPIRY_SECONDS", 3600),
            workers=_int_env("WORKERS", default_workers),
            max_tasks_per_child=_int_env("MAX_TASKS_PER_CHILD", 10),
            max_files_per_job=_int_env("MAX_FILES_PER_JOB", 100),
            stale_item_seconds=_int_env("STALE_ITEM_SECONDS", 2 * 3600),
            dispatch_mode=_str_env("DISPATCH_MODE", "local"),
            storage_backend=backend,
            local_storage_dir=Path(_str_env("LOCAL_STORAGE_DIR", str(ROOT_DIR / "storage"))),
            work_dir=Path(_str_env("WORK_DIR", str(Path(tempfile.gettempdir()) / "converter"))),
            frontend_dist=Path(_str_env("FRONTEND_DIST", str(ROOT_DIR / "frontend" / "dist"))),
            public_base_url=_str_env("PUBLIC_BASE_URL"),
            ffmpeg_bin=_str_env("FFMPEG_BIN", "ffmpeg"),
            soffice_bin=_str_env("SOFFICE_BIN", "soffice"),
            r2_endpoint_url=_normalize_r2_endpoint(_str_env("R2_ENDPOINT_URL"), bucket),
            r2_access_key_id=_str_env("R2_ACCESS_KEY_ID"),
            r2_secret_access_key=_str_env("R2_SECRET_ACCESS_KEY"),
            r2_bucket=bucket,
        )

    def validate(self) -> None:
        if not self.app_password:
            raise RuntimeError("APP_PASSWORD must be set; the application is password protected.")
        if self.storage_backend == "r2" and not (
            self.r2_endpoint_url and self.r2_access_key_id and self.r2_secret_access_key and self.r2_bucket
        ):
            raise RuntimeError("R2 storage needs R2_ENDPOINT_URL, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET.")
        if self.dispatch_mode not in ("local", "modal"):
            raise RuntimeError("DISPATCH_MODE must be 'local' or 'modal'.")
        if self.storage_backend not in ("r2", "local"):
            raise RuntimeError("STORAGE_BACKEND must be 'r2' or 'local'.")
