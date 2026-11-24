"""Border scan: list animations whose frames put non-key, non-shadow pixels on the left/right edge."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build

animations, _ = build.collect(None)
bad = {}
for name, _, frames in animations:
    for index, rows in enumerate(frames):
        for row_index, row in enumerate(rows):
            for column in (0, 31):
                if row[column] not in '@zxHI':
                    bad.setdefault(name, []).append((index, row_index, column))
print({k: v[:3] for k, v in bad.items()} or 'no edge contact')
print('animations', len(animations), 'order ok', [a[0] for a in animations][:3], '...')
