import enum
from datetime import timezone

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, Enum, Integer, LargeBinary, String, Text,
    TypeDecorator, UniqueConstraint,
)

from app.core.clock import utcnow
from app.db.base import Base


class UTCDateTime(TypeDecorator):
    """SQLite oublie le fuseau : on range en UTC et on relit en UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            value = value.replace(tzinfo=timezone.utc)
        return value


class FrequencyEnum(str, enum.Enum):
    minutely = "minutely"
    hourly = "hourly"
    daily = "daily"
    weekly = "weekly"


class StatusEnum(str, enum.Enum):
    active = "active"
    paused = "paused"
    stopped = "stopped"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    is_admin = Column(Boolean, default=False, nullable=False)
    # Valeur aléatoire portée par les jetons : la changer les révoque tous.
    session_key = Column(String, nullable=False, default="", server_default="")
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, onupdate=utcnow)


class _Scheduled:
    id = Column(Integer, primary_key=True)
    frequency = Column(Enum(FrequencyEnum, name="frequency_enum"), default=FrequencyEnum.hourly, nullable=False)
    status = Column(Enum(StatusEnum, name="status_enum"), default=StatusEnum.active, nullable=False)
    last_scan = Column(UTCDateTime)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, onupdate=utcnow)


class _Integrity(_Scheduled):
    """État courant d'un chemin surveillé.

    Les références vivent dans `Baseline` ; les empreintes copiées ici ne
    servent qu'à l'affichage et ne sont jamais utilisées pour comparer.
    """

    # Agent qui surveille ce chemin. "" : la machine où tourne le serveur.
    agent_id = Column(String, nullable=False, default="", server_default="")
    path = Column(String, nullable=False)
    # pending | ok | changed | missing | error
    integrity = Column(String, nullable=False, default="pending", server_default="pending")
    original_hash = Column(String)
    reference_hash = Column(String)
    current_hash = Column(String)
    reference_version = Column(Integer, nullable=False, default=0, server_default="0")
    entry_count = Column(Integer, nullable=False, default=0, server_default="0")
    # Dernière observation : évite de répéter la même alerte à chaque analyse.
    observed_signature = Column(String)
    observed_manifest = Column(LargeBinary)
    changed_at = Column(UTCDateTime)
    last_error = Column(String)
    deleted_at = Column(UTCDateTime)
    # Agents seulement : dernier relevé reçu (fingerprint.state) et demandes d'analyse.
    agent_state = Column(String)
    scan_request = Column(Integer, nullable=False, default=0, server_default="0")


class MonitoredFile(_Integrity, Base):
    __tablename__ = "monitored_files"
    __table_args__ = (UniqueConstraint("agent_id", "path"),)


class MonitoredFolder(_Integrity, Base):
    __tablename__ = "monitored_folders"
    __table_args__ = (UniqueConstraint("agent_id", "path"),)


class MonitoredIP(_Scheduled, Base):
    __tablename__ = "monitored_ips"

    ip = Column(String, unique=True, nullable=False)
    hostname = Column(String)
    last_status = Column(JSON)


class Baseline(Base):
    """Une version de référence. Jamais modifiée ni supprimée (triggers SQL).

    La version 1 contient le manifeste complet ; les suivantes seulement l'écart
    avec la précédente, pour que l'historique ne remplisse pas le disque.
    """

    __tablename__ = "baselines"
    __table_args__ = (UniqueConstraint("kind", "item_id", "version"),)

    id = Column(Integer, primary_key=True)
    kind = Column(String, nullable=False)
    item_id = Column(Integer, nullable=False)
    version = Column(Integer, nullable=False)
    path = Column(String, nullable=False)
    # initial | accepted | legacy | migration
    origin = Column(String, nullable=False)
    signature = Column(String, nullable=False)
    content_hash = Column(String)
    entry_count = Column(Integer, nullable=False, default=0)
    payload = Column(LargeBinary, nullable=False)
    reason = Column(Text)
    created_by = Column(String, nullable=False)
    created_at = Column(UTCDateTime, nullable=False)
    mac = Column(String, nullable=False)


class EventRow(Base):
    """Journal en ajout seul, chaîné : voir app/events/store.py."""

    __tablename__ = "events"

    seq = Column(Integer, primary_key=True, autoincrement=False)
    time = Column(UTCDateTime, nullable=False, index=True)
    category = Column(String, nullable=False, index=True)
    action = Column(String, nullable=False)
    # 0 info … 4 critical
    severity = Column(Integer, nullable=False, index=True)
    kind = Column(String, index=True)
    item_id = Column(Integer, index=True)
    # Machine concernée. "" : celle du serveur.
    agent_id = Column(String, nullable=False, default="", server_default="", index=True)
    # Texte exact qui a été scellé. Les colonnes ci-dessus n'en sont que l'index.
    body = Column(Text, nullable=False)
    prev_mac = Column(String, nullable=False)
    mac = Column(String, nullable=False)


class EngineState(Base):
    """Ligne unique : identité de la machine, tête du journal, dernier signe de vie."""

    __tablename__ = "engine_state"

    id = Column(Integer, primary_key=True)
    host_id = Column(String, nullable=False)
    head_seq = Column(Integer, nullable=False, default=0)
    head_mac = Column(String, nullable=False, default="")
    # Tout événement de numéro <= pruned_seq a été archivé puis retiré.
    pruned_seq = Column(Integer, nullable=False, default=0)
    pruned_mac = Column(String, nullable=False, default="")
    seal = Column(String, nullable=False, default="")
    heartbeat = Column(UTCDateTime)
    clean_stop = Column(Boolean, nullable=False, default=True)


class ExportState(Base):
    """Avancement de l'export vers une destination : voir app/export/delivery.py."""

    __tablename__ = "export_state"

    name = Column(String, primary_key=True)
    target = Column(String, nullable=False)
    # active | removed
    status = Column(String, nullable=False)
    # Numéro du dernier événement livré.
    cursor = Column(Integer, nullable=False)
    sent = Column(Integer, nullable=False)
    refused = Column(Integer, nullable=False)
    # Effacés par la rétention avant d'avoir pu partir.
    lost = Column(Integer, nullable=False)
    last_success = Column(UTCDateTime)
    last_error = Column(String)
    failing_since = Column(UTCDateTime)
    alerted = Column(Boolean, nullable=False)


