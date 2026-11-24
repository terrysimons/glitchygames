"""The owls' sprite files ship inside the package and pass the engine's sprite-file checks.

The files are the Lucid Circuit mascot candidates' finished art: nothing here edits them, and a
check that one fails is reported, not worked around.
"""

from __future__ import annotations

import tomllib
import unicodedata
from pathlib import Path

import pygame
import pytest

import mascot_demo
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import SpriteFactory
from glitchygames.testing import sprite_files
from mascot_demo import game

SPRITES_DIRECTORY = Path(mascot_demo.__file__).resolve().parent / 'sprites'
# Tab's order
OWL_SPRITE_FILE_NAMES = [
    'nixie.toml',
    'grimwire.toml',
    'triode.toml',
    'ohm.toml',
    'hertz.toml',
    'kelvin.toml',
    'henry.toml',
    'watt.toml',
    'farad.toml',
    'joule.toml',
    'diode.toml',
    'relay.toml',
    'fuse.toml',
    'patch.toml',
    'hex.toml',
    'qubit.toml',
    'ferro.toml',
    'byte.toml',
    'retort.toml',
    'argent.toml',
    'athanor.toml',
    'augur.toml',
    'nyx.toml',
    'cantrip.toml',
    'wyrd.toml',
    'cinder.toml',
    'bramble.toml',
    'tempest.toml',
    'lich.toml',
    'strix.toml',
    'glamour.toml',
    'puca.toml',
    'ogham.toml',
]
SPRITE_FILES = [SPRITES_DIRECTORY / file_name for file_name in OWL_SPRITE_FILE_NAMES]
# The animations each owl has: a pose in each of eight directions, and ten emotes
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
POSES = ('idle', 'walk', 'fly')
EMOTES = (
    'emote_happy',
    'emote_laugh',
    'emote_love',
    'emote_surprised',
    'emote_confused',
    'emote_sad',
    'emote_angry',
    'emote_sleepy',
    'emote_thinking',
    'emote_idea',
)
EXPECTED_ANIMATION_NAMES = {
    *(f'{pose}_{direction}' for pose in POSES for direction in DIRECTIONS),
    *EMOTES,
}
ANIMATION_COUNT = 34
FRAME_SIZE = 32


@pytest.fixture
def real_display():
    """Give AnimatedSprite a real display for loading and saving."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


def test_the_sprite_directory_is_inside_the_package():
    """The demo reads its sprites through its own package path, never the repository's."""
    package_directory = Path(mascot_demo.__file__).resolve().parent

    assert game.SPRITE_DIRECTORY.resolve() == SPRITES_DIRECTORY
    assert SPRITES_DIRECTORY.is_relative_to(package_directory)


def test_every_owl_sprite_file_is_in_the_package():
    """The demo's owls are exactly the files in the package's sprites folder, in Tab's order."""
    assert sorted(path.name for path in SPRITES_DIRECTORY.glob('*.toml')) == sorted(
        OWL_SPRITE_FILE_NAMES
    )
    assert list(game.OWL_FILES) == OWL_SPRITE_FILE_NAMES


def sprite_name(path: Path) -> str:
    """Return the name a sprite file gives itself, in its [sprite] table.

    Returns:
        The name.

    """
    return tomllib.loads(path.read_bytes().decode('utf-8'))['sprite']['name']


def folded(name: str) -> str:
    """Return a name as a reader tells it apart: no case and no accents (Púca and PUCA match).

    Returns:
        The folded name.

    """
    decomposed = unicodedata.normalize('NFKD', name.casefold())
    return ''.join(character for character in decomposed if not unicodedata.combining(character))


def test_each_owl_file_names_its_owl_for_display():
    """Each file's [sprite] name is the owl's display name, capitalized: never the file's stem."""
    for path in SPRITE_FILES:
        name = sprite_name(path)
        assert name.strip() == name
        assert name[0].isupper(), path.name
        assert name != path.stem


def test_no_two_owls_share_a_name_or_a_file():
    """Names are unique ignoring case and accents, and so are the file stems."""
    names = [folded(sprite_name(path)) for path in SPRITE_FILES]
    assert len(set(names)) == len(names)
    stems = [path.stem.casefold() for path in SPRITE_FILES]
    assert len(set(stems)) == len(stems)


@pytest.mark.usefixtures('real_display')
@pytest.mark.parametrize('sprite_file', SPRITE_FILES, ids=lambda path: path.name)
def test_each_owl_has_every_animation_and_32_pixel_frames(sprite_file):
    """Each owl has exactly the 34 animations, every frame 32 by 32 pixels."""
    sprite = SpriteFactory.load_sprite(filename=str(sprite_file))

    assert len(sprite.animation_names) == ANIMATION_COUNT
    assert set(sprite.animation_names) == EXPECTED_ANIMATION_NAMES
    for name, frames in sprite.animations.items():
        assert frames, f'{name} has no frames'
        for frame in frames:
            assert frame.image.get_size() == (FRAME_SIZE, FRAME_SIZE), name


@pytest.mark.parametrize('sprite_file', SPRITE_FILES, ids=lambda path: path.name)
def test_sprite_values_match_the_schema(sprite_file):
    """Every value in the sprite has the loaders' type and range."""
    sprite_files.check_values_match_the_schema(sprite_file=sprite_file)


@pytest.mark.parametrize('sprite_file', SPRITE_FILES, ids=lambda path: path.name)
def test_sprite_rows_have_equal_lengths(sprite_file):
    """Every pixel row in the sprite is the same width."""
    sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)


@pytest.mark.parametrize('sprite_file', SPRITE_FILES, ids=lambda path: path.name)
def test_sprite_tags_are_well_formed(sprite_file):
    """The sprite's [sprite] tags, if any, are an array of strings."""
    sprite_files.check_sprite_tags_are_well_formed(sprite_file=sprite_file)


@pytest.mark.parametrize('sprite_file', SPRITE_FILES, ids=lambda path: path.name)
def test_sprite_text_and_file_loads_agree(sprite_file):
    """Loading the file's text gives the sprite loading the file gives."""
    sprite_files.check_text_and_file_loads_agree(sprite_file=sprite_file)


@pytest.mark.usefixtures('real_display')
@pytest.mark.parametrize('sprite_file', SPRITE_FILES, ids=lambda path: path.name)
def test_sprite_survives_a_save_round_trip(sprite_file, tmp_path):
    """Load, save and reload keep the timings, hitboxes, pixels, metadata and transitions."""
    sprite_files.check_animation_timings_survive_a_save_round_trip(
        sprite_file=sprite_file, directory=tmp_path
    )
    sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
        sprite_file=sprite_file, directory=tmp_path
    )
    sprite_files.check_pixels_survive_a_save_round_trip(sprite_file=sprite_file, directory=tmp_path)
    sprite_files.check_metadata_survives_a_save_round_trip(
        sprite_file=sprite_file, directory=tmp_path
    )
    sprite_files.check_transitions_survive_a_save_round_trip(
        sprite_file=sprite_file, directory=tmp_path
    )
