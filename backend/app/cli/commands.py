"""Les commandes : une question, une réponse, puis rend la main."""
from __future__ import annotations

import getpass
import ipaddress
import json
import os
import shutil
import sys
import time

from app.cli import events, labels, prints, session, views
from app.cli.api import Api, ApiError, Unauthorized, Unreachable, explain
from app.cli.scenarios import SCENARIOS
from app.cli.style import INLINE, Line, Style, clean, color_depth, encode, fit, width
from app.core.http_client import check_server

DEFAULT_SERVER = "http://localhost:8000"
INK, MUTE, BOLD = INLINE.style("ink"), INLINE.style("mute"), INLINE.style("ink", bold=True)
BLUE, RED, GOOD = INLINE.style("blue"), INLINE.style("red", bold=True), INLINE.style("good", bold=True)
OK, REVIEW, FAILED = 0, 1, 2


class Problem(Exception):
    """À expliquer à l'utilisateur, sans trace Python."""


def emit(*lines: Line, stream=None) -> None:
    depth = color_depth(stream)
    for line in lines:
        text = encode(line, depth)
        print(text.rstrip() if depth < 0 else text, file=stream)


def say(text: str, style: Style = INK) -> None:
    emit([(text, style)])


def dump(value) -> int:
    # ensure_ascii : aucun caractère venu du serveur n'agit sur le terminal.
    print(json.dumps(value, indent=2))
    return OK


def room() -> int:
    return max(40, min(120, shutil.get_terminal_size((100, 40)).columns))


def interactive() -> bool:
    return sys.stdin.isatty() and sys.stderr.isatty()


def ask(question: str) -> str:
    """Pose la question sur la sortie d'erreur : la sortie normale reste exploitable."""
    print(question, end="", file=sys.stderr, flush=True)
    try:
        return input().strip()
    except EOFError:
        return ""


def confirm(args, question: str) -> None:
    if args.yes:
        return
    if not interactive():
        raise Problem("confirmation nécessaire : ajoutez --yes")
    if ask(f"{question} [o/N] ").lower() not in ("o", "oui", "y", "yes"):
        raise Problem("abandonné, rien n'a changé")


# --- Connexion ---

def sign_in(api: Api, known: dict, choose: bool = False) -> None:
    """Demande le mot de passe, ou le lit dans l'environnement pour un script."""
    username, password = os.environ.get("HIDS_USERNAME"), os.environ.get("HIDS_PASSWORD")
    if username and password:
        api.login(username, password)
        return
    if not interactive():
        raise Problem("session absente ou expirée : lancez « hids login », "
                      "ou définissez HIDS_USERNAME et HIDS_PASSWORD")
    usual = username or known.get("username")
    print(f"Connexion à {api.server}", file=sys.stderr)
    for left in (2, 1, 0):
        username = usual
        if choose or not usual:
            username = ask(f"Compte{f' [{usual}]' if usual else ''} : ") or usual or ""
        password = getpass.getpass(f"Mot de passe de {username} : ")
        try:
            api.login(username, password)
            break
        except Unauthorized as exc:
            if not left:
                raise
            print(f"{clean(exc)}.", file=sys.stderr)
    known.update(server=api.server, username=username, token=api.token)
    known["saved"] = session.save({k: v for k, v in known.items() if k != "saved"})


def connect(args) -> tuple[Api, dict]:
    known = session.load()
    asked = args.server or os.environ.get("HIDS_SERVER")
    server = (asked or known.get("server") or DEFAULT_SERVER).rstrip("/")
    if known.get("server") != server:
        known = {}  # le jeton d'un serveur n'est jamais envoyé à un autre
    ca = args.ca_file or os.environ.get("HIDS_CA_FILE")
    plaintext = args.allow_plaintext or known.get("allow_plaintext", False)
    server = check_server(server, plaintext, "votre mot de passe et la liste des fichiers")
    known.update(server=server, allow_plaintext=plaintext, ca=os.path.abspath(ca) if ca else known.get("ca"))
    given = os.environ.get("HIDS_TOKEN")
    api = Api(server, known["ca"], given or known.get("token"))
    if not given:
        api.on_unauthorized = lambda: sign_in(api, known)
    return api, known


def login(args) -> int:
    if args.url:
        args.server = args.url
    api, known = connect(args)
    api.token = None
    sign_in(api, known, choose=True)
    me = api.me()
    say(f"Connecté à {api.server} : {clean(me['username'])}, {'administrateur' if me['is_admin'] else 'lecteur'}", GOOD)
    if known.get("saved") is False:
        say("La session n'a pas pu être enregistrée : elle sera redemandée à chaque commande.", MUTE)
    return OK


