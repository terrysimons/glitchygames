"""Zoom on frames: uv run python zoom.py OUT.png SCALE MODULE:ANIMATION:FRAME ... (frame -1 = all frames)."""

import importlib
import os
import sys
from pathlib import Path

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
sys.path.insert(0, str(Path(__file__).parent))
import parts
import pygame

output, scale = sys.argv[1], int(sys.argv[2])
cells = []
cache = {}
for spec in sys.argv[3:]:
    module_name, animation_name, frame_index = spec.split(':')
    if module_name not in cache:
        module = importlib.import_module(module_name)
        entry = getattr(module, 'idle_animations', None) or module.animations
        cache[module_name] = {name: frames for name, _, frames in entry()}
        for glyph, color in getattr(module, 'PALETTE_EXTENSION', {}).items():
            pass
    frames = cache[module_name][animation_name]
    chosen = frames if int(frame_index) < 0 else [frames[int(frame_index)]]
    cells += chosen
pygame.init()
surface = pygame.Surface((len(cells) * 32 * scale + 4 * len(cells), 32 * scale))
surface.fill((60, 60, 70))
for index, rows in enumerate(cells):
    for y, row in enumerate(rows):
        for x, glyph in enumerate(row):
            if glyph == parts.KEY:
                continue
            red, green, blue, alpha = parts.PALETTE[glyph]
            blend = alpha / 255
            background = (60, 60, 70)
            color = tuple(
                int(c * blend + b * (1 - blend)) for c, b in zip((red, green, blue), background)
            )
            pygame.draw.rect(
                surface, color, (index * (32 * scale + 4) + x * scale, y * scale, scale, scale)
            )
pygame.image.save(surface, output)
