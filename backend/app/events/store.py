"""Journal d'événements : ajout seul, chaîné, borné.

Chaque ligne est scellée avec le sceau de la précédente. Modifier, retirer ou
insérer une ligne casse la chaîne, ce que `verify()` détecte.
"""
import gzip
import json
import socket
import uuid
import zlib
from datetime import timedelta
from typing import Any, Callable, Iterator

from sqlalchemy import delete, func, select

from app.core.audit_key import same, seal
from app.core.clock import iso, utcnow
from app.core.config import settings
from app.core.logging import event_logger, logger
from app.db.models import EngineState, EventRow
from app.db.session import read_tx, write_tx
from app.events.schema import ALERT_LEVEL, MAX_CHANGES, SEVERITIES, Agent, Event, Host, printable
from app.integrity import hostfs

HOST_NAME = settings.HOST_NAME or hostfs.hostname() or socket.gethostname()
ARCHIVE_DIR = settings.LOG_DIR / "archive"

# Destinataires des événements validés. Un sink est appelé dans l'ordre du
# journal, sous le verrou d'écriture : il doit être rapide et ne pas lever. Un
# envoi réseau (SIEM, serveur central) doit passer par sa propre file.
_sinks: list[Callable[[dict], None]] = [
    lambda event: event_logger.info(json.dumps(event, ensure_ascii=False))
]


def add_sink(sink: Callable[[dict], None]) -> None:
    _sinks.append(sink)


def _publish(event: dict) -> None:
    for sink in _sinks:
        try:
            sink(event)
        except Exception:
            logger.exception("Un destinataire d'événements a échoué")


def _state_seal(state: EngineState) -> str:
    return seal("state", str(state.head_seq), state.head_mac, str(state.pruned_seq), state.pruned_mac)


def append(db, *, category: str, action: str, severity: str, message: str, machine=None, **fields: Any) -> Event:
    """Ajoute un événement dans la transaction `db` (ouverte par `write_tx`).

    `machine` : l'agent (ligne de la table `agents`) concerné, sinon ce serveur.
    """
    state = db.get(EngineState, 1)
    seq = state.head_seq + 1
    now = utcnow()
    here = Host(id=state.host_id, name=HOST_NAME)
    changes = fields.pop("changes", [])
    event = Event(
        id=str(uuid.uuid4()),
        seq=seq,
        time=iso(now),
        host=Host(id=machine.id, name=machine.name) if machine else here,
        collector=here if machine else None,
        agent=Agent(name="hids-agent", version=machine.version) if machine else Agent(version=settings.VERSION),
        category=category,
        action=action,
        severity=severity,
        message=printable(message),
        changes=printable(changes[:MAX_CHANGES], 512),
        changes_total=fields.pop("changes_total", len(changes)),
        **printable(fields),
    )
    payload = event.model_dump(by_alias=True, exclude_none=True)
    body = json.dumps(payload, ensure_ascii=False)
    prev = state.head_mac
    mac = seal("event", prev, body)
    db.add(EventRow(
        seq=seq, time=now, category=category, action=action,
        severity=SEVERITIES.index(severity),
        kind=event.target.kind if event.target else None,
        item_id=event.target.id if event.target else None,
        agent_id=machine.id if machine else "",
        body=body, prev_mac=prev, mac=mac,
    ))
    state.head_seq, state.head_mac = seq, mac
    state.seal = _state_seal(state)
    db.flush()
    db.info.setdefault("after_commit", []).append(
        lambda: _publish({**payload, "chain": {"prev": prev, "mac": mac}})
    )
    return event


def emit(**fields: Any) -> Event:
    """Ajoute un événement dans sa propre transaction."""
    with write_tx() as db:
        return append(db, **fields)


