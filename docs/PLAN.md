# Suite du projet

Tous les chantiers s'appuient sur [`hids.event/1`](EVENT_FORMAT.md).

| Étape | Chantier | Dépend de | En parallèle avec |
| --- | --- | --- | --- |
| 1 | **Docker** : image publiable, montage en lecture seule de l'hôte, proxy TLS | cet audit | SIEM |
| 1 | **Export SIEM** : fait, voir [SIEM.md](SIEM.md) | cet audit | Docker |
| 2 | **Agents** : enrôlement, envoi, serveur central | Docker, et la file d'attente de l'export | Interface |
| 2 | **Interface web** : refonte, volet pédagogique, vue par machine | cet audit ; la vue par machine attend les agents | Agents |
| 3 | **Terminal** : consultation et validation via l'API | API des agents | |
| 4 | **README et démonstrations** | tout le reste | |

## Points d'appui dans le code

- **Export** : `app/export/delivery.py` lit le journal depuis la position retenue par destination (`store.read_after`), archives comprises. Un agent peut réutiliser le type `webhook` pour écrire au serveur central. État pour l'interface : `GET /api/export`.
- **Agents** : `app/integrity` ne dépend pas de l'API web. Le serveur central doit identifier un événement par `(host.id, seq)`, signaler les trous et garder le sceau d'origine. Les éléments surveillés devront porter un `host_id`.
- **Docker** (fait, voir [DOCKER.md](DOCKER.md)) : tout accès à un chemin surveillé passe par `app/integrity/hostfs.py`, qui traduit les chemins et suit les liens. Ne jamais ouvrir directement `item.path`.
- **Pédagogie** : `GET /api/monitoring/catalog` explique pourquoi chaque fichier sensible est visé, avec sa technique MITRE.
