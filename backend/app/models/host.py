from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field


def _name(value: str) -> str:
    value = value.strip()
    if not value or not value.isprintable():
        raise ValueError("nom vide ou invalide")
    return value


HostName = Annotated[str, Field(max_length=253), AfterValidator(_name)]


class HostRename(BaseModel):
    name: HostName


class EnrollRequest(BaseModel):
    # Vide : la machine prendra son nom d'hôte.
    name: HostName | None = None
    # Machine déjà connue à réinstaller : elle garde ses éléments et ses références.
    host_id: str | None = None
    expires_minutes: int = Field(60, ge=5, le=7 * 24 * 60)


class AgentEnroll(BaseModel):
    token: str = Field(max_length=200)
    hostname: str = Field("", max_length=1000)
    os: str = Field("", max_length=1000)
    version: str = Field("", max_length=100)
    windows: bool = False
