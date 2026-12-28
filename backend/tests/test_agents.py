"""Machines distantes, vues du serveur. L'agent réel est testé dans test_agent_program.py."""
import gzip
import json
from datetime import timedelta

import pytest

from app.api import agent as agent_api
from app.core.clock import iso, utcnow
from app.db.models import Agent
from app.db.session import read_tx, write_tx
from app.events import store
from app.integrity import audit, fingerprint
from app.services import agent_service

HASH = {name: name * 64 for name in "abc"}


def entry(content="a", **fields):
    return {"t": "file", "h": HASH[content], "s": 3, "m": 0o644, "u": 0, "g": 0, "ct": 1, "mt": 1, "i": 9, **fields}


def file(content="a", **fields):
    return {".": entry(content, **fields)}


@pytest.fixture(autouse=True)
def _limits(http):
    for limiter in (agent_service._refusals, agent_service._alerts, agent_service._reports):
        limiter.clear()


class FakeAgent:
    """Parle le protocole à la main, pour pouvoir aussi mal se conduire."""

    def __init__(self, http, admin, host_id=None, name=None):
        self.http, self.admin = http, admin
        invitation = http.post("/api/hosts/enroll", headers=admin, json={"host_id": host_id, "name": name})
        assert invitation.status_code == 201, invitation.text
        self.token = invitation.json()["token"]
        reply = http.post("/api/agent/enroll", json={"token": self.token, "hostname": "web-01", "os": "Debian"})
        assert reply.status_code == 201, reply.text
        self.id, self.key, self.seq = reply.json()["id"], reply.json()["key"], 0

    def raw(self, body, key=None):
        return self.http.post("/api/agent/sync", content=body, headers={"Authorization": f"Bearer {key or self.key}"})

    def sync(self, *reports, status=200, **fields):
        payload = {"protocol": 1, "version": "2.1.0", "os": "Debian", "session": "s1", "clock": iso(utcnow()),
                   "realtime": True, "last_seq": self.seq, "pending": 0, "checks": [], "reports": reports, **fields}
        reply = self.raw(gzip.compress(json.dumps(payload).encode()))
        assert reply.status_code == status, reply.text
        return reply.json()

    def report(self, item, manifest=None, **fields):
        self.seq += 1
        body = {"seq": self.seq, "kind": item["kind"], "id": item["id"], "time": iso(utcnow()), **fields}
        return {**body, "manifest": manifest} if manifest is not None else body

    def watch(self, path, kind="file"):
        reply = self.http.post(f"/api/monitoring/{kind}s", headers=self.admin, json={"path": path, "host_id": self.id})
        assert reply.status_code == 201, reply.text
        return {**reply.json(), "kind": kind}

    def get(self, item, suffix=""):
        return self.http.get(f"/api/monitoring/{item['kind']}s/{item['id']}{suffix}", headers=self.admin).json()

    def host(self):
        return self.http.get(f"/api/hosts/{self.id}", headers=self.admin).json()

    def events(self, *actions):
        items, _ = store.search(limit=1000, agent_id=self.id)
        return [e for e in reversed(items) if not actions or e["action"] in actions]


@pytest.fixture()
def agent(http, admin):
    return FakeAgent(http, admin)


def test_a_change_on_another_machine_is_judged_by_the_server(agent):
    item = agent.watch("/etc/passwd")
    assert agent.sync()["items"][0]["path"] == "/etc/passwd"
    agent.sync(agent.report(item, file("a")))
    agent.sync(agent.report(item, file("b", mt=2)))

    created, modified = agent.events("baseline_created", "modified")
    assert modified["host"] == {"id": agent.id, "name": "web-01"}
    assert modified["collector"]["name"] == "test-host" and modified["agent"]["name"] == "hids-agent"
    assert modified["severity"] == "critical" and modified["techniques"] and modified["observed_at"]
    assert (modified["original"]["hash"], modified["observed"]["hash"]) == (HASH["a"], HASH["b"])
    state = agent.get(item)
    assert (state["integrity"], state["host_id"], state["host_name"]) == ("changed", agent.id, "web-01")
    assert agent.host()["counts"]["changed"] == 1 and agent.host()["alerts_24h"] == 1
    assert audit.verify_all()["ok"]


