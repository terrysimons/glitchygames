#!/bin/sh
# Rebuild cinder.toml and render the sheet with the engine loader (run from anywhere).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python "$HERE/build.py"
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py "$HERE/cinder.toml" "$HERE/cinder-sheet.png" 4
