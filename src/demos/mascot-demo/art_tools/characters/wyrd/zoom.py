"""Zoomed contact sheet of chosen animations over the demo's dark blue.

uv run python zoom.py FILE.toml OUT.png SCALE NAME[:FRAMES] ...   e.g. idle_s:0,2 fly_e
"""

import sys
import tomllib
from pathlib import Path

from PIL import Image

BACKGROUND = (38, 54, 80)


def main() -> None:
    toml_path, out_path, scale = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    data = tomllib.loads(toml_path.read_text())
    colors = {
        glyph: (v['red'], v['green'], v['blue'], v.get('alpha', 255))
        for glyph, v in data['colors'].items()
    }
    animations = {a['namespace']: a for a in data['animation']}
    rows = []
    for spec in sys.argv[4:]:
        name, _, picks = spec.partition(':')
        frames = animations[name]['frame']
        indexes = [int(i) for i in picks.split(',')] if picks else range(len(frames))
        rows.append([frames[i]['pixels'].split() for i in indexes])
    width = max(len(row) for row in rows)
    sheet = Image.new('RGB', (width * 34 * scale, len(rows) * 34 * scale), BACKGROUND)
    for row_index, row in enumerate(rows):
        for column, pixels in enumerate(row):
            for y, line in enumerate(pixels):
                for x, glyph in enumerate(line):
                    if glyph == '@':
                        continue
                    r, g, b, a = colors[glyph]
                    br, bg, bb = BACKGROUND
                    color = tuple(
                        round((c * a + back * (255 - a)) / 255)
                        for c, back in zip((r, g, b), (br, bg, bb))
                    )
                    for dy in range(scale):
                        for dx in range(scale):
                            sheet.putpixel(
                                (
                                    (column * 34 + 1 + x) * scale + dx,
                                    (row_index * 34 + 1 + y) * scale + dy,
                                ),
                                color,
                            )
    sheet.save(out_path)


if __name__ == '__main__':
    main()
