from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Username = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{3,64}$")]
# Volontairement souple : `admin@local` est une adresse courante hors ligne, et
# une validation stricte rendait toute la liste des comptes illisible.
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")]


class UserCreate(BaseModel):
    username: Username
    email: Email
    password: str
    is_admin: bool = False


class UserUpdate(BaseModel):
    username: Username | None = None
    email: Email | None = None
    is_admin: bool | None = None
    is_active: bool | None = None


class PasswordChange(BaseModel):
    new_password: str
    # Exigé pour son propre compte ; inutile quand un administrateur
    # réinitialise celui d'un autre.
    current_password: str | None = None


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    is_active: bool
    is_admin: bool
    created_at: datetime | None
