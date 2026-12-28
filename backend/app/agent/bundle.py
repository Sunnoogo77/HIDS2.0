"""Réunit l'agent en un seul fichier exécutable par Python, sans dépendance.

    python -m app.agent.bundle hids-agent.pyz

L'agent relève les fichiers avec le même code que le serveur : une seule
définition de ce qu'est une empreinte. Le résultat est identique à chaque
construction, pour que son SHA-256 puisse être vérifié.
"""
import io
import re
import sys
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
FILES = {
    "app/core/config.py": APP / "agent/settings.py",
    "app/core/audit_key.py": APP / "core/audit_key.py",
    "app/integrity/fingerprint.py": APP / "integrity/fingerprint.py",
    "app/integrity/hostfs.py": APP / "integrity/hostfs.py",
    **{f"app/agent/{name}.py": APP / f"agent/{name}.py"
       for name in ("client", "identity", "install", "main", "runner", "spool", "watcher")},
}


def version() -> str:
    # Lu sans importer la configuration du serveur, qui demande ses secrets.
    return re.search(r'VERSION: str = "([^"]+)"', (APP / "core/config.py").read_text(encoding="utf-8"))[1]


def build() -> bytes:
    sources = {name: path.read_bytes() for name, path in FILES.items()}
    sources.update({f"{package}/__init__.py": b"" for package in ("app", "app/agent", "app/core", "app/integrity")})
    sources["app/agent/version.py"] = f'VERSION = "{version()}"\n'.encode()
    sources["__main__.py"] = b"from app.agent.main import main\n\nraise SystemExit(main())\n"
    out = io.BytesIO()
    out.write(b"#!/usr/bin/env python3\n")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(sources):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, sources[name])
    return out.getvalue()


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(build())
