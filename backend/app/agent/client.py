"""Échanges avec le serveur central."""
from __future__ import annotations

import gzip
import http.client
import json

from app.agent.identity import AgentError
from app.agent.version import VERSION
from app.core.http_client import BadServer, HttpClient


class Unreachable(Exception):
    """Le serveur n'a pas répondu utilement : réessayer plus tard."""

    def __init__(self, message: str, status: int = 0, retry_after: int = 0):
        super().__init__(message)
        self.status, self.retry_after = status, retry_after


class Client:
    def __init__(self, server: str, key: str | None = None, ca_file: str | None = None):
        self.key = key
        try:
            self.http = HttpClient(server, ca_file)
        except BadServer as exc:
            raise AgentError(str(exc)) from exc

    def post(self, path: str, body: bytes, encoding: str | None = None, timeout: float = 60) -> dict:
        headers = {"Content-Type": "application/json", "User-Agent": f"hids-agent/{VERSION}"}
        if encoding:
            headers["Content-Encoding"] = encoding
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        try:
            status, received, data = self.http.request("POST", path, body, headers, timeout)
        except (OSError, http.client.HTTPException) as exc:
            raise Unreachable(f"{type(exc).__name__} : {exc}") from exc
        try:
            reply = json.loads(data)
        except ValueError:
            reply = None
        if 200 <= status < 300 and isinstance(reply, dict):
            return reply
        detail = reply.get("detail") if isinstance(reply, dict) else None
        wait = received.get("Retry-After") or ""
        raise Unreachable(f"HTTP {status} : {detail or 'réponse inattendue, est-ce bien le serveur HIDS ?'}",
                          status, int(wait) if wait.isdigit() else 0)

    def enroll(self, token: str, info: dict) -> dict:
        return self.post("/api/agent/enroll", json.dumps({"token": token, **info}).encode())

    def sync(self, body: bytes, timeout: float = 60) -> dict:
        return self.post("/api/agent/sync", gzip.compress(body, 5), "gzip", timeout)
