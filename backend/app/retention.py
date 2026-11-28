"""Retention sweep: deletes jobs past their expiry (default 10 days).

R2 also has a lifecycle rule (see README) that expires objects after 10 days, which is the primary
mechanism. This sweep is a backstop that also removes manifests and item records, and it runs on
local storage where no lifecycle rule exists.
"""

from __future__ import annotations

import logging
import time

from .auth import SESSION_KEY
from .config import Settings
from .storage import ObjectStorage, get_json, make_storage, put_json

log = logging.getLogger("converter.retention")


def sweep(settings: Settings, storage: ObjectStorage | None = None, now: float | None = None) -> dict[str, int]:
    storage = storage or make_storage(settings)
    now = time.time() if now is None else now
    checked = deleted = 0
    for key in storage.list_keys("jobs/"):
        if not key.endswith("/manifest.json"):
            continue
        checked += 1
        manifest = get_json(storage, key)
        if manifest is None or manifest.get("expires_at", 0) > now:
            continue
        job_id = key.split("/")[1]
        for prefix in (f"uploads/{job_id}", f"outputs/{job_id}", f"jobs/{job_id}"):
            storage.delete_prefix(prefix)
        deleted += 1
        log.info("deleted expired job %s", job_id)

    # Keep auth revocation state fresh in case the bucket uses a bucket-wide lifecycle rule.
    session_state = get_json(storage, SESSION_KEY)
    if isinstance(session_state, dict) and isinstance(session_state.get("version"), int):
        last_touch = session_state.get("refreshed_at", session_state.get("revoked_at", 0))
        if now - last_touch > 2 * 86400:
            latest = get_json(storage, SESSION_KEY)
            if isinstance(latest, dict) and latest.get("version") == session_state["version"]:
                put_json(storage, SESSION_KEY, {**latest, "refreshed_at": now})

    return {"checked": checked, "deleted": deleted}
