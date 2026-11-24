"""Assemble Diode's sprite TOML (diode.toml) from idle, locomotion and the two emote modules.

    uv run python build.py [--out PATH]

Deterministic: same inputs, byte-identical output. Fails on non-32x32 frames, unknown glyphs, more than
64 colors, glyphs outside the brief's set, or flight frames that touch the canvas edge.
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import emotes_a  # ruff: ignore[module-import-not-at-top-of-file]
import emotes_b  # ruff: ignore[module-import-not-at-top-of-file]
import idle  # ruff: ignore[module-import-not-at-top-of-file]
import locomotion  # ruff: ignore[module-import-not-at-top-of-file]
import parts  # ruff: ignore[module-import-not-at-top-of-file]

MAX_COLORS = 64
ALLOWED = set('.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@') - {'.'}


def sort_key(name: str) -> tuple[int, int]:
    kind, _, rest = name.partition('_')
    order = {'idle': 0, 'walk': 1, 'fly': 2}
    emotes = (
        'happy',
        'laugh',
        'love',
        'surprised',
        'confused',
        'sad',
        'angry',
        'sleepy',
        'thinking',
        'idea',
    )
    if kind in order:
        return (order[kind], parts.DIRECTIONS.index(rest))
    return (3, emotes.index(rest))


def collect() -> list:
    animations = []
    for module in (idle, locomotion, emotes_a, emotes_b):
        animations.extend(module.animations())
    animations.sort(key=lambda animation: sort_key(animation[0]))
    return animations


def validate(animations: list) -> set[str]:
    used: set[str] = set()
    for name, _interval, frames in animations:
        for index, rows in enumerate(frames):
            if len(rows) != 32 or any(len(row) != 32 for row in rows):
                raise SystemExit(f'{name} frame {index}: not 32x32')
            for row in rows:
                used.update(row)
            if name.startswith('fly_'):
                edge = rows[0] + rows[31] + ''.join(row[0] + row[31] for row in rows)
                if set(edge) - {'@', 'z', 'x'}:
                    raise SystemExit(f'{name} frame {index}: touches the canvas edge')
    unknown = used - set(parts.PALETTE)
    if unknown or used - ALLOWED:
        raise SystemExit(f'bad glyphs: {sorted(unknown | (used - ALLOWED))}')
    return used


def to_toml(animations: list, used: set[str]) -> str:
    lines = ['[sprite]', 'name = "diode"', 'profile = "16-bit+"', '']
    for name, interval, frames in animations:
        lines += [
            '[[animation]]',
            f'namespace = "{name}"',
            f'frame_interval = {interval}',
            'loop = true',
            '',
        ]
        for index, rows in enumerate(frames):
            lines += [
                '[[animation.frame]]',
                f'frame_index = {index}',
                'pixels = """',
                *rows,
                '"""',
                '',
            ]
    lines.append('[colors]')
    for glyph in sorted(used | {parts.KEY}):
        red, green, blue, alpha = parts.PALETTE[glyph]
        lines += [f'[colors."{glyph}"]', f'red = {red}', f'green = {green}', f'blue = {blue}']
        if alpha != 255:
            lines.append(f'alpha = {alpha}')
        lines.append('')
    return '\n'.join(lines) + '\n'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=HERE / 'diode.toml')
    arguments = parser.parse_args()
    animations = collect()
    used = validate(animations)
    count = len(used | {parts.KEY})
    if count > MAX_COLORS:
        raise SystemExit(f'refusing to write {count} colors (limit {MAX_COLORS})')
    arguments.out.write_text(to_toml(animations, used))
    print(f'wrote {arguments.out}: {len(animations)} animations, {count} colors')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
