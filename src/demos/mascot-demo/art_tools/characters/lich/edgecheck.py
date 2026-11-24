"""Border scan: report non-halo, non-shadow pixels touching the left or right edge, per animation."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import build, owl
animations, palette = build.collect(None)
soft = set('HIzx@')
bad = {}
for name, _, frames in animations:
    for i, rows in enumerate(frames):
        for row in rows:
            if row[0] not in soft or row[-1] not in soft:
                bad.setdefault(name, set()).add(i)
for name, idx in bad.items():
    print(name, sorted(idx))
print('animations with edge contact:', len(bad))
