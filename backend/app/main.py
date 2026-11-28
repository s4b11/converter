"""FastAPI application: REST API for jobs, signed transfer endpoints (local storage), SPA hosting."""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, jobs
from .config import Settings
from .errors import (
    ERR_FILE_TOO_LARGE,
    ERR_INTERNAL,
    ERR_INVALID_REQUEST,
    ERR_NOT_FOUND,
    ERR_UNAUTHORIZED,
    ERR_UPLOAD_INCOMPLETE,
    ConversionError,
    StorageError,
)
from .formats import canonical, describe_formats, format_for_extension, validate_conversion
from .storage import LocalStorage, ObjectStorage, make_storage

log = logging.getLogger("converter.api")
SECONDS_PER_DAY = 86400
MAX_NAME_LENGTH = 180
ERR_UNSUPPORTED_FILE = "UNSUPPORTED_FORMAT"


class FileDeclaration(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    size: int = Field(gt=0)
    target_format: str = Field(min_length=1, max_length=8)


class CreateJobRequest(BaseModel):
    files: list[FileDeclaration] = Field(min_length=1)


class Services:
    """Built once per process: settings, storage, throttle and the worker dispatcher."""

    def __init__(self, settings: Settings) -> None:
        settings.validate()
        self.settings = settings
        self.storage: ObjectStorage = make_storage(settings)
        self.throttle = auth.LoginThrottle()
        self._dispatcher = None

    @property
    def dispatcher(self):
        if self._dispatcher is None:
            from .dispatch import make_dispatcher

            self._dispatcher = make_dispatcher(self.settings)
        return self._dispatcher


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    services = Services(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Dispatcher creation spawns worker processes; do it on startup, not on the first request.
        if settings.dispatch_mode == "local":
            _ = services.dispatcher
        yield
        if services._dispatcher is not None:
            services._dispatcher.close()

    app = FastAPI(title="Converter API", version="1.0.0", lifespan=lifespan)
    app.state.services = services

    origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(ConversionError)
    async def _conversion_error(_: Request, exc: ConversionError):
        body: dict[str, Any] = {"error": {"code": exc.code, "message": exc.message}}
        if exc.details:
            body["error"]["details"] = exc.details
        return JSONResponse(status_code=exc.status, content=body)

    @app.exception_handler(StorageError)
    async def _storage_error(_: Request, exc: StorageError):
        log.error("storage error: %s", exc)
        return JSONResponse(status_code=502, content={"error": {"code": "STORAGE_ERROR", "message": str(exc)}})

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(status_code=exc.status_code, content={"error": {"code": code, "message": str(exc.detail)}})

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        log.exception("unhandled error: %s", exc)
        return JSONResponse(status_code=500, content={"error": {"code": ERR_INTERNAL, "message": "Internal server error."}})

    def _client_id(request: Request) -> str:
        forwarded = request.headers.get("x-forwarded-for", "")
        return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")

    def _require(authorization: str | None) -> None:
        auth.require_token(settings, authorization, services.storage)

    @app.post("/api/login")
    async def login(request: Request, payload: dict[str, Any]):
        client = _client_id(request)
        services.throttle.check(client)
        password = payload.get("password", "")
        if not isinstance(password, str) or not auth.check_password(settings, password):
            services.throttle.record_failure(client)
            raise ConversionError("UNAUTHORIZED", "Incorrect password.", status=401)
        services.throttle.reset(client)
        version = auth.get_token_version(services.storage)
        return {"token": auth.issue_token(settings, version=version), "expires_in": settings.token_ttl_seconds}

    @app.get("/api/session", status_code=204)
    async def check_session(authorization: str | None = Header(default=None)):
        _require(authorization)
        return Response(status_code=204)

    @app.post("/api/logout-all", status_code=204)
    async def logout_all(authorization: str | None = Header(default=None)):
        _require(authorization)
        auth.revoke_all_tokens(services.storage)
        return Response(status_code=204)

    @app.get("/api/formats")
    async def formats(authorization: str | None = Header(default=None)):
        _require(authorization)
        return {"formats": describe_formats(), "max_upload_bytes": settings.max_upload_bytes, "max_files_per_job": settings.max_files_per_job}

    @app.post("/api/jobs", status_code=201)
    async def create_job(body: CreateJobRequest, authorization: str | None = Header(default=None)):
        _require(authorization)
        if len(body.files) > settings.max_files_per_job:
            raise ConversionError(
                ERR_INVALID_REQUEST, f"A batch may contain at most {settings.max_files_per_job} files.", status=400
            )

        job_id = jobs.new_id()
        expiry = time.time() + settings.retention_days * SECONDS_PER_DAY
        files: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []
        for index, decl in enumerate(body.files):
            ext = decl.name.rsplit(".", 1)[-1].lower() if "." in decl.name else ""
            src_fmt = format_for_extension(decl.name)
            target = decl.target_format.lower().lstrip(".")
            try:
                if src_fmt is None:
                    raise ConversionError(ERR_UNSUPPORTED_FILE, f"'{decl.name}' has an unsupported file type.")
                validate_conversion(src_fmt, target)
            except ConversionError as exc:
                problems.append({"index": index, "name": decl.name, "code": exc.code, "message": exc.message})
                continue
            if decl.size > settings.max_upload_bytes:
                problems.append(
                    {
                        "index": index,
                        "name": decl.name,
                        "code": ERR_FILE_TOO_LARGE,
                        "message": f"Files may be at most {settings.max_upload_bytes // (1024**2)} MB.",
                    }
                )
                continue
            file_id = jobs.new_id()
            out_ext = canonical(target)
            stem = decl.name.rsplit(".", 1)[0] if "." in decl.name else decl.name
            upload_key = jobs.upload_key(job_id, file_id, ext)
            files.append(
                {
                    "id": file_id,
                    "name": decl.name,
                    "size": decl.size,
                    "source_format": canonical(src_fmt),
                    "source_ext": ext,
                    "target_format": target,
                    "output_ext": out_ext,
                    "output_name": f"{stem}.{out_ext}",
                    "upload_key": upload_key,
                    "output_key": jobs.output_key(job_id, file_id, out_ext),
                }
            )
        if problems:
            raise ConversionError(
                ERR_INVALID_REQUEST,
                "Some files cannot be converted. Nothing was uploaded.",
                status=422,
                details=problems,
            )

        manifest = {"job_id": job_id, "created_at": time.time(), "expires_at": expiry, "files": files}
        jobs.save_manifest(services.storage, manifest)
        return {
            "job_id": job_id,
            "expires_at": expiry,
            "files": [
                {
                    "id": f["id"],
                    "name": f["name"],
                    "upload": services.storage.presign_upload(f["upload_key"], f["size"]),
                }
                for f in files
            ],
        }

    @app.post("/api/jobs/{job_id}/files/{file_id}/uploaded")
    async def mark_uploaded(job_id: str, file_id: str, authorization: str | None = Header(default=None)):
        _require(authorization)
        manifest = jobs.load_manifest(services.storage, job_id)
        item = jobs.find_file(manifest, file_id)
        actual = services.storage.head_size(item["upload_key"])
        if actual is None or actual != item["size"]:
            raise ConversionError(
                ERR_UPLOAD_INCOMPLETE,
                f"Upload of '{item['name']}' is incomplete or does not match the declared size.",
                status=409,
            )
        jobs.save_item_state(services.storage, job_id, file_id, {"file_id": file_id, "status": jobs.STATUS_QUEUED, "error": None, "output_size": None, "duration_ms": None})
        return {"id": file_id, "status": jobs.STATUS_QUEUED}

    @app.post("/api/jobs/{job_id}/start")
    async def start_job(job_id: str, authorization: str | None = Header(default=None)):
        _require(authorization)
        manifest = jobs.load_manifest(services.storage, job_id)
        # Only files whose upload was confirmed are dispatched, so one failed upload never blocks the batch.
        queued = []
        for item in manifest["files"]:
            state = jobs.load_item_state(services.storage, job_id, item["id"])
            if state is not None and state["status"] == jobs.STATUS_QUEUED:
                queued.append(item["id"])
        if not queued:
            raise ConversionError(ERR_UPLOAD_INCOMPLETE, "No uploaded files are ready to convert.", status=409)
        for file_id in queued:
            services.dispatcher.submit(job_id, file_id)
        return {"job_id": job_id, "queued": len(queued)}

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str, authorization: str | None = Header(default=None)):
        _require(authorization)
        manifest = jobs.load_manifest(services.storage, job_id)
        views = []
        for item in manifest["files"]:
            state = jobs.load_item_state(services.storage, job_id, item["id"])
            views.append(jobs.file_view(item, state, services.storage, settings.stale_item_seconds))
        summary = jobs.job_summary(views)
        return {
            "job_id": job_id,
            "status": jobs.job_status(summary),
            "created_at": manifest["created_at"],
            "expires_at": manifest["expires_at"],
            "summary": summary,
            "files": views,
        }

    @app.delete("/api/jobs/{job_id}", status_code=204)
    async def delete_job(job_id: str, authorization: str | None = Header(default=None)):
        _require(authorization)
        for prefix in (f"uploads/{job_id}", f"outputs/{job_id}", f"jobs/{job_id}"):
            services.storage.delete_prefix(prefix)
        return Response(status_code=204)

    @app.put("/api/transfer/{key:path}")
    async def local_upload(key: str, request: Request, expires: int, max: int, sig: str):
        storage = services.storage
        if not isinstance(storage, LocalStorage) or not storage.verify("PUT", key, expires, max, sig):
            raise ConversionError(ERR_UNAUTHORIZED, "Upload link is invalid or expired.", status=403)
        declared = request.headers.get("content-length")
        if declared is not None and int(declared) > max:
            raise ConversionError(ERR_FILE_TOO_LARGE, "File exceeds the upload limit.", status=413)
        dest = storage._path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        tmp = dest.with_suffix(dest.suffix + ".part")
        with tmp.open("wb") as fh:
            async for chunk in request.stream():
                written += len(chunk)
                if written > max:
                    fh.close()
                    tmp.unlink(missing_ok=True)
                    raise ConversionError(ERR_FILE_TOO_LARGE, "File exceeds the upload limit.", status=413)
                fh.write(chunk)
        tmp.replace(dest)
        return {"size": written}

    @app.get("/api/transfer/{key:path}")
    async def local_download(key: str, expires: int, sig: str, name: str = "download"):
        storage = services.storage
        if not isinstance(storage, LocalStorage) or not storage.verify("GET", key, expires, 0, sig):
            raise ConversionError(ERR_UNAUTHORIZED, "Download link is invalid or expired.", status=403)
        path = storage.local_path(key)
        if path is None:
            raise ConversionError(ERR_NOT_FOUND, "File not found or expired.", status=404)
        return FileResponse(path, filename=name, media_type="application/octet-stream")

    dist = settings.frontend_dist
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith("api/"):
                raise StarletteHTTPException(status_code=404)
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app
