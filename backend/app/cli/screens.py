"""Les écrans du tableau de bord. Chaque fonction rend exactement `h` lignes de `w` colonnes."""
from __future__ import annotations

from app.cli import events, labels, views
from app.cli.api import explain
from app.cli.scenarios import SCENARIOS
from app.cli.style import DARK as T
from app.cli.style import Line, Style, beside, center, clean, cut, cut_path, fit, line_width, width, wrap

INK, MUTE, BOLD = T.style("ink"), T.style("mute"), T.style("ink", bold=True)
SLAB, SLAB_MUTE = Style(T.on_slab, T.slab), Style(T.on_slab_mute, T.slab)
SLAB_BOLD, TAB = SLAB._replace(bold=True), Style(T.slab, T.paper, True)
MIN_WIDTH, MIN_HEIGHT = 64, 18

DIGITS = {
    "0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
    "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001111",
}
TABS = (("overview", "Vue d'ensemble"), ("watch", "Surveillance"), ("journal", "Journal"), ("hosts", "Machines"),
        ("learn", "Comprendre"))


def pad(lines: list[Line], w: int, h: int, fill: Style = INK) -> list[Line]:
    lines = lines[:h] + [[]] * (h - len(lines))
    return [fit(line, w, fill) for line in lines]


def inset(lines: list[Line], margin: int = 2, fill: Style = INK) -> list[Line]:
    return [[(" " * margin, fill), *line] for line in lines]


