"""usage: strip.py KIND DIR [scale]  -> strip.png with all frames of the animation (KIND idle/walk/fly/emote_x)"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tomllib

import preview

data = tomllib.loads(Path(__file__).with_name('tempest.toml').read_text())
name = sys.argv[1] if sys.argv[1].startswith('emote') else f'{sys.argv[1]}_{sys.argv[2]}'
anim = next(a for a in data['animation'] if a['namespace'] == name)
rows = [f['pixels'].strip().split('\n') for f in anim['frame']]
import parts

for g, c in data['colors'].items():
    parts.PALETTE[g] = (c['red'], c['green'], c['blue'], c.get('alpha', 255))
preview.render(
    rows, Path(__file__).with_name('strip.png'), int(sys.argv[-1]) if sys.argv[-1].isdigit() else 8
)
