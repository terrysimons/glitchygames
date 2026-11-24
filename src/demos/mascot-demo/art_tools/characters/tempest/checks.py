"""Checks on tempest.toml: counts, order, sizes, glyphs, loop flags, edge contact in locomotion.

uv run python checks.py
"""

import tomllib
from pathlib import Path

ALLOWED = set('.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@')
DIRS = ['s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw']
EXPECTED = [f'{k}_{d}' for k in ('idle', 'walk', 'fly') for d in DIRS] + [
    f'emote_{e}'
    for e in [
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
    ]
]
data = tomllib.loads(Path(__file__).with_name('tempest.toml').read_text())
names = [a['namespace'] for a in data['animation']]
assert names == EXPECTED, 'order'
colors = data['colors']
print('animations', len(names), 'colors', len(colors))
assert len(colors) <= 64
assert (colors['@']['red'], colors['@']['green'], colors['@']['blue']) == (255, 0, 255)
bad = 0
for anim in data['animation']:
    assert anim['loop'] is True
    n = len(anim['frame'])
    kind = anim['namespace'].split('_')[0]
    if kind == 'idle':
        assert 4 <= n <= 6
    elif kind in ('walk', 'fly'):
        assert n == 6
    else:
        assert 6 <= n <= 8
    for i, f in enumerate(anim['frame']):
        rows = f['pixels'].strip().split('\n')
        assert len(rows) == 32 and all(len(r) == 32 for r in rows), (anim['namespace'], i)
        glyphs = set(''.join(rows))
        assert glyphs <= ALLOWED and glyphs <= set(colors), (
            anim['namespace'],
            glyphs - set(colors),
        )
        if kind in ('idle', 'walk', 'fly'):
            where = [
                name
                for name, hit in (
                    ('left', any(r[0] != '@' for r in rows)),
                    ('right', any(r[31] != '@' for r in rows)),
                    ('top', any(c != '@' for c in rows[0])),
                    ('bottom', any(c not in '@z' for c in rows[31])),
                )
                if hit
            ]
            if where:
                bad += 1
                print('edge contact', anim['namespace'], i, where)
        # no magenta-like colors other than key
for g, c in colors.items():
    if g != '@' and c['red'] > 180 and c['blue'] > 180 and c['green'] < 100:
        print('magenta-like', g, c)
print('edge-contact frames in idle/walk/fly:', bad)
