# HIDS-Web

**Détection d'intrusion sur l'hôte, à but éducatif.** L'outil relève l'empreinte des
fichiers et dossiers sensibles, la compare régulièrement, et raconte ce qui a changé.

* **La première empreinte est gardée pour toujours.** Déclarer un changement légitime
  crée une nouvelle référence, avec son auteur et son motif, sans effacer les précédentes.
* **Tout est tracé.** Le journal est en ajout seul et scellé : le modifier se voit.
* **Le disque ne se remplit pas.** Une alerte par changement, pas une par analyse.
* **On apprend pourquoi.** Chaque fichier sensible connu est relié à la technique
  d'attaque MITRE ATT&CK qui le vise.

À lire : [l'audit de sécurité](docs/AUDIT.md) · [le format des événements](docs/EVENT_FORMAT.md) · [l'export vers un SIEM](docs/SIEM.md) · [Docker](docs/DOCKER.md) · [plusieurs machines](docs/AGENTS.md) · [le terminal](docs/TERMINAL.md) · [la suite](docs/PLAN.md)

---

## Démarrage (Docker)

```bash
docker compose up -d --build
docker compose exec hids hids create-admin --username alice
```

Interface et API : <http://localhost:8000>. Le conteneur surveille la machine qui
l'héberge, montée en lecture seule. Windows, macOS, HTTPS, droits et publication :
[docs/DOCKER.md](docs/DOCKER.md).

## Démarrage (sans Docker, Python 3.10 ou plus)

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export JWT_SECRET=$(openssl rand -hex 32)      # à conserver d'un lancement à l'autre
python -m app.scripts.create_admin --username alice
uvicorn app.main:app --port 8000
```

Un compte sans droits `root` ne lit pas tout : les fichiers illisibles sont signalés.

## Dans le terminal

```bash
docker compose exec hids hids cli                  # tableau de bord plein écran
docker compose exec hids hids cli learn ssh        # rejoue une attaque
```

Installation sur votre ordinateur, commandes et scripts : [docs/TERMINAL.md](docs/TERMINAL.md).

## Mise à jour depuis la 2.0

La base est complétée au premier démarrage et vos anciennes empreintes deviennent la
première référence. Avant de commencer :

1. sauvegardez `data/` ;
2. remplacez `JWT_SECRET` : les secrets courts ou déjà publiés sont refusés ;
3. changez les mots de passe : `create_admin --username <nom> --reset-password`.

`data/jobs.db` et `logs/alerts.log` ne servent plus.

---

## Utiliser l'API

```bash
TOKEN=$(curl -s http://localhost:8000/api/auth/login \
  --data-urlencode username=alice --data-urlencode "password=$MOT_DE_PASSE" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
api() { curl -s -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" "$@"; }
B=http://localhost:8000/api

# Surveiller un fichier (fréquence : minutely, hourly, daily, weekly)
api $B/monitoring/files -d '{"path":"/etc/ssh/sshd_config","frequency":"minutely"}'
# Ce qui a changé, et la signature de cet état
api $B/monitoring/files/1/changes
# Le déclarer légitime
api $B/monitoring/files/1/accept -d '{"signature":"<signature>","reason":"Mise à jour de SSH"}'
# Toutes les références et tous les événements depuis le début
api $B/monitoring/files/1/history
# Alertes récentes
api "$B/events?alerts=true"
# Le journal et les références sont-ils intacts ?
api $B/integrity/verify
```

`HIDS_ENABLE_DOCS=true` ouvre la documentation interactive sur `/docs`.

| Rôle | Peut |
| --- | --- |
| Lecteur | consulter les éléments, les alertes et les rapports |
| Administrateur | tout le reste : ajouter, mettre en pause, valider, gérer les comptes |

## Architecture

```
backend/app/
  integrity/   relevé, comparaison, références, chemins sensibles
  events/      format commun et journal scellé
  export/      envoi vers les SIEM et comparaison avec leur copie
  api/         routes REST et WebSocket
  services/    comptes, éléments surveillés, réseau
  core/        configuration, jetons, planification, clé d'audit
  agent/       programme installé sur les machines distantes
  cli/         version terminal : commandes et tableau de bord
  engine.py    démarrage, signe de vie, état de santé
hids-web/      interface React
docker/        commande de l'image, HTTPS, test de l'image
integrations/  règles et configurations prêtes pour les SIEM
data/          hids.db, audit.key   (à sauvegarder, à ne pas publier)
logs/          hids.log, events.jsonl, archive/
```

Réglages : voir [`.env.example`](.env.example) et `backend/app/core/config.py`.

Sans Docker, l'API sert aussi l'interface compilée : `cd hids-web && npm ci && npm run build`,
puis lancez-la avec `HIDS_WEB_DIR=../hids-web/dist`.

## Tests

```bash
cd backend && pip install -r requirements-dev.txt && python -m pytest
```

---

## Interface (développement)

```bash
cd hids-web
npm ci
npm run dev        # http://localhost:5173, relié à l'API de http://127.0.0.1:8000 (HIDS_API pour une autre)
npm test && npm run lint
```

---

## Licence

MIT
