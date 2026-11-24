"""List frames where a non-soft pixel (anything but halo, shadow and outline) touches the canvas edge."""

import build
import owl

animations, _ = build.collect(None)
bad = {}
for name, _, frames in animations:
    for index, rows in enumerate(frames):
        for y, row in enumerate(rows):
            for x, glyph in enumerate(row):
                if (
                    glyph != owl.KEY
                    and glyph not in owl.SOFT_GLYPHS
                    and glyph != 'o'
                    and (x in (0, 31) or y == 0)
                ):
                    bad.setdefault(name, []).append((index, x, y, glyph))
for name, hits in bad.items():
    print(name, sorted({(i, x, y) for i, x, y, g in hits})[:8])
print('animations with edge contact:', len(bad))
