"""The engine's legacy sprite fixtures: deliberately old-style files, one explicit list.

Every actual sprite in the repository is in the current format; the old style is tested only
through these fixtures (the owner, 2026-11-24: "for the old style just make a fixtured sprite in
the old style to test with, but we should convert all actual sprites to the new format";
plans/2026-11-24-sprite-light-data.md, decision 21 and Task 0). They live in
``tests/fixtures/sprites/legacy/`` and are written by hand as text, the one case not written
through the engine's writer, since the writer always writes the current format.

``LEGACY_SPRITE_FIXTURES`` names each file with the old-style case it tests.
``tests/sprites/test_legacy_sprite_fixtures.py`` loads each one and fails if a listed file is
missing or a file in the folder is unlisted; the repository's sprite-file checks
(``tests/test_workspace_sprite_files.py``) run over every sprite file except these.

The list is here, in the repository's tests, not in ``glitchygames.testing.sprite_files``: that
module ships with the engine, and these paths exist only in the repository.
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

LEGACY_SPRITE_FIXTURES_DIRECTORY = (
    Path(__file__).resolve().parent / 'fixtures' / 'sprites' / 'legacy'
)

# Each legacy fixture's file name, and the old-style case it tests
LEGACY_SPRITE_FIXTURES: Mapping[str, str] = MappingProxyType({
    'version-0-duplicate-colors.toml': (
        'a version 0 file (no [glitchygames] header) whose glyphs a and b share one color'
    ),
    'version-1-duplicate-colors.toml': (
        'a version 1 animated file whose glyphs share colors: u and v a translucent one, '
        'x and y an opaque one (the shape of Bitmappy slime-jump before its fix)'
    ),
    'two-transparency-key-glyphs.toml': (
        'a file with two transparency key glyphs: the old "." beside the current "█", both magenta'
    ),
})


def legacy_sprite_fixture_files() -> list[Path]:
    """Return the listed legacy fixtures' paths, in the list's order.

    Returns:
        The paths, whether or not each file exists (the listing test checks that).

    """
    return [LEGACY_SPRITE_FIXTURES_DIRECTORY / name for name in LEGACY_SPRITE_FIXTURES]
