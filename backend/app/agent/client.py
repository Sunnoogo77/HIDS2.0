"""Échanges avec le serveur central, avec la seule bibliothèque standard."""
from __future__ import annotations

import gzip
import http.client
import json
import ssl
from urllib.parse import urlsplit

from app.agent.identity import AgentError
from app.agent.version import VERSION

MAX_REPLY = 64 * 1024 * 1024


class Unreachable(Exception):
    """Le serveur n'a pas répondu utilement : réessayer plus tard."""

    def __init__(self, message: str, status: int = 0, retry_after: int = 0):
        super().__init__(message)
        self.status, self.retry_after = status, retry_after


class Client:
    def __init__(self, server: str, key: str | None = None, ca_file: str | None = None):
        self.parts, self.key, self.context = urlsplit(server), key, None
        if self.parts.scheme == "https":
            # Le certificat est toujours vérifié : aucune option ne permet de l'ignorer.
            try:
                self.context = ssl.create_default_context(cafile=ca_file)
            except OSError as exc:
                raise AgentError(f"autorité de certification illisible : {exc}") from exc
            # Python 3.13 refuse sinon les autorités internes sans « key usage ».
            self.context.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)

    def post(self, path: str, body: bytes, encoding: str | None = None, timeout: float = 60) -> dict:
        """Les redirections ne sont pas suivies : elles emporteraient la clé ailleurs."""
        headers = {"Content-Type": "application/json", "User-Agent": f"hids-agent/{VERSION}"}
        if encoding:
            headers["Content-Encoding"] = encoding
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        if self.context:
            conn = http.client.HTTPSConnection(self.parts.hostname, self.parts.port, timeout=timeout,
                                               context=self.context)
        else:
            conn = http.client.HTTPConnection(self.parts.hostname, self.parts.port, timeout=timeout)
        try:
            conn.request("POST", self.parts.path + path, body, headers)
            response = conn.getresponse()
            data = response.read(MAX_REPLY)
        except (OSError, http.client.HTTPException) as exc:
            raise Unreachable(f"{type(exc).__name__} : {exc}") from exc
        finally:
            conn.close()
        try:
            reply = json.loads(data)
        except ValueError:
            reply = None
        if 200 <= response.status < 300 and isinstance(reply, dict):
            return reply
        detail = reply.get("detail") if isinstance(reply, dict) else None
        wait = response.getheader("Retry-After") or ""
        raise Unreachable(f"HTTP {response.status} : {detail or 'réponse inattendue, est-ce bien le serveur HIDS ?'}",
                          response.status, int(wait) if wait.isdigit() else 0)

    def enroll(self, token: str, info: dict) -> dict:
        return self.post("/api/agent/enroll", json.dumps({"token": token, **info}).encode())

    def sync(self, body: bytes, timeout: float = 60) -> dict:
        return self.post("/api/agent/sync", gzip.compress(body, 5), "gzip", timeout)