def test_accepting_keeps_the_first_reference(http, admin, agent):
    item = agent.watch("/srv/a")
    agent.sync(agent.report(item, file("a")), agent.report(item, file("b")))
    url, seen = f"/api/monitoring/files/{item['id']}/accept", agent.get(item, "/changes")["signature"]
    agent.sync(agent.report(item, file("c")))
    body = {"signature": seen, "reason": "mise à jour"}
    assert http.post(url, headers=admin, json=body).status_code == 409  # changé depuis l'examen
    agent.sync(agent.report(item, file("b")))
    assert http.post(url, headers=admin, json=body).status_code == 200
    state = agent.get(item)
    assert (state["integrity"], state["original_hash"], state["reference_hash"]) == ("ok", HASH["a"], HASH["b"])
    assert [r["version"] for r in agent.get(item, "/history")["references"]] == [1, 2]
    agent.sync(agent.report(item, file("a")))
    assert agent.get(item)["integrity"] == "changed"


def test_same_path_on_several_machines(http, admin, tmp_path):
    first, second = FakeAgent(http, admin, name="un"), FakeAgent(http, admin, name="deux")
    path = tmp_path / "f"
    path.write_text("x")
    local = http.post("/api/monitoring/files", headers=admin, json={"path": str(path)}).json()
    items = [a.watch(str(path)) for a in (first, second)]
    assert len({local["id"], *(i["id"] for i in items)}) == 3
    again = http.post("/api/monitoring/files", headers=admin, json={"path": str(path), "host_id": first.id})
    assert again.status_code == 409

    # Un agent ne peut rien dire des éléments d'un autre, ni du serveur.
    first.sync(first.report(items[1], file("b")), first.report({**local, "kind": "file"}, file("b")))
    assert second.get(items[1])["integrity"] == "pending"
    assert http.get(f"/api/monitoring/files/{local['id']}", headers=admin).json()["current_hash"] != HASH["b"]

    def listed(host):
        return {i["id"] for i in http.get("/api/monitoring/files", headers=admin, params={"host_id": host}).json()}
    hosts = http.get("/api/hosts", headers=admin).json()
    assert hosts[0]["local"] and local["id"] in listed(hosts[0]["id"]) and items[0]["id"] not in listed(hosts[0]["id"])
    assert listed(first.id) == {items[0]["id"]}
    events = http.get("/api/events", headers=admin, params={"host_id": first.id}).json()["items"]
    assert events and {e["host"]["id"] for e in events} == {first.id}


def test_unchanged_checks_only_move_the_date(agent):
    item = agent.watch("/srv/quiet")
    agent.sync(agent.report(item, file("a")))
    before, events = agent.get(item)["last_scan"], len(agent.events())
    check = {"kind": "file", "id": item["id"], "time": iso(utcnow())}
    agent.sync(checks=[{**check, "state": fingerprint.state(file("a"))}])
    after = agent.get(item)["last_scan"]
    assert after > before and len(agent.events()) == events
    agent.sync(checks=[{**check, "time": iso(utcnow()), "state": "autre"}])
    assert agent.get(item)["last_scan"] == after


def test_scan_now_and_pause_reach_the_agent(http, admin, agent):
    item = agent.watch("/srv/a")
    first = agent.sync()
    assert first["items"][0]["active"] and agent.sync(config=first["config"])["items"] is None
    url = f"/api/monitoring/files/{item['id']}"
    assert http.post(url + "/scan-now", headers=admin).status_code == 202
    second = agent.sync(config=first["config"])
    assert second["items"][0]["scan_request"] == first["items"][0]["scan_request"] + 1
    http.patch(url + "/status", headers=admin, json={"status": "paused"})
    assert agent.sync()["items"][0]["active"] is False
    assert agent.events("status_changed")[0]["host"]["id"] == agent.id
    http.delete(url, headers=admin)
    assert agent.sync()["items"] == []


def test_lost_reports_are_seen_and_replays_ignored(agent):
    item = agent.watch("/srv/a")
    first = agent.report(item, file("a"))
    agent.sync(first)
    agent.sync(first)
    assert len(agent.events("baseline_created")) == 1
    agent.seq += 3
    assert agent.sync(agent.report(item, file("b")))["last_seq"] == 5
    assert agent.events("agent_reports_lost")[0]["details"]["count"] == 3 and agent.host()["gaps"] == 3


