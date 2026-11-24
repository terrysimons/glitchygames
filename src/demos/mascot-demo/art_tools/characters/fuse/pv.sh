#!/bin/zsh
HERE=${0:A:h}
cd /Users/terry/Dropbox/dev.glitchygames/glitchygames-spare-credits-plan
uv run python $HERE/preview.py "$@"
