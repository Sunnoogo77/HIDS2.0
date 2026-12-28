"""Envoi d'un lot d'événements vers un SIEM.

`send(events)` rend les positions des événements que la destination refuse pour
de bon, et lève `DeliveryError` si le lot est à renvoyer. Un lot peut donc
arriver deux fois, mais jamais zéro : l'identifiant de l'événement sert à
écarter les doublons.
"""
import base64
import http.client
import json
import socket
import ssl
from datetime import datetime
from urllib.parse import urlsplit

from app.core.config import settings
from app.events.schema import printable
from app.export import formats
from app.export.config import FACILITIES, Elastic, Splunk, Syslog, Webhook

MAX_RESPONSE = 8 * 1024 * 1024


class DeliveryError(Exception):
    """L'envoi a échoué et doit être retenté."""


def _reason(exc: BaseException) -> str:
    return printable(f"{type(exc).__name__} : {exc}", 300)


class _Transport:
    # Motif du dernier refus définitif, pour l'administrateur.
    refusal: str | None = None

    def __init__(self, config):
        self.config = config


class SyslogTransport(_Transport):
    config: Syslog
    SEVERITY = {"info": 6, "low": 5, "medium": 4, "high": 3, "critical": 2}

    def _header(self, event: dict) -> str:
        if self.config.header == "none":
            return ""
        priority = FACILITIES[self.config.facility] * 8 + self.SEVERITY[event["severity"]]
        host = "".join(c if "!" <= c <= "~" else "_" for c in event["host"]["name"])[:255] or "-"
        if self.config.header == "rfc3164":
            # Ce format n'a ni année ni fuseau : l'heure exacte est dans le message.
            local = datetime.fromisoformat(event["time"].replace("Z", "+00:00")).astimezone()
            month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[local.month - 1]
            # CEF et LEEF suivent directement le nom de la machine, sans nom de programme.
            tag = "" if self.config.format in ("cef", "leef") else "hids: "
            return f"<{priority}>{month} {local.day:2d} {local:%H:%M:%S} {host} {tag}"
        return f"<{priority}>1 {event['time']} {host} hids - {event['action'][:32]} - "

    def encode(self, event: dict) -> bytes:
        def render(candidate: dict) -> bytes:
            text = self._header(candidate) + formats.to_text(candidate, self.config.format)
            return text.encode("utf-8", "replace")
        return formats.fit(event, render, self.config.max_bytes)

    def send(self, events: list[dict]) -> list[int]:
        messages = [self.encode(e) for e in events]
        try:
            if self.config.protocol == "udp":
                self._send_udp(messages)
            else:
                self._send_stream(messages)
        except OSError as exc:  # ssl.SSLError et les délais dépassés en font partie
            raise DeliveryError(_reason(exc)) from exc
        return []

    def _send_udp(self, messages: list[bytes]) -> None:
        family, kind, proto, _, address = socket.getaddrinfo(
            self.config.host, self.config.port, type=socket.SOCK_DGRAM)[0]
        with socket.socket(family, kind, proto) as sock:
            sock.connect(address)
            for message in messages:
                sock.send(message)

    def _send_stream(self, messages: list[bytes]) -> None:
        """Une connexion par lot, fermée proprement.

        Syslog n'a pas d'accusé de réception, et écrire dans une connexion que le
        récepteur vient de perdre réussit. On ferme donc notre côté, puis on
        attend que le récepteur ferme le sien : il a alors tout lu.
        """
        if self.config.framing == "octet-counting":
            data = b"".join(b"%d %s" % (len(m), m) for m in messages)
        else:
            data = b"".join(m + b"\n" for m in messages)
        with socket.create_connection((self.config.host, self.config.port), self.config.timeout) as raw:
            if self.config.protocol == "tcp":
                raw.sendall(data)
                raw.shutdown(socket.SHUT_WR)
                self._wait_for_close(raw)
                return
            context = self.config.tls_context()
            modern = self.config.tls_version == "1.3"
            version = ssl.TLSVersion.TLSv1_3 if modern else ssl.TLSVersion.TLSv1_2
            context.minimum_version = context.maximum_version = version
            with context.wrap_socket(raw, server_hostname=self.config.host) as sock:
                if modern:
                    self._wait_for_refusal(sock)
                sock.sendall(data)
                try:
                    sock.unwrap()
                except (ssl.SSLEOFError, ssl.SSLZeroReturnError):
                    pass  # connexion fermée sans message de fin : courant et sans gravité

    def _wait_for_refusal(self, sock) -> None:
        """Laisse au récepteur une seconde pour refuser notre certificat."""
        sock.settimeout(1)
        try:
            sock.recv(1)
        except TimeoutError:
            sock.settimeout(self.config.timeout)
            return
        raise ConnectionError("le récepteur a fermé la connexion : certificat client refusé ?")

    @staticmethod
    def _wait_for_close(sock) -> None:
        while sock.recv(4096):
            pass


