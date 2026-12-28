"""La version terminal : dessin, puis le vrai programme face à un vrai serveur."""
import ast
import hashlib
import http.server
import json
import os
import pty
import re
import select
import signal
import stat
import subprocess
import sys
import termios
import threading
import time

import pytest

from app.cli import bundle, commands, prints, screens, style, tui, views
from app.cli.scenarios import SCENARIOS
from app.cli.style import INLINE, Style, clean, encode, fit, line_width, wrap
from app.cli.terminal import split_keys
from tests.test_agent_program import PASSWORD, Server, wait

A, B = (hashlib.sha256(text).hexdigest() for text in (b"a", b"b"))
SIZES = [(64, 18), (80, 24), (91, 30), (100, 30), (140, 44), (220, 60), (30, 5)]


# --- Texte et dessin ---

def test_hostile_names_cannot_drive_the_terminal():
    hostile = "a\x1b[2Jb\x9bc\u202ed\ne"
    assert clean(hostile) == "a\\x1b[2Jb\\x9bc\\u202ed\\ne"
    assert clean("/srv/été/日本") == "/srv/été/日本"


@pytest.mark.parametrize("room", [1, 5, 9, 30])
def test_lines_have_the_exact_width(room):
    for text in ("", "abc", "/etc/ssh/sshd_config", "日本語の名前", "é" * 9):
        assert line_width(fit([(text, Style()), (text, Style())], room)) == room


def test_wrap_loses_nothing():
    text = "Le mot /un/chemin/vraiment/tres/long/sans/espace coupe : oui, « ici »."
    lines = ["".join(part for part, _ in line) for line in wrap(text, 14)]
    assert all(style.width(line) <= 14 for line in lines)
    assert "".join(lines).replace(" ", "") == text.replace(" ", "")
    assert not any(line.startswith((":", "»")) for line in lines)


def test_color_is_optional():
    line = [("x", INLINE.style("red", bold=True))]
    assert encode(line, -1) == "x"
    assert encode(line, 0) == "\x1b[1mx\x1b[0m"
    assert "38;2;229;56;79" in encode(line, 24) and "38;5;" in encode(line, 8)


def test_same_hash_same_drawing():
    for rows in (6, 11, 13):
        assert prints.draw(A, rows) == prints.draw(A, rows) != prints.draw(B, rows)
        assert {len(row) for row in prints.draw(A, rows)} == {prints.size(rows)}
        assert "".join(prints.draw(None, rows)).strip()


def test_keys_split_between_two_reads():
    assert split_keys("a\x1b[A\x1b[6~\r") == (["a", "up", "pagedown", "enter"], "")
    assert split_keys("\x1b[") == ([], "\x1b[")
    assert split_keys("\x1b") == ([], "\x1b")
    assert split_keys("\x1b[200;5~x") == (["x"], "")  # inconnue : ignorée, pas tapée


# --- Écrans, avec des données fictives ---

def _item(number, integrity="ok", **extra):
    return {"kind": "file", "id": number, "path": f"/etc/{'long/' * (number % 9)}fichier-{number}", "integrity": integrity,
            "original_hash": A, "reference_hash": A, "current_hash": B if integrity == "changed" else A,
            "reference_version": 1, "entry_count": 1, "changed_at": "2026-12-28T01:00:00Z", "last_error": None,
            "last_scan": "2026-12-28T01:00:00Z", "frequency": "hourly", "status": "active", "host_id": "h1",
            "host_name": "srv-日本-01", **extra}


