"""Format d'événement commun `hids.event/1`.

C'est le contrat entre le moteur, les futurs agents, l'export SIEM et les
interfaces. Il est décrit pour ses utilisateurs dans docs/EVENT_FORMAT.md.
"""
from typing import Any, Literal

from pydantic import BaseModel, Field

SCHEMA = "hids.event/1"
SEVERITIES = ("info", "low", "medium", "high", "critical")
Severity = Literal["info", "low", "medium", "high", "critical"]
Category = Literal["file", "folder", "ip", "engine", "auth", "audit"]
# À partir de ce niveau, un événement est une alerte.
ALERT_LEVEL = SEVERITIES.index("medium")

MAX_CHANGES = 50


class Host(BaseModel):
    id: str
    name: str


class Agent(BaseModel):
    """Programme qui a fait le relevé."""

    name: Literal["hids-web", "hids-agent"] = "hids-web"
    version: str


class Target(BaseModel):
    kind: Literal["file", "folder", "ip"]
    id: int | None = None
    path: str | None = None
    ip: str | None = None


class Digest(BaseModel):
    """Empreinte d'un état. `version` n'existe que pour les références."""

    hash: str | None = None
    version: int | None = None


class Change(BaseModel):
    path: str
    change: Literal["added", "removed", "modified", "moved"]
    fields: list[str] = Field(default_factory=list)
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None


class Actor(BaseModel):
    type: Literal["system", "user", "anonymous"] = "system"
    name: str | None = None
    ip: str | None = None


class Technique(BaseModel):
    """Technique MITRE ATT&CK associée à la cible."""

    id: str
    name: str


class Event(BaseModel):
    schema_: str = Field(SCHEMA, alias="schema")
    id: str
    seq: int
    time: str
    # Machine concernée.
    host: Host
    # Serveur dont le journal contient l'événement, si ce n'est pas `host`.
    collector: Host | None = None
    agent: Agent
    category: Category
    action: str
    severity: Severity
    message: str
    # Heure du relevé sur la machine distante, qui a pu l'envoyer bien plus tard.
    observed_at: str | None = None
    target: Target | None = None
    original: Digest | None = None
    reference: Digest | None = None
    observed: Digest | None = None
    changes: list[Change] = Field(default_factory=list)
    # Nombre réel de changements ; `changes` en garde au plus MAX_CHANGES.
    changes_total: int = 0
    actor: Actor = Field(default_factory=Actor)
    techniques: list[Technique] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


def printable(value: Any, limit: int = 1024) -> Any:
    """Rend un texte venu du disque ou d'un client sûr à afficher et à journaliser.

    Un nom de fichier peut contenir des sauts de ligne, des séquences de terminal
    ou des octets qui ne sont pas de l'UTF-8.
    """
    if isinstance(value, str):
        value = value[: limit * 2]
        out = "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in value)
        return out if len(out) <= limit else out[: limit - 1] + "…"
    if isinstance(value, dict):
        return {str(k): printable(v, limit) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [printable(v, limit) for v in value]
    return value
