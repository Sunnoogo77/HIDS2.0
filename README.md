# HIDS-Web

**Un intrus finit presque toujours par modifier un fichier. Cet outil le voit.**

Il relève l'empreinte des fichiers sensibles de vos machines, la compare sans relâche à
une référence, et explique ce que chaque changement peut vouloir dire. C'est un projet
éducatif, construit et durci comme un vrai détecteur d'intrusion.

![Un intrus modifie cinq fichiers dans un terminal, et leurs empreintes passent au rouge dans l'interface](docs/captures/attaque.gif)

<sub>Enregistrement réel, accéléré quatre fois, dans le [laboratoire](#attaquez-vous-même) :
les machines et leurs fichiers sont fictifs, la détection ne l'est pas.</sub>

## Comment ça marche

![Relever, comparer, alerter, décider](docs/captures/fonctionnement.png)

Chaque empreinte dessinée est un vrai hash SHA-256 : deux contenus identiques donnent le
même dessin, et une seule lettre changée le bouleverse.

## Attaquez vous-même

Le laboratoire lance un serveur HIDS, trois fausses machines et un coffre à journaux dans
Docker. Rien de votre ordinateur n'est surveillé ni modifié.

```bash
git clone https://github.com/Sunnoogo77/HIDS2.0 && cd HIDS2.0
demo/lab.sh demarrer     # affiche l'adresse et le mot de passe
demo/lab.sh attaquer     # à lancer avec l'interface sous les yeux
```

L'intrus fait alors cinq gestes, tous courants dans de vraies intrusions :

| Son geste | Ce qu'il y gagne | MITRE ATT&CK |
| --- | --- | --- |
| Ajoute sa clé dans `/root/.ssh/authorized_keys` | Revenir, même si tous les mots de passe changent | [T1098.004](https://attack.mitre.org/techniques/T1098/004/) |
| Autorise root dans `/etc/ssh/sshd_config` | Se connecter à distance en root | [T1098.004](https://attack.mitre.org/techniques/T1098/004/) |
| Dépose un fichier dans `/etc/sudoers.d` | Donner tous les droits au compte du site web | [T1548.003](https://attack.mitre.org/techniques/T1548/003/) |
| Ajoute une ligne à `/etc/crontab` | Relancer son programme chaque minute | [T1053.003](https://attack.mitre.org/techniques/T1053/003/) |
| `chmod 4755 /usr/bin/find` | Devenir root sans changer un octet du programme | [T1548.001](https://attack.mitre.org/techniques/T1548/001/) |

À vous ensuite : `demo/lab.sh entrer` ouvre un terminal root sur `srv-web-01`. Essayez de
modifier un fichier surveillé sans vous faire voir. `demo/lab.sh arreter` efface tout.

## La première empreinte ne s'efface jamais

![La première empreinte, la référence v2 validée et l'état observé, tous trois différents](docs/captures/premiere-empreinte.png)

Un changement peut être légitime. Un administrateur le valide alors, avec un motif, et il
devient la nouvelle référence. Mais la première empreinte et toutes les suivantes restent :
on peut toujours savoir ce qui a changé, quand, et qui l'a accepté.

C'est ce qui trahit une dérive lente, où chaque petit changement paraît raisonnable.

## Et si l'intrus efface ses traces ?

Le journal est scellé : chaque événement est lié au précédent, et en modifier un seul
casse la chaîne. Mais un intrus devenu root **sur le serveur HIDS** peut lire la clé et tout
resceller. Le laboratoire joue ce cas :

```console
$ demo/lab.sh falsifier
Avant : critical | Le fichier /root/.ssh/authorized_keys a changé (content, size)
Après : info | Sauvegarde terminée

$ demo/lab.sh verifier      # sur le serveur, tout paraît intact
  "ok": true

$ demo/lab.sh comparer      # le coffre, lui, avait gardé une copie
  "ok": false,
  "errors": ["10 événement(s) réécrit(s) depuis leur envoi"]
```

<sub>Sorties abrégées. Le nombre dépend de ce que vous avez fait avant.</sub>

La leçon vaut pour tous les outils de sécurité : **une preuve gardée au même endroit que le
crime ne prouve rien.** D'où les agents et l'export.

## Surveiller plusieurs machines

![Trois machines relèvent, le serveur compare, l'interface, le terminal et le SIEM reçoivent](docs/captures/architecture.png)

Un petit agent relève les fichiers de chaque machine. Le serveur garde les références et
juge : l'intrus ne les trouve donc pas sur la machine qu'il attaque. S'il coupe l'agent, son
silence devient une alerte.

![Page Machines : deux machines altérées, une injoignable dont l'état est inconnu](docs/captures/machines.png)

Un changement est signalé en une seconde environ sous Linux. Installation :
[docs/AGENTS.md](docs/AGENTS.md).

## Comprendre, pas seulement surveiller

![Rejouer une attaque : le fichier avant et après, et son empreinte qui change](docs/captures/rejouer-une-attaque.png)

La page **Comprendre** fait changer une lettre et regarder le hash, rejoue six attaques sans
rien toucher, montre pourquoi la première empreinte compte, et explique pourquoi chaque
fichier sensible est visé.

## Tout faire depuis le terminal

![Le tableau de bord dans un terminal](docs/captures/terminal.gif)

Un seul fichier Python, sans dépendance, avec un tableau de bord et des commandes pour vos
scripts : [docs/TERMINAL.md](docs/TERMINAL.md).

---

## Installer pour de vrai

Sous Linux, avec Docker :

```bash
docker compose up -d --build
docker compose exec hids hids create-admin --username alice
```

Ouvrez <http://localhost:8000>, connectez-vous et choisissez « Surveiller l'essentiel ». Le
conteneur surveille la machine qui l'héberge : il peut tout y lire, mais rien y écrire.

| Pour | Lire |
| --- | --- |
| HTTPS, droits du conteneur, publication sur Docker Hub | [docs/DOCKER.md](docs/DOCKER.md) |
| Ajouter des machines | [docs/AGENTS.md](docs/AGENTS.md) |
| Envoyer les événements à Elastic, Splunk, Wazuh, Sentinel, QRadar… | [docs/SIEM.md](docs/SIEM.md) |
| Le format des événements | [docs/EVENT_FORMAT.md](docs/EVENT_FORMAT.md) |
| Les failles de la version 2.0 et leurs corrections | [docs/AUDIT.md](docs/AUDIT.md) |

<details>
<summary><b>Sans Docker</b> (Python 3.10 ou plus)</summary>

L'interface demande aussi Node.js, pour la compiler une fois.

```bash
(cd hids-web && npm ci && npm run build)
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export JWT_SECRET=$(openssl rand -hex 32)      # à conserver d'un lancement à l'autre
python -m app.scripts.create_admin --username alice
HIDS_WEB_DIR=../hids-web/dist uvicorn app.main:app --port 8000
```

Un compte sans droits `root` ne lit pas tout : les fichiers illisibles sont signalés.
Réglages : [`.env.example`](.env.example) et `backend/app/core/config.py`.

</details>

<details>
<summary><b>Mise à jour depuis la 2.0</b></summary>

La base est complétée au premier démarrage et vos anciennes empreintes deviennent la
première référence. Avant de commencer :

1. sauvegardez `data/` ;
2. remplacez `JWT_SECRET` : les secrets courts ou déjà publiés sont refusés ;
3. changez les mots de passe : `create_admin --username <nom> --reset-password`.

`data/jobs.db` et `logs/alerts.log` ne servent plus.

</details>

<details>
<summary><b>Utiliser l'API</b></summary>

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

`HIDS_ENABLE_DOCS=true` ouvre la documentation interactive sur `/docs`. Un compte lecteur
consulte ; seul un administrateur ajoute, met en pause, valide et gère les comptes.

</details>

## Ce que l'outil ne fait pas

- **Il constate, il n'empêche pas.** Il ne dit pas non plus qui a modifié le fichier.
- **La première empreinte doit être saine.** Sur une machine déjà compromise, c'est
  l'état de l'intrus qui devient la référence.
- **Un noyau compromis peut mentir** sur le contenu des fichiers, comme à tout outil de ce type.
- **Sans agent, le contrôle est périodique** : une fois par minute au mieux.
- **Windows et macOS n'ont pas été testés.** L'image Docker l'a été sur Linux `amd64`.

Pour un parc en production, préférez un outil éprouvé comme Wazuh ou AIDE. Celui-ci sert à
comprendre ce qu'ils font.

## Modifier le code

<details>
<summary><b>Organisation, tests et développement</b></summary>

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
demo/          laboratoire : machines fictives, attaque, falsification
integrations/  règles et configurations prêtes pour les SIEM
data/          hids.db, audit.key   (à sauvegarder, à ne pas publier)
logs/          hids.log, events.jsonl, archive/
```

```bash
(cd backend && pip install -r requirements-dev.txt && python -m pytest)
(cd hids-web && npm ci && npm test && npm run lint)
cd hids-web && npm run dev        # http://localhost:5173, relié à l'API de http://127.0.0.1:8000 (HIDS_API pour une autre)
```

</details>

## Licence

MIT
