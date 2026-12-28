"""HIDS dans le terminal. Sans commande : le tableau de bord."""
from __future__ import annotations

import argparse
import os
import sys

from app.cli import commands as do
from app.cli.api import VERSION, ApiError
from app.cli.labels import EVERY
from app.cli.scenarios import SCENARIOS
from app.cli.style import clean
from app.core.http_client import BadServer

EPILOG = """\
Codes de sortie : 0 tout va bien, 1 quelque chose est à examiner, 2 erreur.
Pour un script : HIDS_SERVER, HIDS_USERNAME et HIDS_PASSWORD, ou HIDS_TOKEN. Couleurs : NO_COLOR les retire.
"""


def dashboard(args) -> int:
    try:
        from app.cli import tui
    except ImportError:
        raise do.Problem("le tableau de bord demande Linux, macOS ou WSL ; les commandes, elles, "
                         "marchent partout : hids --help") from None
    return tui.run(args)


def parser() -> argparse.ArgumentParser:
    server = argparse.ArgumentParser(add_help=False)
    server.add_argument("--server", metavar="URL", help="adresse du serveur, retenue après « login »")
    server.add_argument("--ca-file", metavar="FICHIER", help="autorité de certification interne")
    server.add_argument("--allow-plaintext", action="store_true", help="accepte http:// hors de cet ordinateur")
    host = argparse.ArgumentParser(add_help=False)
    host.add_argument("--host", metavar="MACHINE", help="une seule machine, par nom ou identifiant")
    as_json = argparse.ArgumentParser(add_help=False)
    as_json.add_argument("--json", action="store_true", help="sortie pour un script")
    yes = argparse.ArgumentParser(add_help=False)
    yes.add_argument("--yes", action="store_true", help="ne demande pas confirmation")

    root = argparse.ArgumentParser(prog="hids", description=__doc__, epilog=EPILOG, parents=[server],
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    root.add_argument("--version", action="version", version=f"hids {VERSION}")
    root.set_defaults(run=dashboard, host=None)
    names = root.add_subparsers(metavar="COMMANDE")

    # Les options du serveur s'écrivent avant ou après la commande.
    for action in server._actions:
        action.default = argparse.SUPPRESS

    def command(name: str, run, text: str, *parents, target: str | None = None, **defaults):
        made = names.add_parser(name, help=text, description=text, parents=[server, *parents])
        made.set_defaults(run=run, **defaults)
        if target:
            made.add_argument("target", metavar=target)
        return made

    element = "CHEMIN"
    command("dashboard", dashboard, "tableau de bord plein écran (par défaut)", host)
    command("status", do.status, "l'essentiel en un écran", host, as_json)
    made = command("list", do.list_items, "éléments surveillés", host, as_json)
    made.add_argument("--review", action="store_true", help="seulement ce qui demande une décision")
    command("show", do.show, "première empreinte, référence, état observé et historique", host, as_json, target=element)
    made = command("log", do.log, "journal des événements", host, as_json)
    made.add_argument("target", metavar=element, nargs="?")
    made.add_argument("-n", "--number", type=int, default=20, choices=range(0, 1001), metavar="N")
    made.add_argument("-f", "--follow", action="store_true", help="affiche la suite en direct")
    made.add_argument("--alerts", action="store_true", help="alertes seulement")
    made.add_argument("--grep", metavar="TEXTE")
    made = command("accept", do.accept, "déclare un changement légitime ; les références d'avant sont gardées",
                   host, yes, target=element)
    made.add_argument("--reason", metavar="MOTIF")
    made.add_argument("--signature", help="état examiné, pour un script")
    made = command("scan", do.scan, "contrôle maintenant et attend le résultat", host, target=element)
    made.add_argument("--wait", type=float, default=30, metavar="SECONDES")
    made = command("add", do.add, "surveille des chemins ou des adresses IP", host)
    made.add_argument("targets", metavar=element, nargs="*")
    made.add_argument("--folder", action="store_true", help="ce sont des dossiers (ou finissez par /)")
    made.add_argument("--every", choices=EVERY, default="hour")
    made.add_argument("--essentials", action="store_true", help="les 13 chemins à surveiller d'abord sous Linux")
    made = command("every", do.every, "change la fréquence de contrôle", host, target=element)
    made.add_argument("period", choices=EVERY)
    command("pause", do.set_status, "suspend la surveillance", host, target=element, status="paused")
    command("resume", do.set_status, "reprend la surveillance", host, target=element, status="active")
    command("remove", do.remove, "ne surveille plus ; l'historique est conservé", host, yes, target=element)
    command("hosts", do.hosts, "machines surveillées", as_json)
    made = command("enroll", do.enroll, "invite une machine : donne la commande à y coller", as_json)
    made.add_argument("name", metavar="NOM", nargs="?")
    made = command("revoke", do.revoke, "révoque l'agent d'une machine", yes)
    made.add_argument("name", metavar="MACHINE")
    command("verify", do.verify, "contrôle les sceaux du journal et des références", as_json)
    made = command("learn", do.learn, "rejoue une attaque, sans rien modifier")
    made.add_argument("scenario", nargs="?", choices=[s.id for s in SCENARIOS])
    made.add_argument("--no-pause", action="store_true", help="affiche tout d'un coup")
    made = command("print", do.fingerprint, "dessine l'empreinte d'un fichier de cet ordinateur")
    made.add_argument("file", metavar="FICHIER", nargs="?")
    made.add_argument("--text", metavar="TEXTE")
    made = command("login", do.login, "ouvre une session")
    made.add_argument("url", metavar="URL", nargs="?")
    command("logout", do.logout, "efface la session de cet ordinateur")
    return root


def main(argv: list | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Une console en ASCII ou en cp1252 ne doit pas faire échouer une commande.
        stream.reconfigure(encoding="utf-8", errors="replace")
    if os.name == "nt":
        os.system("")  # active les couleurs de la console Windows
    args = parser().parse_args(argv)
    for name in ("server", "ca_file"):
        setattr(args, name, getattr(args, name, None))
    args.allow_plaintext = getattr(args, "allow_plaintext", False)
    try:
        return args.run(args)
    except (do.Problem, ApiError, BadServer) as exc:
        print(f"hids : {clean(exc)}", file=sys.stderr)
        return do.FAILED
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        # `hids log | head` : la suite n'intéresse plus personne.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
