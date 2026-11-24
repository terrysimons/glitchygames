"""Quick look: render all eight directions of one pose to a PNG (scale 8)."""

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parts


def render(rows_list, path, scale=8):
    width = len(rows_list)
    image = Image.new('RGBA', (width * 32 * scale, 32 * scale), (38, 54, 80, 255))
    for index, rows in enumerate(rows_list):
        for y, row in enumerate(rows):
            for x, glyph in enumerate(row):
                if glyph == '@':
                    continue
                red, green, blue, alpha = parts.PALETTE[glyph]
                for dy in range(scale):
                    for dx in range(scale):
                        px = index * 32 * scale + x * scale + dx
                        base = image.getpixel((px, y * scale + dy))
                        mix = [
                            int(base[i] * (1 - alpha / 255) + c * alpha / 255)
                            for i, c in enumerate((red, green, blue))
                        ]
                        image.putpixel((px, y * scale + dy), (*mix, 255))
    image.save(path)


if __name__ == '__main__':
    pose = parts.Pose()
    render(
        [parts.owl_rows(d, pose) for d in parts.DIRECTIONS],
        Path(__file__).parent / 'preview.png',
        5,
    )
