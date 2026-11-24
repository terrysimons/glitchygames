"""Zoomed preview (dependency-free PNG): uv run python preview.py OUT.png SCALE name[:frame,frame] ...

Draws the named animations (all frames, or the listed ones) over the demo's dark blue.
"""

import pathlib
import struct
import sys
import zlib

import build
import owl

BACKGROUND = (38, 54, 80)


def write_png(path, width, height, pixels):
    raw = b''.join(
        b'\x00' + bytes(v for p in pixels[y * width : (y + 1) * width] for v in p)
        for y in range(height)
    )

    def chunk(tag, data):
        body = tag + data
        return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body))

    pathlib.Path(path).write_bytes(
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(raw))
        + chunk(b'IEND', b'')
    )


def main():
    out, scale = sys.argv[1], int(sys.argv[2])
    animations, palette = build.collect(None)
    table = {name: frames for name, _, frames in animations}
    rows = []
    for spec in sys.argv[3:]:
        name, _, picks = spec.partition(':')
        frames = table[name]
        indexes = [int(i) for i in picks.split(',')] if picks else range(len(frames))
        rows.append([frames[i] for i in indexes])
    width = max(len(r) for r in rows) * 32 * scale
    height = len(rows) * 32 * scale
    pixels = [BACKGROUND] * (width * height)
    for ry, row in enumerate(rows):
        for fx, frame in enumerate(row):
            for y, line in enumerate(frame):
                for x, glyph in enumerate(line):
                    if glyph == owl.KEY:
                        continue
                    r, g, b, a = palette[glyph]
                    color = tuple(
                        round(BACKGROUND[i] + (c - BACKGROUND[i]) * a / 255)
                        for i, c in enumerate((r, g, b))
                    )
                    for dy in range(scale):
                        for dx in range(scale):
                            pixels[
                                (ry * 32 * scale + y * scale + dy) * width
                                + fx * 32 * scale
                                + x * scale
                                + dx
                            ] = color
    write_png(out, width, height, pixels)


main()
