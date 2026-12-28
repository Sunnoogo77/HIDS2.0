# HIDS dans le terminal

Un seul fichier Python, sans rien à installer d'autre : un tableau de bord plein écran, et
des commandes pour les scripts. Il parle au serveur par la même API que l'interface web,
avec les mêmes comptes et les mêmes droits.

![Vue d'ensemble](captures/terminal-vue-ensemble.png)

Chaque hash est dessiné comme une empreinte digitale, avec le même tracé que dans
l'interface web : deux hash égaux donnent le même dessin.

## Installer

Il faut Python 3.9 ou plus sur l'ordinateur depuis lequel vous travaillez.

```bash
mkdir -p ~/.local/bin
curl -fsS -o ~/.local/bin/hids http://localhost:8000/api/cli/hids.pyz
chmod +x ~/.local/bin/hids
hids login http://localhost:8000
hids
```

Avec Docker, il est déjà dans l'image : `docker compose exec hids hids cli`, suivi au
besoin d'une commande. La session n'y est pas gardée d'une commande à l'autre.

Depuis le dépôt : `cd backend && python -m app.cli`.

## Tableau de bord

![Un changement à examiner](captures/terminal-detail.png)

| Touche | Effet |
| --- | --- |
| `1` à `5`, `Tab` | vue d'ensemble, surveillance, journal, machines, comprendre |
| `↑` `↓` `PgUp` `PgDn`, `Entrée`, `Échap` | se déplacer, ouvrir, revenir |
| `/` | filtrer par texte |
| `e` | seulement ce qui est à examiner, ou les alertes du journal |
| `m` | machine suivante |
| `v` | valider un changement, avec un motif |
| `s`, `p`, `x`, `a` | contrôler, suspendre, retirer, ajouter |
| `i` | inviter une machine, depuis l'écran Machines |
| `?`, `q` | aide, quitter |

L'écran suit le serveur toutes les 2 secondes. S'il ne répond plus, un bandeau le dit :
l'écran ne montre jamais un ancien état comme s'il était actuel. Il faut au moins 64
colonnes sur 18 lignes ; 140 sur 44 pour tout voir.

L'écran **Comprendre** rejoue six attaques et montre l'empreinte qui change. Rien n'est
modifié sur la machine.

![Une attaque rejouée](captures/terminal-attaque.png)

## Commandes

| Commande | Effet |
| --- | --- |
| `hids status` | l'essentiel en un écran |
| `hids list [--review]` | éléments surveillés, ou seulement ceux à examiner |
| `hids show /etc/ssh` | première empreinte, référence, état observé, historique |
| `hids log [-f] [--alerts] [--grep TEXTE] [CHEMIN]` | journal ; `-f` affiche la suite en direct |
| `hids accept /etc/ssh` | montre le changement, puis demande le motif de validation |
| `hids scan /etc/ssh` | contrôle maintenant et attend le résultat |
| `hids add /etc/ssh/ /etc/passwd --every minute` | surveille ; un dossier finit par `/` |
| `hids add --essentials` | les 13 chemins à surveiller d'abord sous Linux |
| `hids every`, `pause`, `resume`, `remove` | règle ou arrête la surveillance |
| `hids hosts`, `enroll NOM`, `revoke NOM` | machines et agents |
| `hids verify` | contrôle les sceaux du journal et des références |
| `hids learn [ssh]` | rejoue une attaque |
| `hids print FICHIER` | dessine l'empreinte d'un fichier de cet ordinateur |

`--host MACHINE` limite à une machine. Un élément se désigne par son chemin, ou par
l'identifiant que donne `hids list` (`file:3`). `hids COMMANDE --help` détaille.

## Dans un script

- **Codes de sortie** : 0 tout va bien, 1 quelque chose est à examiner, 2 erreur.
- **`--json`** sur les commandes de lecture. `hids log --json` écrit un événement
  [`hids.event/1`](EVENT_FORMAT.md) par ligne.
- **Identité** : `HIDS_SERVER`, `HIDS_USERNAME` et `HIDS_PASSWORD`, ou `HIDS_TOKEN`.

```bash
hids status > /dev/null || echo "HIDS : à examiner, ou injoignable" | mail -s HIDS admin@exemple.fr
```

Valider sans regarder viderait l'outil de son sens. Un script doit donc donner la
signature de l'état qu'il a examiné, et le serveur refuse si cet état a bougé depuis :

```bash
signature=$(hids show /etc/hosts --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["changes"]["signature"])')
hids accept /etc/hosts --signature "$signature" --reason "Déploiement 42"
```

## Sécurité

- Le mot de passe n'est jamais enregistré. Le jeton l'est dans `~/.config/hids/session.json`,
  lisible par vous seul, jusqu'à son expiration (30 minutes, `HIDS_TOKEN_MINUTES` sur le
  serveur). `hids logout` l'efface de cet ordinateur ; il reste valable jusqu'à son terme.
- Le jeton d'un serveur n'est jamais envoyé à un autre, et les redirections ne sont pas suivies.
- `http://` n'est accepté que vers `localhost`, ou avec `--allow-plaintext`. Certificat
  interne : `--ca-file root.crt`. Aucune option n'ignore un certificat invalide.
- Un nom de fichier peut contenir des séquences qui pilotent le terminal. Elles sont
  affichées (`\x1b[2J`), jamais exécutées.

## Limites

- Le tableau de bord demande Linux, macOS ou WSL. Les commandes devraient marcher sous
  Windows, mais ni Windows ni macOS n'ont été testés.
- La police du terminal doit contenir les caractères braille, ce qui est courant.
- Le journal du tableau de bord remonte à 1000 événements : au-delà, filtrez.
- Les comptes et l'export se règlent ailleurs : interface web et [SIEM.md](SIEM.md).
