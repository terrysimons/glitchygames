"""Assemble Cantrip's sprite TOML (deterministic).

    uv run --with numpy --with pydantic python build.py [--out PATH]

Modules: idle, locomotion (walk_*, fly_*), emotes_a, emotes_b.  Each exposes a function returning
[(name, frame_interval, [32 rows of 32 glyphs, ...]), ...].
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import emotes_a
import emotes_b
import locomotion
import parts
from idle import idle_animations

MAX_COLORS = 64
GLYPH_SET = set('.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@')


def collect():
    animations = (
        list(idle_animations())
        + locomotion.animations()
        + emotes_a.animations()
        + emotes_b.animations()
    )
    return dict(parts.PALETTE), animations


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
    if used - GLYPH_SET:
        raise ValueError(f'glyphs outside the brief set: {sorted(used - GLYPH_SET)}')
    used |= {parts.KEY}
    if len(used) > MAX_COLORS:
        raise ValueError(f'{len(used)} colors, limit {MAX_COLORS}')
    lines = ['[sprite]', 'name = "cantrip"', 'profile = "16-bit+"', '']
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
    parser.add_argument('--out', default=str(Path(__file__).parent / 'cantrip.toml'))
    arguments = parser.parse_args()
    palette, animations = collect()
    write_toml(arguments.out, palette, animations)


if __name__ == '__main__':
    main()
