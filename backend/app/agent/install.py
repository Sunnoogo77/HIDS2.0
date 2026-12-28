"""Installation en service systemd, sous un compte qui peut tout lire mais rien écrire."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from app.agent.identity import AgentError
from app.core.config import settings

USER = "hids-agent"
PROGRAM = Path("/usr/local/lib/hids-agent/hids-agent.pyz")
UNIT = Path("/etc/systemd/system/hids-agent.service")

# Pas de ProtectKernelModules, PrivateTmp ni PrivateDevices : ils cacheraient à
# l'agent des dossiers de la machine, qu'il croirait vides.
SERVICE = """\
[Unit]
Description=Agent HIDS, surveillance des fichiers sensibles
Wants=network-online.target
After=network-online.target

[Service]
ExecStart={python} -I {program} run
User={user}
StateDirectory=hids-agent
StateDirectoryMode=0700
Restart=always
RestartSec=5
Nice=5
# Lire tous les fichiers, sans pouvoir y écrire.
AmbientCapabilities=CAP_DAC_READ_SEARCH
CapabilityBoundingSet=CAP_DAC_READ_SEARCH
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native

[Install]
WantedBy=multi-user.target
"""


def _run(*command: str) -> None:
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise AgentError(f"{' '.join(command)} : {(done.stderr or done.stdout).strip()}")


def _check() -> None:
    if not Path("/run/systemd/system").is_dir():
        raise AgentError("systemd absent : utilisez « enroll » puis « run », lancé par votre gestionnaire de services")
    if os.geteuid() != 0:
        raise AgentError("à lancer avec sudo")


def install(enroll, check) -> None:
    """Le jeton ne sert qu'une fois : tout vérifier avant de le dépenser."""
    _check()
    check()
    if subprocess.run(["id", USER], capture_output=True).returncode:
        _run("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", str(settings.DATA_DIR),
             "--shell", "/usr/sbin/nologin", USER)
    if UNIT.exists():
        _run("systemctl", "stop", USER)  # réinstallation
    PROGRAM.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(PROGRAM.parent, 0o755)
    source = Path(sys.argv[0]).resolve()
    if source != PROGRAM:
        shutil.copyfile(source, PROGRAM)
    os.chmod(PROGRAM, 0o644)
    enroll()
    _run("chown", "-R", f"{USER}:{USER}", str(settings.DATA_DIR))
    UNIT.write_text(SERVICE.format(python=sys.executable, program=PROGRAM, user=USER), encoding="utf-8")
    os.chmod(UNIT, 0o644)
    _run("systemctl", "daemon-reload")
    _run("systemctl", "enable", USER)
    _run("systemctl", "restart", USER)
    print("Agent installé et démarré. Suivi : systemctl status hids-agent")


def uninstall() -> int:
    _check()
    if UNIT.exists():
        _run("systemctl", "disable", "--now", USER)
        UNIT.unlink()
        _run("systemctl", "daemon-reload")
    shutil.rmtree(PROGRAM.parent, ignore_errors=True)
    shutil.rmtree(settings.DATA_DIR, ignore_errors=True)
    print("Agent retiré. Révoquez aussi la machine sur le serveur, sinon son silence donnera une alerte.")
    return 0
