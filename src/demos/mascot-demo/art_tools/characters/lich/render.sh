#!/bin/zsh
set -e
cd /Users/terry/Documents/lucid-circuit-mascots/characters/lich
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan && uv run python /Users/terry/Documents/lucid-circuit-mascots/characters/lich/build.py
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py ~/Documents/lucid-circuit-mascots/characters/lich/lich.toml ~/Documents/lucid-circuit-mascots/characters/lich/lich-sheet.png 4
