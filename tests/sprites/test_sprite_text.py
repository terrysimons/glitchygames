"""Tests for sprite_text: a sprite loaded from text, by the one path a file's load also takes."""

import logging
import tomllib

import pygame
import pytest

from glitchygames.color import RGBA_COMPONENT_COUNT, TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import AnimatedSprite, SpriteFactory, animated, compiled_sprites
from glitchygames.sprites.constants import SPRITE_GLYPHS
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.sprites.pixel_utils import surface_rgba_pixels as pixel_surface_rgba_pixels
from glitchygames.sprites.sprite_file_schema import SpriteFileError
from glitchygames.sprites.sprite_text import (
    SpriteColorLimitError,
    pixel_row_repairs_of_text,
    sprite_from_text,
    sprite_text_from_frames,
    sprite_to_text,
    surface_rgba_pixels,
)
from glitchygames.sprites.sprite_toml import (
    SaveOverRefusedError,
    parse_sprite_toml,
    write_sprite_toml,
)
from glitchygames.testing.sprite_files import check_text_and_file_loads_agree
from tests.sprites.frame_surface_reference import (
    CountingColorMap,
    canonical_pixels_per_pixel,
)

# A static sprite whose second row is shorter than its first: the loader repairs it and says so
SHORT_ROW_TEXT = """\
[sprite]
name = "dex"
pixels = \"\"\"
##
#
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0
"""

# One animation of two one-pixel frames, the second frame's pixel on a longer hold
ANIMATED_TEXT = """\
[sprite]
name = "blink"
description = "two frames"

[[animation]]
namespace = "blink"
frame_interval = 0.25
loop = false

[[animation.frame]]
namespace = "blink"
frame_index = 0
pixels = \"\"\"
#
\"\"\"

[[animation.frame]]
namespace = "blink"
frame_index = 1
frame_interval = 1.5
pixels = \"\"\"
.
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0

[colors."."]
red = 255
green = 255
blue = 255
"""

# Two glyphs, b and B, share one color (as slime-jump's do); c is a second color
TWO_GLYPHS_ONE_COLOR_TEXT = """\
[sprite]
name = "twins"
pixels = \"\"\"
bBc
\"\"\"

[colors.b]
red = 80
green = 220
blue = 120

[colors.B]
red = 80
green = 220
blue = 120

[colors.c]
red = 0
green = 0
blue = 255
"""

# A version 2 file with a second glyph, '.', declared as the key color beside the block glyph
SECOND_KEY_GLYPH_TEXT = """\
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "second key"
color_budget = "8-bit+"
color_palette = "32-bit RGBA"
pixels = \"\"\"
.a
a█
\"\"\"

[colors."."]
red = 255
green = 0
blue = 255
alpha = 0

[colors.a]
red = 10
green = 20
blue = 30

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0
"""

# A palette entry no pixel uses: x, translucent, between the two used colors
UNUSED_COLOR_TEXT = """\
[sprite]
name = "spare"

[[animation]]
namespace = "spare"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "spare"
frame_index = 0
pixels = \"\"\"
#o
\"\"\"

[[animation.frame]]
namespace = "spare"
frame_index = 1
pixels = \"\"\"
o#
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0

[colors.x]
red = 10
green = 20
blue = 30
alpha = 100

[colors.o]
red = 255
green = 128
blue = 0
"""

# Frame tables without frame_index, as Papyrus's cobra writes them: the loader plays them in
# file order
NO_FRAME_INDEX_TEXT = """\
[sprite]
name = "coil"

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
pixels = \"\"\"
#.
\"\"\"

[[animation.frame]]
namespace = "idle"
pixels = \"\"\"
.#
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0

[colors."."]
red = 255
green = 255
blue = 255
"""

# A game's own top-level table, as Drawing Fire's soldier carries its livery swatches
SWATCHES_TEXT = """\
[sprite]
name = "trooper"
pixels = \"\"\"
hH
\"\"\"

[colors.h]
red = 200
green = 30
blue = 30

[colors.H]
red = 120
green = 10
blue = 10

[swatches.livery.helmet]
role = "primary"
colors = ["h", "H"]
"""

# The palette gives the transparency key's usual glyph to an ordinary color
KEY_GLYPH_TAKEN_TEXT = """\
[sprite]
name = "taken"
pixels = \"\"\"
\u2588#
\"\"\"

[colors."\u2588"]
red = 200
green = 0
blue = 0

[colors."#"]
red = 0
green = 0
blue = 0
"""

GREEN = (0, 255, 0)
SHARED_COLOR = (80, 220, 120)

# Pixels in [sprite] and an [[animation]] in one document: a file like this is refused
MIXED_TEXT = (
    SHORT_ROW_TEXT
    + """
[[animation]]
namespace = "idle"
"""
)


@pytest.fixture(autouse=True)
def display():
    """Give AnimatedSprite a real display for loading and saving."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


def test_the_agreement_check_fails_when_the_text_loads_differently(tmp_path, mocker):
    """The check can fail: a text load that changes the sprite is reported with the file."""
    sprite_file = tmp_path / 'blink.toml'
    sprite_file.write_text(ANIMATED_TEXT, encoding='utf-8')

    def load_a_slower_sprite(*, text, source_name):
        sprite = sprite_from_text(text=text, source_name=source_name)
        sprite.animations['blink'][0].duration = 9.0
        return sprite

    mocker.patch(
        'glitchygames.testing.sprite_files.sprite_from_text', side_effect=load_a_slower_sprite
    )

    with pytest.raises(AssertionError, match=r'blink\.toml: animation_metadata'):
        check_text_and_file_loads_agree(sprite_file=sprite_file)


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_repair_warnings_name_the_text_source(caplog):
    """A repair made while loading text names where the text came from."""
    with caplog.at_level(logging.WARNING):
        sprite = sprite_from_text(text=SHORT_ROW_TEXT, source_name='dex from the console')

    assert 'dex from the console' in caplog.text
    assert sprite.pixel_row_repairs


# A reply with a key given twice and a color written as one string: both repaired on load
REPAIRED_ON_LOAD_TEXT = """\
[sprite]
name = "first"
name = "reply"
pixels = \"\"\"
a█
\"\"\"

