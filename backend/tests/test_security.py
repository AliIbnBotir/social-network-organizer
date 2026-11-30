import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def upload(client, filename: str, content_type: str, data: bytes) -> str:
    post_id = client.post("/api/posts", json={"body": "x"}).json()["id"]
    post = client.post(f"/api/posts/{post_id}/media", files={"file": (filename, data, content_type)}).json()
    return post["media"][0]["url"]


@pytest.mark.parametrize(
    "filename,content_type",
    [("evil.html", "text/html"), ("evil.svg", "image/svg+xml"), ("evil.html", "image/jpeg")],
)
def test_uploaded_pages_never_run_on_the_dashboard(client, filename, content_type):
    response = client.get(upload(client, filename, content_type, b"<script>alert(1)</script>"))
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]


def test_images_still_show(client):
    response = client.get(upload(client, "a.jpg", "image/jpeg", b"jpegdata"))
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["content-disposition"].startswith("inline")


def test_without_password_only_this_computer_gets_in(client):
    assert client.get("/api/posts", headers={"Host": "192.168.1.20:8080"}).status_code == 403
    assert client.get("/api/posts", headers={"Host": "attacker.example"}).status_code == 403
    assert client.get("/api/posts", headers={"Host": "localhost:8080"}).status_code == 200
    assert client.get("/api/posts", headers={"Host": "[::1]:8080"}).status_code == 200


def test_without_password_other_websites_are_refused(client):
    evil = client.post("/api/posts", json={"body": "x"}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    assert client.post("/api/posts", json={}, headers={"Origin": "null"}).status_code == 403
    ok = client.post("/api/posts", json={"body": "x"}, headers={"Origin": "http://localhost:8080"})
    assert ok.status_code == 201


def test_with_a_password_any_host_works_but_login_is_needed(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "dashboard_password", "s3cret")
    response = client.get("/api/posts", headers={"Host": "organizer.example.com"})
    assert response.status_code == 401
    assert client.post("/api/login", json={"password": "s3cret"}).status_code == 200
    assert client.get("/api/posts").status_code == 200
