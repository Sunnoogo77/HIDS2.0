# Envoyer les événements vers un SIEM

Un attaquant qui devient root peut réécrire le journal du HIDS et le resceller : il lit
la même clé que lui. Il ne peut pas reprendre ce qui est déjà parti ailleurs. L'export
sert donc à deux choses : **exploiter les alertes dans votre SIEM**, et **garder un
témoin hors de la machine**.

| SIEM | Type | Format | Vérifié avec |
| --- | --- | --- | --- |
| Elastic Security | `elastic` | ECS | Elasticsearch 9.2 |
| OpenSearch | `elastic` | ECS | OpenSearch 3 |
| Splunk | `splunk` | JSON | Splunk Enterprise, HEC |
| Wazuh | `syslog` | JSON brut | Wazuh 4.14 |
| rsyslog, syslog-ng | `syslog` | JSON, CEF, LEEF | rsyslog 8.2312, syslog-ng |
| Microsoft Sentinel, ArcSight, Graylog | `syslog` | CEF | format seul, SIEM non testés |
| IBM QRadar | `syslog` | LEEF | format seul, SIEM non testé |
| Autre (Logstash, SOAR, n8n…) | `webhook` | JSON ou ECS | serveur HTTP de test |

## Mise en route

1. Créez `data/export.json` (ou un autre chemin, donné par `HIDS_EXPORT_FILE`) :

   ```json
   {
     "destinations": [
       {"name": "coffre", "type": "syslog", "host": "siem.example.org", "port": 6514,
        "ca_file": "data/siem-ca.pem"}
     ]
   }
   ```

2. Essayez, puis redémarrez le HIDS :

   ```bash
   python -m app.scripts.export check    # le fichier est-il valide ?
   python -m app.scripts.export test     # envoie un événement d'essai
   python -m app.scripts.export status   # ce qui est parti, ce qui attend
   ```

Dans Docker, le dossier `data/` du dépôt est déjà monté : placez-y `export.json`, les
certificats et les secrets (`secret_file`), puis utilisez `docker compose exec hids hids
export test`. `localhost` y désigne le conteneur : donnez le nom ou l'adresse du SIEM.

Au premier envoi, tout le journal part (`"start": "now"` pour ne prendre que la suite).
L'état est aussi visible par un administrateur sur `GET /api/export`.

> Les destinations ne se règlent pas dans l'interface web, exprès : un compte
> administrateur volé ne doit pas pouvoir couper la copie.

## Par SIEM

Les fichiers cités sont dans [`integrations/`](../integrations).

### Elasticsearch et OpenSearch

Chargez une fois `elastic/index-template.json` :

```bash
curl --cacert ca.crt -u elastic -X PUT https://elastic:9200/_index_template/hids \
  -H 'Content-Type: application/json' -d @integrations/elastic/index-template.json
```

```json
{"name": "elastic", "type": "elastic", "url": "https://elastic:9200",
 "secret_file": "data/elastic.key", "ca_file": "data/ca.crt"}
```

Le secret est une clé d'API (la valeur `encoded`). Donnez-lui les seuls droits
`create_doc` et `auto_configure` sur `logs-hids.events-*` : volée, elle ne permet ni de
lire ni d'effacer. Avec `username`, le secret devient un mot de passe (OpenSearch).

Recherches utiles, en ES|QL :

```
FROM logs-hids.events-* | WHERE event.kind == "alert" AND event.severity >= 3
| KEEP @timestamp, host.name, event.action, file.path, threat.technique.id

FROM logs-hids.events-* | STATS dernier = MAX(@timestamp) BY host.name
| WHERE dernier < NOW() - 45 minutes
```

### Splunk

Copiez le dossier `splunk/hids` dans `$SPLUNK_HOME/etc/apps/`, remplacez l'index dans
`savedsearches.conf`, puis créez un jeton HTTP Event Collector.

```json
{"name": "splunk", "type": "splunk", "url": "https://splunk:8088", "index": "security",
 "secret_env": "SPLUNK_HEC_TOKEN", "ca_file": "data/splunk-ca.pem"}
```

L'application apporte trois alertes : fichier sensible modifié, machine silencieuse, trou
dans le journal. HEC n'écarte pas les doublons : ajoutez `| dedup id` à vos comptages.

### Wazuh

Copiez `wazuh/hids_rules.xml` dans `/var/ossec/etc/rules/`, puis au choix :

- **un agent Wazuh est déjà sur la machine** (recommandé, le transport est chiffré) :
  faites-lui lire `logs/events.jsonl` avec `<localfile>` et `<log_format>json</log_format>`.
  Rien à mettre dans `export.json` ;
- **sans agent**, ouvrez une entrée `<remote>` de type `syslog` en TCP. Elle n'est pas
  chiffrée : réservez-la à un réseau de confiance.

  ```json
  {"name": "wazuh", "type": "syslog", "host": "wazuh", "port": 514, "protocol": "tcp",
   "framing": "newline", "header": "none"}
  ```

### Microsoft Sentinel

Passez par une machine relais avec le connecteur « CEF via AMA ». Requêtes dans
`sentinel/queries.kql`.

