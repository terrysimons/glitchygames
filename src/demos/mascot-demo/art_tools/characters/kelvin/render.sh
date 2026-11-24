#!/bin/sh
# Rebuild kelvin.toml and render kelvin-sheet.png with the engine loader (brief's checking command).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python "$HERE/build.py" ${1:+--only "$1"} --out "${2:-$HERE/kelvin.toml}"
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py "${2:-$HERE/kelvin.toml}" "${3:-$HERE/kelvin-sheet.png}" 4