[colors."a"]
red = "10, 20, 30"

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0
"""


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired', count=2)
def test_a_duplicate_key_and_a_one_field_color_are_repaired_on_load_and_reported(caplog):
    """The loader repairs both, draws the repaired color and reports each repair by its block."""
    with caplog.at_level(logging.WARNING):
        sprite = sprite_from_text(text=REPAIRED_ON_LOAD_TEXT, source_name='the reply')

    assert sprite.name == 'reply'
    assert only_animation_frames(sprite)[0].get_pixel_data()[0][:3] == (10, 20, 30)
    assert sprite.pixel_row_repairs == [
        "text: [sprite]: 'name' was given twice; kept the last",
        "palette: colors.a: red was '10, 20, 30'; split into red, green and blue",
    ]
    assert "the reply: pixel rows repaired: text: [sprite]: 'name'" in caplog.text
    assert pixel_row_repairs_of_text(text=REPAIRED_ON_LOAD_TEXT, source_name='the reply') == tuple(
        sprite.pixel_row_repairs
    )


def test_a_sprite_keeps_the_source_name_its_compile_was_keyed_by(tmp_path):
    """source_name is the name the load was given, cached load or not; '<data>' before any."""
    sprite_file = tmp_path / 'blink.toml'
    sprite_file.write_text(ANIMATED_TEXT, encoding='utf-8')

    compiled = AnimatedSprite(str(sprite_file))
    shared = AnimatedSprite(str(sprite_file))
    from_text = sprite_from_text(text=ANIMATED_TEXT, source_name='blink from the console')

    assert AnimatedSprite().source_name == '<data>'
    assert compiled.source_name == str(sprite_file)
    assert shared.source_name == str(sprite_file)
    assert from_text.source_name == 'blink from the console'


def test_a_file_load_records_the_files_resolved_path(tmp_path, monkeypatch, mocker):
    """source_path is the file's resolved path, cached load or not; None for text or no load."""
    (tmp_path / 'sprites').mkdir()
    sprite_file = tmp_path / 'sprites' / 'blink'
    sprite_file.write_text(ANIMATED_TEXT, encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    resolved = sprite_file.resolve().as_posix()
    compiles = mocker.spy(compiled_sprites, 'compile_sprite_text')

    compiled = AnimatedSprite('./sprites/../sprites/blink')
    shared = AnimatedSprite('./sprites/../sprites/blink')
    compiles_for_one_name = compiles.call_count
    absolute = AnimatedSprite(str(sprite_file))
    reloaded_from_text = AnimatedSprite('sprites/blink')
    reloaded_from_text.load_text(text=ANIMATED_TEXT, source_name='blink from the console')

    # The second load came from the first one's compile
    assert compiles_for_one_name == 1
    assert AnimatedSprite().source_path is None
    assert compiled.source_path == resolved
    assert shared.source_path == resolved
    assert absolute.source_path == resolved
    assert compiled.source_name == './sprites/../sprites/blink'
    assert reloaded_from_text.source_path is None


def test_an_animated_text_loads_every_animation_key():
    """An animated text loads its name, description, timings and animation order."""
    sprite = sprite_from_text(text=ANIMATED_TEXT, source_name='blink from the console')

    assert isinstance(sprite, AnimatedSprite)
    assert sprite.name == 'blink'
    assert sprite.description == 'two frames'
    assert [frame.duration for frame in sprite.animations['blink']] == [0.25, 1.5]
    assert sprite.animation_order == ['blink']


def test_text_that_is_not_toml_is_refused_naming_its_source():
    """Text that is not TOML is refused, and the error names where it came from."""
    with pytest.raises(ValueError, match='dex from the console is not valid TOML'):
        sprite_from_text(text='[sprite\n', source_name='dex from the console')


def test_a_file_that_is_not_toml_is_refused_naming_the_file(tmp_path):
    """A file that is not TOML is refused by the text load, naming the file."""
    bad_file = tmp_path / 'bad.toml'
    bad_file.write_text('[sprite\n', encoding='utf-8')

    with pytest.raises(ValueError, match=r'bad\.toml is not valid TOML'):
        AnimatedSprite(str(bad_file))


def test_a_file_that_is_not_utf8_is_refused_naming_the_file(tmp_path):
    """A file whose bytes are not UTF-8 is refused, naming the file."""
    bad_file = tmp_path / 'latin.toml'
    bad_file.write_bytes(b'[sprite]\nname = "caf\xe9"\n')

    with pytest.raises(ValueError, match=r'Error loading TOML file .*latin\.toml'):
        AnimatedSprite(str(bad_file))


def test_a_missing_file_is_still_a_file_not_found_error(tmp_path):
    """A missing file still raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError, match='Sprite file not found'):
        AnimatedSprite(str(tmp_path / 'missing.toml'))


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_loading_text_makes_no_temporary_file(mocker):
    """Text loads straight from memory: nothing asks the temporary-file module for a file."""
    named_temporary_file = mocker.patch('tempfile.NamedTemporaryFile')
    temporary_directory = mocker.patch('tempfile.TemporaryDirectory')
    make_temporary_file = mocker.patch('tempfile.mkstemp')

    SpriteFactory.load_sprite_from_text(text=SHORT_ROW_TEXT, source_name='test')

    for temporary in (named_temporary_file, temporary_directory, make_temporary_file):
        temporary.assert_not_called()


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_the_factory_loads_static_text_as_an_animated_sprite():
    """The factory loads static text as a one-frame AnimatedSprite."""
    sprite = SpriteFactory.load_sprite_from_text(text=SHORT_ROW_TEXT, source_name='dex')

    assert isinstance(sprite, AnimatedSprite)
    assert sprite.name == 'dex'


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired', count=2)
def test_the_text_loader_builds_the_class_it_is_given():
    """A subclass of AnimatedSprite gets the same load, by the same path."""

    class Labelled(AnimatedSprite):
        pass

    sprite = SpriteFactory.load_sprite_from_text(
        text=SHORT_ROW_TEXT, source_name='dex', sprite_class=Labelled
    )
    default = SpriteFactory.load_sprite_from_text(text=SHORT_ROW_TEXT, source_name='dex')

    assert type(sprite) is Labelled
    assert type(default) is AnimatedSprite
    assert sprite.name == default.name == 'dex'


def test_text_with_static_and_animated_content_is_refused_as_a_file_is(tmp_path):
    """The factory refuses mixed text, and refuses the same content in a file the same way."""
    mixed_file = tmp_path / 'mixed.toml'
    mixed_file.write_text(MIXED_TEXT, encoding='utf-8')

    with pytest.raises(ValueError, match='Invalid sprite file') as from_file:
        SpriteFactory.load_sprite(filename=str(mixed_file))
    with pytest.raises(ValueError, match='Invalid sprite file') as from_text:
        SpriteFactory.load_sprite_from_text(text=MIXED_TEXT, source_name='test')

    assert str(from_text.value) == str(from_file.value)


def test_text_without_any_sprite_content_is_refused():
    """Text with neither pixels nor animations is refused as a file is."""
    with pytest.raises(ValueError, match='Invalid sprite file'):
        SpriteFactory.load_sprite_from_text(text='[sprite]\nname = "empty"\n', source_name='test')


def test_the_factory_refuses_a_file_that_is_not_toml_as_it_refuses_the_same_text(tmp_path):
    """Both routes name the source and say "is not valid TOML", for the same bad TOML."""
    bad_file = tmp_path / 'bad.toml'
    bad_file.write_text('[sprite\n', encoding='utf-8')

    with pytest.raises(ValueError, match=r'bad\.toml is not valid TOML') as from_file:
        SpriteFactory.load_sprite(filename=str(bad_file))
    with pytest.raises(ValueError, match=r'bad\.toml is not valid TOML') as from_text:
        SpriteFactory.load_sprite_from_text(text='[sprite\n', source_name=str(bad_file))

    assert str(from_text.value) == str(from_file.value)


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_a_single_frame_sprite_is_written_in_the_static_layout():
    """One animation with one frame is written with its pixels in [sprite], as save always did."""
    text = sprite_to_text(sprite=sprite_from_text(text=SHORT_ROW_TEXT, source_name='static'))

    document = parse_sprite_toml(text=text, source_name='written')
    assert 'pixels' in document['sprite']
    assert 'animation' not in document


def test_an_animated_sprite_is_written_with_its_animations():
    """Several frames are written as [[animation]] tables, and the text loads back the same."""
    sprite = sprite_from_text(text=ANIMATED_TEXT, source_name='animated')
    text = sprite_to_text(sprite=sprite)

    document = parse_sprite_toml(text=text, source_name='written')
    assert 'pixels' not in document['sprite']
    assert len(document['animation'][0]['frame']) == 2
    reloaded = sprite_from_text(text=text, source_name='reloaded')
    assert reloaded.animations.keys() == sprite.animations.keys()
    assert [frame.get_pixel_data() for frame in reloaded.animations['blink']] == [
        frame.get_pixel_data() for frame in sprite.animations['blink']
    ]


def test_to_text_is_what_sprite_to_text_returns():
    """The method and the interface function are the same text."""
    sprite = sprite_from_text(text=ANIMATED_TEXT, source_name='animated')

    assert sprite.to_text() == sprite_to_text(sprite=sprite)


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_save_writes_the_text_and_refuses_other_formats(tmp_path):
    """A single-frame sprite saves as to_text() over its text; another format is refused."""
    sprite = sprite_from_text(text=SHORT_ROW_TEXT, source_name='static')
    saved_file = tmp_path / 'dex.toml'

    sprite.save(str(saved_file), 'toml')

    assert saved_file.read_text(encoding='utf-8') == sprite.to_text(original_text=SHORT_ROW_TEXT)
    with pytest.raises(ValueError, match='ormat'):
        sprite.save(str(saved_file), 'png')


def commented_engine_text():
    """Return ANIMATED_TEXT as a save writes it, with a comment above its animation and inline.

    Returns:
        The text.

    """
    text = sprite_from_text(text=ANIMATED_TEXT, source_name='animated').to_text()
    return text.replace('[[animation]]', '# Blink: two frames\n[[animation]]', 1).replace(
        'name = "blink"', 'name = "blink"  # the game asks for it by name', 1
    )


def test_an_unchanged_save_over_its_file_keeps_the_file_byte_for_byte(tmp_path):
    """Loading a commented file and saving it back changes nothing, comments included."""
    sprite_file = tmp_path / 'blink.toml'
    sprite_file.write_text(commented_engine_text(), encoding='utf-8')

    SpriteFactory.load_sprite(filename=str(sprite_file)).save(str(sprite_file), 'toml')

    assert sprite_file.read_text(encoding='utf-8') == commented_engine_text()


def test_an_edited_save_over_its_file_changes_only_the_edited_line(tmp_path):
    """A renamed sprite saved over its file changes the name line; every comment survives."""
    sprite_file = tmp_path / 'blink.toml'
    sprite_file.write_text(commented_engine_text(), encoding='utf-8')
    sprite = SpriteFactory.load_sprite(filename=str(sprite_file))
    sprite.name = 'wink'

    sprite.save(str(sprite_file), 'toml')

    assert sprite_file.read_text(encoding='utf-8') == commented_engine_text().replace(
        'name = "blink"', 'name = "wink"', 1
    )


def test_a_save_to_a_new_file_keeps_the_loaded_texts_comments(tmp_path):
    """Save as: the new file has the loaded file's comments and the edit; the old is untouched."""
    sprite_file = tmp_path / 'blink.toml'
    sprite_file.write_text(commented_engine_text(), encoding='utf-8')
    first = SpriteFactory.load_sprite(filename=str(sprite_file))
    # The second load comes from the compile the first one made
    second = SpriteFactory.load_sprite(filename=str(sprite_file))

    for sprite in (first, second):
        new_file = tmp_path / 'copy.toml'
        sprite.save(str(new_file), 'toml')
        assert new_file.read_text(encoding='utf-8') == commented_engine_text()
        new_file.unlink()

    second.name = 'wink'
    second.save(str(tmp_path / 'wink.toml'), 'toml')
    assert (tmp_path / 'wink.toml').read_text(encoding='utf-8') == (
        commented_engine_text().replace('name = "blink"', 'name = "wink"', 1)
    )
    assert sprite_file.read_text(encoding='utf-8') == commented_engine_text()


def test_a_key_a_save_adds_goes_where_the_engines_layout_puts_it(tmp_path):
    """A frame without a namespace gains it first in its table, not after its pixels."""
    engine_text = sprite_from_text(text=ANIMATED_TEXT, source_name='animated').to_text()
    frame_lines = '[[animation.frame]]\nnamespace = "blink"\n'
    assert frame_lines in engine_text
    sprite = sprite_from_text(
        text=engine_text.replace(frame_lines, '[[animation.frame]]\n'), source_name='bare'
    )

    sprite.save(str(tmp_path / 'saved.toml'), 'toml')

    assert (tmp_path / 'saved.toml').read_text(encoding='utf-8') == engine_text


def test_a_sprite_loaded_from_text_keeps_its_comments_in_a_new_file(tmp_path):
    """Text from a console or a model is a loaded text too."""
    sprite = sprite_from_text(text=commented_engine_text(), source_name='console')

    sprite.save(str(tmp_path / 'new.toml'), 'toml')

    assert (tmp_path / 'new.toml').read_text(encoding='utf-8') == commented_engine_text()


def test_to_text_without_an_original_is_the_new_file_layout():
    """to_text() is the engine's layout, without the loaded text's comments, as before."""
    sprite = sprite_from_text(text=commented_engine_text(), source_name='console')

    assert sprite.to_text() == sprite_from_text(text=ANIMATED_TEXT, source_name='plain').to_text()


def test_a_save_over_another_file_keeps_that_files_comments(tmp_path):
    """The replaced file's comments exist nowhere else, so they win over the loaded text's."""
    other = tmp_path / 'other.toml'
    other.write_text('# the other file\n' + commented_engine_text(), encoding='utf-8')
    sprite = sprite_from_text(
        text='# the loaded text\n' + commented_engine_text(), source_name='console'
    )

    sprite.save(str(other), 'toml')

    assert other.read_text(encoding='utf-8') == '# the other file\n' + commented_engine_text()


@pytest.mark.expected_log(
    'WARNING',
    'game.sprites.animated',
    'comments were not carried over: the text the sprite was loaded from ho',
)
def test_a_loaded_text_the_save_cannot_edit_gives_a_plain_new_file_and_a_warning(tmp_path, caplog):
    """A refused save says "save to a new file", so that must work: it warns, never silently."""
    dotted = commented_engine_text() + '\n[livery]\nhelmet.role = "primary"\n'
    sprite = sprite_from_text(text=dotted, source_name='console')
    sprite.name = 'wink'
    new_file = tmp_path / 'new.toml'

    with caplog.at_level('WARNING'):
        sprite.save(str(new_file), 'toml')

    assert new_file.read_text(encoding='utf-8') == sprite.to_text()
    assert 'comments were not carried over' in caplog.text
    assert 'dotted key' in caplog.text


def test_the_loaded_text_is_shared_by_every_sprite_of_the_compile():
    """One copy of the text per compile, not one per sprite."""
    text = commented_engine_text()
    first = sprite_from_text(text=text, source_name='shared')
    second = sprite_from_text(text=''.join(list(text)), source_name='shared')

    assert first._loaded_text is second._loaded_text


def test_the_loaded_text_is_copied_with_the_sprite_metadata(tmp_path):
    """Bitmappy saves a one-frame sprite through a copy: its comments go with it."""
    text = '# trooper colors\n' + SWATCHES_TEXT
    source = sprite_from_text(text=text, source_name='trooper')
    copy = AnimatedSprite()
    copy.add_animation('trooper', list(source.animations['trooper']))
    copy.copy_sprite_metadata_from(source)

    copy.save(str(tmp_path / 'copy.toml'), 'toml')

    assert '# trooper colors\n' in (tmp_path / 'copy.toml').read_text(encoding='utf-8')


def solid_surface(*, size, color):
    """Build a SRCALPHA surface of one color.

    Returns:
        The surface.

    """
    surface = pygame.Surface(size, pygame.SRCALPHA)
    surface.fill(color)
    return surface


def only_animation_frames(sprite):
    """Return the frames of the sprite's only animation.

    Returns:
        The frame list.

    """
    assert len(sprite.animations) == 1
    return next(iter(sprite.animations.values()))


def test_frames_become_one_animation_with_each_frames_own_interval():
    """Each surface becomes a frame of one animation named for the sprite, with its interval."""
    text = sprite_text_from_frames(
        frames=[
            solid_surface(size=(4, 4), color=(255, 0, 0, 255)),
            solid_surface(size=(4, 4), color=(0, 0, 255, 255)),
        ],
        frame_intervals=[0.1, 0.25],
        name='blink',
    )

    sprite = sprite_from_text(text=text, source_name='t')

    assert list(sprite.animations) == ['blink']
    assert [frame.duration for frame in only_animation_frames(sprite)] == [0.1, 0.25]
    # Opaque colors load as plain RGB
    assert [frame.get_pixel_data()[0] for frame in only_animation_frames(sprite)] == [
        (255, 0, 0),
        (0, 0, 255),
    ]


def test_one_frame_is_written_in_the_static_layout_and_round_trips():
    """A single surface is a static sprite whose pixels load back exactly."""
    surface = solid_surface(size=(3, 2), color=(50, 60, 70, 255))
    surface.set_at((0, 0), (1, 2, 3, 255))
    surface.set_at((1, 0), (4, 5, 6, 255))
    surface.set_at((2, 1), (7, 8, 9, 255))

    text = sprite_text_from_frames(frames=[surface], frame_intervals=[0.1], name='one')

    assert 'pixels' in parse_sprite_toml(text=text, source_name='t')['sprite']
    reloaded = sprite_from_text(text=text, source_name='t')
    # Opaque pixels may load as plain RGB; compare them as RGBA
    reloaded_pixels = [
        pixel if len(pixel) == RGBA_COMPONENT_COUNT else (*pixel, 255)
        for pixel in only_animation_frames(reloaded)[0].get_pixel_data()
    ]
    assert reloaded_pixels == surface_rgba_pixels(surface=surface)


def test_partial_alpha_is_kept():
    """A pixel with partial alpha is written with its alpha."""
    text = sprite_text_from_frames(
        frames=[solid_surface(size=(4, 4), color=(255, 0, 0, 128))],
        frame_intervals=[0.1],
        name='glass',
    )

    colors = parse_sprite_toml(text=text, source_name='t')['colors'].values()

    assert {'red': 255, 'green': 0, 'blue': 0, 'alpha': 128} in colors


def distinct_color_surface(*, color_count, blue=20):
    """Build a surface of color_count distinct opaque colors in a row.

    The glyph list holds tens of thousands of glyphs, so a color's index spreads over two channels;
    a different ``blue`` gives a set of colors that shares none with another surface's.

    Returns:
        The surface.

    """
    surface = pygame.Surface((color_count, 1), pygame.SRCALPHA)
    for x in range(color_count):
        surface.set_at((x, 0), (x % 256, 10 + x // 256, blue, 255))
    return surface


def test_more_colors_than_glyphs_is_refused_with_the_count():
    """One more color than the glyph set holds is refused, with the count and the limit."""
    too_many = len(SPRITE_GLYPHS) + 1

    with pytest.raises(SpriteColorLimitError) as refusal:
        sprite_text_from_frames(
            frames=[distinct_color_surface(color_count=too_many)],
            frame_intervals=[0.1],
            name='photo',
        )

    assert (refusal.value.color_count, refusal.value.limit) == (too_many, len(SPRITE_GLYPHS))
    assert isinstance(refusal.value, ValueError)


def test_an_opaque_magenta_counts_as_a_color_toward_the_limit():
    """Opaque magenta is a visible color with its own glyph, so it counts like any other."""
    full = distinct_color_surface(color_count=len(SPRITE_GLYPHS))
    with_magenta = pygame.Surface((len(SPRITE_GLYPHS) + 1, 1), pygame.SRCALPHA)
    with_magenta.blit(full, (0, 0))
    with_magenta.set_at((len(SPRITE_GLYPHS), 0), (255, 0, 255, 255))

    with pytest.raises(SpriteColorLimitError) as refusal:
        sprite_text_from_frames(frames=[with_magenta], frame_intervals=[0.1], name='photo')

    assert refusal.value.color_count == len(SPRITE_GLYPHS) + 1


def test_the_colors_of_all_frames_are_counted_together():
    """Colors are counted across frames, not per frame."""
    half = len(SPRITE_GLYPHS) // 2 + 1
    first = distinct_color_surface(color_count=half)
    second = distinct_color_surface(color_count=half, blue=99)

    with pytest.raises(SpriteColorLimitError):
        sprite_text_from_frames(frames=[first, second], frame_intervals=[0.1, 0.1], name='x')


def test_exactly_as_many_colors_as_glyphs_is_accepted():
    """The limit itself is allowed (the key is declared beside the colors)."""
    text = sprite_text_from_frames(
        frames=[distinct_color_surface(color_count=len(SPRITE_GLYPHS))],
        frame_intervals=[0.1],
        name='full',
    )

    assert len(parse_sprite_toml(text=text, source_name='t')['colors']) == len(SPRITE_GLYPHS) + 1


@pytest.mark.parametrize('intervals', [[], [0.1, 0.1]])
def test_intervals_must_match_the_frames(intervals):
    """A count of intervals that differs from the frames is refused, naming frame_intervals."""
    with pytest.raises(ValueError, match='frame_intervals'):
        sprite_text_from_frames(
            frames=[solid_surface(size=(4, 4), color=(255, 0, 0, 255))],
            frame_intervals=intervals,
            name='x',
        )


def test_no_frames_is_refused():
    """No frames is refused, naming frames."""
    with pytest.raises(ValueError, match='at least one frame'):
        sprite_text_from_frames(frames=[], frame_intervals=[], name='x')


def test_frames_of_different_sizes_are_refused():
    """Frames of different sizes are refused, naming size."""
    with pytest.raises(ValueError, match='size'):
        sprite_text_from_frames(
            frames=[
                solid_surface(size=(4, 4), color=(255, 0, 0, 255)),
                solid_surface(size=(8, 8), color=(255, 0, 0, 255)),
            ],
            frame_intervals=[0.1, 0.1],
            name='x',
        )


def test_surface_rgba_pixels_are_row_major_with_alpha():
    """Pixels come row by row, x within y, as (red, green, blue, alpha)."""
    surface = pygame.Surface((2, 2), pygame.SRCALPHA)
    surface.set_at((0, 0), (1, 2, 3, 4))
    surface.set_at((1, 0), (5, 6, 7, 8))
    surface.set_at((0, 1), (9, 10, 11, 12))
    surface.set_at((1, 1), (13, 14, 15, 16))

    assert surface_rgba_pixels(surface=surface) == [
        (1, 2, 3, 4),
        (5, 6, 7, 8),
        (9, 10, 11, 12),
        (13, 14, 15, 16),
    ]


def test_surface_rgba_pixels_of_a_surface_without_alpha_are_opaque():
    """A surface with no alpha channel reads as fully opaque."""
    surface = pygame.Surface((2, 1))
    surface.fill((10, 20, 30))

    assert surface_rgba_pixels(surface=surface) == [(10, 20, 30, 255), (10, 20, 30, 255)]


def drawn_over(*, sprite, background_color):
    """Blit the sprite's drawn image onto a surface of one color.

    Returns:
        The RGB of each pixel of the first row.

    """
    background = pygame.Surface(sprite.image.get_size())
    background.fill(background_color)
    background.blit(sprite.image, (0, 0))
    return [tuple(background.get_at((x, 0)))[:3] for x in range(background.get_width())]


def test_every_transparent_pixel_is_one_color_whatever_its_rgb():
    """Pixels of alpha 0 with different RGBs are one color: they cost one glyph, not several."""
    visible_colors = len(SPRITE_GLYPHS) - 1
    surface = distinct_color_surface(color_count=visible_colors + 3)
    for x, rgb in enumerate([(0, 0, 0), (9, 9, 9), (1, 2, 3)], start=visible_colors):
        surface.set_at((x, 0), (*rgb, 0))

    text = sprite_text_from_frames(frames=[surface], frame_intervals=[0.1], name='ghost')

    colors = parse_sprite_toml(text=text, source_name='t')['colors']
    assert len(colors) == visible_colors + 1


def test_a_full_glyph_set_of_visible_colors_and_transparent_pixels_is_accepted():
    """The limit counts visible colors: transparent pixels of any RGB add none."""
    visible_colors = len(SPRITE_GLYPHS)
    surface = distinct_color_surface(color_count=visible_colors + 2)
    surface.set_at((visible_colors, 0), (0, 0, 0, 0))
    surface.set_at((visible_colors + 1, 0), (9, 9, 9, 0))

    text = sprite_text_from_frames(frames=[surface], frame_intervals=[0.1], name='full')

    assert sprite_from_text(text=text, source_name='t').animations['full']


def test_transparent_pixels_load_back_transparent():
    """Alpha 0 pixels, whatever their RGB, load as the transparency key and draw as nothing."""
    surface = pygame.Surface((3, 1), pygame.SRCALPHA)
    surface.set_at((0, 0), (0, 0, 0, 0))
    surface.set_at((1, 0), (9, 9, 9, 0))
    surface.set_at((2, 0), (255, 0, 0, 255))

    sprite = sprite_from_text(
        text=sprite_text_from_frames(frames=[surface], frame_intervals=[0.1], name='ghost'),
        source_name='t',
    )

    # The loaded frame reports the transparency key, magenta at alpha 0, for them
    assert only_animation_frames(sprite)[0].get_pixel_data() == [
        TRANSPARENCY_KEY_COLOR,
        TRANSPARENCY_KEY_COLOR,
        (255, 0, 0, 255),
    ]
    assert drawn_over(sprite=sprite, background_color=(10, 20, 30)) == [
        (10, 20, 30),
        (10, 20, 30),
        (255, 0, 0),
    ]


def test_an_opaque_magenta_pixel_stays_a_visible_color():
    """Since version 2 only alpha 0 hides: opaque magenta loads and draws as magenta.

    The image keeps that color (sprite clean-up Task 5b). The docs page says so.
    """
    surface = pygame.Surface((2, 1), pygame.SRCALPHA)
    surface.set_at((0, 0), (255, 0, 255, 255))
    surface.set_at((1, 0), (255, 0, 0, 255))

    sprite = sprite_from_text(
        text=sprite_text_from_frames(frames=[surface], frame_intervals=[0.1], name='key'),
        source_name='t',
    )

    assert only_animation_frames(sprite)[0].get_pixel_data() == [(255, 0, 255), (255, 0, 0)]
    assert drawn_over(sprite=sprite, background_color=(10, 20, 30)) == [(255, 0, 255), (255, 0, 0)]


def saved_document(*, sprite):
    """Write a sprite and parse the text, as a reader of the saved file sees it.

    Returns:
        The parsed document of the sprite's text.

    """
    return parse_sprite_toml(text=sprite_to_text(sprite=sprite), source_name='saved')


def test_two_glyphs_sharing_a_color_both_survive_a_save():
    """An unchanged frame keeps its loaded rows glyph for glyph, so b and B both stay."""
    sprite = sprite_from_text(text=TWO_GLYPHS_ONE_COLOR_TEXT, source_name='twins')

    assert saved_document(sprite=sprite) == parse_sprite_toml(
        text=TWO_GLYPHS_ONE_COLOR_TEXT, source_name='twins'
    )


def test_an_unused_color_survives_a_save():
    """Every [colors] entry is written, used or not, in the file's order, alpha and all."""
    sprite = sprite_from_text(text=UNUSED_COLOR_TEXT, source_name='spare')

    document = saved_document(sprite=sprite)

    assert document == parse_sprite_toml(text=UNUSED_COLOR_TEXT, source_name='spare')
    assert list(document['colors']) == ['#', 'x', 'o', '█']


def test_an_edited_pixel_takes_the_first_glyph_of_its_color():
    """An edited frame writes each pixel with the first remembered glyph of its color.

    Every remembered entry is still written, B among them, though no pixel uses it any more.
    """
    sprite = sprite_from_text(text=TWO_GLYPHS_ONE_COLOR_TEXT, source_name='twins')
    (frame,) = only_animation_frames(sprite)
    frame.set_pixel_data([SHARED_COLOR, SHARED_COLOR, SHARED_COLOR])

    document = saved_document(sprite=sprite)

    assert document['sprite']['pixels'] == 'bbb\n'
    assert (
        document['colors']
        == parse_sprite_toml(text=TWO_GLYPHS_ONE_COLOR_TEXT, source_name='twins')['colors']
    )


def test_an_edited_pixel_of_a_new_color_gets_a_new_glyph():
    """A color the palette doesn't have gets a glyph of its own, after the remembered ones."""
    sprite = sprite_from_text(text=TWO_GLYPHS_ONE_COLOR_TEXT, source_name='twins')
    (frame,) = only_animation_frames(sprite)
    frame.set_pixel_data([SHARED_COLOR, GREEN, (0, 0, 255)])

    document = saved_document(sprite=sprite)

    *remembered_glyphs, new_glyph = document['colors']
    # The key is declared after the file's colors (the version 1 to 2 migration added it)
    assert remembered_glyphs == ['b', 'B', 'c', '█']
    assert new_glyph in SPRITE_GLYPHS
    assert document['colors'][new_glyph] == {'red': 0, 'green': 255, 'blue': 0}
    assert document['sprite']['pixels'] == f'b{new_glyph}c\n'


def test_only_the_edited_frame_of_an_animation_changes_its_glyphs():
    """An unchanged frame keeps its rows beside an edited one in the same sprite."""
    sprite = sprite_from_text(text=TWO_GLYPHS_ONE_COLOR_TEXT, source_name='twins')
    edited_frame = SpriteFrame(pygame.Surface((3, 1)))
    edited_frame.set_pixel_data([SHARED_COLOR, SHARED_COLOR, SHARED_COLOR])
    sprite.add_frame(sprite.animation_order[0], edited_frame)

    document = saved_document(sprite=sprite)

    (animation,) = document['animation']
    assert [frame['pixels'] for frame in animation['frame']] == ['bBc\n', 'bbb\n']


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_a_repaired_frame_is_written_by_its_colors():
    """A frame whose rows the load repaired is written from its pixels, never the bad rows."""
    sprite = sprite_from_text(text=SHORT_ROW_TEXT, source_name='dex')

    document = saved_document(sprite=sprite)

    assert '\x00' not in document['sprite']['pixels']
    assert (
        sprite_from_text(text=sprite_to_text(sprite=sprite), source_name='saved').pixel_row_repairs
        == []
    )


def test_an_animation_loaded_without_frame_index_is_saved_without_it():
    """Frames that named no frame_index are written without one, so the document is the same."""
    sprite = sprite_from_text(text=NO_FRAME_INDEX_TEXT, source_name='coil')

    assert saved_document(sprite=sprite) == parse_sprite_toml(
        text=NO_FRAME_INDEX_TEXT, source_name='coil'
    )


def test_a_renamed_animation_keeps_its_frames_without_frame_index():
    """A rename carries the animation's lack of frame_index, as it carries its loop flag."""
    sprite = sprite_from_text(text=NO_FRAME_INDEX_TEXT, source_name='coil')
    sprite.rename_animation(old_name='idle', new_name='rest')

    (animation,) = saved_document(sprite=sprite)['animation']

    assert animation['namespace'] == 'rest'
    assert all('frame_index' not in frame for frame in animation['frame'])


def test_reordered_frames_without_frame_index_load_in_their_new_order():
    """Frames are written in list order, so a reorder survives without an index to say so."""
    sprite = sprite_from_text(text=NO_FRAME_INDEX_TEXT, source_name='coil')
    first, second = sprite.animations['idle']
    sprite.animations['idle'][:] = [second, first]

    reloaded = sprite_from_text(text=sprite_to_text(sprite=sprite), source_name='saved')

    assert [frame.get_pixel_data() for frame in reloaded.animations['idle']] == [
        second.get_pixel_data(),
        first.get_pixel_data(),
    ]


def test_an_animation_added_in_code_is_saved_with_frame_index():
    """Only a loaded animation that had no frame_index omits it; one built in code has it."""
    sprite = sprite_from_text(text=NO_FRAME_INDEX_TEXT, source_name='coil')
    frame = SpriteFrame(pygame.Surface((2, 1)))
    frame.set_pixel_data([(0, 0, 0), (0, 0, 0)])
    sprite.add_animation('blink', [frame])

    idle, blink = saved_document(sprite=sprite)['animation']

    assert all('frame_index' not in each for each in idle['frame'])
    assert [each['frame_index'] for each in blink['frame']] == [0]


def test_a_games_own_table_survives_a_save():
    """A top-level table the engine doesn't own ([swatches]) is written back unchanged."""
    sprite = sprite_from_text(text=SWATCHES_TEXT, source_name='trooper')

    assert saved_document(sprite=sprite) == parse_sprite_toml(
        text=SWATCHES_TEXT, source_name='trooper'
    )


def test_a_games_own_table_is_copied_with_the_sprite_metadata():
    """Bitmappy saves a one-frame sprite through a copy: the game's tables go with it."""
    source = sprite_from_text(text=SWATCHES_TEXT, source_name='trooper')
    copy = AnimatedSprite()
    copy.add_animation('trooper', list(source.animations['trooper']))

    copy.copy_sprite_metadata_from(source)

    assert saved_document(sprite=copy)['swatches'] == {
        'livery': {'helmet': {'role': 'primary', 'colors': ['h', 'H']}}
    }


def test_an_older_file_giving_the_block_glyph_a_color_is_refused_at_load():
    """The block glyph is kept for the key: the upgrade cannot hold a color on it, and says so."""
    with pytest.raises(ValueError, match='the block glyph is a color here'):
        sprite_from_text(text=KEY_GLYPH_TAKEN_TEXT, source_name='taken')


def test_a_document_giving_the_block_glyph_a_color_cannot_be_written():
    """The writer keeps the block for the key: it never writes a file the loader would refuse."""
    colors = {'█': {'red': 200, 'green': 0, 'blue': 0}}

    with pytest.raises(ValueError, match='the block glyph is a color here'):
        write_sprite_toml(data={'sprite': {'name': 'full', 'pixels': '█\n'}, 'colors': colors})


def test_a_resized_frame_is_written_by_its_colors_at_its_new_size():
    """A frame resized to another shape writes its new rows, even when its pixels line up.

    Two pixels side by side become two stacked: the colors in order are the same, so only the
    frame's size tells the loaded rows no longer fit.
    """
    text = (
        '[sprite]\nname = "turn"\npixels = """\n#.\n"""\n\n'
        '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
        '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n'
    )
    sprite = sprite_from_text(text=text, source_name='turn')
    (frame,) = only_animation_frames(sprite)
    frame.image = pygame.Surface((1, 2))
    frame.set_pixel_data([(0, 0, 0), (255, 0, 255)])

    reloaded = sprite_from_text(text=sprite_to_text(sprite=sprite), source_name='saved')

    (reloaded_frame,) = only_animation_frames(reloaded)
    assert reloaded_frame.get_size() == (1, 2)


# A sprite whose palette has the transparency key under '.', and one whose palette has only '#'
KEYED_PALETTE_TEXT = (
    '[sprite]\nname = "keyed"\npixels = """\n#.\n"""\n\n'
    '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
    '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n'
)
BLACK_ONLY_TEXT = (
    '[sprite]\nname = "plain"\npixels = """\n##\n"""\n\n'
    '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n'
)


def test_a_frame_moved_from_another_sprite_keeps_its_colors_beside_a_new_color():
    """A frame's loaded rows are kept only if the palette being written defines their glyphs.

    The moved frame's '.' is not in this sprite's palette; were its rows kept, the new green would
    take '.' and the transparent pixel would load green.
    """
    keyed = sprite_from_text(text=KEYED_PALETTE_TEXT, source_name='keyed')
    plain = sprite_from_text(text=BLACK_ONLY_TEXT, source_name='plain')
    (moved_frame,) = only_animation_frames(keyed)
    (plain_frame,) = only_animation_frames(plain)
    plain_frame.set_pixel_data([(0, 0, 0), (10, 200, 30)])
    plain.add_frame(plain.animation_order[0], moved_frame)

    reloaded = sprite_from_text(text=sprite_to_text(sprite=plain), source_name='saved')

    reloaded_frames = only_animation_frames(reloaded)
    assert [pixel[:3] for pixel in reloaded_frames[1].get_pixel_data()] == [
        (0, 0, 0),
        (255, 0, 255),
    ]
    assert reloaded.pixel_row_repairs == []


def test_a_moved_frame_alone_never_writes_a_glyph_its_palette_lacks():
    """Without a new color to collide with, a moved frame's rows still need their glyphs defined."""
    keyed = sprite_from_text(text=KEYED_PALETTE_TEXT, source_name='keyed')
    plain = sprite_from_text(text=BLACK_ONLY_TEXT, source_name='plain')
    (moved_frame,) = only_animation_frames(keyed)
    plain.add_frame(plain.animation_order[0], moved_frame)

    reloaded = sprite_from_text(text=sprite_to_text(sprite=plain), source_name='saved')

    assert reloaded.pixel_row_repairs == []
    assert [pixel[:3] for pixel in only_animation_frames(reloaded)[1].get_pixel_data()] == [
        (0, 0, 0),
        (255, 0, 255),
    ]


def test_a_second_glyph_loaded_as_the_key_is_saved_as_the_block_glyph():
    """Version 2 writes the key with the block glyph alone: a '.' loaded as the key is not kept.

    Its frame is written by color, so every transparent pixel is saved as the block glyph and the
    reloaded sprite draws the same pixels.
    """
    sprite = sprite_from_text(text=SECOND_KEY_GLYPH_TEXT, source_name='second key')

    document = saved_document(sprite=sprite)
    reloaded = sprite_from_text(text=sprite_to_text(sprite=sprite), source_name='saved')

    assert document['sprite']['pixels'] == '\u2588a\na\u2588\n'
    assert only_animation_frames(reloaded)[0].get_pixel_data() == (
        only_animation_frames(sprite)[0].get_pixel_data()
    )


def test_magenta_in_a_frame_that_keeps_its_rows_takes_no_glyph_in_the_color_map():
    """Only frames written by color are given glyphs; the key is always declared.

    The loaded frame keeps its rows; the added frame is black, so the color map holds black and
    the key (declared in every file, used or not).
    """
    sprite = sprite_from_text(text=KEYED_PALETTE_TEXT, source_name='keyed')
    added_frame = SpriteFrame(pygame.Surface((2, 1)))
    added_frame.set_pixel_data([(0, 0, 0), (0, 0, 0)])
    sprite.add_frame(sprite.animation_order[0], added_frame)

    color_map = sprite._build_toml_color_map(kept_rows=sprite._kept_rows_by_frame())

    assert color_map == {TRANSPARENCY_KEY_COLOR: '█', (0, 0, 0): '#'}


def test_a_save_decides_each_frames_kept_rows_once(mocker):
    """Each frame's loaded rows are decoded and compared once per save, not once per use."""
    sprite = sprite_from_text(text=UNUSED_COLOR_TEXT, source_name='spare')
    decide = mocker.spy(AnimatedSprite, '_rows_kept_from_load')

    sprite_to_text(sprite=sprite)

    assert decide.call_count == len(sprite.animations['spare'])


class TestTheSaveCheckReadsEachGlyphOnce:
    """A save's check that a frame still matches its loaded rows costs by glyphs, not pixels.

    The test gap: ``_rows_kept_from_load`` decoded each frame's rows one pixel at a time
    (``extract_pixel_colors``) and converted every pixel, once per saved frame in the editor, and
    no test counted the palette lookups of a save.
    """

    @staticmethod
    def wide_sprite_text() -> str:
        """Return a 48 x 48 sprite of three glyphs (2,304 pixels).

        Returns:
            The sprite's TOML text.

        """
        rows = '\n'.join(['abc' * 16] * 48)
        return (
            f'[sprite]\nname = "wide"\npixels = """\n{rows}\n"""\n'
            '[colors.a]\nred = 255\ngreen = 0\nblue = 0\n'
            '[colors.b]\nred = 0\ngreen = 255\nblue = 0\n'
            '[colors.c]\nred = 0\ngreen = 0\nblue = 255\n'
        )

    def test_the_check_asks_the_palette_once_per_distinct_glyph(self, mocker):
        """Three glyphs in 2,304 pixels: the lookups follow the glyphs (the loop took 2,304)."""
        sprite = sprite_from_text(text=self.wide_sprite_text(), source_name='wide')
        counting = CountingColorMap(sprite._color_map)
        mocker.patch.object(sprite, '_color_map', counting)
        (frame,) = only_animation_frames(sprite)

        kept = sprite._rows_kept_from_load(frame=frame)

        assert kept is not None
        distinct_glyphs = 3
        assert counting.lookups <= 2 * distinct_glyphs

    def test_the_check_converts_each_distinct_color_once(self, mocker):
        """The as-written form is worked out once per color, not once per pixel."""
        sprite = sprite_from_text(text=self.wide_sprite_text(), source_name='wide')
        (frame,) = only_animation_frames(sprite)
        convert = mocker.spy(animated, '_as_written_rgba')

        sprite._rows_kept_from_load(frame=frame)

        distinct_colors = 3
        assert convert.call_count <= 2 * distinct_colors


def test_text_with_a_value_out_of_range_is_refused_naming_the_text():
    """Text loads through the same schema check as a file: a red of 300 fails at load, named."""
    text = (
        '[sprite]\nname = "bad"\npixels = """\n#\n"""\n\n'
        '[colors."#"]\nred = 300\ngreen = 0\nblue = 0\n'
    )

    with pytest.raises(SpriteFileError, match=r'console text') as raised:
        sprite_from_text(text=text, source_name='console text')

    assert 'red' in str(raised.value)


# --- The text form carries the [glitchygames] header (format versioning) -------------------

HEADER = '[glitchygames]\nkind = "sprite"\nversion = 2\n'


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_the_text_a_sprite_is_written_as_starts_with_the_header():
    """A written sprite file's first table is the version 1 header, for static and animated."""
    for text in (SHORT_ROW_TEXT, ANIMATED_TEXT):
        written = sprite_to_text(sprite=sprite_from_text(text=text, source_name='test'))
        assert written.startswith(HEADER)


def test_a_text_with_a_header_and_one_without_load_the_same_sprite():
    """Version 1 text and version 0 text (no header) are the same sprite."""
    version_one_header = HEADER.replace('version = 2', 'version = 1')
    old = sprite_from_text(text=ANIMATED_TEXT, source_name='old')
    new = sprite_from_text(text=version_one_header + '\n' + ANIMATED_TEXT, source_name='new')
    assert sprite_to_text(sprite=old) == sprite_to_text(sprite=new)


def test_sprite_text_from_frames_carries_the_header():
    """The text an image's frames become is a sprite file at the current version."""
    surface = pygame.Surface((1, 1), pygame.SRCALPHA)
    surface.fill((10, 20, 30, 255))
    text = sprite_text_from_frames(frames=[surface], frame_intervals=[0.1], name='dot')
    assert text.startswith(HEADER)


@pytest.mark.parametrize(
    ('header', 'message'),
    [
        ('kind = "sprite"\nversion = 3', 'newer than this engine reads'),
        ('kind = "sounds"\nversion = 1', "kind must be 'sprite'"),
    ],
)
def test_a_text_with_a_header_the_engine_cannot_read_is_refused_naming_its_source(header, message):
    """A loader refuses the text before reading anything else, naming where it came from."""
    with pytest.raises(ValueError, match=f'hero from the console: .*{message}'):
        sprite_from_text(
            text=f'[glitchygames]\n{header}\n\n{SHORT_ROW_TEXT}',
            source_name='hero from the console',
        )


def test_a_save_over_a_file_it_cannot_edit_is_refused_and_leaves_the_file(tmp_path):
    """A dotted key in the file: the save names the file, and the file keeps every byte."""
    sprite_file = tmp_path / 'blink.toml'
    dotted = commented_engine_text().replace(
        'name = "blink"', 'name = "blink"\nextra.note = "hand-written"', 1
    )
    sprite_file.write_text(dotted, encoding='utf-8')
    sprite = sprite_from_text(text=ANIMATED_TEXT, source_name='animated')

    with pytest.raises(SaveOverRefusedError, match=r'blink\.toml holds a dotted key'):
        sprite.save(str(sprite_file), 'toml')

    assert sprite_file.read_text(encoding='utf-8') == dotted


# --- The empty sprite: what a 0x0 save writes, loaded by every loader --------------------------

# What the engine's writer writes for a sprite with no frames (a 0x0 BitmappySprite save)
EMPTY_TEXT = (
    '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
    '[sprite]\nname = "nothing"\ncolor_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n'
    'pixels = """\n\n"""\n\n'
    '[colors]\n[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n\n'
)


def _empty_sprite() -> AnimatedSprite:
    sprite = AnimatedSprite(groups=None)
    sprite.name = 'nothing'
    sprite.add_animation('nothing', [SpriteFrame(pygame.Surface((0, 0), pygame.SRCALPHA))])
    return sprite


def test_the_writer_writes_an_empty_sprite_as_the_empty_text():
    """A 0x0 frame is written as the static layout with empty pixels."""
    assert sprite_to_text(sprite=_empty_sprite()) == EMPTY_TEXT


def test_the_factory_loads_the_empty_text_as_a_sprite_with_no_frames(tmp_path):
    """The writer's empty file is valid: the main loader opens it, 0x0 (the owner, 2026-11-25)."""
    path = tmp_path / 'nothing.toml'
    path.write_text(EMPTY_TEXT, encoding='utf-8')

    for sprite in (
        SpriteFactory.load_sprite(filename=str(path)),
        SpriteFactory.load_sprite_from_text(text=EMPTY_TEXT, source_name='nothing'),
        sprite_from_text(text=EMPTY_TEXT, source_name='nothing'),
    ):
        assert sprite.name == 'nothing'
        assert sprite.animations == {}
        assert sprite.image.get_size() == (0, 0)
        assert sprite.rect.size == (0, 0)


def test_the_empty_sprite_saves_back_to_the_same_text(tmp_path):
    """Loaded with no frames, the empty sprite writes the static layout again, unchanged."""
    path = tmp_path / 'nothing.toml'
    path.write_text(EMPTY_TEXT, encoding='utf-8')

    SpriteFactory.load_sprite(filename=str(path)).save(str(path), 'toml')

    assert path.read_text(encoding='utf-8') == EMPTY_TEXT


@pytest.mark.parametrize(
    'text',
    [
        '[sprite]\nname = "nothing"\n',
        '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n',
        '',
    ],
    ids=['no-pixels-key', 'no-sprite-table', 'no-text'],
)
def test_a_text_with_no_sprite_is_still_refused(text):
    """Only the explicit empty form loads: a broken or truncated file stays an error."""
    with pytest.raises(ValueError, match='Invalid sprite file'):
        SpriteFactory.load_sprite_from_text(text=text, source_name='broken')


@pytest.mark.parametrize(
    'sprite',
    [
        pytest.param(_empty_sprite, id='empty'),
        pytest.param(
            lambda: sprite_from_text(text=SHORT_ROW_TEXT, source_name='dex'),
            id='static',
            marks=pytest.mark.expected_log(
                'WARNING', 'game.sprites.animated', 'pixel rows repaired'
            ),
        ),
        pytest.param(
            lambda: sprite_from_text(text=ANIMATED_TEXT, source_name='blink'), id='animated'
        ),
    ],
)
def test_every_text_the_writer_writes_loads_through_the_factory_to_the_same_text(sprite):
    """The conservation rule: the writer never writes a file the main loader refuses."""
    text = sprite_to_text(sprite=sprite())

    reloaded = SpriteFactory.load_sprite_from_text(text=text, source_name='written')

    assert sprite_to_text(sprite=reloaded) == text


def test_an_empty_sprites_own_hitbox_survives_a_save(tmp_path):
    """A sprite-level hitbox needs no frame: the empty sprite writes it back."""
    text = EMPTY_TEXT.replace(
        '"""\n\n"""\n',
        '"""\n\n"""\n\n[sprite.hitbox]\noffset_x = 0\noffset_y = 0\nwidth = 4\nheight = 4\n',
    )
    path = tmp_path / 'nothing.toml'
    path.write_text(text, encoding='utf-8')

    SpriteFactory.load_sprite(filename=str(path)).save(str(tmp_path / 'copy.toml'), 'toml')

    assert (tmp_path / 'copy.toml').read_text(encoding='utf-8') == text


# Version 2 on request (plans/2026-11-25-sprite-cleanup.md, Task 5b step 3)
LEGACY_DOT_KEY_TEXT = """\
[glitchygames]
kind = "sprite"
version = 1

[sprite]
name = "dot key"
profile = "8-bit"
pixels = \"\"\"
.a
a.
\"\"\"

[colors]
[colors."."]
red = 255
green = 0
blue = 255

[colors."a"]
red = 10
green = 20
blue = 30
"""


def _painted_magenta_sprite() -> AnimatedSprite:
    """Return the dot-key sprite with one pixel painted opaque magenta (a visible color in v2).

    Returns:
        AnimatedSprite: The sprite.

    """
    sprite = sprite_from_text(text=LEGACY_DOT_KEY_TEXT, source_name='dot key')
    frame = next(iter(sprite.animations.values()))[0]
    pixels = list(frame.get_pixel_data())
    pixels[1] = (255, 0, 255)
    frame.set_pixel_data(pixels)
    return sprite


def test_version_two_writes_the_key_on_the_block_at_alpha_zero():
    """An old file's '.' key is written as the block, declared (255, 0, 255, 0), no '.' left."""
    sprite = sprite_from_text(text=LEGACY_DOT_KEY_TEXT, source_name='dot key')

    document = tomllib.loads(sprite_to_text(sprite=sprite, version=2))

    assert document['glitchygames']['version'] == 2
    assert document['sprite']['pixels'] == '█a\na█\n'
    assert document['colors'] == {
        '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        'a': {'red': 10, 'green': 20, 'blue': 30},
    }


def test_version_two_writes_both_color_keys_from_the_sprite():
    """The sprite's profile is written as color_budget, its missing color space as 32-bit RGBA."""
    sprite = sprite_from_text(text=LEGACY_DOT_KEY_TEXT, source_name='dot key')

    written = tomllib.loads(sprite.to_text(version=2))['sprite']

    assert (written['color_budget'], written['color_palette']) == ('8-bit', '32-bit RGBA')
    assert 'profile' not in written


def test_a_painted_opaque_magenta_is_a_visible_color_with_its_own_glyph():
    """A save writes it with its own glyph at alpha 255, never as the key (version 2)."""
    sprite = _painted_magenta_sprite()

    written = tomllib.loads(sprite.to_text())

    (visible_glyph,) = (
        glyph
        for glyph, color in written['colors'].items()
        if color == {'red': 255, 'green': 0, 'blue': 255, 'alpha': 255}
    )
    assert written['sprite']['pixels'].splitlines()[0] == f'█{visible_glyph}'


def test_save_writes_version_two_when_asked(tmp_path):
    """save(version=2) writes the version 2 document (edited from the loaded text)."""
    sprite = sprite_from_text(text=LEGACY_DOT_KEY_TEXT, source_name='dot key')
    destination = tmp_path / 'saved.toml'

    sprite.save(str(destination), version=2)

    assert tomllib.loads(destination.read_text(encoding='utf-8')) == tomllib.loads(
        sprite.to_text(version=2)
    )


def test_a_save_over_a_version_one_file_writes_version_two_in_place(tmp_path):
    """Saving over the file edits its text: the header line and the key change."""
    destination = tmp_path / 'dot.toml'
    destination.write_text(LEGACY_DOT_KEY_TEXT, encoding='utf-8')
    sprite = sprite_from_text(text=LEGACY_DOT_KEY_TEXT, source_name='dot key')

    sprite.save(str(destination), version=2)

    saved = tomllib.loads(destination.read_text(encoding='utf-8'))
    assert saved['glitchygames']['version'] == 2
    assert saved['colors']['█'] == {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0}


def test_a_sprite_whose_block_glyph_is_a_color_is_refused_at_load():
    """The block is kept for the key: an older file giving it a color does not load."""
    text = LEGACY_DOT_KEY_TEXT.replace('[colors."a"]', '[colors."█"]').replace('.a\na.', '.█\n█.')

    with pytest.raises(ValueError, match='the block glyph is a color here'):
        sprite_from_text(text=text, source_name='block color')


def test_a_surface_reads_its_transparent_pixels_as_the_key_as_the_per_pixel_loop_did():
    """A 12 x 12 image of three colors (one transparent, any RGB) reads as the old loop made it.

    Gap: only the written text of a few images was tested; the canonical step (alpha 0 is the
    key) was one Python call per pixel (144 here) and had no test of its own.
    """
    surface = pygame.Surface((12, 12), pygame.SRCALPHA)
    surface.fill((255, 0, 0, 255))
    surface.fill((0, 0, 255, 255), pygame.Rect(0, 0, 12, 4))
    surface.fill((9, 9, 9, 0), pygame.Rect(0, 4, 12, 4))
    key = (255, 0, 255, 0)

    read = pixel_surface_rgba_pixels(surface=surface, transparent_pixel=key)

    assert read == canonical_pixels_per_pixel(surface_rgba_pixels(surface=surface))
    assert read.count(key) == 48
    assert len({id(pixel) for pixel in read}) == 3
