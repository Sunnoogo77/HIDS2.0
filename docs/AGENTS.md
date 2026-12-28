# Surveiller plusieurs machines

Un serveur central, et un agent sur chaque machine à surveiller. L'agent relève les
fichiers, le serveur compare, garde les références et alerte.

```
 srv-web-01  ─ agent ─┐
 srv-db-01   ─ agent ─┼─ HTTPS ─►  serveur HIDS  ─►  interface, SIEM
 poste-prof  ─ agent ─┘            références, journal
```

L'agent appelle toujours le serveur, jamais l'inverse : aucun port n'est ouvert sur
les machines surveillées.

## Pourquoi l'agent ne juge rien

Un HIDS local a une faiblesse : l'intrus devenu root peut réécrire les références et
le journal, puis tout resceller. Ici, il ne trouve ni les unes ni l'autre. Il peut
arrêter l'agent, mais son silence est une alerte. Ce qui est parti ne se reprend plus.

| Ce que fait l'intrus sur la machine | Ce que voit le serveur |
| --- | --- |
| Modifie un fichier surveillé | `modified`, en une seconde environ sous Linux |
| Le modifie puis le remet en place | `modified` et `restored`, ou `rewritten` |
| Tue l'agent ou coupe le réseau | `agent_offline`, gravité haute, après 3 minutes |
| Efface les relevés en attente | `agent_reports_lost` ou `agent_conflict` |
| Copie l'identité de l'agent ailleurs | `agent_conflict` : la numérotation se contredit |
| Noie le serveur sous de faux relevés | `agent_flooding` : 1000 par heure au plus, le reste attend |

## Installer un agent

Il faut Python 3.9 ou plus, rien d'autre. Le serveur doit être joignable en HTTPS :
voir [DOCKER.md](DOCKER.md#https-et-accès-par-le-réseau).

1. Un administrateur crée une invitation, avec `hids enroll srv-web-01` ([TERMINAL.md](TERMINAL.md))
   ou par l'API. Elle sert une fois et expire en une heure :

   ```bash
   curl -X POST https://hids.exemple.fr/api/hosts/enroll \
     -H "Authorization: Bearer $JETON" -H 'Content-Type: application/json' -d '{"name": "srv-web-01"}'
   ```

2. La réponse contient `command`, à coller sur la machine à surveiller. Elle télécharge
   l'agent, vérifie son empreinte, inscrit la machine et installe un service systemd.

3. Ajoutez des chemins, comme pour la machine locale, avec `host_id` en plus :

   ```bash
   curl -X POST https://hids.exemple.fr/api/monitoring/files \
     -H "Authorization: Bearer $JETON" -H 'Content-Type: application/json' \
     -d '{"path": "/etc/passwd", "host_id": "…"}'
   ```

**Certificat interne** (`HIDS_TLS=internal`) : copiez l'autorité sur la machine, ajoutez
`--cacert root.crt` à `curl` et `--ca-file root.crt` à la commande `install`. L'agent
vérifie toujours le certificat : aucune option ne permet de l'ignorer.

| Commande (`python3 hids-agent.pyz …`) | Effet |
| --- | --- |
| `install --server URL --token JETON` | inscrit la machine et installe le service |
| `enroll --server URL --token JETON` | inscrit seulement, sans systemd |
| `run` | surveille au premier plan |
| `status` | dernier contact et relevés en attente ; code 1 si coupé |
| `uninstall` | retire le service et l'identité |

### Dans un conteneur

```bash
HIDS_SERVER=https://hids.exemple.fr HIDS_ENROLL_TOKEN=… \
  docker compose -f docker-compose.agent.yml up -d
```

C'est l'image du serveur, avec les mêmes droits et les mêmes pièges de montage :
voir [DOCKER.md](DOCKER.md).

### S'exercer sur un seul ordinateur

`http://` n'est accepté que vers `localhost`, ou avec `--allow-plaintext` sur un réseau
d'exercice. La clé et la liste des fichiers circulent alors en clair.

## Fonctionnement

- **Temps réel** : inotify signale un changement, l'élément est analysé aussitôt et le
  relevé part. L'analyse périodique continue, car inotify ne voit pas tout. Un fichier
  qui change sans cesse est analysé de moins en moins souvent, jusqu'à 5 minutes.
- **Hors ligne** : les relevés attendent sur le disque, numérotés, 100 Mo au plus. Ils
  partent dans l'ordre au retour du serveur, avec leur heure réelle (`observed_at`).
- **Consignes** : l'agent demande toutes les 15 secondes ce qu'il doit surveiller. Il s'en
  souvient si le serveur est injoignable au démarrage.
- **Réseau** : seul ce qui a bougé est envoyé. Le contenu des fichiers ne quitte jamais la
  machine, mais leurs noms, tailles, droits et empreintes, oui.
- **Droits** : le service tourne sous `hids-agent`, qui peut tout lire et rien écrire
  (`CAP_DAC_READ_SEARCH`).

| Variable de l'agent | Défaut | Rôle |
| --- | --- | --- |
| `HIDS_AGENT_DIR` | `/var/lib/hids-agent` | identité et file d'attente |
| `HIDS_AGENT_SPOOL_MB` | 100 | taille de la file |
| `HIDS_AGENT_MAX_WATCHES` | 8000 | dossiers suivis en temps réel, 0 pour aucun |
| `HIDS_MAX_FILE_MB` | 0 | au-delà, le contenu n'est pas lu (0 : pas de limite) |
| `HIDS_HOST_NAME` | nom d'hôte | nom proposé à l'inscription |

Côté serveur : `HIDS_AGENT_OFFLINE_SECONDS` (180) et `HIDS_AGENT_SYNC_SECONDS` (15).

## API

Tout compte peut lire. Les actions sont réservées aux administrateurs.

| Route | Effet |
| --- | --- |
| `GET /api/hosts`, `GET /api/hosts/{id}` | machines, serveur compris (`local`), avec état et compteurs |
| `PATCH /api/hosts/{id}` | renomme (`name`) |
| `DELETE /api/hosts/{id}` | révoque l'agent ; références et journal sont gardés |
| `POST /api/hosts/enroll` | invitation. `host_id` : réinstaller une machine en gardant ses références |
| `GET /api/hosts/enrollments`, `DELETE …/{id}` | invitations en cours |
| `GET /api/events?host_id=…` | journal d'une machine ; aussi sur `/api/monitoring/files` et `folders` |

`status` vaut `online`, `late` (une minute sans nouvelles), `offline` ou `revoked`.
Valider un changement, lire l'historique ou relancer une analyse : mêmes routes que pour
la machine locale. Une analyse demandée part au prochain échange.

## Limites

- **Root peut mentir.** Un intrus qui contrôle la machine et connaît le protocole peut
  envoyer de faux relevés rassurants. Aucun agent ne s'en protège entièrement ; ce qui a
  été relevé avant lui reste acquis.
- **Premier relevé** : si la machine est déjà compromise, son état devient la référence.
- **Un même serveur pour tous** : c'est la cible à protéger. [Exportez le journal](SIEM.md).
- **Grands dossiers** : pour 100 000 fichiers, comptez une vingtaine de secondes par
  alerte, et environ 800 Mo de mémoire au plus fort pour l'agent.
- **Windows et macOS** : l'agent n'y a pas été testé, et n'y aurait pas de temps réel.
- **Adresses IP** : surveillées seulement depuis le serveur.
