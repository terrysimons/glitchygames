"""Report frames whose body, wing or prop pixels touch the left or right canvas edge (columns 0 and 31).

uv run python edgecheck.py wyrd.toml
"""

import sys
import tomllib
from pathlib import Path


def main() -> None:
    data = tomllib.loads(Path(sys.argv[1]).read_text())
    colors = data['colors']
    soft = {glyph for glyph, value in colors.items() if value.get('alpha', 255) < 255}
    bad = 0
    for animation in data['animation']:
        for frame in animation['frame']:
            rows = frame['pixels'].split()
            for y, row in enumerate(rows):
                for x in (0, 31):
                    if row[x] != '@' and row[x] not in soft:
                        print(
                            f'{animation["namespace"]} frame {frame["frame_index"]}: pixel ({x},{y}) is {row[x]}'
                        )
                        bad += 1
    print(f'{bad} edge-touching pixels')


if __name__ == '__main__':
    main()
