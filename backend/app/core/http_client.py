"""Appels au serveur HIDS avec la seule bibliothèque standard (agent et terminal)."""
from __future__ import annotations  # ces programmes tournent aussi avec Python 3.9

import http.client
import ssl
from urllib.parse import urlsplit

MAX_REPLY = 64 * 1024 * 1024


class BadServer(ValueError):
    """Adresse ou autorité de certification inutilisable."""


def check_server(url: str, allow_plaintext: bool, exposed: str) -> str:
    """`exposed` : ce qui circulerait en clair sans HTTPS."""
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ("http", "https") and parts.hostname and not (parts.username or parts.query)
        parts.port  # lève ValueError si le port n'est pas un nombre
    except ValueError:
        valid = False
    if not valid:
        raise BadServer("adresse du serveur attendue sous la forme https://hids.exemple.fr")
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme == "http" and not local and not allow_plaintext:
        raise BadServer(f"sans HTTPS, {exposed} circuleraient en clair. "
                        "Utilisez https://, ou --allow-plaintext sur un réseau d'exercice")
    return url.rstrip("/")


class HttpClient:
    def __init__(self, server: str, ca_file: str | None = None):
        self.parts, self.context = urlsplit(server), None
        if self.parts.scheme == "https":
            # Le certificat est toujours vérifié : aucune option ne permet de l'ignorer.
            try:
                self.context = ssl.create_default_context(cafile=ca_file)
            except OSError as exc:
                raise BadServer(f"autorité de certification illisible : {exc}") from exc
            # Python 3.13 refuse sinon les autorités internes sans « key usage ».
            self.context.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None,
                timeout: float = 60) -> tuple[int, http.client.HTTPMessage, bytes]:
        """Les redirections ne sont pas suivies : elles emporteraient la clé ailleurs.

        Lève OSError ou HTTPException si le serveur est injoignable.
        """
        if self.context:
            conn = http.client.HTTPSConnection(self.parts.hostname, self.parts.port, timeout=timeout,
                                               context=self.context)
        else:
            conn = http.client.HTTPConnection(self.parts.hostname, self.parts.port, timeout=timeout)
        try:
            conn.request(method, self.parts.path + path, body, headers or {})
            response = conn.getresponse()
            return response.status, response.headers, response.read(MAX_REPLY)
        finally:
            conn.close()
