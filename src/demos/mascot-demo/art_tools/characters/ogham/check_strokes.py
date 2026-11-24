"""Decode the ogham strokes in ogham.toml's front and back idle frames and compare with OGAM.

    python3 check_strokes.py [ogham.toml]

For each of idle_s (chest) and idle_n (back) it finds the stem column, then reads the cyan strokes
from the bottom up and classifies each one: 'cross' (a horizontal bar through the stem, a vowel
stroke) or 'slant' (a 3-pixel backslash through the stem, a muin-group stroke). Strokes are grouped
into letters by the gap between them (strokes of one letter are 2 rows apart, letters are 3 or more).
Expected, bottom to top: onn (2 cross), gort (2 slant), ailm (1 cross), muin (1 slant).
Unicode / McManus: vowels are strokes across the stem (A 1, O 2, U 3, E 4, I 5); the muin group are
diagonal strokes across it (M 1, G 2, NG 3, Z 4, R 5). Vertical stems read bottom to top, which turns
the chart's "/" into "\\" (see NOTES.md).
"""

import sys
import tomllib
from pathlib import Path

EXPECTED = [('cross', 2), ('slant', 2), ('cross', 1), ('slant', 1)]
STROKE_GLYPHS = 'cC'


def decode(rows: list[str]) -> list[tuple[str, int]]:
    """Strokes bottom to top as (kind, count) letters, read along the stem column."""
    columns: dict[int, int] = {}
    for row in rows:
        for x, glyph in enumerate(row):
            if glyph == 'd':
                columns[x] = columns.get(x, 0) + 1
    stem = max(columns, key=lambda x: columns[x])
    cyan = {
        (x, y)
        for y, row in enumerate(rows)
        for x, glyph in enumerate(row)
        if glyph in STROKE_GLYPHS
    }
    strokes = []
    for y in range(len(rows) - 1, -1, -1):
        if all((stem + dx, y) in cyan for dx in range(-2, 3)):
            strokes.append((y, 'cross'))
        elif all((stem + dx, y + dx) in cyan for dx in (-1, 0, 1)) and (stem - 2, y) not in cyan:
            strokes.append((y, 'slant'))
    letters: list[tuple[str, int]] = []
    previous_row = None
    for row, kind in strokes:
        if previous_row is not None and previous_row - row == 2 and letters[-1][0] == kind:
            letters[-1] = (kind, letters[-1][1] + 1)
        else:
            letters.append((kind, 1))
        previous_row = row
    return letters


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name('ogham.toml')
    data = tomllib.loads(path.read_text())
    animations = {animation['namespace']: animation for animation in data['animation']}
    failed = False
    for name in ('idle_s', 'idle_n', 'walk_s', 'walk_n'):
        for frame in animations[name]['frame']:
            letters = decode(frame['pixels'].strip().split('\n'))
            if letters != EXPECTED:
                failed = True
                print(f'{name} frame {frame["frame_index"]}: {letters}')
    print(
        'FAIL' if failed else 'ok: every idle/walk frame of s and n decodes to onn gort ailm muin'
    )
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
