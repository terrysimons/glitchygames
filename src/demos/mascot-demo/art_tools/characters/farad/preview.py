import sys

sys.path.insert(0, '.')
from owl import DIRECTIONS, PALETTE, Pose, owl_rows
from PIL import Image


def img(rows_list, scale=6, per_row=8):
    n = len(rows_list)
    cols = min(n, per_row)
    lines = (n + cols - 1) // cols
    im = Image.new('RGB', (cols * 34 * scale, lines * 34 * scale), (120, 120, 130))
    for k, rows in enumerate(rows_list):
        ox = (k % cols) * 34 * scale
        oy = (k // cols) * 34 * scale
        for y, row in enumerate(rows):
            for x, g in enumerate(row):
                if g == '@':
                    continue
                r, gg, b, a = PALETTE[g]
                for dy in range(scale):
                    for dx in range(scale):
                        px = ox + x * scale + dx
                        py = oy + y * scale + dy
                        bg = im.getpixel((px, py))
                        f = a / 255
                        im.putpixel(
                            (px, py),
                            tuple(int(c * f + bgc * (1 - f)) for c, bgc in zip((r, gg, b), bg)),
                        )
    return im


if __name__ == '__main__':
    scale = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    img([owl_rows(d, Pose()) for d in DIRECTIONS[:4]], scale, 4).save(sys.argv[1])
