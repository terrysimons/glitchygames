"""Border scan: report frames whose non-transparent, non-shadow pixels touch the canvas edge.

    uv run python edgecheck.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402

animations, _ = build.collect(None)
problems = 0
for name, _, frames in animations:
    for index, rows in enumerate(frames):
        for y, row in enumerate(rows):
            for x, glyph in enumerate(row):
                if glyph not in '@zZ' and (x in (0, 31) or y == 0):
                    print(f'{name} frame {index}: pixel at ({x}, {y}) is {glyph!r}')
                    problems += 1
print(f'{problems} edge pixels')
