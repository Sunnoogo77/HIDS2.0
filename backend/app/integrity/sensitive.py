"""Chemins que les attaquants visent, et pourquoi.

Sert à graduer la gravité des alertes et à expliquer, dans l'interface, l'intérêt
de surveiller chaque fichier. Les techniques renvoient à https://attack.mitre.org.
"""
from dataclasses import dataclass
from fnmatch import fnmatchcase

TECHNIQUES = {
    "T1003.008": "OS Credential Dumping: /etc/passwd and /etc/shadow",
    "T1014": "Rootkit",
    "T1037.004": "Boot or Logon Initialization Scripts: RC Scripts",
    "T1053.003": "Scheduled Task/Job: Cron",
    "T1070.002": "Indicator Removal: Clear Linux or Mac System Logs",
    "T1070.006": "Indicator Removal: Timestomp",
    "T1098.004": "Account Manipulation: SSH Authorized Keys",
    "T1136.001": "Create Account: Local Account",
    "T1505.003": "Server Software Component: Web Shell",
    "T1543.002": "Create or Modify System Process: Systemd Service",
    "T1543.003": "Create or Modify System Process: Windows Service",
    "T1546.004": "Event Triggered Execution: Unix Shell Configuration Modification",
    "T1547.006": "Boot or Logon Autostart Execution: Kernel Modules and Extensions",
    "T1548.001": "Abuse Elevation Control Mechanism: Setuid and Setgid",
    "T1548.003": "Abuse Elevation Control Mechanism: Sudo and Sudo Caching",
    "T1554": "Compromise Host Software Binary",
    "T1556.003": "Modify Authentication Process: Pluggable Authentication Modules",
    "T1565.001": "Data Manipulation: Stored Data Manipulation",
    "T1574.006": "Hijack Execution Flow: Dynamic Linker Hijacking",
}


@dataclass(frozen=True)
class Sensitive:
    pattern: str
    title: str
    why: str
    techniques: tuple[str, ...]


