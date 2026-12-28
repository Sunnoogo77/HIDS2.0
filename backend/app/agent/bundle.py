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
    "app/core/http_client.py": APP / "core/http_client.py",
    "app/integrity/fingerprint.py": APP / "integrity/fingerprint.py",
    "app/integrity/hostfs.py": APP / "integrity/hostfs.py",
    **{f"app/agent/{name}.py": APP / f"agent/{name}.py"
       for name in ("client", "identity", "install", "main", "runner", "spool", "watcher")},
}


def version() -> str:
    # Lu sans importer la configuration du serveur, qui demande ses secrets.
    return re.search(r'VERSION: str = "([^"]+)"', (APP / "core/config.py").read_text(encoding="utf-8"))[1]


def pack(files: dict[str, Path], version_file: str, main: str) -> bytes:
    """Archive exécutable faite de `files`. `main` : module dont la fonction `main` est lancée."""
    sources = {name: path.read_bytes() for name, path in files.items()}
    packages = {"/".join(name.split("/")[:depth]) for name in files for depth in range(1, name.count("/") + 1)}
    sources.update({f"{package}/__init__.py": b"" for package in packages})
    sources[version_file] = f'VERSION = "{version()}"\n'.encode()
    sources["__main__.py"] = f"from {main} import main\n\nraise SystemExit(main())\n".encode()
    out = io.BytesIO()
    out.write(b"#!/usr/bin/env python3\n")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(sources):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, sources[name])
    return out.getvalue()


def build() -> bytes:
    return pack(FILES, "app/agent/version.py", "app.agent.main")


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(build())
