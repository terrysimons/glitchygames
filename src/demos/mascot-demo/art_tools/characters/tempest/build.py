"""Assemble Tempest's sprite TOML from the base idle plus whichever modules exist.

    uv run python build.py [--only MODULE] [--out PATH]

--only MODULE builds base idle plus just that module (locomotion, emotes_a, emotes_b).
Each module exposes animations() -> list[(name, frame_interval, frames)] where a frame is 32
strings of 32 glyphs, and may define PALETTE_EXTENSION {glyph: (r, g, b[, a])} using only the
glyphs reserved for it in owl.MODULE_GLYPHS.
"""

import argparse
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import idle  # ruff: ignore[module-import-not-at-top-of-file]
import parts as owl  # ruff: ignore[module-import-not-at-top-of-file]

MAX_COLORS = 64
MODULES = ('locomotion', 'emotes_a', 'emotes_b')
EMOTE_ORDER = (
    'happy', 'laugh', 'love', 'surprised', 'confused',
    'sad', 'angry', 'sleepy', 'thinking', 'idea',
)  # fmt: skip
DIRECTION_RANK = {name: index for index, name in enumerate(owl.DIRECTIONS)}


def sort_key(name: str) -> tuple[int, int]:
    kind, _, rest = name.partition('_')
    if kind == 'idle':
        return (0, DIRECTION_RANK[rest])
    if kind == 'walk':
        return (1, DIRECTION_RANK[rest])
    if kind == 'fly':
        return (2, DIRECTION_RANK[rest])
    return (3, EMOTE_ORDER.index(rest))


def load_module(name: str):
    if not (HERE / f'{name}.py').exists():
        return None
    return importlib.import_module(name)


def collect(only: str | None) -> tuple[list, dict[str, tuple[int, ...]]]:
    palette = dict(owl.PALETTE)
    animations = list(idle.animations())
    for name in MODULES:
        if only is not None and name != only:
            continue
        module = load_module(name)
        if module is None:
            continue
        for glyph, color in getattr(module, 'PALETTE_EXTENSION', {}).items():
            if glyph not in owl.MODULE_GLYPHS[name]:
                raise SystemExit(
                    f'{name}: glyph {glyph!r} is not reserved for it ({owl.MODULE_GLYPHS[name]})'
                )
            palette[glyph] = tuple(color) if len(color) == 4 else (*color, 255)
        animations.extend(module.animations())
    animations.sort(key=lambda animation: sort_key(animation[0]))
    return animations, palette


def validate(animations: list, palette: dict) -> set[str]:
    used: set[str] = set()
    for name, interval, frames in animations:
        if not frames:
            raise SystemExit(f'{name}: no frames')
        for index, rows in enumerate(frames):
            if len(rows) != owl.SIZE or any(len(row) != owl.SIZE for row in rows):
                raise SystemExit(f'{name} frame {index}: not 32x32')
            for row in rows:
                used.update(row)
    unknown = used - set(palette)
    if unknown:
        raise SystemExit(f'unknown glyphs used: {sorted(unknown)}')
    return used


def to_toml(animations: list, palette: dict, used: set[str], name: str) -> str:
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
    for glyph in sorted(used | {owl.KEY}):
        red, green, blue, alpha = palette[glyph]
        lines += [f'[colors."{glyph}"]', f'red = {red}', f'green = {green}', f'blue = {blue}']
        if alpha != 255:
            lines.append(f'alpha = {alpha}')
        lines.append('')
    return '\n'.join(lines) + '\n'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', choices=MODULES)
    parser.add_argument('--out', type=Path, default=HERE / 'tempest.toml')
    arguments = parser.parse_args()
    animations, palette = collect(arguments.only)
    used = validate(animations, palette)
    count = len(used | {owl.KEY})
    if count > MAX_COLORS:
        raise SystemExit(f'refusing to write {count} colors (limit {MAX_COLORS})')
    arguments.out.write_text(to_toml(animations, palette, used, 'tempest'))
    print(f'wrote {arguments.out}: {len(animations)} animations, {count} colors')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
