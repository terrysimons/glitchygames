"""Assemble Retort's sprite TOML (deterministic).

    uv run python build.py [--out PATH]

Each module exposes animations() -> list[(name, frame_interval, frames)] where a frame is 32
strings of 32 glyphs. Writes retort.toml next to this file with name = "retort", profile = "16-bit+".
"""

import argparse
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import parts  # ruff: ignore[module-import-not-at-top-of-file]

MAX_COLORS = 64
MODULES = ('idle', 'locomotion', 'emotes_a', 'emotes_b')
EMOTE_ORDER = (
    'happy', 'laugh', 'love', 'surprised', 'confused',
    'sad', 'angry', 'sleepy', 'thinking', 'idea',
)  # fmt: skip
DIRECTION_RANK = {name: index for index, name in enumerate(parts.DIRECTIONS)}


def sort_key(name: str) -> tuple[int, int]:
    kind, _, rest = name.partition('_')
    ranks = {'idle': 0, 'walk': 1, 'fly': 2}
    if kind in ranks:
        return (ranks[kind], DIRECTION_RANK[rest])
    return (3, EMOTE_ORDER.index(rest))


def collect() -> list:
    animations: list = []
    for name in MODULES:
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
            if len(rows) != parts.SIZE or any(len(row) != parts.SIZE for row in rows):
                raise SystemExit(f'{name} frame {index}: not 32x32')
            for row in rows:
                used.update(row)
    unknown = used - set(parts.PALETTE)
    if unknown:
        raise SystemExit(f'unknown glyphs used: {sorted(unknown)}')
    return used


def to_toml(animations: list, used: set[str], name: str) -> str:
    lines = ['[sprite]', f'name = "{name}"', 'profile = "16-bit+"', '']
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
    for glyph in sorted(used | {parts.KEY}):
        red, green, blue, alpha = parts.PALETTE[glyph]
        lines += [f'[colors."{glyph}"]', f'red = {red}', f'green = {green}', f'blue = {blue}']
        if alpha != 255:
            lines.append(f'alpha = {alpha}')
        lines.append('')
    return '\n'.join(lines) + '\n'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=HERE / 'retort.toml')
    arguments = parser.parse_args()
    animations = collect()
    used = validate(animations)
    count = len(used | {parts.KEY})
    if count > MAX_COLORS:
        raise SystemExit(f'refusing to write {count} colors (limit {MAX_COLORS})')
    arguments.out.write_text(to_toml(animations, used, 'retort'))
    print(f'wrote {arguments.out}: {len(animations)} animations, {count} colors')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
