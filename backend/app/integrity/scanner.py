"""Analyse d'un élément surveillé : relever, comparer, enregistrer, alerter.

Pour une machine distante, l'agent relève et tout le reste se passe ici : il
n'a pas les références, donc un intrus sur sa machine ne peut pas les changer.

Une alerte est émise quand l'état observé change, pas à chaque analyse : un
fichier modifié depuis un mois donne une alerte, pas 43 000.
"""
import os
import threading
from datetime import datetime

from app.core.clock import iso, utcnow
from app.core.logging import logger
from app.db.models import Agent, MonitoredFile, MonitoredFolder
from app.db.session import read_tx, write_tx
from app.events import store
from app.integrity import baselines, diff, fingerprint, sensitive
from app.integrity.fingerprint import ROOT, ScanError

MODELS = {"file": MonitoredFile, "folder": MonitoredFolder}
LABELS = {"file": "Le fichier", "folder": "Le dossier"}
SETID = 0o6000

_running: set[tuple[str, int]] = set()
_running_lock = threading.Lock()


class StaleReview(Exception):
    """L'état a changé depuis que l'administrateur l'a examiné."""


class Busy(Exception):
    """Une analyse de cet élément est déjà en cours."""


class _exclusive:
    """Une seule analyse à la fois par élément."""

    def __init__(self, kind: str, item_id: int):
        self.key = (kind, item_id)

    def __enter__(self):
        with _running_lock:
            if self.key in _running:
                raise Busy
            _running.add(self.key)

    def __exit__(self, *_):
        with _running_lock:
            _running.discard(self.key)


def _target(kind: str, item) -> dict:
    return {"kind": kind, "id": item.id, "path": item.path}


def _journal(db, kind: str, item, *, at: datetime | None = None, **fields) -> None:
    """Événement sur cet élément. `at` : heure du relevé, s'il vient d'un agent."""
    store.append(db, category=kind, target=_target(kind, item), observed_at=iso(at),
                 machine=db.get(Agent, item.agent_id) if item.agent_id else None, **fields)


def _full_path(item, relative: str) -> str:
    return item.path if relative in (ROOT, fingerprint.TARGET) else os.path.join(item.path, relative)


def _gained_setid(change: dict) -> bool:
    before, after = change["before"] or {}, change["after"] or {}
    return after.get("t") == "file" and bool(after.get("m", 0) & ~before.get("m", 0) & SETID)


def assess(kind: str, item, changes: list[dict], previous: fingerprint.Manifest,
           observed: fingerprint.Manifest) -> tuple[str, list[str], list[str]]:
    """Gravité, techniques MITRE et raisons d'un ensemble de changements."""
    level, techniques, reasons = 0, [], []
    for change in changes:
        path = change["path"]
        fields = set(change["fields"])
        metadata_only = change["change"] == "modified" and not fields & {"t", "h", "l", "s", "e"}
        score = 2 if metadata_only or (kind == "folder" and change["change"] in ("added", "moved")) else 3
        known = sensitive.lookup(_full_path(item, path))
        if known:
            score += 1
            techniques += known.techniques
        if _gained_setid(change) or "x" in fields:
            score = 4
            techniques.append("T1548.001")
            reasons.append("setuid_or_capability")
        old, new = previous.get(path, {}), observed.get(path, {})
        # Comparé au relevé précédent : un écart déjà signalé n'a plus de raison de changer de date.
        if ("h" in fields and old.get("h") != new.get("h")
                and old.get("mt") is not None and old["mt"] == new.get("mt")):
            score = 4
            techniques.append("T1070.006")
            reasons.append("modification_date_unchanged")
        level = max(level, score)
    return ("info", "low", "medium", "high", "critical")[min(level, 4)], techniques, sorted(set(reasons))


def _message(kind: str, item, changes: list[dict], observed) -> tuple[str, str]:
    root = observed[ROOT]["t"]
    if root == "absent":
        return "deleted", f"{LABELS[kind]} {item.path} a disparu"
    root_change = next((c for c in changes if c["path"] == ROOT), None)
    if root_change and (root_change["before"] or {}).get("t") == "absent":
        return "created", f"{LABELS[kind]} {item.path}, absent de la référence, est apparu"
    if kind == "file":
        names = ", ".join(sorted({diff.FIELD_NAMES[f] for c in changes for f in c["fields"]}))
        return "modified", f"{LABELS[kind]} {item.path} a changé ({names})"
    counts: dict[str, int] = {}
    for change in changes:
        counts[change["change"]] = counts.get(change["change"], 0) + 1
    words = {"added": "ajout(s)", "removed": "suppression(s)", "modified": "modification(s)", "moved": "déplacement(s)"}
    return "modified", f"{LABELS[kind]} {item.path} a changé : " + ", ".join(
        f"{counts[k]} {w}" for k, w in words.items() if k in counts)


