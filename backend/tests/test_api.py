"""End-to-end API flow on local storage: login, create batch, upload, start, poll, download, delete."""

import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client(settings):
    app = create_app(settings)
    with TestClient(app) as c:
        yield c


def _login(client):
    res = client.post("/api/login", json={"password": "test-password"})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_protected_endpoints_require_login(client):
    res = client.post("/api/jobs", json={"files": [{"name": "a.png", "size": 10, "target_format": "jpg"}]})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "UNAUTHORIZED"


def test_formats_requires_login(client):
    assert client.get("/api/formats").status_code == 401
    assert client.get("/api/formats", headers=_login(client)).status_code == 200


def test_wrong_password_is_rejected(client):
    assert client.post("/api/login", json={"password": "nope"}).status_code == 401


def test_login_returns_30_day_expiry(client):
    res = client.post("/api/login", json={"password": "test-password"})
    assert res.status_code == 200
    assert res.json()["expires_in"] == 30 * 24 * 3600


def test_logout_all_requires_auth(client):
    assert client.post("/api/logout-all").status_code == 401
    assert client.get("/api/session").status_code == 401


def test_logout_all_invalidates_all_existing_sessions(client):
    headers_a = _login(client)
    headers_b = _login(client)

    assert client.get("/api/session", headers=headers_a).status_code == 204
    assert client.get("/api/session", headers=headers_b).status_code == 204

    assert client.post("/api/logout-all", headers=headers_a).status_code == 204

    assert client.get("/api/session", headers=headers_a).status_code == 401
    assert client.get("/api/session", headers=headers_b).status_code == 401
    assert client.get("/api/formats", headers=headers_b).status_code == 401
    assert client.post("/api/logout-all", headers=headers_b).status_code == 401

    headers_c = _login(client)
    assert client.get("/api/session", headers=headers_c).status_code == 204
    assert client.get("/api/formats", headers=headers_c).status_code == 200
    assert client.get("/api/formats", headers=headers_b).status_code == 401


def test_invalid_batch_is_rejected_before_any_upload(client):
    headers = _login(client)
    res = client.post(
        "/api/jobs",
        headers=headers,
        json={"files": [{"name": "a.png", "size": 10, "target_format": "mp3"}]},
    )
    assert res.status_code == 422
    details = res.json()["error"]["details"]
    assert details[0]["code"] == "UNSUPPORTED_CONVERSION"


def test_oversized_file_is_rejected(client):
    headers = _login(client)
    res = client.post(
        "/api/jobs",
        headers=headers,
        json={"files": [{"name": "big.png", "size": 3 * 1024 * 1024, "target_format": "jpg"}]},
    )
    assert res.status_code == 422
    assert res.json()["error"]["details"][0]["code"] == "FILE_TOO_LARGE"


def test_full_job_lifecycle_with_local_storage(client, settings):
    from PIL import Image
    import io

    headers = _login(client)
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (10, 200, 10)).save(buf, format="PNG")
    payload = buf.getvalue()

    res = client.post(
        "/api/jobs",
        headers=headers,
        json={"files": [{"name": "logo.png", "size": len(payload), "target_format": "jpg"}]},
    )
    assert res.status_code == 201, res.text
    job = res.json()
    file_info = job["files"][0]
    assert file_info["upload"]["method"] == "PUT"

    upload = client.put(file_info["upload"]["url"].replace("http://testserver", ""), content=payload)
    assert upload.status_code == 200, upload.text

    assert client.post(f"/api/jobs/{job['job_id']}/files/{file_info['id']}/uploaded", headers=headers).status_code == 200
    assert client.post(f"/api/jobs/{job['job_id']}/start", headers=headers).status_code == 200

    status = None
    for _ in range(100):
        status = client.get(f"/api/jobs/{job['job_id']}", headers=headers).json()
        if status["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert status["status"] == "done", status
    output = status["files"][0]
    assert output["output_name"] == "logo.jpg"

    download = client.get(output["download_url"].replace("http://testserver", ""))
    assert download.status_code == 200
    assert download.content[:2] == b"\xff\xd8"
    assert 'filename="logo.jpg"' in download.headers["content-disposition"]

    assert client.delete(f"/api/jobs/{job['job_id']}", headers=headers).status_code == 204
    assert client.get(f"/api/jobs/{job['job_id']}", headers=headers).status_code == 404


def test_tampered_upload_signature_is_rejected(client):
    headers = _login(client)
    res = client.post(
        "/api/jobs",
        headers=headers,
        json={"files": [{"name": "a.png", "size": 4, "target_format": "jpg"}]},
    )
    url = res.json()["files"][0]["upload"]["url"].replace("http://testserver", "")
    base, query = url.split("?", 1)
    tampered = base + "?" + query.replace("max=4", "max=99999999")
    assert client.put(tampered, content=b"data").status_code == 403


def test_upload_larger_than_declared_limit_is_rejected(client):
    headers = _login(client)
    res = client.post(
        "/api/jobs",
        headers=headers,
        json={"files": [{"name": "a.png", "size": 4, "target_format": "jpg"}]},
    )
    url = res.json()["files"][0]["upload"]["url"].replace("http://testserver", "")
    assert client.put(url, content=b"x" * 5 * 1024 * 1024).status_code == 413
