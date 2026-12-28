"""Un événement `hids.event/1` en une ligne, ou en détail."""
from __future__ import annotations

from app.cli import labels
from app.cli.style import Line, Theme, clean, fit, wrap


def fields(event: dict) -> list[str]:
    """Propriétés modifiées, sans doublon, avec leur nom français."""
    names = dict.fromkeys(f for change in event.get("changes") or [] for f in change.get("fields") or [])
    return [labels.FIELD.get(f, f) for f in names]


def summary(event: dict) -> tuple[str, str]:
    """(ce qui s'est passé, précision). Le texte du serveur sert pour le reste du vocabulaire."""
    target = event.get("target") or {}
    name, action = target.get("path") or target.get("ip"), labels.ACTION.get(event["action"])
    if event["category"] not in ("file", "folder", "ip") or not name or not action:
        return clean(event["message"]), ""
    if event["action"] == "baseline_accepted":
        note = f"par {event['actor'].get('name') or '?'}"
    elif event["action"] == "scan_failed":
        return clean(event["message"]), ""
    elif event["category"] == "folder" and event.get("changes_total"):
        note = labels.count(event["changes_total"], "changement")
    elif event["action"] in ("created", "deleted"):
        note = ""  # tout a changé : la liste des propriétés n'apprend rien
    else:
        note = ", ".join(fields(event)).lower()
    return f"{action} : {clean(name)}", clean(note)


def severity(event: dict, theme: Theme) -> tuple:
    level = event["severity"]
    return (f"{labels.SEVERITY.get(level, level):<9}",
            theme.style(labels.SEVERITY_COLOR.get(level, "ink"), bold=level in ("critical", "high")))


def line(event: dict, theme: Theme, host_width: int = 0) -> Line:
    """`host_width` : largeur de la colonne des machines, 0 pour ne pas l'afficher."""
    text, note = summary(event)
    alert = event["severity"] in labels.ALERTS
    out = [(f"{labels.short(event['time']):<12} ", theme.style("mute")), severity(event, theme),
           (" ", theme.style("ink"))]
    if host_width:
        out += [*fit([(clean(event["host"]["name"]), theme.style("blue"))], host_width, theme.style("ink")),
                ("  ", theme.style("ink"))]
    out.append((text, theme.style("ink", bold=alert)))
    if note:
        out.append((f"  {note}", theme.style("mute")))
    return out


def details(event: dict, theme: Theme, room: int) -> list[Line]:
    ink, mute, blue = theme.style("ink"), theme.style("mute"), theme.style("blue")
    out = wrap(clean(event["message"]), room, theme.style("ink", bold=True))

    def row(name: str, value, style=ink) -> None:
        if value:
            for index, part in enumerate(wrap(clean(value), max(10, room - 14), style)):
                out.append([(f"{name if not index else '':<14}", mute), *part])

    actor = event.get("actor") or {}
    who = actor.get("name") or {"system": "le HIDS", "anonymous": "inconnu"}.get(actor.get("type"), "")
    row("Numéro", f"{event['seq']}, le {labels.when(event['time'])}")
    if event.get("observed_at"):
        row("Relevé", labels.when(event["observed_at"]))
    row("Machine", event["host"]["name"])
    row("Auteur", who + (f", depuis {actor['ip']}" if actor.get("ip") else ""))
    for name, key in (("Origine", "original"), ("Référence", "reference"), ("Observé", "observed")):
        digest = event.get(key) or {}
        if digest.get("hash"):
            version = f"v{digest['version']}  " if digest.get("version") else ""
            row(name, version + digest["hash"], blue if key != "observed" else theme.style(
                "ink" if event["severity"] == "info" else "red"))
    for change in (event.get("changes") or [])[:8]:
        names = ", ".join(labels.FIELD.get(f, f) for f in change.get("fields") or []).lower()
        where = "" if change["path"] == "." else f" {change['path']}"
        row(labels.CHANGE.get(change["change"], change["change"]), (where + (f" ({names})" if names else "")).strip() or "élément")
    if event.get("changes_total", 0) > 8:
        row("", f"et {event['changes_total'] - 8} de plus")
    for technique in event.get("techniques") or []:
        row("ATT&CK", f"{technique['id']}  {technique['name']}")
    return out
