"""Tests for sprite_toml: a sprite file's text as data, parsed and written."""

import ast
import difflib
import errno
import re
import sys
import tomllib
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pytest

from glitchygames import file_header, toml_text
from glitchygames.sprites import sprite_toml, tags
from glitchygames.sprites.sprite_toml import (
    CURRENT_SPRITE_FORMAT_VERSION,
    SPRITE_FORMAT_MIGRATIONS,
    parse_sprite_toml,
    split_sprite_text,
    sprite_header_text,
    upgrade_sprite_document,
    write_sprite_toml,
)

if TYPE_CHECKING:
    from collections.abc import Callable

# The header every parsed or written sprite document carries
CURRENT_HEADER = {'kind': 'sprite', 'version': CURRENT_SPRITE_FORMAT_VERSION}
# What every version 2 file declares: the transparency key, and both color keys (their defaults)
KEY_ENTRY = dict(sprite_toml.TRANSPARENCY_KEY_ENTRY)
DEFAULT_COLOR_KEYS = {'color_budget': 'Modern', 'color_palette': '32-bit RGBA'}
KEY_TEXT = '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n'

# A static sprite: pixels in [sprite], three colors including the '#', 'é' and 'Ŧ' glyphs
STATIC_SPRITE_TEXT = '''\
[sprite]
name = "tiny"
description = """a tiny
sprite"""
tags = ["one", "two"]
frame_anchor = "bottom_center"
pixels = """
#é
Ŧ#
"""

[sprite.hitbox]
offset_x = 0
offset_y = 1
width = 2
height = 1

[colors."#"]
red = 0
green = 0
blue = 0

[colors."é"]
red = 255
green = 0
blue = 0
alpha = 128

[colors."Ŧ"]
red = 0
green = 255
blue = 0

[[transition]]
from = "idle"
to = "run"
speed = 1.5
'''

# Colors defined z, a, m: the file's order is not alphabetical
COLORS_IN_ORDER_Z_A_M = """\
[sprite]
name = "ordered"
pixels = \"\"\"
za
m.
\"\"\"

[colors.z]
red = 1
green = 1
blue = 1

[colors.a]
red = 2
green = 2
blue = 2

[colors.m]
red = 3
green = 3
blue = 3
"""

TWO_ANIMATIONS_TEXT = """\
[sprite]
name = "walker"

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
ab
ba
\"\"\"

[animation.frame.hitbox]
offset_x = 0
offset_y = 0
width = 2
height = 2

[[animation.frame]]
namespace = "idle"
frame_index = 1
frame_interval = 0.25
pixels = \"\"\"
ba
ab
\"\"\"

[[animation]]
namespace = "run"
frame_interval = 0.1
loop = false

[[animation.frame]]
namespace = "run"
frame_index = 0
pixels = \"\"\"
aa
bb
\"\"\"

[colors.a]
red = 255
green = 255
blue = 255

[colors.b]
red = 0
green = 0
blue = 0
"""


def top_level_name(node: ast.AST) -> str:
    """Return the top-level package an import statement names."""
    if isinstance(node, ast.Import):
        return node.names[0].name.split('.')[0]
    assert isinstance(node, ast.ImportFrom)
    return '__future__' if node.module is None else node.module.split('.')[0]


def is_import(node: ast.AST) -> bool:
    """Return whether the node is an import statement."""
    return isinstance(node, (ast.Import, ast.ImportFrom))


def test_text_that_is_not_toml_is_refused_naming_its_source():
    """Invalid TOML raises ValueError that names where the text came from."""
    with pytest.raises(ValueError, match='dex from the console'):
        parse_sprite_toml(text='[sprite\nname = ', source_name='dex from the console')


def test_a_written_document_parses_back_to_the_same_document():
    """A static document survives write then parse unchanged."""
    text = STATIC_SPRITE_TEXT
    document = parse_sprite_toml(text=text, source_name='test')
    assert parse_sprite_toml(text=write_sprite_toml(data=document), source_name='test') == document


def test_an_animated_document_parses_back_to_the_same_document():
    """An animated document survives write then parse unchanged."""
    document = parse_sprite_toml(text=TWO_ANIMATIONS_TEXT, source_name='test')
    assert parse_sprite_toml(text=write_sprite_toml(data=document), source_name='test') == document


def test_colors_keep_the_files_order():
    """The colors come back in the order the file defined them."""
    document = parse_sprite_toml(text=COLORS_IN_ORDER_Z_A_M, source_name='test')
    written = write_sprite_toml(data=document)
    # The transparency key last: the version 1 to 2 migration declares it after the file's colors
    assert list(parse_sprite_toml(text=written, source_name='test')['colors']) == [
        'z',
        'a',
        'm',
        '█',
    ]


def test_an_animated_document_is_written_in_the_animated_layout():
    """An animated document has no pixels before its first animation."""
    document = parse_sprite_toml(text=TWO_ANIMATIONS_TEXT, source_name='test')
    written = write_sprite_toml(data=document)
    assert '[[animation]]' in written
    assert 'pixels' not in written.split('[[animation]]')[0]


def test_a_static_document_is_written_with_its_pixels_in_sprite():
    """A static document keeps pixels in [sprite] and has no animation."""
    document = parse_sprite_toml(text=STATIC_SPRITE_TEXT, source_name='test')
    written = parse_sprite_toml(text=write_sprite_toml(data=document), source_name='test')
    assert written['sprite']['pixels'] == document['sprite']['pixels']
    assert 'animation' not in written


def test_a_document_without_colors_or_transitions_gets_only_what_every_file_declares():
    """No transitions are written; the key and both color keys always are (version 2)."""
    written = write_sprite_toml(data={'sprite': {'name': 'bare'}})
    assert '[[transition]]' not in written
    assert parse_sprite_toml(text=written, source_name='test') == {
        'glitchygames': CURRENT_HEADER,
        'sprite': {'name': 'bare', **DEFAULT_COLOR_KEYS},
        'colors': {'█': KEY_ENTRY},
    }


def test_a_current_document_missing_the_key_and_color_keys_is_completed_on_write():
    """Conservative in what is written: a version 2 document gets what every file declares."""
    written = write_sprite_toml(data={'glitchygames': CURRENT_HEADER, 'sprite': {'name': 'x'}})

    assert parse_sprite_toml(text=written, source_name='test') == {
        'glitchygames': CURRENT_HEADER,
        'sprite': {'name': 'x', **DEFAULT_COLOR_KEYS},
        'colors': {'█': KEY_ENTRY},
    }


def test_the_module_imports_only_the_standard_library_and_tomlkit():
    """The module may be lifted into a pygame-free package: standard library and tomlkit only."""
    module = ast.parse(Path(sprite_toml.__file__).read_text(encoding='utf-8'))
    imported = {top_level_name(node) for node in ast.walk(module) if is_import(node)}
    # glitchygames.file_header and glitchygames.toml_text are the only other modules it may
    # import: both are standard library only. tomlkit, pure Python, is the one TOML writer (the
    # owner, 2026-11-25)
    assert imported <= set(sys.stdlib_module_names) | {'__future__', 'glitchygames', 'tomlkit'}
    glitchygames_imports = {
        node.module
        for node in ast.walk(module)
        if isinstance(node, ast.ImportFrom) and top_level_name(node) == 'glitchygames'
    }
    assert glitchygames_imports == {'glitchygames.file_header', 'glitchygames.toml_text'}


def test_the_header_module_imports_only_the_standard_library():
    """file_header is lifted with sprite_toml, so it too may import only the standard library."""
    module = ast.parse(Path(file_header.__file__).read_text(encoding='utf-8'))
    imported = {top_level_name(node) for node in ast.walk(module) if is_import(node)}
    assert imported <= set(sys.stdlib_module_names) | {'__future__'}


def test_the_toml_text_module_imports_only_the_standard_library():
    """toml_text is lifted with sprite_toml, so it too may import only the standard library."""
    module = ast.parse(Path(toml_text.__file__).read_text(encoding='utf-8'))
    imported = {top_level_name(node) for node in ast.walk(module) if is_import(node)}
    assert imported <= set(sys.stdlib_module_names) | {'__future__'}


def test_the_tags_key_matches_the_engines():
    """The local constant (the module may not import the engine) equals the engine's."""
    assert sprite_toml.TAGS_KEY == tags.TAGS_KEY


def animated_document():
    """Return a fresh parsed animated document to damage."""
    return parse_sprite_toml(text=TWO_ANIMATIONS_TEXT, source_name='test')


def with_value(document, path, value):
    """Set a value at a path of keys and list indexes in the document, and return the document."""
    node = document
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = value
    return document


@pytest.mark.parametrize(
    ('path', 'unknown_key_path'),
    [
        (('sprite', 'unknown_key'), 'sprite.unknown_key'),
        (('animation', 0, 'extra'), 'animation[0].extra'),
        (('animation', 0, 'frame', 1, 'extra'), 'animation[0].frame[1].extra'),
        (('animation', 0, 'frame', 0, 'hitbox', 'extra'), 'animation[0].frame[0].hitbox.extra'),
        (('colors', 'a', 'extra'), 'colors.a.extra'),
    ],
)
def test_a_key_the_writer_does_not_know_is_refused_naming_its_path(path, unknown_key_path):
    """An unknown key at any level raises rather than being dropped."""
    document = with_value(animated_document(), path, 1)
    with pytest.raises(ValueError, match=re.escape(f'unknown key {unknown_key_path}')):
        write_sprite_toml(data=document)


def test_an_unknown_key_in_a_static_sprite_hitbox_is_refused():
    """The static layout's [sprite.hitbox] is checked as well."""
    document = parse_sprite_toml(text=STATIC_SPRITE_TEXT, source_name='test')
    document['sprite']['hitbox']['extra'] = 1
    with pytest.raises(ValueError, match=r'unknown key sprite\.hitbox\.extra'):
        write_sprite_toml(data=document)


