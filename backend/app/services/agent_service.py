"""Machines distantes : inscription, échanges avec les agents, présence.

L'agent se connecte toujours au serveur, jamais l'inverse : rien n'est ouvert sur
la machine surveillée. À chaque échange il envoie ce qu'il a relevé, et reçoit ce
qu'il doit surveiller.

Une machine surveillée peut être tombée aux mains d'un attaquant. Tout ce qu'elle
envoie est donc vérifié, et borné pour ne pas noyer le journal des autres.
"""
import hashlib
import platform
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.core import scheduler
from app.core.audit_key import canonical, same
from app.core.clock import iso, utcnow
from app.core.config import settings
from app.core.ratelimit import FailureLimiter
from app.db.models import Agent, EngineState, Enrollment, EventRow, StatusEnum
from app.db.session import read_tx, write_tx
from app.events import store
from app.events.schema import ALERT_LEVEL, printable
from app.integrity import fingerprint, scanner

PROTOCOL = 1
LATE_SECONDS = 60
HOUR = 3600

# Relevés et démarrages qu'une machine peut inscrire au journal en une heure.
_reports = FailureLimiter(1000, HOUR)
# Une alerte de même nature par machine et par heure.
_alerts = FailureLimiter(1, HOUR)
# Un agent révoqué insiste : une alerte par adresse et par jour suffit.
_refusals = FailureLimiter(1, 24 * HOUR)

_started: datetime | None = None


class Refused(Exception):
    """Identité inconnue, révoquée ou jeton invalide."""


class NotFound(Exception):
    pass


class BadRequest(Exception):
    """Message que l'agent ne devrait jamais envoyer."""


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()


def _get(db, agent_id: str) -> Agent:
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise NotFound("Machine introuvable")
    return agent


def active(db, agent_id: str) -> Agent:
    agent = _get(db, agent_id)
    if agent.revoked_at:
        raise ValueError("L'agent de cette machine est révoqué")
    return agent


# --- inscription ---

def create_enrollment(name: str | None, agent_id: str | None, minutes: int, actor: dict) -> tuple[Enrollment, str]:
    token = secrets.token_hex(32)  # hexadécimal : un tiret initial passerait pour une option
    with write_tx() as db:
        now = utcnow()
        for old in db.scalars(select(Enrollment).where(Enrollment.expires_at < now)):
            db.delete(old)
        agent = _get(db, agent_id) if agent_id else None
        row = Enrollment(token_hash=_sha256(token), name=name, agent_id=agent_id, created_by=actor["name"],
                         created_at=now, expires_at=now + timedelta(minutes=minutes))
        db.add(row)
        what = f"la réinstallation de {agent.name}" if agent else f"la machine {name}" if name else "une machine"
        store.append(db, category="audit", action="enrollment_created", severity="low", machine=agent, actor=actor,
                     message=f"Invitation créée pour {what}, valable {minutes} min")
        return row, token


def enrollments() -> list[Enrollment]:
    with read_tx() as db:
        return list(db.scalars(select(Enrollment).where(Enrollment.expires_at >= utcnow()).order_by(Enrollment.id)))


def cancel_enrollment(enrollment_id: int, actor: dict) -> None:
    with write_tx() as db:
        row = db.get(Enrollment, enrollment_id)
        if row is None:
            raise NotFound("Invitation introuvable")
        db.delete(row)
        store.append(db, category="audit", action="enrollment_cancelled", severity="info", actor=actor,
                     message="Invitation annulée" + (f" : {row.name}" if row.name else ""))


def _describe(agent: Agent, info: dict, ip: str | None) -> None:
    agent.os = printable(str(info.get("os") or ""), 120)
    agent.version = printable(str(info.get("version") or "?"), 40)
    agent.realtime = info.get("realtime") is True
    agent.address = ip


