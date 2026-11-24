"""Render chosen frames of the built animations large, for visual review.

uv run python zoom.py OUT.png ANIM[:FRAME,FRAME] [ANIM ...]
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # ruff: ignore[module-import-not-at-top-of-file]
import pygame  # ruff: ignore[module-import-not-at-top-of-file]

SCALE = 10


def main() -> None:
    out = sys.argv[1]
    animations, palette = build.collect(None)
    by_name = {name: frames for name, _, frames in animations}
    tiles = []
    for spec in sys.argv[2:]:
        name, _, picks = spec.partition(':')
        indexes = [int(p) for p in picks.split(',')] if picks else [0]
        tiles += [by_name[name][i] for i in indexes]
    surface = pygame.Surface((len(tiles) * 32 * SCALE, 32 * SCALE))
    surface.fill((60, 64, 80))
    for tile_index, rows in enumerate(tiles):
        for y, row in enumerate(rows):
            for x, glyph in enumerate(row):
                if glyph == '@':
                    continue
                red, green, blue, alpha = palette[glyph]
                shade = tuple(
                    int(c * alpha / 255 + b * (1 - alpha / 255))
                    for c, b in zip((red, green, blue), (60, 64, 80))
                )
                surface.fill(shade, ((tile_index * 32 + x) * SCALE, y * SCALE, SCALE, SCALE))
    pygame.image.save(surface, out)


main()
