"""Interface compilée servie par l'API."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import web
from app.core.config import settings


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "web/assets").mkdir(parents=True)
    (tmp_path / "web/index.html").write_text("page")
    (tmp_path / "web/assets/a.js").write_text("code")
    (tmp_path / "secret").write_text("secret")
    monkeypatch.setattr(settings, "WEB_DIR", str(tmp_path / "web"))
    app = FastAPI()
    app.include_router(web.router)
    return TestClient(app)


def test_pages_and_assets(client):
    for path in ("/", "/alerts", "/assets/absent.js"):
        assert client.get(path).text == "page"
    asset = client.get("/assets/a.js")
    assert asset.text == "code" and "immutable" in asset.headers["cache-control"]
    assert "default-src 'self'" in client.get("/").headers["content-security-policy"]


def test_head(client):
    assert client.head("/").status_code == 200


def test_unknown_api_route_is_not_a_page(client):
    assert client.get("/api/nope").status_code == 404


def test_nothing_outside_is_served(client):
    for path in ("/..%2fsecret", "/%2e%2e/secret", "/assets/..%2f..%2fsecret", "/%00"):
        assert client.get(path).text == "page", path
