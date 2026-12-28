"""Contrôle du HIDS par lui-même : journal et références."""
from sqlalchemy import select

from app.db.models import EngineState
from app.db.session import read_tx, write_tx
from app.events import store
from app.integrity import baselines
from app.integrity.scanner import MODELS

_last: dict | None = None


def verify_all() -> dict:
    journal = store.verify()
    result = {"ok": journal["ok"], "journal": journal, "baselines": {"ok": True, "checked": 0, "errors": []}}
    with read_tx() as db:
        for kind, model in MODELS.items():
            for item in db.scalars(select(model).where(model.reference_version > 0)):
                try:
                    rows, _ = baselines.load(db, item, kind)
                    result["baselines"]["checked"] += len(rows)
                except Exception as exc:
                    result["baselines"]["errors"].append(f"{kind}:{item.id} : {exc}")
    if result["baselines"]["errors"]:
        result["ok"] = result["baselines"]["ok"] = False
    return result


def daily_check() -> dict:
    """Vérifie et signale une falsification, une seule fois tant qu'elle ne change pas."""
    global _last
    result = verify_all()
    problem = None if result["ok"] else {
        "journal": result["journal"]["error"], "baselines": result["baselines"]["errors"][:20]}
    if problem and problem != _last:
        with write_tx() as db:
            if db.get(EngineState, 1) is not None:
                store.append(db, category="audit", action="tampering_detected", severity="critical",
                             message="Le journal ou les références du HIDS ont été falsifiés", details=problem)
    _last = problem
    return result
