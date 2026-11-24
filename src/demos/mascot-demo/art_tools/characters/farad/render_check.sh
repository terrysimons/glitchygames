#!/bin/zsh
# Build farad.toml and render the sheet with the brief's checking command.
D=/Users/terry/Documents/lucid-circuit-mascots/characters/farad
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan || exit 1
uv run python $D/build.py --out $D/farad.toml || exit 1
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py $D/farad.toml $D/farad-sheet.png 4
