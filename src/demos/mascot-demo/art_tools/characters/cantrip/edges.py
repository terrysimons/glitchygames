"""Triage tool: list animations whose opaque pixels (shadow excluded) touch the canvas edge, with the topmost and bottommost rows.  uv run --with numpy --with pydantic python edges.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import build

palette, animations = build.collect()
for name, interval, frames in animations:
    touching = []
    for index, rows in enumerate(frames):
        edge = [
            (y, x)
            for y, row in enumerate(rows)
            for x, glyph in enumerate(row)
            if glyph not in '@s' and (y in (0, 31) or x in (0, 31))
        ]
        if edge:
            touching.append((index, edge[0]))
    if touching:
        print(name, touching)
