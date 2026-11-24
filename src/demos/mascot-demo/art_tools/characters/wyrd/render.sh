#!/bin/sh
# Build wyrd.toml and render wyrd-sheet.png with the brief's checking command (run from the glitchygames worktree).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python "$HERE/build.py" ${1:+--only "$1"} --out "${2:-$HERE/wyrd.toml}"
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py "${2:-$HERE/wyrd.toml}" "${3:-$HERE/wyrd-sheet.png}" 4
