"""Bitmappy's sprite library ships inside its package, where the installed app reads it."""

from __future__ import annotations

from pathlib import Path

import bitmappy
from bitmappy import SPRITE_CONFIG_DIR, utils

# The sprite library's size when it moved with Bitmappy (2026-10-26)
# 70 since slime_jump.toml, a byte-identical copy of slime-jump.toml, was deleted (2026-11-26);
# 69 since the owner deleted static.toml (2026-11-27); 66 since the owner retired girl,
# grass_tuft2 and save-sparkle with the upgraded library (2026-11-27); 67 with the owner's
# tardigrade, added on 2026-11-28
SPRITE_LIBRARY_FILE_COUNT = 67


def test_the_sprite_library_is_package_data():
    """The sprite library is inside the package, read through the package's own path."""
    package_directory = Path(bitmappy.__file__).resolve().parent

    assert SPRITE_CONFIG_DIR.resolve().is_relative_to(package_directory)
    assert Path(utils.__file__).parent / 'resources' / 'sprites' == SPRITE_CONFIG_DIR
    assert len(list(SPRITE_CONFIG_DIR.glob('*.toml'))) == SPRITE_LIBRARY_FILE_COUNT
