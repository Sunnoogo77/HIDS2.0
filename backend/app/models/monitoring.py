import ipaddress
import ntpath
import os
import posixpath
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.db.models import FrequencyEnum, StatusEnum


def normalize_path(value: str, rules=os.path) -> str:
    """`rules` : `posixpath` ou `ntpath`, selon la machine où se trouve le chemin."""
    value = value.strip("\r\n")
    if not value or "\x00" in value or len(value) > 4096:
        raise ValueError("chemin vide, trop long ou invalide")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("chemin illisible en UTF-8") from None
    if not rules.isabs(value) or rules is ntpath and not ntpath.splitdrive(value)[0]:
        raise ValueError("le chemin doit être absolu, sur la machine surveillée")
    if ".." in value.replace("\\", "/").split("/"):
        raise ValueError("le chemin ne doit pas contenir « .. »")
    # normpath conserve un double « / » initial.
    return "/" + rules.normpath(value).lstrip("/") if rules is posixpath else rules.normpath(value)


def _ip(value: str) -> str:
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        raise ValueError("adresse IP invalide") from None
    return str(getattr(address, "ipv4_mapped", None) or address)


class PathItemCreate(BaseModel):
    path: str
    frequency: FrequencyEnum = FrequencyEnum.hourly
    status: StatusEnum = StatusEnum.active
    # Vide : la machine du serveur.
    host_id: str | None = None

    @model_validator(mode="after")
    def _local_path(self):
        # Pour une autre machine, les règles dépendent de son système : voir `add_item`.
        if self.host_id is None:
            self.path = normalize_path(self.path)
        return self


class IPItemCreate(BaseModel):
    ip: Annotated[str, AfterValidator(_ip)]
    hostname: str | None = Field(None, max_length=253)
    frequency: FrequencyEnum = FrequencyEnum.hourly
    status: StatusEnum = StatusEnum.active


class FrequencyUpdate(BaseModel):
    frequency: FrequencyEnum


class StatusUpdate(BaseModel):
    status: StatusEnum


class AcceptRequest(BaseModel):
    """Valide l'état examiné, identifié par sa signature (voir GET …/changes)."""

    signature: str
    reason: str = Field(min_length=3, max_length=1000)


class _Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    frequency: FrequencyEnum
    status: StatusEnum
    last_scan: datetime | None


class PathItemRead(_Read):
    host_id: str
    host_name: str
    path: str
    integrity: str
    original_hash: str | None
    reference_hash: str | None
    current_hash: str | None
    reference_version: int
    entry_count: int
    changed_at: datetime | None
    last_error: str | None


class IPItemRead(_Read):
    ip: str
    hostname: str | None
    last_status: Any = None
