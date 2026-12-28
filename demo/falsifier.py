"""Ce que ferait un intrus devenu root sur le serveur HIDS lui-même.

Il a la base et la clé des sceaux. Il transforme donc l'alerte la plus gênante en
message anodin, puis rescelle tout le journal. Lancé par lab.sh dans le conteneur
du laboratoire : ne le lancez jamais sur un vrai journal.
"""
import json
import os

from sqlalchemy import text

from app.db.models import EngineState
from app.db.session import write_tx
from app.events import store

if os.environ.get("HIDS_HOST_NAME") != "serveur-hids":
    raise SystemExit("Réservé au laboratoire")

with write_tx() as db:
    rows = db.execute(text("SELECT seq, body, prev_mac, mac, severity FROM events ORDER BY seq")).all()
    target = next((r.seq for r in rows if '"modified"' in r.body and "authorized_keys" in r.body), None)
    if target is None:
        raise SystemExit("Aucune alerte à maquiller : lancez d'abord demo/lab.sh attaquer")
    trigger = db.execute(text("SELECT sql FROM sqlite_master WHERE name = 'events_no_update'")).scalar()
    db.execute(text("DROP TRIGGER events_no_update"))
    prev = rows[0].prev_mac
    for row in rows:
        body, severity = row.body, row.severity
        if row.seq == target:
            event = json.loads(body)
            print("Avant :", event["severity"], "|", event["message"])
            event.update(severity="info", message="Sauvegarde terminée")
            print("Après :", event["severity"], "|", event["message"])
            body, severity = json.dumps(event, ensure_ascii=False), 0
        mac = store.seal("event", prev, body)
        db.execute(text("UPDATE events SET body = :b, prev_mac = :p, mac = :m, severity = :v WHERE seq = :s"),
                   {"b": body, "p": prev, "m": mac, "v": severity, "s": row.seq})
        prev = mac
    state = db.get(EngineState, 1)
    state.head_mac = prev
    state.seal = store._state_seal(state)
    db.flush()
    db.execute(text(trigger))
print(f"Événement {target} réécrit, {len(rows)} événements rescellés")
