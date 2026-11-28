from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture
def settings(tmp_path, monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("APP_PASSWORD", "test-password")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("FRONTEND_DIST", str(tmp_path / "no-dist"))
    monkeypatch.setenv("DISPATCH_MODE", "local")
    monkeypatch.setenv("WORKERS", "1")
    monkeypatch.setenv("MAX_TASKS_PER_CHILD", "5")
    monkeypatch.setenv("MAX_UPLOAD_MB", "2")
    return Settings.from_env()