def test_a_document_using_every_key_the_loader_reads_round_trips_equal():
    """Every key AnimatedSprite's loaders read (the top-level [alpha] is not one) survives."""
    animated = animated_document()
    animated['sprite'].update(
        description='d', tags=['one'], frame_anchor='bottom', hitbox=dict.fromkeys(HITBOX, 1)
    )
    animated['colors']['a']['alpha'] = 10
    animated['transition'] = [{'from': 'idle', 'to': 'run', 'on': True, 'wait': 0.5}]
    for document in (animated, parse_sprite_toml(text=STATIC_SPRITE_TEXT, source_name='test')):
        written = write_sprite_toml(data=document)
        assert parse_sprite_toml(text=written, source_name='test') == document


HITBOX = ('offset_x', 'offset_y', 'width', 'height')


def test_every_problem_is_named_in_one_refusal():
    """All unknown keys are reported together."""
    document = animated_document()
    document['sprite']['extra'] = 1
    document['colors']['a']['extra'] = 1
    with pytest.raises(ValueError, match=r'sprite\.extra.*colors\.a\.extra'):
        write_sprite_toml(data=document)


OPTIONAL_KEYS_OMITTED_TEXT = """\
[sprite]

[[animation]]

[[animation.frame]]
pixels = \"\"\"
a
\"\"\"

[[animation.frame]]
frame_interval = 0.2

[colors.a]
"""


def test_keys_the_loader_treats_as_optional_are_not_added_by_a_round_trip():
    """An animation without loop and frames without frame_index come back without them."""
    document = parse_sprite_toml(text=OPTIONAL_KEYS_OMITTED_TEXT, source_name='test')
    written = parse_sprite_toml(text=write_sprite_toml(data=document), source_name='test')
    assert written == document
    assert 'loop' not in written['animation'][0]
    assert 'frame_index' not in written['animation'][0]['frame'][0]


SWATCHES_TEXT = """\
title = "root value"

[sprite]
name = "soldier"

[swatches.livery.helmet]
colors = ["h", "H"]
role = "primary"

[swatches.livery.uniform]
colors = ["u", "U"]
role = "secondary"
weights = [1, 2.5, true]
steps = [{ at = 1, to = "x" }, { at = 2, to = "y" }]

[swatches.empty]

[alpha]
blending = true
"""


def test_a_table_the_engine_does_not_own_is_written_back_as_it_is():
    """A game's own tables (Drawing Fire's swatches) and an [alpha] table survive."""
    document = parse_sprite_toml(text=SWATCHES_TEXT, source_name='test')
    written = parse_sprite_toml(text=write_sprite_toml(data=document), source_name='test')
    assert written == document
    assert written['swatches']['livery']['helmet']['colors'] == ['h', 'H']
    assert written['title'] == 'root value'


def test_a_value_the_toml_format_cannot_hold_here_is_refused():
    """Only tables, arrays, strings, numbers and booleans are written for a game's own tables."""
    with pytest.raises(TypeError, match='Cannot write'):
        write_sprite_toml(data={'sprite': {'name': 'x'}, 'extra': {'when': object()}})


def test_a_document_without_a_sprite_table_round_trips():
    """The loader accepts a file with no [sprite]; so does the writer, adding none."""
    document = parse_sprite_toml(text='[colors.a]\nred = 1\n', source_name='test')
    written = parse_sprite_toml(text=write_sprite_toml(data=document), source_name='test')
    assert written == document
    assert 'sprite' not in written


def split_documents(text):
    """Split sprite text and parse each frame's text back into its document."""
    return [
        parse_sprite_toml(text=each, source_name='split') for each in split_sprite_text(text=text)
    ]


def test_each_frame_becomes_its_own_sprite_in_animation_and_frame_order():
    """Frames are named <sprite>-<animation>-<frame>, animations in file order, frames from 0."""
    names = [document['sprite']['name'] for document in split_documents(TWO_ANIMATIONS_TEXT)]
    assert names == ['walker-idle-0', 'walker-idle-1', 'walker-run-0']


def test_a_split_frame_keeps_its_pixels_and_only_the_colors_it_uses():
    """Each frame is a static sprite with its pixels, and [colors] holds just the glyphs used."""
    first, _second, third = split_documents(TWO_ANIMATIONS_TEXT)
    assert first['sprite']['pixels'] == 'ab\nba\n'
    # The key is declared in every file, used or not
    assert set(first['colors']) == {'a', 'b', '█'}
    assert 'animation' not in first
    assert third['sprite']['pixels'] == 'aa\nbb\n'
    assert set(third['colors']) == {'a', 'b', '█'}


def test_a_frame_keeps_only_the_colors_it_uses_in_the_sources_order():
    """A glyph the frame does not use is dropped; the rest keep the source's color order."""
    text = COLORS_IN_ORDER_Z_A_M.replace('za\nm.', 'mz\nmz')
    (only,) = split_documents(text)
    # The key is declared in every file, used or not
    assert list(only['colors']) == ['z', 'm', '█']
    assert 'a' not in only['colors']


def test_a_single_frame_sprite_splits_into_itself():
    """A static sprite is one frame: its pixels, colors and sprite-level keys carry over."""
    (only,) = split_documents(STATIC_SPRITE_TEXT)
    source = parse_sprite_toml(text=STATIC_SPRITE_TEXT, source_name='test')
    assert only['sprite']['pixels'] == source['sprite']['pixels']
    assert only['sprite']['name'] == 'tiny-default-0'
    assert only['sprite']['description'] == 'a tiny\nsprite'
    assert only['sprite']['tags'] == ['one', 'two']
    assert only['sprite']['frame_anchor'] == 'bottom_center'
    assert only['sprite']['hitbox'] == source['sprite']['hitbox']
    assert only['colors'] == source['colors']


def test_a_frames_hitbox_wins_over_the_sprites_and_the_sprites_is_the_fallback():
    """The frame's own hitbox is used when it has one, else the sprite's."""
    text = TWO_ANIMATIONS_TEXT.replace(
        '[sprite]\nname = "walker"\n',
        '[sprite]\nname = "walker"\n\n[sprite.hitbox]\nwidth = 9\nheight = 9\n',
    )
    first, second, _third = split_documents(text)
    assert first['sprite']['hitbox'] == {'offset_x': 0, 'offset_y': 0, 'width': 2, 'height': 2}
    assert second['sprite']['hitbox'] == {'width': 9, 'height': 9}


def test_names_use_the_loaders_defaults_where_the_source_omits_them():
    """No sprite name is 'animated_sprite' and no animation namespace is 'default'."""
    text = '[[animation]]\n[[animation.frame]]\npixels = "a"\n[colors.a]\nred = 1\n'
    (only,) = split_documents(text)
    assert only['sprite']['name'] == 'animated_sprite-default-0'
    assert 'description' not in only['sprite']
    assert 'hitbox' not in only['sprite']


def test_a_games_own_tables_are_not_carried_into_split_frames():
    """A split frame is a new single-image sprite: [swatches] names glyphs it may not keep."""
    text = SWATCHES_TEXT.replace('name = "soldier"', 'name = "soldier"\npixels = "h"')
    (only,) = split_documents(text)
    assert 'swatches' not in only
    assert 'alpha' not in only
    assert 'title' not in only


def test_a_sprite_without_pixels_or_animations_splits_into_one_empty_sprite():
    """Like an animated frame without pixels, a static sprite without them is one empty frame."""
    (only,) = split_documents('[sprite]\nname = "empty"\n')
    assert only['sprite']['name'] == 'empty-default-0'
    assert not only['sprite']['pixels']
    assert only['colors'] == {'█': KEY_ENTRY}


def test_a_version_2_sprite_without_colors_splits_and_each_frame_declares_the_key():
    """A current-version text may omit [colors] (no upgrade adds it): its frames get the key."""
    text = (
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        '[sprite]\nname = "bare"\npixels = """\n\u2588\u2588\n"""\n'
    )
    assert 'colors' not in parse_sprite_toml(text=text, source_name='bare')

    (only,) = split_documents(text)

    assert only['sprite']['pixels'] == '\u2588\u2588\n'
    assert only['colors'] == {'\u2588': KEY_ENTRY}


def test_an_animation_with_no_frames_gives_no_sprites():
    """Only frames are split: an animation without any contributes nothing."""
    assert split_sprite_text(text='[sprite]\nname = "x"\n[[animation]]\nnamespace = "a"\n') == []


def test_a_frame_without_pixels_becomes_an_empty_sprite():
    """The loader defaults a frame's missing pixels to '', so the frame is split, not refused."""
    text = '[sprite]\nname = "x"\n[[animation]]\nnamespace = "walk"\n[[animation.frame]]\n'
    (only,) = split_documents(text)
    assert only['sprite']['name'] == 'x-walk-0'
    assert not only['sprite']['pixels']
    assert only['colors'] == {'█': KEY_ENTRY}


def test_empty_pixels_and_empty_colors_are_written_and_parse_back():
    """write_sprite_toml handles pixels = '' with an empty [colors]; it gains only the key."""
    document = {'sprite': {'name': 'x', 'pixels': ''}, 'colors': {}}
    written = parse_sprite_toml(text=write_sprite_toml(data=document), source_name='test')
    assert written['sprite']['name'] == 'x'
    assert not written['sprite']['pixels']
    assert written['colors'] == {'█': KEY_ENTRY}


@pytest.mark.parametrize('pixels', ['', 'a', 'ab\ncd', 'ab\ncd\n', '\nab', '\\\n"""'])
def test_pixels_round_trip_exactly_with_or_without_a_final_newline(pixels):
    """The text is written as given: no final newline is added to it, none is dropped."""
    static = {'sprite': {'name': 'x', 'pixels': pixels, **DEFAULT_COLOR_KEYS}}
    animated = {'sprite': DEFAULT_COLOR_KEYS, 'animation': [{'frame': [{'pixels': pixels}]}]}
    for document in (static, animated):
        complete = {'glitchygames': CURRENT_HEADER, **document, 'colors': {'█': KEY_ENTRY}}
        written = parse_sprite_toml(text=write_sprite_toml(data=complete), source_name='test')
        assert written == complete


