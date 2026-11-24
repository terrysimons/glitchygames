"""Border scan: list animations whose frames put pixels on the canvas edge (excluding soft shadow/halo)."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build  # ruff: ignore[module-import-not-at-top-of-file]

SOFT = set('HIzx')


def main() -> int:
    animations, _ = build.collect(None)
    problems = 0
    for name, _, frames in animations:
        for index, rows in enumerate(frames):
            edges = []
            for y, row in enumerate(rows):
                for x, glyph in enumerate(row):
                    if glyph not in ('@', *SOFT) and (x in (0, 31) or y in (0, 31)):
                        edges.append((x, y, glyph))
            if edges:
                problems += 1
                print(f'{name} frame {index}: {edges[:4]}')
    print(f'{problems} frames touch the edge')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
