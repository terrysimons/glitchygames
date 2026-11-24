"""Composite chosen animations over the demo's dark blue (38, 54, 80) at a zoom, one row each.

    uv run python preview.py OUT.png ZOOM name[:first-last] ...   e.g. idle_e idle_n:0-7
Needs Pillow (run from the glitchygames worktree).
"""

import sys
import tomllib
from pathlib import Path

from PIL import Image

BACKGROUND = (38, 54, 80)
data = tomllib.loads((Path(__file__).parent / 'kelvin.toml').read_text())
colors = {
    g: (c['red'], c['green'], c['blue'], c.get('alpha', 255)) for g, c in data['colors'].items()
}
out, zoom, names = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
rows = []
for name in names:
    animation = next(a for a in data['animation'] if a['namespace'] == name)
    images = []
    for frame in animation['frame']:
        image = Image.new('RGB', (32, 32), BACKGROUND)
        for y, line in enumerate(frame['pixels'].strip('\n').split('\n')):
            for x, glyph in enumerate(line):
                r, g, b, a = colors[glyph]
                if glyph == '@':
                    continue
                base = image.getpixel((x, y))
                image.putpixel(
                    (x, y),
                    tuple(
                        round(c * a / 255 + bc * (1 - a / 255)) for c, bc in zip((r, g, b), base)
                    ),
                )
        images.append(image.resize((32 * zoom, 32 * zoom), Image.NEAREST))
    rows.append(images)
width = max(len(r) for r in rows) * 32 * zoom
sheet = Image.new('RGB', (width, 32 * zoom * len(rows)), BACKGROUND)
for j, images in enumerate(rows):
    for i, image in enumerate(images):
        sheet.paste(image, (i * 32 * zoom, j * 32 * zoom))
sheet.save(out)
