#!/bin/zsh
OUT=/private/tmp/claude-501/-Users-terry-Dropbox-dev-glitchygames/ec528487-33cf-46fd-aa6a-295258cc9594/scratchpad/z.png
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
SDL_VIDEODRIVER=dummy uv run python ~/Documents/lucid-circuit-mascots/characters/triode/zoom.py $OUT $1 "${@:2}"
