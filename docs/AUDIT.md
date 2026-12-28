# Audit de HIDS-Web 2.0

Audit du commit `41d5145`, décembre 2026. « Reproduit » veut dire que la faille a
été déclenchée sur l'ancien code avant d'être corrigée. Le dernier tableau liste
ce qui **n'est pas** corrigé.

## Verdict sur la version 2.0

Elle affichait une surveillance qu'elle n'assurait pas. Un attaquant pouvait
modifier un dossier surveillé sans alerte, se faire adopter comme référence, ou
effacer les traces par l'API. Et une installation neuve ne permettait plus de se
connecter.

## Détection

| N° | Gravité | Faille | Preuve | Correction |
| --- | --- | --- | --- | --- |
| D-01 | Critique | Un dossier modifié devenait sa propre référence dès la première alerte. | Reproduit : 1 alerte, puis silence | La référence ne change que sur validation d'un administrateur |
| D-02 | Critique | « Stop » effaçait les empreintes : arrêter, modifier, relancer ne laissait rien. | Reproduit : 0 alerte | Références conservées ; analyse immédiate à la reprise |
| D-03 | Critique | Dossier supprimé puis recréé avec un cheval de Troie : accepté comme nouvel état. | Reproduit : 0 alerte | L'absence est un état comparé à la référence |
| D-04 | Critique | L'empreinte d'un dossier ignorait les noms : échanger deux fichiers ne changeait rien. | Reproduit : 0 alerte | Manifeste par fichier, avec ajouts, suppressions, modifications, déplacements |
| D-05 | Élevée | Droits, propriétaire, setuid, capacités et liens non suivis. | Reproduit : `chmod 4777` invisible | Inclus dans la signature ; gain de setuid classé critique |
| D-06 | Élevée | Premier hash relevé au premier passage : jusqu'à une semaine après l'ajout. | Reproduit | Relevé immédiat |
| D-07 | Élevée | Un tube nommé dans un dossier bloquait l'analyse pour toujours. | Reproduit | Ouverture non bloquante, type vérifié |
| D-08 | Élevée | Un fichier illisible était ignoré en silence. | Lecture du code | Signalé à la référence, puis comparé |
| D-09 | Élevée | Chaque redémarrage remettait les délais à zéro : redémarrer chaque semaine annulait les analyses hebdomadaires. | Lecture du code | Prochaine analyse calculée depuis la dernière |
| D-10 | Élevée | Rien ne disait que le HIDS avait été arrêté. | Lecture du code | Signe de vie chaque minute, durée d'aveuglement journalisée, tout est réanalysé |
| D-11 | Moyenne | Un fichier modifié puis remis entre deux analyses passait inaperçu. | Lecture du code | Événement `rewritten` grâce à la date d'inode |
| D-12 | Élevée | Surveillance IP inopérante dans le conteneur (`netstat` et `ping` absents) et comparaison de texte : `10.0.0.1` était « vu » dans `10.0.0.15`. | Reproduit | `psutil`, comparaison d'adresses |

## Traçabilité et stockage

| N° | Gravité | Faille | Preuve | Correction |
| --- | --- | --- | --- | --- |
| T-01 | Critique | Un clic vidait le journal des alertes, sans trace. | Reproduit | Aucune route d'effacement ; ajout seul, imposé aussi par la base |
| T-02 | Élevée | Le premier hash n'était pas garanti, et aucun moyen de déclarer un changement légitime. | Lecture du code | Références versionnées, v1 conservée pour toujours, avec auteur et motif |
| T-03 | Élevée | Modifier la base ou les fichiers ne se voyait pas. | Lecture du code | Journal chaîné et références scellées (HMAC), contrôle au démarrage puis chaque jour |
| T-04 | Élevée | `alerts.log` sans limite, et `hids.log` écrit par deux gestionnaires dont un sans rotation. | Mesuré : 1 modification et 100 analyses, 109 Ko dans `hids.log` | 1,4 Ko pour le même scénario ; journaux, table et archives bornés |
| T-05 | Moyenne | Aucune trace de qui met en pause, supprime ou crée un compte. | Lecture du code | Événements `audit` avec auteur et adresse |

