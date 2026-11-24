#!/bin/sh
# usage: sheet.sh [--only MODULE]  -> builds tempest.toml (or partial) and renders tempest-sheet.png
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan || exit 1
H=/Users/terry/Documents/lucid-circuit-mascots/characters/tempest
OUT=$H/tempest.toml
[ -n "$1" ] && OUT=$H/partial.toml
uv run python $H/build.py "$@" --out $OUT && uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py $OUT $H/${2:-tempest-sheet.png} 4
