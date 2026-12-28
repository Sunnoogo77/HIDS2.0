"""Blocs dessinés à l'identique par les commandes et par le tableau de bord."""
from __future__ import annotations

from app.cli import labels, prints
from app.cli.api import explain
from app.cli.style import Line, Style, Theme, beside, center, clean, cut, cut_path, fit, width, wrap


def name_of(item: dict) -> str:
    return clean(item.get("path") or item.get("ip") or "?")


def basename(item: dict) -> str:
    name = name_of(item)
    return next((part for part in reversed(name.replace("\\", "/").split("/")) if part), name)


def shown_hash(item: dict) -> str | None:
    return None if item["integrity"] == "missing" else item["current_hash"] or item["reference_hash"]


def state(item: dict, theme: Theme, **extra) -> tuple:
    kind = item["integrity"]
    return (f"{labels.SIGN.get(kind, '?')} {labels.INTEGRITY.get(kind, clean(kind)):<11}",
            theme.style(labels.INTEGRITY_COLOR.get(kind, "ink"), bold=kind in labels.TO_REVIEW, **extra))


def to_review(items: list) -> list:
    return [i for i in items if i["integrity"] in labels.TO_REVIEW]


def headline(items: list) -> tuple[int | None, str]:
    """Nombre à mettre en avant, et la phrase qui le suit."""
    if not items:
        return None, "Aucun fichier n'est encore surveillé"
    review = to_review(items)
    altered = sum(i["integrity"] != "error" for i in review)
    if altered:
        return altered, "empreinte ne correspond plus" if altered == 1 else "empreintes ne correspondent plus"
    if review:
        return len(review), "élément n'est plus vérifié" if len(review) == 1 else "éléments ne sont plus vérifiés"
    if all(i["integrity"] == "pending" for i in items):
        return len(items), "première prise d'empreintes en cours"
    return len(items), "empreinte, elle correspond" if len(items) == 1 else "empreintes, toutes correspondent"


def coverage(items: list) -> str:
    active = sum(i["status"] == "active" for i in items)
    last = max((i["last_scan"] or "" for i in items), default="")
    return f"{labels.count(active, 'élément contrôlé', 'éléments contrôlés')} sur {len(items)}, dernier passage {labels.ago(last)}."


def health_problems(health: dict) -> list[str]:
    """Un voyant vert ne doit pas mentir : ce qui empêche de surveiller."""
    out = []
    if not health.get("scheduler_running"):
        out.append("Le moteur est arrêté.")
    if health.get("overdue"):
        out.append(f"{labels.count(len(health['overdue']), 'analyse')} en retard.")
    if health.get("failing"):
        out.append(f"{labels.count(len(health['failing']), 'élément illisible', 'éléments illisibles')}.")
    if not health.get("ok") and not out:
        out.append("Le moteur ne donne plus signe de vie.")
    if health.get("agents_offline"):
        out.append("Agent injoignable : " + ", ".join(map(clean, health["agents_offline"])) + ".")
    if health.get("export_failing"):
        out.append("Export en panne : " + ", ".join(map(clean, health["export_failing"])) + ".")
    return out


def seal(item: dict, theme: Theme, on_slab: bool = True) -> list[Line]:
    """Une empreinte et son nom, 14 colonnes sur 8 lignes. Papier blanc et encre rouge si elle est altérée."""
    kind = item["integrity"]
    if kind in ("changed", "missing"):
        ink = Style(theme.paper_red, theme.paper, True)
    elif kind == "error":
        ink = Style("#5c3700", "#ffd98a", True)
    elif on_slab:
        ink = Style(theme.on_slab_mute, theme.slab)
    else:
        ink = theme.style("blue")
    name = cut(basename(item), 12)
    # Le signe double la couleur, pour qui ne la voit pas.
    rows = [[(row, ink)] for row in prints.draw(shown_hash(item), 6)]
    return [center(line, 14, ink) for line in [*rows, [(name, ink)], [(labels.SIGN.get(kind, "?"), ink)]]]


