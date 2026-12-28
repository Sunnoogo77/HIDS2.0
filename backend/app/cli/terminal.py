"""Le terminal en plein écran : touches, affichage, et remise en état quoi qu'il arrive."""
from __future__ import annotations

import codecs
import os
import select
import shutil
import signal
import sys
import termios
import tty

from app.cli.style import Line, color_depth, encode

KEYS = {
    "[A": "up", "[B": "down", "[C": "right", "[D": "left", "OA": "up", "OB": "down", "OC": "right", "OD": "left",
    "[5~": "pageup", "[6~": "pagedown", "[H": "home", "[F": "end", "[1~": "home", "[4~": "end", "OH": "home",
    "OF": "end", "[7~": "home", "[8~": "end", "[3~": "delete", "[Z": "backtab",
}
CONTROL = {"\r": "enter", "\n": "enter", "\t": "tab", "\x7f": "backspace", "\x08": "backspace", "\x03": "quit",
           "\x04": "quit", "\x0c": "redraw", "\x15": "clear"}
# Écran secondaire, curseur caché, pas de retour à la ligne automatique.
ENTER, LEAVE = "\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[2J", "\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l"


def split_keys(text: str) -> tuple[list[str], str]:
    """Touches reconnues, et début de séquence à compléter par la prochaine lecture."""
    keys, index = [], 0
    while index < len(text):
        char = text[index]
        if char != "\x1b":
            keys.append(CONTROL.get(char, char))
            index += 1
            continue
        if index + 1 == len(text):
            return keys, "\x1b"
        if text[index + 1] not in "[O":
            keys.append("escape")
            index += 1
            continue
        end = index + 2
        while end < len(text) and not "@" <= text[end] <= "~":
            end += 1
        if end >= len(text):
            return keys, text[index:]
        name = KEYS.get(text[index + 1:end + 1])
        if name:
            keys.append(name)
        index = end + 1  # une séquence inconnue est ignorée, pas tapée
    return keys, ""


class Terminal:
    def __init__(self):
        self.input, self.output = sys.stdin.fileno(), sys.stdout
        self.depth = color_depth()
        self.read_end, self.write_end = os.pipe()
        os.set_blocking(self.write_end, False)
        os.set_blocking(self.read_end, False)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.partial, self.shown, self.saved = "", [], None

    def __enter__(self):
        self.saved = termios.tcgetattr(self.input)
        self.handlers = {number: signal.getsignal(number)
                         for number in (signal.SIGWINCH, signal.SIGTERM, signal.SIGHUP)}
        signal.signal(signal.SIGWINCH, lambda *_: self.wake())
        for number in (signal.SIGTERM, signal.SIGHUP):
            # Une exception : le terminal est rendu en état avant de quitter.
            signal.signal(number, lambda received, _: sys.exit(128 + received))
        self.resume()
        return self

    def __exit__(self, *_):
        self.suspend()
        for number, handler in self.handlers.items():
            signal.signal(number, handler)

    def resume(self) -> None:
        tty.setraw(self.input, termios.TCSAFLUSH)
        self.output.write(ENTER)
        self.output.flush()
        self.shown = []

    def suspend(self) -> None:
        """Rend un terminal normal, le temps d'une question ou pour quitter."""
        try:
            self.output.write(LEAVE)
            self.output.flush()
        except OSError:
            pass  # fenêtre fermée
        try:
            termios.tcsetattr(self.input, termios.TCSAFLUSH, self.saved)
        except termios.error:
            pass

    def wake(self) -> None:
        """Interrompt `keys`. Peut être appelé d'un autre fil."""
        try:
            os.write(self.write_end, b".")
        except BlockingIOError:
            pass  # déjà réveillé

    def size(self) -> tuple[int, int]:
        columns, lines = shutil.get_terminal_size()
        return columns, lines

    def clear(self) -> None:
        self.output.write("\x1b[2J")
        self.shown = []

    def keys(self, timeout: float) -> list[str]:
        """Touches tapées. Rend la main au plus tard après `timeout`, ou dès `wake`."""
        # Échap seule est aussi le début des flèches : on laisse la suite arriver.
        ready, _, _ = select.select([self.input, self.read_end], [], [], 0.05 if self.partial else timeout)
        if self.read_end in ready:
            try:
                os.read(self.read_end, 4096)
            except BlockingIOError:
                pass
        if self.input not in ready:
            if self.partial and not ready:
                self.partial = ""
                return ["escape"]
            return []
        data = os.read(self.input, 4096)
        if not data:
            return ["quit"]  # terminal disparu
        found, self.partial = split_keys(self.partial + self.decoder.decode(data))
        return found

    def draw(self, lines: list[Line]) -> None:
        """N'écrit que les lignes qui ont changé : rien ne clignote, même par SSH."""
        rows = [encode(line, self.depth) for line in lines]
        if len(rows) != len(self.shown):
            self.shown = [None] * len(rows)
        changed = [f"\x1b[{number};1H{row}"
                   for number, (row, old) in enumerate(zip(rows, self.shown), 1) if row != old]
        if changed:
            # ?2026 : le terminal affiche l'image d'un coup s'il sait le faire.
            self.output.write("\x1b[?2026h" + "".join(changed) + "\x1b[?2026l")
            self.output.flush()
        self.shown = rows