def _filtered(query, *, alerts: bool | None, severity: str | None, category: str | None,
              kind: str | None, item_id: int | None, contains: str | None, agent_id: str | None):
    if alerts is not None:
        query = query.where(EventRow.severity >= ALERT_LEVEL if alerts else EventRow.severity < ALERT_LEVEL)
    if severity:
        query = query.where(EventRow.severity == SEVERITIES.index(severity))
    if category:
        query = query.where(EventRow.category == category)
    if kind:
        query = query.where(EventRow.kind == kind)
    if item_id is not None:
        query = query.where(EventRow.item_id == item_id)
    if agent_id is not None:
        query = query.where(EventRow.agent_id == agent_id)
    if contains:
        query = query.where(EventRow.body.contains(contains, autoescape=True))
    return query


def search(*, page: int = 1, limit: int = 50, after: int | None = None, alerts: bool | None = None,
           severity: str | None = None, category: str | None = None, kind: str | None = None,
           item_id: int | None = None, contains: str | None = None,
           agent_id: str | None = None) -> tuple[list[dict], int]:
    """Du plus récent au plus ancien, ou dans l'ordre du journal si `after` est donné.

    `agent_id` : une seule machine, "" pour celle du serveur.
    """
    filters = dict(alerts=alerts, severity=severity, category=category, kind=kind,
                   item_id=item_id, contains=contains, agent_id=agent_id)
    with read_tx() as db:
        total = db.scalar(_filtered(select(func.count(EventRow.seq)), **filters))
        query = _filtered(select(EventRow.body), **filters)
        if after is not None:
            query = query.where(EventRow.seq > after).order_by(EventRow.seq)
        else:
            query = query.order_by(EventRow.seq.desc()).offset((page - 1) * limit)
        return [json.loads(body) for body in db.scalars(query.limit(limit))], total


def activity(since, agent_id: str | None = None) -> list[dict]:
    """Nombre d'événements par heure et par gravité, pour les courbes. `agent_id` : comme `search`."""
    hour = func.strftime("%Y-%m-%dT%H:00:00Z", EventRow.time)
    with read_tx() as db:
        query = select(hour, EventRow.severity, func.count()).where(EventRow.time >= since)
        if agent_id is not None:
            query = query.where(EventRow.agent_id == agent_id)
        rows = db.execute(query.group_by(hour, EventRow.severity).order_by(hour))
        return [{"hour": h, "severity": SEVERITIES[s], "count": n} for h, s, n in rows]


def _chained(row) -> dict:
    return {**json.loads(row.body), "chain": {"prev": row.prev_mac, "mac": row.mac}}


def archived(after: int) -> Iterator[dict]:
    """Événements archivés de numéro supérieur à `after`, dans l'ordre."""
    for path in sorted(ARCHIVE_DIR.glob("events-*.jsonl.gz")):
        try:
            if int(path.name.split("-")[2].split(".")[0]) <= after:
                continue
            with gzip.open(path, "rt", encoding="utf-8") as lines:
                for line in lines:
                    event = json.loads(line)
                    if event["seq"] > after:
                        yield event
        except (OSError, EOFError, ValueError, KeyError, IndexError, zlib.error):
            logger.exception("Archive illisible : %s", path)


def read_after(after: int, limit: int) -> tuple[list[dict], int]:
    """Événements scellés qui suivent `after`, archives comprises.

    Le second résultat est le nombre d'événements perdus juste après `after`,
    parce que la limite de stockage a aussi effacé leur archive.
    """
    with read_tx() as db:
        pruned = db.get(EngineState, 1).pruned_seq
        if after >= pruned:
            rows = db.scalars(select(EventRow).where(EventRow.seq > after).order_by(EventRow.seq).limit(limit))
            return [_chained(row) for row in rows], 0
    events = []
    for event in archived(after):
        # Un trou au milieu arrête le lot : il sera compté au prochain appel.
        if event["seq"] > pruned or (events and event["seq"] != events[-1]["seq"] + 1):
            break
        events.append(event)
        if len(events) == limit:
            break
    if not events:
        return [], pruned - after
    return events, events[0]["seq"] - after - 1