```json
{"name": "sentinel", "type": "syslog", "host": "relais", "port": 6514, "format": "cef", "header": "rfc3164"}
```

### IBM QRadar

```json
{"name": "qradar", "type": "syslog", "host": "qradar", "port": 6514, "format": "leef",
 "header": "rfc3164", "framing": "newline"}
```

Créez une source de journaux avec ces noms : `HIDS-Web`, `HIDS`.

### Sans SIEM : un simple rsyslog

`rsyslog/hids-receiver.conf` transforme n'importe quelle autre machine en coffre à
journaux, avec TLS et certificat exigé des deux côtés.

## Le HIDS a-t-il été falsifié ?

Exportez les événements du SIEM, un objet JSON par ligne, puis comparez :

```bash
python -m app.scripts.verify --copy evenements-du-siem.jsonl
```

Dans Docker : `docker compose exec -T hids hids verify --copy - < evenements-du-siem.jsonl`.

Chaque événement part avec son sceau. La commande signale les événements **réécrits**
depuis leur envoi, ceux qui ont **disparu** du journal local, et le retour à une **ancienne
base**. Elle lit les formats JSON et ECS, y compris dans l'enveloppe d'un export Elastic
ou Splunk. Lancez-la de préférence avec un code sain, sur une copie de `data/` et `logs/`.

**Surveillez aussi le silence.** Un attaquant qui coupe le HIDS n'envoie rien. Un signe de
vie (`heartbeat`) part toutes les 15 minutes : c'est son absence qui doit alerter. Les
requêtes fournies pour Splunk, Elastic et Sentinel le font. Les règles Wazuh ne savent
pas réagir à une absence : créez un moniteur dans son indexeur.

## Garanties

- **Rien n'est perdu pendant une panne.** La file d'attente est le journal lui-même :
  chaque destination reprend après le dernier événement livré, archives comprises. Si la
  rétention a tout effacé avant, `export_lost` dit combien.
- **Un événement peut arriver deux fois.** `id` est unique ; Elastic écarte seul les doublons.
- **Une destination lente ne retarde rien**, ni les analyses, ni les autres destinations.
- **Une panne se voit** : `export_failed` après 5 minutes, puis `export_restored`.
- **Retirer ou modifier une destination laisse une trace** : `export_changed`.
- **Un événement refusé ne bloque pas la suite** : il est mis de côté et signalé
  (`export_refused`), à condition que la destination en accepte d'autres.

Limites : UDP ne confirme rien, préférez TLS. En TCP et TLS, la fermeture propre de la
connexion prouve que le récepteur a lu, pas qu'il a écrit sur disque. Et un attaquant
root peut toujours envoyer de faux événements **à partir** de son arrivée ; il ne peut
pas changer les précédents.

## Tous les réglages

Au niveau du fichier : `heartbeat_minutes` (15 ; 0 pour désactiver) et `destinations`.
Un réglage inconnu ou un fichier invalide empêche le démarrage : mieux vaut cela que
croire à tort que le journal est copié.

| Réglage | Défaut | Sens |
| --- | --- | --- |
| `name`, `type` | | Obligatoires. Le nom retient l'avancement : ne le changez pas sans raison |
| `min_severity` | `info` | N'envoyer qu'à partir de ce niveau. Les signes de vie partent toujours. Le filtre crée des trous dans `seq` |
| `start` | `beginning` | `now` : ignorer le journal existant |
| `timeout`, `batch` | 10 s, 200 | Délai réseau, événements par envoi |
| `ca_file` | système | Autorité du SIEM. La vérification ne se désactive pas |
| `cert_file`, `key_file` | | Certificat client |
| **syslog** | | |
| `host`, `port` | | Obligatoires |
| `protocol` | `tls` | `tls`, `tcp`, `udp` |
| `tls_version` | `1.2` | En 1.3, le refus d'un certificat client peut passer inaperçu ; le HIDS attend alors une seconde avant chaque envoi |
| `format` | `json` | `json`, `ecs`, `cef`, `leef` |
| `header` | `rfc5424` | `rfc5424`, `rfc3164`, `none` |
| `framing` | `octet-counting` | `newline` si le récepteur attend une ligne par message |
| `facility` | `local0` | `auth`, `authpriv`, `local0` à `local7` |
| `max_bytes` | 8192 | Au-delà, la liste `changes` est raccourcie ; `changes_total` garde le vrai nombre |
| **elastic, splunk, webhook** | | |
| `url` | | Obligatoire |
| `secret_env` ou `secret_file` | | Variable ou fichier qui contient le secret. Webhook : envoyé en `Bearer` |
| `allow_plaintext_secret` | `false` | Accepter `http://` avec un secret, sur un réseau de confiance |
| `index` | `logs-hids.events-default` | Splunk : index du jeton par défaut |
| `username` | | Elastic : mot de passe au lieu d'une clé d'API |
| `sourcetype` | `hids:event` | Splunk |
| `format` | `json` | Splunk et webhook : `json` ou `ecs` |

Pour renvoyer une partie du journal, par exemple vers un nouveau SIEM :

```bash
python -m app.scripts.export resend elastic --after 0
```