def test_animations_with_the_same_namespace_give_frames_with_the_same_name():
    """The naming rule does not make names unique: two 'a' animations both give x-a-0."""
    frame = '[[animation.frame]]\npixels = "p"\n'
    text = f'[sprite]\nname = "x"\n[[animation]]\nnamespace = "a"\n{frame}'
    text += f'[[animation]]\nnamespace = "a"\n{frame}'
    names = [document['sprite']['name'] for document in split_documents(text)]
    assert names == ['x-a-0', 'x-a-0']


def test_animations_without_a_namespace_give_frames_named_default():
    """Both omitting the namespace is the same case: x-default-0 twice."""
    frame = '[[animation.frame]]\npixels = "p"\n'
    text = f'[sprite]\nname = "x"\n[[animation]]\n{frame}[[animation]]\n{frame}'
    names = [document['sprite']['name'] for document in split_documents(text)]
    assert names == ['x-default-0', 'x-default-0']


# Valid TOML of every shape the writer must either write back equal or refuse with ValueError
SHAPE_DOCUMENT_TEXTS = {
    'animation is an integer': 'animation = 3\n',
    'animation is a table': '[animation]\nnamespace = "a"\n',
    'animation holds an integer': 'animation = [3]\n',
    'frames are a table': '[[animation]]\n[animation.frame]\npixels = "a"\n',
    'colors is an integer': 'colors = 3\n',
    'a color is an integer': '[colors]\na = 3\n',
    'sprite is an integer': 'sprite = 3\n',
    'sprite pixels is an integer': '[sprite]\npixels = 3\n',
    'transition is an integer': 'transition = 3\n',
    'transition is a table': '[transition]\nfrom = "a"\n',
    'a boolean color value': '[colors.a]\nred = true\n',
    'a string color value': '[colors.a]\nred = "255"\n',
    'a float color value': '[colors.a]\nred = 1.5\n',
    'a string hitbox value': '[sprite.hitbox]\nwidth = "8"\n',
    'tags is a string': '[sprite]\ntags = "item"\n',
    'tags holds an integer': '[sprite]\ntags = ["a", 1]\n',
    'frame pixels is an array': '[[animation]]\n[[animation.frame]]\npixels = ["ab", "cd"]\n',
    'an integer name': '[sprite]\nname = 5\n',
    'an integer description': '[sprite]\ndescription = 5\n',
    'an integer frame anchor': '[sprite]\nframe_anchor = 5\n',
    'a date name': '[sprite]\nname = 2026-11-17\n',
    'a string frame index': '[[animation]]\n[[animation.frame]]\nframe_index = "1"\n',
    'a string loop': '[[animation]]\nloop = "yes"\n',
    'a date in a games own table': '[swatches]\nmade = 2026-11-17\n',
    'a datetime in a transition': '[[transition]]\nat = 2026-11-17T10:30:00Z\n',
    'times and datetimes in a games own table': (
        'a = 10:30:00\nb = 2026-11-17T10:30:00.5\nc = 2026-11-17T10:30:00+02:00\n'
        '[game]\nwhen = [2026-11-17, 10:30:00]\n'
    ),
    'empty containers': (
        'animation = []\ntransition = []\ncolors = {}\nsprite = {}\nother = {}\nlist = []\n'
    ),
    'an animation with an empty frame list': '[[animation]]\nframe = []\n',
    'a sprite with the Part 2 keys': (
        '[sprite]\nname = "x"\nprofile = "8-bit+"\ncolor_space = "9-bit RGB"\n'
    ),
}


@pytest.mark.parametrize(
    'text', list(SHAPE_DOCUMENT_TEXTS.values()), ids=list(SHAPE_DOCUMENT_TEXTS)
)
def test_a_parsed_document_is_written_back_equal_or_refused_with_a_value_error(text):
    """The invariant: write_sprite_toml raises ValueError or returns text parsing back equal."""
    document = parse_sprite_toml(text=text, source_name='test')
    try:
        written = write_sprite_toml(data=document)
    except ValueError:
        return
    assert parse_sprite_toml(text=written, source_name='test') == document


@pytest.mark.parametrize(
    ('text', 'field_pattern'),
    [
        ('animation = 3\n', 'animation'),
        ('[animation]\nnamespace = "a"\n', 'animation'),
        ('animation = [3]\n', r'animation\[0\]'),
        ('[[animation]]\n[animation.frame]\npixels = "a"\n', r'animation\[0\]\.frame'),
        ('colors = 3\n', 'colors'),
        ('[colors]\na = 3\n', r'colors\.a'),
        ('sprite = 3\n', 'sprite'),
        ('[sprite]\npixels = 3\n', r'sprite\.pixels'),
        ('transition = 3\n', 'transition'),
        ('[colors.a]\nred = true\n', r'colors\.a\.red'),
        ('[colors.a]\nred = "255"\n', r'colors\.a\.red'),
        ('[sprite.hitbox]\nwidth = "8"\n', r'sprite\.hitbox\.width'),
        ('[sprite]\nhitbox = 3\n', r'sprite\.hitbox'),
        ('[sprite]\ntags = "item"\n', r'sprite\.tags'),
        ('[sprite]\ntags = ["a", 1]\n', r'sprite\.tags\[1\]'),
        (
            '[[animation]]\n[[animation.frame]]\npixels = ["ab"]\n',
            r'animation\[0\]\.frame\[0\]\.pixels',
        ),
        ('[sprite]\nname = 5\n', r'sprite\.name'),
        ('[sprite]\ndescription = 5\n', r'sprite\.description'),
        ('[sprite]\nframe_anchor = 5\n', r'sprite\.frame_anchor'),
        ('[[animation]]\nloop = "yes"\n', r'animation\[0\]\.loop'),
    ],
)
def test_a_value_of_the_wrong_type_is_refused_naming_its_path(text, field_pattern):
    """Valid TOML of the wrong type or shape raises ValueError naming where, never TypeError."""
    document = parse_sprite_toml(text=text, source_name='test')
    with pytest.raises(ValueError, match=f'Cannot write the sprite document.*{field_pattern}'):
        write_sprite_toml(data=document)


def test_every_wrong_type_is_named_in_one_refusal():
    """Wrong types are reported together with the unknown keys, as one error."""
    document = {
        'sprite': {'name': 5, 'extra': 1},
        'colors': {'a': {'red': True}, 'b': 3},
    }
    with pytest.raises(ValueError, match=r'sprite\.extra.*sprite\.name.*colors\.a\.red.*colors\.b'):
        write_sprite_toml(data=document)


def test_dates_and_times_are_written_as_toml_literals_and_parse_back_equal():
    """A date, datetime or time anywhere in a games own tables survives as the same value."""
    text = SHAPE_DOCUMENT_TEXTS['times and datetimes in a games own table']
    text += '[[transition]]\nat = 2026-11-17T10:30:00Z\n'
    document = parse_sprite_toml(text=text, source_name='test')
    written = write_sprite_toml(data=document)
    assert parse_sprite_toml(text=written, source_name='test') == document
    assert 'datetime.' not in written


def test_a_version_one_files_color_keys_are_renamed_and_round_trip():
    """Version 1's profile and color_space load as color_budget and color_palette (3b)."""
    document = parse_sprite_toml(
        text=SHAPE_DOCUMENT_TEXTS['a sprite with the Part 2 keys'], source_name='test'
    )
    written = write_sprite_toml(data=document)
    assert parse_sprite_toml(text=written, source_name='test') == document
    assert 'color_budget = "8-bit+"\ncolor_palette = "9-bit RGB"' in written
    assert 'profile' not in written


def test_a_color_key_of_the_wrong_type_is_refused():
    """color_budget is a string like the other [sprite] text keys."""
    with pytest.raises(ValueError, match=r'sprite\.color_budget'):
        write_sprite_toml(data={'glitchygames': CURRENT_HEADER, 'sprite': {'color_budget': 3}})


@pytest.mark.parametrize(
    'text',
    [
        'animation = 3\n',
        '[animation]\nnamespace = "a"\n',
        'colors = 3\n',
        '[colors]\na = 3\n',
        '[sprite]\npixels = 3\n',
        '[[animation]]\nframe = 3\n',
        '[sprite]\nname = 5\n',
    ],
)
def test_text_of_the_wrong_shape_is_refused_by_split_with_a_value_error(text):
    """split_sprite_text refuses what the writer refuses, with ValueError, not AttributeError."""
    with pytest.raises(ValueError, match='Cannot split the sprite text'):
        split_sprite_text(text=text)


def test_split_refuses_text_that_is_not_toml_naming_sprite_text():
    """Split takes no source name, so the error names the generic sprite text."""
    with pytest.raises(ValueError, match='sprite text is not valid TOML'):
        split_sprite_text(text='[sprite\nname = ')


def test_frames_are_numbered_in_the_loaders_frame_index_order():
    """Frame index 1 written before frame index 0 is frame 1: the names match the loader's."""
    text = (
        '[sprite]\nname = "k-w"\n[[animation]]\nnamespace = "k"\n'
        '[[animation.frame]]\nframe_index = 1\npixels = "b"\n'
        '[[animation.frame]]\nframe_index = 0\npixels = "a"\n'
    )
    document = parse_sprite_toml(text=text, source_name='test')
    loader_order = [
        frame['pixels']
        for frame in sprite_toml.frame_tables_in_load_order(document['animation'][0]['frame'])
    ]
    split = {each['sprite']['name']: each['sprite']['pixels'] for each in split_documents(text)}
    assert loader_order == ['a', 'b']
    assert split == {f'k-w-k-{index}': pixels for index, pixels in enumerate(loader_order)}


def test_frame_tables_in_load_order_is_the_one_the_engine_uses():
    """The engine's animated module keeps the name importable and it is the same function."""
    from glitchygames.sprites import animated

    assert animated.frame_tables_in_load_order is sprite_toml.frame_tables_in_load_order


# --- Format versioning: the [glitchygames] header, no header being version 0 ---------------

HEADER_TEXT = '[glitchygames]\nkind = "sprite"\nversion = 2\n'
VERSION_ONE_HEADER_TEXT = '[glitchygames]\nkind = "sprite"\nversion = 1\n'
VERSION_ZERO_TEXT = '[sprite]\nname = "old"\npixels = """\n#\n"""\n\n[colors."#"]\nred = 1\n'


