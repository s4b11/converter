"""Password login with HMAC-signed bearer tokens and storage-backed global revocation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

from .config import Settings
from .errors import ERR_UNAUTHORIZED, ConversionError
from .storage import ObjectStorage, get_json, put_json

LOGIN_WINDOW_SECONDS = 900
LOGIN_MAX_ATTEMPTS = 10
SESSION_KEY = "auth/session.json"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def get_token_version(storage: ObjectStorage) -> int:
    data = get_json(storage, SESSION_KEY)
    if isinstance(data, dict):
        version = data.get("version")
        if isinstance(version, int) and not isinstance(version, bool) and version >= 0:
            return version
    return 0


def revoke_all_tokens(storage: ObjectStorage, now: float | None = None) -> int:
    new_version = get_token_version(storage) + 1
    ts = time.time() if now is None else now
    put_json(storage, SESSION_KEY, {"version": new_version, "revoked_at": ts, "refreshed_at": ts})
    return new_version


def issue_token(settings: Settings, now: float | None = None, version: int = 0) -> str:
    issued = int(time.time() if now is None else now)
    payload = _b64(
        json.dumps(
            {
                "sub": "owner",
                "iat": issued,
                "exp": issued + settings.token_ttl_seconds,
                "ver": version,
                "nonce": secrets.token_hex(8),
            }
        ).encode()
    )
    sig = hmac.new(settings.session_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_token(
    settings: Settings,
    token: str,
    now: float | None = None,
    expected_version: int | None = None,
) -> bool:
    try:
        payload, sig = token.split(".", 1)
    except ValueError:
        return False
    expected = hmac.new(settings.session_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return False
    try:
        claims = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return False
    if claims.get("exp", 0) <= (time.time() if now is None else now):
        return False
    if expected_version is not None and claims.get("ver", 0) != expected_version:
        return False
    return True


def check_password(settings: Settings, candidate: str) -> bool:
    return hmac.compare_digest(
        hashlib.sha256(candidate.encode()).digest(),
        hashlib.sha256(settings.app_password.encode()).digest(),
    )


class LoginThrottle:
    """Per-client failed-login limiter. Per process only; put the app behind Modal's rate limits too."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def check(self, client: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            recent = [t for t in self._failures.get(client, []) if now - t < LOGIN_WINDOW_SECONDS]
            self._failures[client] = recent
            if len(recent) >= LOGIN_MAX_ATTEMPTS:
                raise ConversionError(
                    "RATE_LIMITED", "Too many failed login attempts. Try again later.", status=429
                )

    def record_failure(self, client: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._failures.setdefault(client, []).append(now)

    def reset(self, client: str) -> None:
        with self._lock:
            self._failures.pop(client, None)


def require_token(
    settings: Settings,
    authorization: str | None,
    storage: ObjectStorage | None = None,
) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise ConversionError(ERR_UNAUTHORIZED, "Login required.", status=401)
    expected_version = get_token_version(storage) if storage is not None else None
    if not verify_token(
        settings,
        authorization[len("Bearer "):].strip(),
        expected_version=expected_version,
    ):
        raise ConversionError(ERR_UNAUTHORIZED, "Session expired. Please sign in again.", status=401)
