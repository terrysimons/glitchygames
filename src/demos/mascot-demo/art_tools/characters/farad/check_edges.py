"""Triage: report any frame with a non-key pixel on the left, right or top canvas edge, and frames whose glyphs fall outside the brief's set."""

import pathlib
import sys
import tomllib

ALLOWED = set('.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789@')
data = tomllib.loads(pathlib.Path(sys.argv[1]).open().read())
bad = 0
for animation in data['animation']:
    for frame in animation['frame']:
        rows = frame['pixels'].strip('\n').split('\n')
        assert len(rows) == 32
        assert all(len(r) == 32 for r in rows)
        for r in rows:
            assert set(r) <= ALLOWED
        left = any(r[0] != '@' for r in rows)
        right = any(r[31] != '@' for r in rows)
        topedge = any(c not in '@o' for c in rows[0])
        if left or right or topedge:
            bad += 1
            print(
                animation['namespace'],
                frame['frame_index'],
                'left' if left else '',
                'right' if right else '',
                'top' if topedge else '',
            )
print('edge-touching frames:', bad)