def test_the_format_constants_are_named_as_audios_are():
    """Version 2 is current and version 0 (no header) is the legacy one."""
    assert sprite_toml.CURRENT_SPRITE_FORMAT_VERSION == 2
    assert sprite_toml.LEGACY_SPRITE_FORMAT_VERSION == 0


def test_a_file_with_no_header_loads_as_it_always_did_upgraded_to_version_two():
    """Version 0: every table and value as written, upgraded to version 2.

    The header comes first, then the file's tables; the key and the color keys are added.
    """
    document = parse_sprite_toml(text=VERSION_ZERO_TEXT, source_name='old.toml')
    assert list(document) == ['glitchygames', 'sprite', 'colors']
    assert document['glitchygames'] == CURRENT_HEADER
    assert document['sprite'] == {'name': 'old', 'pixels': '#\n', **DEFAULT_COLOR_KEYS}
    assert document['colors'] == {'#': {'red': 1}, '█': KEY_ENTRY}


def test_a_version_one_header_loads():
    """A file that says version 1 parses to the same document as the version 0 file."""
    versioned = parse_sprite_toml(
        text=VERSION_ONE_HEADER_TEXT + '\n' + VERSION_ZERO_TEXT, source_name='new'
    )
    assert versioned == parse_sprite_toml(text=VERSION_ZERO_TEXT, source_name='old')


def test_a_version_two_file_loads_as_written():
    """A file at the current version is not migrated: opaque magenta stays a color of its own."""
    text = (
        HEADER_TEXT
        + '\n[sprite]\nname = "m"\ncolor_budget = "8-bit"\ncolor_palette = "NES palette"\n'
        + 'pixels = "B"\n\n[colors.B]\nred = 255\ngreen = 0\nblue = 255\n'
    )
    document = parse_sprite_toml(text=text, source_name='m.toml')
    assert document['colors'] == {'B': {'red': 255, 'green': 0, 'blue': 255}}
    assert document['sprite']['pixels'] == 'B'


@pytest.mark.parametrize(
    ('header', 'message'),
    [
        (
            'kind = "sprite"\nversion = 3',
            r'version 3 is newer than this engine reads \(version 2\); update glitchygames',
        ),
        ('kind = "sounds"\nversion = 1', r"kind must be 'sprite', got 'sounds'"),
        ('kind = "sprite"\nversion = "1"', r'version must be an integer'),
        ('kind = "sprite"\nversion = true', r'version must be an integer'),
        ('kind = "sprite"\nversion = 0', r'version 0 is not valid in a header'),
        ('kind = "sprite"', r'version must be an integer'),
    ],
)
def test_a_header_the_engine_cannot_read_is_refused_naming_the_file(header, message):
    """Each refusal raises a ValueError naming the file, so a loader never half-reads it."""
    text = f'[glitchygames]\n{header}\n\n{VERSION_ZERO_TEXT}'
    with pytest.raises(ValueError, match=f'hero.toml: .*{message}'):
        parse_sprite_toml(text=text, source_name='hero.toml')


def test_the_writer_emits_the_header_first_whatever_the_document():
    """Writers always write the current version, first, for a header-less document too."""
    written = write_sprite_toml(data={'sprite': {'name': 'x'}, 'colors': {}})
    assert written.startswith(HEADER_TEXT)
    assert written.index('[glitchygames]') < written.index('[sprite]')


def test_the_writer_puts_the_header_before_every_table_but_after_root_values():
    """A game's root value must stay above the first table header, so the header follows it."""
    written = write_sprite_toml(data={'sprite': {'name': 'x'}, 'game_setting': 3})
    assert written.startswith('game_setting = 3\n' + HEADER_TEXT)


def test_the_writer_refuses_a_header_that_is_not_a_sprite_header_or_is_newer():
    """The writer reads the document's header as the loaders do."""
    with pytest.raises(ValueError, match="kind must be 'sprite'"):
        write_sprite_toml(data={'glitchygames': {'kind': 'sounds', 'version': 1}})
    with pytest.raises(ValueError, match='newer than this engine reads'):
        write_sprite_toml(data={'glitchygames': {'kind': 'sprite', 'version': 9}})


def test_load_save_load_gives_the_same_document():
    """A round trip is identical, from a version 0 file and from a version 1 file."""
    for text in (
        VERSION_ZERO_TEXT,
        VERSION_ONE_HEADER_TEXT + '\n' + VERSION_ZERO_TEXT,
        STATIC_SPRITE_TEXT,
    ):
        loaded = parse_sprite_toml(text=text, source_name='first')
        saved = write_sprite_toml(data=loaded)
        assert parse_sprite_toml(text=saved, source_name='second') == loaded
        assert write_sprite_toml(data=loaded) == saved


def test_the_header_text_matches_what_the_writer_writes():
    """sprite_header_text is the one spelling every handwritten emitter uses."""
    assert sprite_header_text() == HEADER_TEXT + '\n'


def test_the_migration_chain_applies_each_step_in_order_up_to_the_current_version(mocker):
    """With the current version 3, a version 0 document goes 0 to 1, 1 to 2, 2 to 3."""
    applied = []

    def one_to_two(document):
        applied.append(1)
        return {**document, 'steps': [*document.get('steps', []), 'one_to_two']}

    def two_to_three(document):
        applied.append(2)
        return {**document, 'steps': [*document['steps'], 'two_to_three']}

    mocker.patch.object(sprite_toml, 'CURRENT_SPRITE_FORMAT_VERSION', 3)
    mocker.patch.object(
        sprite_toml,
        'SPRITE_FORMAT_MIGRATIONS',
        MappingProxyType({**SPRITE_FORMAT_MIGRATIONS, 1: one_to_two, 2: two_to_three}),
    )
    upgraded = upgrade_sprite_document(document={'sprite': {'name': 'x'}}, source_name='test')
    assert applied == [1, 2]
    assert upgraded['steps'] == ['one_to_two', 'two_to_three']
    assert upgraded['glitchygames'] == {'kind': 'sprite', 'version': 3}
    assert next(iter(upgraded)) == 'glitchygames'
    # A version 2 file runs only the last step
    applied.clear()
    upgrade_sprite_document(
        document={'glitchygames': {'kind': 'sprite', 'version': 2}, 'steps': []}, source_name='t'
    )
    assert applied == [2]


def test_a_converter_never_changes_the_document_it_is_given():
    """The chain is pure: the caller's document is the same after an upgrade."""
    document = {'sprite': {'name': 'x'}}
    upgrade_sprite_document(document=document, source_name='test')
    assert document == {'sprite': {'name': 'x'}}


def test_a_missing_converter_is_an_error_naming_the_version(mocker):
    """A registry gap is refused, never skipped silently."""
    mocker.patch.object(sprite_toml, 'CURRENT_SPRITE_FORMAT_VERSION', 2)
    # Only the version 0 converter is registered, so a version 1 file has no way up
    mocker.patch.object(
        sprite_toml,
        'SPRITE_FORMAT_MIGRATIONS',
        MappingProxyType({sprite_toml.LEGACY_SPRITE_FORMAT_VERSION: dict}),
    )
    with pytest.raises(ValueError, match='test: no converter from sprite format version 1'):
        upgrade_sprite_document(document={}, source_name='test')


def test_a_split_frame_carries_the_header():
    """The single-image texts split_sprite_text writes are sprite files too."""
    (only,) = split_sprite_text(text=VERSION_ZERO_TEXT)
    assert only.startswith(HEADER_TEXT)


# A sprite file in the writer's layout with comments everywhere a person puts them: above the
# file, inline, above an animation, a frame, a color and the transitions, and at the end
COMMENTED_SPRITE_TEXT = '''\
# A walker: two animations (this comment heads the file)
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "walker"  # the name the game asks for
description = """walks"""
color_budget = "Modern"
color_palette = "32-bit RGBA"

[sprite.hitbox]
offset_x = 0
offset_y = 0
width = 2
height = 2

# Idle: two frames
[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = """
ab
ba
"""

# The second idle frame blinks
[[animation.frame]]
namespace = "idle"
frame_index = 1
pixels = """
ba
ab
"""

# Run: one frame
[[animation]]
namespace = "run"
frame_interval = 0.1
loop = false

[[animation.frame]]
namespace = "run"
frame_index = 0
pixels = """
aa
bb
"""

[colors]
# White first
[colors."a"]
red = 255
green = 255
blue = 255

[colors."b"]
red = 0
green = 0
blue = 0

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0


# Transitions follow the colors
[[transition]]
from = "idle"
to = "run"
# The end of the file
'''


def comment_lines(text: str) -> list[str]:
    """Return the lines of a text holding a comment (the test texts use no '#' glyph)."""
    return [line for line in text.split('\n') if '#' in line]


def changed_lines(before: str, after: str) -> tuple[list[str], list[str]]:
    """Return the lines a save removed and the lines it added, each in order."""
    differences = list(difflib.ndiff(before.split('\n'), after.split('\n')))
    removed = [line[2:] for line in differences if line.startswith('- ')]
    added = [line[2:] for line in differences if line.startswith('+ ')]
    return removed, added


def saved_over(*, edit: Callable[[dict[str, Any]], None], text: str = COMMENTED_SPRITE_TEXT) -> str:
    """Parse the text, apply the edit to the document, save it over the text and check it.

    Returns:
        The saved text, which parses back to the edited document.

    """
    document = parse_sprite_toml(text=text, source_name='test')
    edit(document)
    saved = write_sprite_toml(data=document, original_text=text)
    assert type(saved) is str
    assert parse_sprite_toml(text=saved, source_name='saved') == document
    return saved


def test_saving_an_unchanged_document_over_its_text_keeps_every_byte():
    """No edit, no change: comments, blank lines and order all survive byte for byte."""
    assert saved_over(edit=lambda _document: None) == COMMENTED_SPRITE_TEXT


def test_a_changed_value_changes_only_its_line_and_keeps_its_inline_comment():
    """The new name replaces the old on its line; the inline comment stays on it."""

    def rename(document: dict[str, Any]) -> None:
        document['sprite']['name'] = 'runner'

    saved = saved_over(edit=rename)
    assert changed_lines(COMMENTED_SPRITE_TEXT, saved) == (
        ['name = "walker"  # the name the game asks for'],
        ['name = "runner"  # the name the game asks for'],
    )


