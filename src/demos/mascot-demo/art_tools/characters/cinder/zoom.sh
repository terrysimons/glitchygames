#!/bin/zsh
# Triage tool: zoom.sh SCALE name [name ...] renders the named animations to the scratchpad z.png.
OUT=/private/tmp/claude-501/-Users-terry-Dropbox-dev-glitchygames/ec528487-33cf-46fd-aa6a-295258cc9594/scratchpad/z.png
HERE="${0:A:h}"
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
SDL_VIDEODRIVER=dummy uv run python $HERE/zoom.py $OUT $1 "${@:2}" 2>&1 | tail -2