class _HttpTransport(_Transport):
    # Réponses qui visent le contenu du lot, et non l'accès au service.
    CONTENT_ERRORS = (400, 413, 422)

    def _authorization(self, secret: str) -> str:
        return f"Bearer {secret}"

    def _post(self, path: str, body: bytes, content_type: str) -> tuple[int, bytes]:
        """Les redirections ne sont pas suivies : elles emporteraient le secret ailleurs."""
        parts = urlsplit(self.config.url)
        headers = {"Content-Type": content_type, "User-Agent": f"hids/{settings.VERSION}"}
        try:
            if secret := self.config.secret():
                headers["Authorization"] = self._authorization(secret)
            if self.config.uses_tls:
                conn = http.client.HTTPSConnection(
                    parts.hostname, parts.port, timeout=self.config.timeout, context=self.config.tls_context())
            else:
                conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=self.config.timeout)
            try:
                conn.request("POST", (parts.path + path) or "/", body, headers)
                response = conn.getresponse()
                return response.status, response.read(MAX_RESPONSE)
            finally:
                conn.close()
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise DeliveryError(_reason(exc)) from exc

    @staticmethod
    def _failure(status: int, body: bytes) -> DeliveryError:
        return DeliveryError(printable(f"HTTP {status} : {body[:300].decode('utf-8', 'replace')}", 300))

    def send(self, events: list[dict]) -> list[int]:
        status, body = self._deliver(events)
        if 200 <= status < 300:
            return []
        if not self._blames_content(status, body):
            raise self._failure(status, body)
        if len(events) == 1:
            self.refusal = str(self._failure(status, body))
            return [0]
        # Un événement fait refuser tout le lot : on les envoie un par un pour le trouver.
        return [i for i, event in enumerate(events) if self.send([event])]

    def _blames_content(self, status: int, body: bytes) -> bool:
        return status in self.CONTENT_ERRORS

    def _deliver(self, events: list[dict]) -> tuple[int, bytes]:
        raise NotImplementedError


class WebhookTransport(_HttpTransport):
    config: Webhook

    def _deliver(self, events):
        documents = [formats.to_document(e, self.config.format) for e in events]
        return self._post("", json.dumps(documents).encode(), "application/json")


class SplunkTransport(_HttpTransport):
    config: Splunk
    # Codes de HEC : données absentes, mal formées, champ absent, vide, ou champs indexés.
    # Les autres réponses 400 (index ou jeton) se règlent dans la configuration.
    CONTENT_CODES = (5, 6, 12, 13, 15)

    def _authorization(self, secret):
        return f"Splunk {secret}"

    def _blames_content(self, status, body):
        if status == 413:
            return True
        try:
            return status == 400 and json.loads(body).get("code") in self.CONTENT_CODES
        except (ValueError, AttributeError):
            return False

    def _deliver(self, events):
        envelopes = []
        for event in events:
            envelope = {
                "time": formats.epoch_ms(event) / 1000, "host": event["host"]["name"], "source": "hids",
                "sourcetype": self.config.sourcetype, "event": formats.to_document(event, self.config.format)}
            if self.config.index:
                envelope["index"] = self.config.index
            envelopes.append(json.dumps(envelope))
        return self._post("/services/collector/event", "\n".join(envelopes).encode(), "application/json")


class ElasticTransport(_HttpTransport):
    config: Elastic

    def _authorization(self, secret):
        if self.config.username:
            return "Basic " + base64.b64encode(f"{self.config.username}:{secret}".encode()).decode()
        return f"ApiKey {secret}"

    def _deliver(self, events):
        lines = []
        for event in events:
            # Même identifiant, même document : un renvoi ne crée pas de doublon.
            lines += [json.dumps({"create": {"_id": event["id"]}}), json.dumps(formats.to_ecs(event))]
        path = f"/{self.config.index}/_bulk?filter_path=errors,items.*.status,items.*.error.type,items.*.error.reason"
        return self._post(path, ("\n".join(lines) + "\n").encode(), "application/x-ndjson")

    def send(self, events):
        status, body = self._deliver(events)
        if status == 413 and len(events) > 1:
            half = len(events) // 2
            return self.send(events[:half]) + [half + i for i in self.send(events[half:])]
        if status != 200:
            raise self._failure(status, body)
        try:
            items = [item["create"] for item in json.loads(body)["items"]]
            statuses = [item["status"] for item in items]
        except (ValueError, KeyError, TypeError) as exc:
            raise DeliveryError("réponse inattendue : est-ce bien Elasticsearch ou OpenSearch ?") from exc
        if len(statuses) != len(events):
            raise DeliveryError("réponse incomplète à _bulk")
        refused = []
        for index, (item, code) in enumerate(zip(items, statuses)):
            if code < 300 or code == 409:  # 409 : déjà reçu
                continue
            if code == 400:
                refused.append(index)
                self.refusal = printable(str(item.get("error")), 300)
            else:
                raise DeliveryError(printable(f"HTTP {code} : {item.get('error')}", 300))
        return refused


TRANSPORTS = {"syslog": SyslogTransport, "webhook": WebhookTransport,
              "splunk": SplunkTransport, "elastic": ElasticTransport}


def build(config):
    return TRANSPORTS[config.type](config)
