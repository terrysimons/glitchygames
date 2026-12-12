"""The size of Bitmappy's sprite library, named once for every test that counts it.

The sprite library (src/apps/bitmappy/src/bitmappy/resources/sprites/) is counted by the library
checks, the package-data test and the wheel test, so a sprite added or removed changes this one
number. The repository's audit of tracked sprite files counts every sprite in the workspace and
keeps its own number (tests/test_workspace_sprite_files.py's TRACKED_SPRITE_FILES_IN_THE_AUDIT),
which a library change moves too.
"""

# The library's size when it moved with Bitmappy (2026-10-26)
# 70 since slime_jump.toml, a byte-identical copy of slime-jump.toml, was deleted (2026-11-26);
# 69 since the owner deleted static.toml (2026-11-27); 66 since the owner retired girl,
# grass_tuft2 and save-sparkle with the upgraded library (2026-11-27); 67 with the owner's
# tardigrade, added on 2026-11-28
SPRITE_LIBRARY_FILE_COUNT = 67
