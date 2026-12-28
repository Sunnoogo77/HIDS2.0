"""L'agent proposé au téléchargement, toujours de la version du serveur."""
import hashlib
from functools import lru_cache

from app.agent import bundle

FILE_NAME = "hids-agent.pyz"


@lru_cache(maxsize=1)
def content() -> bytes:
    return bundle.build()


def sha256() -> str:
    return hashlib.sha256(content()).hexdigest()
