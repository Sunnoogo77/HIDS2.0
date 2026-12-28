"""Le vrai agent, dans son fichier unique, face à un vrai serveur."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from app.agent import bundle

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux")
PASSWORD = "cheval agrafe pile correcte"


def wait(what, probe, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if value := probe():
                return value
        except OSError:
            pass
        time.sleep(0.05)
    raise AssertionError(f"jamais arrivé : {what}")


class Server:
    def __init__(self, home):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.url, self.token = f"http://127.0.0.1:{self.port}", None
        self.env = {
            "PATH": os.environ["PATH"], "PYTHONPATH": ".", "JWT_SECRET": "s" * 40, "HIDS_ADMIN_PASSWORD": PASSWORD,
            "HIDS_DATA_DIR": str(home / "data"), "HIDS_LOG_DIR": str(home / "logs"), "HIDS_AGENT_SYNC_SECONDS": "1",
            "DATABASE_URL": f"sqlite:///{home}/data/hids.db"}
        subprocess.run([sys.executable, "-m", "app.scripts.create_admin", "--username", "alice"],
                       env=self.env, check=True, capture_output=True)
        self.start()
        form = urllib.parse.urlencode({"username": "alice", "password": PASSWORD}).encode()
        self.token = self.call("/api/auth/login", form)["access_token"]

    def start(self):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port), "--log-level", "error"],
            env=self.env)
        wait("serveur prêt", lambda: self.call("/api/status"))

    def stop(self):
        self.process.terminate()
        self.process.wait(20)

    def call(self, path, body=None):
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        headers = {"Content-Type": "application/json"} if isinstance(body, dict) else {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        with urllib.request.urlopen(urllib.request.Request(self.url + path, data, headers), timeout=10) as reply:
            return json.load(reply)

    def events(self, host, *actions):
        items = self.call(f"/api/events?limit=500&host_id={host}")["items"]
        return [e for e in reversed(items) if e["action"] in actions]


class Program:
    def __init__(self, server, home):
        self.server, self.home, self.process = server, home, None
        home.mkdir()
        self.pyz = home / "hids-agent.pyz"
        with urllib.request.urlopen(f"{server.url}/api/agent/hids-agent.pyz") as reply:
            self.pyz.write_bytes(reply.read())
        self.env = {"PATH": os.environ["PATH"], "HIDS_AGENT_DIR": str(home / "state"), "HIDS_HOST_NAME": home.name}
        token = server.call("/api/hosts/enroll", {})["token"]
        done = self.command("enroll", "--server", server.url, "--token", token)
        assert done.returncode == 0, done.stderr
        self.id = json.loads((home / "state/agent.json").read_text())["id"]

    def command(self, *args):
        return subprocess.run([sys.executable, "-I", str(self.pyz), *args], env=self.env, text=True,
                              capture_output=True, timeout=30)

    def start(self):
        self.process = subprocess.Popen([sys.executable, "-I", str(self.pyz), "run"], env=self.env)
        return self

    def stop(self, how=signal.SIGTERM):
        if self.process:
            self.process.send_signal(how)
            self.process.wait(20)
            self.process = None

    def watch(self, path, kind="folder"):
        """Surveille `path` à la semaine : seul le temps réel peut voir vite un changement."""
        item = self.server.call(f"/api/monitoring/{kind}s",
                                {"path": str(path), "frequency": "weekly", "host_id": self.id})
        url = f"/api/monitoring/{kind}s/{item['id']}"
        wait("première référence", lambda: self.server.call(url)["integrity"] == "ok")
        return lambda suffix="": self.server.call(url + suffix)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    server = Server(tmp_path_factory.mktemp("serveur"))
    yield server
    server.stop()


@pytest.fixture()
def program(server, tmp_path):
    program = Program(server, tmp_path / "web-01")
    yield program
    program.stop(signal.SIGKILL)


@pytest.fixture()
def tree(tmp_path):
    folder = tmp_path / "surveille"
    (folder / "sous").mkdir(parents=True)
    (folder / "conf").write_text("v1")
    (folder / "sous/profond").write_text("v1")
    return folder


def test_a_change_is_seen_at_once(program, tree):
    folder = program.start().watch(tree)
    time.sleep(1.5)  # laisse passer la relecture qui suit la pose des guets
    began = time.monotonic()
    (tree / "sous/profond").write_text("v2")
    wait("alerte", lambda: folder()["integrity"] == "changed")
    assert time.monotonic() - began < 5
    assert [c["path"] for c in folder("/changes")["changes"]] == ["sous/profond"]
    (tree / "nouveau").mkdir()
    (tree / "nouveau/porte").write_text("x")
    wait("nouveau dossier", lambda: "nouveau/porte" in [c["path"] for c in folder("/changes")["changes"]])
    assert program.command("status").returncode == 0


def test_a_replaced_or_missing_file_is_seen(program, tree):
    file, absent = program.start().watch(tree / "conf", "file"), program.watch(tree / "absent", "file")
    (tree / "tmp").write_text("v2")
    os.replace(tree / "tmp", tree / "conf")  # comme vim ou apt
    wait("remplacement", lambda: file()["integrity"] == "changed")
    (tree / "absent").write_text("x")
    wait("apparition", lambda: absent()["integrity"] == "changed")
    (tree / "conf").unlink()
    wait("suppression", lambda: file()["integrity"] == "missing")


def test_what_happens_while_the_server_is_down_arrives_later(server, program, tree):
    file = program.start().watch(tree / "conf", "file")
    server.stop()
    try:
        # Changé puis remis : sans file d'attente, il n'en resterait rien.
        (tree / "conf").write_text("intrus")
        spool = program.home / "state/spool"
        wait("relevé en attente", lambda: len(list(spool.glob("*.gz"))) == 1)
        program.stop()
        assert program.command("status").returncode == 0
        (tree / "conf").write_text("v1")
        program.start()
        wait("second relevé", lambda: len(list(spool.glob("*.gz"))) == 2)
    finally:
        server.start()
    wait("retour à la référence", lambda: file()["integrity"] == "ok" and server.events(program.id, "restored"), 40)
    modified = server.events(program.id, "modified")
    assert len(modified) == 1 and modified[0]["observed_at"] < modified[0]["time"]
    assert not server.events(program.id, "agent_reports_lost", "agent_conflict")


def test_erasing_the_queue_shows(server, program, tree):
    file = program.start().watch(tree / "conf", "file")
    (tree / "conf").write_text("v2")
    wait("alerte", lambda: file()["integrity"] == "changed")
    program.stop()
    for path in (program.home / "state/spool").iterdir():
        path.unlink()
    (tree / "conf").write_text("v3")
    program.start()
    wait("numérotation reprise", lambda: server.events(program.id, "agent_conflict"))
    wait("relevé reçu quand même", lambda: len(server.events(program.id, "modified")) == 2)
    assert not server.events(program.id, "agent_reports_lost")


def test_stopping_is_announced(server, program):
    program.start()
    wait("démarrage", lambda: server.events(program.id, "agent_started"))
    program.stop()
    assert server.events(program.id, "agent_stopped")


def test_the_secret_stays_private_and_plaintext_is_refused(program):
    state = program.home / "state"
    assert (state / "agent.json").stat().st_mode & 0o077 == 0
    done = program.command("enroll", "--server", "http://hids.example.org", "--token", "x")
    assert done.returncode == 1 and "HTTPS" in done.stderr


def test_two_agents_cannot_share_a_folder(program):
    program.start()
    wait("verrou", lambda: (program.home / "state/status.json").exists())
    done = program.command("run")
    assert done.returncode == 1 and "tourne déjà" in done.stderr


def test_the_archive_is_reproducible_and_has_no_secret():
    first = bundle.build()
    assert first == bundle.build() and b"JWT_SECRET" not in first
