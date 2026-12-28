"""Commandes de l'agent HIDS."""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import sys
import time

from app.agent import identity, install, runner
from app.agent.client import Client, Unreachable
from app.agent.identity import AgentError
from app.agent.version import VERSION
from app.core.config import settings
from app.integrity import hostfs

SILENT_SECONDS = 180


def enroll(server: str, token: str, ca_file: str | None, allow_plaintext: bool) -> dict:
    server = identity.check_server(server, allow_plaintext)
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    reply = Client(server, ca_file=ca_file).enroll(token, {
        "hostname": identity.host_name(), "os": identity.describe_os(), "version": VERSION,
        "windows": os.name == "nt"})
    # Une nouvelle identité ne doit rien garder de la précédente.
    shutil.rmtree(settings.DATA_DIR / "spool", ignore_errors=True)
    for name in (runner.STATE, runner.STATUS):
        (settings.DATA_DIR / name).unlink(missing_ok=True)
    if ca_file:
        shutil.copyfile(ca_file, settings.DATA_DIR / identity.CA)
    known = {"server": server, "id": reply["id"], "name": reply["name"], "key": reply["key"], "ca": bool(ca_file)}
    identity.write(identity.IDENTITY, known)
    print(f"Machine inscrite sous le nom {reply['name']}")
    return known


def _client(known: dict) -> Client:
    return Client(known["server"], known["key"], str(settings.DATA_DIR / identity.CA) if known.get("ca") else None)


def _only_one() -> object:
    """Deux agents sur le même dossier se voleraient leurs numéros."""
    handle = open(settings.DATA_DIR / "lock", "w")
    if os.name == "posix":
        import fcntl

        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise AgentError("l'agent tourne déjà") from None
    return handle


def run(_args) -> int:
    hostfs.check_ready()
    known = identity.load()
    if known is None:
        # Pour un conteneur ou un déploiement automatisé : inscription au premier démarrage.
        server, token = os.environ.get("HIDS_SERVER"), os.environ.get("HIDS_ENROLL_TOKEN")
        if not server or not token:
            raise AgentError("machine pas encore inscrite : hids-agent.pyz enroll --server … --token …")
        known = enroll(server, token, os.environ.get("HIDS_CA_FILE") or None,
                       os.environ.get("HIDS_ALLOW_PLAINTEXT") == "1")
    lock = _only_one()
    agent = runner.Runner(_client(known))
    for name in ("SIGTERM", "SIGINT"):
        signal.signal(getattr(signal, name), lambda *_: agent.stop())
    if hasattr(os, "nice"):
        os.nice(5)  # la surveillance passe après le travail de la machine
    agent.run()
    lock.close()
    return 0


def status(_args) -> int:
    known = identity.load()
    if known is None:
        print("Machine non inscrite")
        return 1
    state = identity.read(runner.STATUS) or {}
    print(f"Serveur   : {known['server']}\nMachine   : {known['name']} ({known['id']})")
    if "last_success" not in state:
        print(f"Contact   : aucun{' : ' + state['error'] if state.get('error') else ''}")
        return 1
    silent = int(time.time() - state["last_success"])
    print(f"Contact   : il y a {silent} s{' : ' + state['error'] if state.get('error') else ''}")
    print(f"Surveillé : {state.get('items', 0)} élément(s), "
          f"{'en temps réel' if state.get('realtime') else 'analyses périodiques'}")
    print(f"En attente: {state.get('pending', 0)} relevé(s)")
    return 0 if silent < SILENT_SECONDS else 1


def _enroll_command(args) -> int:
    enroll(args.server, _token(args), args.ca_file, args.allow_plaintext)
    return 0


def _token(args) -> str:
    token = args.token or os.environ.get("HIDS_ENROLL_TOKEN") or input("Jeton d'inscription : ")
    return token.strip()


def _install_command(args) -> int:
    install.install(lambda: enroll(args.server, _token(args), args.ca_file, args.allow_plaintext),
                    lambda: identity.check_server(args.server, args.allow_plaintext))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="hids-agent", description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text, call in (
            ("install", "inscrit la machine et installe le service systemd", _install_command),
            ("enroll", "inscrit la machine, sans installer de service", _enroll_command)):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--server", required=True, help="https://hids.exemple.fr")
        command.add_argument("--token", help="jeton créé dans l'interface (ou HIDS_ENROLL_TOKEN)")
        command.add_argument("--ca-file", help="autorité qui a signé le certificat du serveur, si elle est interne")
        command.add_argument("--allow-plaintext", action="store_true", help="accepter http:// (exercice seulement)")
        command.set_defaults(call=call)
    commands.add_parser("run", help="surveille").set_defaults(call=run)
    commands.add_parser("status", help="état de l'agent, code 1 s'il est coupé du serveur").set_defaults(call=status)
    remove = commands.add_parser("uninstall", help="retire le service")
    remove.set_defaults(call=lambda _args: install.uninstall())
    args = parser.parse_args()
    try:
        return args.call(args)
    except (AgentError, Unreachable, RuntimeError) as exc:
        print(f"hids-agent : {exc}", file=sys.stderr)
    except PermissionError as exc:
        print(f"hids-agent : accès refusé à {exc.filename} (sudo ?)", file=sys.stderr)
    return 1