def wall(items: list, room: int, height: int, theme: Theme, on_slab: bool = True) -> list[Line]:
    """Autant d'empreintes que la place le permet, les altérées d'abord."""
    fill = Style(theme.on_slab_mute, theme.slab) if on_slab else theme.style("mute")
    per_row, rows = max(1, (room + 1) // 15), max(1, (height + 1) // 9)
    fitting = per_row * rows
    shown = items[:fitting]
    out: list[Line] = []
    for start in range(0, len(shown), per_row):
        if start:
            out.append(fit([], room, fill))
        row = beside([(seal(i, theme, on_slab), 14) for i in shown[start:start + per_row]], 1, fill)
        out += [fit(line, room, fill) for line in row]
    if len(items) > fitting:
        out.append(fit([(f"et {labels.count(len(items) - fitting, 'autre')}", fill)], room, fill))
    return out


def hash_lines(digest: str | None, against: str | None, room: int, style: Style, changed: Style) -> list[Line]:
    """Le hash entier, par groupes de huit. Ceux qui diffèrent de `against` ressortent."""
    if not digest:
        return []
    groups = [digest[i:i + 8] for i in range(0, len(digest), 8)]
    others = [against[i:i + 8] for i in range(0, len(against), 8)] if against else groups
    per_line = next(n for n in (4, 2, 1) if n * 9 - 1 <= room or n == 1)
    out = []
    for start in range(0, len(groups), per_line):
        line: Line = []
        for index in range(start, min(start + per_line, len(groups))):
            same = index < len(others) and groups[index] == others[index]
            line += [(" ", style)] * bool(line) + [(clean(groups[index]), style if same else changed)]
        out.append(line)
    return out


def compare(item: dict, references: list, room: int, theme: Theme) -> list[Line]:
    """Première empreinte, référence, état observé : le cœur de l'outil en une image."""
    if not references:
        return wrap("La première empreinte sera relevée au prochain passage.", room, theme.style("mute"))
    first, current = references[0], references[-1]
    observed = shown_hash(item) if item["integrity"] != "error" else item["current_hash"]
    # Le hash d'un fichier ne couvre que son contenu ; la signature inclut droits et propriétaire.
    drift = first["signature"] != current["signature"]
    differs = item["integrity"] in ("changed", "missing")
    if item["integrity"] == "missing":
        note = "Cet élément n'existe plus."
    elif item["integrity"] == "error":
        note = "Dernière lecture réussie."
    elif differs and observed == item["reference_hash"]:
        note = "Même contenu, autres propriétés."
    else:
        note = f"Relevé {labels.ago(item['last_scan'])}."
    column = max(10, (room - 14) // 3)
    rows = 13 if column >= 28 else 11 if column >= 21 else 6
    validated = ("Aucun changement validé." if current["version"] == 1
                 else f"Validée par {clean(current['created_by'])}, {labels.ago(current['created_at'])}.")
    slab, mute = Style(theme.on_slab, theme.slab), theme.style("mute")
    reference, ink = theme.style("blue", bg=theme.soft), theme.style("ink", bg=theme.soft)
    red = theme.style("red", bg=theme.red_soft)
    altered = theme.style("ink", bg=theme.red_soft) if differs else ink
    columns = (
        ("Première empreinte", f"Le {labels.when(first['created_at'])}.\nJamais effacée.", item["original_hash"], None,
         slab, slab, Style(theme.on_slab_mute, theme.slab)),
        (f"Référence v{current['version']}", validated, item["reference_hash"], item["original_hash"],
         reference, ink, theme.style("mute", bg=theme.soft)),
        ("État observé", note, observed, item["reference_hash"], red if differs else reference, altered,
         theme.style("mute", bg=altered.bg)),
    )
    blocks = []
    for title, text, digest, against, print_style, text_style, note_style in columns:
        lines: list[Line] = [[], *([(row, print_style)] for row in prints.draw(digest, rows)), []]
        lines.append([(title, text_style._replace(bold=True))])
        lines += [line for part in text.split("\n") for line in wrap(part, column - 2, note_style)]
        blocks.append((lines, hash_lines(digest, against, column - 2, text_style,
                                         print_style._replace(bold=True)), text_style))
    top, bottom = max(len(b[0]) for b in blocks), max(len(b[1]) for b in blocks)
    panels = []
    for lines, digest, style in blocks:
        lines = lines + [[]] * (top - len(lines) + 1) + digest + [[]] * (bottom - len(digest) + 1)
        panels.append([center(line, column, style) for line in lines])
    out = []
    for index in range(len(panels[0])):
        line: Line = []
        for number, panel in enumerate(panels):
            if number:
                different = drift if number == 1 else differs
                sign = ("≠" if different else "=") if index == rows // 2 + 1 else " "
                line.append((f"   {sign}   ", theme.style("red" if different and number == 2 else "mute", bold=True)))
            line += panel[index]
        out.append(fit(line, room, mute))
    return out


def changes(diff: dict, item: dict, room: int, theme: Theme, limit: int = 50) -> list[Line]:
    ink, mute, red = theme.style("ink"), theme.style("mute"), theme.style("red", bold=True)
    if diff.get("failed"):
        return wrap(clean(diff["failed"]), room, red)
    total = diff["changes_total"]
    title = (labels.count(total, "changement depuis la référence", "changements depuis la référence") if total
             else "Aucun changement depuis la référence")
    out: list[Line] = [[(title, theme.style("ink", bold=True))]]
    for change in diff["changes"][:limit]:
        path = name_of(item) if change["path"] == "." else clean(change["path"])
        color = "blue" if change["change"] == "moved" else "red"
        out.append([(f"{labels.CHANGE.get(change['change'], '?'):<9} ", theme.style(color, bold=True)),
                    (cut_path(path, room - 10), ink)])
        before, after = change.get("before") or {}, change.get("after") or {}
        if change["change"] == "moved" and before.get("path"):
            out.append([(" " * 10 + "auparavant ", mute), (cut_path(clean(before["path"]), room - 21), ink)])
        for field in change.get("fields") or []:
            old, new = labels.field_value(field, before.get(field)), labels.field_value(field, after.get(field))
            out.append([(f"{'':10}{labels.FIELD.get(field, clean(field)):<19}", mute), (old, ink), ("  →  ", mute),
                        (new, red)])
        warning = labels.mode_warning(before.get("mode"), after.get("mode"))
        if warning:
            out += [[(" " * 10, mute), *line] for line in wrap(warning, room - 10, red)]
    if total > min(limit, len(diff["changes"])):
        out.append([(f"{'':10}et {labels.count(total - min(limit, len(diff['changes'])), 'autre')}", mute)])
    return out


def why(sensitive: dict | None, room: int, theme: Theme) -> list[Line]:
    """L'intérêt du fichier pour un attaquant."""
    if not sensitive:
        return []
    out: list[Line] = [[(f"Pourquoi le surveiller : {clean(sensitive['title']).lower()}", theme.style("ink", bold=True))]]
    out += wrap(clean(sensitive["why"]), room, theme.style("ink"))
    for technique in sensitive["techniques"]:
        out.append([(f"MITRE ATT&CK {clean(technique['id'])}  ", theme.style("blue")),
                    (clean(technique["name"]), theme.style("mute"))])
    return out


def references(rows: list, room: int, theme: Theme) -> list[Line]:
    """Toutes les références, la première toujours en dernière ligne."""
    ink, mute, blue = theme.style("ink"), theme.style("mute"), theme.style("blue", bold=True)
    out: list[Line] = [[("Toutes les références", theme.style("ink", bold=True))]]
    for row in reversed(rows):
        origin = (f"Validée par {clean(row['created_by'])} : « {clean(row['reason'])} »" if row["origin"] == "accepted"
                  else f"Empreinte {labels.ORIGIN.get(row['origin'], clean(row['origin']))}")
        first = "  première, jamais effacée" if row["version"] == 1 else ""
        out.append([(f"v{row['version']:<3} ", blue), (f"{row['hash'][:16]}  ", ink),
                    (labels.when(row["created_at"]), mute), (first, theme.style("blue"))])
        out += [[(" " * 5, mute), *line] for line in wrap(origin, room - 5, mute)]
    return out


def review_list(items: list, catalog: list, room: int, theme: Theme, limit: int) -> list[Line]:
    out: list[Line] = []
    several = len({i["host_id"] for i in items}) > 1
    for item in to_review(items)[:limit]:
        reason = explain(catalog, item["path"])
        text = clean(item["last_error"]) if item["last_error"] else reason["why"] if reason else ""
        tag = state(item, theme)
        where = f"  {clean(item['host_name'])}" if several else ""
        out.append([tag, (cut_path(name_of(item), room - width(tag[0]) - width(where) - 18), theme.style("ink", bold=True)),
                    (where, theme.style("blue")),
                    (f"  {labels.ago(item['changed_at'] or item['last_scan'])}", theme.style("mute"))])
        if text:
            out += [[(" " * width(tag[0]), theme.style("mute")), *line]
                    for line in wrap(text, room - width(tag[0]), theme.style("mute"))[:2]]
    return out


def scenario(chosen, attacked: bool, room: int, theme: Theme, reveal: float = 1.0) -> list[Line]:
    """Un fichier avant et après l'attaque, avec ses vraies empreintes. `reveal` anime le relevé."""
    ink, mute, red = theme.style("ink"), theme.style("mute"), theme.style("red", bold=True)
    mode = chosen.new_mode if attacked and chosen.new_mode else chosen.mode
    out: list[Line] = [[(f"{chosen.path}  ", theme.style("blue", bold=True)),
                        (mode if chosen.before or attacked else "absent", red if attacked and chosen.new_mode else mute)]]
    rows = chosen.diff() if attacked else [(" ", line) for line in chosen.before or ("(le fichier n'existe pas)",)]
    for sign, text in rows:
        style = {"-": theme.style("mute", strike=True), "+": theme.style("red", bold=True, bg=theme.red_soft)}.get(sign, ink)
        line: Line = [(f" {sign} ", style._replace(strike=False)), (text, style)]
        out.append(fit(line, room, style._replace(strike=False)) if sign == "+" else line)
    out.append([])
    old, new = chosen.digest(False), chosen.digest(attacked)
    differs = attacked and (old != new or bool(chosen.new_mode))
    done = int(round(reveal * 11))
    blocks = []
    for title, digest, style, visible in (("Référence", old, theme.style("blue"), 11),
                                          ("Observé", new, theme.style("red" if differs else "blue"), done)):
        lines = [[(row if i < visible else " " * len(row), style)] for i, row in enumerate(prints.draw(digest, 11))]
        lines.append([(title, theme.style("ink", bold=True))])
        lines += hash_lines(digest if visible == 11 else None, old, 17, ink, red) or [[("aucune" if visible == 11 else "relevé…", mute)]]
        blocks.append(([center(line, 22, mute) for line in lines], 22))
    sign = "≠" if differs else "="
    middle = [[]] * 5 + [[(sign if done == 11 else " ", red if differs else mute)]]
    out += beside([blocks[0], (middle, 1), blocks[1]], 3, mute)
    if chosen.new_mode and attacked and done == 11:
        out += [[], *wrap("Mêmes empreintes : le contenu est intact. Ce sont les droits qui ont changé.", room, red)]
        out += wrap(labels.mode_warning(chosen.mode, chosen.new_mode) or "", room, red)
    if attacked and done == 11:
        level = labels.SEVERITY[chosen.severity].lower()
        for title, text in (("Ce que cherche l'attaquant", chosen.goal), ("Ce qu'il faut vérifier", chosen.check)):
            out += [[], [(title, theme.style("ink", bold=True))], *wrap(text, room, ink)]
        out += [[], [(f"Gravité {level}", theme.style(labels.SEVERITY_COLOR[chosen.severity], bold=True)),
                     (f"   MITRE ATT&CK {chosen.technique[0]}  {chosen.technique[1]}", mute)]]
    return out
