"""Connexions réseau de la machine, y compris depuis un conteneur."""
import os

import psutil

from app.integrity import hostfs


def net_connections() -> list:
    """Dans un conteneur, /proc ne montre que son propre réseau.

    Le /proc monté de la machine donne celui de son processus 1, donc le sien.
    psutil n'y trouve pas de liste de processus : les connexions sont complètes,
    mais sans PID ni nom de programme.
    """
    base = hostfs.root()
    if base:
        init = f"{base}/proc/1"
        if not os.path.exists(f"{init}/net/tcp"):
            # Rendre les connexions du conteneur ferait croire que tout va bien.
            raise OSError("le réseau de la machine n'est pas visible : montez / entier")
        psutil.PROCFS_PATH = init
    return psutil.net_connections(kind="inet")