def _digests(kind: str, item, observed) -> dict:
    return {
        "original": {"hash": item.original_hash, "version": 1},
        "reference": {"hash": item.reference_hash, "version": item.reference_version},
        "observed": {"hash": item.current_hash},
    }


def _remember(kind: str, item, observed) -> None:
    item.observed_signature = fingerprint.signature(observed)
    item.observed_manifest = fingerprint.pack(observed)
    item.current_hash = (fingerprint.content_hash(observed) if kind == "file" else item.observed_signature)
    item.entry_count = len(observed)


def _first_reference(db, kind: str, item, observed, actor: dict, at: datetime | None) -> None:
    baselines.add(db, kind, item, observed, origin="initial", author=actor.get("name") or "system")
    _remember(kind, item, observed)
    item.integrity, item.last_error = "ok", None
    blind = fingerprint.unreadable(observed)
    absent = observed[ROOT]["t"] == "absent"
    message = f"Première référence de {item.path}"
    if absent:
        message += " : absent, son apparition déclenchera une alerte"
    if blind:
        message += f" : {len(blind)} élément(s) illisible(s), non couvert(s)"
    _journal(
        db, kind, item, at=at, action="baseline_created", severity="medium" if blind else "info", message=message,
        actor=actor, **_digests(kind, item, observed),
        details={"entries": len(observed), "unreadable": blind[:20], "unreadable_total": len(blind)},
    )


def _record_failure(db, kind: str, item, error: str, severity: str = "high", at: datetime | None = None) -> None:
    item.last_scan = at or utcnow()
    if item.integrity == "error" and item.last_error == error:
        return
    item.integrity, item.last_error = "error", error
    _journal(db, kind, item, at=at, action="scan_failed", severity=severity,
             message=f"{LABELS[kind]} {item.path} n'est plus vérifié : {error}", details={"error": error})


def _fail(kind: str, item_id: int, error: str, severity: str = "high") -> None:
    with write_tx() as db:
        item = db.get(MODELS[kind], item_id)
        if item is not None and not item.deleted_at:
            _record_failure(db, kind, item, error, severity)


def _record(db, kind: str, item, observed, actor: dict, at: datetime | None = None) -> None:
    now = at or utcnow()
    item.last_scan = now
    if item.reference_version == 0 and not baselines.versions(db, kind, item.id):
        if store.recorded(db, kind, item.id, "baseline_created"):
            raise baselines.BaselineTampered("la première référence a été effacée")
        _first_reference(db, kind, item, observed, actor, at)
        return

    rows, reference = baselines.load(db, item, kind)
    partial = rows[-1].origin == baselines.PARTIAL
    if partial and baselines.legacy_matches(kind, item.path, reference, observed):
        # Rien n'a bougé depuis la 2.0 : on complète avec droits, propriétaire, noms.
        baselines.add(db, kind, item, observed, origin="migration", author="migration", previous=reference,
                      reason="Contenu identique à l'empreinte 2.0, complété par les métadonnées")
        reference, partial = observed, False
    if partial and kind == "folder":
        # L'algorithme 2.0 ne disait pas quels fichiers composaient le dossier.
        changes = [{"path": ROOT, "change": "modified", "fields": ["h"], "before": reference[ROOT],
                    "after": {"t": observed[ROOT]["t"]}}]
    else:
        changes = diff.compare(reference, observed, partial=partial)

    previous = fingerprint.unpack(item.observed_manifest) if item.observed_manifest else {}
    signature = fingerprint.signature(observed)
    before, seen = item.integrity, item.observed_signature
    rewritten = diff.touched(previous, observed)
    _remember(kind, item, observed)
    item.last_error = None

    if not changes:
        item.integrity, item.changed_at = "ok", None
        if before not in ("ok", "pending"):
            _journal(db, kind, item, at=at, action="restored", severity="low",
                     message=f"{LABELS[kind]} {item.path} correspond de nouveau à la référence",
                     **_digests(kind, item, observed), details={"previous": before})
        elif rewritten:
            known = any(sensitive.lookup(_full_path(item, p)) for p in rewritten)
            _journal(
                db, kind, item, at=at, action="rewritten", severity="medium" if known else "low",
                message=f"{LABELS[kind]} {item.path} est identique mais a été réécrit depuis la dernière analyse : "
                        "il a pu être modifié puis remis en place",
                **_digests(kind, item, observed),
                details={"paths": rewritten[:20], "paths_total": len(rewritten)})
        return

    item.integrity = "missing" if observed[ROOT]["t"] == "absent" else "changed"
    if signature == seen and before not in ("ok", "pending"):
        return  # déjà signalé
    item.changed_at = now
    severity, techniques, reasons = assess(kind, item, changes, previous, observed)
    action, message = _message(kind, item, changes, observed)
    _journal(
        db, kind, item, at=at, action=action, severity=severity, message=message,
        **_digests(kind, item, observed), changes=[diff.describe(c) for c in changes], changes_total=len(changes),
        techniques=sensitive.technique_list(techniques),
        details={"reasons": reasons} if reasons else {},
    )


