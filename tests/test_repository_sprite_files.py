"""Every sprite file tracked in the repository passes the sprite file schema, wherever it lives.

The four sprite-file sites (the engine's sprites, Bitmappy's library, Papyrus's, every workspace
member's: glitchygames.testing.sprite_files) check the files a package ships. A sprite file
elsewhere had no check: ``scripts/animated.toml`` wrote its frames as ``[[animation.frames]]``,
a key the loader ignores, so it loaded with no animation at all and ``scripts/animation_demo.py``
showed nothing (found 2026-11-17 by the schema's audit). This walks every tracked TOML file that
holds a sprite, found by content (``sprite_files.repository_sprite_files``, the one discovery
tests/test_workspace_sprite_files.py uses too), the listed legacy fixtures and QuickLook's edge
cases included: only a listed non-sprite (tests/repository_sprite_files.py) is left out.
"""

from __future__ import annotations

import pytest

from glitchygames.testing import sprite_files
from tests.repository_sprite_files import (
    NOT_SPRITE_FILES,
    PROJECT_ROOT,
    REPOSITORY_SPRITE_FILES,
    repository_sprite_file_id,
)

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

TRACKED_SPRITE_FILES = [
    sprite_file
    for sprite_file in REPOSITORY_SPRITE_FILES
    if repository_sprite_file_id(sprite_file) not in NOT_SPRITE_FILES
]


def test_the_walk_finds_the_sprites_outside_the_packages():
    """The walk reaches what the package checks do not: a guard against walking nothing."""
    relative = {path.relative_to(PROJECT_ROOT).as_posix() for path in TRACKED_SPRITE_FILES}

    assert 'scripts/animated.toml' in relative
    assert len(TRACKED_SPRITE_FILES) > 90  # 102 on 2026-11-17; 183 on 2026-11-25


@pytest.mark.parametrize('sprite_file', TRACKED_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_tracked_sprite_file_matches_the_schema(sprite_file):
    """A tracked sprite file the loaders would refuse, or would read only in part, fails here."""
    sprite_files.check_values_match_the_schema(sprite_file=sprite_file)