def test_a_cloned_identity_is_reported_once(agent):
    item = agent.watch("/srv/a")
    agent.sync(agent.report(item, file("a")), agent.report(item, file("b")))
    agent.seq = 0
    for _ in range(2):
        reply = agent.sync(agent.report(item, file("c")))
        assert reply["conflict"] and reply["last_seq"] == 2
    assert len(agent.events("agent_conflict")) == 1 and agent.get(item)["current_hash"] == HASH["b"]


def test_an_error_then_a_reading(agent):
    item = agent.watch("/srv/a")
    agent.sync(agent.report(item, file("a")), agent.report(item, error="accès impossible\n(EACCES)"))
    assert agent.get(item)["integrity"] == "error" and "\n" not in agent.get(item)["last_error"]
    assert agent.sync()["items"][0]["state"] is None  # l'agent renverra tout
    agent.sync(agent.report(item, file("a")))
    assert agent.get(item)["integrity"] == "ok"


def test_a_folder_declared_as_a_file_is_refused(agent):
    item = agent.watch("/srv/dossier")
    agent.sync(agent.report(item, {".": {"t": "dir", "m": 0o755}}))
    state = agent.get(item)
    assert state["integrity"] == "error" and "dossier" in state["last_error"] and state["reference_version"] == 0


@pytest.mark.parametrize("manifest", [
    [], {}, {"x": {"t": "file"}}, {".": {"t": "file", "h": "court"}}, {".": {"t": "file", "m": "0644"}},
    {".": {"t": "file", "inconnu": 1}}, {".": {"t": ["file"]}}, {".": {"t": "file"}, "autre": {"t": "file"}},
    {".": {"t": "file", "s": True}}, {".": {"t": "file", "x": {"autre": "00"}}}, {".": None}, None, "texte",
])
def test_malformed_readings_are_refused_not_stored(agent, manifest):
    item = agent.watch("/srv/a")
    report = agent.report(item)
    assert agent.sync({**report, "manifest": manifest})["last_seq"] == 1
    assert agent.events("agent_report_rejected") and agent.get(item)["integrity"] == "pending"


def test_paths_out_of_the_folder_are_refused(agent):
    item = agent.watch("/srv", "folder")
    root = {".": {"t": "dir"}}
    for name in ("../etc/passwd", "/etc/passwd", "a/../../b", "a\x00b", ""):
        agent_service._alerts.clear()
        agent.sync(agent.report(item, {**root, name: entry()}))
    assert len(agent.events("agent_report_rejected")) == 5
    # Un nom qui n'est pas de l'UTF-8 reste, lui, un fichier à surveiller.
    agent.sync(agent.report(item, {**root, "caf\udce9": entry()}))
    agent.sync(agent.report(item, {**root, "caf\udce9": entry("b")}))
    assert agent.get(item, "/changes")["changes"][0]["path"] == "caf\\udce9"


@pytest.mark.parametrize("payload", [
    b"pas du gzip", gzip.compress(b"[]"), gzip.compress(b"{"), gzip.compress(b"[" * 200_000), gzip.compress(b"{}")[:-6],
    gzip.compress(b"{}"), gzip.compress(json.dumps({"protocol": 1, "reports": [1]}).encode()),
    gzip.compress(json.dumps({"protocol": 1, "clock": 5}).encode()),
])
def test_unreadable_messages_are_refused(agent, payload):
    assert agent.raw(payload).status_code == 400


def test_a_compression_bomb_is_refused(agent, monkeypatch):
    monkeypatch.setattr(agent_api, "MAX_OPENED", 1_000_000)
    assert agent.raw(gzip.compress(b" " * 5_000_000)).status_code == 413
    monkeypatch.setattr(agent_api, "MAX_BODY", 1000)
    assert agent.raw(b"x" * 2000).status_code == 413


