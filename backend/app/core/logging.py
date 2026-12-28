"""Journaux fichiers, tous bornés en taille.

- `hids.log`     : vie de l'application, pour le débogage ;
- `events.jsonl` : un événement de sécurité par ligne, pour un SIEM.

La source de vérité reste la table `events` : ces fichiers sont des copies.
"""
import logging
from logging.handlers import RotatingFileHandler

from app.core.config import settings

settings.LOG_DIR.mkdir(parents=True, exist_ok=True)


def _handler(filename: str, fmt: str) -> RotatingFileHandler:
    handler = RotatingFileHandler(
        settings.LOG_DIR / filename,
        maxBytes=settings.LOG_MAX_MB * 1024 * 1024,
        backupCount=settings.LOG_BACKUPS,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter(fmt))
    return handler


logger = logging.getLogger("hids")
logger.setLevel(settings.LOG_LEVEL.upper())
logger.propagate = False
if not logger.handlers:
    logger.addHandler(_handler("hids.log", "%(asctime)s | %(levelname)s | %(message)s"))
    logger.addHandler(logging.StreamHandler())

event_logger = logging.getLogger("hids.events")
event_logger.setLevel(logging.INFO)
event_logger.propagate = False
if not event_logger.handlers:
    event_logger.addHandler(_handler("events.jsonl", "%(message)s"))

# Chaque exécution d'un job produisait une ligne de journal.
logging.getLogger("apscheduler").setLevel(logging.WARNING)