def enroll(token: str, info: dict, ip: str | None) -> tuple[str, str, str]:
    """Échange un jeton contre une identité : (id, nom, clé)."""
    secret = secrets.token_urlsafe(32)
    with write_tx() as db:
        now = utcnow()
        row = db.scalar(select(Enrollment).where(Enrollment.token_hash == _sha256(token)))
        if row is None or row.expires_at < now:
            raise Refused("Jeton d'inscription inconnu, expiré ou déjà utilisé")
        db.delete(row)
        agent = db.get(Agent, row.agent_id) if row.agent_id else None
        again = agent is not None
        if again:
            # Références et éléments surveillés restent : ce qui a changé entre-temps sera vu.
            agent.revoked_at, agent.last_seq, agent.last_digest = None, 0, ""
            agent.session, agent.offline = None, False
        else:
            name = row.name or printable(str(info.get("hostname") or ""), 253) or "machine sans nom"
            agent = Agent(id=str(uuid.uuid4()), name=name)
            db.add(agent)
        agent.key_hash, agent.windows = _sha256(secret), info.get("windows") is True
        agent.enrolled_at, agent.enrolled_by, agent.last_seen = now, row.created_by, now
        _describe(agent, info, ip)
        db.flush()
        store.append(
            db, category="engine", action="agent_enrolled", severity="medium" if again else "low", machine=agent,
            actor={"type": "user", "name": row.created_by, "ip": ip}, details={"reinstalled": again, "os": agent.os},
            message=f"Agent {'réinstallé' if again else 'installé'} sur {agent.name} (invitation de {row.created_by})")
        return agent.id, agent.name, f"{agent.id}.{secret}"


def authenticate(key: str) -> str:
    agent_id, _, secret = key.partition(".")
    with read_tx() as db:
        agent = db.get(Agent, agent_id)
    known = agent.key_hash if agent else ""
    if not same(known, _sha256(secret)) or not known:
        raise Refused("Agent inconnu ou révoqué")
    return agent.id


def report_refusal(ip: str | None, reason: str) -> None:
    """Les essais ne sont pas bloqués : une clé de 256 bits ne se devine pas, et des
    agents en règle peuvent partager l'adresse d'un intrus (NAT, Docker)."""
    if not _refusals.retry_after(ip or "?"):
        _refusals.fail(ip or "?")
        store.emit(category="auth", action="agent_refused", severity="medium",
                   actor={"type": "anonymous", "ip": ip}, message=f"Agent refusé depuis {ip} : {reason}")


def rename(agent_id: str, name: str, actor: dict) -> None:
    with write_tx() as db:
        agent = _get(db, agent_id)
        old, agent.name = agent.name, name
        if old != name:
            store.append(db, category="audit", action="agent_renamed", severity="info", machine=agent, actor=actor,
                         message=f"Machine {old} renommée {name}", details={"before": old, "after": name})


def revoke(agent_id: str, actor: dict) -> None:
    """Coupe l'accès de l'agent. Éléments, références et journal sont conservés."""
    with write_tx() as db:
        agent = _get(db, agent_id)
        if agent.revoked_at:
            return
        agent.key_hash, agent.revoked_at, agent.offline = "", utcnow(), False
        store.append(db, category="audit", action="agent_revoked", severity="medium", machine=agent, actor=actor,
                     message=f"Agent de {agent.name} révoqué : cette machine n'est plus surveillée")


# --- contenu d'un relevé ---

_TYPES = {"file", "dir", "link", "fifo", "socket", "char", "block", "other", "unknown", "absent"}
_NUMBERS = {"s", "m", "u", "g", "ct", "mt", "i", "d", "sm"}
_HEX = set("0123456789abcdef")


def _check_entry(entry) -> bool:
    if not isinstance(entry, dict) or not isinstance(entry.get("t"), str) or entry["t"] not in _TYPES:
        return False
    for key, value in entry.items():
        if key in _NUMBERS:
            valid = type(value) is int and -2**63 <= value < 2**64
        elif key == "h":
            valid = isinstance(value, str) and len(value) == 64 and set(value) <= _HEX
        elif key == "x":
            valid = isinstance(value, dict) and all(
                k in fingerprint.XATTRS and isinstance(v, str) and len(v) <= 131072 for k, v in value.items())
        else:
            valid = key == "t" or key in ("l", "e") and isinstance(value, str) and len(value) <= 4096
        if not valid:
            return False
    return True