def test_a_compromised_machine_cannot_flood_the_journal(agent, monkeypatch):
    monkeypatch.setattr(agent_service._reports, "limit", 5)
    item = agent.watch("/srv/a")
    reports = [agent.report(item, file("ab"[n % 2])) for n in range(20)]
    reply = agent.sync(*reports)
    assert reply["retry_after"] > 0 and reply["last_seq"] == 4  # le démarrage a compté pour un
    agent.sync(*reports)
    assert len(agent.events("agent_flooding")) == 1 and len(agent.events("modified", "restored")) == 3
    for n in range(20):
        agent.sync(session=f"s{n}")
    assert len(agent.events("agent_started")) == 1


def test_invitations_serve_once_and_expire(http, admin, reader):
    agent = FakeAgent(http, admin)
    body = {"token": agent.token, "hostname": "pirate"}
    assert http.post("/api/agent/enroll", json=body).status_code == 401
    assert http.post("/api/hosts/enroll", headers=reader, json={}).status_code == 403

    invitation = http.post("/api/hosts/enroll", headers=admin, json={"name": "bd-01"}).json()
    listed = http.get("/api/hosts/enrollments", headers=admin).json()
    assert [e["name"] for e in listed if e["id"] == invitation["id"]] == ["bd-01"]
    assert invitation["token"] not in str(listed) and invitation["token"] in invitation["command"]
    assert http.delete(f"/api/hosts/enrollments/{invitation['id']}", headers=admin).status_code == 204
    assert http.post("/api/agent/enroll", json={"token": invitation["token"]}).status_code == 401

    _, late = agent_service.create_enrollment(None, None, -1, {"name": "root-admin"})
    assert http.post("/api/agent/enroll", json={"token": late}).status_code == 401
    refused = [e for e in store.search(limit=50)[0] if e["action"] == "agent_refused"]
    assert len(refused) == 1


def test_an_intruder_does_not_lock_out_agents_behind_the_same_address(agent):
    before = store.search(limit=1)[0][0]["seq"]
    assert {agent.raw(b"", key=f"{agent.id}.faux").status_code for _ in range(40)} == {401}
    assert [e["action"] for e in store.search(after=before)[0]] == ["agent_refused"]
    agent.sync()


def test_agent_and_user_credentials_do_not_mix(http, admin, agent):
    assert http.get("/api/hosts", headers={"Authorization": f"Bearer {agent.key}"}).status_code == 401
    assert agent.raw(b"", key=admin["Authorization"].split()[1]).status_code == 401
    with read_tx() as db:
        assert agent.key.split(".")[1] not in str(vars(db.get(Agent, agent.id)))


def test_revoking_then_reinstalling_keeps_the_references(http, admin, reader, agent):
    item = agent.watch("/etc/passwd")
    agent.sync(agent.report(item, file("a")))
    assert http.delete(f"/api/hosts/{agent.id}", headers=reader).status_code == 403
    assert http.delete(f"/api/hosts/{agent.id}", headers=admin).status_code == 204
    agent.sync(status=401)
    assert agent.host()["status"] == "revoked" and agent.get(item)["original_hash"] == HASH["a"]
    refused = http.post("/api/monitoring/files", headers=admin, json={"path": "/etc/shadow", "host_id": agent.id})
    assert refused.status_code == 400

    again = FakeAgent(http, admin, host_id=agent.id)
    assert again.id == agent.id and again.key != agent.key
    again.sync(again.report(item, file("b")))
    assert agent.get(item)["integrity"] == "changed" and agent.get(item)["original_hash"] == HASH["a"]


def test_a_silent_machine_is_an_alert(http, admin, agent, monkeypatch):
    agent.sync()

    def silent(seconds):
        with write_tx() as db:
            db.get(Agent, agent.id).last_seen = utcnow() - timedelta(seconds=seconds)
    silent(90)
    agent_service.check_presence()
    assert agent.host()["status"] == "late" and not agent.events("agent_offline")
    silent(4000)
    agent_service.check_presence()
    assert not agent.events("agent_offline")  # le serveur vient lui-même de démarrer
    monkeypatch.setattr(agent_service, "_started", utcnow() - timedelta(hours=1))
    agent_service.check_presence()
    agent_service.check_presence()
    assert [e["severity"] for e in agent.events("agent_offline")] == ["high"]
    health = http.get("/api/engine/health", headers=admin).json()
    assert "web-01" in health["agents_offline"] and not any(h["target"] == "/srv/a" for h in health["overdue"])
    agent.sync()
    assert agent.events("agent_online") and agent.host()["status"] == "online"


