import contextlib
import json
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import text

from app.db.models import EngineState, ExportState
from app.db.session import read_tx, write_tx
from app.events import store
from app.export import compare, config, delivery, formats, transports
from app.export.transports import DeliveryError

HASHES = {"original": "a" * 64, "reference": "b" * 64, "observed": "c" * 64}


def emit(message="événement", severity="info", action="test", **fields):
    return store.emit(category=fields.pop("category", "engine"), action=action, severity=severity,
                      message=message, **fields)


def file_event(path="/etc/ssh/sshd_config", **fields):
    event = emit(
        category="file", action="modified", severity="critical", message=f"Le fichier {path} a changé",
        target={"kind": "file", "id": 1, "path": path},
        **{k: {"hash": v} for k, v in HASHES.items()},
        changes=[{"path": ".", "change": "modified", "fields": ["content"],
                  "before": {"content": "b" * 64, "size": 1}, "after": {"content": "c" * 64, "size": 2, "mode": "0644", "uid": 0}}],
        techniques=[{"id": "T1098.004", "name": "Account Manipulation: SSH Authorized Keys"}], **fields)
    return store.read_after(event.seq - 1, 1)[0][0]


def head():
    with read_tx() as db:
        return db.get(EngineState, 1).head_seq


# --- récepteurs ---

class Collector:
    """Récepteur syslog TCP ou TLS, qui lit jusqu'à la fermeture."""

    def __init__(self, context=None, rude=False):
        self.data, self.context, self.rude = b"", context, rude
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            try:
                if self.rude:  # coupe sans avoir lu
                    time.sleep(0.1)
                    conn.close()
                    continue
                if self.context:
                    conn = self.context.wrap_socket(conn, server_side=True)
                while chunk := conn.recv(65536):
                    self.data += chunk
            except OSError:
                pass
            finally:
                conn.close()

    def messages(self):
        out, rest = [], self.data
        while rest:
            size, rest = rest.split(b" ", 1)
            out.append(rest[:int(size)].decode())
            rest = rest[int(size):]
        return out


