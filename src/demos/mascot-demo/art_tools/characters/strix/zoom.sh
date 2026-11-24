#!/bin/zsh
# usage: zoom.sh SCALE name...  -> writes zoom.png here
HERE=${0:A:h}
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
SDL_VIDEODRIVER=dummy uv run python $HERE/zoom.py $HERE/zoom.png $1 "${@:2}"
