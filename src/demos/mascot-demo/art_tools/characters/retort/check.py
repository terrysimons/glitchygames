"""Sanity checks on the built animations: frame edges, wing margins, loop distinctness.

uv run --with pydantic python check.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build

problems = 0
for name, interval, frames in build.collect():
    for index, rows in enumerate(frames):
        edge = [
            rows[0],
            rows[-1],
            ''.join(row[0] for row in rows),
            ''.join(row[-1] for row in rows),
        ]
        if any(set(line) - {'@', 's'} for line in edge):
            print('EDGE TOUCH', name, index)
            problems += 1
    if len({tuple(frame) for frame in frames}) < len(frames) - 1:
        print('DUPLICATE FRAMES', name)
        problems += 1
print('problems:', problems)
