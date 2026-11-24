#!/bin/zsh
# Build fuse.toml and render fuse-sheet.png with the engine loader (run from anywhere).
set -e
HERE=${0:A:h}
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python $HERE/build.py --out ${1:-$HERE/fuse.toml} "${@:2}"
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py ${1:-$HERE/fuse.toml} ${HERE}/fuse-sheet.png 4