def logout(_args) -> int:
    say("Session effacée de cet ordinateur." if session.clear() else "Aucune session enregistrée.")
    return OK


# --- Désigner un élément ou une machine ---

def host_of(api: Api, name: str | None) -> dict | None:
    if name is None:
        return None
    hosts = api.hosts()
    found = [h for h in hosts if h["id"] == name] or [h for h in hosts if h["name"] == name]
    if not found and name == "local":
        found = [h for h in hosts if h["local"]]
    if len(found) == 1:
        return found[0]
    if found:
        raise Problem(f"plusieurs machines s'appellent {name}, utilisez leur identifiant : "
                      + ", ".join(h["id"] for h in found))
    raise Problem(f"machine inconnue : {name}. Machines : " + ", ".join(clean(h["name"]) for h in hosts))


def host_id(api: Api, args) -> str | None:
    host = host_of(api, args.host)
    return host["id"] if host else None


def resolve(api: Api, target: str, args, kinds=("file", "folder")) -> dict:
    """`target` : un chemin surveillé, une adresse IP, ou `file:3` comme l'affiche `hids list`."""
    items = api.paths(host_id(api, args)) + (api.ips() if "ip" in kinds else [])
    kind, _, number = target.partition(":")
    if kind in labels.PLURAL and number.isdigit():
        found = [i for i in items if i["kind"] == kind and i["id"] == int(number)]
    else:
        wanted = target.rstrip("/") or target
        found = [i for i in items if (i.get("path") or i.get("ip")) == wanted]
    if len(found) == 1:
        return found[0]
    if found:
        raise Problem("plusieurs éléments correspondent, précisez --host ou l'identifiant : " + ", ".join(
            f"{i['kind']}:{i['id']} ({clean(i.get('host_name') or i['kind'])})" for i in found))
    near = [views.name_of(i) for i in items if target in (i.get("path") or i.get("ip"))][:5]
    raise Problem(f"{target} n'est pas surveillé" + (f". Vouliez-vous dire : {', '.join(near)} ?" if near else ""))


# --- Lecture ---

def status(args) -> int:
    api, _ = connect(args)
    host = host_of(api, args.host)
    items, health, catalog = api.paths(host and host["id"]), api.health(), api.catalog()
    review, problems = views.to_review(items), views.health_problems(health)
    code = REVIEW if review or problems else OK
    if args.json:
        dump({"ok": code == OK, "health": health, "items": len(items), "to_review": review})
        return code
    number, text = views.headline(items)
    hosts = {i["host_id"]: i["host_name"] for i in items}
    where = host["name"] if host else health["host_name"] if len(hosts) < 2 else labels.count(len(hosts), "machine")
    title = f"{number} {text}" if number is not None else text
    altered = any(i["integrity"] in ("changed", "missing") for i in items)
    emit([], [(clean(where), MUTE)], [(title, RED if altered else BOLD)])
    if items:
        emit([(views.coverage(items), MUTE)], [], *views.wall(items, room(), 17, INLINE, on_slab=False))
    for problem in problems:
        emit([("! ", INLINE.style("amber", bold=True)), (problem, INK)])
    if review:
        emit([], [("À examiner", BOLD)], *views.review_list(items, catalog, room(), INLINE, 10))
        if len(review) > 10:
            say(f"et {labels.count(len(review) - 10, 'autre')} : hids list --review", MUTE)
        first = review[0]
        twins = sum(i["path"] == first["path"] for i in items) > 1
        target = f"{first['kind']}:{first['id']}" if twins else views.name_of(first)
        emit([], [("hids show ", BLUE), (target, BLUE), ("  pour comprendre ce changement", MUTE)])
    elif not items:
        emit([("hids add --essentials", BLUE), ("  surveille les fichiers que visent les attaquants", MUTE)])
    emit([])
    return code