def test_a_removed_key_removes_only_its_line():
    """Dropping the description removes its one line and nothing else."""

    def drop_description(document: dict[str, Any]) -> None:
        del document['sprite']['description']

    saved = saved_over(edit=drop_description)
    assert changed_lines(COMMENTED_SPRITE_TEXT, saved) == (['description = """walks"""'], [])


def test_a_removed_table_removes_its_lines_and_keeps_the_comment_below_it():
    """Dropping the sprite's hitbox removes its table; the animation's comment stays above it."""

    def drop_hitbox(document: dict[str, Any]) -> None:
        del document['sprite']['hitbox']

    saved = saved_over(edit=drop_hitbox)
    hitbox_table = '[sprite.hitbox]\noffset_x = 0\noffset_y = 0\nwidth = 2\nheight = 2\n\n'
    assert saved == COMMENTED_SPRITE_TEXT.replace(hitbox_table, '')
    assert comment_lines(saved) == comment_lines(COMMENTED_SPRITE_TEXT)


def test_an_added_frame_is_written_in_the_layout_and_every_comment_survives():
    """A new run frame lands after the last run frame, in the layout; nothing else moves."""

    def add_frame(document: dict[str, Any]) -> None:
        document['animation'][1]['frame'].append({
            'namespace': 'run',
            'frame_index': 1,
            'pixels': 'bb\naa\n',
        })

    saved = saved_over(edit=add_frame)
    new_frame = (
        '[[animation.frame]]\nnamespace = "run"\nframe_index = 1\npixels = """\nbb\naa\n"""\n\n'
    )
    assert saved == COMMENTED_SPRITE_TEXT.replace(
        'aa\nbb\n"""\n\n[colors]', f'aa\nbb\n"""\n\n{new_frame}[colors]'
    )
    assert comment_lines(saved) == comment_lines(COMMENTED_SPRITE_TEXT)


def test_a_removed_first_frame_keeps_the_next_frames_comment():
    """Dropping idle's first frame removes its lines; the blinking frame keeps its comment."""

    def drop_first_frame(document: dict[str, Any]) -> None:
        del document['animation'][0]['frame'][0]

    saved = saved_over(edit=drop_first_frame)
    first_frame = (
        '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\npixels = """\nab\nba\n"""\n\n'
    )
    assert saved == COMMENTED_SPRITE_TEXT.replace(first_frame, '')
    assert comment_lines(saved) == comment_lines(COMMENTED_SPRITE_TEXT)


def test_a_removed_frame_takes_its_own_comment_and_keeps_the_next_animations():
    """A frame's comment above it goes with the frame; the comment heading run stays."""

    def drop_second_frame(document: dict[str, Any]) -> None:
        del document['animation'][0]['frame'][1]

    saved = saved_over(edit=drop_second_frame)
    removed, added = changed_lines(COMMENTED_SPRITE_TEXT, saved)
    assert '# The second idle frame blinks' in removed
    assert added == []
    assert comment_lines(saved) == [
        line
        for line in comment_lines(COMMENTED_SPRITE_TEXT)
        if line != '# The second idle frame blinks'
    ]
    assert 'ab\nba\n"""\n\n# Run: one frame\n[[animation]]' in saved


def test_a_renamed_glyph_changes_its_color_header_and_pixel_rows_only():
    """Renaming a to z in [colors] and the pixels changes those lines, in place."""

    def rename_glyph(document: dict[str, Any]) -> None:
        colors = document['colors']
        document['colors'] = {
            ('z' if glyph == 'a' else glyph): color for glyph, color in colors.items()
        }
        for animation in document['animation']:
            for frame in animation['frame']:
                frame['pixels'] = frame['pixels'].replace('a', 'z')

    saved = saved_over(edit=rename_glyph)
    removed, added = changed_lines(COMMENTED_SPRITE_TEXT, saved)
    assert removed == ['ab', 'ba', 'ba', 'ab', 'aa', '[colors."a"]']
    assert added == ['zb', 'bz', 'bz', 'zb', 'zz', '[colors."z"]']
    assert comment_lines(saved) == comment_lines(COMMENTED_SPRITE_TEXT)
    assert '[colors]\n# White first\n[colors."z"]\n' in saved


def test_a_table_where_the_file_put_it_stays_there():
    """A file with [colors] above [sprite] keeps that order; the edit changes only its line."""
    sprite_part, colors_part = COMMENTED_SPRITE_TEXT.split('[colors]\n')
    colors_block, transitions_block = colors_part.split('\n\n\n')
    header_part, sprite_rest = sprite_part.split('[sprite]\n')
    colors_first = (
        f'{header_part}[colors]\n{colors_block}\n\n[sprite]\n{sprite_rest}\n{transitions_block}'
    )

    def recolor(document: dict[str, Any]) -> None:
        document['colors']['b']['red'] = 9

    saved = saved_over(edit=recolor, text=colors_first)
    assert changed_lines(colors_first, saved) == (['red = 0'], ['red = 9'])
    assert saved.index('[colors]') < saved.index('[sprite]')


def test_a_version_zero_file_gains_the_header_and_keeps_its_comments():
    """A save writes the current version: the header is added, nothing else changes."""
    version_zero = COMMENTED_SPRITE_TEXT.replace(
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n', ''
    )
    saved = saved_over(edit=lambda _document: None, text=version_zero)
    removed, added = changed_lines(version_zero, saved)
    assert removed == []
    assert added == ['[glitchygames]', 'kind = "sprite"', 'version = 2', '']
    assert comment_lines(saved) == comment_lines(COMMENTED_SPRITE_TEXT)


def test_a_static_sprite_made_animated_keeps_its_comments():
    """Pixels leave [sprite] and an animation arrives; every comment survives."""
    static_text = (
        '# A dot\n'
        '[glitchygames]\nkind = "sprite"\nversion = 1\n\n'
        '[sprite]\nname = "dot"  # one pixel\npixels = """\na\n"""\n\n'
        '# The only color\n[colors]\n[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n\n'
    )

    def animate(document: dict[str, Any]) -> None:
        pixels = document['sprite'].pop('pixels')
        document['animation'] = [{'namespace': 'idle', 'frame': [{'pixels': pixels}]}]
        document['colors'] = document.pop('colors')

    saved = saved_over(edit=animate, text=static_text)
    assert comment_lines(saved) == comment_lines(static_text)
    assert saved.index('[[animation]]') < saved.index('# The only color')


def test_a_root_value_added_to_a_file_goes_above_every_table():
    """A value of the document's root must come before the first table, or it joins it."""

    def add_setting(document: dict[str, Any]) -> None:
        document['game_setting'] = 3

    saved = saved_over(edit=add_setting)
    assert saved.startswith('# A walker: two animations (this comment heads the file)\n')
    assert saved.index('game_setting = 3') < saved.index('[glitchygames]')


def test_an_array_emptied_is_written_as_an_empty_array():
    """No frames left: the array has no tables to write, so it is an empty array value."""

    def drop_run_frames(document: dict[str, Any]) -> None:
        document['animation'][1]['frame'] = []

    saved = saved_over(edit=drop_run_frames)
    assert 'frame = []' in saved
    assert comment_lines(saved) == comment_lines(COMMENTED_SPRITE_TEXT)


def test_original_text_that_is_not_toml_is_refused():
    """The text a save starts from must be TOML; the error names it."""
    with pytest.raises(ValueError, match='the original sprite text is not valid TOML'):
        write_sprite_toml(data={'sprite': {'name': 'x'}}, original_text='[sprite\n')


def test_a_document_the_writer_refuses_is_refused_over_original_text_too():
    """Saving over a file checks the document exactly as a new file does."""
    with pytest.raises(ValueError, match=r'unknown key sprite\.extra'):
        write_sprite_toml(
            data={'sprite': {'name': 'x', 'extra': 1}}, original_text=COMMENTED_SPRITE_TEXT
        )


def test_a_file_with_no_keys_keeps_its_comments_above_the_new_file_text():
    """An empty file gives the new-file text; a comments-only file keeps them above it."""
    document = parse_sprite_toml(text=COMMENTED_SPRITE_TEXT, source_name='test')
    new_file_text = write_sprite_toml(data=document)
    assert write_sprite_toml(data=document, original_text='') == new_file_text
    assert write_sprite_toml(data=document, original_text='\n\n') == new_file_text
    assert write_sprite_toml(data=document, original_text='# draft') == (
        f'# draft\n{new_file_text}'
    )


@pytest.mark.parametrize(
    ('original_text', 'construct'),
    [
        pytest.param(
            '[sprite]\nname = "x"\n\n[colors."a"]\nred = 1\n\n[sprite.hitbox]\nwidth = 1\n',
            r'a table split across the file \(sprite\)',
            id='a table split across the file',
        ),
        pytest.param(
            '# kept?\n[sprite]\nname = "x"\nhitbox.width = 1\n',
            r'a dotted key \(sprite\.hitbox\)',
            id='a dotted key',
        ),
    ],
)
def test_a_file_the_edit_cannot_follow_is_refused_naming_the_file_and_what_it_holds(
    original_text, construct
):
    """Out-of-order tables and dotted keys: the save over them is refused, never comments lost."""
    document = parse_sprite_toml(text=original_text, source_name='test')
    document['sprite']['name'] = 'y'
    with pytest.raises(
        sprite_toml.SaveOverRefusedError, match=rf'^hand\.toml holds {construct}, which a save'
    ):
        write_sprite_toml(data=document, original_text=original_text, original_name='hand.toml')


def test_an_edit_that_would_not_parse_back_is_refused(mocker):
    """The last check: edited text that does not read back as the document is never written."""
    document = parse_sprite_toml(text=COMMENTED_SPRITE_TEXT, source_name='test')
    document['sprite']['name'] = 'runner'
    # An injected writer bug: the edit returns the file unchanged, so the name never changes
    mocker.patch.object(sprite_toml, '_edited_text', return_value=COMMENTED_SPRITE_TEXT)
    with pytest.raises(
        sprite_toml.SaveOverRefusedError,
        match=r'^walker\.toml: the edited text does not parse back to the sprite document',
    ):
        write_sprite_toml(
            data=document, original_text=COMMENTED_SPRITE_TEXT, original_name='walker.toml'
        )


