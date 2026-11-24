"""Triage tool: render chosen animations large on a light and dark panel.

    uv run python zoom.py OUT.png SCALE name [name ...]   (names are prefixes, e.g. fly_e)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import pygame  # noqa: E402

out, scale, prefixes = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
animations, palette = build.collect(None)
chosen = [a for a in animations if any(a[0] == p or a[0].startswith(p) for p in prefixes)]
width = max(len(a[2]) for a in chosen)
sheet = pygame.Surface((width * 34 * scale, len(chosen) * 34 * scale))
sheet.fill((60, 62, 80))
for row, (name, _, frames) in enumerate(chosen):
    for col, rows in enumerate(frames):
        surf = pygame.Surface((32, 32), pygame.SRCALPHA)
        for y, line in enumerate(rows):
            for x, glyph in enumerate(line):
                if glyph != '@':
                    surf.set_at((x, y), palette[glyph])
        surf = pygame.transform.scale(surf, (32 * scale, 32 * scale))
        sheet.blit(surf, (col * 34 * scale, row * 34 * scale))
pygame.image.save(sheet, out)
print([a[0] for a in chosen])