def window(total: int, selected: int, height: int) -> int:
    """Première ligne visible, pour que la sélection reste au milieu."""
    return max(0, min(selected - height // 2, total - height))


def highlight(line: Line, w: int, selected: bool, arrow: bool = True) -> Line:
    """Une ligne de liste. La sélection se voit au fond et à la flèche, sur sa première ligne."""
    back = T.soft if selected else T.bg
    line = [(text, style._replace(bg=back) if style.bg == T.bg else style) for text, style in line]
    return fit([("▸ " if selected and arrow else "  ", T.style("blue", bg=back, bold=True)), *line], w, Style(T.ink, back))


# --- Cadre ---

def header(app, w: int) -> Line:
    review = len(views.to_review(app.items))
    right = f"{clean(app.place())}  {clean(app.me['username'])} "
    line: Line = [(" HIDS  ", SLAB_BOLD)]
    current = "watch" if app.screen == "item" else app.screen
    short = w < 88 + width(right)
    for number, (name, label) in enumerate(TABS, 1):
        active = name == current
        text = f" {number} {label} " if active or not short else f" {number} "
        line.append((text, TAB if active else SLAB_MUTE))
        if name == "watch" and review:
            line.append((f" {review} ", Style(T.paper, T.paper_red, True)))
    left = w - line_width(line)
    return fit([*line, (" " * max(1, left - width(right)), SLAB), (right, SLAB_MUTE)], w, SLAB)


def footer(app, w: int) -> Line:
    if app.prompt:
        prompt = app.prompt
        if prompt.choice:
            return fit([(f" {prompt.label} ", Style(T.paper, T.paper_red, True)), ("  o oui   n non", BOLD)], w, INK)
        label = f" {prompt.label} "
        room = max(4, w - width(label) - 3)
        before = prompt.text[:prompt.cursor]
        shown = before if width(before) < room else cut_path(before, room - 1)
        after = prompt.text[prompt.cursor:] or " "
        return fit([(label, TAB), (" ", INK), (shown, BOLD), (after[0], Style(T.bg, T.ink)), (after[1:], BOLD)], w, INK)
    if app.toast:
        text, bad = app.toast
        return fit([(f" {clean(text)}", T.style("red" if bad else "good", bold=True))], w, INK)
    line: Line = []
    hints = app.hints()
    # Trop étroit : l'aide, qui dit tout, et la sortie restent visibles.
    while len(hints) > 2 and sum(width(key) + width(text) + 3 for key, text in hints) > w:
        del hints[-3]
    for key, text in hints:
        line += [(f" {key}", T.style("blue", bold=True)), (f" {text} ", MUTE)]
    return fit(line, w, INK)


def banner(app, w: int) -> list[Line]:
    if app.problem:
        return [fit([(f" ≠ {clean(app.problem)}", Style(T.paper, T.paper_red, True))], w, Style(T.paper, T.paper_red))]
    problems = views.health_problems(app.health) if app.loaded else []
    if not problems:
        return []
    amber = Style("#5c3700", "#ffd98a", True)
    return [fit([(" ! La surveillance est incomplète. " + " ".join(problems), amber)], w, amber)]


def frame(app, w: int, h: int) -> list[Line]:
    if w < MIN_WIDTH or h < MIN_HEIGHT:
        return pad([[], *wrap(f"Agrandissez la fenêtre : {MIN_WIDTH} colonnes sur {MIN_HEIGHT} lignes au moins. "
                              "q pour quitter.", max(10, w - 2), INK)], w, h)
    notice = banner(app, w)
    room = h - 2 - len(notice)
    if app.help:
        body = help_screen(w, room)
    elif not app.loaded:
        body = pad([[], [("  Lecture du serveur…", MUTE)]], w, room)
    else:
        body = SCREENS[app.screen](app, w, room)
    return [header(app, w), *notice, *body, footer(app, w)]


def help_screen(w: int, h: int) -> list[Line]:
    rows = (("1 à 5, Tab", "changer d'écran"), ("↑ ↓ PgUp PgDn", "se déplacer (ou j et k)"),
            ("Entrée", "ouvrir"), ("Échap", "revenir, ou retirer un filtre"), ("/", "filtrer par texte"),
            ("e", "seulement ce qui est à examiner, ou les alertes"), ("m", "machine suivante"),
            ("", ""),
            ("s", "contrôler l'élément maintenant"), ("v", "valider un changement, avec un motif"),
            ("p", "suspendre ou reprendre la surveillance"), ("a", "ajouter un chemin à surveiller"),
            ("x", "ne plus surveiller"), ("i", "inviter une machine (écran Machines)"), ("", ""),
            ("Ctrl L", "redessiner"), ("q", "quitter"))
    signs = [[(f"{sign}  ", T.style(labels.INTEGRITY_COLOR[kind], bold=True)), (labels.INTEGRITY[kind], INK)]
             for kind, sign in labels.SIGN.items()]
    left: list[Line] = [[("Touches", BOLD)], [], *([(f"{key:<16}", T.style("blue", bold=True)), (text, INK)] for key, text in rows)]
    right: list[Line] = [[("Signes", BOLD)], [], *signs]
    return pad([[], *inset(beside([(left, min(68, w - 30)), (right, 22)], 2, INK))], w, h)


# --- Vue d'ensemble ---

def big(number: int, style: Style) -> list[Line]:
    """Un nombre en grand : le terminal n'a qu'une taille de texte."""
    lines: list[Line] = [[] for _ in range(5)]
    for digit in str(number):
        for row in range(5):
            for pixel in DIGITS[digit][row * 3:row * 3 + 3]:
                lines[row].append(("  ", Style(style.fg, style.fg) if pixel == "1" else style))
            lines[row].append(("  ", style))
    return lines


def hero(app, w: int, h: int) -> list[Line]:
    number, text = views.headline(app.items)
    side = w >= 92
    left_width = 34 if side else w - 4
    left: list[Line] = [[(clean(app.place()), SLAB_MUTE)], *([[]] if h > 12 else [])]
    if number is not None and number < 1000 and side:
        # Sans couleur, les blocs du grand chiffre seraient invisibles.
        left += big(number, SLAB) if app.depth else [[(str(number), SLAB_BOLD)]]
        left += [[], *wrap(text, left_width, SLAB_BOLD)]
    else:
        left = wrap(f"{number} {text}" if number is not None else text, left_width, SLAB_BOLD)
    if app.items:
        left += wrap(views.coverage(app.items), left_width, SLAB_MUTE)
    else:
        left += [[], *wrap("Appuyez sur a pour ajouter un chemin, ou lancez « hids add --essentials ».", left_width, SLAB_MUTE)]
    if not side:
        body = [*left, [], *views.wall(app.items, w - 4, h - len(left) - 3, T)] if app.items else left
        return pad([[], *inset(body, 2, SLAB)], w, h, SLAB)
    room = w - left_width - 7
    seals = views.wall(app.items, room, h - 2, T) if app.items else []
    top = max(0, (h - 2 - len(left)) // 2) if len(seals) > 9 else 0
    return pad([[], *inset(beside([([[]] * top + left, left_width), (seals, room)], 3, SLAB), 2, SLAB)], w, h, SLAB)


def overview(app, w: int, h: int) -> list[Line]:
    per_row = max(1, (w - 41 + 1) // 15)
    top = 20 if h >= 34 and w >= 92 and len(app.items) > per_row else 11 if w >= 92 else 14
    if h - top < 6:
        top = max(3, h - 6)
    rest = h - top
    review = views.to_review(app.items)
    column = (w - 6) // 2 if w >= 100 else w - 4
    chosen = app.index(review)
    left: list[Line] = [[], [("  À examiner", BOLD)], []]
    if not review:
        left += [[("  Rien : chaque élément correspond à sa référence.", MUTE)]] if app.items else []
    per_item = 2
    visible = max(1, (rest - 4) // per_item)
    start = window(len(review), chosen, visible)
    for number, item in enumerate(review[start:start + visible], start):
        tag = views.state(item, T)
        age = labels.ago(item["changed_at"] or item["last_scan"])
        if app.host_width():
            age = f"{cut(clean(item['host_name']), 18)}, {age}"
        path = cut_path(views.name_of(item), column - width(tag[0]) - width(age) - 5)
        gap = column - 2 - width(tag[0]) - width(path) - width(age)
        left.append(highlight([tag, (path, BOLD), (" " * max(1, gap), INK), (age, MUTE)], column, number == chosen))
        reason = explain(app.catalog, item["path"])
        text = clean(item["last_error"]) if item["last_error"] else reason["why"] if reason else "Ce chemin n'est pas dans le catalogue."
        left.append(highlight([(cut(text, column - 3), MUTE)], column, number == chosen, arrow=False))
    if w < 100:
        return [*hero(app, w, top), *pad(inset(left), w, rest)]
    right: list[Line] = [[], [("Dernières alertes", BOLD)], []]
    right += [events.line(e, T, app.host_width()) for e in app.alerts[:rest - 4]] or [[("Aucune.", MUTE)]]
    return [*hero(app, w, top), *pad(beside([(left, column), (right, w - column - 4)], 3, INK), w, rest)]


# --- Surveillance ---

def watch(app, w: int, h: int) -> list[Line]:
    items = app.visible_items()
    chosen = app.index(items)
    side = 42 if w >= 106 else 0
    room = w - side
    title = [("  " + labels.count(len(items), "élément"), BOLD)]
    if app.only_review:
        title.append(("  à examiner", T.style("red", bold=True)))
    if app.filter:
        title.append((f"  « {clean(app.filter)} »", T.style("blue")))
    out: list[Line] = [[], title, []]
    visible = h - len(out) - 1
    start = window(len(items), chosen, visible)
    names = app.host_width()
    for number, item in enumerate(items[start:start + visible], start):
        tag = views.state(item, T)
        tail = f"{labels.FREQUENCY[item['frequency']] if item['status'] == 'active' else labels.STATUS[item['status']]:<15}  {labels.ago(item['last_scan']):>16}"
        space = room - 4 - width(tag[0]) - width(tail) - (names + 2 if names else 0) - 1
        path = cut_path(views.name_of(item), space)
        line: Line = [tag]
        if names:
            line += fit([(clean(item["host_name"]), T.style("blue"))], names, INK) + [("  ", INK)]
        line += [(path + " " * (space - width(path) + 1), BOLD if item["integrity"] in labels.TO_REVIEW else INK), (tail, MUTE)]
        out.append(highlight(line, room, number == chosen))
    if not items:
        out.append([("  Rien ne correspond." if app.items else "  Aucun élément surveillé : a pour en ajouter un.", MUTE)])
    if not side:
        return pad(out, w, h)
    return pad(beside([(out, room), (preview(app, items[chosen], side - 4) if items else [], side - 4)], 2, INK), w, h)


def preview(app, item: dict, w: int) -> list[Line]:
    ink = T.style(labels.INTEGRITY_COLOR.get(item["integrity"], "ink"))
    out: list[Line] = [[], []]
    out += [center([(row, ink)], w, INK) for row in views.prints.draw(views.shown_hash(item), 11)]
    out += [[], *([center(line, w, INK) for line in views.hash_lines(
        views.shown_hash(item), item["reference_hash"], 17, INK, T.style("red", bold=True))]), []]
    out += wrap(views.name_of(item), w, BOLD)
    out.append([(f"Référence v{item['reference_version']}", MUTE)])
    reason = explain(app.catalog, item["path"])
    if reason:
        out += [[], *wrap(reason["why"], w, INK)]
    return out


def item_screen(app, w: int, h: int) -> list[Line]:
    item, detail, room = app.opened, app.detail, min(w - 4, 130)
    active = item["status"] == "active"
    facts = [f"sur {clean(item['host_name'])}", f"contrôle {labels.FREQUENCY[item['frequency']]}",
             f"relevé {labels.ago(item['last_scan'])}"]
    if item["kind"] == "folder":
        facts.insert(0, labels.count(item["entry_count"], "entrée"))
    if not active:
        facts.append(f"surveillance {labels.STATUS[item['status']]}")
    kind = item["integrity"]
    tag = Style(T.paper_red if kind in ("changed", "missing") else T.slab, T.paper, True)
    head = [[], [("  ", SLAB), (cut_path(views.name_of(item), w - 4), SLAB_BOLD)],
            [("  ", SLAB), (f" {labels.SIGN.get(kind, '?')} {labels.INTEGRITY.get(kind, kind)} ", tag),
             ("  " + ", ".join(facts), SLAB_MUTE)], []]
    body: list[Line] = [[]]
    if item["last_error"]:
        body += [*wrap(f"Ce contrôle échoue : {clean(item['last_error'])}", room, T.style("red", bold=True)), []]
    if detail is None:
        body.append([("Lecture…", MUTE)])
    else:
        diff, history = detail["changes"], detail["history"]
        body += views.compare(item, history["references"], room, T) + [[]]
        body += views.changes(diff, item, room, T) + [[]]
        if diff["changes_total"] and app.me["is_admin"]:
            body += [[("Ce changement est-il légitime ?", BOLD)],
                     *wrap("Savez-vous qui l'a fait, et quand ? Était-il prévu ? Le contenu est-il celui attendu ? "
                           "Si oui, v le valide avec un motif. Sinon, rétablissez le fichier et enquêtez.", room, INK), []]
        if diff["sensitive"]:
            body += views.why(diff["sensitive"], room, T) + [[]]
        if history["references"]:
            body += views.references(history["references"], room, T) + [[]]
        body += [[("Ce qui s'est passé", BOLD)], *(events.line(e, T) for e in history["events"])]
    space = h - len(head)
    app.scroll = max(0, min(app.scroll, len(body) - space))
    shown = pad(inset(body[app.scroll:]), w, space)
    left = len(body) - space - app.scroll
    if left > 0:
        shown[-1] = fit([(f"  ↓ {labels.count(left + 1, 'ligne')}", T.style("blue"))], w, INK)
    return pad(head, w, len(head), SLAB) + shown


# --- Journal, machines, apprentissage ---

def journal(app, w: int, h: int) -> list[Line]:
    rows = app.journal
    chosen = app.index(rows)
    title = [("  " + labels.count(app.journal_total, "événement"), BOLD)]
    if app.only_alerts:
        title.append(("  alertes", T.style("red", bold=True)))
    if app.filter:
        title.append((f"  « {clean(app.filter)} »", T.style("blue")))
    out: list[Line] = [[], title, []]
    below = max(8, min(16, h * 2 // 5)) if h >= 24 else 0
    visible = h - len(out) - below
    start = window(len(rows), chosen, visible)
    out += [highlight(events.line(e, T, app.host_width()), w, number == chosen)
            for number, e in enumerate(rows[start:start + visible], start)]
    if not rows:
        out.append([("  Aucun événement ne correspond.", MUTE)])
    out = pad(out, w, h - below)
    if below:
        soft = Style(T.ink, T.soft)
        info = events.details(rows[chosen], T._replace(bg=T.soft), w - 4) if rows else []
        out += pad([[], *inset(info, 2, soft)], w, below, soft)
    return out


def hosts(app, w: int, h: int) -> list[Line]:
    chosen = app.index(app.hosts)
    out: list[Line] = [[], [("  " + labels.count(len(app.hosts), "machine"), BOLD)], []]
    visible = max(1, (h - 4) // 3)
    start = window(len(app.hosts), chosen, visible)
    for number, host in enumerate(app.hosts[start:start + visible], start):
        counts = host["counts"]
        review = sum(counts[k] for k in labels.TO_REVIEW)
        color = T.style(labels.HOST_COLOR.get(host["status"], "mute"), bold=True)
        marks = [name for shown, name in (
            (host["local"], "ce serveur"), (host["realtime"], "temps réel"), (host["id"] == app.host_id, "affichée seule"),
            (host["outdated"], "agent à mettre à jour"), (host["pending"], f"{host['pending']} relevés en attente"),
            (host["gaps"], f"{host['gaps']} relevés perdus")) if shown]
        out.append(highlight([(f"● {labels.HOST_STATUS.get(host['status'], '?'):<12}", color), (clean(host["name"]), BOLD),
                              (f"  {clean(host['os'] or '')}", MUTE), (f"  {', '.join(marks)}", T.style("blue"))], w, number == chosen))
        out.append(highlight([(" " * 14, INK), (f"{review} à examiner", T.style("red", bold=True) if review else INK),
                              (f"   {labels.count(counts['files'], 'fichier')}, {labels.count(counts['folders'], 'dossier')}"
                               f"   {labels.count(host['alerts_24h'], 'alerte')} en 24 h   vue {labels.ago(host['last_seen'])}", MUTE)],
                             w, number == chosen, arrow=False))
        out.append([])
    if len(app.hosts) == 1:
        out += inset(wrap("Un agent sur une autre machine lui envoie ses relevés : une intrusion y est vue même si "
                          "l'intrus devient root." + (" i pour en inviter une." if app.me["is_admin"] else ""), min(w - 4, 90), MUTE))
    return pad(out, w, h)


def learn(app, w: int, h: int) -> list[Line]:
    chosen = app.index(SCENARIOS)
    scenario = SCENARIOS[chosen]
    side = 42 if w >= 100 else 0
    menu: list[Line] = [[], [("  Mettez-vous à la place de l'attaquant", BOLD)], []]
    for number, entry in enumerate(SCENARIOS):
        menu += [highlight([(entry.title, BOLD)], side or w, number == chosen),
                 highlight([(entry.path, MUTE)], side or w, number == chosen, arrow=False), []]
    menu += inset(wrap("Simulation : rien n'est modifié sur la machine.", (side or w) - 4, MUTE))
    if not side and not app.attack:
        return pad(menu, w, h)
    room = min(w - side - 4, 84)
    text = views.scenario(scenario, app.attack is not None, room, T, app.reveal())
    if app.attack is None:
        text += [[], [("Entrée", T.style("blue", bold=True)), (" pour lancer l'attaque", INK)]]
    text = [[], [(scenario.title, BOLD)], [], *text]
    space = h
    app.scroll = max(0, min(app.scroll, len(text) - space))
    text = text[app.scroll:]
    return pad(beside([(menu, side), (text, w - side - 3)], 3, INK) if side else inset(text), w, h)


SCREENS = {"overview": overview, "watch": watch, "item": item_screen, "journal": journal, "hosts": hosts, "learn": learn}