def list_items(args) -> int:
    api, _ = connect(args)
    chosen = host_id(api, args)
    items = api.paths(chosen)
    ips = [] if chosen or args.review else api.ips()
    if args.review:
        items = views.to_review(items)
    if args.json:
        return dump(items + ips)
    several = len({i["host_id"] for i in items}) > 1
    names = max((width(clean(i["host_name"])) for i in items), default=0)
    for item in items:
        line = [views.state(item, INLINE), (f"{item['kind'] + ':' + str(item['id']):<11}", MUTE)]
        if several:
            line += fit([(clean(item["host_name"]), BLUE)], names + 2)
        line.append((views.name_of(item), BOLD if item["integrity"] in labels.TO_REVIEW else INK))
        paused = "" if item["status"] == "active" else f", {labels.STATUS[item['status']]}"
        emit([*line, (f"  {labels.FREQUENCY[item['frequency']]}{paused}, {labels.ago(item['last_scan'])}", MUTE)])
    for item in ips:
        seen = item["last_status"] or {}
        text = ("? Non vérifiée" if seen.get("error") else "● Connectée" if seen.get("is_active") else "○ Absente")
        emit([(f"{text:<15}", RED if seen.get("is_active") else MUTE), (f"ip:{item['id']:<6}", MUTE),
              (views.name_of(item), INK), (f"  {labels.FREQUENCY[item['frequency']]}", MUTE)])
    if not items and not ips:
        say("Rien à examiner." if args.review else "Aucun élément surveillé.", MUTE)
    return OK


def show(args) -> int:
    api, _ = connect(args)
    item = resolve(api, args.target, args)
    diff, history = api.changes(item), api.history(item, limit=8)
    # Relu en dernier : l'état affiché est celui dont on montre les changements.
    item = api.item(item)
    if args.json:
        return dump({"item": item, "changes": diff, "history": history})
    wide = room()
    emit([], [(views.name_of(item), BOLD)],
         [views.state(item, INLINE), (f"sur {clean(item['host_name'])}, contrôle {labels.FREQUENCY[item['frequency']]}, "
                                      f"surveillance {labels.STATUS[item['status']]}", MUTE)], [])
    if item["last_error"]:
        emit([(f"Ce contrôle échoue : {clean(item['last_error'])}", RED)], [])
    emit(*views.compare(item, history["references"], wide, INLINE), [], *views.changes(diff, item, wide, INLINE))
    if diff["sensitive"]:
        emit([], *views.why(diff["sensitive"], wide, INLINE))
    if history["references"]:
        emit([], *views.references(history["references"], wide, INLINE))
    if history["events"]:
        emit([], [("Derniers événements", BOLD)], *(events.line(e, INLINE) for e in history["events"]))
    if diff["changes_total"]:
        emit([], [("hids accept ", BLUE), (clean(args.target) + (f" --host {clean(args.host)}" if args.host else ""), BLUE), ("  si ce changement est légitime", MUTE)])
    emit([])
    return OK


def log(args) -> int:
    api, _ = connect(args)
    filters = {"host_id": host_id(api, args), "alerts": True if args.alerts else None, "contains": args.grep}
    if args.target:
        item = resolve(api, args.target, args, ("file", "folder", "ip"))
        filters.update(kind=item["kind"], item_id=item["id"])
    names = [width(clean(h["name"])) for h in api.hosts()]
    column = min(24, max(names)) if args.host is None and len(names) > 1 else 0

    def write(event: dict) -> None:
        if args.json:
            print(json.dumps(event), flush=True)
        else:
            emit(events.line(event, INLINE, column))
            sys.stdout.flush()

    # Relevé avant la lecture : rien ne se perd entre les deux.
    newest = api.events(limit=1)["items"]
    last = newest[0]["seq"] if newest else 0
    for event in reversed(api.events(limit=args.number, **filters)["items"] if args.number else []):
        last = max(last, event["seq"])
        write(event)
    lost = False
    while args.follow:
        time.sleep(2)
        try:
            page = api.events(after=last, limit=500, **filters)["items"]
        except Unreachable as exc:
            if not lost:
                print(f"{clean(exc)} : nouvelle tentative toutes les 2 secondes", file=sys.stderr)
            lost = True
            continue
        if lost:
            print("Serveur de retour, reprise sans perte.", file=sys.stderr)
            lost = False
        for event in page:
            last = event["seq"]
            write(event)
    return OK


