"""Zoom on frames of the built sheet.

    uv run python zoom.py OUT.png SCALE ANIMATION:FRAME[+ANIMATION:FRAME ...] ...

FRAME -1 means every frame of the animation (a '+' joins specs into one row). Reads ferro.toml next to it.
"""

import os
import sys
import tomllib
from pathlib import Path

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
import pygame

HERE = Path(__file__).resolve().parent
document = tomllib.loads((HERE / 'ferro.toml').read_text())
palette = {
    glyph: (entry['red'], entry['green'], entry['blue'], entry.get('alpha', 255))
    for glyph, entry in document['colors'].items()
}
animations = {
    animation['namespace']: [frame['pixels'].strip().split('\n') for frame in animation['frame']]
    for animation in document['animation']
}
output, scale = sys.argv[1], int(sys.argv[2])
rows = []
for spec in sys.argv[3:]:
    row = []
    for part in spec.split('+'):
        name, _, index = part.partition(':')
        frames = animations[name]
        row += frames if int(index) < 0 else [frames[int(index)]]
    rows.append(row)
pygame.init()
gap = 4
width = max(len(row) for row in rows) * (32 * scale + gap)
surface = pygame.Surface((width, len(rows) * (32 * scale + gap)))
surface.fill((70, 74, 84))
for row_index, frames in enumerate(rows):
    for column, frame in enumerate(frames):
        left, top = column * (32 * scale + gap), row_index * (32 * scale + gap)
        for y, line in enumerate(frame):
            for x, glyph in enumerate(line):
                red, green, blue, alpha = palette[glyph]
                if (red, green, blue) == (255, 0, 255):
                    continue
                background = surface.get_at((left + x * scale, top + y * scale))[:3]
                color = tuple(
                    round((c * alpha + b * (255 - alpha)) / 255)
                    for c, b in zip((red, green, blue), background)
                )
                surface.fill(color, (left + x * scale, top + y * scale, scale, scale))
pygame.image.save(surface, output)
