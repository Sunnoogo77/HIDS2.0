"""Accès à l'API du serveur. Toute la version terminal passe par ici."""
from __future__ import annotations

import http.client
import json
from fnmatch import fnmatchcase
from urllib.parse import quote, urlencode

from app.cli.labels import PLURAL, RANK
from app.core.http_client import HttpClient

try:
    from app.cli.version import VERSION  # écrit par bundle.py
except ImportError:
    VERSION = "dev"

PAGE = 5000


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class Unauthorized(ApiError):
    """Session absente, expirée ou refusée."""


class Unreachable(ApiError):
    """Le serveur ne répond pas, ou pas comme un serveur HIDS."""


def _detail(reply) -> str | None:
    detail = reply.get("detail") if isinstance(reply, dict) else None
    if isinstance(detail, list):  # erreur de validation : une entrée par champ
        return " ; ".join(str(e.get("msg", "")).replace("Value error, ", "") for e in detail if isinstance(e, dict))
    return str(detail) if detail else None


class Api:
    def __init__(self, server: str, ca_file: str | None = None, token: str | None = None):
        self.server, self.token = server, token
        self.http = HttpClient(server, ca_file)
        # Renouvelle la session ; l'appel refusé est alors rejoué une fois.
        self.on_unauthorized = None

    def call(self, method: str, path: str, body=None, form: dict | None = None, timeout: float = 30):
        try:
            return self._call(method, path, body, form, timeout)
        except Unauthorized:
            if form is not None or self.on_unauthorized is None:
                raise
            self.on_unauthorized()
            return self._call(method, path, body, form, timeout)

    def _call(self, method: str, path: str, body, form: dict | None, timeout: float):
        headers = {"User-Agent": f"hids-cli/{VERSION}", "Accept": "application/json"}
        data = None
        if form is not None:
            data, headers["Content-Type"] = urlencode(form).encode(), "application/x-www-form-urlencoded"
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        if self.token and form is None:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            status, _, raw = self.http.request(method, "/api" + path, data, headers, timeout)
        except (OSError, http.client.HTTPException) as exc:
            raise Unreachable(f"{self.server} ne répond pas ({exc or type(exc).__name__})") from exc
        try:
            reply = json.loads(raw) if raw else None
        except ValueError:
            raise Unreachable(f"{self.server} a répondu autre chose qu'un serveur HIDS (HTTP {status})",
                              status) from None
        if 200 <= status < 300:
            return reply
        message = _detail(reply) or f"HTTP {status}"
        raise (Unauthorized if status == 401 else Unreachable if status >= 500 else ApiError)(message, status)

    def get(self, path: str, **params):
        query = urlencode({k: str(v).lower() if isinstance(v, bool) else v for k, v in params.items() if v is not None})
        return self.call("GET", path + (f"?{query}" if query else ""))

    def login(self, username: str, password: str) -> None:
        self.token = self.call("POST", "/auth/login", form={"username": username, "password": password})["access_token"]

    # --- Lecture ---

    def me(self) -> dict:
        return self.get("/users/me")

    def _all(self, kind: str, host_id: str | None) -> list:
        out = []
        while True:
            page = self.get(f"/monitoring/{PLURAL[kind]}", skip=len(out), limit=PAGE, host_id=host_id)
            out += page
            if len(page) < PAGE:
                return [{**item, "kind": kind} for item in out]

    def paths(self, host_id: str | None = None) -> list[dict]:
        """Fichiers et dossiers, ce qui demande une décision en premier."""
        items = self._all("file", host_id) + self._all("folder", host_id)
        items.sort(key=lambda i: i["path"])
        items.sort(key=lambda i: i.get("changed_at") or "", reverse=True)
        items.sort(key=lambda i: (RANK.get(i["integrity"], 1), i["path"] if i["integrity"] in ("ok", "pending") else ""))
        return items

    def ips(self) -> list[dict]:
        return self._all("ip", None)

    def item_url(self, item: dict, suffix: str = "") -> str:
        return f"/monitoring/{PLURAL[item['kind']]}/{item['id']}{suffix}"

    def item(self, item: dict) -> dict:
        return {**self.get(self.item_url(item)), "kind": item["kind"]}

    def changes(self, item: dict) -> dict:
        """Une référence falsifiée est un résultat à montrer, pas une panne."""
        try:
            return self.get(self.item_url(item, "/changes"))
        except ApiError as exc:
            if exc.status != 409:
                raise
            return {"failed": str(exc), "changes": [], "changes_total": 0, "signature": None, "sensitive": None}

    def history(self, item: dict, limit: int = 30) -> dict:
        return self.get(self.item_url(item, "/history"), limit=limit)

    def events(self, **filters) -> dict:
        return self.get("/events", **filters)

    def catalog(self) -> list[dict]:
        return self.get("/monitoring/catalog")

    def hosts(self) -> list[dict]:
        return self.get("/hosts")

    def health(self) -> dict:
        return self.get("/engine/health")

    # --- Actions, réservées aux administrateurs ---

    def scan(self, item: dict) -> None:
        self.call("POST", self.item_url(item, "/scan-now"))

    def accept(self, item: dict, signature: str, reason: str) -> dict:
        """`signature` désigne l'état examiné : s'il a bougé depuis, le serveur refuse."""
        return self.call("POST", self.item_url(item, "/accept"), {"signature": signature, "reason": reason})

    def add(self, kind: str, target: str, frequency: str, host_id: str | None = None) -> dict:
        body = {"ip" if kind == "ip" else "path": target, "frequency": frequency}
        if host_id and kind != "ip":
            body["host_id"] = host_id
        return {**self.call("POST", f"/monitoring/{PLURAL[kind]}", body), "kind": kind}

    def set_status(self, item: dict, status: str) -> None:
        self.call("PATCH", self.item_url(item, "/status"), {"status": status})

    def set_frequency(self, item: dict, frequency: str) -> None:
        self.call("PATCH", self.item_url(item, "/frequency"), {"frequency": frequency})

    def remove(self, item: dict) -> None:
        self.call("DELETE", self.item_url(item))

    def enroll(self, name: str | None, host_id: str | None = None) -> dict:
        return self.call("POST", "/hosts/enroll", {"name": name, "host_id": host_id})

    def revoke(self, host_id: str) -> None:
        self.call("DELETE", f"/hosts/{quote(host_id, safe='')}")

    def verify(self) -> dict:
        return self.call("GET", "/integrity/verify", timeout=600)


def explain(catalog: list, path: str) -> dict | None:
    """Entrée du catalogue pour un chemin. Un dossier est expliqué par ce qu'il contient."""
    normal = path.replace("\\", "/")
    if normal[1:2] == ":":
        normal = normal.lower()
    return next((c for p in (normal, normal + "/") for c in catalog if fnmatchcase(p, c["pattern"])), None)
