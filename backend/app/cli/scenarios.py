"""Attaques rejouées par `hids learn` et l'écran « Comprendre ».

Rien n'est exécuté ni modifié : ce sont des textes comparés. Mêmes scénarios que
l'interface web (hids-web/src/lib/scenarios.js).
"""
from __future__ import annotations

import hashlib
from typing import NamedTuple, Optional


class Scenario(NamedTuple):
    id: str
    title: str
    path: str
    mode: str
    severity: str
    before: Optional[tuple]  # None : le fichier n'existe pas
    after: tuple
    goal: str
    check: str
    technique: tuple
    new_mode: Optional[str] = None

    def digest(self, attacked: bool) -> Optional[str]:
        """Vraie empreinte SHA-256 du texte affiché."""
        lines = self.after if attacked else self.before
        return None if lines is None else hashlib.sha256("\n".join(lines).encode()).hexdigest()

    def diff(self) -> list:
        """Lignes `(signe, texte)` du fichier après l'attaque."""
        before = self.before or ()
        out = []
        for old, new in zip(before, self.after):
            out += [(" ", old)] if old == new else [("-", old), ("+", new)]
        return out + [("+", line) for line in self.after[len(before):]]


_PASSWD = ("root:x:0:0:root:/root:/bin/bash", "alice:x:1000:1000:Alice:/home/alice:/bin/bash")
_CRON = ("17 *  * * *  root  run-parts /etc/cron.hourly", "25 6  * * *  root  run-parts /etc/cron.daily")
_FIND = ("(programme binaire, 224 Kio)",)
_KEY = ("ssh-ed25519 AAAAC3Nza…Qx7f alice@portable",)

SCENARIOS = (
    Scenario(
        "ssh", "Rouvrir la porte SSH", "/etc/ssh/sshd_config", "0644", "high",
        ("Port 22", "PermitRootLogin no", "PasswordAuthentication no", "AllowUsers alice deploy"),
        ("Port 22", "PermitRootLogin yes", "PasswordAuthentication yes", "AllowUsers alice deploy"),
        "Se connecter à distance en root avec un simple mot de passe, quand il le veut.",
        "Comparez avec votre configuration de déploiement. Regardez dans le journal des connexions qui a ouvert "
        "une session juste avant.",
        ("T1098.004", "SSH Authorized Keys")),
    Scenario(
        "key", "Laisser sa propre clé", "/root/.ssh/authorized_keys", "0600", "critical",
        _KEY, (*_KEY, "ssh-ed25519 AAAAC3Nza…9kLm backup@srv"),
        "Garder un accès durable. Changer tous les mots de passe ne le ferme pas, et le nom « backup » n'éveille "
        "pas les soupçons.",
        "Chaque clé doit appartenir à quelqu'un que vous pouvez nommer. Retirez celle que personne ne reconnaît.",
        ("T1098.004", "SSH Authorized Keys")),
    Scenario(
        "sudo", "Devenir root sans mot de passe", "/etc/sudoers.d/90-web", "0440", "critical",
        None, ("www-data ALL=(ALL) NOPASSWD: ALL",),
        "Donner tous les droits au compte du site web. La prochaine faille du site suffira pour prendre la machine.",
        "Un compte de service n'a jamais besoin de tous les droits. Surveiller le dossier, et non un fichier, est "
        "ce qui révèle cet ajout.",
        ("T1548.003", "Sudo and Sudo Caching")),
    Scenario(
        "cron", "Revenir chaque minute", "/etc/crontab", "0644", "high",
        _CRON, (*_CRON, "*  *  * * *  root  /var/tmp/.cache/update"),
        "Relancer son programme même après un redémarrage ou un nettoyage incomplet.",
        "Un programme lancé depuis /tmp ou /var/tmp, ou caché par un point, est presque toujours suspect.",
        ("T1053.003", "Cron")),
    Scenario(
        "user", "Ajouter un second root", "/etc/passwd", "0644", "critical",
        _PASSWD, (*_PASSWD, "sysupd:x:0:0::/var/lib/sysupd:/bin/bash"),
        "Créer un compte discret dont le numéro 0 en fait l'égal de root.",
        "Un seul compte doit porter l'UID 0. Tout autre est une intrusion.",
        ("T1136.001", "Local Account")),
    Scenario(
        "suid", "Piéger un programme sans le toucher", "/usr/bin/find", "0755", "critical",
        _FIND, _FIND,
        "Le programme n'a pas changé d'un octet, mais il s'exécute désormais avec les droits de root pour "
        "n'importe qui.",
        "Le hash du contenu ne voit rien ici. C'est pourquoi le HIDS relève aussi les droits, le propriétaire et "
        "le type.",
        ("T1548.001", "Setuid and Setgid"), new_mode="4755"),
)
