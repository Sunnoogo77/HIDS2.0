#!/usr/bin/env python3
"""Vérifie l'image sur la vraie machine : python3 docker/smoke_test.py [image]

Lance le docker-compose.yml du dépôt dans un dossier temporaire, modifie un
fichier de la machine et attend l'alerte. Nettoie tout à la fin.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
PORT = os.environ.get("HIDS_PORT", "18000")
BASE = f"http://127.0.0.1:{PORT}"
PASSWORD = "cheval agrafe pile correcte"
work = pathlib.Path(tempfile.mkdtemp(prefix="hids-smoke-"))
env = {**os.environ, "HIDS_IMAGE": sys.argv[1] if len(sys.argv) > 1 else "hids-web", "HIDS_PORT": PORT,
       "FS_ALLOWLIST": str(work), "HIDS_HOST_PATH": "/", "HIDS_HOST_NAME": "", "JWT_SECRET": ""}
compose = ["docker", "compose", "-p", "hids-smoke", "--project-directory", str(work),
           "-f", str(REPO / "docker-compose.yml")]


def run(*args, check=True, **kw):
    done = subprocess.run([*compose, *args], env={**env, **kw.pop("env", {})}, text=True, capture_output=True, **kw)
    if check and done.returncode:
        raise SystemExit(f"{args} : {done.stdout}{done.stderr}")
    return done


def http(path, body=None, form=None, token=None):
    data = json.dumps(body).encode() if body is not None else urllib.parse.urlencode(form).encode() if form else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(BASE + path, data, headers), timeout=10) as reply:
        raw = reply.read().decode()
        return json.loads(raw) if "json" in reply.headers["Content-Type"] else raw


def wait(what, probe, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if value := probe():
                print(f"ok  {what}", flush=True)
                return value
        except OSError:
            pass
        time.sleep(0.3)
    raise SystemExit(f"ÉCHEC  {what}\n{run('logs', check=False).stdout}")


def check(what, ok, seen=""):
    if not ok:
        raise SystemExit(f"ÉCHEC  {what} : {seen}")
    print(f"ok  {what}", flush=True)


def main():
    target = work / "surveille"
    target.mkdir()
    (target / "conf").write_text("v1")
    (work / "lien").symlink_to(target)

    run("up", "-d", "--no-build")
    wait("démarrage", lambda: http("/api/status")["status"] == "ok")
    check("interface servie", '<div id="root">' in http("/"))
    made = run("exec", "-T", "-e", f"HIDS_ADMIN_PASSWORD={PASSWORD}", "hids", "hids", "create-admin", "--username", "test")
    check("compte créé", "administrateur" in made.stdout, made.stdout)
    token = http("/api/auth/login", form={"username": "test", "password": PASSWORD})["access_token"]

    def add(kind, path):
        return f"/api/monitoring/{kind}/" + str(
            http(f"/api/monitoring/{kind}", {"ip" if kind == "ips" else "path": str(path), "frequency": "minutely"}, token=token)["id"])

    def state(url):
        item = http(url, token=token)
        return item if item["integrity"] != "pending" else None

    shadow = add("files", "/etc/shadow")
    item = wait("/etc/shadow de la machine analysé", lambda: state(shadow))
    check("… et lisible", item["integrity"] == "ok" and item["reference_hash"], item)
    folder = add("folders", work / "lien")
    wait("dossier de la machine, par un lien absolu", lambda: state(folder))
    check("connexions de la machine visibles",
          http("/api/network/connections?require_running=false", token=token)["error"] is None)
    ip = add("ips", "192.0.2.1")
    seen = wait("surveillance d'une adresse", lambda: http(ip, token=token)["last_status"])
    check("… sans erreur", seen["error"] is None, seen)
    data = add("files", "/etc/chemin-absent-du-test")
    wait("fichier absent", lambda: state(data))

    (target / "conf").write_text("v2")
    (target / "intrus").write_text("x")
    http(folder + "/scan-now", {}, token=token)
    item = wait("modification détectée", lambda: (i := state(folder)) and i["integrity"] == "changed" and i)
    changes = http(folder + "/changes", token=token)["changes"]
    check("détail exact", {(c["path"], c["change"]) for c in changes} >= {("conf", "modified"), ("intrus", "added")}, changes)

    seen = run("exec", "-T", "-e", "HIDS_USERNAME=test", "-e", f"HIDS_PASSWORD={PASSWORD}", "hids", "hids", "cli", "status",
               check=False)
    check("version terminal : code 1 et dossier à examiner", seen.returncode == 1 and "lien" in seen.stdout,
          seen.stdout + seen.stderr)

    me = run("exec", "-T", "hids", "sh", "-c", "grep -E '^(Uid|CapEff|NoNewPrivs)' /proc/1/status").stdout.split()
    check("processus non root, un seul droit", me[1] == "10001" and int(me[6], 16) == 4 and me[8] == "1", me)
    for path in ("/host/etc/shadow", f"/host{target}/conf", "/app/app/main.py"):
        tried = run("exec", "-T", "hids", "sh", "-c", f"echo x >> {path}", check=False)
        check(f"écriture refusée : {path}", tried.returncode != 0)

    token_agent = http("/api/hosts/enroll", {"name": "agent-de-test"}, token=token)["token"]
    # Une seconde « machine » : le dossier `machine`, vu par la même image lancée en agent.
    machine = work / "machine"
    (machine / "etc").mkdir(parents=True)
    (machine / "etc/passwd").write_text("v1")
    agent = subprocess.run(
        ["docker", "run", "-d", "--name", "hids-smoke-agent", "--network", "hids-smoke_default", "-v", f"{machine}:/host:ro",
         "-e", "HIDS_SERVER=http://hids:8000", "-e", "HIDS_ALLOW_PLAINTEXT=1", "-e", f"HIDS_ENROLL_TOKEN={token_agent}",
         "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL", "--cap-add", "DAC_READ_SEARCH", "--cap-add", "CHOWN",
         "--cap-add", "SETUID", "--cap-add", "SETGID", env["HIDS_IMAGE"], "agent"], capture_output=True, text=True)
    check("agent lancé", agent.returncode == 0, agent.stderr)
    host = wait("agent inscrit", lambda: next((h for h in http("/api/hosts", token=token) if not h["local"]), None))
    distant = http("/api/monitoring/files", {"path": "/etc/passwd", "frequency": "weekly", "host_id": host["id"]}, token=token)
    distant = f"/api/monitoring/files/{distant['id']}"
    wait("fichier de l'autre machine relevé", lambda: state(distant))
    (machine / "etc/passwd").write_text("v2")
    wait("sa modification est vue", lambda: state(distant)["integrity"] == "changed")
    subprocess.run(["docker", "rm", "-f", "-v", "hids-smoke-agent"], capture_output=True)

    run("restart")
    wait("redémarrage", lambda: http("/api/status")["status"] == "ok")
    check("sessions et références conservées", http(folder, token=token)["integrity"] == "changed")
    sealed = json.loads(run("exec", "-T", "hids", "hids", "verify").stdout)
    check("journal intact", sealed["ok"], sealed)
    actions = [e["action"] for e in http("/api/events?limit=100", token=token)["items"]]
    check("arrêt propre", "stopped" in actions and "started_after_gap" not in actions, actions)


try:
    main()
    print("Tout est bon.")
finally:
    subprocess.run(["docker", "rm", "-f", "-v", "hids-smoke-agent"], capture_output=True)
    # Les données appartiennent au compte du conteneur : c'est à lui de les effacer.
    run("run", "--rm", "--no-deps", "-T", "--entrypoint", "sh", "--user", "10001", "hids", "-c",
        "rm -rf /app/data/* /app/data/.[!.]* /app/logs/*", check=False)
    run("down", "-v", check=False)
    subprocess.run(["rm", "-rf", str(work)], stderr=subprocess.DEVNULL)
