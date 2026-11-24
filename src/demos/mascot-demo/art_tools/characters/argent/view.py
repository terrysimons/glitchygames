"""Triage viewer: view.py OUT.png SCALE name[:frames] ... renders chosen frames of argent.toml on the demo's dark blue."""

import sys
import tomllib
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
BACKGROUND = (12, 22, 52)


def main() -> None:
    data = tomllib.loads((HERE / 'argent.toml').read_text())
    colors = {
        g: (c['red'], c['green'], c['blue'], c.get('alpha', 255)) for g, c in data['colors'].items()
    }
    animations = {a['namespace']: a for a in data['animation']}
    out, scale = sys.argv[1], int(sys.argv[2])
    rows = []
    for spec in sys.argv[3:]:
        row = []
        for item in spec.split('|'):
            name, _, frame_spec = item.partition(':')
            frames = animations[name]['frame']
            indexes = [int(i) for i in frame_spec.split(',')] if frame_spec else range(len(frames))
            row += [frames[i]['pixels'].split() for i in indexes]
        rows.append(row)
    width = max(len(r) for r in rows) * 34 * scale
    sheet = Image.new('RGB', (width, len(rows) * 34 * scale), BACKGROUND)
    for ry, row in enumerate(rows):
        for fx, pixels in enumerate(row):
            for y, line in enumerate(pixels):
                for x, glyph in enumerate(line):
                    r, g, b, a = colors[glyph]
                    if glyph == '@':
                        continue
                    base = sheet.getpixel(((fx * 34 + x + 1) * scale, (ry * 34 + y + 1) * scale))
                    mix = tuple(
                        int(base[i] * (1 - a / 255) + (r, g, b)[i] * a / 255) for i in range(3)
                    )
                    for dy in range(scale):
                        for dx in range(scale):
                            sheet.putpixel(
                                ((fx * 34 + x + 1) * scale + dx, (ry * 34 + y + 1) * scale + dy),
                                mix,
                            )
    sheet.save(out)


main()
