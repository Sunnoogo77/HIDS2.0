# Format d'événement `hids.event/1`

Un seul format pour le moteur, les futurs agents, l'export vers un SIEM et les
interfaces. La définition exécutable est `backend/app/events/schema.py`.

Où le lire :

- `logs/events.jsonl` : un événement JSON par ligne, fichier borné en taille ;
- `GET /api/events` : avec filtres ; `?after=<seq>` lit dans l'ordre à partir d'une position ;
- `logs/archive/*.jsonl.gz` : événements retirés par la rétention.

## Exemple

```json
{
  "schema": "hids.event/1",
  "id": "8d5c0c1e-6a51-4b0a-9a53-6f0f3f7f2b11",
  "seq": 128,
  "time": "2026-12-28T01:36:52.114Z",
  "host": {"id": "608acb68-29e9-430d-99b1-1c9ab47e32a1", "name": "srv-web-01"},
  "agent": {"name": "hids-web", "version": "2.1.0"},
  "category": "file",
  "action": "modified",
  "severity": "critical",
  "message": "Le fichier /etc/ssh/sshd_config a changé (content, size)",
  "target": {"kind": "file", "id": 1, "path": "/etc/ssh/sshd_config"},
  "original": {"hash": "3bfc…", "version": 1},
  "reference": {"hash": "9a01…", "version": 3},
  "observed": {"hash": "c77e…"},
  "changes": [{"path": ".", "change": "modified", "fields": ["content", "size"],
               "before": {"content": "9a01…", "size": 20}, "after": {"content": "c77e…", "size": 21}}],
  "changes_total": 1,
  "actor": {"type": "system"},
  "techniques": [{"id": "T1098.004", "name": "Account Manipulation: SSH Authorized Keys"}],
  "details": {},
  "chain": {"prev": "43e6…", "mac": "056b…"}
}
```

## Champs

| Champ | Sens |
| --- | --- |
| `id` | Identifiant unique. À utiliser pour écarter les doublons. |
| `host.id`, `seq` | Machine et position dans son journal. Le couple est unique ; un trou dans `seq` signale une perte. |
| `category` | `file`, `folder`, `ip`, `engine`, `auth`, `audit` |
| `severity` | `info`, `low`, `medium`, `high`, `critical`. À partir de `medium`, c'est une alerte. |
| `original` | Première empreinte jamais relevée. Elle ne change jamais. |
| `reference` | Empreinte tenue pour légitime à cet instant. |
| `observed` | Empreinte relevée par cette analyse. |
| `changes` | 50 changements au plus. `changes_total` donne le vrai nombre. `.` désigne la cible elle-même, `->` le fichier désigné par un lien. |
| `actor` | `system`, `user` ou `anonymous`, avec nom et adresse. |
| `techniques` | Techniques MITRE ATT&CK associées à la cible. |
| `chain` | Sceau HMAC de l'événement et du précédent. Absent de `GET /api/events`. |

Les champs sans valeur sont omis.

## Actions

| Catégorie | Actions |
| --- | --- |
| `file`, `folder` | `baseline_created`, `modified`, `created`, `deleted`, `restored`, `rewritten`, `baseline_accepted`, `scan_failed` |
| `ip` | `connected`, `disconnected`, `scan_failed` |
| `engine` | `started`, `started_after_gap`, `stopped` |
| `auth` | `login_failed`, `login_blocked` |
| `audit` | `monitoring_added`, `monitoring_removed`, `status_changed`, `frequency_changed`, `user_created`, `user_updated`, `user_deleted`, `password_changed`, `events_archived`, `tampering_detected` |

## Règles d'évolution

- Ajouter un champ facultatif ou une action ne change pas la version. Un lecteur ignore ce qu'il ne connaît pas.
- Renommer, retirer ou changer le sens d'un champ donne `hids.event/2`.
- Pour réagir à un événement, se fier à `category`, `action` et `severity`, jamais au texte de `message`.

## Correspondance proposée avec Elastic Common Schema

À confirmer dans le chantier d'export.

| `hids.event/1` | ECS |
| --- | --- |
| `time` | `@timestamp` |
| `id`, `seq`, `action` | `event.id`, `event.sequence`, `event.action` |
| `host.id`, `host.name` | `host.id`, `host.name` |
| `target.path` | `file.path` |
| `observed.hash` (fichier) | `file.hash.sha256` |
| `actor.name`, `actor.ip` | `user.name`, `source.ip` |
| `techniques[].id` | `threat.technique.id` |
