"""Texte coloré : des lignes faites de morceaux `(texte, style)`.

Tout ce qui vient du serveur passe par `clean` : un nom de fichier choisi par un
attaquant peut contenir des séquences qui pilotent le terminal.
"""
from __future__ import annotations

import os
import re
import sys
import unicodedata
from functools import lru_cache
from typing import NamedTuple, Optional


class Style(NamedTuple):
    fg: Optional[str] = None
    bg: Optional[str] = None
    bold: bool = False
    strike: bool = False


Span = tuple  # (str, Style)
Line = list  # de Span
PLAIN = Style()


class Theme(NamedTuple):
    """Bleu de tampon pour ce qui fait foi, rouge pour ce qui est altéré."""

    bg: Optional[str]
    ink: Optional[str]
    mute: str
    line: str
    soft: Optional[str]
    blue: str
    red: str
    red_soft: Optional[str]
    orange: str
    amber: str
    good: str
    slab: str = "#1c2cb8"
    on_slab: str = "#ffffff"
    on_slab_mute: str = "#c3cbff"
    paper: str = "#ffffff"
    paper_red: str = "#c8102e"

    def style(self, name: str, **extra) -> Style:
        return Style(getattr(self, name), extra.pop("bg", self.bg), **extra)


# Le tableau de bord peint son propre fond.
DARK = Theme(bg="#0d0f16", ink="#eceef6", mute="#a0a5b8", line="#2c3040", soft="#181b26", blue="#9aa7ff",
             red="#ff7285", red_soft="#35151c", orange="#ff9d5c", amber="#ffc45c", good="#6fd39b")
# Les commandes écrivent sur le fond de l'utilisateur, clair ou sombre : teintes lisibles sur les deux.
INLINE = Theme(bg=None, ink=None, mute="#7a7f92", line="#7a7f92", soft=None, blue="#5b70ff", red="#e5384f",
               red_soft=None, orange="#d0611a", amber="#b87a00", good="#23935a")


def clean(value) -> str:
    """Rend visibles les caractères de contrôle, au lieu de les laisser agir."""
    text = str(value)
    if text.isascii() and text.isprintable():
        return text
    return "".join(c if c.isprintable() and not unicodedata.combining(c) and unicodedata.category(c) != "Mn"
                   else ascii(c)[1:-1] for c in unicodedata.normalize("NFC", text))


@lru_cache(maxsize=4096)
def _cell(char: str) -> int:
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


def width(text: str) -> int:
    return len(text) if text.isascii() else sum(map(_cell, text))


def line_width(line: Line) -> int:
    return sum(width(text) for text, _ in line)


def _head(text: str, room: int) -> str:
    used = 0
    for index, char in enumerate(text):
        used += _cell(char)
        if used > room:
            return text[:index]
    return text


def cut(text: str, room: int) -> str:
    """Coupe la fin."""
    return text if width(text) <= room else _head(text, room - 1) + "…" if room > 0 else ""


def cut_path(text: str, room: int) -> str:
    """Coupe le début : dans un chemin, c'est la fin qui compte."""
    return text if width(text) <= room else "…" + _head(text[::-1], room - 1)[::-1] if room > 0 else ""


def fit(line: Line, room: int, fill: Style = PLAIN) -> Line:
    """Ramène la ligne à exactement `room` colonnes."""
    out, left = [], room
    for index, (text, style) in enumerate(line):
        size = width(text)
        if size > left or (size == left and any(t for t, _ in line[index + 1:])):
            text = cut(text + " ", left) if size == left else cut(text, left)
            size = width(text)
            out.append((text, style))
            left -= size
            break
        out.append((text, style))
        left -= size
    if left > 0:
        out.append((" " * left, fill))
    return out


def wrap(text: str, room: int, style: Style = PLAIN) -> list[Line]:
    """Passe à la ligne entre les mots, et dans un mot trop long."""
    lines, current = [], ""
    # « : », « ? » ou un guillemet fermant ne commencent pas une ligne.
    text = re.sub(r" (?=[:;?!»](?: |$))|(?<=«) ", "\xa0", text)
    for word in filter(None, text.split(" ")):
        while width(word) > room > 0:
            space = room - width(current) - 1 if current else room
            if space < 8 and current:
                lines.append(current)
                current = ""
                continue
            part = _head(word, max(space, 1)) or word[0]
            lines.append(f"{current} {part}" if current else part)
            current, word = "", word[len(part):]
        if not word:
            continue
        if current and width(current) + 1 + width(word) > room:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current or not lines:
        lines.append(current)
    return [[(line.replace("\xa0", " "), style)] for line in lines]


def beside(blocks: list[tuple[list[Line], int]], gap: int = 2, fill: Style = PLAIN) -> list[Line]:
    """Place des blocs `(lignes, largeur)` côte à côte."""
    out = []
    for row in range(max((len(lines) for lines, _ in blocks), default=0)):
        line: Line = []
        for index, (lines, room) in enumerate(blocks):
            if index:
                line.append((" " * gap, fill))
            line += fit(lines[row] if row < len(lines) else [], room, fill)
        out.append(line)
    return out


def center(line: Line, room: int, fill: Style = PLAIN) -> Line:
    return fit([(" " * max(0, (room - line_width(line)) // 2), fill), *line], room, fill)


# --- Encodage ---

BASIC = ((0, 0, 0), (205, 49, 49), (13, 188, 121), (229, 229, 16), (36, 70, 200), (188, 63, 188), (17, 168, 205),
         (229, 229, 229), (102, 102, 102), (241, 76, 76), (35, 209, 139), (245, 245, 67), (59, 100, 234),
         (214, 112, 214), (41, 184, 219), (255, 255, 255))


def _rgb(color: str) -> tuple:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _nearest(color: str, palette) -> int:
    wanted = _rgb(color)
    return min(range(len(palette)), key=lambda i: sum((a - b) ** 2 for a, b in zip(wanted, palette[i])))


_STEPS = (0, 95, 135, 175, 215, 255)
_CUBE = [(r, g, b) for r in _STEPS for g in _STEPS for b in _STEPS] + [(8 + 10 * i,) * 3 for i in range(24)]


@lru_cache(maxsize=1024)
def _codes(style: Style, depth: int) -> str:
    codes = [code for on, code in ((style.bold, "1"), (style.strike, "9")) if on]
    for color, base in ((style.fg, 38), (style.bg, 48)):
        if not color or not depth:
            continue
        if depth == 24:
            codes.append(f"{base};2;" + ";".join(map(str, _rgb(color))))
        elif depth == 8:
            codes.append(f"{base};5;{16 + _nearest(color, _CUBE)}")
        else:
            index = _nearest(color, BASIC)
            codes.append(str(base - 8 + index if index < 8 else base + 52 + index - 8))
    return ";".join(codes)


def encode(line: Line, depth: int) -> str:
    out = []
    for text, style in line:
        codes = _codes(style, depth) if depth >= 0 else ""
        out.append(f"\x1b[{codes}m{text}\x1b[0m" if codes and text else text)
    return "".join(out)


def color_depth(stream=None) -> int:
    """24, 8 ou 4 bits ; 0 : gras seul (NO_COLOR) ; -1 : texte nu, pour un fichier ou un tube."""
    env, stream = os.environ, stream or sys.stdout
    if not stream.isatty() or env.get("TERM") == "dumb":
        return -1
    if env.get("NO_COLOR"):
        return 0
    if env.get("COLORTERM", "").lower() in ("truecolor", "24bit") or env.get("WT_SESSION"):
        return 24
    return 8 if "256" in env.get("TERM", "") or env.get("TERM_PROGRAM") else 4