def test_a_nan_in_a_games_table_survives_an_edit_elsewhere():
    """TOML's nan reads back as a float nan, never equal to itself: the save still goes through."""
    text = COMMENTED_SPRITE_TEXT + '\n[game]\nspeed = nan  # unset\n'

    def rename(document: dict[str, Any]) -> None:
        document['sprite']['name'] = 'runner'

    document = parse_sprite_toml(text=text, source_name='test')
    rename(document)
    saved = write_sprite_toml(data=document, original_text=text)
    assert saved == text.replace('name = "walker"', 'name = "runner"', 1)


def test_colors_without_their_own_header_are_edited_in_place():
    """[colors."a"] tables with no [colors] line above: a color edit changes only its line."""
    text = (
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        '[sprite]\nname = "x"\ncolor_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n'
        'pixels = """\nab\n"""\n\n'
        '# Two colors\n[colors."a"]\nred = 1\ngreen = 1\nblue = 1\n\n'
        '[colors."b"]\nred = 2\ngreen = 2\nblue = 2\n\n' + KEY_TEXT
    )

    def recolor(document: dict[str, Any]) -> None:
        document['colors']['b']['green'] = 7

    saved = saved_over(edit=recolor, text=text)
    assert saved == text.replace('green = 2', 'green = 7')


def test_a_new_color_lands_after_the_one_the_document_puts_before_it():
    """A glyph added between two others is written there, in the layout, the rest unchanged."""

    def add_color(document: dict[str, Any]) -> None:
        colors = document['colors']
        document['colors'] = {
            'a': colors['a'],
            'c': {'red': 1, 'green': 2, 'blue': 3},
            'b': colors['b'],
            '█': colors['█'],
        }

    saved = saved_over(edit=add_color)
    assert saved == COMMENTED_SPRITE_TEXT.replace(
        'blue = 255\n\n[colors."b"]',
        'blue = 255\n\n[colors."c"]\nred = 1\ngreen = 2\nblue = 3\n\n[colors."b"]',
    )


def test_a_frame_added_first_puts_the_layouts_gap_before_the_old_first():
    """A new first frame: the old first frame follows it after a blank line, as the layout has."""

    def add_first_frame(document: dict[str, Any]) -> None:
        document['animation'][1]['frame'].insert(0, {'namespace': 'run', 'pixels': 'bb\nbb\n'})

    saved = saved_over(edit=add_first_frame)
    assert saved == COMMENTED_SPRITE_TEXT.replace(
        'loop = false\n\n[[animation.frame]]\nnamespace = "run"\nframe_index = 0',
        'loop = false\n\n[[animation.frame]]\nnamespace = "run"\npixels = """\nbb\nbb\n"""\n\n'
        '[[animation.frame]]\nnamespace = "run"\nframe_index = 0',
    )


def test_a_removed_first_key_lets_the_next_key_open_the_table():
    """Dropping a table's first key: the next one takes its place, no blank line opened above."""
    tail = 'color_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n\n' + KEY_TEXT
    text = (
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        f'[sprite]\nname = "x"\n\n# the description\ndescription = "d"\n{tail}'
    )

    def drop_name(document: dict[str, Any]) -> None:
        del document['sprite']['name']

    saved = saved_over(edit=drop_name, text=text)
    assert saved == (
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        f'[sprite]\n# the description\ndescription = "d"\n{tail}'
    )


def test_a_value_that_becomes_a_table_is_written_under_its_own_header():
    """A game's own value replaced by a table: the table goes after the values, keyed anew."""
    text = (
        '[glitchygames]\nkind = "sprite"\nversion = 1\n\n'
        '[sprite]\nname = "x"\n\n[game]\nspeed = 1  # pixels a frame\nlevel = 2\n'
    )

    def make_speed_a_table(document: dict[str, Any]) -> None:
        document['game']['speed'] = {'x': 1, 'y': 2}

    saved = saved_over(edit=make_speed_a_table, text=text)
    assert saved.endswith('[game]\nlevel = 2\n\n[game.speed]\nx = 1\ny = 2\n')


def test_text_to_save_over_reads_a_sprite_file_and_nothing_else(tmp_path):
    """The file's text, or None: no file, a folder, bytes that are not UTF-8, text not TOML."""
    sprite_file = tmp_path / 'sprite.toml'
    sprite_file.write_text(COMMENTED_SPRITE_TEXT, encoding='utf-8')
    assert sprite_toml.text_to_save_over(path=sprite_file) == COMMENTED_SPRITE_TEXT
    assert sprite_toml.text_to_save_over(path=tmp_path / 'missing.toml') is None
    assert sprite_toml.text_to_save_over(path=tmp_path) is None
    not_utf8 = tmp_path / 'latin1.toml'
    not_utf8.write_bytes(b'name = "\xe9"\n')
    assert sprite_toml.text_to_save_over(path=not_utf8) is None
    not_toml = tmp_path / 'broken.toml'
    not_toml.write_text('[sprite\n', encoding='utf-8')
    assert sprite_toml.text_to_save_over(path=not_toml) is None


def test_text_to_save_over_a_folder_is_none_where_opening_one_is_refused(tmp_path, mocker):
    """Windows refuses to open a folder with PermissionError (Errno 13), not IsADirectoryError."""
    mocker.patch(
        'pathlib.Path.read_text',
        autospec=True,
        side_effect=PermissionError(errno.EACCES, 'Permission denied'),
    )

    assert sprite_toml.text_to_save_over(path=tmp_path) is None


def test_text_to_save_over_a_file_it_may_not_read_says_so(tmp_path, mocker):
    """A sprite file that exists but cannot be read (locked, no permission) is an error to see."""
    sprite_file = tmp_path / 'sprite.toml'
    sprite_file.write_text(COMMENTED_SPRITE_TEXT, encoding='utf-8')
    mocker.patch(
        'pathlib.Path.read_text',
        autospec=True,
        side_effect=PermissionError(errno.EACCES, 'Permission denied'),
    )

    with pytest.raises(PermissionError):
        sprite_toml.text_to_save_over(path=sprite_file)


def test_every_color_but_the_key_removed_leaves_the_key_alone_in_colors():
    """Only the key left: it stays, with the comment above the transitions after it."""

    def drop_colors(document: dict[str, Any]) -> None:
        document['colors'] = {'█': document['colors']['█']}

    saved = saved_over(edit=drop_colors)
    assert '[colors]\n' + KEY_TEXT + '\n\n# Transitions follow the colors\n[[transition]]' in saved
    assert comment_lines(saved) == [
        line for line in comment_lines(COMMENTED_SPRITE_TEXT) if line != '# White first'
    ]


def test_colors_added_to_an_empty_colors_table_are_written_in_the_layout():
    """An empty [colors] gains a glyph and the key; the comment that ended the table follows."""
    text = (
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        '[sprite]\nname = "x"\ncolor_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n'
        'pixels = """\na\n"""\n\n[colors]\n# none yet\n'
    )

    def add_color(document: dict[str, Any]) -> None:
        document['colors']['a'] = {'red': 1, 'green': 2, 'blue': 3}
        document['colors']['█'] = KEY_ENTRY

    saved = saved_over(edit=add_color, text=text)
    assert saved == text.replace(
        '[colors]\n# none yet\n',
        '[colors]\n[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n\n' + KEY_TEXT + '# none yet\n',
    )


# Sprite format version 2, written on request (plans/2026-11-25-sprite-cleanup.md, Task 5b step 3)
VERSION_ONE_DOCUMENT = {
    'sprite': {'name': 'pair', 'profile': '8-bit+', 'pixels': '.a\nmp\n'},
    'colors': {
        '.': {'red': 255, 'green': 0, 'blue': 255},
        'a': {'red': 1, 'green': 2, 'blue': 3},
        'm': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 128},
        'p': {'red': 0, 'green': 0, 'blue': 0, 'alpha': 0},
    },
}


def test_version_two_moves_version_ones_key_onto_the_block_at_alpha_zero():
    """Opaque magenta is version 1's key on any glyph: version 2 writes it as the declared key."""
    text = sprite_toml.write_sprite_toml(data=VERSION_ONE_DOCUMENT, version=2)
    document = tomllib.loads(text)

    assert document['glitchygames'] == {'kind': 'sprite', 'version': 2}
    assert document['sprite']['pixels'] == '█a\nmp\n'
    assert document['colors']['█'] == {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0}
    assert '.' not in document['colors']


def test_version_two_keeps_translucent_magenta_and_a_non_key_alpha_zero_color():
    """Only opaque magenta was the key: a translucent one and another alpha-0 color stay."""
    colors = tomllib.loads(sprite_toml.write_sprite_toml(data=VERSION_ONE_DOCUMENT, version=2))[
        'colors'
    ]

    assert colors['m'] == {'red': 255, 'green': 0, 'blue': 255, 'alpha': 128}
    assert colors['p'] == {'red': 0, 'green': 0, 'blue': 0, 'alpha': 0}


def test_version_two_writes_both_color_keys():
    """The profile becomes color_budget; a missing color_space is the unmarked 32-bit RGBA."""
    sprite = tomllib.loads(sprite_toml.write_sprite_toml(data=VERSION_ONE_DOCUMENT, version=2))[
        'sprite'
    ]

    assert sprite['color_budget'] == '8-bit+'
    assert sprite['color_palette'] == '32-bit RGBA'
    assert 'profile' not in sprite
    assert 'color_space' not in sprite


def test_version_two_declares_the_key_with_no_pixel_using_it():
    """A sprite with no transparent pixel still declares the key; an unmarked one is Modern."""
    document = {
        'sprite': {'name': 'solid', 'pixels': 'a\n'},
        'colors': {'a': {'red': 1, 'green': 2, 'blue': 3}},
    }

    written = tomllib.loads(sprite_toml.write_sprite_toml(data=document, version=2))

    assert written['colors']['█'] == {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0}
    assert written['sprite']['color_budget'] == 'Modern'