def test_a_silent_refusal_in_tls_13_is_noticed(http, certs):
    """rsyslog et syslog-ng ferment sans alerte quand le certificat client leur déplaît."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certs / "good.pem", certs / "good.key")
    server = socket.create_server(("127.0.0.1", 0))

    def refuse():
        with contextlib.suppress(OSError), context.wrap_socket(server.accept()[0], server_side=True) as conn:
            conn.unwrap()

    threading.Thread(target=refuse, daemon=True).start()
    destination = syslog(server.getsockname()[1], protocol="tls", ca_file=certs / "ca.pem", tls_version="1.3")
    with pytest.raises(DeliveryError):
        transports.build(destination).send([file_event()])


class Web:
    """Serveur HTTP dont `reply(requête)` rend (statut, corps)."""

    def __init__(self, reply=lambda r: (200, {})):
        self.requests, self.reply = [], reply
        web = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                request = {"path": self.path, "body": body, "headers": self.headers}
                web.requests.append(request)
                status, answer = web.reply(request)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(answer).encode())

            def log_message(self, *_):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture()
def web():
    created = []

    def make(*args):
        created.append(Web(*args))
        return created[-1]
    yield make
    for server in created:
        server.server.shutdown()
        server.server.server_close()


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("SIEM_TOKEN", "s3cret")


def make(**values):
    return config.ExportConfig.model_validate({"destinations": [{"name": "siem", **values}]}).destinations[0]


def syslog(port, **values):
    return make(**{"type": "syslog", "host": "127.0.0.1", "port": port, "protocol": "tcp", "timeout": 2, **values})


@pytest.fixture()
def worker(http):
    """Destination inscrite, dont les lots partent à la demande."""
    names = []

    def _worker(destination, start_at=None):
        with write_tx() as db:
            db.merge(ExportState(name=destination.name, target=destination.target, status="active",
                                 cursor=head() if start_at is None else start_at,
                                 sent=0, refused=0, lost=0, alerted=False))
        names.append(destination.name)
        return delivery.Worker(destination)
    yield _worker
    with write_tx() as db:
        for name in set(names):
            db.delete(db.get(ExportState, name))


def state(name="siem"):
    with read_tx() as db:
        return db.get(ExportState, name)


def last(action):
    return next(e for e in store.search(limit=50)[0] if e["action"] == action)


# --- formats ---

def test_ecs_maps_a_file_change(http):
    out = formats.to_ecs(file_event(actor={"type": "user", "name": "alice", "ip": "10.0.0.9"}))
    assert out["event"]["kind"] == "alert" and out["event"]["category"] == ["file"] and out["event"]["type"] == ["change"]
    assert out["file"]["name"] == "sshd_config" and out["file"]["hash"]["sha256"] == HASHES["observed"]
    assert out["threat"]["technique"]["id"] == ["T1098"]
    assert out["threat"]["technique"]["subtechnique"] == {"id": ["T1098.004"], "name": ["SSH Authorized Keys"]}
    assert out["related"] == {"hash": sorted(HASHES.values()), "ip": ["10.0.0.9"], "user": ["alice"]}
    assert out["hids"]["chain"]["mac"] and out["hids"]["original"]["hash"] == HASHES["original"]


def test_ecs_never_puts_text_in_an_ip_field(http):
    out = formats.to_ecs(file_event(actor={"type": "anonymous", "ip": "testclient"}))
    assert out["source"] == {"address": "testclient"} and "ip" not in out["related"]


def test_a_file_name_cannot_forge_a_cef_field_or_a_second_event(http):
    evil = "/tmp/a|b=c\\ suser=root\nCEF:0|x|y|1|z|w|1|act=ok"
    line = formats.to_cef(file_event(evil))
    assert "\n" not in line
    # Aucun « = » du nom n'est resté actif.
    keys = re.findall(r"(?:^| )([A-Za-z0-9]+)(?<!\\)=", line.split("|", 7)[7])
    assert keys.count("suser") == 0 and keys.count("act") == 1
    assert "a|b\\=c\\\\ suser\\=root" in line


def test_a_file_name_cannot_forge_a_leef_field(http):
    line = formats.to_leef(file_event("/tmp/x\tsev=1\r\nLEEF:1.0|"))
    fields = [f.split("=", 1) for f in line.split("|", 5)[5].split("\t")]
    assert "\n" not in line and "\r" not in line
    assert [v for k, v in fields if k == "sev"] == ["10"]


def test_large_events_are_lightened_not_cut(http):
    seq = emit(changes=[{"path": f"f{i}" + "x" * 300, "change": "added", "fields": []} for i in range(50)]).seq
    event = store.read_after(seq - 1, 1)[0][0]
    data = transports.build(syslog(1, max_bytes=2048)).encode(event)
    parsed = json.loads(data[data.index(b"{"):])
    assert len(data) <= 2048 and len(parsed["changes"]) < 50 and parsed["changes_total"] == 50
    assert parsed["chain"] == event["chain"]


@pytest.mark.parametrize("fmt", ["json", "ecs", "cef", "leef"])
def test_the_worst_event_still_fits(http, fmt):
    event = file_event("/" + "é" * 3000, details={"error": "é" * 5000})
    data = transports.build(syslog(1, max_bytes=8192, format=fmt)).encode(event)
    assert len(data) <= 8192


def test_syslog_headers(http):
    event = file_event()
    modern = transports.build(syslog(1)).encode(event).decode()
    assert modern.startswith(f"<130>1 {event['time']} test-host hids - modified - {{")
    old = transports.build(syslog(1, header="rfc3164", facility="auth")).encode(event).decode()
    assert re.match(r"<34>[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d test-host hids: \{", old)
    cef = transports.build(syslog(1, header="rfc3164", format="cef")).encode(event).decode()
    assert " test-host CEF:0|HIDS-Web|" in cef
    assert json.loads(transports.build(syslog(1, header="none")).encode(event)) == event


# --- configuration ---

@pytest.mark.parametrize("values, message", [
    ({"type": "webhook", "url": "https://user:pw@siem/x"}, "identifiants"),
    ({"type": "webhook", "url": "http://siem/x", "secret_env": "SIEM_TOKEN"}, "en clair"),
    ({"type": "webhook", "url": "https://siem/x", "secret_env": "ABSENT"}, "secret vide"),
    ({"type": "webhook", "url": "https://siem/x", "secret": "hunter2"}, "Extra inputs"),
    ({"type": "splunk", "url": "https://siem:8088"}, "jeton"),
    ({"type": "syslog", "host": "siem", "port": 6514, "ca_file": "/absent.pem"}, "certificats"),
    ({"type": "syslog", "host": "siem", "port": 514, "protocol": "tcp", "ca_file": "/x"}, "TLS"),
])
def test_bad_settings_are_refused_without_echoing_them(tmp_path, monkeypatch, values, message):
    path = tmp_path / "export.json"
    path.write_text(json.dumps({"destinations": [{"name": "siem", **values}]}))
    monkeypatch.setattr(config.settings, "EXPORT_FILE", path)
    with pytest.raises(config.ConfigError, match=message) as error:
        config.load()
    assert "hunter2" not in str(error.value) and "user:pw" not in str(error.value)


def test_a_missing_file_is_an_error_only_when_asked_for(tmp_path, monkeypatch):
    assert config.load().destinations == []
    monkeypatch.setattr(config.settings, "EXPORT_FILE", tmp_path / "absent.json")
    with pytest.raises(config.ConfigError):
        config.load()


def test_changing_destinations_leaves_a_trace(http):
    def register(*destinations):
        delivery._register(config.ExportConfig.model_validate({"destinations": list(destinations)}))
        return last("export_changed")

    siem = {"name": "trace", "type": "syslog", "host": "siem", "port": 514, "protocol": "udp"}
    assert register(siem)["severity"] == "info"
    muted = register({**siem, "min_severity": "critical"})
    assert muted["severity"] == "medium" and "min_severity=critical" in muted["details"]["changed"][0]
    cursor = state("trace").cursor
    removed = register()
    assert removed["severity"] == "medium" and removed["details"]["removed"]
    assert register() == removed
    register(siem)
    assert state("trace").cursor == cursor  # une destination qui revient reprend où elle en était
    register()


# --- livraison ---

def test_syslog_delivers_in_order_and_resumes(worker):
    collector = Collector()
    w = worker(syslog(collector.port))
    first = [emit(f"n{i}").seq for i in range(3)]
    assert w.step() and not w.step()
    later = emit("suite").seq
    w.step()
    time.sleep(0.1)
    seqs = [json.loads(m[m.index("{"):])["seq"] for m in collector.messages()]
    assert seqs == [*first, later] and state().cursor == later


def test_a_receiver_that_hangs_up_loses_nothing(worker):
    rude = Collector(rude=True)
    w = worker(syslog(rude.port))
    before = state().cursor
    emit("perdu ?")
    with pytest.raises(DeliveryError):
        w.step()
    assert state().cursor == before


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("openssl absent")
    folder = tmp_path_factory.mktemp("certs")

    def run(*args):
        subprocess.run(["openssl", *args], check=True, capture_output=True, cwd=folder)
    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=ca", "-days", "2")
    for name, san in (("good", "IP:127.0.0.1"), ("other", "DNS:other.example")):
        (folder / "ext").write_text(f"subjectAltName={san}\nauthorityKeyIdentifier=keyid\n")
        run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{name}.key", "-out", f"{name}.csr", "-subj", f"/CN={name}")
        run("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-out", f"{name}.pem", "-days", "2", "-extfile", "ext")
    return folder


def tls_server(certs, name, client_ca=False):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certs / f"{name}.pem", certs / f"{name}.key")
    if client_ca:
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(certs / "ca.pem")
    return Collector(context)


def test_tls_checks_the_receiver(http, certs):
    event = file_event()
    good = tls_server(certs, "good")
    transports.build(syslog(good.port, protocol="tls", ca_file=certs / "ca.pem")).send([event])
    time.sleep(0.1)
    assert len(good.messages()) == 1
    for server, ca in ((tls_server(certs, "other"), certs / "ca.pem"), (good, None)):
        with pytest.raises(DeliveryError, match="CERTIFICATE_VERIFY_FAILED"):
            transports.build(syslog(server.port, protocol="tls", ca_file=ca)).send([event])


@pytest.mark.parametrize("version", ["1.2", "1.3"])
def test_tls_client_certificate(http, certs, version):
    event = file_event()
    server = tls_server(certs, "good", client_ca=True)
    options = {"protocol": "tls", "ca_file": certs / "ca.pem", "tls_version": version}
    with pytest.raises(DeliveryError):
        transports.build(syslog(server.port, **options)).send([event])
    transports.build(syslog(server.port, **options, cert_file=certs / "good.pem", key_file=certs / "good.key")).send([event])
    time.sleep(0.1)
    assert len(server.messages()) == 1


def test_elastic_sets_aside_only_what_is_refused(worker, web):
    def reply(request):
        lines = [json.loads(line) for line in request["body"].splitlines()]
        items = [{"create": {"status": 400, "error": {"reason": "mapping"}} if "poison" in doc["message"]
                  else {"create": {"status": 409 if "déjà" in doc["message"] else 201}}["create"]} for doc in lines[1::2]]
        return 200, {"errors": True, "items": items}

    server = web(reply)
    w = worker(make(type="elastic", url=server.url, secret_env="SIEM_TOKEN"))
    poison = emit("poison").seq
    with pytest.raises(DeliveryError, match="mapping"):  # seul, rien ne dit que c'est lui le fautif
        w.step()
    emit("déjà reçu")
    w.step()
    assert state().refused == 1 and state().sent == 1
    report = last("export_refused")
    assert report["details"]["sequences"] == [poison] and "mapping" in report["details"]["error"]
    request = server.requests[-1]
    assert request["path"].startswith("/logs-hids.events-default/_bulk")
    assert request["headers"]["Authorization"] == "ApiKey s3cret"


def test_a_busy_elastic_is_retried(worker, web):
    w = worker(make(type="elastic", url=web(lambda r: (200, {"items": [{"create": {"status": 429}}]})).url))
    before = state().cursor
    emit()
    with pytest.raises(DeliveryError, match="429"):
        w.step()
    assert state().cursor == before and state().refused == 0


def test_splunk_blames_the_settings_or_the_event(worker, web):
    code = {"value": 7}
    server = web(lambda r: (400, {"code": code["value"]}) if "mauvais" in r["body"] else (200, {"code": 0}))
    w = worker(make(type="splunk", url=server.url, secret_env="SIEM_TOKEN", index="security"))
    emit("mauvais")
    emit("bon")
    with pytest.raises(DeliveryError, match="400"):  # index inconnu : à corriger dans Splunk
        w.step()
    code["value"] = 6
    w.step()
    assert state().refused == 1 and state().sent == 1
    sent = json.loads(server.requests[-1]["body"])
    assert sent["index"] == "security" and sent["event"]["message"] == "bon" and isinstance(sent["time"], float)
    assert server.requests[-1]["headers"]["Authorization"] == "Splunk s3cret"


def test_webhook_does_not_follow_redirects(worker, web):
    w = worker(make(type="webhook", url=web(lambda r: (307, {})).url, secret_env="SIEM_TOKEN"))
    emit()
    with pytest.raises(DeliveryError, match="307"):
        w.step()


def test_min_severity_keeps_heartbeats(worker, web):
    server = web()
    w = worker(make(type="webhook", url=server.url, min_severity="high"))
    emit("détail")
    emit("grave", severity="high")
    emit("vivant", action="heartbeat")
    end = head()
    w.step()
    assert [e["message"] for e in json.loads(server.requests[0]["body"])] == ["grave", "vivant"]
    assert state().cursor == end


def test_archived_events_are_still_sent(worker, web, monkeypatch):
    server = web()
    w = worker(make(type="webhook", url=server.url, batch=7))
    start = state().cursor
    for _ in range(30):
        emit()
    monkeypatch.setattr(store.settings, "EVENT_MAX_ROWS", 10)
    store.prune()
    while w.step():
        pass
    seqs = [e["seq"] for r in server.requests for e in json.loads(r["body"])]
    assert seqs == list(range(start + 1, head() + 1)) and state().lost == 0


def test_erased_archives_are_reported(worker, web, monkeypatch):
    server = web()
    w = worker(make(type="webhook", url=server.url))
    for _ in range(30):
        emit()
    monkeypatch.setattr(store.settings, "EVENT_MAX_ROWS", 10)
    store.prune()
    for archive in store.ARCHIVE_DIR.glob("*.gz"):
        archive.unlink()
    while w.step():
        pass
    assert state().lost >= 20
    assert last("export_lost")["details"]["count"] == state().lost
    seqs = [e["seq"] for r in server.requests for e in json.loads(r["body"])]
    assert seqs == list(range(seqs[0], head() + 1))


def test_a_long_outage_alerts_once_then_clears(worker, web, monkeypatch):
    status = {"value": 503}
    w = worker(make(type="webhook", url=web(lambda r: (status["value"], {})).url))
    emit()

    def fail():
        with pytest.raises(DeliveryError) as error:
            w.step()
        w._failed(str(error.value))

    fail()
    before = head()
    later = delivery.utcnow() + timedelta(seconds=delivery.ALERT_AFTER + 1)
    monkeypatch.setattr(delivery, "utcnow", lambda: later)
    fail()
    fail()
    assert head() == before + 1 and last("export_failed")["severity"] == "medium"
    status["value"] = 200
    w.step()
    assert head() == before + 2 and last("export_restored") and state().failing_since is None


def test_an_outage_never_slows_the_journal(http, worker):
    w = worker(syslog(1))  # port fermé
    w.start()
    started = time.monotonic()
    for _ in range(20):
        emit()
    assert time.monotonic() - started < 2
    w.stop()
    w.join(5)
    assert not w.is_alive()


def test_the_thread_sends_without_waiting(worker, web):
    server = web()
    w = worker(make(type="webhook", url=server.url))
    delivery._workers.append(w)
    w.start()
    try:
        time.sleep(0.2)
        emit("vite")
        for _ in range(100):
            if server.requests:
                break
            time.sleep(0.02)
        assert json.loads(server.requests[0]["body"])[0]["message"] == "vite"
        emit("dernier")
    finally:
        w.stop()
        w.join(5)
        delivery._workers.remove(w)
    assert json.loads(server.requests[-1]["body"])[-1]["message"] == "dernier"


def test_resend(worker):
    worker(syslog(1))
    emit()
    delivery.resend("siem", 3)
    assert state().cursor == 3
    with pytest.raises(ValueError):
        delivery.resend("inconnue", 0)


def test_status_is_for_administrators(http, admin, reader, worker):
    worker(syslog(1))
    assert http.get("/api/export").status_code == 401
    assert http.get("/api/export", headers=reader).status_code == 403
    rows = http.get("/api/export", headers=admin).json()["destinations"]
    assert rows[0]["name"] == "siem" and rows[0]["ok"]


# --- comparaison avec la copie ---

@pytest.fixture()
def copies(http):
    seqs = [emit(f"copie {i}").seq for i in range(4)]
    events = store.read_after(seqs[0] - 1, 4)[0]
    return events, [
        json.dumps(events[0]),
        json.dumps({"_index": "x", "_source": formats.to_ecs(events[1])}),
        json.dumps({"result": {"_raw": json.dumps(events[2])}}),
        "<134>1 2026-01-01T00:00:00Z h hids - x - " + json.dumps(events[3]),
    ]


def test_an_intact_journal_matches_every_kind_of_copy(copies):
    result = compare.compare(copies[1])
    assert result["ok"] and result["compared"] == 4 and result["missing_in_copy"] == 0
    assert not compare.compare(["rien"])["ok"]


def test_a_resealed_journal_is_unmasked(copies):
    """L'attaquant a la clé : il réécrit la fin du journal et rescelle tout."""
    events, lines = copies
    target = events[1]["seq"]
    with read_tx() as db:
        rows = db.execute(text("SELECT seq, body, prev_mac, mac FROM events WHERE seq >= :s ORDER BY seq"),
                          {"s": target}).all()
        old = db.get(EngineState, 1)
        old_state = {"m": old.head_mac, "s": old.seal}

    def rewrite(new_rows, head_mac, head_seal):
        with write_tx() as db:
            sql = db.execute(text("SELECT sql FROM sqlite_master WHERE name='events_no_update'")).scalar()
            db.execute(text("DROP TRIGGER events_no_update"))
            for seq, body, prev, mac in new_rows:
                db.execute(text("UPDATE events SET body=:b, prev_mac=:p, mac=:m WHERE seq=:s"),
                           {"b": body, "p": prev, "m": mac, "s": seq})
            db.execute(text("UPDATE engine_state SET head_mac=:m, seal=:s"), {"m": head_mac, "s": head_seal})
            db.execute(text(sql))

    forged, prev = [], rows[0].prev_mac
    for row in rows:
        body = row.body.replace("copie 1", "rien vu")
        mac = store.seal("event", prev, body)
        forged.append((row.seq, body, prev, mac))
        prev = mac
    with read_tx() as db:
        fake = db.get(EngineState, 1)
        fake.head_mac = prev
        seal = store._state_seal(fake)
    rewrite(forged, prev, seal)
    try:
        assert store.verify()["ok"]  # le contrôle local n'y voit rien
        result = compare.compare(lines)
        assert not result["ok"] and target in result["different"]
    finally:
        rewrite([tuple(r) for r in rows], old_state["m"], old_state["s"])
    assert store.verify()["ok"]


def test_a_restored_old_database_is_unmasked(copies):
    ahead = {**copies[0][0], "seq": head() + 50}
    result = compare.compare([*copies[1], json.dumps(ahead)])
    assert not result["ok"] and result["beyond_head"] == [ahead["seq"]]
