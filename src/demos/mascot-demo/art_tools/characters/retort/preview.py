"""Quick preview: render poses for all eight directions into a PNG (default scale 6)."""

import sys

import parts
from PIL import Image

BACKGROUND = (200, 200, 208)


def sheet(rows, path, scale=6):
    height = len(rows)
    width = max(len(row) for row in rows)
    image = Image.new('RGB', (width * 32 * scale, height * 32 * scale), BACKGROUND)
    for row_index, row in enumerate(rows):
        for column_index, frame in enumerate(row):
            for y, line in enumerate(frame):
                for x, glyph in enumerate(line):
                    if glyph == '@':
                        continue
                    red, green, blue, alpha = parts.PALETTE[glyph]
                    color = tuple(
                        int(c * alpha / 255 + BACKGROUND[i] * (1 - alpha / 255))
                        for i, c in enumerate((red, green, blue))
                    )
                    for dy in range(scale):
                        for dx in range(scale):
                            image.putpixel(
                                (
                                    (column_index * 32 + x) * scale + dx,
                                    (row_index * 32 + y) * scale + dy,
                                ),
                                color,
                            )
    image.save(path)


if __name__ == '__main__':
    pose = parts.Pose()
    sheet([[parts.render(d, pose) for d in parts.DIRECTIONS]], sys.argv[1])