def recorded(db, kind: str, item_id: int, action: str) -> bool:
    """Vrai si le journal contient déjà cette action pour cet élément."""
    return db.scalar(select(EventRow.seq).where(
        EventRow.kind == kind, EventRow.item_id == item_id, EventRow.action == action).limit(1)) is not None


def verify() -> dict:
    """Relit toute la chaîne. `ok` est faux dès la première incohérence."""
    with read_tx() as db:
        state = db.get(EngineState, 1)
        result = {"ok": True, "checked": 0, "first_seq": state.pruned_seq + 1,
                  "last_seq": state.head_seq, "error": None}

        def broken(reason: str) -> dict:
            return {**result, "ok": False, "error": reason}

        if state.head_seq and not same(state.seal, _state_seal(state)):
            return broken("l'état du journal a été modifié")
        seq, prev = state.pruned_seq, state.pruned_mac
        rows = db.execute(
            select(EventRow.seq, EventRow.time, EventRow.category, EventRow.action, EventRow.severity,
                   EventRow.kind, EventRow.item_id, EventRow.agent_id, EventRow.body, EventRow.prev_mac, EventRow.mac)
            .order_by(EventRow.seq).execution_options(yield_per=1000)
        )
        for row in rows:
            seq += 1
            if row.seq != seq:
                return broken(f"événement {seq} absent")
            if not same(row.prev_mac, prev) or not same(row.mac, seal("event", prev, row.body)):
                return broken(f"événement {seq} modifié")
            body = json.loads(row.body)
            target = body.get("target") or {}
            index = (iso(row.time), row.category, row.action, SEVERITIES[row.severity], row.kind, row.item_id,
                     row.agent_id)
            if index != (body["time"], body["category"], body["action"], body["severity"],
                         target.get("kind"), target.get("id"), body["host"]["id"] if "collector" in body else ""):
                return broken(f"index de l'événement {seq} modifié")
            prev = row.mac
            result["checked"] += 1
        if seq != state.head_seq or not same(prev, state.head_mac):
            return broken(f"événements manquants après {seq}")
        return result


def _archive(rows) -> None:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    path = ARCHIVE_DIR / f"events-{rows[0].seq:012d}-{rows[-1].seq:012d}.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(_chained(row), ensure_ascii=False) + "\n")
    # Les archives les plus anciennes partent quand le total dépasse la limite.
    files = sorted(ARCHIVE_DIR.glob("events-*.jsonl.gz"), reverse=True)
    size = 0
    for index, file in enumerate(files):
        size += file.stat().st_size
        if index and size > settings.ARCHIVE_MAX_MB * 1024 * 1024:
            file.unlink()


def prune() -> int:
    """Archive puis retire les événements trop vieux ou trop nombreux.

    Les références, dont la première empreinte, ne sont jamais concernées.
    """
    removed = 0
    while True:
        with write_tx() as db:
            state = db.get(EngineState, 1)
            by_count = state.head_seq - settings.EVENT_MAX_ROWS
            cutoff = utcnow() - timedelta(days=settings.EVENT_RETENTION_DAYS)
            first_kept = db.scalar(select(func.min(EventRow.seq)).where(EventRow.time >= cutoff))
            by_age = (first_kept - 1) if first_kept is not None else state.head_seq
            last = min(max(by_count, by_age), state.pruned_seq + 5000)
            rows = db.scalars(
                select(EventRow).where(EventRow.seq <= last).order_by(EventRow.seq)
            ).all() if last > state.pruned_seq else []
            if not rows:
                break
            _archive(rows)
            state.pruned_seq, state.pruned_mac = rows[-1].seq, rows[-1].mac
            state.seal = _state_seal(state)
            db.flush()
            db.execute(delete(EventRow).where(EventRow.seq <= state.pruned_seq))
            removed += len(rows)
    if removed:
        emit(category="audit", action="events_archived", severity="info",
             message=f"{removed} événement(s) archivé(s) par la politique de rétention",
             details={"removed": removed})
    return removed
