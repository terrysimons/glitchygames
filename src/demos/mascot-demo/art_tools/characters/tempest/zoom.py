"""Zoom: render chosen directions of one pose at scale 14. usage: zoom.py s e n [fly]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parts
import preview

dirs = [a for a in sys.argv[1:] if a in parts.DIRECTIONS]
import locomotion

frame = [int(a[3:]) for a in sys.argv if a.startswith('fly') and a[3:]]
pose = locomotion.fly_pose(frame[0]) if frame else parts.Pose()
preview.render([parts.owl_rows(d, pose) for d in dirs], Path(__file__).parent / 'zoom.png', 14)
