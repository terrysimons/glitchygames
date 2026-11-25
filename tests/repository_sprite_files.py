"""The repository's sprite files, found by content, and the ones its checks leave out, by path.

Every sprite file the repository tracks is found by content
(``glitchygames.testing.sprite_files.repository_sprite_files``) and is an actual sprite, held to
every check, unless it is listed (plans/2026-11-25-sprite-cleanup.md, Task 1; the conservation
invariant: no sprite file goes unchecked and unlisted). Three lists:

- the legacy fixtures (``tests/legacy_sprite_fixtures.py``): deliberately old-style files that
  test reading the old format;
- ``QUICKLOOK_EDGE_CASE_SPRITE_FILES``: QuickLook's hand-written edge cases of the one pixel-row
  rule (``src/quicklook/README.md``), which its Swift tests and golden frames compare with the
  engine's loader; converting them, or holding them to the actual-file checks, would destroy
  what they test (the sprite audit's row 8: 58 findings in these 12 files);
- ``QUICKLOOK_OLD_STYLE_GOLDEN_SPRITE_FILES``: QuickLook's goldens kept in the old style on
  purpose, to prove the preview still reads old files (the owner, 2026-11-25);
- ``NOT_SPRITE_FILES``: files whose content looks like a sprite's to the discovery but are not
  sprites.

QuickLook's other goldens (``Golden/player.toml``, ``slime-jump.toml``, ``small_heart.toml``,
``soldier.toml``) are copies of real sprites, not deliberate edge cases, so they are actual sprites
and not listed.

``REPOSITORY_SPRITE_FILES`` is every sprite file found; ``REPOSITORY_ACTUAL_SPRITE_FILES`` every one
of them that is not listed. Nothing here reads the workspace (scripts/), so an engine-side
repository test may import it (tests/test_suite_collection.py).

The paths are written from the repository's root. The lists live in the repository's tests, not in
``glitchygames.testing.sprite_files``, which ships with the engine.
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from glitchygames.testing import sprite_files
from tests.legacy_sprite_fixtures import LEGACY_SPRITE_FIXTURES, legacy_sprite_fixture_files

if TYPE_CHECKING:
    from collections.abc import Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent
QUICKLOOK_GOLDEN_DIRECTORY = 'src/quicklook/Tests/SpriteCoreTests/Golden'
QUICKLOOK_FIXTURES_DIRECTORY = 'src/quicklook/tools/fixtures'

# Each edge case's reason, by file name; each lives in both QuickLook folders: the hand-written
# source in tools/fixtures/ and the copy beside its golden frames in Tests/.../Golden/
QUICKLOOK_EDGE_CASES: Mapping[str, str] = MappingProxyType({
    'crlf-animated.toml': (
        'CRLF line endings (19) in an animated sprite with no [sprite] table '
        '(GoldenFrameTests.swift checks the CRLF survive)'
    ),
    'crlf-static.toml': (
        'CRLF line endings (17) in a static sprite (GoldenFrameTests.swift checks they survive)'
    ),
    'ragged-animated.toml': (
        'ragged rows (widths 2, 3, 5), spaces as pixels, frames of different sizes (5x5 and 3x2), '
        "frame_index out of file order ([1, 0]), the glyph 'q' missing from [colors], and no "
        '[sprite] table'
    ),
    'ragged-static.toml': 'ragged rows (widths 1, 4, 5) and spaces as pixels in a static sprite',
    'rows-edge-cases.toml': (
        'one frame per case of the pixel-row rule: long and short rows, a blank line between '
        'rows, shared indentation, spaces as pixels, frames of different sizes, combining marks '
        "(U+0301, U+FE0F) as glyphs missing from [colors], the multi-code-point key '❤️' and the "
        "'\\x00' key, and no [sprite] table"
    ),
    'rows-static-pyramid.toml': 'ragged rows (widths 7, 8, 9) and spaces as pixels: a pyramid',
})

QUICKLOOK_EDGE_CASE_SPRITE_FILES: Mapping[str, str] = MappingProxyType({
    f'{directory}/{name}': reason
    for directory in (QUICKLOOK_GOLDEN_DIRECTORY, QUICKLOOK_FIXTURES_DIRECTORY)
    for name, reason in QUICKLOOK_EDGE_CASES.items()
})

# The owner, 2026-11-25 (plans/2026-11-25-sprite-cleanup.md, section 2): kept as a listed
# old-style golden; its version 2 twin, slime-jump-alpha.gg.toml, comes with version 2
# (plans/2026-11-24-sprite-light-data.md, decision 51)
QUICKLOOK_OLD_STYLE_GOLDEN_SPRITE_FILES: Mapping[str, str] = MappingProxyType({
    f'{QUICKLOOK_GOLDEN_DIRECTORY}/slime-jump-alpha.toml': (
        'proves QuickLook still reads old files: no [glitchygames] header, two transparency key '
        'glyphs (the old "." beside "█", both opaque magenta) and an [alpha] table; its version 2 '
        'twin, slime-jump-alpha.gg.toml, comes with version 2 (the light-data plan, decision 51)'
    ),
})

NOT_SPRITE_FILES: Mapping[str, str] = MappingProxyType({
    'tests/audio/fixtures/malformed/wrong_kind.toml': (
        'a sound file declaring kind = "sprite": the sound loader\'s negative fixture for a '
        'header of the wrong kind, with no sprite content'
    ),
})


def listed_sprite_files() -> dict[Path, str]:
    """Return every listed (exempt) sprite file with its reason.

    The lists: legacy fixtures, QuickLook edge cases, QuickLook old-style goldens, not sprites.

    Returns:
        The files, absolute, each with its reason, whether or not it exists (the listing tests
        check that).

    """
    legacy = {
        path: f'legacy fixture: {LEGACY_SPRITE_FIXTURES[path.name]}'
        for path in legacy_sprite_fixture_files()
    }
    edge_cases = {
        PROJECT_ROOT / relative: f'QuickLook edge case: {reason}'
        for relative, reason in QUICKLOOK_EDGE_CASE_SPRITE_FILES.items()
    }
    old_style_goldens = {
        PROJECT_ROOT / relative: f'QuickLook old-style golden: {reason}'
        for relative, reason in QUICKLOOK_OLD_STYLE_GOLDEN_SPRITE_FILES.items()
    }
    not_sprites = {
        PROJECT_ROOT / relative: f'not a sprite: {reason}'
        for relative, reason in NOT_SPRITE_FILES.items()
    }
    return {**legacy, **edge_cases, **old_style_goldens, **not_sprites}


def repository_sprite_file_id(sprite_file: Path) -> str:
    """Name a sprite file by its path from the repository's root (``scripts/animated.toml``).

    Returns:
        The path.

    """
    return sprite_file.relative_to(PROJECT_ROOT).as_posix()


# Every sprite file the repository tracks, found by content wherever it lives (games, demos,
# Bitmappy, the engine's assets, test fixtures, scripts/, QuickLook), and the listed ones
REPOSITORY_SPRITE_FILES = sprite_files.repository_sprite_files(repository_root=PROJECT_ROOT)
LISTED_SPRITE_FILES = listed_sprite_files()
# Every actual sprite file: every one found but the listed ones. The owner, 2026-11-24: every
# actual sprite is in the current format; the old style only in listed fixtures
REPOSITORY_ACTUAL_SPRITE_FILES = [
    sprite_file for sprite_file in REPOSITORY_SPRITE_FILES if sprite_file not in LISTED_SPRITE_FILES
]
REPOSITORY_ACTUAL_ANIMATED_SPRITE_FILES = [
    sprite_file
    for sprite_file in REPOSITORY_ACTUAL_SPRITE_FILES
    if sprite_files.ANIMATION_MARKER in sprite_file.read_text(encoding='utf-8')
]
