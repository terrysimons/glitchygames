"""Assemble Kelvin's sprite TOML from idle, locomotion and the two emote modules.

    uv run python build.py [--out PATH] [--only MODULE]

Each module exposes animations() -> list[(name, frame_interval, frames)]; a frame is 32 strings
of 32 glyphs. The palette lives in owl.PALETTE (one shared palette, no per-module extensions).
"""

import argparse
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import owl  # ruff: ignore[module-import-not-at-top-of-file]

MAX_COLORS = 64
MODULES = ('idle', 'locomotion', 'emotes_a', 'emotes_b')
EMOTE_ORDER = (
    'happy', 'laugh', 'love', 'surprised', 'confused',
    'sad', 'angry', 'sleepy', 'thinking', 'idea',
)  # fmt: skip
DIRECTION_RANK = {name: index for index, name in enumerate(owl.DIRECTIONS)}


def sort_key(name: str) -> tuple[int, int]:
    kind, _, rest = name.partition('_')
    ranks = {'idle': 0, 'walk': 1, 'fly': 2}
    if kind in ranks:
        return (ranks[kind], DIRECTION_RANK[rest])
    return (3, EMOTE_ORDER.index(rest))


def collect(only: str | None) -> list:
    animations = []
    for name in MODULES:
        if only is not None and name != only:
            continue
        if (HERE / f'{name}.py').exists():
            animations.extend(importlib.import_module(name).animations())
    animations.sort(key=lambda animation: sort_key(animation[0]))
    return animations


def validate(animations: list) -> set[str]:
    used: set[str] = set()
    for name, _interval, frames in animations:
        if not frames:
            raise SystemExit(f'{name}: no frames')
        for index, rows in enumerate(frames):
            if len(rows) != owl.SIZE or any(len(row) != owl.SIZE for row in rows):
                raise SystemExit(f'{name} frame {index}: not 32x32')
            for row in rows:
                used.update(row)
    unknown = used - set(owl.PALETTE)
    if unknown:
        raise SystemExit(f'unknown glyphs used: {sorted(unknown)}')
    return used


def to_toml(animations: list, used: set[str]) -> str:
    lines = ['[sprite]', 'name = "kelvin"', 'profile = "16-bit+"', '']
    for animation_name, interval, frames in animations:
        lines += [
            '[[animation]]',
            f'namespace = "{animation_name}"',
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
    for glyph in sorted(used | {owl.KEY}):
        red, green, blue, alpha = owl.PALETTE[glyph]
        lines += [f'[colors."{glyph}"]', f'red = {red}', f'green = {green}', f'blue = {blue}']
        if alpha != 255:
            lines.append(f'alpha = {alpha}')
        lines.append('')
    return '\n'.join(lines) + '\n'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', choices=MODULES)
    parser.add_argument('--out', type=Path, default=HERE / 'kelvin.toml')
    arguments = parser.parse_args()
    animations = collect(arguments.only)
    used = validate(animations)
    count = len(used | {owl.KEY})
    if count > MAX_COLORS:
        raise SystemExit(f'refusing to write {count} colors (limit {MAX_COLORS})')
    arguments.out.write_text(to_toml(animations, used))
    print(f'wrote {arguments.out}: {len(animations)} animations, {count} colors')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
