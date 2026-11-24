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
from glitchygames.sprites.sprite_toml import parse_sprite_toml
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
# Every owl's figure is drawn in a square this many pixels a side, at the center of its frame
FIGURE_SIZE = game.FIGURE_SIZE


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
def test_each_owl_has_every_animation_and_one_frame_size_around_its_figure(sprite_file):
    """Each owl has exactly the 34 animations, all its frames one size the demo can center.

    Owls' frames differ in size (each holds everything its owl draws), but one owl's never do,
    and each is at least the figure's square and even both ways, so the figure the demo centers
    sits on whole pixels.
    """
    sprite = SpriteFactory.load_sprite(filename=str(sprite_file))

    assert len(sprite.animation_names) == ANIMATION_COUNT
    assert set(sprite.animation_names) == EXPECTED_ANIMATION_NAMES
    sizes = set()
    for name, frames in sprite.animations.items():
        assert frames, f'{name} has no frames'
        sizes.update(frame.image.get_size() for frame in frames)
    ((width, height),) = sizes
    assert width >= FIGURE_SIZE
    assert height >= FIGURE_SIZE
    assert width % 2 == height % 2 == 0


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


@pytest.mark.parametrize('sprite_file', SPRITE_FILES, ids=lambda path: path.name)
def test_the_start_of_each_owl_file_gives_its_name_and_frame_size(sprite_file):
    """``owl_summary`` reads only the file's start: it agrees with the engine's whole parse."""
    document = parse_sprite_toml(
        text=sprite_file.read_text(encoding='utf-8'), source_name=sprite_file.name
    )
    rows = document['animation'][0]['frame'][0]['pixels'].split()

    summary = game.owl_summary(path=sprite_file)

    assert (summary.name, summary.width, summary.height) == (
        document['sprite']['name'],
        len(rows[0]),
        len(rows),
    )


def test_a_crlf_copy_of_an_owl_file_gives_the_same_summary(tmp_path):
    """Windows line ends (written with ``newline`` as CR LF) read as the shipped file does."""
    shipped = SPRITES_DIRECTORY / 'wyrd.toml'
    copy = tmp_path / 'wyrd.toml'
    copy.write_text(shipped.read_text(encoding='utf-8'), encoding='utf-8', newline='\r\n')
    assert b'\r\n' in copy.read_bytes()

    assert game.owl_summary(path=copy) == game.owl_summary(path=shipped)


def without_table(*, text: str, header: str) -> str:
    """Return a sprite file's text without one table: its header line up to the next table.

    Returns:
        The text.

    """
    start = text.index(header)
    end = text.index('\n[', start + len(header)) + 1
    return text[:start] + text[end:]


@pytest.mark.parametrize(
    ('change', 'refusal'),
    [
        (
            lambda text: without_table(text=text, header='[sprite]\n'),
            r'cut\.toml: no \[sprite\] name',
        ),
        (
            lambda text: text[: text.index('[[animation]]')],
            r'cut\.toml: no \[\[animation\]\]',
        ),
        (
            lambda text: text[: text.index('[[animation.frame]]')],
            r'cut\.toml: its first animation has no \[\[animation\.frame\]\]',
        ),
        (
            lambda text: text.replace('pixels = """', 'colour = """', 1),
            r'cut\.toml: its first frame has no pixels',
        ),
    ],
    ids=['no sprite table', 'no animation', 'no frame', 'no pixels'],
)
def test_a_sprite_file_missing_what_the_demo_reads_is_refused_by_name(tmp_path, change, refusal):
    """No ``[sprite]``, no ``[[animation]]``, no frame or no pixels: refused naming the file."""
    text = (SPRITES_DIRECTORY / 'byte.toml').read_text(encoding='utf-8')
    cut = tmp_path / 'cut.toml'
    cut.write_text(change(text), encoding='utf-8')

    with pytest.raises(game.SpriteFileStartError, match=refusal):
        game.owl_summary(path=cut)


def test_a_sprite_file_cut_inside_its_first_frame_is_refused_by_the_engines_reader(tmp_path):
    """Cut inside the pixels, no closing marker is found: the whole text is not valid TOML."""
    text = (SPRITES_DIRECTORY / 'byte.toml').read_text(encoding='utf-8')
    cut = tmp_path / 'cut.toml'
    cut.write_text(text[: text.index('pixels = """') + 100], encoding='utf-8')

    with pytest.raises(ValueError, match=r'cut\.toml is not valid TOML'):
        game.owl_summary(path=cut)
