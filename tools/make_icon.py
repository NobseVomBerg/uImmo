# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Draws docs/icon.png, the icon of the Unraid template, from the shapes of the favicon.

The favicon (uimmo/web/static/favicon.svg) is the source: a rounded square with a house on a
32-unit grid. Pillow cannot read SVG, so the two shapes are repeated here; tests/test_container.py
checks that they still match the favicon. Run it again after changing the favicon:

    python tools/make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / 'docs' / 'icon.png'

GRID = 32                                # the favicon's viewBox
SIZE = 256                               # edge of the icon in pixels
OVERSAMPLING = 4                         # drawn larger and scaled down for smooth edges
BACKGROUND = '#0066cc'
CORNER_RADIUS = 6
HOUSE = ((16, 6), (5, 15), (8, 15), (8, 26), (14, 26), (14, 19), (18, 19), (18, 26), (24, 26), (24, 15), (27, 15))


def draw() -> Image.Image:
    edge = SIZE * OVERSAMPLING
    unit = edge / GRID
    image = Image.new('RGBA', (edge, edge), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, edge - 1, edge - 1), radius=CORNER_RADIUS * unit, fill=BACKGROUND)
    pen.polygon([(x * unit, y * unit) for x, y in HOUSE], fill='#ffffff')
    return image.resize((SIZE, SIZE), Image.LANCZOS)


if __name__ == '__main__':
    draw().save(TARGET, optimize=True)
    print(f'{TARGET.relative_to(ROOT)} geschrieben ({SIZE} x {SIZE})')
