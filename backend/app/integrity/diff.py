"""Écart entre deux manifestes."""
from app.integrity.fingerprint import Manifest, signed

FIELD_NAMES = {
    "t": "type", "h": "content", "s": "size", "m": "mode", "u": "uid", "g": "gid",
    "l": "link_target", "x": "xattrs", "d": "device", "e": "read_error", "sm": "mtime",
}


def public(entry: dict | None) -> dict | None:
    """Entrée avec des noms de champs lisibles, pour les événements et l'API."""
    if entry is None:
        return None
    out = {FIELD_NAMES[k]: v for k, v in signed(entry).items()}
    if "mode" in out:
        out["mode"] = f"{out['mode']:04o}"
    return out


def compare(reference: Manifest, observed: Manifest, partial: bool = False) -> list[dict]:
    """Liste des changements. `partial` : ne comparer que les champs connus de la référence."""
    changes = []
    for path in sorted(reference.keys() | observed.keys()):
        before, after = reference.get(path), observed.get(path)
        if before is None:
            if not partial:
                changes.append({"path": path, "change": "added", "fields": [], "before": None, "after": after})
            continue
        if after is None:
            changes.append({"path": path, "change": "removed", "fields": [], "before": before, "after": None})
            continue
        old, new = signed(before), signed(after)
        keys = old.keys() if partial else old.keys() | new.keys()
        fields = sorted(k for k in keys if old.get(k) != new.get(k))
        if fields:
            changes.append({"path": path, "change": "modified", "fields": fields, "before": before, "after": after})
    return _with_moves(changes)


def _with_moves(changes: list[dict]) -> list[dict]:
    """Réunit une suppression et un ajout de même contenu en un déplacement."""
    removed = {}
    for change in changes:
        entry = change["before"]
        if change["change"] == "removed" and entry.get("h") and entry.get("s"):
            removed.setdefault(entry["h"], []).append(change)
    out, consumed = [], set()
    for change in changes:
        if change["change"] == "added" and removed.get(change["after"].get("h")):
            source = removed[change["after"]["h"]].pop(0)
            consumed.add(id(source))
            old, new = signed(source["before"]), signed(change["after"])
            out.append({**change, "change": "moved", "from": source["path"], "before": source["before"],
                        "fields": sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))})
        else:
            out.append(change)
    return [c for c in out if id(c) not in consumed]


def describe(change: dict) -> dict:
    """Changement tel qu'il figure dans un événement."""
    before, after = public(change["before"]), public(change["after"])
    if change.get("from"):
        before = {"path": change["from"], **before}
    return {"path": change["path"], "change": change["change"],
            "fields": [FIELD_NAMES[f] for f in change["fields"]], "before": before, "after": after}


def touched(previous: Manifest, observed: Manifest) -> list[str]:
    """Chemins réécrits depuis la dernière analyse bien que leur état soit identique.

    L'heure de changement d'inode (ctime) ne se falsifie pas avec `touch` : elle
    trahit un fichier modifié puis remis en place entre deux analyses.
    """
    out = []
    for path, entry in observed.items():
        before = previous.get(path)
        if before is None or entry["t"] != "file" or "ct" not in before:
            continue
        if signed(before) == signed(entry) and (before["ct"], before["i"]) != (entry["ct"], entry["i"]):
            out.append(path)
    return sorted(out)


def delta(previous: Manifest, current: Manifest) -> dict:
    return {
        "set": {p: signed(e) for p, e in current.items() if p not in previous or signed(previous[p]) != signed(e)},
        "del": [p for p in previous if p not in current],
    }


def apply(manifest: Manifest, change: dict) -> Manifest:
    out = {p: e for p, e in manifest.items() if p not in set(change["del"])}
    out.update(change["set"])
    return out
