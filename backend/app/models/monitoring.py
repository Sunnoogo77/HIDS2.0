import ipaddress
import os
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.db.models import FrequencyEnum, StatusEnum


def _path(value: str) -> str:
    value = value.strip("\r\n")
    if not value or "\x00" in value or len(value) > 4096:
        raise ValueError("chemin vide, trop long ou invalide")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("chemin illisible en UTF-8") from None
    if not os.path.isabs(value):
        raise ValueError("le chemin doit être absolu, sur la machine où tourne le HIDS")
    if ".." in value.replace("\\", "/").split("/"):
        raise ValueError("le chemin ne doit pas contenir « .. »")
    # normpath conserve un double « / » initial.
    return "/" + os.path.normpath(value).lstrip("/") if os.sep == "/" else os.path.normpath(value)


def _ip(value: str) -> str:
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        raise ValueError("adresse IP invalide") from None
    return str(getattr(address, "ipv4_mapped", None) or address)


class PathItemCreate(BaseModel):
    path: Annotated[str, AfterValidator(_path)]
    frequency: FrequencyEnum = FrequencyEnum.hourly
    status: StatusEnum = StatusEnum.active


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