def test_the_current_version_is_what_the_writer_writes_explicit_or_default():
    """Asking for the current version (2) gives the default text."""
    assert sprite_toml.write_sprite_toml(
        data=VERSION_ONE_DOCUMENT, version=2
    ) == sprite_toml.write_sprite_toml(data=VERSION_ONE_DOCUMENT)


@pytest.mark.parametrize(
    ('document', 'version', 'message'),
    [
        (VERSION_ONE_DOCUMENT, 3, 'cannot write sprite format version 3'),
        (VERSION_ONE_DOCUMENT, 1, 'cannot write sprite format version 1'),
    ],
    ids=['unknown version', 'an older version'],
)
def test_a_write_the_version_cannot_hold_is_refused(document, version, message):
    """Only the current version is written: a save always writes it."""
    with pytest.raises(ValueError, match=message):
        sprite_toml.write_sprite_toml(data=document, version=version)


def test_the_block_as_a_color_cannot_become_version_two():
    """A version 1 file that gives the block glyph a color cannot hold version 2's key."""
    document = {
        'sprite': {'name': 'x', 'pixels': '█\n'},
        'colors': {'█': {'red': 1, 'green': 2, 'blue': 3}},
    }

    with pytest.raises(ValueError, match='the block glyph is a color here'):
        sprite_toml.write_sprite_toml(data=document, version=2)


def test_version_two_moves_the_key_onto_the_block_in_every_frame():
    """An animated document's frames have their key glyph rewritten too, frame by frame."""
    document = {
        'sprite': {'name': 'blink'},
        'animation': [
            {
                'namespace': 'blink',
                'frame_interval': 0.5,
                'loop': True,
                'frame': [
                    {'namespace': 'blink', 'frame_index': 0, 'pixels': '.a\n'},
                    {'namespace': 'blink', 'frame_index': 1, 'pixels': 'a.\n'},
                ],
            }
        ],
        'colors': {
            '.': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 255},
            'a': {'red': 1, 'green': 2, 'blue': 3},
        },
    }

    frames = tomllib.loads(sprite_toml.write_sprite_toml(data=document, version=2))['animation'][0][
        'frame'
    ]

    assert [frame['pixels'] for frame in frames] == ['█a\n', 'a█\n']


def test_version_two_conversion_leaves_what_is_not_a_table_for_the_checks_to_name():
    """A color, animation or frame that is not a table is passed through, then refused."""
    converted = sprite_toml.version_one_to_two({
        'sprite': {'name': 'x'},
        'colors': {'x': 5},
        'animation': [
            'walk',
            {'namespace': 'idle', 'frame': ['AA', {'frame_index': 0}]},
            {'namespace': 'still'},
        ],
    })

    assert converted['colors']['x'] == 5
    assert converted['animation'][0] == 'walk'
    assert converted['animation'][1]['frame'] == ['AA', {'frame_index': 0}]
    assert converted['animation'][2] == {'namespace': 'still'}
    with pytest.raises(ValueError, match='colors'):
        sprite_toml.write_sprite_toml(data={'sprite': {'name': 'x'}, 'colors': {'x': 5}}, version=2)


def test_version_two_keeps_color_keys_already_written_in_version_two_terms():
    """Color keys already in version 2's terms are kept; only missing ones are filled."""
    converted = sprite_toml.version_one_to_two({
        'sprite': {'name': 'x', 'color_budget': '8-bit', 'color_palette': 'NES palette'}
    })

    assert (converted['sprite']['color_budget'], converted['sprite']['color_palette']) == (
        '8-bit',
        'NES palette',
    )


# A version 2 document with a transparent pixel, a color and opaque magenta under its own glyph
def _version_two_document(*, colors: dict[str, Any]) -> dict[str, Any]:
    """Return a version 2 static sprite (█aM) and an animation frame (M█a) with these colors.

    Returns:
        dict[str, Any]: The document.

    """
    return {
        'glitchygames': dict(CURRENT_HEADER),
        'sprite': {'name': 'reply', 'pixels': '█aM\n'},
        'animation': [{'namespace': 'idle', 'frame': [{'frame_index': 0, 'pixels': 'M█a\n'}]}],
        'colors': colors,
    }


COLOR_A = {'red': 10, 'green': 20, 'blue': 30}
OPAQUE_MAGENTA = {'red': 255, 'green': 0, 'blue': 255}


def test_a_declared_key_needs_no_repair_and_opaque_magenta_stays_a_color():
    """The key as written is left alone, and so is opaque magenta under another glyph."""
    document = _version_two_document(colors={'a': COLOR_A, 'M': OPAQUE_MAGENTA, '█': KEY_ENTRY})

    repaired, repairs = sprite_toml.transparency_key_repairs(document=document)

    assert repairs == ()
    assert repaired == document


def test_a_missing_key_is_declared_and_reported():
    """No [colors."█"]: the key is added, and the repair says so."""
    document = _version_two_document(colors={'a': COLOR_A, 'M': OPAQUE_MAGENTA})

    repaired, repairs = sprite_toml.transparency_key_repairs(document=document)

    assert repaired['colors'] == {'a': COLOR_A, 'M': OPAQUE_MAGENTA, '█': KEY_ENTRY}
    assert repairs == ('no [colors."█"]: declared the transparency key',)
    assert 'colors' in document
    assert '█' not in document['colors']


@pytest.mark.parametrize(
    'block_entry',
    [
        {'red': 255, 'green': 0, 'blue': 255},
        {'red': 255, 'green': 0, 'blue': 255, 'alpha': 255},
        {'red': 255, 'green': 0, 'blue': 255, 'alpha': 128},
        {'red': 0, 'green': 0, 'blue': 0, 'alpha': 0},
    ],
    ids=['magenta, no alpha', 'opaque magenta', 'translucent magenta', 'black at alpha 0'],
)
def test_a_block_meant_as_the_key_becomes_the_key(block_entry):
    """Magenta on the block (versions 0 and 1 wrote the key so) or an invisible block is the key."""
    document = _version_two_document(colors={'a': COLOR_A, '█': block_entry})

    repaired, repairs = sprite_toml.transparency_key_repairs(document=document)

    assert repaired['colors']['█'] == KEY_ENTRY
    assert repaired['sprite']['pixels'] == '█aM\n'
    (repair,) = repairs
    assert repair.startswith('colors.█ was ')
    assert repair.endswith('made it the transparency key')


def test_a_block_drawn_as_a_color_moves_to_a_free_glyph():
    """A visible color on the block keeps drawing: it moves to an unused glyph, every row too."""
    red = {'red': 200, 'green': 0, 'blue': 0}
    document = _version_two_document(colors={'a': COLOR_A, 'M': OPAQUE_MAGENTA, '█': red})

    repaired, repairs = sprite_toml.transparency_key_repairs(document=document)

    moved_to = next(glyph for glyph, entry in repaired['colors'].items() if entry == red)
    assert moved_to not in {'a', 'M', '█'}
    assert repaired['colors']['█'] == KEY_ENTRY
    assert repaired['sprite']['pixels'] == f'{moved_to}aM\n'
    assert repaired['animation'][0]['frame'][0]['pixels'] == f'M{moved_to}a\n'
    assert repairs == (f'colors.█ was a color (200, 0, 0); moved it to {moved_to!r}',)


def test_what_is_not_a_table_is_left_for_the_checks_to_name():
    """A [colors] or a block entry that is not a table is not repaired: the schema refuses it."""
    not_a_table = {'sprite': {'name': 'x'}, 'colors': 5}
    block_not_a_table = {'sprite': {'name': 'x'}, 'colors': {'█': 5}}

    assert sprite_toml.transparency_key_repairs(document=not_a_table) == (not_a_table, ())
    assert sprite_toml.transparency_key_repairs(document=block_not_a_table) == (
        block_not_a_table,
        (),
    )


def test_a_written_document_with_its_block_drawn_as_a_color_needs_no_repair_on_load():
    """Conservative in what we send: the writer applies the same repair, silently."""
    red = {'red': 200, 'green': 0, 'blue': 0}
    document = _version_two_document(colors={'a': COLOR_A, '█': red})

    written = parse_sprite_toml(text=write_sprite_toml(data=document), source_name='written')

    assert written['colors']['█'] == KEY_ENTRY
    assert sprite_toml.transparency_key_repairs(document=written)[1] == ()


def test_a_moved_color_skips_what_is_not_a_pixel_block():
    """Frames, animations and pixels that are not what the loader reads are passed through."""
    red = {'red': 200, 'green': 0, 'blue': 0}
    document = {
        'glitchygames': dict(CURRENT_HEADER),
        'sprite': {'name': 'x', 'pixels': 5},
        'animation': ['walk', {'namespace': 'idle', 'frame': ['A', {'pixels': 7}, {}]}, {}],
        'colors': {'█': red},
    }

    repaired, repairs = sprite_toml.transparency_key_repairs(document=document)

    assert repaired['colors'] == {'a': red, '█': KEY_ENTRY}
    assert repaired['sprite'] == {'name': 'x', 'pixels': 5}
    assert repaired['animation'] == document['animation']
    assert repairs == ("colors.█ was a color (200, 0, 0); moved it to 'a'",)
    assert sprite_toml.transparency_key_repairs(
        document={'colors': {'█': red}, 'animation': {'not': 'a list'}}
    )[0]['colors'] == {'a': red, '█': KEY_ENTRY}


def test_a_color_with_no_free_glyph_to_move_to_is_left_for_the_checks():
    """Every glyph a color could move to is in use: nothing is repaired, the schema refuses."""
    red = {'red': 200, 'green': 0, 'blue': 0}
    document = {
        'sprite': {'name': 'x', 'pixels': sprite_toml.GLYPHS_FOR_A_MOVED_COLOR + '\n'},
        'colors': {'█': red},
    }

    assert sprite_toml.transparency_key_repairs(document=document) == (document, ())


# ── The one reader's repairs of a reply's text and colors (parse_sprite_toml_with_repairs) ──
# Liberal in what we accept (plans/2026-11-25-sprite-cleanup.md): a duplicate key and a color
# written as one string or list are repaired and reported; the strict reader refuses both

