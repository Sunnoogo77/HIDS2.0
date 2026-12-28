"""Tableau de bord plein écran.

Le fil principal dessine et lit les touches ; un second interroge le serveur.
Seul le fil principal modifie l'état : l'autre lui confie ses résultats (`post`).
"""
from __future__ import annotations

import sys
import threading
import time
from collections import deque
from typing import Callable, NamedTuple, Optional

from app.cli import commands, labels, screens, views
from app.cli.api import Api, ApiError, Unauthorized
from app.cli.scenarios import SCENARIOS
from app.cli.style import clean, width
from app.cli.terminal import Terminal

POLL, REFRESH = 2.0, 15.0
JOURNAL_STEP, JOURNAL_MAX = 200, 1000
REVEAL_SECONDS = 0.7


class Prompt:
    """Une ligne à saisir, ou une question à laquelle répondre par o ou n."""

    def __init__(self, label: str, done: Callable[[str], None], text: str = "", choice: bool = False):
        self.label, self.done, self.text, self.choice, self.cursor = label, done, text, choice, len(text)

    def key(self, key: str) -> Optional[str]:
        """« done » ou « cancel » quand c'est fini."""
        if key in ("escape", "quit"):
            return "cancel"
        if self.choice:
            return "done" if key in ("o", "O", "y") else "cancel"
        if key == "enter":
            return "done"
        if key == "backspace" and self.cursor:
            self.text = self.text[:self.cursor - 1] + self.text[self.cursor:]
            self.cursor -= 1
        elif key == "delete":
            self.text = self.text[:self.cursor] + self.text[self.cursor + 1:]
        elif key == "clear":
            self.text, self.cursor = "", 0
        elif key in ("left", "right"):
            self.cursor = max(0, min(len(self.text), self.cursor + (1 if key == "right" else -1)))
        elif key in ("home", "end"):
            self.cursor = 0 if key == "home" else len(self.text)
        elif len(key) == 1 and key.isprintable():
            self.text = self.text[:self.cursor] + key + self.text[self.cursor:]
            self.cursor += 1
        return None


class Wanted(NamedTuple):
    """Ce que l'écran demande au serveur. Une réponse à une autre demande est jetée."""

    host_id: Optional[str]
    opened: Optional[tuple]
    journal: Optional[tuple]


