"""Traduction d'un événement `hids.event/1` pour les SIEM.

- `json` : l'événement tel quel ;
- `ecs`  : Elastic Common Schema (Elastic, OpenSearch) ;
- `cef`  : Common Event Format (Microsoft Sentinel, ArcSight, Graylog) ;
- `leef` : Log Event Extended Format (IBM QRadar).

Les noms de fichiers sont choisis par l'attaquant : chaque format doit empêcher
qu'un nom se fasse passer pour un autre champ ou pour un second événement.
"""
import ipaddress
import json
import ntpath
import posixpath
from datetime import datetime
from typing import Callable

from app.events.schema import ALERT_LEVEL, SEVERITIES, printable
from app.integrity.fingerprint import ROOT

ECS_VERSION = "9.0.0"
VENDOR, PRODUCT = "HIDS-Web", "HIDS"
# Gravité sur 10, commune à CEF et LEEF.
SCORE = {"info": 1, "low": 3, "medium": 5, "high": 8, "critical": 10}

# (event.category, event.type) par action, avec un repli par catégorie.
_ECS_KINDS = {
    ("file", None): ("file", ["info"]),
    ("folder", None): ("file", ["info"]),
    ("ip", None): ("network", ["info"]),
    ("engine", None): ("host", ["info"]),
    ("auth", None): ("authentication", ["info"]),
    ("audit", None): ("configuration", ["info"]),
    ("file", "created"): ("file", ["creation"]),
    ("file", "deleted"): ("file", ["deletion"]),
    ("file", "modified"): ("file", ["change"]),
    ("file", "restored"): ("file", ["change"]),
    ("file", "rewritten"): ("file", ["change"]),
    ("file", "baseline_accepted"): ("configuration", ["change"]),
    ("ip", "connected"): ("network", ["connection", "start"]),
    ("ip", "disconnected"): ("network", ["connection", "end"]),
    ("engine", "started"): ("host", ["start"]),
    ("engine", "started_after_gap"): ("host", ["start"]),
    ("engine", "stopped"): ("host", ["end"]),
    ("engine", "export_changed"): ("configuration", ["change"]),
    ("engine", "agent_enrolled"): ("configuration", ["creation"]),
    ("engine", "agent_started"): ("host", ["start"]),
    ("engine", "agent_stopped"): ("host", ["end"]),
    ("audit", "agent_revoked"): ("configuration", ["deletion"]),
    ("audit", "agent_renamed"): ("configuration", ["change"]),
    ("audit", "monitoring_added"): ("configuration", ["creation"]),
    ("audit", "monitoring_removed"): ("configuration", ["deletion"]),
    ("audit", "status_changed"): ("configuration", ["change"]),
    ("audit", "frequency_changed"): ("configuration", ["change"]),
    ("audit", "user_created"): ("iam", ["user", "creation"]),
    ("audit", "user_updated"): ("iam", ["user", "change"]),
    ("audit", "user_deleted"): ("iam", ["user", "deletion"]),
    ("audit", "password_changed"): ("iam", ["user", "change"]),
    ("audit", "tampering_detected"): ("intrusion_detection", ["info"]),
}
_FAILURES = {"scan_failed", "login_failed", "login_blocked", "export_failed", "export_refused", "export_lost", "agent_refused"}


def is_ip(value) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _digest(event: dict, name: str) -> str | None:
    return (event.get(name) or {}).get("hash")


def _file_name(path: str) -> str:
    return (ntpath if path[1:2] == ":" else posixpath).basename(path)


def _current(event: dict) -> dict:
    """État actuel de la cible elle-même, quand l'événement le donne."""
    return next((c.get("after") or {} for c in event.get("changes", []) if c["path"] == ROOT), {})


def _threat(techniques: list[dict]) -> dict:
    """T1098.004 est une sous-technique de T1098 : ECS les range séparément."""
    parents, children = {}, {}
    for technique in techniques:
        parent, _, child = technique["id"].partition(".")
        name, _, sub_name = technique["name"].partition(": ")
        parents[parent] = name
        if child:
            children[technique["id"]] = sub_name or name
    out = {"framework": "MITRE ATT&CK", "technique": {"id": list(parents), "name": list(parents.values())}}
    if children:
        out["technique"]["subtechnique"] = {"id": list(children), "name": list(children.values())}
    return out