DUPLICATE_KEY_TEXT = '''\
[sprite]
name = "first"
name = "second"
pixels = """
a=
"""

[colors."a"]
red = 1
green = 2
blue = 3
red = 9

[colors."="]
red = 4
green = 5
blue = 6
'''


def test_a_duplicate_key_is_repaired_keeping_the_last_and_reported():
    """The earlier line of a key given twice in one table goes; each repair names the table."""
    document, text_repairs, palette_repairs = sprite_toml.parse_sprite_toml_with_repairs(
        text=DUPLICATE_KEY_TEXT, source_name='the reply'
    )

    assert document['sprite']['name'] == 'second'
    assert document['colors']['a']['red'] == 9
    assert text_repairs == (
        "[sprite]: 'name' was given twice; kept the last",
        """[colors."a"]: 'red' was given twice; kept the last""",
    )
    assert palette_repairs == ()


def test_the_strict_reader_still_refuses_a_duplicate_key():
    """A shipped file is read strictly: the repair is the loader's only."""
    with pytest.raises(ValueError, match='the file is not valid TOML'):
        parse_sprite_toml(text=DUPLICATE_KEY_TEXT, source_name='the file')


def test_keys_repeated_in_each_table_of_an_array_are_not_duplicates():
    """Every [[animation.frame]] is its own table, so each frame's keys are its own."""
    text = (
        '[[animation]]\nnamespace = "idle"\nframe_interval = 0.5\nloop = true\n\n'
        '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\npixels = """\na\n"""\n\n'
        '[[animation.frame]]\nnamespace = "idle"\nframe_index = 1\npixels = """\na\n"""\n'
        'frame_index = 1\n\n'
        '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n'
    )

    document, text_repairs, _ = sprite_toml.parse_sprite_toml_with_repairs(
        text=text, source_name='the reply'
    )

    frames = document['animation'][0]['frame']
    assert [frame['frame_index'] for frame in frames] == [0, 1]
    assert text_repairs == ("[[animation.frame]]: 'frame_index' was given twice; kept the last",)


def test_a_duplicate_multiline_value_goes_whole():
    """An earlier pixels block given twice is removed with every line of its string."""
    text = (
        '[sprite]\nname = "x"\npixels = """\naa\naa\n"""\npixels = """\na\n"""\n\n'
        '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n'
    )

    document, text_repairs, _ = sprite_toml.parse_sprite_toml_with_repairs(
        text=text, source_name='the reply'
    )

    assert document['sprite']['pixels'] == 'a\n'
    assert text_repairs == ("[sprite]: 'pixels' was given twice; kept the last",)


def test_text_still_not_toml_after_the_repair_is_refused_with_its_error():
    """Only duplicate keys are repaired: anything else that is not TOML is refused, quoted."""
    with pytest.raises(ValueError, match=r'the reply is not valid TOML: .*line 2'):
        sprite_toml.parse_sprite_toml_with_repairs(
            text='[sprite]\nname = "x" oops\n', source_name='the reply'
        )


def test_a_duplicate_key_beside_another_fault_is_refused_with_the_first_error():
    """Removing the duplicate does not make an unclosed string TOML: the text's own error is quoted.

    The unclosed pixels string runs to the end of the text, so the earlier duplicate goes whole.
    """
    text = '[sprite]\nname = "a"\nname = "b"\npixels = """\nab\n'

    with pytest.raises(ValueError, match=r'the reply is not valid TOML: Cannot overwrite a value'):
        sprite_toml.parse_sprite_toml_with_repairs(text=text, source_name='the reply')


@pytest.mark.parametrize(
    ('entry', 'repaired', 'repair'),
    [
        (
            {'red': '255, 128, 0'},
            {'red': 255, 'green': 128, 'blue': 0},
            "colors.a: red was '255, 128, 0'; split into red, green and blue",
        ),
        (
            {'red': [10, 20, 30]},
            {'red': 10, 'green': 20, 'blue': 30},
            'colors.a: red was [10, 20, 30]; split into red, green and blue',
        ),
        (
            {'red': [10, 20, 30, 40]},
            {'red': 10, 'green': 20, 'blue': 30, 'alpha': 40},
            'colors.a: red was [10, 20, 30, 40]; split into red, green, blue and alpha',
        ),
        (
            {'red': 1, 'green': '2', 'blue': [3], 'alpha': 128},
            {'red': 1, 'green': 2, 'blue': 3, 'alpha': 128},
            "colors.a: green was '2'; read as 2; colors.a: blue was [3]; read as 3",
        ),
    ],
    ids=['comma string', 'list', 'list with alpha', 'one value each, alpha kept'],
)
def test_a_color_written_as_one_string_or_list_is_split_and_reported(entry, repaired, repair):
    """Each channel ends up its own integer field; other keys (alpha) are kept as they are."""
    document, repairs = sprite_toml.color_form_repairs(document={'colors': {'a': entry}})

    assert document == {'colors': {'a': repaired}}
    assert '; '.join(repairs) == repair


def test_a_color_already_in_fields_is_not_repaired():
    """A document needing nothing comes back as it was, with no repairs."""
    document = {'colors': {'a': {'red': 1, 'green': 2, 'blue': 3}}}

    assert sprite_toml.color_form_repairs(document=document) == (document, ())


@pytest.mark.parametrize(
    'document',
    [
        {'colors': {'a': {'red': 'bright, red, please', 'green': 0, 'blue': 0}}},
        # Two numbers in red are not a whole color: guessing green would invent a channel
        {'colors': {'a': {'red': '10, 20'}}},
        {'colors': {'a': {'red': [10, 'twenty', 30]}}},
        {'colors': {'a': 'red'}},
        {'colors': 'none'},
        {'sprite': {'name': 'no colors'}},
    ],
    ids=[
        'words',
        'two numbers',
        'a word in a list',
        'entry not a table',
        'colors not a table',
        'no colors',
    ],
)
def test_what_is_not_a_color_written_in_one_field_is_left_for_the_schema(document):
    """Nothing is guessed: the document comes back unchanged, so validation names what's wrong."""
    assert sprite_toml.color_form_repairs(document=document) == (document, ())


def test_color_repairs_run_before_a_version_one_reply_is_upgraded():
    """A version 1 reply's magenta written as one string is the key once split, as in version 1."""
    text = (
        '[glitchygames]\nkind = "sprite"\nversion = 1\n\n[sprite]\nname = "x"\n'
        'pixels = """\n█a\n"""\n\n[colors."█"]\nred = "255, 0, 255"\n\n'
        '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n'
    )

    document, _, palette_repairs = sprite_toml.parse_sprite_toml_with_repairs(
        text=text, source_name='the reply'
    )

    assert document['colors']['█'] == KEY_ENTRY
    assert palette_repairs == ("colors.█: red was '255, 0, 255'; split into red, green and blue",)


# Pixel strings an AI reply wrote with escaped newlines: one row each side of the escape
ESCAPED_ROW_BREAK = 'ab\\ncd'
DOUBLE_ESCAPED_ROW_BREAK = 'ab\\\\ncd'


@pytest.mark.parametrize(
    ('pixels', 'repair'),
    [
        (ESCAPED_ROW_BREAK, 'sprite.pixels: escaped newlines read as row breaks'),
        (DOUBLE_ESCAPED_ROW_BREAK, 'sprite.pixels: escaped newlines read as row breaks'),
        ('ab\\ncd\\n', 'sprite.pixels: escaped newlines read as row breaks'),
    ],
    ids=['escaped', 'escaped twice', 'several'],
)
def test_escaped_newlines_in_sprite_pixels_become_row_breaks_and_are_reported(pixels, repair):
    r"""A reply's pixels written as one line with \n between rows read as the rows meant."""
    document, repairs = sprite_toml.escaped_newline_repairs(
        document={'sprite': {'name': 'x', 'pixels': pixels}}
    )

    assert document['sprite']['pixels'].split('\n')[:2] == ['ab', 'cd']
    assert '\\' not in document['sprite']['pixels']
    assert repairs == (repair,)


def test_escaped_newlines_in_animation_frames_become_row_breaks_naming_each_frame():
    """Each frame's pixels are repaired on their own, and the caller's document is unchanged."""
    source = {
        'animation': [
            {'namespace': 'walk', 'frame': [{'pixels': 'ab\ncd'}, {'pixels': ESCAPED_ROW_BREAK}]}
        ]
    }

    document, repairs = sprite_toml.escaped_newline_repairs(document=source)

    assert document['animation'][0]['frame'] == [{'pixels': 'ab\ncd'}, {'pixels': 'ab\ncd'}]
    assert repairs == ('animation[0].frame[1].pixels: escaped newlines read as row breaks',)
    assert source['animation'][0]['frame'][1]['pixels'] == ESCAPED_ROW_BREAK


@pytest.mark.parametrize(
    'document',
    [
        {'sprite': {'pixels': 'ab\ncd\n'}},
        {'sprite': {'pixels': ''}},
        {'sprite': {'pixels': 7}},
        {'sprite': 'not a table'},
        {'animation': 'not a list'},
        {'animation': [{'frame': 'not a list'}, 'not a table', {'frame': [None]}]},
        {},
    ],
    ids=[
        'real newlines',
        'empty pixels',
        'not text',
        'sprite not a table',
        'animation not a list',
        'odd frames',
        'empty',
    ],
)
def test_a_document_without_escaped_newlines_comes_back_as_it_was(document):
    """Nothing to repair, or nothing it can read: unchanged, left for the schema to refuse."""
    assert sprite_toml.escaped_newline_repairs(document=document) == (document, ())


def test_the_loader_repairs_escaped_newlines_and_reports_them_with_the_text_repairs():
    """parse_sprite_toml_with_repairs, the one reader every load goes through, applies it."""
    text = '[sprite]\nname = "reply"\npixels = "ab\\\\ncd"\n[colors.a]\nred = 1\n'

    document, text_repairs, _color_repairs = sprite_toml.parse_sprite_toml_with_repairs(
        text=text, source_name='the AI response'
    )

    assert document['sprite']['pixels'] == 'ab\ncd'
    assert text_repairs == ('sprite.pixels: escaped newlines read as row breaks',)