class App:
    def __init__(self, api: Api, me: dict, host_id: Optional[str], wake: Callable[[], None], depth: int = 24):
        self.api, self.me, self.host_id, self.wake, self.depth = api, me, host_id, wake, depth
        self.screen, self.back = "overview", "watch"
        self.items, self.hosts, self.alerts, self.journal, self.catalog = [], [], [], [], []
        self.health, self.journal_total, self.loaded = {}, 0, False
        self.opened, self.detail, self.scroll = None, None, 0
        self.selected: dict = {}
        self.filter, self.only_review, self.only_alerts = "", False, False
        self.journal_limit = JOURNAL_STEP
        self.prompt, self.help, self.aside = None, False, None
        self.toast, self.toast_until, self.problem = None, 0.0, None
        self.attack = None
        self.running, self.expired = True, False
        self._inbox: deque = deque()
        self._nudge = threading.Event()

    # --- État affiché ---

    def place(self) -> str:
        if self.host_id:
            return next((h["name"] for h in self.hosts if h["id"] == self.host_id), "?")
        if len(self.hosts) > 1:
            return labels.count(len(self.hosts), "machine")
        return self.hosts[0]["name"] if self.hosts else ""

    def host_width(self) -> int:
        """Largeur de la colonne des machines. 0 : une seule est affichée, son nom est en haut."""
        if self.host_id or len(self.hosts) < 2:
            return 0
        return min(18, max(width(clean(h["name"])) for h in self.hosts))

    def visible_items(self) -> list:
        wanted = self.filter.lower()
        return [i for i in (views.to_review(self.items) if self.only_review else self.items)
                if wanted in i["path"].lower() or wanted in i["host_name"].lower()]

    def rows(self) -> list:
        return {"overview": lambda: views.to_review(self.items), "watch": self.visible_items,
                "journal": lambda: self.journal, "hosts": lambda: self.hosts, "learn": lambda: SCENARIOS,
                "item": list}[self.screen]()

    @staticmethod
    def key_of(row):
        if isinstance(row, dict):
            return row.get("seq") or (row.get("kind"), row["id"])
        return row.id

    def index(self, rows) -> int:
        """Position de la sélection, qui suit son élément quand la liste bouge."""
        key, last = self.selected.get(self.screen, (None, 0))
        found = next((n for n, row in enumerate(rows) if self.key_of(row) == key), min(last, max(0, len(rows) - 1)))
        if rows and key is not None:
            self.selected[self.screen] = (self.key_of(rows[found]), found)
        return found

    def move(self, step: int) -> None:
        rows = self.rows()
        if rows:
            place = max(0, min(len(rows) - 1, self.index(rows) + step))
            # Tout en haut, on suit ce qui arrive au lieu de suivre une ligne.
            self.selected[self.screen] = (None, 0) if place == 0 else (self.key_of(rows[place]), place)
            if self.screen == "journal" and place == len(rows) - 1 and self.journal_limit < JOURNAL_MAX:
                self.journal_limit += JOURNAL_STEP
                self.nudge()

    def current(self):
        if self.screen == "item":
            return self.opened
        rows = self.rows()
        return rows[self.index(rows)] if rows else None

    def reveal(self) -> float:
        return 1.0 if self.attack is None else min(1.0, (time.monotonic() - self.attack) / REVEAL_SECONDS)

    def hints(self) -> list:
        admin = self.me["is_admin"]
        out = {
            "overview": [("Entrée", "examiner")],
            "watch": [("Entrée", "ouvrir"), ("/", "filtrer"), ("e", "à examiner")],
            "item": [("Échap", "retour"), ("↑↓", "défiler")],
            "journal": [("/", "filtrer"), ("e", "alertes")],
            "hosts": [("Entrée", "voir cette machine")],
            "learn": [("Entrée", "rejouer" if self.attack else "attaquer"), ("PgDn", "défiler")],
        }[self.screen]
        if admin and self.screen == "item":
            if self.detail and self.detail["changes"]["changes_total"]:
                out.append(("v", "valider"))
        if admin and self.screen in ("watch", "item"):
            out += [("s", "contrôler"), ("p", "suspendre"), ("x", "retirer")]
        if admin and self.screen in ("overview", "watch"):
            out.append(("a", "ajouter"))
        if admin and self.screen == "hosts":
            out.append(("i", "inviter"))
        if self.host_id:
            out.append(("m", "autre machine"))
        return [*out, ("?", "aide"), ("q", "quitter")]

    def say(self, text: str, bad: bool = False) -> None:
        self.toast, self.toast_until = (text, bad), time.monotonic() + (8 if bad else 4)

    # --- Échanges avec le serveur ---

    def post(self, call: Callable[[], None]) -> None:
        self._inbox.append(call)
        self.wake()

    def drain(self) -> None:
        while self._inbox:
            self._inbox.popleft()()

    def nudge(self) -> None:
        self._nudge.set()

    def wanted(self) -> Wanted:
        opened = self.opened if self.screen == "item" else None
        return Wanted(self.host_id, opened and (opened["kind"], opened["id"]),
                      (self.only_alerts, self.filter, self.journal_limit) if self.screen == "journal" else None)

    def fetch(self, wanted: Wanted) -> dict:
        """Dans le fil du réseau : lit tout ce que l'écran montre, sans toucher à l'état."""
        api, host = self.api, wanted.host_id
        new = {"items": api.paths(host), "hosts": api.hosts(), "health": api.health(),
               "alerts": api.events(alerts=True, limit=40, host_id=host)["items"]}
        if not self.catalog:
            new["catalog"] = api.catalog()
        if wanted.journal:
            alerts, text, limit = wanted.journal
            page = api.events(alerts=alerts or None, contains=text or None, limit=limit, host_id=host)
            new.update(journal=page["items"], journal_total=page["total"])
        if wanted.opened:
            found = next((i for i in new["items"] if (i["kind"], i["id"]) == wanted.opened), None)
            if found:
                new.update(opened=found, detail={"changes": api.changes(found), "history": api.history(found)})
            else:
                new["gone"] = True
        return new

    def receive(self, wanted: Wanted, new: dict) -> None:
        self.problem = None
        if wanted != self.wanted():
            return
        if new.pop("gone", False):
            self.screen = self.back
            self.say("Cet élément n'est plus surveillé")
        for name, value in new.items():
            setattr(self, name, value)
        self.loaded = True

    def poll(self) -> None:
        """Fil du réseau. Un numéro de journal qui avance signale qu'il y a du nouveau."""
        seen = None
        while self.running:
            try:
                wanted = self.wanted()
                newest = self.api.events(limit=1)["items"]
                state = (wanted, newest[0]["seq"] if newest else 0, int(time.monotonic() / REFRESH))
                if state != seen:
                    new = self.fetch(wanted)
                    seen = state
                    self.post(lambda wanted=wanted, new=new: self.receive(wanted, new))
            except Unauthorized:
                self.post(self._expire)
                seen = None
                self._nudge.wait()
            except ApiError as exc:
                seen = None
                self.post(lambda text=str(exc): setattr(self, "problem", f"{text}. Nouvelle tentative en cours."))
            except Exception as exc:  # une réponse inattendue ne doit pas figer l'écran en silence
                seen = None
                self.post(lambda text=f"{type(exc).__name__} : {exc}": setattr(self, "problem", text))
            if self._nudge.wait(POLL):
                seen = None  # l'utilisateur vient d'agir : tout relire
            self._nudge.clear()

    def _expire(self) -> None:
        self.expired = True

    def act(self, call: Callable[[], object], done) -> None:
        """Lance une action sans figer l'écran. `done` : message, ou fonction du résultat."""
        def work():
            try:
                result = call()
            except Unauthorized:
                self.post(self._expire)
                self.post(lambda: self.say("Session expirée : l'action n'a pas été faite", True))
            except ApiError as exc:
                self.post(lambda text=str(exc): self.say(text, True))
            else:
                self.post(lambda: done(result) if callable(done) else self.say(done))
            self.nudge()
        threading.Thread(target=work, daemon=True).start()

    # --- Touches ---

    def go(self, screen: str) -> None:
        if screen != self.screen:
            self.screen, self.filter, self.scroll, self.attack = screen, "", 0, None
            self.journal_limit = JOURNAL_STEP
            self.nudge()

    def open(self, item: dict) -> None:
        self.back = self.screen
        self.opened, self.detail, self.scroll, self.screen = item, None, 0, "item"
        self.nudge()

    def ask(self, label: str, done, text: str = "", choice: bool = False) -> None:
        self.prompt = Prompt(label, done, text, choice)

    def admin(self) -> bool:
        if not self.me["is_admin"]:
            self.say("Réservé aux administrateurs", True)
        return self.me["is_admin"]

    def key(self, key: str) -> None:
        if self.prompt:
            prompt, end = self.prompt, self.prompt.key(key)
            if end:
                self.prompt = None
            if end == "done":
                prompt.done(prompt.text.strip())
            return
        if key in ("quit", "q"):
            self.running = False
        elif self.help:
            self.help = False
        elif key == "?":
            self.help = True
        elif key in ("tab", "backtab") or (len(key) == 1 and key in "12345"):
            names = [name for name, _ in screens.TABS]
            here = names.index("watch" if self.screen == "item" else self.screen)
            self.go(names[int(key) - 1] if key.isdigit() else names[(here + (1 if key == "tab" else -1)) % 5])
        elif self.loaded:
            self._screen_key(key)

    def _screen_key(self, key: str) -> None:
        steps = {"up": -1, "k": -1, "down": 1, "j": 1, "pageup": -10, "pagedown": 10, "home": -10**9, "end": 10**9}
        if key in steps:
            if self.screen == "item" or (self.screen == "learn" and self.attack and key not in ("up", "down", "k", "j")):
                self.scroll = max(0, self.scroll + steps[key] * (2 if abs(steps[key]) == 1 else 1))
            else:
                self.move(steps[key])
                if self.screen == "learn":
                    self.attack, self.scroll = None, 0
        elif key == "enter":
            self._enter()
        elif key in ("escape", "left", "backspace"):
            self._escape()
        elif key == "/" and self.screen in ("watch", "journal"):
            self.ask("Filtrer :", self._set_filter, self.filter)
        elif key == "e" and self.screen in ("watch", "journal"):
            name = "only_review" if self.screen == "watch" else "only_alerts"
            setattr(self, name, not getattr(self, name))
            self.nudge()
        elif key == "m" and len(self.hosts) > 1:
            order = [None, *(h["id"] for h in self.hosts)]
            self._show_host(order[(order.index(self.host_id) + 1) % len(order)] if self.host_id in order else None)
        elif key in ACTIONS:
            screens_allowed, action = ACTIONS[key]
            if self.screen in screens_allowed and self.admin():
                action(self)

    def _enter(self) -> None:
        row = self.current()
        if row is None or self.screen in ("item", "journal"):
            return
        if self.screen in ("overview", "watch"):
            self.open(row)
        elif self.screen == "learn":
            self.attack, self.scroll = time.monotonic(), 0
        else:
            self._show_host(None if self.host_id == row["id"] else row["id"])
            self.go("watch")

    def _escape(self) -> None:
        if self.screen == "item":
            self.screen, self.scroll = self.back, 0
            self.nudge()
        elif self.attack is not None:
            self.attack, self.scroll = None, 0
        elif self.filter:
            self._set_filter("")
        elif self.only_review and self.screen == "watch":
            self.only_review = False
        elif self.only_alerts and self.screen == "journal":
            self.only_alerts = False
            self.nudge()
        elif self.host_id:
            self._show_host(None)

    def _set_filter(self, text: str) -> None:
        self.filter = text
        self.nudge()

    def _show_host(self, host_id: Optional[str]) -> None:
        self.host_id = host_id
        if self.screen == "item":
            self.screen = self.back
        self.selected = {}
        self.nudge()

    # --- Actions ---

    def _scan(self) -> None:
        item = self.current()
        if item:
            self.act(lambda: self.api.scan(item), f"Contrôle lancé : {views.name_of(item)}")
            # Un contrôle qui ne trouve rien n'écrit rien au journal : relire une fois terminé.
            threading.Timer(1.5, self.nudge).start()

    def _accept(self) -> None:
        diff = self.detail and self.detail["changes"]
        if not diff or not diff["changes_total"]:
            self.say("Rien à valider : l'état observé est celui de la référence")
            return
        item, signature = self.opened, diff["signature"]

        def done(reason: str) -> None:
            if len(reason) < 3:
                self.say("Abandonné : un motif d'au moins 3 caractères est nécessaire", True)
                return
            # La signature désigne l'état affiché au moment de la question.
            self.act(lambda: self.api.accept(item, signature, reason),
                     lambda made: self.say(f"Référence v{made['version']} enregistrée, les précédentes sont conservées"))

        self.ask("Motif de la validation :", done)

    def _pause(self) -> None:
        item = self.current()
        if not item:
            return
        name = views.name_of(item)
        if item["status"] != "active":
            self.act(lambda: self.api.set_status(item, "active"), f"Surveillance reprise : {name}")
            return
        self.ask(f"Suspendre la surveillance de {name} ?", lambda _: self.act(
            lambda: self.api.set_status(item, "paused"), f"Surveillance suspendue : {name}"), choice=True)

    def _remove(self) -> None:
        item = self.current()
        if item:
            name = views.name_of(item)
            self.ask(f"Ne plus surveiller {name} ? L'historique est conservé.", lambda _: self.act(
                lambda: self.api.remove(item), f"{name} n'est plus surveillé"), choice=True)

    def _add(self) -> None:
        def done(target: str) -> None:
            if target:
                kind = commands.kind_of(target, False)
                self.act(lambda: self.api.add(kind, target, "hourly", self.host_id), f"Surveillance ajoutée : {clean(target)}")

        self.ask("Chemin à surveiller (un dossier finit par /) :", done)

    def _invite(self) -> None:
        def show(made: dict) -> None:
            # Hors du plein écran : la commande se copie d'un bloc, sans coupure.
            self.aside = lambda: commands.show_invitation(made)

        self.ask("Nom de la machine (vide : son nom d'hôte) :",
                 lambda name: self.act(lambda: self.api.enroll(name or None), show))


