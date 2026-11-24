#!/bin/sh
# Render glamour.toml to glamour-sheet.png with the brief's checking command.
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan || exit 1
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py \
  ~/Documents/lucid-circuit-mascots/characters/glamour/glamour.toml \
  ~/Documents/lucid-circuit-mascots/characters/glamour/glamour-sheet.png 4
