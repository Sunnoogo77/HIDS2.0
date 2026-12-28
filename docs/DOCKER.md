# HIDS-Web dans Docker

Une seule image contient l'API et l'interface. Elle surveille la machine qui fait
tourner Docker, pas seulement le conteneur.

## Démarrer (Linux)

```bash
docker compose up -d --build
docker compose exec hids hids create-admin --username alice
```

Interface et API : <http://localhost:8000>. Ajoutez les chemins tels qu'ils existent
sur la machine : `/etc/ssh/sshd_config`, pas `/host/etc/ssh/sshd_config`.

Sans le dépôt, avec l'image publiée :

```bash
docker run -d --name hids --restart unless-stopped \
  -v /:/host:ro,rslave -v hids-data:/app/data -v hids-logs:/app/logs \
  -p 127.0.0.1:8000:8000 --read-only --tmpfs /tmp \
  --cap-drop ALL --cap-add DAC_READ_SEARCH --cap-add CHOWN --cap-add SETUID --cap-add SETGID \
  --security-opt no-new-privileges --security-opt label=disable --userns host \
  <compte>/hids-web:2.1
docker exec -it hids hids create-admin --username alice
```

| Commande | Effet |
| --- | --- |
| `hids create-admin --username NOM [--reset-password]` | crée un compte ou change son mot de passe |
| `hids verify` | contrôle les sceaux du journal et des références |
| `hids export check`, `test`, `status` | copie du journal vers un [SIEM](SIEM.md), réglée dans `data/export.json` |
| `hids cli [COMMANDE]` | tableau de bord et commandes : [TERMINAL.md](TERMINAL.md) |
| `hids agent` | surveille cette machine pour un autre serveur : [AGENTS.md](AGENTS.md) |

## Comment le conteneur voit la machine

`/` est monté en lecture seule sur `/host`, et `HIDS_HOST_ROOT=/host` l'indique au
HIDS. Les pièges de cette méthode, et ce qui en protège :

| Piège | Réponse |
| --- | --- |
| Un lien absolu (`/etc/x` → `/run/x`) mène au fichier **du conteneur**. | Le HIDS suit les liens lui-même, sans sortir de `/host`. |
| Montage oublié : tout paraît absent, et l'absence devient la référence. | Refus de démarrer ; un chemin non monté est une erreur, jamais une absence. |
| Fichier monté seul (`-v /etc/passwd:/host/etc/passwd`) : `mv` ou `vim` le remplacent et le conteneur garde l'ancien. | Refusé. Montez le dossier. |
| Le HIDS voit ses propres données par `/host` et s'alerte sans fin. | Ses dossiers sont reconnus par inode et ignorés. |
| Un disque branché après le démarrage reste invisible. | `rslave` transmet les nouveaux montages. |
| Le nom d'hôte est un identifiant aléatoire. | Lu dans `/etc/hostname` de la machine. |
| Les connexions réseau sont celles du conteneur. | Lues dans `/proc/1/net` de la machine, sans PID ni nom de programme. |

### Ne surveiller qu'une partie

- Certains dossiers : remplacez le montage par `-v /etc:/host/etc:ro`. La surveillance
  d'adresses IP demande `/` entier.
- Un dossier d'exercice : `HIDS_HOST_PATH=/home/moi/exercice docker compose up -d`. Il
  devient la racine : `exercice/etc/passwd` s'appelle `/etc/passwd`.
- Le conteneur seul : `HIDS_HOST_ROOT=` (vide), sans montage.

### Windows et macOS

Docker Desktop fait tourner Linux dans une machine virtuelle : `/` est **la sienne**.
Montez un dossier de votre ordinateur, avec `HIDS_HOST_PROPAGATION=rprivate`. Pour
surveiller le système lui-même, lancez l'API directement dessus.

`path / is mounted on / but it is not a shared or slave mount` : même réglage.

## Droits du conteneur

Pour tout surveiller, il faut pouvoir **tout lire**, `/etc/shadow` compris. Prendre
le contrôle du HIDS donne donc accès à tous les fichiers de la machine : ne l'exposez
pas sans TLS, et réservez les comptes administrateurs.

En revanche il ne peut rien modifier. Le montage est en lecture seule, mais cela ne
suffit pas : un processus root dans le conteneur pourrait ouvrir
`/host/run/docker.sock` et commander Docker. Le HIDS quitte donc root au démarrage
(UID 10001) et ne garde que `CAP_DAC_READ_SEARCH`, qui permet de lire et non d'écrire.
Ne remplacez pas cela par `privileged: true`.

Avec Docker sans root (*rootless*), le HIDS ne lit que ce que votre compte peut lire. Le
reste est signalé comme illisible.

## Données

| Dossier | Contenu |
| --- | --- |
| `data/` | base, `audit.key` (sceaux), `jwt.secret` (sessions) |
| `logs/` | `events.jsonl` pour un collecteur, `hids.log`, archives |

Ils appartiennent à l'UID 10001. Sauvegardez `data/` conteneur arrêté, avec `sudo`.
Quiconque lit `data/jwt.secret` peut se faire passer pour un administrateur, et avec
`audit.key` resceller un journal modifié : gardez une copie des événements ailleurs.

Venant d'une version où l'image ne voyait que ses propres fichiers : les anciennes
références décrivent le conteneur, pas la machine. Repartez d'un dossier `data/` vide.

## HTTPS et accès par le réseau

Par défaut le port n'est ouvert que sur la machine. Caddy ajoute HTTPS et ferme l'accès direct :

```bash
export HIDS_DOMAIN=hids.exemple.fr           # nom public : certificat Let's Encrypt
# ou, sur un réseau interne :
export HIDS_DOMAIN=hids.lan HIDS_TLS=internal
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d
```

Avec `internal`, les navigateurs avertissent tant que l'autorité de Caddy n'est pas
installée (`docker compose … cp caddy:/data/caddy/pki/authorities/local/root.crt .`).

## Tester l'image

```bash
docker build -t hids-web . && python3 docker/smoke_test.py
```

Le test surveille de vrais fichiers de la machine, en modifie un dans un dossier
temporaire et vérifie l'alerte, les droits du processus et la conservation des données.

## Publier sur Docker Hub

Une fois :

1. sur Docker Hub, créer le dépôt `hids-web` et un jeton d'accès *Read & Write* ;
2. sur GitHub, *Settings → Secrets and variables → Actions* : variable
   `DOCKERHUB_USERNAME`, secret `DOCKERHUB_TOKEN`.

À chaque version, mettre `VERSION` à jour dans `backend/app/core/config.py`, puis :

```bash
git tag v2.1.0 && git push origin v2.1.0
```

GitHub teste, construit pour `amd64` et `arm64`, puis publie `2.1.0` et `2.1` (et
`latest`), avec inventaire des composants et attestation de provenance.
