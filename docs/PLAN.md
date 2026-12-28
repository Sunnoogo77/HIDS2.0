# Suite du projet

Tous les chantiers s'appuient sur [`hids.event/1`](EVENT_FORMAT.md).

| Étape | Chantier | Dépend de | En parallèle avec |
| --- | --- | --- | --- |
| 1 | **Docker** : image publiable, montage en lecture seule de l'hôte, proxy TLS | cet audit | SIEM |
| 1 | **Export SIEM** : fait, voir [SIEM.md](SIEM.md) | cet audit | Docker |
| 2 | **Agents** : fait, voir [AGENTS.md](AGENTS.md) | Docker, et la file d'attente de l'export | Interface |
| 2 | **Interface web** : refonte, volet pédagogique, vue par machine | cet audit ; vue par machine avec `GET /api/hosts` | Agents |
| 3 | **Terminal** : fait, voir [TERMINAL.md](TERMINAL.md) | API des agents | |
| 4 | **README et démonstrations** | tout le reste | |

## Points d'appui dans le code

- **Export** : `app/export/delivery.py` lit le journal depuis la position retenue par destination (`store.read_after`), archives comprises. État pour l'interface : `GET /api/export`.
- **Agents** (fait) : l'agent relève, le serveur compare (`scanner.receive`). Toute machine passe donc par le même code et les mêmes routes. Protocole dans `app/services/agent_service.py`, programme dans `app/agent`, réuni en un fichier par `app/agent/bundle.py`.
- **Docker** (fait, voir [DOCKER.md](DOCKER.md)) : tout accès à un chemin surveillé passe par `app/integrity/hostfs.py`, qui traduit les chemins et suit les liens. Ne jamais ouvrir directement `item.path`.
- **Pédagogie** : `GET /api/monitoring/catalog` explique pourquoi chaque fichier sensible est visé, avec sa technique MITRE.