def _app(items, hosts=2):
    app = tui.App(None, {"username": "alice", "is_admin": True}, None, lambda: None)
    app.items, app.loaded = items, True
    app.hosts = [{"id": f"h{n}", "name": f"srv-{n}", "local": n == 1, "os": "Debian 12", "status": "online", "realtime": True,
                  "outdated": False, "pending": 0, "gaps": 0, "last_seen": None, "alerts_24h": 2,
                  "counts": {"files": 3, "folders": 1, "changed": 1, "missing": 0, "error": 0}} for n in range(1, hosts + 1)]
    app.health = {"ok": True, "scheduler_running": True, "agents_offline": ["srv-2"]}
    event = {"seq": 7, "time": "2026-12-28T01:00:00Z", "category": "file", "action": "modified", "severity": "critical",
             "message": "Le fichier a changé", "host": {"name": "srv-1"}, "actor": {"type": "system"},
             "target": {"path": "/etc/passwd"}, "original": {"hash": A, "version": 1},
             "changes": [{"path": ".", "change": "modified", "fields": ["content"]}], "changes_total": 1}
    app.alerts = app.journal = [{**event, "seq": n} for n in range(90, 0, -1)]
    app.journal_total = 90
    if items:
        app.opened = items[0]
        reference = {"version": 1, "origin": "initial", "hash": A, "signature": A, "reason": None, "created_by": "x",
                     "created_at": "2026-12-28T01:00:00Z"}
        change = {"path": ".", "change": "modified", "fields": ["mode"], "before": {"mode": "0755"}, "after": {"mode": "4755"}}
        app.detail = {"changes": {"changes": [change], "changes_total": 1, "signature": B, "sensitive": None},
                      "history": {"references": [reference], "events": [event]}}
    return app


@pytest.mark.parametrize("size", SIZES)
def test_every_screen_fills_the_window_exactly(size):
    many = [_item(1, "changed"), _item(2, "missing", current_hash=None), _item(3, "error", last_error="EACCES " * 30),
            *(_item(n) for n in range(4, 300))]
    for items in ([], many[:1], many):
        app = _app(items)
        for screen in screens.SCREENS:
            if screen == "item" and not items:
                continue
            app.screen, app.attack = screen, None
            for key in ("", "down", "end", "enter" if screen == "learn" else "pagedown", "?"):
                if key:
                    app.key(key)
                frame = screens.frame(app, *size)
                assert len(frame) == size[1] and {line_width(line) for line in frame} == {size[0]}, (screen, key)
            app.help, app.selected = False, {}


def test_selection_follows_its_row():
    app = _app([_item(n) for n in range(1, 6)])
    app.go("watch")
    app.key("down")
    app.key("down")
    assert app.current()["id"] == 3
    app.items = [_item(9, "changed"), *app.items]
    assert app.current()["id"] == 3


def test_a_late_answer_does_not_replace_the_screen():
    app = _app([_item(1)])
    asked = app.wanted()
    app.host_id = "h2"
    app.receive(asked, {"items": []})
    assert app.items


def test_removing_needs_a_clear_yes():
    app, done = _app([_item(1)]), []
    app.act = lambda call, _: done.append(call)
    app.go("watch")
    for answer in ("\r", "n", "escape", "x"):
        app.key("x")
        app.key(answer)
    assert not done and app.prompt is None
    app.key("x")
    app.key("o")
    assert len(done) == 1


def test_a_reader_cannot_start_an_action():
    app = _app([_item(1, "changed")])
    app.me["is_admin"] = False
    app.screen = "item"
    for key in "vspx":
        app.key(key)
        assert app.prompt is None and app.toast[1]


def test_scenarios_show_real_differences():
    for scenario in SCENARIOS:
        same_text = scenario.digest(False) == scenario.digest(True)
        assert same_text == bool(scenario.new_mode), scenario.id
        text = "\n".join(encode(line, -1) for line in views.scenario(scenario, True, 80, INLINE))
        assert "≠" in text and scenario.goal.split()[0] in text


# --- Archive ---

def test_bundle_is_complete_reproducible_and_runs_on_python_3_9():
    assert bundle.build() == bundle.build()
    packed = {path for name, path in bundle.FILES.items() if name.startswith("app/cli/")}
    folder = bundle.APP / "cli"
    assert packed == set(folder.glob("*.py")) - {folder / "bundle.py", folder / "__main__.py"}
    for path in bundle.FILES.values():
        ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 9))


def test_server_offers_the_program(http):
    reply = http.get("/api/cli/hids.pyz")
    assert reply.status_code == 200 and reply.content == bundle.build()


# --- Le vrai programme, face à un vrai serveur ---

@pytest.fixture(scope="module")
def server(tmp_path_factory):
    made = Server(tmp_path_factory.mktemp("serveur"))
    yield made
    made.stop()


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    path = tmp_path_factory.mktemp("cli") / "hids.pyz"
    path.write_bytes(bundle.build())
    return str(path)


