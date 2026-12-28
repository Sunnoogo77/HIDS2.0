import subprocess
import sys

import jwt
import pytest

from app.core.config import settings
from app.db.models import User
from app.db.session import read_tx
from app.events import store
from tests.conftest import PASSWORD


@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/monitoring/files", {"path": "/etc/passwd"}),
    ("delete", "/api/monitoring/files/1", None),
    ("patch", "/api/monitoring/files/1/status", {"status": "stopped"}),
    ("patch", "/api/monitoring/files/1/frequency", {"frequency": "weekly"}),
    ("post", "/api/monitoring/files/1/scan-now", None),
    ("post", "/api/monitoring/files/1/accept", {"signature": "x", "reason": "parce que"}),
    ("post", "/api/engine/all/stop", None),
    ("post", "/api/hosts/enroll", {}),
    ("get", "/api/hosts/enrollments", None),
    ("patch", "/api/hosts/x", {"name": "y"}),
    ("delete", "/api/hosts/x", None),
    ("get", "/api/users", None),
    ("get", "/api/integrity/verify", None),
    ("get", "/api/fs/list?path=/", None),
])
def test_reader_cannot_act(http, reader, method, path, body):
    assert http.request(method, path, headers=reader, json=body).status_code == 403


def test_every_route_needs_a_token(http):
    """Sauf la connexion, la sonde publique et l'inscription d'un agent, qui a son propre jeton."""
    public = {("/api/status", "GET"), ("/api/auth/login", "POST"), ("/api/auth/session", "POST"),
              ("/api/agent/enroll", "POST")}
    paths = _paths(http.app)
    assert len(paths) > 30
    for path, methods in paths:
        for method in methods - {"HEAD", "OPTIONS"}:
            if (path, method) in public:
                continue
            url = path.replace("{item_id}", "1").replace("{user_id}", "1").replace("{kind}", "file")
            assert http.request(method, url).status_code == 401, (method, path)


def _paths(app):
    from fastapi.openapi.utils import get_openapi
    spec = get_openapi(title="t", version="1", routes=app.routes)
    return [(p, {m.upper() for m in ops}) for p, ops in spec["paths"].items()]


def test_status_reveals_nothing(http):
    assert set(http.get("/api/status").json()) == {"status", "timestamp"}


def test_no_route_erases_the_journal(http, admin):
    assert http.post("/api/logs/hids/clear", headers=admin, json={"type": "alerts"}).status_code == 404
    assert http.delete("/api/events", headers=admin).status_code == 405


def test_login_is_throttled_and_journaled(http):
    codes = [http.post("/api/auth/login", data={"username": "root-admin", "password": "faux"}).status_code
             for _ in range(8)]
    assert codes == [401] * 5 + [429] * 3
    assert http.post("/api/auth/login", data={"username": "root-admin", "password": PASSWORD}).status_code == 429
    assert store.search(limit=1, category="auth")[0][0]["action"] == "login_blocked"


def test_unknown_name_is_not_journaled(http):
    http.post("/api/auth/login", data={"username": "MonMotDePasse!", "password": "x"})
    assert "MonMotDePasse" not in str(store.search(limit=3)[0])


def test_password_change_revokes_sessions(http, admin, login):
    created = http.post("/api/users", headers=admin, json={
        "username": "carol", "email": "carol@local", "password": PASSWORD}).json()
    carol = login("carol")
    url = f"/api/users/{created['id']}/password"
    assert http.put(url, headers=carol, json={"new_password": "another good one"}).status_code == 403
    assert http.put(url, headers=carol, json={"new_password": "court", "current_password": PASSWORD}).status_code == 400
    assert http.put(url, headers=carol, json={
        "new_password": "another good one", "current_password": PASSWORD}).status_code == 204
    assert http.get("/api/users/me", headers=carol).status_code == 401
    carol = login("carol", "another good one")
    http.put(f"/api/users/{created['id']}", headers=admin, json={"is_active": False})
    assert http.get("/api/users/me", headers=carol).status_code == 401
    assert http.delete(f"/api/users/{created['id']}", headers=admin).status_code == 204


def test_last_admin_cannot_be_removed(http, admin):
    me = http.get("/api/users/me", headers=admin).json()
    assert me["email"] == "root@local"
    assert http.delete(f"/api/users/{me['id']}", headers=admin).status_code == 400
    assert http.put(f"/api/users/{me['id']}", headers=admin, json={"is_admin": False}).status_code == 400