def _manifest(kind: str, raw) -> fingerprint.Manifest:
    if not isinstance(raw, dict) or fingerprint.ROOT not in raw:
        raise BadRequest("relevé sans racine")
    if len(raw) > settings.MAX_FOLDER_ENTRIES + 2:
        raise BadRequest(f"plus de {settings.MAX_FOLDER_ENTRIES} éléments")
    if kind == "file" and not raw.keys() <= {fingerprint.ROOT, fingerprint.TARGET}:
        raise BadRequest("un fichier n'a pas de contenu de dossier")
    for path, entry in raw.items():
        if not path or len(path) > 8192 or "\x00" in path or path.startswith("/") or ".." in path.split("/"):
            raise BadRequest("nom de fichier impossible")
        if not _check_entry(entry):
            raise BadRequest("élément mal décrit")
    return raw


def _time(value, now: datetime, skew: timedelta) -> datetime:
    """Heure du relevé, ramenée à l'horloge du serveur et jamais dans le futur."""
    try:
        return min(datetime.fromisoformat(value.replace("Z", "+00:00")) - skew, now)
    except (AttributeError, ValueError, TypeError, OverflowError):
        return now


# --- échange ---

def _alert_once(db, agent: Agent, action: str, severity: str, message: str, **details) -> None:
    key = f"{agent.id}|{action}"
    if not _alerts.retry_after(key):
        _alerts.fail(key)
        store.append(db, category="engine", action=action, severity=severity, message=message, machine=agent,
                     details=details)


def _greet(db, agent: Agent, payload: dict, ip: str | None, now: datetime) -> timedelta:
    """Enregistre la présence. Rend l'avance de l'horloge de l'agent."""
    _describe(agent, payload, ip)
    pending = payload.get("pending")
    agent.pending = max(0, min(pending, 2**31)) if type(pending) is int else 0
    try:
        skew = datetime.fromisoformat(payload["clock"].replace("Z", "+00:00")) - now
        agent.clock_skew = max(-2**31, min(int(skew.total_seconds()), 2**31))
    except (KeyError, AttributeError, ValueError, TypeError):
        raise BadRequest("horloge illisible") from None
    silent = int((now - agent.last_seen).total_seconds()) if agent.last_seen else 0
    agent.last_seen = now
    if agent.offline:
        agent.offline = False
        store.append(db, category="engine", action="agent_online", severity="low", machine=agent,
                     message=f"{agent.name} répond de nouveau après {silent} s", details={"silent_seconds": silent})
    session = str(payload.get("session") or "")[:64]
    if session != agent.session and not _reports.retry_after(agent.id):
        _reports.fail(agent.id)
        agent.session = session
        store.append(db, category="engine", action="agent_started", severity="info", machine=agent,
                     message=f"Agent démarré sur {agent.name}",
                     details={"version": agent.version, "realtime": agent.realtime, "silent_seconds": silent})
    if payload.get("stopping") is True:
        store.append(db, category="engine", action="agent_stopped", severity="low", machine=agent,
                     message=f"Agent arrêté sur {agent.name}")
    # Un écart d'une seconde vient du réseau, pas de l'horloge.
    return skew if abs(agent.clock_skew) > 2 else timedelta()


def _item(db, agent: Agent, entry: dict):
    model = scanner.MODELS.get(entry.get("kind"))
    item_id = entry.get("id")
    item = db.get(model, item_id) if model and type(item_id) is int and 0 < item_id < 2**63 else None
    return item if item is not None and item.agent_id == agent.id and not item.deleted_at else None


def _conflict(db, agent: Agent) -> None:
    _alert_once(db, agent, "agent_conflict", "high",
                f"{agent.name} a repris une ancienne numérotation : deux machines partagent la même identité, "
                "ou les données de l'agent ont été effacées ou restaurées", last_seq=agent.last_seq)


