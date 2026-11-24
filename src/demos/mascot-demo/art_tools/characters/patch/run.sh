#!/bin/zsh
# Build and render Patch. Run from anywhere.
cd /Users/terry/Documents/lucid-circuit-mascots/characters/patch || exit 1
uv run --directory /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan python /Users/terry/Documents/lucid-circuit-mascots/characters/patch/build.py || exit 1
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan || exit 1
uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py ~/Documents/lucid-circuit-mascots/characters/patch/patch.toml ~/Documents/lucid-circuit-mascots/characters/patch/patch-sheet.png 4