CATALOG = (
    Sensitive("/etc/passwd", "Comptes locaux",
              "Une ligne avec l'UID 0 ajoute un second administrateur.", ("T1136.001",)),
    Sensitive("/etc/shadow", "Empreintes des mots de passe",
              "Le remplacer ou y ajouter une empreinte donne accès à un compte.", ("T1003.008", "T1136.001")),
    Sensitive("/etc/group", "Groupes locaux",
              "Ajouter un compte à sudo ou docker revient à le rendre administrateur.", ("T1136.001",)),
    Sensitive("/etc/sudoers", "Droits sudo",
              "Une règle NOPASSWD rend l'élévation de privilèges permanente.", ("T1548.003",)),
    Sensitive("/etc/sudoers.d/*", "Droits sudo",
              "Un fichier ajouté ici suffit à accorder tous les droits.", ("T1548.003",)),
    Sensitive("/etc/ssh/*", "Service SSH",
              "Autoriser root ou les mots de passe rouvre un accès à distance.", ("T1098.004",)),
    Sensitive("*/.ssh/authorized_keys*", "Clés SSH autorisées",
              "Une clé ajoutée donne un accès durable, même après un changement de mot de passe.", ("T1098.004",)),
    Sensitive("/etc/pam.d/*", "Authentification PAM",
              "Un module modifié peut accepter un mot de passe secret ou voler les autres.", ("T1556.003",)),
    Sensitive("/etc/ld.so.preload", "Préchargement de bibliothèques",
              "Absent sur un système sain. Présent, il injecte du code dans tous les programmes.",
              ("T1574.006", "T1014")),
    Sensitive("/etc/ld.so.conf*", "Chemins des bibliothèques",
              "Permet de charger une bibliothèque piégée avant la vraie.", ("T1574.006",)),
    Sensitive("/etc/crontab", "Tâches planifiées",
              "Relance un programme malveillant à intervalle régulier.", ("T1053.003",)),
    Sensitive("/etc/cron.*", "Tâches planifiées",
              "Relance un programme malveillant à intervalle régulier.", ("T1053.003",)),
    Sensitive("/var/spool/cron*", "Tâches planifiées des utilisateurs",
              "Relance un programme malveillant à intervalle régulier.", ("T1053.003",)),
    Sensitive("/etc/systemd/system*", "Services systemd",
              "Un service ajouté redémarre avec la machine.", ("T1543.002",)),
    Sensitive("/lib/systemd/system*", "Services systemd",
              "Un service ajouté redémarre avec la machine.", ("T1543.002",)),
    Sensitive("/usr/lib/systemd/system*", "Services systemd",
              "Un service ajouté redémarre avec la machine.", ("T1543.002",)),
    Sensitive("/etc/rc.local", "Script de démarrage",
              "Exécuté par root à chaque démarrage.", ("T1037.004",)),
    Sensitive("/etc/profile*", "Environnement des shells",
              "Exécuté à chaque connexion : idéal pour voler des mots de passe.", ("T1546.004",)),
    Sensitive("*/.bashrc", "Environnement du shell",
              "Exécuté à chaque terminal ouvert par l'utilisateur.", ("T1546.004",)),
    Sensitive("/etc/modules*", "Modules du noyau",
              "Un module chargé au démarrage peut masquer tout le reste.", ("T1547.006",)),
    Sensitive("/boot*", "Noyau et démarrage",
              "Le modifier permet d'agir avant toute protection.", ("T1547.006",)),
    Sensitive("/etc/hosts", "Résolution de noms locale",
              "Redirige un site ou un serveur de mises à jour vers une autre machine.", ("T1565.001",)),
    Sensitive("/etc/resolv.conf", "Serveurs DNS",
              "Un DNS malveillant redirige toute la machine.", ("T1565.001",)),
    Sensitive("/bin*", "Programmes du système",
              "Un binaire remplacé (ls, ps, sshd) ment ou ouvre une porte.", ("T1554",)),
    Sensitive("/sbin*", "Programmes du système",
              "Un binaire remplacé (ls, ps, sshd) ment ou ouvre une porte.", ("T1554",)),
    Sensitive("/usr/bin*", "Programmes du système",
              "Un binaire remplacé (ls, ps, sshd) ment ou ouvre une porte.", ("T1554",)),
    Sensitive("/usr/sbin*", "Programmes du système",
              "Un binaire remplacé (ls, ps, sshd) ment ou ouvre une porte.", ("T1554",)),
    Sensitive("/var/www/*", "Site web",
              "Un fichier déposé ici peut devenir une console à distance (web shell).", ("T1505.003",)),
    Sensitive("/var/log/auth.log", "Journal des connexions",
              "Le tronquer efface la trace d'une intrusion.", ("T1070.002",)),
    Sensitive("c:/windows/system32/drivers/etc/hosts", "Résolution de noms locale (Windows)",
              "Redirige un site ou un serveur de mises à jour vers une autre machine.", ("T1565.001",)),
    Sensitive("c:/windows/system32/config/*", "Ruches du registre et base SAM (Windows)",
              "Contient les comptes locaux et la configuration des services.", ("T1543.003",)),
)


def lookup(path: str) -> Sensitive | None:
    """Entrée du catalogue pour un chemin. `/etc/cron.d/x` correspond à `/etc/cron.*`."""
    normalized = path.replace("\\", "/")
    if normalized[1:2] == ":":
        normalized = normalized.lower()
    return next((s for s in CATALOG if fnmatchcase(normalized, s.pattern)), None)


def explain(path: str) -> dict | None:
    found = lookup(path)
    if found is None:
        return None
    return {"title": found.title, "why": found.why, "techniques": technique_list(found.techniques)}


def technique_list(ids) -> list[dict]:
    return [{"id": i, "name": TECHNIQUES[i]} for i in dict.fromkeys(ids)]
