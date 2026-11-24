"""Triage tool: render a module's animations as a PNG strip per animation.  uv run --with numpy --with pydantic --with pillow python preview_module.py MODULE OUT.png [name-prefix]"""

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import preview

module = importlib.import_module(sys.argv[1])
entry = getattr(module, 'idle_animations', None) or module.animations
prefix = sys.argv[3] if len(sys.argv) > 3 else ''
items = [a for a in entry() if a[0].startswith(prefix)]
width = max(len(a[2]) for a in items)
preview.sheet([a[2] + [['@' * 32] * 32] * (width - len(a[2])) for a in items], 3, sys.argv[2])
