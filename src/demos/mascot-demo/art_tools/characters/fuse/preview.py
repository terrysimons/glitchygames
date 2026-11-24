"""Zoomed contact sheet of chosen frames, for visual triage.

    uv run python preview.py OUT.png ANIMATION[:FRAME[,FRAME...]] ... [--scale N]

Example: uv run python preview.py out.png idle_s:0 fly_e:0,2,4 --scale 8
Each animation is one row. Frames are composited over a mid-gray checker so glass reads.
"""

import argparse
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build  # ruff: ignore[module-import-not-at-top-of-file]
import owl  # ruff: ignore[module-import-not-at-top-of-file]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    parser.add_argument('selection', nargs='+')
    parser.add_argument('--scale', type=int, default=8)
    parser.add_argument('--flat', action='store_true', help='put every chosen frame in one row')
    parser.add_argument('--background', default='54,58,72')
    arguments = parser.parse_args()
    animations, palette = build.collect(None)
    by_name = {name: frames for name, _, frames in animations}
    background = tuple(int(part) for part in arguments.background.split(','))
    rows = []
    for item in arguments.selection:
        name, _, indexes = item.partition(':')
        frames = by_name[name]
        chosen = [int(i) for i in indexes.split(',')] if indexes else list(range(len(frames)))
        rows.append([frames[i] for i in chosen])
    if arguments.flat:
        rows = [[frame for row in rows for frame in row]]
    scale = arguments.scale
    width = max(len(row) for row in rows) * 32 * scale
    sheet = Image.new('RGB', (width, len(rows) * 32 * scale), background)
    for row_index, row in enumerate(rows):
        for column, frame in enumerate(row):
            image = Image.new('RGBA', (32, 32), (*background, 255))
            for y, line in enumerate(frame):
                for x, glyph in enumerate(line):
                    if glyph == owl.KEY:
                        continue
                    red, green, blue, alpha = palette[glyph]
                    base = image.getpixel((x, y))
                    mixed = tuple(
                        round(b + (c - b) * alpha / 255)
                        for b, c in zip(base[:3], (red, green, blue), strict=True)
                    )
                    image.putpixel((x, y), (*mixed, 255))
            sheet.paste(
                image.resize((32 * scale, 32 * scale), Image.NEAREST),
                (column * 32 * scale, row_index * 32 * scale),
            )
    sheet.save(arguments.out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
