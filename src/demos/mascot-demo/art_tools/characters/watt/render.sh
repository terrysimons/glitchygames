#!/bin/zsh
# Build watt.toml and render watt-sheet.png with the engine loader (see the brief's Checking section).
set -e
HERE=${0:A:h}
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python $HERE/build.py "$@"
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py $HERE/watt.toml $HERE/watt-sheet.png 4
