import json
import sqlite3
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.audit_key import seal
from app.core.clock import utcnow
from app.db.models import EngineState
from app.db.session import engine, read_tx, write_tx
from app.events import store
from app.integrity import audit


def add(n=1):
    for i in range(n):
        store.emit(category="engine", action="test", severity="info", message=f"événement {i}")


def raw(home, *statements):
    """Écrit dans la base comme le ferait un attaquant, triggers retirés."""
    db = sqlite3.connect(home / "data" / "hids.db", timeout=30)
    triggers = db.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
    for name, _ in triggers:
        db.execute(f"DROP TRIGGER {name}")
    for statement, args in statements:
        db.execute(statement, args)
    for _, sql in triggers:
        db.execute(sql)
    db.commit()
    db.close()


@pytest.mark.parametrize("statement", [
    "DELETE FROM events", "UPDATE events SET severity = 0",
    "DELETE FROM baselines", "UPDATE baselines SET signature = 'x'",
])
def test_database_refuses_to_rewrite_history(watch, tmp_path, statement):
    watch("file", tmp_path / "absent")
    with pytest.raises(DBAPIError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text(statement))


def test_editing_an_event_is_detected(http, home):
    add(3)
    assert store.verify()["ok"]
    with read_tx() as db:
        seq = db.get(EngineState, 1).head_seq - 1
        body = db.execute(text("SELECT body FROM events WHERE seq = :s"), {"s": seq}).scalar()
    raw(home, ("UPDATE events SET body = ? WHERE seq = ?", (body.replace("engine", "file"), seq)))
    result = store.verify()
    assert not result["ok"] and str(seq) in result["error"]
    raw(home, ("UPDATE events SET body = ? WHERE seq = ?", (body, seq)))
    assert store.verify()["ok"]


@pytest.mark.parametrize("offset", [0, 1])
def test_removing_an_event_is_detected(http, home, offset):
    add(3)
    with read_tx() as db:
        seq = db.get(EngineState, 1).head_seq - offset
        row = db.execute(text("SELECT * FROM events WHERE seq = :s"), {"s": seq}).one()
    raw(home, ("DELETE FROM events WHERE seq = ?", (seq,)))
    assert not store.verify()["ok"]
    raw(home, (f"INSERT INTO events VALUES ({','.join('?' * len(row))})", tuple(row)))
    assert store.verify()["ok"]


def test_replacing_a_reference_is_detected(watch, home, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    author = item.get("/history")["references"][0]["created_by"]
    raw(home, ("UPDATE baselines SET created_by = 'mallory' WHERE kind = 'file' AND item_id = ?", (item.id,)))
    item.scan()
    state = item.get()
    assert state["integrity"] == "error" and "falsifiée" in state["last_error"]
    assert item.events("scan_failed")[-1]["severity"] == "critical"
    assert not audit.verify_all()["ok"]
    raw(home, ("UPDATE baselines SET created_by = ? WHERE kind = 'file' AND item_id = ?", (author, item.id)))
    assert audit.verify_all()["ok"]


def test_erasing_a_reference_does_not_create_a_new_one(watch, home, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    db = sqlite3.connect(home / "data" / "hids.db")
    row = db.execute("SELECT * FROM baselines WHERE kind='file' AND item_id=?", (item.id,)).fetchone()
    db.close()
    raw(home, ("DELETE FROM baselines WHERE kind = 'file' AND item_id = ?", (item.id,)),
        ("UPDATE monitored_files SET reference_version = 0 WHERE id = ?", (item.id,)))
    item.scan()
    assert item.get()["integrity"] == "error"
    raw(home, (f"INSERT INTO baselines VALUES ({','.join('?' * len(row))})", row),
        ("UPDATE monitored_files SET reference_version = 1 WHERE id = ?", (item.id,)))


def test_retention_bounds_the_table_and_keeps_the_chain(http, home, monkeypatch):
    add(30)
    monkeypatch.setattr(store.settings, "EVENT_MAX_ROWS", 10)
    store.prune()
    with read_tx() as db:
        count = db.execute(text("SELECT count(*) FROM events")).scalar()
    assert count <= 11  # 10, et la trace de l'archivage
    assert store.verify()["ok"]
    import gzip
    archives = sorted(store.ARCHIVE_DIR.glob("*.jsonl.gz"))
    lines = [json.loads(line) for line in gzip.open(archives[-1], "rt", encoding="utf-8")]
    body = {k: v for k, v in lines[0].items() if k != "chain"}
    assert seal("event", lines[0]["chain"]["prev"], json.dumps(body, ensure_ascii=False)) == lines[0]["chain"]["mac"]


def test_old_events_leave_but_references_stay(watch, tmp_path, monkeypatch):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    monkeypatch.setattr(store, "utcnow", lambda: utcnow() + timedelta(days=5000))
    store.prune()
    assert len(item.get("/history")["references"]) == 1
    item.scan()
    assert item.get()["integrity"] == "ok"


def test_failed_transaction_leaves_no_event(http):
    before = store.search(limit=1)[1]
    with pytest.raises(RuntimeError):
        with write_tx() as db:
            store.append(db, category="engine", action="test", severity="info", message="annulé")
            raise RuntimeError
    assert store.search(limit=1)[1] == before and store.verify()["ok"]


def test_jsonl_copy_matches_the_journal(http, home):
    event = store.emit(category="engine", action="test", severity="info", message="copie")
    last = json.loads((home / "logs" / "events.jsonl").read_text().splitlines()[-1])
    assert last["id"] == event.id and last["schema"] == "hids.event/1"
    assert last["host"]["name"] == "test-host" and last["chain"]["mac"]


def test_read_after_a_position(http, admin):
    first = store.emit(category="engine", action="test", severity="info", message="repère")
    add(3)
    items = http.get(f"/api/events?after={first.seq}&limit=2", headers=admin).json()["items"]
    assert [e["seq"] for e in items] == [first.seq + 1, first.seq + 2]


def test_activity_counts_every_event(http, admin):
    before = sum(i["count"] for i in http.get("/api/events/activity", headers=admin).json()["items"])
    store.emit(category="engine", action="heartbeat", severity="critical", message="essai")
    items = http.get("/api/events/activity?days=1", headers=admin).json()["items"]
    assert any(i["severity"] == "critical" and i["hour"].endswith(":00:00Z") for i in items)
    after = sum(i["count"] for i in http.get("/api/events/activity", headers=admin).json()["items"])
    assert after == before + 1
