"""Report frames whose solid pixels (not soft glow/shadow) touch the left, right or top edge."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import owl  # noqa: E402

animations, _ = build.collect(None)
for name, _, frames in animations:
    for index, rows in enumerate(frames):
        edges = set()
        for y, row in enumerate(rows):
            for x, glyph in enumerate(row):
                if glyph != '@' and glyph not in owl.SOFT_GLYPHS:
                    if x in (0, 31):
                        edges.add('side')
                    if y == 0:
                        edges.add('top')
        if edges:
            print(name, index, sorted(edges))
