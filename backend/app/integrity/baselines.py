"""Références versionnées.

La version 1 est la première empreinte jamais relevée : elle est conservée pour
toujours. Déclarer un changement légitime ajoute une version, sans toucher aux
précédentes.
"""
from sqlalchemy import select

from app.core.audit_key import canonical, same, seal
from app.core.clock import iso, utcnow
from app.db.models import Baseline
from app.integrity import diff, fingerprint, hostfs
from app.integrity.fingerprint import Manifest

PARTIAL = "legacy"


class BaselineTampered(Exception):
    pass


def _mac(row: Baseline, agent_id: str) -> str:
    values = [
        row.kind, row.item_id, row.version, row.path, row.origin, row.signature, row.content_hash,
        row.entry_count, row.reason, row.created_by, iso(row.created_at),
    ]
    # Rien de plus pour la machine locale : ses sceaux d'avant les agents restent valables.
    return seal("baseline", canonical(values + [agent_id] if agent_id else values), row.payload)


def versions(db, kind: str, item_id: int) -> list[Baseline]:
    return list(db.scalars(
        select(Baseline).where(Baseline.kind == kind, Baseline.item_id == item_id).order_by(Baseline.version)
    ))


def load(db, item, kind: str) -> tuple[list[Baseline], Manifest]:
    """Versions et manifeste de référence, reconstruit et vérifié."""
    rows = versions(db, kind, item.id)
    if [r.version for r in rows] != list(range(1, len(rows) + 1)) or len(rows) != item.reference_version:
        raise BaselineTampered("une version de référence manque")
    manifest: Manifest = {}
    for row in rows:
        if not same(row.mac, _mac(row, item.agent_id)):
            raise BaselineTampered(f"la référence v{row.version} a été modifiée")
        if row.path != item.path:
            raise BaselineTampered("le chemin surveillé ne correspond plus à la référence")
        payload = fingerprint.unpack(row.payload)
        manifest = payload if row.version == 1 else diff.apply(manifest, payload)
        if row.origin != PARTIAL and row.signature != fingerprint.signature(manifest):
            raise BaselineTampered(f"la référence v{row.version} est incohérente")
    return rows, manifest


def add(db, kind: str, item, manifest: Manifest, *, origin: str, author: str,
        reason: str | None = None, previous: Manifest | None = None) -> Baseline:
    clean = {path: fingerprint.signed(entry) for path, entry in manifest.items()}
    version = item.reference_version + 1
    row = Baseline(
        kind=kind, item_id=item.id, version=version, path=item.path, origin=origin,
        signature=fingerprint.signature(clean),
        content_hash=fingerprint.content_hash(clean) if kind == "file" else None,
        entry_count=len(clean),
        payload=fingerprint.pack(clean if version == 1 else diff.delta(previous or {}, clean)),
        reason=reason, created_by=author,
        # Précision que SQLite restitue à l'identique dans le sceau.
        created_at=utcnow().replace(microsecond=0),
    )
    row.mac = _mac(row, item.agent_id)
    db.add(row)
    item.reference_version = version
    item.reference_hash = row.content_hash or row.signature
    if version == 1:
        item.original_hash = item.reference_hash
    db.flush()
    return row


def import_legacy(db, kind: str, item, digest: str) -> Baseline:
    """Conserve une empreinte de la version 2.0 comme première référence."""
    if kind == "file":
        manifest = {fingerprint.ROOT: {"t": "file", "h": digest}}
    else:
        manifest = {fingerprint.ROOT: {"t": "dir", "h": digest}}
    row = add(db, kind, item, manifest, origin=PARTIAL, author="migration",
              reason="Empreinte relevée par HIDS-Web 2.0")
    # L'empreinte 2.0 d'un dossier n'est pas un SHA-256 de manifeste.
    item.original_hash = item.reference_hash = digest
    return row


def legacy_matches(kind: str, path: str, reference: Manifest, observed: Manifest) -> bool:
    expected = reference[fingerprint.ROOT]["h"]
    if kind == "file":
        return fingerprint.content_hash(observed) == expected
    return fingerprint.legacy_folder_hash(hostfs.locate(path)) == expected


def summary(row: Baseline) -> dict:
    return {
        "version": row.version, "origin": row.origin, "hash": row.content_hash or row.signature,
        "signature": row.signature, "entry_count": row.entry_count, "reason": row.reason,
        "created_by": row.created_by, "created_at": iso(row.created_at),
    }
