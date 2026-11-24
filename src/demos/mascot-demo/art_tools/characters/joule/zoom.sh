#!/bin/zsh
# usage: zoom.sh anim1,anim2 frames scale out.png   (out.png is written under preview/)
HERE=${0:A:h}
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run --with pillow python $HERE/zoom.py "$1" "$2" "$3" "$HERE/preview/$4" 2>&1 | tail -8
