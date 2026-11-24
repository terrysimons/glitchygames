"""Render a quick preview sheet of a module: uv run python preview.py MODULE (idle, locomotion, emotes_a, emotes_b)."""
import subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import importlib, build
name = sys.argv[1]
module = importlib.import_module(name)
entry = getattr(module, 'idle_animations', None) or module.animations
animations = entry()
palette = dict(build.parts.PALETTE)
build.write_toml(f'/private/tmp/ohm-preview-{name}.toml', palette, animations)
