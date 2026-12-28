"""Surveiller la machine depuis un conteneur : la racine de la machine est montée ailleurs."""
import os

import pytest

from app.core.config import settings
from app.integrity import fingerprint, hostfs
from app.services import connections


@pytest.fixture()
def host(tmp_path, monkeypatch):
    """Fausse machine montée sur `root`, à côté d'un « conteneur » qu'elle ne doit pas atteindre."""
    root = tmp_path / "host"
    (root / "etc").mkdir(parents=True)
    monkeypatch.setattr(settings, "HOST_ROOT", str(root))
    monkeypatch.setattr(hostfs, "_mount_points", lambda: {"/", str(root)})
    return root


def test_paths_are_those_of_the_host(watch, host):
    (host / "etc/passwd").write_text("v1")
    item = watch("file", "/etc/passwd")
    (host / "etc/passwd").write_text("v2")
    item.scan()
    event = item.events("modified")[0]
    assert event["target"]["path"] == "/etc/passwd"
    assert str(host) not in str(event)
    assert event["techniques"]  # reconnu comme sensible


def test_absolute_links_stay_on_the_host(host, tmp_path):
    outside = tmp_path / "secret-du-conteneur"
    outside.write_text("conteneur")
    (host / "real").mkdir()
    (host / "real/f").write_text("machine")
    (host / "abs").symlink_to("/real")
    (host / "etc/f").symlink_to("/abs/f")
    (host / "etc/up").symlink_to("../../../../real/f")
    (host / "etc/out").symlink_to(outside)
    expected = fingerprint.content_hash(fingerprint.observe_file("/real/f"))
    for path in ("/abs/f", "/etc/f", "/etc/up"):
        assert fingerprint.content_hash(fingerprint.observe_file(path)) == expected, path
    assert fingerprint.observe_file("/etc/out")[fingerprint.TARGET] == {"t": "absent"}
    assert fingerprint.observe_folder("/abs")["f"]["t"] == "file"


def test_link_loop_ends(host):
    (host / "a").symlink_to("/b")
    (host / "b").symlink_to("/a")
    assert fingerprint.observe_file("/a")[fingerprint.ROOT]["t"] == "link"


def test_missing_mount_is_an_error_not_an_absence(watch, host, monkeypatch):
    (host / "etc/shadow").write_text("v1")
    item = watch("file", "/etc/shadow")
    monkeypatch.setattr(hostfs, "_mount_points", lambda: {"/"})
    (host / "etc/shadow").unlink()
    item.scan()
    assert item.get()["integrity"] == "error"
    assert not item.events("deleted")
    with pytest.raises(RuntimeError, match="Rien n'est monté"):
        hostfs.check_ready()


def test_partial_mount_covers_only_itself(http, admin, host, monkeypatch):
    monkeypatch.setattr(hostfs, "_mount_points", lambda: {"/", str(host / "etc")})
    hostfs.check_ready()
    assert fingerprint.observe_file("/etc/absent")[fingerprint.ROOT] == {"t": "absent"}
    response = http.post("/api/monitoring/folders", headers=admin, json={"path": "/var/www"})
    assert response.status_code == 400
    assert "/var/www n'est pas monté" in response.json()["detail"]


def test_file_mounted_alone_is_refused(host, monkeypatch):
    (host / "etc/passwd").write_text("v1")
    monkeypatch.setattr(hostfs, "_mount_points", lambda: {"/", str(host / "etc/passwd")})
    with pytest.raises(fingerprint.ScanError, match="monté seul"):
        fingerprint.observe_file("/etc/passwd")


def test_own_data_seen_through_the_host_is_skipped(http, admin, host, monkeypatch):
    (host / "var/hids/data").mkdir(parents=True)
    (host / "var/hids/data/hids.db").write_text("x")
    # Même dossier, deux chemins : celui du conteneur et celui de la machine.
    monkeypatch.setattr(settings, "DATA_DIR", host / "var/hids/data")
    (host / "var/alias").symlink_to("/var/hids/data")
    assert set(fingerprint.observe_folder("/var/hids")) == {fingerprint.ROOT}
    for path in ("/var/hids/data", "/var/alias"):
        assert http.post("/api/monitoring/folders", headers=admin, json={"path": path}).status_code == 400


def test_virtual_filesystems_of_the_host_are_skipped(host):
    (host / "proc/1").mkdir(parents=True)
    assert "proc" not in fingerprint.observe_folder("/")


def test_browser_shows_host_paths(http, admin, host, monkeypatch):
    from app.api import fs
    monkeypatch.setattr(fs, "ALLOWED_ROOTS", [fs.Path("/etc")])
    (host / "etc/ssh").mkdir()
    (host / "etc/leak").symlink_to("/var")
    body = http.get("/api/fs/list?path=/etc", headers=admin).json()
    assert body == {"cwd": "/etc", "items": [{"name": "ssh", "path": "/etc/ssh", "type": "dir"}]}
    assert http.get("/api/fs/list?path=/etc/leak", headers=admin).status_code == 403


def test_host_name_and_network(host):
    assert hostfs.hostname() is None
    (host / "etc/hostname").write_text("srv-web-01\n")
    assert hostfs.hostname() == "srv-web-01"
    with pytest.raises(OSError, match="réseau de la machine"):
        connections.net_connections()


@pytest.mark.skipif(not os.path.exists(hostfs.MOUNTINFO), reason="Linux seulement")
def test_mount_points_are_read_from_the_kernel():
    assert "/" in hostfs._mount_points()
