"""Assemble Ohm's sprite TOML from the base idle plus any of the artist modules.

    uv run python build.py [--only MODULE] [--out PATH]

Modules (brief order): locomotion (walk_*, fly_*), emotes_a, emotes_b.  Each exposes
``animations()`` returning [(name, frame_interval, [32 rows of 32 glyphs, ...]), ...] and may expose
``PALETTE_EXTENSION`` = {glyph: (r, g, b[, a])}, limited to its reserved glyphs.
"""

import argparse
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import string

import parts
from idle import idle_animations

MAX_COLORS = 64
MODULE_ORDER = ('locomotion', 'emotes_a', 'emotes_b')
RESERVED_GLYPHS = {  # the base palette already carries these; modules may only add glyphs from their own set
    'locomotion': string.octdigits,
    'emotes_a': '89fFgGiI',
    'emotes_b': 'jJlLmMnN',
}
ENTRY_POINT = {'locomotion': 'animations', 'emotes_a': 'animations', 'emotes_b': 'animations'}


def load_module(name):
    if not (Path(__file__).parent / f'{name}.py').exists():
        return None
    return importlib.import_module(name)


def collect(only=None):
    palette = dict(parts.PALETTE)
    animations = list(idle_animations())
    for name in MODULE_ORDER:
        if only and name != only:
            continue
        module = load_module(name)
        if module is None:
            continue
        for glyph, color in getattr(module, 'PALETTE_EXTENSION', {}).items():
            if glyph not in RESERVED_GLYPHS[name]:
                raise ValueError(
                    f'{name} used glyph {glyph!r}, outside its reserved {RESERVED_GLYPHS[name]!r}'
                )
            palette[glyph] = tuple(color) + (255,) * (4 - len(color))
        animations += getattr(module, ENTRY_POINT[name])()
    return palette, animations


def validate(animations):
    for name, interval, frames in animations:
        for index, rows in enumerate(frames):
            if len(rows) != 32 or any(len(row) != 32 for row in rows):
                raise ValueError(f'{name} frame {index} is not 32x32')


def write_toml(path, palette, animations):
    validate(animations)
    used = {
        glyph for _, _, frames in animations for rows in frames for row in rows for glyph in row
    }
    unknown = used - set(palette)
    if unknown:
        raise ValueError(f'glyphs without a palette entry: {sorted(unknown)}')
    used |= {parts.KEY}
    if len(used) > MAX_COLORS:
        raise ValueError(f'{len(used)} colors, limit {MAX_COLORS}')
    lines = ['[sprite]', 'name = "ohm"', 'profile = "16-bit+"', '']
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
    lines += ['[colors]']
    for glyph in [parts.KEY] + sorted(used - {parts.KEY}):
        red, green, blue, alpha = palette[glyph]
        lines += [f'[colors."{glyph}"]', f'red = {red}', f'green = {green}', f'blue = {blue}']
        if alpha != 255:
            lines.append(f'alpha = {alpha}')
        lines.append('')
    Path(path).write_text('\n'.join(lines) + '\n')
    print(f'wrote {path}: {len(animations)} animations, {len(used)} colors including the key')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', choices=MODULE_ORDER, help='base idle plus just this module')
    parser.add_argument('--out', default=str(Path(__file__).parent / 'ohm.toml'))
    arguments = parser.parse_args()
    palette, animations = collect(only=arguments.only)
    write_toml(arguments.out, palette, animations)


if __name__ == '__main__':
    main()
