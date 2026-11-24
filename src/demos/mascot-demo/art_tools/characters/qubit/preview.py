"""Triage tool: render chosen animations from a built TOML to an enlarged PNG on a dark blue background.

uv run python preview.py qubit.toml OUT.png idle_s fly_e ...   (scale 8, frames side by side)
"""

import sys
import tomllib
from pathlib import Path

from PIL import Image


def main():
    source, out, *names = sys.argv[1:]
    data = tomllib.loads(Path(source).read_text())
    colors = {
        glyph: (c['red'], c['green'], c['blue'], c.get('alpha', 255))
        for glyph, c in data['colors'].items()
    }
    scale = 8
    animations = [a for a in data['animation'] if not names or a['namespace'] in names]
    width = max(len(a['frame']) for a in animations) * 33 * scale
    sheet = Image.new('RGBA', (width, len(animations) * 33 * scale), (18, 26, 64, 255))
    for row, animation in enumerate(animations):
        for column, frame in enumerate(animation['frame']):
            tile = Image.new('RGBA', (32, 32), (0, 0, 0, 0))
            for y, line in enumerate(frame['pixels'].strip('\n').split('\n')):
                for x, glyph in enumerate(line):
                    if glyph != '@':
                        tile.putpixel((x, y), colors[glyph])
            tile = tile.resize((32 * scale, 32 * scale), Image.NEAREST)
            sheet.alpha_composite(tile, (column * 33 * scale, row * 33 * scale))
    sheet.save(out)


if __name__ == '__main__':
    main()
