"""Triage tool: render one pose in all eight directions, enlarged.  uv run --with numpy --with pydantic --with pillow python preview.py [key=value ...] [--out PATH]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import parts
from PIL import Image


def sheet(rows_by_frame, scale, path):
    width = len(rows_by_frame[0]) * 34
    image = Image.new('RGB', (width, 34 * len(rows_by_frame)), (40, 40, 52))
    for r, frames in enumerate(rows_by_frame):
        for c, rows in enumerate(frames):
            for y, row in enumerate(rows):
                for x, glyph in enumerate(row):
                    if glyph != '@':
                        red, green, blue, alpha = parts.PALETTE[glyph]
                        base = (40, 40, 52)
                        mix = tuple(
                            int(base[i] * (1 - alpha / 255) + (red, green, blue)[i] * alpha / 255)
                            for i in range(3)
                        )
                        image.putpixel((c * 34 + 1 + x, r * 34 + 1 + y), mix)
    image = image.resize((image.width * scale, image.height * scale), Image.NEAREST)
    image.save(path)


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if '=' in a]
    values = {
        k: (float(v) if v.replace('.', '', 1).replace('-', '', 1).isdigit() else v)
        for k, v in (a.split('=') for a in args)
    }
    dirs = [v for v in sys.argv[1:] if '=' not in v and not v.startswith('--')] or list(
        parts.DIRECTIONS
    )
    row = [parts.rows_of(parts.render(parts.Pose(direction=d, **values))) for d in dirs]
    sheet(
        [row],
        8 if len(row) < 5 else 4,
        '/private/tmp/claude-501/-Users-terry-Dropbox-dev-glitchygames/ec528487-33cf-46fd-aa6a-295258cc9594/scratchpad/pose.png',
    )