## Accès et API

| N° | Gravité | Faille | Preuve | Correction |
| --- | --- | --- | --- | --- |
| A-01 | Critique | La page de connexion était pré-remplie avec un compte. | Vérifié | Retiré |
| A-02 | Critique | Des secrets ont été versionnés dans le dépôt. | Vérifié | Retirés ; les anciens sont refusés au démarrage. À considérer comme compromis partout où ils ont servi |
| A-03 | Critique | Tout compte pouvait retirer des fichiers de la surveillance. | Reproduit | Lecture pour tous, action pour les administrateurs |
| A-04 | Élevée | Connexion sans limite d'essais, mot de passe vide accepté. | Reproduit : 30 essais | 5 échecs par compte et adresse sur 5 min ; 12 caractères au moins |
| A-05 | Élevée | Un jeton restait valable après un changement de mot de passe. | Reproduit | Clé de session par compte, renouvelée |
| A-06 | Élevée | Jeton dans l'URL du WebSocket, donc dans les journaux ; origine non vérifiée. | Lecture du code | Premier message, origine contrôlée, session revérifiée |
| A-07 | Élevée | Planificateur stocké en `pickle` : écrire `jobs.db` revenait à exécuter du code. | Lecture du code | Planification en mémoire |
| A-08 | Moyenne | `/api/users/me` cassé (422), et un compte `x@local` rendait la liste des comptes illisible (500). | Reproduit | Corrigé |
| A-09 | Moyenne | `/api/status` renvoyait « OK » et des données inventées. | Reproduit | État réel |
| A-10 | Moyenne | Jeton de session dans le `localStorage`, lisible par tout script de la page. | Lecture du code | Cookie `HttpOnly`, `SameSite=Strict` ; en-tête exigé pour agir |

## Projet

| N° | Gravité | Faille | Correction |
| --- | --- | --- | --- |
| P-01 | Critique | Installation neuve inutilisable : `passlib` est incompatible avec le `bcrypt` actuel, qui n'était pas figé. Aucune connexion possible (reproduit). | Dépendances figées, `passlib` retiré |
| P-02 | Élevée | Dépendances vulnérables : 14 avis pour `starlette`, 16 pour `python-multipart`, 6 pour `python-jose`, 23 paquets côté web. | Mises à jour : 0 avis connu des deux côtés |
| P-03 | Élevée | Serveurs de développement exposés sur toutes les interfaces. | Version compilée, ports limités à la machine |
| P-04 | Moyenne | 5 tests, dont 2 en échec ; `node_modules` et `.pyc` versionnés. | 76 tests ; dépôt nettoyé |

## Ce qui n'est pas corrigé

| Limite | Pourquoi | Où la traiter |
| --- | --- | --- |
| Un attaquant root sur la machine peut lire la clé, tout réécrire et resceller. | Un HIDS local ne peut pas s'en protéger seul. | Machine surveillée par un [agent](AGENTS.md) : traité, références et journal sont ailleurs. Serveur : traité si un [export](SIEM.md) est configuré, `verify --copy` compare le journal à la copie du SIEM |
| Restaurer une ancienne copie complète de la base ne se voit pas. | Même raison. | Idem |
| Dans Docker, prendre le contrôle du HIDS permet de lire tous les fichiers de la machine, sans pouvoir y écrire. | Tout surveiller demande de tout lire. | [DOCKER.md](DOCKER.md) |
| Un noyau compromis peut mentir sur le contenu des fichiers. | Limite de tout outil en espace utilisateur. | À expliquer aux étudiants |
| Une modification entre deux analyses est vue après coup, une minute au mieux. | Analyse périodique sur la machine du serveur. | [Agent](AGENTS.md) : environ une seconde sous Linux |
| Pas de double authentification ; TLS par un proxy (fourni pour Docker). | Hors périmètre. | [DOCKER.md](DOCKER.md) |
