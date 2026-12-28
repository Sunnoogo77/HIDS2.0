"""Configuration, lue dans l'environnement ou dans `.env`."""
import hashlib
import os
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Base, clé et journaux ne sont lisibles que par le compte du HIDS (et son
# groupe, pour un collecteur de journaux). Posé ici car tout module qui crée un
# fichier lit d'abord la configuration, y compris les scripts.
os.umask(0o027)

MIN_SECRET_LENGTH = 32

# Empreintes SHA-256 de secrets publiés dans l'historique Git du projet ou dans
# sa documentation. On compare des empreintes pour ne pas les publier à nouveau.
LEAKED_SECRET_HASHES = {
    "a4e05cefa49cffe2bb25e5e0793625c1199cb4ed83ff1b155bd6591eb043e9f1",
    "e87c46f80251596af135f28be1d17809115a8614a15e34d8976be640d24d354f",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", populate_by_name=True
    )

    APP_NAME: str = "HIDS-Web API"
    VERSION: str = "2.1.0"
    LOG_LEVEL: str = "INFO"

    # --- Stockage ---
    DATABASE_URL: str = "sqlite:///./data/hids.db"
    DATA_DIR: Path = Field(Path("data"), alias="HIDS_DATA_DIR")
    LOG_DIR: Path = Field(Path("logs"), alias="HIDS_LOG_DIR")

    # --- Sécurité ---
    JWT_SECRET: str
    TOKEN_MINUTES: int = Field(30, ge=1, le=24 * 60, alias="HIDS_TOKEN_MINUTES")
    # Clé qui scelle le journal et les références. Vide : générée dans DATA_DIR.
    AUDIT_KEY: str = Field("", alias="HIDS_AUDIT_KEY")
    ENABLE_DOCS: bool = Field(False, alias="HIDS_ENABLE_DOCS")
    ALLOWED_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    FS_ALLOWLIST: str = ""

    # --- Conteneur ---
    # Où la machine à surveiller est montée. Vide : le HIDS tourne directement dessus.
    HOST_ROOT: str = Field("", alias="HIDS_HOST_ROOT")
    # Interface compilée à servir. Vide : API seule.
    WEB_DIR: str = Field("", alias="HIDS_WEB_DIR")

    # --- Identité de la machine (portée par chaque événement) ---
    HOST_NAME: str = Field("", alias="HIDS_HOST_NAME")

    # --- Export vers un SIEM (docs/SIEM.md) ---
    # Vide : DATA_DIR/export.json, s'il existe.
    EXPORT_FILE: Path | None = Field(None, alias="HIDS_EXPORT_FILE")

    # --- Agents (docs/AGENTS.md) ---
    # Délai avant qu'une consigne arrive à l'agent. Une alerte, elle, part aussitôt.
    AGENT_SYNC_SECONDS: int = Field(15, ge=1, le=60, alias="HIDS_AGENT_SYNC_SECONDS")
    # Sans nouvelles depuis ce délai, la machine n'est plus surveillée : alerte.
    AGENT_OFFLINE_SECONDS: int = Field(180, ge=60, alias="HIDS_AGENT_OFFLINE_SECONDS")

    # --- Limites de stockage ---
    LOG_MAX_MB: int = Field(10, ge=1, alias="HIDS_LOG_MAX_MB")
    LOG_BACKUPS: int = Field(5, ge=1, alias="HIDS_LOG_BACKUPS")
    EVENT_RETENTION_DAYS: int = Field(365, ge=1, alias="HIDS_EVENT_RETENTION_DAYS")
    EVENT_MAX_ROWS: int = Field(200_000, ge=100, alias="HIDS_EVENT_MAX_ROWS")
    ARCHIVE_MAX_MB: int = Field(200, ge=1, alias="HIDS_ARCHIVE_MAX_MB")

    # --- Limites d'analyse ---
    MAX_FOLDER_ENTRIES: int = Field(200_000, ge=1, alias="HIDS_MAX_FOLDER_ENTRIES")
    # Au-delà, seules la taille, la date et les droits sont suivis. 0 : pas de limite.
    MAX_FILE_MB: int = Field(0, ge=0, alias="HIDS_MAX_FILE_MB")
    SCAN_WORKERS: int = Field(4, ge=1, le=32, alias="HIDS_SCAN_WORKERS")

    @field_validator("JWT_SECRET")
    @classmethod
    def _strong_secret(cls, value: str) -> str:
        if hashlib.sha256(value.encode()).hexdigest() in LEAKED_SECRET_HASHES:
            raise ValueError(
                "ce JWT_SECRET a été publié dans l'historique Git du projet. "
                "Générez-en un autre : openssl rand -hex 32"
            )
        if len(value) < MIN_SECRET_LENGTH:
            raise ValueError(
                f"JWT_SECRET doit faire au moins {MIN_SECRET_LENGTH} caractères. "
                "Générez-en un : openssl rand -hex 32"
            )
        return value

    @field_validator("EXPORT_FILE", mode="before")
    @classmethod
    def _empty_is_unset(cls, value):
        return value or None

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


settings = Settings()
