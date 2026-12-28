import sqlite3
import subprocess
import sys
from datetime import timedelta
from types import SimpleNamespace

from app import engine
from app.core.clock import utcnow
from app.core.scheduler import next_run
from app.db.models import EngineState
from app.db.session import write_tx
from app.events import store
from app.services import ip_monitor


def test_restart_does_not_postpone_a_late_scan():
    now = utcnow()
    week = 604800
    assert next_run(None, week, now) == now
    assert next_run(now - timedelta(days=8), week, now) == now
    assert next_run(now - timedelta(days=6), week, now) == now + timedelta(days=1)
    # Horloge reculée : la dernière analyse semble être dans le futur.
    assert next_run(now + timedelta(days=900), week, now) <= now + timedelta(days=7)


def test_interruption_is_journaled(http):
    with write_tx() as db:
        state = db.get(EngineState, 1)
        state.heartbeat, state.clean_stop = utcnow() - timedelta(hours=2), False
    assert engine._announce_start()
    event = store.search(limit=1, category="engine")[0][0]
    assert event["action"] == "started_after_gap" and event["details"]["blind_seconds"] >= 7200


def test_health_reports_what_is_not_watched(http, admin, watch, tmp_path):
    from app.db.models import MonitoredFile
    item = watch("file", tmp_path / "f")
    with write_tx() as db:
        db.get(MonitoredFile, item.id).last_scan = utcnow() - timedelta(days=30)
    health = http.get("/api/engine/health", headers=admin).json()
    assert not health["ok"] and item.id in [o["id"] for o in health["overdue"]]
    item.scan()
    assert item.id not in [o["id"] for o in engine.health()["overdue"]]


def test_ip_is_compared_as_an_address(monkeypatch):
    def conn(ip):
        return SimpleNamespace(raddr=SimpleNamespace(ip=ip, port=443), laddr=None, status="ESTABLISHED")
    monkeypatch.setattr(ip_monitor, "net_connections", lambda: [conn("10.0.0.15"), conn("::ffff:10.0.0.9")])
    assert not ip_monitor.connections_with("10.0.0.1")
    assert ip_monitor.connections_with("10.0.0.15")
    assert ip_monitor.connections_with("10.0.0.9")


def test_ip_transitions(http, admin, monkeypatch):
    found = []
    monkeypatch.setattr(ip_monitor, "connections_with", lambda ip: found)
    assert http.post("/api/monitoring/ips", headers=admin, json={"ip": "-c 99"}).status_code == 422
    item = http.post("/api/monitoring/ips", headers=admin,
                     json={"ip": "10.9.8.7", "frequency": "weekly"}).json()
    ip_monitor.scan_ip(item["id"])
    found = [{"status": "ESTABLISHED", "local_port": 1, "remote_port": 2}]
    ip_monitor.scan_ip(item["id"])
    ip_monitor.scan_ip(item["id"])
    found = []
    ip_monitor.scan_ip(item["id"])
    events, _ = store.search(kind="ip", item_id=item["id"], category="ip")
    assert [e["action"] for e in events] == ["disconnected", "connected"]


LEGACY = """
CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR NOT NULL UNIQUE, email VARCHAR NOT NULL UNIQUE,
  password_hash VARCHAR NOT NULL, is_active BOOLEAN NOT NULL, is_admin BOOLEAN NOT NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME);
CREATE TABLE monitored_files (id INTEGER PRIMARY KEY, path VARCHAR NOT NULL UNIQUE, frequency VARCHAR(8) NOT NULL,
  status VARCHAR(7) NOT NULL, baseline_hash VARCHAR, current_hash VARCHAR, last_scan DATETIME,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME);
CREATE TABLE monitored_folders (id INTEGER PRIMARY KEY, path VARCHAR NOT NULL UNIQUE, frequency VARCHAR(8) NOT NULL,
  status VARCHAR(7) NOT NULL, folder_hash VARCHAR, file_count INTEGER, last_scan DATETIME,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME);
CREATE TABLE monitored_ips (id INTEGER PRIMARY KEY, ip VARCHAR NOT NULL UNIQUE, hostname VARCHAR,
  frequency VARCHAR(8) NOT NULL, status VARCHAR(7) NOT NULL, last_status JSON, last_scan DATETIME,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME);
INSERT INTO users (username, email, password_hash, is_active, is_admin) VALUES ('old', 'old@local', 'x', 1, 1);
INSERT INTO monitored_ips (ip, frequency, status, last_status) VALUES ('10.0.0.1', 'hourly', 'active', '"{\\"is_active\\": false}"');
"""

UPGRADE = """
import json
from app.db.migrations import migrate
from app.integrity import scanner, audit
from app.services.ip_monitor import scan_ip
from app.db.session import read_tx
migrate(); migrate()
for kind in ("file", "folder"):
    for i in (1, 2):
        scanner.scan(kind, i)
scan_ip(1)
out = {}
with read_tx() as db:
    for kind, model in scanner.MODELS.items():
        for item in db.query(model):
            out[f"{kind}{item.id}"] = [item.integrity, item.original_hash, item.reference_version]
        # Le même chemin peut désormais être surveillé sur une seconde machine.
        db.add(model(path=item.path, agent_id="autre"))
        db.flush()
out["ok"] = audit.verify_all()["ok"]
print(json.dumps(out))
"""


def test_upgrade_from_2_0(tmp_path):
    """Une base 2.0 est reprise sans perte ; ses empreintes deviennent la référence d'origine."""
    import hashlib
    import json

    def sha(text):
        return hashlib.sha256(text.encode()).hexdigest()

    for name in ("same", "moved"):
        (tmp_path / name).write_text(name)
        (tmp_path / f"d_{name}").mkdir()
        (tmp_path / f"d_{name}" / "x").write_text(name)
    (tmp_path / "data").mkdir()
    db = sqlite3.connect(tmp_path / "data" / "hids.db")
    db.executescript(LEGACY)
    for i, (name, content) in enumerate((("same", "same"), ("moved", "avant")), 1):
        db.execute("INSERT INTO monitored_files (id, path, frequency, status, baseline_hash) VALUES (?,?,?,?,?)",
                   (i, str(tmp_path / name), "hourly", "active", sha(content)))
        db.execute("INSERT INTO monitored_folders (id, path, frequency, status, folder_hash) VALUES (?,?,?,?,?)",
                   (i, str(tmp_path / f"d_{name}"), "hourly", "active", sha(sha(content))))
    db.commit()
    db.close()
    result = subprocess.run([sys.executable, "-c", UPGRADE], capture_output=True, text=True, env={
        "JWT_SECRET": "z" * 40, "PYTHONPATH": ".", "HIDS_DATA_DIR": str(tmp_path / "data"),
        "HIDS_LOG_DIR": str(tmp_path / "logs"), "DATABASE_URL": f"sqlite:///{tmp_path}/data/hids.db"})
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout.splitlines()[-1])
    assert out == {
        "file1": ["ok", sha("same"), 2], "file2": ["changed", sha("avant"), 1],
        "folder1": ["ok", sha(sha("same")), 2], "folder2": ["changed", sha(sha("avant")), 1], "ok": True}
