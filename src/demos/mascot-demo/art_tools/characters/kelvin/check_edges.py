"""List frames whose non-soft pixels touch the canvas border (wings must never)."""

import tomllib
from pathlib import Path

data = tomllib.loads((Path(__file__).parent / 'kelvin.toml').read_text())
soft = {'@', 'z', 'x'}  # fog glyphs count: fog must never touch the border
count = 0
for animation in data['animation']:
    for frame in animation['frame']:
        rows = frame['pixels'].strip('\n').split('\n')
        edges = [
            name
            for name, cells in (
                ('top', rows[0]),
                ('bottom', rows[-1]),
                ('left', [r[0] for r in rows]),
                ('right', [r[-1] for r in rows]),
            )
            if set(cells) - soft
        ]
        if edges:
            count += 1
            print(animation['namespace'], frame['frame_index'], edges)
print('frames touching the border:', count)