def hosts(args) -> int:
    api, _ = connect(args)
    rows = api.hosts()
    if args.json:
        return dump(rows)
    for host in rows:
        counts = host["counts"]
        review = sum(counts[k] for k in labels.TO_REVIEW)
        color = INLINE.style(labels.HOST_COLOR.get(host["status"], "mute"), bold=True)
        emit([(f"● {labels.HOST_STATUS.get(host['status'], '?'):<12}", color), (clean(host["name"]), BOLD),
              (f"  {clean(host['os'])}", MUTE), ("  ce serveur" if host["local"] else "", BLUE)],
             [(" " * 14 + f"{labels.count(counts['files'], 'fichier')}, {labels.count(counts['folders'], 'dossier')}, ", MUTE),
              (f"{review} à examiner", RED if review else MUTE),
              (f", vu {labels.ago(host['last_seen'])}, {host['id']}", MUTE)])
    return OK


def verify(args) -> int:
    api, _ = connect(args)
    result = api.verify()
    if args.json:
        dump(result)
        return OK if result["ok"] else REVIEW
    journal, sealed = result["journal"], result["baselines"]
    for good, text, errors in (
            (journal["ok"], labels.count(journal["checked"], "événement scellé", "événements scellés"), [journal["error"]]),
            (sealed["ok"], labels.count(sealed["checked"], "référence scellée", "références scellées"), sealed["errors"])):
        emit([("= " if good else "≠ ", GOOD if good else RED), (text + (", intacts" if good else ""), INK)])
        for error in errors if not good else []:
            emit([(f"  {clean(error)}", RED)])
    if result["ok"]:
        say("Aucune falsification détectée.", GOOD)
    else:
        say("Le journal ou les références ont été falsifiés.", RED)
    return OK if result["ok"] else REVIEW


# --- Actions ---

def kind_of(target: str, folder: bool) -> str:
    try:
        ipaddress.ip_address(target)
        return "ip"
    except ValueError:
        return "folder" if folder or target.rstrip("/\\") != target else "file"


def add(args) -> int:
    api, _ = connect(args)
    wanted = [(kind_of(t, args.folder), t) for t in args.targets] + (list(labels.ESSENTIALS) if args.essentials else [])
    if not wanted:
        raise Problem("indiquez un chemin, une adresse IP, ou --essentials")
    chosen, catalog, code = host_id(api, args), api.catalog(), OK
    for kind, target in wanted:
        try:
            item = api.add(kind, target, labels.EVERY[args.every], chosen)
        except Unauthorized:
            raise
        except ApiError as exc:
            if exc.status == 409:
                say(f"= {clean(target)} : déjà surveillé", MUTE)
                continue
            if exc.status not in (400, 422):
                raise
            hint = " (option --folder)" if kind == "file" and "dossier" in str(exc) else ""
            emit([("≠ ", RED), (f"{clean(target)} : {clean(exc)}{hint}", INK)], stream=sys.stderr)
            code = FAILED
            continue
        emit([("+ ", GOOD), (views.name_of(item), BOLD), (f"  {labels.KIND[kind][0].lower() + labels.KIND[kind][1:]}, {labels.FREQUENCY[item['frequency']]}", MUTE)])
        reason = explain(catalog, target) if kind != "ip" else None
        if reason:
            say(f"  {clean(reason['why'])}", MUTE)
    return code


def accept(args) -> int:
    api, _ = connect(args)
    item = resolve(api, args.target, args)
    diff = api.changes(item)
    if diff.get("failed"):
        raise Problem(clean(diff["failed"]))
    if not diff["changes_total"]:
        say("Rien à valider : l'état observé est celui de la référence.")
        return OK
    reason = args.reason
    if args.signature:
        # Pour un script : la signature prouve que cet état précis a été examiné.
        if not reason:
            raise Problem("--signature demande aussi --reason")
        signature = args.signature
    elif not interactive():
        raise Problem("sans terminal, indiquez l'état examiné : --signature, donné par « hids show … --json »")
    else:
        signature, wide = diff["signature"], room()
        emit([], [(views.name_of(item), BOLD)], [], *views.changes(diff, item, wide, INLINE), [])
        if diff["sensitive"]:
            emit(*views.why(diff["sensitive"], wide, INLINE), [])
        emit([("Ce changement est-il légitime ?", BOLD)],
             [("Savez-vous qui l'a fait, et quand ? Était-il prévu ? Le contenu est-il celui attendu ?", INK)],
             [("Sinon, ne validez pas : rétablissez le fichier et enquêtez.", MUTE)], [])
        if reason:
            confirm(args, f"Valider avec le motif « {reason} » ?")
        else:
            reason = ask("Motif, inscrit au journal (vide pour abandonner) : ")
            if not reason:
                raise Problem("abandonné, la référence n'a pas changé")
    made = api.accept(item, signature, reason)
    say(f"Référence v{made['version']} enregistrée. Les précédentes sont conservées.", GOOD)
    return OK