def to_ecs(event: dict) -> dict:
    category, action, severity = event["category"], event["action"], event["severity"]
    lookup = "file" if category == "folder" else category
    ecs_category, ecs_type = _ECS_KINDS.get((lookup, action)) or _ECS_KINDS.get(
        (lookup, None), ("host", ["info"]))
    level = SEVERITIES.index(severity)
    out = {
        "@timestamp": event["time"],
        "ecs": {"version": ECS_VERSION},
        "message": event["message"],
        "event": {
            "id": event["id"], "sequence": event["seq"], "kind": "alert" if level >= ALERT_LEVEL else "event",
            "category": [ecs_category], "type": ecs_type, "action": action, "severity": level,
            "module": "hids", "dataset": "hids.events", "provider": event["agent"]["name"],
        },
        "log": {"level": severity},
        "host": {"id": event["host"]["id"], "name": event["host"]["name"], "hostname": event["host"]["name"]},
        "agent": {"type": "hids", "name": event["agent"]["name"], "version": event["agent"]["version"]},
        # Ce qui n'a pas d'équivalent ECS, dont le sceau qui permet de comparer avec le journal.
        "hids": {k: event[k] for k in ("schema", "seq", "observed_at", "collector", "category", "target", "original", "reference", "observed",
                                       "changes", "changes_total", "actor", "details", "chain") if event.get(k)},
    }
    if collector := event.get("collector"):
        out["observer"] = {"type": "hids", "vendor": VENDOR, "name": collector["name"], "hostname": collector["name"]}
    if action in _FAILURES:
        out["event"]["outcome"] = "failure"

    related = {"hash": set(), "ip": set(), "user": set()}
    target, actor = event.get("target") or {}, event.get("actor") or {}
    if path := target.get("path"):
        out["file"] = {"path": path, "type": "dir" if target["kind"] == "folder" else "file"}
        if name := _file_name(path):
            out["file"]["name"] = name
        if target["kind"] == "file":
            current = _current(event)
            out["file"].update({k: current[k] for k in ("size", "mode") if k in current})
            out["file"].update({k: str(current[k]) for k in ("uid", "gid") if k in current})
            if digest := _digest(event, "observed"):
                out["file"]["hash"] = {"sha256": digest}
            related["hash"] |= {_digest(event, n) for n in ("original", "reference", "observed")}
    for change in event.get("changes", []):
        related["hash"] |= {(change.get(side) or {}).get("content") for side in ("before", "after")}
    if ip := target.get("ip"):
        out["destination"] = {"ip": ip, "address": ip}
        related["ip"].add(ip)
    if actor.get("type") != "system" and actor.get("name"):
        out["user"] = {"name": actor["name"]}
        related["user"].add(actor["name"])
    if ip := actor.get("ip"):
        # Un champ de type `ip` mal rempli ferait refuser tout l'événement.
        out["source"] = {"address": ip, **({"ip": ip} if is_ip(ip) else {})}
        related["ip"].add(ip if is_ip(ip) else None)
    if ecs_category == "iam" and (name := (event.get("details") or {}).get("username")):
        out.setdefault("user", {})["target"] = {"name": name}
        related["user"].add(name)
    if event.get("techniques"):
        out["threat"] = _threat(event["techniques"])
    if related := {k: sorted(v - {None}) for k, v in related.items() if v - {None}}:
        out["related"] = related
    return out


def epoch_ms(event: dict) -> int:
    return round(datetime.fromisoformat(event["time"].replace("Z", "+00:00")).timestamp() * 1000)


def _changed_paths(event: dict, limit: int = 1000) -> str | None:
    if (event.get("target") or {}).get("kind") != "folder":
        return None
    signs = {"added": "+", "removed": "-", "modified": "~", "moved": ">"}
    return ", ".join(signs[c["change"]] + c["path"] for c in event.get("changes", []))[:limit] or None


def _techniques(event: dict) -> str | None:
    return ",".join(t["id"] for t in event.get("techniques", [])) or None


def _name(event: dict) -> str:
    return f"{event['category']} {event['action']}".replace("_", " ")


def _one_line(value) -> str:
    """Les événements sont déjà nettoyés ; une archive relue depuis le disque, non."""
    return str(printable(str(value), 4000))


