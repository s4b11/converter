"""Modal deployment.

Two Modal functions share one image:
- `web`: the FastAPI app (ASGI), autoscaled, serves the React build.
- `process_item`: one file per call, run in its own container with a memory/time budget.
  Files in a batch fan out across containers, which gives true multiprocessing across machines.
- `retention_sweep`: daily cron that enforces the 10-day retention.

Deploy:  modal deploy modal_app.py        (secrets are created with `modal secret create`, see README)
"""

from __future__ import annotations

from pathlib import Path

import modal

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent
APP_NAME = "converter"

image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install(
        "ffmpeg",
        "libheif1",
        "libcairo2",
        "libreoffice-core",
        "libreoffice-writer",
        "libreoffice-calc",
        "fonts-liberation",
    )
    .pip_install_from_requirements(BACKEND_DIR / "requirements.txt")
    .env(
        {
            "DISPATCH_MODE": "modal",
            "STORAGE_BACKEND": "r2",  # local disk is not shared across Modal containers
            "FRONTEND_DIST": "/root/frontend/dist",
            "PYTHONUNBUFFERED": "1",
        }
    )
    # copy=True layers must come before non-copy local mounts, which have to be last.
    .add_local_dir(ROOT_DIR / "frontend" / "dist", remote_path="/root/frontend/dist", copy=True)
    .add_local_python_source("app")
)

app = modal.App(APP_NAME, image=image)

secrets = [modal.Secret.from_name("converter-secrets")]


@app.function(
    secrets=secrets,
    cpu=4,
    memory=(2048, 8192),  # soft request 2 GiB, may burst to 8 GiB for large files
    timeout=60 * 60,
    max_containers=50,
)
def process_item(job_id: str, file_id: str) -> dict:
    from app.worker import init_worker, process_item as run
    from app.config import Settings

    settings = Settings.from_env()
    init_worker(settings)
    return run(job_id, file_id)


@app.function(
    secrets=secrets,
    cpu=1,
    memory=1024,
    timeout=60 * 30,
    schedule=modal.Cron("17 3 * * *"),
)
def retention_sweep() -> dict:
    from app.config import Settings
    from app.retention import sweep

    return sweep(Settings.from_env())


@app.function(
    secrets=secrets,
    cpu=2,
    memory=2048,
    timeout=60 * 10,
    min_containers=0,
    max_containers=20,
    scaledown_window=300,
)
@modal.asgi_app(label="converter")
def web():
    from app.main import create_app

    return create_app()
