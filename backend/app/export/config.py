"""Destinations de l'export, lues dans `export.json` (voir docs/SIEM.md).

Elles ne se règlent pas dans l'interface web : un compte administrateur volé ne
doit pas pouvoir couper ou détourner la copie du journal.
"""
import ipaddress
import json
import os
import ssl
from pathlib import Path
from typing import Annotated, Literal, Union
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.core.config import settings
from app.events.schema import Severity

FACILITIES = {"auth": 4, "authpriv": 10, **{f"local{n}": 16 + n for n in range(8)}}


class ConfigError(Exception):
    """Configuration refusée. Le message est destiné à l'administrateur."""


class _Destination(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    # Les signes de vie partent toujours : leur absence est l'alerte.
    min_severity: Severity = "info"
    # Au premier envoi : tout le journal, ou seulement la suite.
    start: Literal["beginning", "now"] = "beginning"
    timeout: float = Field(10, ge=1, le=120)
    batch: int = Field(200, ge=1, le=1000)

    # Autorité qui a signé le certificat du SIEM. Vide : celles du système.
    ca_file: Path | None = None
    # Certificat présenté au SIEM, s'il en demande un.
    cert_file: Path | None = None
    key_file: Path | None = None

    @model_validator(mode="after")
    def _check_files(self):
        if self.key_file and not self.cert_file:
            raise ValueError("key_file demande aussi cert_file")
        if self.uses_tls:
            self.tls_context()
        elif self.ca_file or self.cert_file:
            raise ValueError("ca_file et cert_file n'ont de sens qu'avec TLS")
        return self

    @property
    def uses_tls(self) -> bool:
        raise NotImplementedError

    @property
    def address(self) -> str:
        raise NotImplementedError

    @property
    def target(self) -> str:
        """Description sans secret. Un changement est inscrit au journal."""
        return f"{self.type} {self.address} format={self.format} min_severity={self.min_severity}"

    def tls_context(self) -> ssl.SSLContext:
        """Certificat toujours vérifié : il n'existe volontairement pas d'option pour l'ignorer."""
        try:
            context = ssl.create_default_context(cafile=str(self.ca_file) if self.ca_file else None)
            # Python 3.13 refuse par défaut les autorités internes sans extension « key usage »,
            # fréquentes dans les SIEM. La chaîne et le nom restent vérifiés.
            context.verify_flags &= ~ssl.VERIFY_X509_STRICT
            if self.cert_file:
                context.load_cert_chain(self.cert_file, self.key_file)
            return context
        except OSError as exc:  # ssl.SSLError en fait partie
            raise ValueError(f"certificats illisibles : {exc}") from exc


class Syslog(_Destination):
    type: Literal["syslog"]
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    protocol: Literal["tls", "tcp", "udp"] = "tls"
    # En TLS 1.3, un récepteur peut refuser notre certificat après que nous avons tout
    # envoyé, sans le dire : la perte serait invisible. En 1.2, il se prononce avant.
    tls_version: Literal["1.2", "1.3"] = "1.2"
    format: Literal["json", "ecs", "cef", "leef"] = "json"
    # `none` : l'événement seul, pour les récepteurs qui attendent du JSON brut (Wazuh).
    header: Literal["rfc5424", "rfc3164", "none"] = "rfc5424"
    # Séparation des messages en TCP et TLS (RFC 6587).
    framing: Literal["octet-counting", "newline"] = "octet-counting"
    facility: str = "local0"
    # Au-delà, beaucoup de récepteurs coupent le message, qui devient illisible.
    max_bytes: int = Field(8192, ge=2048, le=1_000_000)

    @field_validator("facility")
    @classmethod
    def _known_facility(cls, value: str) -> str:
        if value not in FACILITIES:
            raise ValueError(f"valeurs possibles : {', '.join(FACILITIES)}")
        return value

    @model_validator(mode="after")
    def _udp_size(self):
        if self.protocol == "udp" and self.max_bytes > 65_000:
            raise ValueError("max_bytes : 65000 au plus en UDP")
        return self

    @property
    def uses_tls(self) -> bool:
        return self.protocol == "tls"

    @property
    def address(self) -> str:
        return f"{self.protocol}://{self.host}:{self.port}"


class _Http(_Destination):
    url: str
    # Le secret n'est jamais écrit dans export.json, seulement désigné.
    secret_env: str | None = None
    secret_file: Path | None = None
    allow_plaintext_secret: bool = False

    @field_validator("url")
    @classmethod
    def _plain_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("adresse http:// ou https:// attendue")
        if parts.username or parts.password:
            raise ValueError("pas d'identifiants dans l'adresse : utilisez secret_env ou secret_file")
        if parts.query or parts.fragment:
            raise ValueError("pas de paramètres dans l'adresse")
        parts.port  # lève ValueError si le port est invalide
        return value.rstrip("/")

    @model_validator(mode="after")
    def _check_secret(self):
        if self.secret_env and self.secret_file:
            raise ValueError("secret_env ou secret_file, pas les deux")
        if self.secret_env or self.secret_file:
            self.secret()
            if not self.uses_tls and not self.allow_plaintext_secret and not self._is_loopback():
                raise ValueError("le secret circulerait en clair : utilisez https, "
                                 "ou allow_plaintext_secret sur un réseau de confiance")
        return self

    def _is_loopback(self) -> bool:
        host = urlsplit(self.url).hostname
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return host == "localhost"

    def secret(self) -> str | None:
        """Relu à chaque envoi : le renouveler dans son fichier ne demande pas de redémarrage."""
        if self.secret_file:
            try:
                value = self.secret_file.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError) as exc:
                raise ValueError(f"secret_file illisible : {exc}") from exc
        elif self.secret_env:
            value = (os.environ.get(self.secret_env) or dotenv_values(".env").get(self.secret_env) or "").strip()
        else:
            return None
        if not value or not value.isprintable():
            raise ValueError(f"secret vide ou invalide dans {self.secret_file or self.secret_env}")
        return value

    @property
    def uses_tls(self) -> bool:
        return self.url.startswith("https:")

    @property
    def address(self) -> str:
        return self.url