def _receive(agent_id: str, report: dict, skew: timedelta) -> bool:
    """Traite un relevé. Faux si sa numérotation contredit ce qui a déjà été reçu."""
    seq = report.get("seq")
    if type(seq) is not int or not 0 < seq < 2**62:
        raise BadRequest("relevé sans numéro")
    digest = hashlib.sha256(canonical(report)).hexdigest()
    with write_tx() as db:
        agent, now = db.get(Agent, agent_id), utcnow()
        if seq <= agent.last_seq:
            if seq == agent.last_seq and digest != agent.last_digest:
                _conflict(db, agent)
                return False
            return True  # déjà traité : l'accusé de réception s'est perdu
        if missing := seq - agent.last_seq - 1:
            agent.lost += missing
            store.append(db, category="engine", action="agent_reports_lost", severity="high", machine=agent,
                         message=f"{missing} relevé(s) de {agent.name} perdu(s) avant leur envoi : "
                                 "file d'attente pleine ou effacée", details={"count": missing, "after": agent.last_seq})
        agent.last_seq, agent.last_digest = seq, digest
        item, at = _item(db, agent, report), _time(report.get("time"), now, skew)
        if item is None:
            return True  # retiré entre-temps
        if report.get("error") is not None:
            scanner.receive_failure(db, report["kind"], item, printable(str(report["error"]), 300), at)
            return True
        try:
            manifest = _manifest(report["kind"], report.get("manifest"))
        except BadRequest as exc:
            _alert_once(db, agent, "agent_report_rejected", "high",
                        f"Relevé incohérent reçu de {agent.name} : {exc}", path=item.path)
            return True
        scanner.receive(db, report["kind"], item, manifest, at)
        return True


def _assignments(db, agent: Agent) -> list[dict]:
    items = []
    for kind, model in scanner.MODELS.items():
        for item in db.scalars(select(model).where(model.agent_id == agent.id, model.deleted_at.is_(None))
                               .order_by(model.id)):
            items.append({"kind": kind, "id": item.id, "path": item.path, "active": item.status == StatusEnum.active,
                          "seconds": scheduler.FREQ_SECONDS[item.frequency.value],
                          "scan_request": item.scan_request, "state": item.agent_state})
    return items


def sync(agent_id: str, payload: dict, ip: str | None) -> dict:
    if payload.get("protocol") != PROTOCOL:
        raise BadRequest("version de l'agent incompatible avec ce serveur : mettez-le à jour")
    reports, checks = payload.get("reports") or [], payload.get("checks") or []
    if not all(isinstance(group, list) and all(isinstance(e, dict) for e in group) for group in (reports, checks)):
        raise BadRequest("message mal formé")

    with write_tx() as db:
        agent, now = db.get(Agent, agent_id), utcnow()
        skew = _greet(db, agent, payload, ip, now)
        assigned = payload.get("last_seq")
        conflict = type(assigned) is not int or assigned < agent.last_seq
        if conflict:
            _conflict(db, agent)

    retry_after = 0
    for report in reports if not conflict else ():
        if retry_after := _reports.retry_after(agent_id):
            with write_tx() as db:
                agent = db.get(Agent, agent_id)
                _alert_once(db, agent, "agent_flooding", "high",
                            f"{agent.name} envoie trop de relevés : les suivants attendront",
                            limit_per_hour=_reports.limit)
            break
        _reports.fail(agent_id)
        if not _receive(agent_id, report, skew):
            conflict = True
            break

    with write_tx() as db:
        agent = db.get(Agent, agent_id)
        for check in checks:
            item = _item(db, agent, check)
            # Même relevé que le dernier reçu : seule la date de contrôle change.
            if item is not None and item.agent_state and check.get("state") == item.agent_state:
                item.last_scan = max(_time(check.get("time"), now, skew), item.last_scan or now)
        db.flush()
        items = _assignments(db, agent)
        reply = {"protocol": PROTOCOL, "interval": settings.AGENT_SYNC_SECONDS, "name": agent.name, "last_seq": agent.last_seq,
                 "conflict": conflict, "retry_after": retry_after}
    config = hashlib.sha256(canonical(items)).hexdigest()
    return {**reply, "config": config, "items": None if payload.get("config") == config else items}


# --- présence ---

def start() -> None:
    global _started
    _started = utcnow()
    scheduler.schedule_system("agents", 15, check_presence)


