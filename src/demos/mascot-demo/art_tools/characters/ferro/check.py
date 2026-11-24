"""Checks on the built ferro.toml: edge contact, frame sizes, glyph set, animation order.

uv run python check.py
"""

import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALLOWED = set('.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@')
document = tomllib.loads((HERE / 'ferro.toml').read_text())
SOFT = {glyph for glyph, entry in document['colors'].items() if entry.get('alpha', 255) < 255}
problems = 0
names = [animation['namespace'] for animation in document['animation']]
directions = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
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
expected = [f'{kind}_{d}' for kind in ('idle', 'walk', 'fly') for d in directions] + [
    f'emote_{e}' for e in emotes
]
print('order ok' if names == expected else 'ORDER MISMATCH', len(names), 'animations')
for animation in document['animation']:
    name = animation['namespace']
    if animation['loop'] is not True:
        print(name, 'not looping')
    for frame in animation['frame']:
        rows = frame['pixels'].strip().split('\n')
        if len(rows) != 32 or any(len(row) != 32 for row in rows):
            print(name, frame['frame_index'], 'bad size')
            problems += 1
        if set(''.join(rows)) - ALLOWED:
            print(name, frame['frame_index'], 'bad glyphs')
            problems += 1
        edge = [row[0] for row in rows] + [row[31] for row in rows]
        touching = [glyph for glyph in edge if glyph != '@' and glyph not in SOFT]
        if touching and name.split('_')[0] != 'emote':
            print(
                name,
                frame['frame_index'],
                'touches the left/right edge with solid pixels:',
                ''.join(touching),
            )
            problems += 1
        elif touching:
            print('(emote)', name, frame['frame_index'], 'edge pixels:', ''.join(touching))
print('colors:', len(document['colors']), 'problems:', problems)
