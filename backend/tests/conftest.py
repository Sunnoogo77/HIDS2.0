import os
import tempfile
import time
from pathlib import Path

import pytest

_home = Path(tempfile.mkdtemp(prefix="hids-tests-"))
os.environ.update({
    "JWT_SECRET": "0123456789abcdef" * 4,
    "DATABASE_URL": f"sqlite:///{_home}/data/hids.db",
    "HIDS_DATA_DIR": str(_home / "data"),
    "HIDS_LOG_DIR": str(_home / "logs"),
    "HIDS_HOST_NAME": "test-host",
    "FS_ALLOWLIST": str(_home / "fs"),
})

from fastapi.testclient import TestClient  # noqa: E402

from app.db.migrations import migrate  # noqa: E402
from app.events import store  # noqa: E402
from app.integrity import scanner  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import UserCreate  # noqa: E402
from app.services import auth_service, user_service  # noqa: E402

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session")
def home():
    return _home


@pytest.fixture(scope="session")
def _server():
    migrate()
    actor = {"type": "system", "name": "tests"}
    user_service.create_user(UserCreate(username="root-admin", email="root@local", password=PASSWORD, is_admin=True), actor)
    user_service.create_user(UserCreate(username="reader", email="reader@local", password=PASSWORD), actor)
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def http(_server):
    """Client sans identité."""
    auth_service.account_limiter.clear()
    auth_service.address_limiter.clear()
    return _server


@pytest.fixture()
def login(http):
    def _login(username, password=PASSWORD):
        response = http.post("/api/auth/login", data={"username": username, "password": password})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}
    return _login


@pytest.fixture()
def admin(login):
    return login("root-admin")


@pytest.fixture()
def reader(login):
    return login("reader")


class Watched:
    """Un élément surveillé, analysé à la demande."""

    def __init__(self, http, headers, kind, path):
        self.http, self.headers, self.kind, self.path = http, headers, kind, path
        self.url = f"/api/monitoring/{kind}s"
        response = http.post(self.url, headers=headers, json={"path": str(path), "frequency": "weekly"})
        assert response.status_code == 201, response.text
        self.id = response.json()["id"]
        self.url += f"/{self.id}"
        self.scan()

    def scan(self):
        for _ in range(200):
            if scanner.scan(self.kind, self.id, force=True):
                return self
            time.sleep(0.02)
        raise AssertionError("analyse toujours occupée")

    def get(self, suffix=""):
        response = self.http.get(self.url + suffix, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()

    def events(self, *actions):
        """Événements de cet élément, du plus ancien au plus récent."""
        items, _ = store.search(limit=1000, kind=self.kind, item_id=self.id)
        return [e for e in reversed(items) if not actions or e["action"] in actions]

    def accept(self, reason="mise à jour prévue", signature=None):
        return self.http.post(self.url + "/accept", headers=self.headers, json={
            "reason": reason, "signature": signature or self.get("/changes")["signature"]})


@pytest.fixture()
def watch(http, admin):
    return lambda kind, path: Watched(http, admin, kind, path)