class Elastic(_Http):
    """Elasticsearch et OpenSearch."""

    type: Literal["elastic"]
    format: Literal["ecs"] = "ecs"
    index: str = Field("logs-hids.events-default", pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    # Avec un nom : mot de passe. Sans : clé d'API.
    username: str | None = None


class Splunk(_Http):
    """HTTP Event Collector."""

    type: Literal["splunk"]
    format: Literal["json", "ecs"] = "json"
    index: str | None = None
    sourcetype: str = "hids:event"

    @model_validator(mode="after")
    def _token(self):
        if not (self.secret_env or self.secret_file):
            raise ValueError("Splunk demande un jeton : secret_env ou secret_file")
        return self


class Webhook(_Http):
    type: Literal["webhook"]
    format: Literal["json", "ecs"] = "json"


Destination = Annotated[Union[Syslog, Elastic, Splunk, Webhook], Field(discriminator="type")]


class ExportConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Un SIEM qui ne reçoit plus rien doit pouvoir s'en apercevoir. 0 : désactivé.
    heartbeat_minutes: int = Field(15, ge=0, le=1440)
    destinations: list[Destination] = Field(default_factory=list)

    @field_validator("destinations")
    @classmethod
    def _unique(cls, value: list) -> list:
        names = [d.name for d in value]
        if len(set(names)) != len(names):
            raise ValueError("deux destinations portent le même nom")
        return value


def config_path() -> Path:
    return settings.EXPORT_FILE or settings.DATA_DIR / "export.json"


def load() -> ExportConfig:
    path = config_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if settings.EXPORT_FILE:
            raise ConfigError(f"HIDS_EXPORT_FILE désigne un fichier absent : {path}") from None
        return ExportConfig()
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path} illisible : {exc}") from exc
    try:
        return ExportConfig.model_validate(json.loads(raw))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} n'est pas du JSON valide : {exc}") from exc
    except ValidationError as exc:
        # Les valeurs reçues ne sont pas répétées : un secret a pu y être écrit par erreur.
        problems = [f"  {'.'.join(map(str, e['loc'])) or 'fichier'} : {e['msg'].removeprefix('Value error, ')}"
                    for e in exc.errors()]
        raise ConfigError(f"{path} refusé :\n" + "\n".join(problems)) from None
