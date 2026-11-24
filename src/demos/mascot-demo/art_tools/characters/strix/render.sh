#!/bin/sh
# Build strix.toml and render strix-sheet.png (run from anywhere).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python "$HERE/build.py"
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py "$HERE/strix.toml" "$HERE/strix-sheet.png" 4
