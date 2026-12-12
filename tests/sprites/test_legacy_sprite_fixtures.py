"""The listed legacy sprite fixtures load, each frame holding the colors its file says.

These pass today. They are the guard that keeps old files loading when the version-aware palette
rule arrives (plans/2026-11-24-sprite-light-data.md, section 2.7 and Task 0; audit round 2, N1):
a version 2 file will refuse duplicate colors and a second magenta glyph, while a version 0 or 1
file must still load as it always did. The fixtures are deliberately old-style and listed with
the case each tests in tests/legacy_sprite_fixtures.py; every actual sprite is in the current
format and held to the repository's checks (tests/test_workspace_sprite_files.py).
"""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING, Any

import pygame
import pytest

from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.sprite_toml import frame_tables_in_load_order
from tests.legacy_sprite_fixtures import (
    LEGACY_SPRITE_FIXTURES,
    LEGACY_SPRITE_FIXTURES_DIRECTORY,
    legacy_sprite_fixture_files,
)

if TYPE_CHECKING:
    from pathlib import Path

DISPLAY_SIZE = (96, 64)
OPAQUE_ALPHA = 255
MAGENTA = (255, 0, 255)


@pytest.fixture(autouse=True)
def display() -> None:
    """Give AnimatedSprite a display for loading."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=DISPLAY_SIZE)


def _colors_the_file_says(*, sprite_file: Path) -> list[list[tuple[int, int, int, int]]]:
    """Decode a sprite file's frames by hand: each glyph is its ``[colors]`` entry, as RGBA.

    Read with tomllib, not the engine, so the expectation is the file's own text, under the rule
    of versions 0 and 1: an opaque magenta entry, on any glyph, is the transparency key, magenta
    at alpha 0.

    Returns:
        Each frame's pixels, row by row, the static sprite's one frame or each animation's frames
        in load order.

    """
    data: dict[str, Any] = tomllib.loads(sprite_file.read_text(encoding='utf-8'))
    palette = {
        glyph: (entry['red'], entry['green'], entry['blue'], entry.get('alpha', OPAQUE_ALPHA))
        for glyph, entry in data['colors'].items()
    }
    palette = {
        glyph: TRANSPARENCY_KEY_COLOR if color == (*MAGENTA, OPAQUE_ALPHA) else color
        for glyph, color in palette.items()
    }
    if 'animation' in data:
        blocks = [
            frame['pixels']
            for animation in data['animation']
            for frame in frame_tables_in_load_order(animation['frame'])
        ]
    else:
        blocks = [data['sprite']['pixels']]
    return [
        [palette[glyph] for row in block.strip('\n').split('\n') for glyph in row]
        for block in blocks
    ]


def _loaded_colors(*, sprite_file: Path) -> list[list[tuple[int, int, int, int]]]:
    """Load a sprite file through the engine and return each frame's pixels as RGBA.

    Returns:
        Each frame's pixels, animations in their loaded order.

    """
    sprite = AnimatedSprite(str(sprite_file))
    return [
        [
            (pixel[0], pixel[1], pixel[2], pixel[3] if len(pixel) > len(MAGENTA) else OPAQUE_ALPHA)
            for pixel in frame.get_pixel_data()
        ]
        for animation_name in sprite.animation_order
        for frame in sprite.animations[animation_name]
    ]


def test_every_legacy_fixture_is_listed_and_every_listed_one_exists():
    """The legacy folder holds exactly the listed files, each with its reason."""
    on_disk = {path.name for path in LEGACY_SPRITE_FIXTURES_DIRECTORY.iterdir()}

    assert on_disk == set(LEGACY_SPRITE_FIXTURES)
    assert all(reason.strip() for reason in LEGACY_SPRITE_FIXTURES.values())


@pytest.mark.parametrize('sprite_file', legacy_sprite_fixture_files(), ids=lambda path: path.name)
def test_a_legacy_fixture_loads_with_the_colors_its_file_says(sprite_file):
    """Each legacy fixture loads, and every frame's pixels are the colors the file names.

    Passes today; it keeps passing when version 2 refuses what these old files hold.
    """
    assert _loaded_colors(sprite_file=sprite_file) == _colors_the_file_says(sprite_file=sprite_file)


def test_the_version_0_fixture_has_no_header_and_two_glyphs_of_one_color():
    """The version 0 fixture is what it claims: no [glitchygames] table, a and b one color."""
    data = tomllib.loads(
        (LEGACY_SPRITE_FIXTURES_DIRECTORY / 'version-0-duplicate-colors.toml').read_text(
            encoding='utf-8'
        )
    )

    assert 'glitchygames' not in data
    assert data['colors']['a'] == data['colors']['b']


def test_the_version_1_fixture_declares_version_1_and_shares_colors():
    """The version 1 fixture declares version 1; u and v, and x and y, share colors."""
    data = tomllib.loads(
        (LEGACY_SPRITE_FIXTURES_DIRECTORY / 'version-1-duplicate-colors.toml').read_text(
            encoding='utf-8'
        )
    )

    assert data['glitchygames'] == {'kind': 'sprite', 'version': 1}
    assert data['colors']['u'] == data['colors']['v']
    assert data['colors']['x'] == data['colors']['y']


def test_the_two_key_fixture_draws_both_key_glyphs_as_magenta():
    """'.' and '█' are both magenta in the file, and both load as the transparency key."""
    sprite_file = LEGACY_SPRITE_FIXTURES_DIRECTORY / 'two-transparency-key-glyphs.toml'
    data = tomllib.loads(sprite_file.read_text(encoding='utf-8'))
    (frame_pixels,) = _loaded_colors(sprite_file=sprite_file)

    assert data['colors']['.'] == data['colors']['█']
    # Row 0 is ".a█", row 1 "█a.": four key pixels, both glyphs among them
    assert [frame_pixels[index] for index in (0, 2, 3, 5)] == [TRANSPARENCY_KEY_COLOR] * 4