def scan(kind: str, item_id: int, *, force: bool = False, actor: dict | None = None) -> bool:
    """Analyse un élément. Faux si elle n'a pas eu lieu (inactif, supprimé, déjà en cours)."""
    try:
        with _exclusive(kind, item_id):
            with read_tx() as db:
                item = db.get(MODELS[kind], item_id)
                if item is None or item.deleted_at or item.agent_id or (item.status != "active" and not force):
                    return False
                path = item.path
            observed = fingerprint.OBSERVERS[kind](path)
            with write_tx() as db:
                item = db.get(MODELS[kind], item_id)
                if item is None or item.deleted_at:
                    return False
                _record(db, kind, item, observed, actor or {"type": "system"})
            return True
    except Busy:
        return False
    except ScanError as exc:
        _fail(kind, item_id, str(exc))
    except baselines.BaselineTampered as exc:
        _fail(kind, item_id, f"référence falsifiée, {exc}", severity="critical")
    except Exception as exc:
        # Une analyse qui échoue en silence vaut un fichier non surveillé.
        logger.exception("Analyse de %s:%s impossible", kind, item_id)
        _fail(kind, item_id, f"erreur interne ({type(exc).__name__})")
    return True


def receive(db, kind: str, item, observed: fingerprint.Manifest, at: datetime) -> None:
    """Traite le relevé d'un agent, comme `scan` traite celui de la machine locale."""
    expected = {"file": "dir", "folder": "file"}[kind]
    if not item.reference_version and observed.get(fingerprint.TARGET, observed[ROOT])["t"] == expected:
        # Un dossier suivi comme fichier ferait croire que son contenu est surveillé.
        real = "un dossier" if kind == "file" else "un fichier"
        item.agent_state = None
        _record_failure(db, kind, item, f"ce chemin est {real} : retirez-le puis ajoutez-le comme tel", at=at)
        return
    try:
        _record(db, kind, item, observed, {"type": "system"}, at)
    except baselines.BaselineTampered as exc:
        _record_failure(db, kind, item, f"référence falsifiée, {exc}", "critical", at)
        item.agent_state = None
        return
    item.agent_state = fingerprint.state(observed)


def receive_failure(db, kind: str, item, error: str, at: datetime) -> None:
    _record_failure(db, kind, item, error, at=at)
    # L'agent renverra un relevé complet dès que la lecture remarchera.
    item.agent_state = None


def _last_received(item) -> fingerprint.Manifest:
    """État à valider pour un agent. Ce qui a changé depuis sur la machine distante
    sera un écart avec la nouvelle référence, donc une alerte au prochain relevé."""
    if not item.observed_manifest:
        raise ValueError("cette machine n'a encore envoyé aucun relevé")
    if item.integrity == "error":
        raise ValueError("le dernier relevé de cette machine a échoué")
    return fingerprint.unpack(item.observed_manifest)


def accept(kind: str, item_id: int, *, signature: str, reason: str, actor: dict) -> dict:
    """Déclare légitime l'état examiné : il devient la nouvelle référence.

    `signature` est celle de l'état vu par l'administrateur. S'il a changé
    entre-temps, rien n'est accepté : sinon un attaquant pourrait glisser sa
    modification juste avant la validation.
    """
    with _exclusive(kind, item_id):
        with read_tx() as db:
            item = db.get(MODELS[kind], item_id)
        observed = None if item.agent_id else fingerprint.OBSERVERS[kind](item.path)
        with write_tx() as db:
            item = db.get(MODELS[kind], item_id)
            if observed is None:
                observed = _last_received(item)
            if fingerprint.signature(observed) != signature:
                raise StaleReview
            rows, reference = baselines.load(db, item, kind)
            changes = diff.compare(reference, observed)
            if not changes:
                raise ValueError("cet état est déjà la référence")
            old = {"hash": item.reference_hash, "version": item.reference_version}
            row = baselines.add(db, kind, item, observed, origin="accepted", author=actor["name"],
                                reason=reason, previous=reference)
            _remember(kind, item, observed)
            item.integrity, item.changed_at, item.last_error = "ok", None, None
            _journal(
                db, kind, item, action="baseline_accepted", severity="low",
                message=f"{actor['name']} a déclaré légitime l'état de {item.path} : référence v{row.version}",
                actor=actor, **_digests(kind, item, observed),
                changes=[diff.describe(c) for c in changes], changes_total=len(changes),
                details={"reason": reason, "previous_reference": old},
            )
            return baselines.summary(row)

