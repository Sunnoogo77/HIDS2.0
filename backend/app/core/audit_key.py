"""Clé qui scelle le journal et les références (HMAC-SHA256).

Elle protège contre qui modifie la base sans avoir la clé. Un attaquant root sur
la même machine peut lire les deux : seule une copie du journal sur une autre
machine (agent, SIEM) protège contre lui.
"""
from __future__ import annotations  # l'agent tourne aussi avec Python 3.9

import hashlib
import hmac
import json
import os
import secrets
from functools import lru_cache

from app.core.config import settings

KEY_FILE = "audit.key"


@lru_cache(maxsize=1)
def _key() -> bytes:
    if settings.AUDIT_KEY:
        return settings.AUDIT_KEY.encode()
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = settings.DATA_DIR / KEY_FILE
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        key = path.read_text().strip()
        if len(key) < 32:
            raise RuntimeError(f"{path} est vide ou tronqué : restaurez la clé d'audit.")
        return key.encode()
    key = secrets.token_hex(32)
    with os.fdopen(fd, "w") as handle:
        handle.write(key)
    return key.encode()


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def seal(*parts: str | bytes) -> str:
    mac = hmac.new(_key(), digestmod=hashlib.sha256)
    for part in parts:
        data = part.encode("utf-8", "surrogatepass") if isinstance(part, str) else part
        # La longueur évite que ("ab","c") et ("a","bc") aient le même sceau.
        mac.update(len(data).to_bytes(8, "big") + data)
    return mac.hexdigest()


def same(a: str | None, b: str | None) -> bool:
    return hmac.compare_digest((a or "").encode(), (b or "").encode())
