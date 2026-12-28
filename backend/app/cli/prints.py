"""Une empreinte SHA-256 dessinée comme une empreinte digitale, en braille.

Même tracé que l'interface web (hids-web/src/components/Print.jsx) : les 32
octets placent les coupures des huit crêtes. Deux hash égaux donnent le même
dessin, sur les deux écrans.
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Optional

DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
STEPS = 720


def size(rows: int) -> int:
    """Largeur en colonnes d'une empreinte haute de `rows` lignes."""
    return math.ceil(rows * 4 * 100 / 120 / 2)


@lru_cache(maxsize=2048)
def draw(digest: Optional[str], rows: int) -> tuple:
    """Lignes de braille. Sans empreinte (fichier absent) : un contour en pointillé."""
    columns, scale = size(rows), rows * 4 / 120
    grid = [[0] * columns for _ in range(rows)]

    def ridge(cy: float, rx: float, ry: float, visible) -> None:
        points = [(50 + rx * math.cos(a), cy + ry * math.sin(a))
                  for a in (2 * math.pi * i / STEPS for i in range(STEPS + 1))]
        lengths = [0.0]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
        for (x, y), length in zip(points, lengths):
            if visible(100 * length / lengths[-1]):
                col, row = int(x * scale), int(y * scale)
                if 0 <= row < rows * 4 and 0 <= col < columns * 2:
                    grid[row // 4][col // 2] |= DOTS[row % 4][col % 2]

    if digest:
        # Trop petit pour huit crêtes : une sur deux, sinon le dessin est une tache.
        for i in range(8) if 40 / 7 * scale >= 1.9 else (1, 3, 5, 7):
            byte = [int(digest[j * 2:j * 2 + 2] or "0", 16) / 255 for j in range(i * 4, i * 4 + 4)]
            t = i / 7
            long, gap, short, offset = 10 + byte[0] * 38, 6 + byte[1] * 8, 10 + byte[2] * 25, byte[3] * 100

            def visible(at, long=long, gap=gap, short=short, offset=offset):
                at = (at + offset) % 100
                return at < long or long + gap <= at < long + gap + short

            ridge(68 - 8 * t, 4 + 40 * t, 7 + 48 * t, visible)
    else:
        ridge(60, 43, 54, lambda at: at % 5 < 2.5)
    return tuple("".join(chr(0x2800 + cell) if cell else " " for cell in row) for row in grid)
