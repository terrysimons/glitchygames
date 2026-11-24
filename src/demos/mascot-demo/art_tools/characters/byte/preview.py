"""Zoomed preview of chosen frames: uv run python preview.py OUT.png scale name:frame ..."""

import sys
import tomllib
from pathlib import Path

import pygame

HERE = Path(__file__).resolve().parent
data = tomllib.loads((HERE / 'byte.toml').read_text())
colors = {
    g: (c['red'], c['green'], c['blue'], c.get('alpha', 255)) for g, c in data['colors'].items()
}
out, scale, picks = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
animations = {a['namespace']: a['frame'] for a in data['animation']}
tiles = []
for pick in picks:
    name, _, frame = pick.partition(':')
    tiles.append(animations[name][int(frame or 0)]['pixels'].split())
surface = pygame.Surface((len(tiles) * 33 * scale, 33 * scale))
surface.fill((200, 200, 205))
for index, rows in enumerate(tiles):
    for y, row in enumerate(rows):
        for x, glyph in enumerate(row):
            if glyph == '@':
                continue
            r, g, b, a = colors[glyph]
            back = surface.get_at((index * 33 * scale + x * scale, y * scale))
            mix = tuple(int((c * a + bc * (255 - a)) / 255) for c, bc in zip((r, g, b), back[:3]))
            pygame.draw.rect(
                surface, mix, (index * 33 * scale + x * scale, y * scale, scale, scale)
            )
pygame.image.save(surface, out)
