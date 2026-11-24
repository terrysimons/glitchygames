"""Triage tool: enlarge chosen frames. uv run python zoom.py OUT.png SCALE name:frame [name:frame ...]"""

import os
import sys
from pathlib import Path

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build
import pygame

animations, palette = build.collect(None)
lookup = {name: frames for name, _, frames in animations}
out, scale = sys.argv[1], int(sys.argv[2])
picks = [item.split(':') for item in sys.argv[3:]]
surface = pygame.Surface((len(picks) * 32 * scale, 32 * scale))
surface.fill((200, 200, 208))
for column, (name, frame) in enumerate(picks):
    for y, row in enumerate(lookup[name][int(frame)]):
        for x, glyph in enumerate(row):
            if glyph == '@':
                continue
            red, green, blue, alpha = palette[glyph]
            base = surface.get_at((column * 32 * scale + x * scale, y * scale))
            color = tuple(
                round(c * alpha / 255 + b * (1 - alpha / 255))
                for c, b in zip((red, green, blue), base[:3])
            )
            pygame.draw.rect(
                surface, color, (column * 32 * scale + x * scale, y * scale, scale, scale)
            )
pygame.image.save(surface, out)