ACTIONS = {
    "s": (("watch", "item"), App._scan), "v": (("item",), App._accept), "p": (("watch", "item"), App._pause),
    "x": (("watch", "item"), App._remove), "a": (("overview", "watch"), App._add), "i": (("hosts",), App._invite),
}


def run(args) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise commands.Problem("le tableau de bord demande un terminal ; essayez « hids status »")
    api, _ = commands.connect(args)
    me = api.me()  # demande le mot de passe avant de prendre l'écran
    host = commands.host_id(api, args)
    renew, api.on_unauthorized = api.on_unauthorized, None
    with Terminal() as terminal:
        app = App(api, me, host, terminal.wake, terminal.depth)
        threading.Thread(target=app.poll, daemon=True).start()
        size = None
        while app.running:
            app.drain()
            if app.expired:
                if renew is None:
                    raise commands.Problem("le jeton HIDS_TOKEN a expiré ou n'est plus accepté")
                terminal.suspend()
                renew()
                app.me, app.expired = api.me(), False
                terminal.resume()
                app.nudge()
            if app.aside:
                terminal.suspend()
                app.aside()
                commands.ask("Entrée pour revenir au tableau de bord… ")
                app.aside = None
                terminal.resume()
            if app.toast and time.monotonic() > app.toast_until:
                app.toast = None
            if terminal.size() != size:
                size = terminal.size()
                terminal.clear()
            terminal.draw(screens.frame(app, *size))
            for key in terminal.keys(0.04 if app.reveal() < 1 else 1.0):
                if key == "redraw":
                    terminal.clear()
                else:
                    app.key(key)
    return 0
