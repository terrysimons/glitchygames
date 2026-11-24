"""Triage tool: count frames whose solid pixels touch the canvas edge (halo and shadow ignored)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build
import owl

animations, _ = build.collect(None)
for name, _, frames in animations:
    for index, rows in enumerate(frames):
        for y, row in enumerate(rows):
            for x, glyph in enumerate(row):
                if glyph not in owl.SOFT_GLYPHS and glyph != '@' and (x in (0, 31) or y in (0, 31)):
                    print(name, index, 'edge pixel', x, y, glyph)
                    break
            else:
                continue
            break
