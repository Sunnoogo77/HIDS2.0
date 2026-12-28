"""Vocabulaire et formats, les mêmes que ceux de l'interface web."""
from __future__ import annotations

from datetime import datetime, timezone

from app.cli.style import clean

SEVERITY = {"critical": "Critique", "high": "Élevée", "medium": "Moyenne", "low": "Faible", "info": "Info"}
SEVERITY_COLOR = {"critical": "red", "high": "orange", "medium": "amber", "low": "mute", "info": "mute"}
ALERTS = ("critical", "high", "medium")

INTEGRITY = {"ok": "Conforme", "changed": "Modifié", "missing": "Absent", "error": "Non vérifié",
             "pending": "En attente"}
# Le signe se lit sans la couleur.
SIGN = {"ok": "=", "changed": "≠", "missing": "∅", "error": "?", "pending": "…"}
INTEGRITY_COLOR = {"ok": "blue", "changed": "red", "missing": "red", "error": "amber", "pending": "mute"}
RANK = {"changed": 0, "missing": 0, "error": 1, "pending": 2, "ok": 3}
TO_REVIEW = ("changed", "missing", "error")

STATUS = {"active": "active", "paused": "en pause", "stopped": "arrêtée"}
FREQUENCY = {"minutely": "chaque minute", "hourly": "chaque heure", "daily": "chaque jour", "weekly": "chaque semaine"}
EVERY = {"minute": "minutely", "hour": "hourly", "day": "daily", "week": "weekly"}
KIND = {"file": "Fichier", "folder": "Dossier", "ip": "Adresse IP"}
PLURAL = {"file": "files", "folder": "folders", "ip": "ips"}

ACTION = {
    "baseline_created": "Première empreinte", "modified": "Modification", "created": "Création",
    "deleted": "Suppression", "restored": "Retour à la référence", "rewritten": "Réécriture",
    "baseline_accepted": "Changement validé", "scan_failed": "Analyse impossible", "connected": "Connexion",
    "disconnected": "Déconnexion",
}
CHANGE = {"added": "Ajouté", "removed": "Supprimé", "modified": "Modifié", "moved": "Déplacé"}
FIELD = {
    "type": "Type", "content": "Contenu", "size": "Taille", "mode": "Droits", "uid": "Propriétaire", "gid": "Groupe",
    "link_target": "Cible du lien", "xattrs": "Attributs étendus", "device": "Périphérique", "read_error": "Lecture",
    "mtime": "Date", "path": "Chemin",
}
TYPE = {"file": "fichier", "dir": "dossier", "link": "lien", "absent": "absent"}
HOST_STATUS = {"online": "En ligne", "late": "En retard", "offline": "Injoignable", "revoked": "Révoquée"}
HOST_COLOR = {"online": "good", "late": "amber", "offline": "red", "revoked": "mute"}
ORIGIN = {"initial": "relevée automatiquement", "migration": "complétée après la version 2.0",
          "legacy": "importée de la version 2.0"}
MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")

# Le minimum à surveiller sur un serveur Linux, comme dans l'interface web.
ESSENTIALS = (
    ("file", "/etc/passwd"), ("file", "/etc/shadow"), ("file", "/etc/group"), ("file", "/etc/sudoers"),
    ("folder", "/etc/sudoers.d"), ("folder", "/etc/ssh"), ("file", "/root/.ssh/authorized_keys"),
    ("folder", "/etc/pam.d"), ("file", "/etc/ld.so.preload"), ("file", "/etc/crontab"), ("folder", "/etc/cron.d"),
    ("folder", "/etc/systemd/system"), ("file", "/etc/hosts"),
)


def parse(value: str | None) -> datetime | None:
    if not value:
        return None
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def when(value: str | None) -> str:
    moment = parse(value)
    if moment is None:
        return "jamais"
    moment = moment.astimezone()
    return f"{moment.day} {MONTHS[moment.month - 1]} {moment.year}, {moment:%H:%M}"


def short(value: str | None) -> str:
    """L'heure seule aujourd'hui, la date sinon. Toujours 12 colonnes au plus."""
    moment = parse(value)
    if moment is None:
        return "jamais"
    moment = moment.astimezone()
    if moment.date() == datetime.now().date():
        return f"{moment:%H:%M:%S}"
    return f"{moment:%d/%m %H:%M}"


def ago(value: str | None) -> str:
    moment = parse(value)
    if moment is None:
        return "jamais"
    seconds = (datetime.now(timezone.utc) - moment).total_seconds()
    if seconds < 45:
        return "à l'instant"
    for name, size in (("jour", 86400), ("heure", 3600), ("minute", 60)):
        if seconds >= size:
            return f"il y a {count(round(seconds / size), name)}"
    return "il y a 1 minute"


def count(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,}".replace(",", "\u202f") + " " + (one if abs(n) < 2 else many or one + "s")


def size(n: int) -> str:
    if n < 1024:
        return count(n, "octet")
    value = float(n)
    for unit in ("Kio", "Mio", "Gio", "Tio"):
        value /= 1024
        if value < 1024 or unit == "Tio":
            return f"{value:.1f} {unit}".replace(".", ",")
    raise AssertionError


def field_value(name: str, value) -> str:
    if value is None:
        return "aucun"
    if name == "size" and isinstance(value, int):
        return size(value)
    if name == "mtime" and isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(value / 1e9 if value > 1e15 else value, timezone.utc)
        return when(moment.isoformat())
    if name == "content":
        return clean(value)[:16] + "…"
    if name == "type":
        return TYPE.get(value, clean(value))
    if name in ("uid", "gid") and value == 0:
        return "0 (root)"
    return clean(value)


def mode_warning(before: str | None, after: str | None) -> str | None:
    """Ce qu'un changement de droits a de dangereux, s'il l'est."""
    try:
        gained = int(after or "0", 8) & ~int(before or "0", 8)
    except ValueError:
        return None
    if gained & 0o4000:
        return "Setuid : ce programme s'exécute désormais avec les droits de son propriétaire."
    if gained & 0o2000:
        return "Setgid : ce programme s'exécute désormais avec les droits de son groupe."
    if gained & 0o002:
        return "Tout compte de la machine peut désormais écrire ici."
    return None
