import pytest

from app import auth
from app.config import Settings
from app.errors import ConversionError
from app.storage import LocalStorage


def test_default_token_ttl_is_30_days(settings, monkeypatch):
    monkeypatch.delenv("TOKEN_TTL_SECONDS", raising=False)
    fresh = Settings.from_env()
    assert fresh.token_ttl_seconds == 30 * 24 * 3600
    token = auth.issue_token(fresh, now=1_000_000)
    assert auth.verify_token(fresh, token, now=1_000_000 + 29 * 24 * 3600)
    assert not auth.verify_token(fresh, token, now=1_000_000 + 30 * 24 * 3600 + 1)


def test_token_roundtrip_and_expiry(settings):
    token = auth.issue_token(settings, now=1_000_000)
    assert auth.verify_token(settings, token, now=1_000_000 + 10)
    assert not auth.verify_token(settings, token, now=1_000_000 + settings.token_ttl_seconds + 1)


def test_tampered_token_is_rejected(settings):
    token = auth.issue_token(settings)
    payload, sig = token.split(".")
    forged = auth.issue_token(settings).split(".")[0] + "." + sig
    assert not auth.verify_token(settings, forged)
    assert not auth.verify_token(settings, payload + ".deadbeef")


def test_token_from_other_secret_is_rejected(settings, monkeypatch):
    token = auth.issue_token(settings)
    other = settings.__class__(**{**settings.__dict__, "session_secret": "another-secret"})
    assert not auth.verify_token(other, token)


def test_check_password(settings):
    assert auth.check_password(settings, "test-password")
    assert not auth.check_password(settings, "wrong")


def test_throttle_blocks_after_repeated_failures():
    throttle = auth.LoginThrottle()
    for _ in range(auth.LOGIN_MAX_ATTEMPTS):
        throttle.record_failure("1.2.3.4", now=100.0)
    with pytest.raises(ConversionError) as exc:
        throttle.check("1.2.3.4", now=101.0)
    assert exc.value.status == 429
    throttle.check("1.2.3.4", now=100.0 + auth.LOGIN_WINDOW_SECONDS + 1)


def test_require_token_rejects_missing_header(settings):
    with pytest.raises(ConversionError) as exc:
        auth.require_token(settings, None)
    assert exc.value.status == 401


def test_token_version_revocation_in_storage(settings):
    storage = LocalStorage(settings)
    assert auth.get_token_version(storage) == 0

    t0 = auth.issue_token(settings, version=0)
    auth.require_token(settings, f"Bearer {t0}", storage)

    assert auth.revoke_all_tokens(storage, now=1234.0) == 1
    with pytest.raises(ConversionError) as exc:
        auth.require_token(settings, f"Bearer {t0}", storage)
    assert exc.value.status == 401

    t1 = auth.issue_token(settings, version=1)
    auth.require_token(settings, f"Bearer {t1}", storage)

    assert auth.revoke_all_tokens(storage, now=2345.0) == 2
    with pytest.raises(ConversionError):
        auth.require_token(settings, f"Bearer {t1}", storage)


def test_r2_endpoint_strips_trailing_bucket_path(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "test-password")
    monkeypatch.setenv("R2_BUCKET", "converter")
    monkeypatch.setenv("R2_ENDPOINT_URL", "https://abc123.r2.cloudflarestorage.com/converter/")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "id")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "secret")
    s = Settings.from_env()
    assert s.r2_endpoint_url == "https://abc123.r2.cloudflarestorage.com"