class Agent(Base):
    """Machine surveillée à distance : voir app/services/agent_service.py."""

    __tablename__ = "agents"

    # Sert aussi de `host.id` dans les événements.
    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    # SHA-256 du secret de l'agent. Vide : révoqué.
    key_hash = Column(String, nullable=False)
    windows = Column(Boolean, nullable=False, default=False)
    os = Column(String, nullable=False, default="")
    version = Column(String, nullable=False, default="")
    address = Column(String)
    enrolled_at = Column(UTCDateTime, nullable=False)
    enrolled_by = Column(String, nullable=False)
    revoked_at = Column(UTCDateTime)
    last_seen = Column(UTCDateTime)
    # L'agent change ce numéro à chaque démarrage.
    session = Column(String)
    realtime = Column(Boolean, nullable=False, default=False)
    pending = Column(Integer, nullable=False, default=0)
    clock_skew = Column(Integer, nullable=False, default=0)
    # Numéro et empreinte du dernier relevé accepté.
    last_seq = Column(Integer, nullable=False, default=0)
    last_digest = Column(String, nullable=False, default="")
    lost = Column(Integer, nullable=False, default=0)
    offline = Column(Boolean, nullable=False, default=False)


class Enrollment(Base):
    """Invitation à usage unique. Seule l'empreinte du jeton est gardée."""

    __tablename__ = "enrollments"

    id = Column(Integer, primary_key=True)
    token_hash = Column(String, unique=True, nullable=False)
    name = Column(String)
    # Machine déjà connue à réinstaller, qui garde ses références.
    agent_id = Column(String)
    created_by = Column(String, nullable=False)
    created_at = Column(UTCDateTime, nullable=False)
    expires_at = Column(UTCDateTime, nullable=False)