def test_forged_tokens(http, admin):
    with read_tx() as db:
        user = db.query(User).filter_by(username="reader").one()
    good = {"iss": "hids-web", "sub": str(user.id), "key": user.session_key, "exp": 9999999999}

    def status(claims, secret=settings.JWT_SECRET, algorithm="HS256"):
        token = jwt.encode(claims, secret, algorithm=algorithm)
        return http.get("/api/users/me", headers={"Authorization": f"Bearer {token}"}).status_code

    assert status(good) == 200
    assert status(good, secret="x" * 32) == 401
    assert status(good, secret=None, algorithm="none") == 401
    assert status({**good, "key": ""}) == 401
    assert status({**good, "exp": 1}) == 401
    # Prétendre être administrateur dans le jeton ne donne aucun droit.
    token = jwt.encode({**good, "is_admin": True}, settings.JWT_SECRET)
    assert http.get("/api/users", headers={"Authorization": f"Bearer {token}"}).status_code == 403


@pytest.mark.parametrize("secret", ["court", "change_me_strong_secret"])
def test_weak_secret_prevents_startup(secret, tmp_path):
    result = subprocess.run([sys.executable, "-c", "import app.core.config"], capture_output=True, text=True,
                            env={"JWT_SECRET": secret, "PATH": "", "PYTHONPATH": "."})
    assert result.returncode and "openssl rand -hex 32" in result.stderr


@pytest.mark.parametrize("path", ["relatif", "/etc/../root", "/a\x00b", "", "C:\\Windows", "/\udcff"])
def test_invalid_paths(http, admin, path):
    import json
    response = http.post("/api/monitoring/files", headers={**admin, "Content-Type": "application/json"},
                         content=json.dumps({"path": path}))
    assert response.status_code == 422


def test_duplicate_spellings_are_one_item(http, admin, tmp_path):
    codes = [http.post("/api/monitoring/folders", headers=admin, json={"path": p}).status_code
             for p in (f"{tmp_path}", f"{tmp_path}/", f"/{tmp_path}//")]
    assert codes == [201, 409, 409]


def test_file_browser_stays_in_its_roots(http, admin, home):
    root = home / "fs"
    root.mkdir(exist_ok=True)
    (root / "inside").mkdir(exist_ok=True)
    if not (root / "escape").is_symlink():
        (root / "escape").symlink_to("/etc")
    names = [i["name"] for i in http.get(f"/api/fs/list?path={root}", headers=admin).json()["items"]]
    assert names == ["inside"]
    for path in (f"{root}/escape", f"{root}/../data", "/etc", f"{root}-other"):
        assert http.get("/api/fs/list", params={"path": path}, headers=admin).status_code == 403


def test_websocket_authentication(http, admin):
    from starlette.websockets import WebSocketDisconnect

    token = admin["Authorization"].split()[1]
    with http.websocket_connect("/ws/network") as ws:
        ws.send_json({"token": token})
        assert "engine_running" in ws.receive_json()
    for first in ({"token": "faux"}, {"token": 1}, ["x"]):
        with http.websocket_connect("/ws/network") as ws:
            ws.send_json(first)
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with http.websocket_connect("/ws/network", headers={"Origin": "https://evil.example"}):
            pass


def test_files_are_not_world_readable(http, home):
    for path in [*(home / "data").iterdir(), *(home / "logs").glob("*.*")]:
        assert not path.stat().st_mode & 0o007, path
    assert not (home / "data" / "audit.key").stat().st_mode & 0o077


@pytest.fixture()
def browser(http):
    """Client qui a ouvert une session comme le fait l'interface."""
    from fastapi.testclient import TestClient
    client = TestClient(http.app)
    response = client.post("/api/auth/session", data={"username": "root-admin", "password": PASSWORD})
    assert response.status_code == 200
    client.opened = response
    return client


def test_session_cookie_hides_the_token(browser):
    cookie = browser.opened.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
    assert "access_token" not in browser.opened.text
    assert browser.get("/api/users/me").json()["username"] == "root-admin"


def test_session_cookie_is_secure_behind_https(http):
    response = http.post("/api/auth/session", data={"username": "reader", "password": PASSWORD},
                         headers={"X-Forwarded-Proto": "https"})
    http.cookies.clear()
    assert "secure" in response.headers["set-cookie"].lower()


def test_session_cookie_alone_cannot_act(browser):
    """Une page tierce fait partir le cookie, pas l'en-tête."""
    assert browser.post("/api/engine/ip/pause-all").status_code == 401
    assert browser.post("/api/engine/ip/pause-all", headers={"X-HIDS-Request": "1"}).status_code == 200


def test_session_ends(browser):
    assert browser.delete("/api/auth/session", headers={"X-HIDS-Request": "1"}).status_code == 204
    assert browser.get("/api/users/me").status_code == 401


def test_session_cookie_opens_the_websocket(browser):
    from starlette.websockets import WebSocketDisconnect
    with browser.websocket_connect("/ws/network") as ws:
        assert "engine_running" in ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with browser.websocket_connect("/ws/network", headers={"origin": "https://ailleurs.example"}) as ws:
            ws.receive_json()
