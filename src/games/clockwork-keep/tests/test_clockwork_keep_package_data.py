"""The game's sprite files ship inside its package (package data), read through the package."""

from __future__ import annotations

from importlib import resources

import pytest

import clockwork_keep

SPRITE_NAMES = [
    'tinker',
    'cogs',
    'platforms',
    'elevator',
    'moving_gear',
    'background_gear',
    'chain_link',
    'clock_face',
]


@pytest.mark.parametrize('name', SPRITE_NAMES)
def test_each_sprite_ships_inside_the_package(name):
    """Each sprite file is package data beside the code, not a repository file only."""
    sprite = resources.files(clockwork_keep) / 'sprites' / f'{name}.toml'

    assert sprite.is_file()
    text = sprite.read_text()
    # The engine's writer makes the canonical form: the version 1 header, then the 8-bit+ label
    assert text.startswith('[glitchygames]\nkind = "sprite"\nversion = 1\n')
    assert 'profile = "8-bit+"' in text


def test_the_game_ships_no_image_files():
    """The sprites are the glitchygames sprite format (TOML text): no PNG or other image."""
    sprites_directory = resources.files(clockwork_keep) / 'sprites'

    assert sorted(path.name for path in sprites_directory.iterdir()) == sorted(
        f'{name}.toml' for name in SPRITE_NAMES
    )
