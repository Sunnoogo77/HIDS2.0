"""Ajout, réglage et retrait des éléments surveillés.

Chaque action qui réduit la surveillance laisse un événement : mettre en pause
est le premier réflexe d'un attaquant qui a volé un compte.
"""
import os

from sqlalchemy import func, select

from app import engine
from app.core.clock import utcnow
from app.db.models import MonitoredIP
from app.db.session import read_tx, write_tx
from app.events import store
from app.integrity import hostfs
from app.integrity.fingerprint import is_own

MODELS = engine.MODELS


class NotFound(Exception):
    pass


class AlreadyMonitored(Exception):
    pass


def _label(item) -> str:
    return getattr(item, "path", None) or item.ip


def _target(kind: str, item) -> dict:
    return {"kind": kind, "id": item.id, "ip" if kind == "ip" else "path": _label(item)}


def _visible(query, model):
    return query if model is MonitoredIP else query.where(model.deleted_at.is_(None))


def _get(db, kind: str, item_id: int):
    item = db.get(MODELS[kind], item_id)
    if item is None or getattr(item, "deleted_at", None):
        raise NotFound("Élément introuvable")
    return item


def _audit(db, kind: str, item, action: str, severity: str, message: str, actor: dict, **details) -> None:
    store.append(db, category="audit", action=action, severity=severity, message=message,
                 target=_target(kind, item), actor=actor, details=details)


def list_items(kind: str, skip: int, limit: int) -> list:
    model = MODELS[kind]
    with read_tx() as db:
        return list(db.scalars(_visible(select(model), model).order_by(model.id).offset(skip).limit(limit)))


def get_item(kind: str, item_id: int):
    with read_tx() as db:
        return _get(db, kind, item_id)


def counts(kind: str) -> dict[str, int]:
    model = MODELS[kind]
    out = {"active": 0, "paused": 0, "stopped": 0}
    with read_tx() as db:
        for status, number in db.execute(
                _visible(select(model.status, func.count(model.id)), model).group_by(model.status)):
            out[status.value] = number
    return {**out, "total": sum(out.values())}


def _check_path(kind: str, path: str) -> None:
    path = hostfs.real(path)
    hostfs.check_visible(path)
    if is_own(path):
        raise ValueError("Ce dossier est celui où le HIDS écrit : le surveiller déclencherait des alertes sans fin")
    if kind == "file" and os.path.isdir(path):
        raise ValueError("Ce chemin est un dossier : ajoutez-le comme dossier")
    if kind == "folder" and os.path.exists(path) and not os.path.isdir(path):
        raise ValueError("Ce chemin est un fichier : ajoutez-le comme fichier")


def add_item(kind: str, data, actor: dict):
    """Ajoute un élément. Un chemin déjà connu retrouve son historique et ses références."""
    model = MODELS[kind]
    key = "ip" if kind == "ip" else "path"
    values = data.model_dump()
    if kind != "ip":
        _check_path(kind, values["path"])
    with write_tx() as db:
        item = db.scalar(select(model).where(getattr(model, key) == values[key]))
        revived = item is not None
        if revived and getattr(item, "deleted_at", None) is None:
            raise AlreadyMonitored("Déjà surveillé")
        if revived:
            item.deleted_at = None
            item.frequency, item.status = values["frequency"], values["status"]
        else:
            item = model(**values)
            db.add(item)
        db.flush()
        _audit(db, kind, item, "monitoring_added", "info",
               f"Surveillance de {_label(item)} " + ("reprise, références conservées" if revived else "ajoutée"),
               actor, frequency=item.frequency.value, revived=revived)
        db.refresh(item)
    # Première analyse immédiate : sans elle, l'état relevé serait celui du
    # premier passage, jusqu'à une semaine plus tard.
    engine.schedule(kind, item, now=True)
    return item


def set_frequency(kind: str, item_id: int, frequency, actor: dict):
    with write_tx() as db:
        item = _get(db, kind, item_id)
        if item.frequency != frequency:
            old, item.frequency = item.frequency, frequency
            _audit(db, kind, item, "frequency_changed", "low",
                   f"Fréquence de {_label(item)} : {old.value} → {frequency.value}", actor,
                   before=old.value, after=frequency.value)
    engine.schedule(kind, item)
    return item


def set_status(kind: str, item_id: int, status, actor: dict):
    """Active ou suspend. Les références sont gardées dans tous les cas : ce qui
    change pendant l'arrêt est détecté à la reprise."""
    with write_tx() as db:
        item = _get(db, kind, item_id)
        if item.status != status:
            old, item.status = item.status, status
            _audit(db, kind, item, "status_changed", "info" if status == "active" else "medium",
                   f"Surveillance de {_label(item)} : {old.value} → {status.value}", actor,
                   before=old.value, after=status.value)
    # À la reprise, vérifier tout de suite ce qui s'est passé pendant l'arrêt.
    engine.schedule(kind, item, now=True)
    return item


def set_all(kind: str, status, actor: dict) -> int:
    model = MODELS[kind]
    with read_tx() as db:
        ids = list(db.scalars(_visible(select(model.id), model).where(model.status != status)))
    changed = 0
    for item_id in ids:
        try:
            set_status(kind, item_id, status, actor)
            changed += 1
        except NotFound:
            pass  # supprimé entre-temps
    return changed


def remove_item(kind: str, item_id: int, actor: dict) -> None:
    """Retire de la surveillance. Références et événements sont conservés."""
    with write_tx() as db:
        item = _get(db, kind, item_id)
        _audit(db, kind, item, "monitoring_removed", "medium",
               f"Surveillance de {_label(item)} retirée", actor)
        if kind == "ip":
            db.delete(item)
        else:
            item.deleted_at = utcnow()
    engine.scheduler.unschedule_item(kind, item_id)
