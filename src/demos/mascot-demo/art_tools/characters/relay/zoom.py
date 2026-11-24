"""Zoom on frames of relay.toml: uv run python zoom.py OUT.png SCALE ANIMATION:FRAME ... (frame -1 = all)."""

import os
import sys
import tomllib
from pathlib import Path

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
import pygame

data = tomllib.loads((Path(__file__).parent / 'relay.toml').read_text())
colors = {
    g: (c['red'], c['green'], c['blue'], c.get('alpha', 255)) for g, c in data['colors'].items()
}
animations = {
    a['namespace']: [f['pixels'].strip().split('\n') for f in a['frame']] for a in data['animation']
}
output, scale = sys.argv[1], int(sys.argv[2])
cells = []
for spec in sys.argv[3:]:
    name, index = spec.split(':')
    frames = animations[name]
    cells += frames if int(index) < 0 else [frames[int(index)]]
pygame.init()
background = (70, 70, 84)
surface = pygame.Surface((len(cells) * (32 * scale + 4), 32 * scale))
surface.fill(background)
for cell_index, rows in enumerate(cells):
    for y, row in enumerate(rows):
        for x, glyph in enumerate(row):
            if glyph == '@':
                continue
            red, green, blue, alpha = colors[glyph]
            blend = alpha / 255
            color = tuple(
                int(c * blend + b * (1 - blend)) for c, b in zip((red, green, blue), background)
            )
            pygame.draw.rect(
                surface, color, (cell_index * (32 * scale + 4) + x * scale, y * scale, scale, scale)
            )
pygame.image.save(surface, output)