def test_a_wrong_clock_does_not_date_events_in_the_future(agent):
    item, ahead = agent.watch("/srv/a"), utcnow() + timedelta(hours=5)
    agent.sync(agent.report(item, file("a"), time=iso(ahead - timedelta(minutes=10))), clock=iso(ahead))
    seen = agent.events("baseline_created")[0]["observed_at"]
    assert iso(utcnow() - timedelta(minutes=11)) < seen < iso(utcnow() - timedelta(minutes=9))
    assert agent.host()["clock_skew"] in (17999, 18000)


def test_windows_paths_follow_windows_rules(http, admin, agent):
    with write_tx() as db:
        db.get(Agent, agent.id).windows = True
    assert agent.watch("C:/Windows/System32/drivers/etc/hosts")["path"] == "C:\\Windows\\System32\\drivers\\etc\\hosts"
    bad = http.post("/api/monitoring/files", headers=admin, json={"path": "/etc/passwd", "host_id": agent.id})
    assert bad.status_code == 400


def test_moving_an_item_to_another_machine_breaks_its_seal(http, admin, agent):
    from sqlalchemy import text
    other, item = FakeAgent(http, admin), agent.watch("/srv/sealed")
    agent.sync(agent.report(item, file("a")))

    def move(target):
        with write_tx() as db:
            db.execute(text("UPDATE monitored_files SET agent_id = :a WHERE id = :i"), {"a": target, "i": item["id"]})
    for target in (other.id, "inconnue"):
        move(target)
        assert not audit.verify_all()["ok"]
        for path in ("/api/hosts", "/api/monitoring/files", "/api/reports"):
            assert http.get(path, headers=admin).status_code == 200
    move(agent.id)
    assert audit.verify_all()["ok"]


def test_renaming(http, admin, agent):
    url = f"/api/hosts/{agent.id}"
    assert http.patch(url, headers=admin, json={"name": " bd-01 "}).json()["name"] == "bd-01"
    assert http.patch(url, headers=admin, json={"name": "a\nb"}).status_code == 422
    assert http.get("/api/hosts/inconnue", headers=admin).status_code == 404
    local = http.get("/api/hosts", headers=admin).json()[0]["id"]
    assert http.delete(f"/api/hosts/{local}", headers=admin).status_code == 400


def test_exported_copy_is_compared_by_collector(agent):
    from app.export import compare, formats
    item = agent.watch("/srv/a")
    agent.sync(agent.report(item, file("a")))
    event = store.read_after(agent.events("baseline_created")[0]["seq"] - 1, 1)[0][0]
    for exported in (event, formats.to_ecs(event)):
        host, seq, mac = next(compare.read_copy([json.dumps(exported)]))
        assert (host, seq, mac) == (event["collector"]["id"], event["seq"], event["chain"]["mac"])
    assert formats.to_ecs(event)["host"]["name"] == "web-01"


def test_activity_of_one_machine(http, admin, agent):
    def total(**params):
        response = http.get("/api/events/activity", headers=admin, params=params)
        return sum(i["count"] for i in response.json()["items"])

    local = next(h["id"] for h in http.get("/api/hosts", headers=admin).json() if h["local"])
    before, mine = total(), total(host_id=agent.id)
    assert 0 < mine < before
    assert total(host_id=local) < before
    assert total(host_id="inconnue") == 0


def test_report_of_one_machine(http, admin, agent):
    item = agent.watch("/etc/passwd")
    agent.sync(agent.report(item, file("a")))
    agent.sync(agent.report(item, file("b", mt=2)))

    def files(**params):
        report = http.get("/api/reports", headers=admin, params=params).json()
        return {i["host_id"] for i in report["inventory"]["files"]}, {e["host"]["id"] for e in report["events"]}

    items, hosts = files(host_id=agent.id)
    assert items == {agent.id} and hosts == {agent.id}
    assert agent.id in files()[0]
    assert files(host_id="inconnue") == (set(), set())
