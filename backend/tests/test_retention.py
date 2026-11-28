import time

from app import auth, jobs
from app.retention import sweep
from app.storage import LocalStorage, get_json


def _make_job(storage, job_id, expires_at):
    jobs.save_manifest(storage, {"job_id": job_id, "created_at": 0, "expires_at": expires_at, "files": []})
    storage.put_bytes(f"uploads/{job_id}/f.png", b"x")
    storage.put_bytes(f"outputs/{job_id}/f.jpg", b"y")


def test_sweep_deletes_only_expired_jobs(settings):
    storage = LocalStorage(settings)
    now = time.time()
    _make_job(storage, "old", now - 10)
    _make_job(storage, "fresh", now + 86400)

    result = sweep(settings, storage, now=now)

    assert result == {"checked": 2, "deleted": 1}
    assert storage.head_size("uploads/old/f.png") is None
    assert storage.head_size("outputs/old/f.jpg") is None
    assert storage.get_bytes("jobs/old/manifest.json") is None
    assert storage.head_size("uploads/fresh/f.png") == 1
    assert storage.get_bytes("jobs/fresh/manifest.json") is not None


def test_stale_processing_item_is_reported_failed():
    state = {"status": "processing", "updated_at": 100.0}
    assert jobs.effective_status(state, stale_after=60, now=120.0) == "processing"
    assert jobs.effective_status(state, stale_after=60, now=200.0) == "failed"


def test_sweep_preserves_and_refreshes_session_state(settings):
    storage = LocalStorage(settings)
    old_ts = 1_000_000.0
    now = old_ts + 5 * 86400
    assert auth.revoke_all_tokens(storage, now=old_ts) == 1

    sweep(settings, storage, now=now)

    saved = get_json(storage, auth.SESSION_KEY)
    assert saved is not None
    assert saved["version"] == 1
    assert saved["refreshed_at"] == now