def to_cef(event: dict) -> str:
    def header(value) -> str:
        return _one_line(value).replace("\\", "\\\\").replace("|", "\\|")

    def extension(value) -> str:
        return _one_line(value).replace("\\", "\\\\").replace("=", "\\=")

    target, actor, details = event.get("target") or {}, event.get("actor") or {}, event.get("details") or {}
    is_file = target.get("kind") == "file"
    ip = actor.get("ip")
    fields = {
        "rt": epoch_ms(event), "dvchost": event["host"]["name"], "deviceExternalId": event["host"]["id"],
        "externalId": event["id"], "cat": event["category"], "act": event["action"], "msg": event["message"][:1023],
        "filePath": target.get("path"),
        "fname": _file_name(target["path"]) if target.get("path") else None,
        "fileType": target.get("kind") if target.get("path") else None,
        "fileHash": _digest(event, "observed") if is_file else None,
        "oldFileHash": _digest(event, "reference") if is_file else None,
        "dst": target.get("ip"),
        "suser": actor.get("name") if actor.get("type") != "system" else None,
        "src": ip if ip and is_ip(ip) else None,
    }
    labelled = (
        ("cn1", "sequence", event["seq"]),
        ("cn2", "changesTotal", event.get("changes_total") or None),
        ("cs1", "originalHash", _digest(event, "original")),
        ("cs2", "referenceHash", _digest(event, "reference")),
        ("cs3", "mitreTechniques", _techniques(event)),
        ("cs4", "changedPaths", _changed_paths(event)),
        ("cs5", "reason", details.get("reason") or details.get("error")),
        ("cs6", "chainMac", (event.get("chain") or {}).get("mac")),
    )
    for key, label, value in labelled:
        if value is not None:
            fields[key], fields[f"{key}Label"] = value, label
    head = "|".join(map(header, (VENDOR, PRODUCT, event["agent"]["version"],
                                 f"{event['category']}:{event['action']}", _name(event), SCORE[event["severity"]])))
    return f"CEF:0|{head}|" + " ".join(f"{k}={extension(v)}" for k, v in fields.items() if v is not None)


def to_leef(event: dict) -> str:
    def header(value) -> str:
        return _one_line(value).replace("|", "/")

    target, actor = event.get("target") or {}, event.get("actor") or {}
    ip = actor.get("ip")
    fields = {
        "devTime": epoch_ms(event), "cat": event["category"], "sev": SCORE[event["severity"]],
        "usrName": actor.get("name") if actor.get("type") != "system" else None,
        "src": ip if ip and is_ip(ip) else None, "dst": target.get("ip"), "resource": event["host"]["name"],
        "hostId": event["host"]["id"], "eventUuid": event["id"], "sequence": event["seq"],
        "filePath": target.get("path"), "targetKind": target.get("kind"),
        "originalHash": _digest(event, "original"), "referenceHash": _digest(event, "reference"),
        "observedHash": _digest(event, "observed"), "changesTotal": event.get("changes_total") or None,
        "changedPaths": _changed_paths(event), "mitreTechniques": _techniques(event),
        "chainMac": (event.get("chain") or {}).get("mac"), "msg": event["message"],
    }
    # LEEF n'a pas d'échappement : la tabulation sépare, et `_one_line` n'en laisse passer aucune.
    head = "|".join(map(header, (VENDOR, PRODUCT, event["agent"]["version"],
                                 f"{event['category']}_{event['action']}")))
    return f"LEEF:1.0|{head}|" + "\t".join(f"{k}={_one_line(v)}" for k, v in fields.items() if v is not None)


def to_document(event: dict, fmt: str) -> dict:
    return to_ecs(event) if fmt == "ecs" else event


def to_text(event: dict, fmt: str) -> str:
    if fmt == "cef":
        return to_cef(event)
    if fmt == "leef":
        return to_leef(event)
    # ASCII : certains récepteurs syslog abîment l'UTF-8.
    return json.dumps(to_document(event, fmt), separators=(",", ":"))


def fit(event: dict, render: Callable[[dict], bytes], limit: int) -> bytes:
    """Allège l'événement plutôt que de laisser le récepteur le couper au milieu.

    `changes_total` garde le vrai nombre, et le détail complet reste dans le journal.
    """
    data = render(event)
    while len(data) > limit and event.get("changes"):
        event = {**event, "changes": event["changes"][:len(event["changes"]) // 2]}
        data = render(event)
    if len(data) > limit:
        event = {**event, "details": {"truncated": True}}
        data = render(event)
    if len(data) > limit:
        data = render(printable(event, 120))
    return data
