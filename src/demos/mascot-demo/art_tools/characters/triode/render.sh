#!/bin/zsh
# usage: render.sh [only]  -> preview png in scratchpad
OUT=/private/tmp/claude-501/-Users-terry-Dropbox-dev-glitchygames/ec528487-33cf-46fd-aa6a-295258cc9594/scratchpad
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
ARGS=()
[ -n "$1" ] && ARGS=(--only $1)
uv run python ~/Documents/lucid-circuit-mascots/characters/triode/build.py $ARGS --out $OUT/p.toml || exit 1
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py $OUT/p.toml $OUT/p.png 4