def scan(args) -> int:
    """Analyse, puis attend le résultat."""
    api, _ = connect(args)
    item = resolve(api, args.target, args, ("file", "folder", "ip"))
    before = item["last_scan"]
    api.scan(item)
    end = time.monotonic() + args.wait
    while time.monotonic() < end:
        time.sleep(0.3)
        item = api.item(item)
        if item["last_scan"] != before:
            if item["kind"] == "ip":
                say(f"{views.name_of(item)} : contrôle terminé")
                return OK
            emit([views.state(item, INLINE), (views.name_of(item), BOLD)])
            return REVIEW if item["integrity"] in labels.TO_REVIEW else OK
    say("Contrôle demandé, le résultat n'est pas encore arrivé.", MUTE)
    return OK


def set_status(args) -> int:
    api, _ = connect(args)
    item = resolve(api, args.target, args, ("file", "folder", "ip"))
    api.set_status(item, args.status)
    say(f"{views.name_of(item)} : surveillance {labels.STATUS[args.status]}")
    return OK


def every(args) -> int:
    api, _ = connect(args)
    item = resolve(api, args.target, args, ("file", "folder", "ip"))
    api.set_frequency(item, labels.EVERY[args.period])
    say(f"{views.name_of(item)} : contrôle {labels.FREQUENCY[labels.EVERY[args.period]]}")
    return OK


def remove(args) -> int:
    api, _ = connect(args)
    item = resolve(api, args.target, args, ("file", "folder", "ip"))
    confirm(args, f"Ne plus surveiller {views.name_of(item)} ? Son historique est conservé.")
    api.remove(item)
    say(f"{views.name_of(item)} n'est plus surveillé. Le retrait est inscrit au journal.")
    return OK


def show_invitation(made: dict) -> None:
    emit([("À coller sur la machine à surveiller, avant le ", INK), (labels.when(made["expires_at"]), BOLD), (" :", INK)],
         [], [(clean(made["command"]), BLUE)], [], [("Cette invitation ne sert qu'une fois, et n'est montrée qu'ici.", MUTE)])


def enroll(args) -> int:
    api, _ = connect(args)
    made = api.enroll(args.name)
    if args.json:
        return dump(made)
    show_invitation(made)
    return OK


def revoke(args) -> int:
    api, _ = connect(args)
    host = host_of(api, args.name)
    confirm(args, f"Révoquer l'agent de {clean(host['name'])} ? Ses références et son journal sont conservés.")
    api.revoke(host["id"])
    say(f"{clean(host['name'])} : agent révoqué")
    return OK


# --- Comprendre ---

def learn(args) -> int:
    if not args.scenario:
        emit([], [("Mettez-vous à la place de l'attaquant", BOLD)],
             [("Rien n'est modifié sur la machine : ce sont des textes comparés.", MUTE)], [])
        for item in SCENARIOS:
            emit([(f"  hids learn {item.id:<6}", BLUE), (f"{item.title:<38}", INK), (item.path, MUTE)])
        emit([])
        return OK
    chosen = next(s for s in SCENARIOS if s.id == args.scenario)
    wide = min(room(), 90)
    moving = sys.stdout.isatty() and interactive() and not args.no_pause
    emit([], [(chosen.title, BOLD)], [])
    if moving:
        emit([("Avant  ", MUTE), (chosen.path, BLUE)],
             *([(f"   {line}", INK)] for line in chosen.before or ("(le fichier n'existe pas)",)), [])
        ask("Entrée pour lancer l'attaque… ")
        emit([])
    emit(*views.scenario(chosen, True, wide, INLINE), [])
    return OK


def fingerprint(args) -> int:
    """Dessine l'empreinte d'un fichier de cet ordinateur, ou d'un texte."""
    import hashlib

    digest = hashlib.sha256()
    if args.text is not None:
        digest.update(args.text.encode())
    elif args.file:
        try:
            with open(args.file, "rb") as handle:
                while chunk := handle.read(1 << 20):
                    digest.update(chunk)
        except OSError as exc:
            raise Problem(f"{args.file} : {exc.strerror}") from exc
    else:
        raise Problem("indiquez un fichier, ou --text \"…\"")
    value = digest.hexdigest()
    emit([], *([(f"  {row}", BLUE)] for row in prints.draw(value, 13)), [], [(f"  {value}", INK)], [])
    return OK
