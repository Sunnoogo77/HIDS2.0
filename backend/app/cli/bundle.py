"""Réunit la version terminal en un seul fichier, sans dépendance, comme l'agent.

    python -m app.cli.bundle hids.pyz
"""
import sys
from pathlib import Path

from app.agent.bundle import APP, pack

FILES = {
    "app/core/http_client.py": APP / "core/http_client.py",
    **{f"app/cli/{name}.py": APP / f"cli/{name}.py"
       for name in ("api", "commands", "events", "labels", "main", "prints", "scenarios", "screens", "session",
                    "style", "terminal", "tui", "views")},
}


def build() -> bytes:
    return pack(FILES, "app/cli/version.py", "app.cli.main")


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(build())