def check_presence() -> None:
    """Un agent muet est peut-être un agent tué : c'est une alerte."""
    now = utcnow()
    limit = timedelta(seconds=settings.AGENT_OFFLINE_SECONDS)
    # Pendant l'arrêt du serveur, personne ne pouvait donner de nouvelles.
    if _started is None or now - _started < limit:
        return
    overdue = (Agent.offline.is_(False), Agent.revoked_at.is_(None), Agent.last_seen < now - limit)
    with read_tx() as db:
        if db.scalar(select(Agent.id).where(*overdue).limit(1)) is None:
            return
    with write_tx() as db:
        for agent in db.scalars(select(Agent).where(*overdue)).all():
            agent.offline = True
            store.append(db, category="engine", action="agent_offline", severity="high", machine=agent,
                         message=f"{agent.name} ne donne plus de nouvelles : cette machine n'est plus surveillée",
                         details={"last_seen": iso(agent.last_seen)})


def _status(agent: Agent, now: datetime) -> str:
    if agent.revoked_at:
        return "revoked"
    silent = (now - agent.last_seen).total_seconds()
    if agent.offline or silent >= settings.AGENT_OFFLINE_SECONDS:
        return "offline"
    return "late" if silent >= LATE_SECONDS else "online"


def hosts() -> list[dict]:
    """Toutes les machines, celle du serveur en premier."""
    now = utcnow()
    with read_tx() as db:
        state = db.get(EngineState, 1)
        agents = db.scalars(select(Agent).order_by(Agent.name, Agent.id)).all()
        counts = {key: dict.fromkeys(("files", "folders", "changed", "missing", "error", "pending"), 0)
                  for key in ("", *(a.id for a in agents))}
        for kind, model in scanner.MODELS.items():
            for agent_id, integrity, number in db.execute(
                    select(model.agent_id, model.integrity, func.count(model.id))
                    .where(model.deleted_at.is_(None)).group_by(model.agent_id, model.integrity)):
                if agent_id not in counts:
                    continue  # base modifiée à la main : `verify` le signale
                counts[agent_id][f"{kind}s"] += number
                if integrity != "ok":
                    counts[agent_id][integrity] += number
        alerts = dict(db.execute(
            select(EventRow.agent_id, func.count(EventRow.seq))
            .where(EventRow.time >= now - timedelta(days=1), EventRow.severity >= ALERT_LEVEL)
            .group_by(EventRow.agent_id)).all())
    local = {
        "id": state.host_id, "name": store.HOST_NAME, "local": True, "os": f"{platform.system()} {platform.release()}",
        "agent_version": settings.VERSION, "status": "online", "last_seen": iso(state.heartbeat), "enrolled_at": None,
        "enrolled_by": None, "address": None, "realtime": False, "outdated": False, "pending": 0, "clock_skew": 0,
        "last_seq": 0, "gaps": 0, "counts": counts[""], "alerts_24h": alerts.get("", 0),
    }
    return [local, *({
        "id": a.id, "name": a.name, "local": False, "os": a.os, "agent_version": a.version, "status": _status(a, now),
        "last_seen": iso(a.last_seen), "enrolled_at": iso(a.enrolled_at), "enrolled_by": a.enrolled_by,
        "address": a.address, "realtime": a.realtime, "outdated": a.version != settings.VERSION, "pending": a.pending,
        "clock_skew": a.clock_skew, "last_seq": a.last_seq, "gaps": a.lost, "counts": counts[a.id],
        "alerts_24h": alerts.get(a.id, 0),
    } for a in agents)]


def names() -> dict[str, tuple[str, str]]:
    """agent_id → (host_id, nom) pour l'affichage des éléments."""
    with read_tx() as db:
        local = db.get(EngineState, 1).host_id
        return {"": (local, store.HOST_NAME), **{a.id: (a.id, a.name) for a in db.scalars(select(Agent))}}


def agent_id_of(host_id: str | None) -> str | None:
    """Traduit un `host_id` public : "" pour la machine locale, None sans filtre."""
    if host_id is None:
        return None
    with read_tx() as db:
        return "" if host_id == db.get(EngineState, 1).host_id else host_id