@pytest.fixture()
def cli(server, program, tmp_path):
    env = {"PATH": os.environ["PATH"], "HIDS_CONFIG_DIR": str(tmp_path / "config"), "HIDS_SERVER": server.url,
           "HIDS_USERNAME": "alice", "HIDS_PASSWORD": PASSWORD, "TERM": "xterm-256color", "COLORTERM": "truecolor"}

    def call(*args, code=0, **extra):
        done = subprocess.run([sys.executable, "-I", program, *args], env={**env, **extra}, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout if code != 2 else done.stderr
    call.env, call.command = env, [sys.executable, "-I", program]
    return call


@pytest.fixture()
def watched(cli, tmp_path):
    target = tmp_path / "sshd_config"
    target.write_text("PermitRootLogin no\n")
    cli("add", str(target), "--every", "week")
    cli("scan", str(target))
    yield target
    cli("remove", str(target), "--yes")


def _show(cli, target):
    return json.loads(cli("show", str(target), "--json"))


def test_review_and_accept_from_a_script(cli, watched):
    first = _show(cli, watched)["item"]["original_hash"]
    watched.write_text("PermitRootLogin yes\n")
    assert "≠ Modifié" in cli("scan", str(watched), code=1)
    assert str(watched) in cli("status", code=1) and str(watched) in cli("list", "--review")

    assert "--signature" in cli("accept", str(watched), "--reason", "vu", code=2)
    reviewed = _show(cli, watched)["changes"]["signature"]
    watched.write_text("PermitRootLogin yes # et autre chose\n")
    cli("scan", str(watched), code=1)
    # L'état a bougé depuis l'examen : le serveur refuse l'ancienne signature.
    assert "changé" in cli("accept", str(watched), "--signature", reviewed, "--reason", "mise à jour", code=2)
    cli("accept", str(watched), "--signature", _show(cli, watched)["changes"]["signature"], "--reason", "mise à jour")

    seen = _show(cli, watched)
    assert seen["item"]["integrity"] == "ok" and seen["item"]["original_hash"] == first
    assert [r["version"] for r in seen["history"]["references"]] == [1, 2]
    text = cli("show", str(watched))
    assert "première, jamais effacée" in text and "« mise à jour »" in text and "\x1b" not in text
    assert "Aucune falsification" in cli("verify")


def test_follow_the_journal(cli, watched):
    process = subprocess.Popen([*cli.command, "log", str(watched), "-f", "-n", "0", "--json"], env=cli.env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(1.5)
        watched.write_text("autre\n")
        cli("scan", str(watched), code=1)
        assert select.select([process.stdout], [], [], 20)[0]
        assert json.loads(process.stdout.readline())["action"] == "modified"
    finally:
        process.kill()
        process.communicate()


def test_folders_addresses_and_mistakes(cli, tmp_path):
    folder = tmp_path / "conf.d"
    folder.mkdir()
    assert "--folder" in cli("add", str(folder), code=2)
    cli("add", f"{folder}/", "192.0.2.7")
    assert "déjà surveillé" in cli("add", str(folder), "--folder")
    # Un nom hostile s'affiche échappé, à l'écran comme en JSON.
    cli("scan", str(folder))
    (folder / "x\x1b[2J").write_text("")
    cli("scan", str(folder), code=1)
    assert "\\x1b[2J" in cli("show", str(folder)) and "\x1b" not in cli("show", str(folder), "--json")
    cli("pause", str(folder))
    assert "en pause" in cli("list")
    cli("resume", str(folder))
    cli("every", "192.0.2.7", "day")
    assert "n'est pas surveillé" in cli("show", "/nulle/part", code=2)
    assert "--yes" in cli("remove", str(folder), code=2)
    cli("remove", str(folder), "--yes")
    cli("remove", "192.0.2.7", "--yes")
    assert "machine inconnue" in cli("list", "--host", "fantome", code=2)


def test_errors_are_explained(cli):
    assert "ne répond pas" in cli("status", code=2, HIDS_SERVER="http://127.0.0.1:9")
    assert "HTTPS" in cli("status", code=2, HIDS_SERVER="http://hids.exemple.fr")
    assert "incorrect" in cli("status", code=2, HIDS_PASSWORD="faux")
    assert "hids login" in cli("status", code=2, HIDS_PASSWORD="")
    assert "terminal" in cli(code=2)


def test_token_of_one_server_never_reaches_another(cli, tmp_path):
    seen = []

    class Other(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_):
            pass

    other = http.server.HTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    (tmp_path / "config").mkdir()
    (tmp_path / "config/session.json").write_text(json.dumps(
        {"server": cli.env["HIDS_SERVER"], "username": "alice", "token": "secret"}))
    cli("list", code=2, HIDS_SERVER=f"http://127.0.0.1:{other.server_port}", HIDS_PASSWORD="")
    other.shutdown()
    assert seen == [None]


# --- Dans un vrai terminal ---

class Screen:
    """Le programme dans un pseudo-terminal de 120 colonnes sur 40 lignes."""

    def __init__(self, command, env):
        self.master, slave = pty.openpty()
        termios.tcsetwinsize(self.master, (40, 120)) if hasattr(termios, "tcsetwinsize") else None
        self.before = termios.tcgetattr(slave)
        self.slave, self.raw = slave, ""
        self.process = subprocess.Popen(command, env=env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True)

    def read(self):
        while select.select([self.master], [], [], 0.05)[0]:
            self.raw += os.read(self.master, 65536).decode(errors="replace")
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", self.raw)

    def expect(self, text):
        wait(text, lambda: text in self.read())
        self.raw = ""

    def type(self, text):
        os.write(self.master, text.encode())

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        os.close(self.master)
        os.close(self.slave)


@pytest.fixture()
def screen(cli):
    opened = []

    def start(*args, **env):
        values = {k: v for k, v in {**cli.env, **env}.items() if v}
        opened.append(Screen([*cli.command, *args], values))
        return opened[-1]
    yield start
    for one in opened:
        one.close()


def test_accept_from_the_dashboard_then_leave_a_clean_terminal(cli, watched, screen):
    watched.write_text("PermitRootLogin yes\n")
    cli("scan", str(watched), code=1)
    view = screen()
    view.expect("ne correspond plus")
    view.type("\r")
    view.expect("Ce changement est-il légitime")
    view.type("v")
    view.expect("Motif de la validation")
    view.type("prévu\r")
    view.expect("Référence v2 enregistrée")
    assert _show(cli, watched)["history"]["references"][1]["reason"] == "prévu"
    view.type("q")
    assert view.process.wait(10) == 0
    view.read()
    assert view.raw.endswith("\x1b[?1049l") and termios.tcgetattr(view.slave) == view.before


def test_a_killed_dashboard_leaves_a_clean_terminal(screen):
    view = screen()
    view.expect("Vue d'ensemble")
    view.process.send_signal(signal.SIGTERM)
    view.process.wait(10)
    assert "\x1b[?1049l" in view.read() + view.raw and termios.tcgetattr(view.slave) == view.before


def test_login_keeps_the_session_private_and_asks_again_when_it_expires(server, cli, screen, tmp_path):
    view = screen("login", server.url, HIDS_USERNAME="", HIDS_PASSWORD="")
    view.expect("Compte")
    view.type("alice\n")
    view.expect("Mot de passe")
    view.type(PASSWORD + "\n")
    view.expect("administrateur")
    saved = tmp_path / "config/session.json"
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600 and PASSWORD not in saved.read_text()

    view = screen(HIDS_USERNAME="", HIDS_PASSWORD="")
    view.expect("Vue d'ensemble")
    # Un autre secret : tous les jetons sont refusés, comme après leur expiration.
    server.stop()
    server.env["JWT_SECRET"] = "t" * 40
    server.start()
    view.expect("Mot de passe")
    view.type(PASSWORD + "\n")
    view.expect("Vue d'ensemble")
    view.type("q")
    assert view.process.wait(10) == 0


def test_enter_command_kind():
    assert [commands.kind_of(t, False) for t in ("/etc/passwd", "/etc/ssh/", "::1", "C:\\Windows\\")] == [
        "file", "folder", "ip", "folder"]
