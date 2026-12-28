"""Compare le journal local avec la copie gardée par un SIEM.

Un attaquant root lit la clé d'audit : il peut réécrire le journal et le
resceller, ou restaurer une ancienne base. `verify` ne voit alors rien. Mais les
sceaux déjà partis ne sont plus à sa portée : ils ne correspondront plus.
"""
import json
from typing import Iterable, Iterator

from sqlalchemy import select

from app.db.models import EngineState, EventRow
from app.db.session import read_tx
from app.events import store


def _unwrap(value: dict) -> dict:
    """Retrouve l'événement dans l'enveloppe d'une exportation Elastic ou Splunk."""
    for key in ("_source", "result", "event", "data", "_raw"):
        inner = value.get(key)
        if isinstance(inner, str) and inner.lstrip().startswith("{"):
            try:
                inner = json.loads(inner)
            except ValueError:
                continue
        # En ECS, `event` est un groupe de champs et non l'événement.
        if isinstance(inner, dict) and not (key == "event" and "hids" in value):
            return _unwrap(inner)
    return value


def read_copy(lines: Iterable[str]) -> Iterator[tuple[str, int, str]]:
    """(machine, numéro, sceau) de chaque ligne JSON, avec ou sans en-tête syslog."""
    for line in lines:
        start = line.find("{")
        if start < 0:
            continue
        try:
            value = _unwrap(json.loads(line[start:]))
            source = value["hids"] if isinstance(value.get("hids"), dict) else value
            # Le journal d'un serveur contient aussi les événements de ses agents.
            yield (source.get("collector") or value["host"])["id"], int(source["seq"]), source["chain"]["mac"]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue


def compare(lines: Iterable[str]) -> dict:
    with read_tx() as db:
        state = db.get(EngineState, 1)
        host, head, pruned = state.host_id, state.head_seq, state.pruned_seq
        local = {seq: mac for seq, mac in db.execute(select(EventRow.seq, EventRow.mac))}
    for event in store.archived(0):
        if event["seq"] <= pruned:
            local.setdefault(event["seq"], (event.get("chain") or {}).get("mac"))
    first = min(local, default=head + 1)

    seen, different, absent, future, too_old, others = set(), set(), set(), set(), 0, 0
    for host_id, seq, mac in read_copy(lines):
        if host_id != host:
            others += 1
            continue
        seen.add(seq)
        if seq > head:
            future.add(seq)
        elif seq < first:
            too_old += 1  # retiré des archives par la limite de stockage
        elif seq not in local:
            absent.add(seq)
        elif local[seq] != mac:
            different.add(seq)
    problems = []
    if different:
        problems.append(f"{len(different)} événement(s) réécrit(s) depuis leur envoi")
    if absent:
        problems.append(f"{len(absent)} événement(s) reçu(s) par le SIEM, absent(s) du journal local")
    if future:
        problems.append(f"le journal local s'arrête à {head}, le SIEM est allé jusqu'à {max(future)} : "
                        "une ancienne base a pu être restaurée")
    if not seen:
        problems.append("aucun événement de cette machine dans la copie")
    span = [s for s in local if seen and min(seen) <= s <= max(seen)]
    return {
        "ok": not problems, "errors": problems, "compared": len(seen) - len(future), "local_head": head,
        "different": sorted(different)[:20], "absent": sorted(absent)[:20], "beyond_head": sorted(future)[:20],
        # Normal si la destination filtre avec min_severity.
        "missing_in_copy": sum(s not in seen for s in span),
        "too_old": too_old, "other_hosts": others,
    }
