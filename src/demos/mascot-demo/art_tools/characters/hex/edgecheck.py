"""Border scan: report frames whose solid pixels (not halo or shadow) touch the left or right edge."""

import tomllib
from pathlib import Path

SOFT = set('HIzx@')
data = tomllib.loads((Path(__file__).parent / 'hex.toml').read_text())
hits = []
for animation in data['animation']:
    for frame in animation['frame']:
        rows = frame['pixels'].strip('\n').split('\n')
        for y, row in enumerate(rows):
            for x in (0, 31):
                if row[x] not in SOFT:
                    hits.append((animation['namespace'], frame['frame_index'], x, y, row[x]))
for hit in hits:
    print(hit)
print(len(hits), 'edge touches')
