"""zoom.py MODULE.FUNC_OR_ANIM frames... : render selected animation frames large."""

import sys

sys.path.insert(0, '/Users/terry/Documents/lucid-circuit-mascots/characters/joule')
import owl
from PIL import Image


def render(grid, scale, out):
    cols = max(len(r) for r in grid)
    img = Image.new(
        'RGBA',
        (cols * (32 * scale + 4) + 4, len(grid) * (32 * scale + 4) + 4),
        (200, 200, 208, 255),
    )
    for gy, rows_list in enumerate(grid):
        for i, rows in enumerate(rows_list):
            for y, row in enumerate(rows):
                for x, g in enumerate(row):
                    if g == '@':
                        continue
                    r, gg, b, a = owl.PALETTE[g]
                    bg = (200, 200, 208)
                    col = tuple(
                        int(c * a / 255 + bgc * (1 - a / 255)) for c, bgc in zip((r, gg, b), bg)
                    )
                    for dy in range(scale):
                        for dx in range(scale):
                            img.putpixel(
                                (
                                    4 + i * (32 * scale + 4) + x * scale + dx,
                                    4 + gy * (32 * scale + 4) + y * scale + dy,
                                ),
                                col + (255,),
                            )
    img.save(out)


if __name__ == '__main__':
    names = sys.argv[1].split(',')
    frames = [int(f) for f in sys.argv[2].split(',')]
    scale = int(sys.argv[3])
    out = sys.argv[4]
    import build

    anims, _ = build.collect(None)
    d = {n: f for n, i, f in anims}
    rows = [[d[n][fr] for fr in frames if fr < len(d[n])] for n in names]
    render(rows, scale, out)
