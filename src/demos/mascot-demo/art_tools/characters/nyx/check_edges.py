"""Border scan: report frames whose non-key pixels touch the left or right canvas edge."""

import pathlib
import sys
import tomllib

data = tomllib.loads(pathlib.Path(sys.argv[1]).open().read())
bad = 0
for anim in data['animation']:
    for index, frame in enumerate(anim['frame']):
        rows = frame['pixels'].strip().split('\n')
        hard = lambda text: bool(set(text) - set('@HIzx'))
        touch = [y for y, row in enumerate(rows) if hard(row[0]) or hard(row[-1])]
        top = hard(rows[0])
        if touch or top:
            bad += 1
            print(anim['namespace'], index, 'edge rows', touch[:4], 'top' if top else '')
print('frames touching edges:', bad)
