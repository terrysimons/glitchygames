"""Zoom on frames over the demo's dark blue background.

uv run python zoom.py OUT.png SCALE ANIMATION:FRAME ...   (FRAME -1 = every frame)
"""

import os
import sys
from pathlib import Path

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
sys.path.insert(0, str(Path(__file__).parent))
import build
import owl
import pygame

BACKGROUND = (38, 54, 80)
output, scale = sys.argv[1], int(sys.argv[2])
animations, palette = build.collect(None)
by_name = {name: frames for name, _, frames in animations}
cells = []
for spec in sys.argv[3:]:
    name, frame_index = spec.rsplit(':', 1)
    frames = by_name[name]
    cells += frames if int(frame_index) < 0 else [frames[int(frame_index)]]
pygame.init()
surface = pygame.Surface((len(cells) * (32 * scale + 4), 32 * scale))
surface.fill(BACKGROUND)
for index, rows in enumerate(cells):
    for y, row in enumerate(rows):
        for x, glyph in enumerate(row):
            if glyph == owl.KEY:
                continue
            red, green, blue, alpha = palette[glyph]
            blend = alpha / 255
            color = tuple(
                int(c * blend + b * (1 - blend)) for c, b in zip((red, green, blue), BACKGROUND)
            )
            pygame.draw.rect(
                surface, color, (index * (32 * scale + 4) + x * scale, y * scale, scale, scale)
            )
pygame.image.save(surface, output)
