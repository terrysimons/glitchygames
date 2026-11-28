"""The sprite file schema (glitchygames/sprites/sprite_file_schema.py): values checked once.

The bug it answers (2026-11-17): a sprite file whose ``frame_interval`` was text loaded without a
word, and the game crashed on its first frame, in ``AnimatedSprite.update``. Every value a sprite
file holds is checked at load now, by type and range, so a bad file fails there, naming the file
and the field.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

import pytest

from glitchygames.sprites import SpriteFactory, sprite_file_schema, sprite_toml
from glitchygames.sprites.sprite_file_schema import SpriteFileError, validate_sprite_file

if TYPE_CHECKING:
    from pathlib import Path

# The transparency key's entry, declared in every version 2 palette (rule 5)
KEY_ENTRY = dict(sprite_toml.TRANSPARENCY_KEY_ENTRY)
# A file holding every field the loaders read, each with a valid value
EVERY_FIELD: dict[str, Any] = {
    'sprite': {
        'name': 'blink',
        'description': 'two frames',
        'tags': ['test'],
        'frame_anchor': 'bottom',
        'color_budget': '8-bit',
        'color_palette': 'NES palette',
        'hitbox': {'offset_x': 0, 'offset_y': 0, 'width': 2, 'height': 2},
    },
    'animation': [
        {
            'namespace': 'blink',
            'frame_interval': 0.25,
            'loop': True,
            'frame': [
                {
                    'namespace': 'blink',
                    'frame_index': 0,
                    'frame_interval': 0.5,
                    'pixels': '#.\n.#',
                    'hitbox': {'offset_x': 0, 'offset_y': 0, 'width': 2, 'height': 2},
                },
            ],
        },
    ],
    'transition': [{'from': 'blink', 'to': 'blink', 'when': 'done'}],
    'colors': {
        '#': {'red': 255, 'green': 0, 'blue': 0},
        '.': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 128},
        '█': KEY_ENTRY,
    },
}


def _with(path: tuple[str | int, ...], value: object) -> dict[str, Any]:
    """The every-field file with one value replaced.

    Returns:
        The file's data.
    """
    data = copy.deepcopy(EVERY_FIELD)
    node: Any = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return data


def test_a_file_with_every_field_valid_passes():
    """The baseline the other tests change one value of."""
    validate_sprite_file(data=EVERY_FIELD, source_name='blink.toml')


def test_a_static_sprite_passes():
    """[sprite] pixels and colors alone: the static form."""
    validate_sprite_file(
        data={
            'sprite': {'name': 'dot', 'pixels': '#'},
            'colors': {'#': {'red': 1, 'green': 2, 'blue': 3}, '█': KEY_ENTRY},
        },
        source_name='dot.toml',
    )


def test_a_palette_without_the_key_is_refused():
    """Version 2 declares the transparency key in every palette."""
    data = _with(('colors',), {'#': {'red': 255, 'green': 0, 'blue': 0}})

    with pytest.raises(SpriteFileError, match=r'f\.toml: .*no \[colors\."█"\]'):
        validate_sprite_file(data=data, source_name='f.toml')


@pytest.mark.parametrize(
    'key',
    [
        {'red': 255, 'green': 0, 'blue': 255},
        {'red': 255, 'green': 0, 'blue': 255, 'alpha': 255},
        {'red': 0, 'green': 0, 'blue': 0, 'alpha': 0},
    ],
    ids=['no alpha', 'opaque', 'black at alpha 0'],
)
def test_a_block_glyph_that_is_not_exactly_the_key_is_refused(key):
    """The block glyph is exactly (255, 0, 255, 0): opaque magenta there is refused."""
    data = _with(('colors', '█'), key)

    with pytest.raises(SpriteFileError, match=r'colors\.█ is .*the transparency key is exactly'):
        validate_sprite_file(data=data, source_name='f.toml')


def test_a_backslash_glyph_is_refused():
    r"""In pixel text \n is always a row break (the owner, 2026-11-28), so \ is never a glyph."""
    data = _with(('colors', '\\'), {'red': 120, 'green': 60, 'blue': 20})

    with pytest.raises(SpriteFileError, match=r'f\.toml: .*backslash .*never a glyph'):
        validate_sprite_file(data=data, source_name='f.toml')


def test_opaque_magenta_on_another_glyph_and_a_transparent_color_of_its_own_pass():
    """Opaque magenta is a color in version 2, and a non-key alpha-0 color is allowed."""
    data = _with(('colors', 'B'), {'red': 255, 'green': 0, 'blue': 255, 'alpha': 255})
    data['colors']['c'] = {'red': 0, 'green': 0, 'blue': 0, 'alpha': 0}

    validate_sprite_file(data=data, source_name='f.toml')


@pytest.mark.parametrize(
    ('key', 'value', 'names'),
    [
        ('color_budget', '9-bit', 'one of 8-bit, 16-bit, 8-bit\\+, 16-bit\\+, High Color, Modern'),
        ('color_palette', 'True Color', 'one of 32-bit RGBA, 24-bit RGB'),
    ],
)
def test_a_color_key_with_an_unknown_name_is_refused(key, value, names):
    """Each color key holds one of its names, listed in the message."""
    data = _with(('sprite', key), value)

    with pytest.raises(SpriteFileError, match=rf"{key} '{value}' is not {names}"):
        validate_sprite_file(data=data, source_name='f.toml')


@pytest.mark.parametrize(
    ('old', 'new'), [('profile', 'color_budget'), ('color_space', 'color_palette')]
)
def test_version_ones_color_key_is_refused_naming_its_new_name(old, new):
    """A version 2 file using version 1's name is told the name version 2 writes."""
    data = _with(('sprite', old), '8-bit+')

    with pytest.raises(
        SpriteFileError, match=rf"sprite\.{old}: version 1's name; version 2 writes {new}"
    ):
        validate_sprite_file(data=data, source_name='f.toml')


@pytest.mark.parametrize(
    ('path', 'value'),
    [
        (('animation', 0, 'frame_interval'), 'fast'),
        (('animation', 0, 'frame_interval'), 0),
        (('animation', 0, 'frame_interval'), -0.5),
        (('animation', 0, 'frame_interval'), True),
        (('animation', 0, 'frame', 0, 'frame_interval'), 'slow'),
        (('animation', 0, 'loop'), 'false'),
        (('colors', '#', 'red'), 300),
        (('colors', '#', 'red'), 'red'),
        (('colors', '.', 'alpha'), 256),
        (('sprite', 'hitbox', 'width'), 'x'),
        (('animation', 0, 'frame', 0, 'hitbox', 'height'), 1.5),
        (('sprite', 'name'), 5),
        (('animation', 0, 'namespace'), 5),
        (('animation', 0, 'frame', 0, 'frame_index'), -1),
        (('sprite', 'tags'), 'test'),
    ],
    ids=[
        'frame_interval is text',
        'frame_interval is zero',
        'frame_interval is negative',
        'frame_interval is a boolean',
        "a frame's frame_interval is text",
        'loop is text',
        'a color channel over 255',
        'a color channel is text',
        'alpha over 255',
        'a hitbox width is text',
        'a hitbox height is fractional',
        'the name is a number',
        'a namespace is a number',
        'a frame index is negative',
        'tags is not a list',
    ],
)
def test_a_value_of_the_wrong_type_or_range_is_refused_naming_file_and_field(path, value):
    """The error names the file and the field, as a person would find it in the file."""
    with pytest.raises(SpriteFileError) as refusal:
        validate_sprite_file(data=_with(path, value), source_name='blink.toml')

    message = str(refusal.value)
    assert 'blink.toml' in message
    assert '.'.join(str(part) for part in path) in message


@pytest.mark.parametrize(
    'path',
    [('sprite', 'fram_anchor'), ('animation', 0, 'frame_intervall'), ('colors', '#', 'gren')],
    ids=['a misspelled sprite key', 'a misspelled animation key', 'a misspelled color key'],
)
def test_a_misspelled_key_inside_a_known_section_is_refused(path):
    """A typo is caught at load, not silently ignored."""
    with pytest.raises(SpriteFileError, match=path[-1]):
        validate_sprite_file(data=_with(path, 1), source_name='blink.toml')


def test_a_table_of_a_games_own_is_kept():
    """Games keep data of their own beside the sprite (Drawing Fire's swatches)."""
    data = {**copy.deepcopy(EVERY_FIELD), 'swatches': {'livery': {'helmet': {'role': 'x'}}}}

    validate_sprite_file(data=data, source_name='blink.toml')


def _leaf_paths(node: object, path: tuple[str | int, ...] = ()) -> list[tuple[str | int, ...]]:
    """Every scalar value's path in a file's data.

    Returns:
        The paths.
    """
    if isinstance(node, dict):
        return [leaf for key, value in node.items() for leaf in _leaf_paths(value, (*path, key))]
    if isinstance(node, list) and node and not isinstance(node[0], str):
        return [
            leaf for index, item in enumerate(node) for leaf in _leaf_paths(item, (*path, index))
        ]
    return [path]


@pytest.mark.parametrize(
    'path', _leaf_paths(EVERY_FIELD), ids=lambda path: '.'.join(str(part) for part in path)
)
def test_every_field_a_file_holds_is_type_checked(path):
    """The invariant over the whole class: no field takes a value of the wrong type.

    A table where a value belongs is wrong for every field, so each one must refuse it.
    """
    with pytest.raises(SpriteFileError):
        validate_sprite_file(data=_with(path, {'not': 'a value'}), source_name='blink.toml')


def test_a_sprite_whose_frame_interval_is_text_is_refused_at_load(tmp_path: Path):
    """The reported bug: it loaded, then crashed the game in update. It fails at load now."""
    sprite_file = tmp_path / 'fast.toml'
    sprite_file.write_text(
        """[sprite]
name = "blink"

[[animation]]
namespace = "blink"
frame_interval = "fast"

[[animation.frame]]
pixels = "#"

[colors."#"]
red = 255
green = 0
blue = 0
""",
        encoding='utf-8',
    )

    with pytest.raises(SpriteFileError, match=r'fast\.toml.*frame_interval'):
        SpriteFactory.load_sprite(filename=str(sprite_file))


def test_a_static_sprite_whose_color_is_text_is_refused_at_load(tmp_path: Path):
    """The static loader is checked the same way."""
    sprite_file = tmp_path / 'dot.toml'
    sprite_file.write_text(
        '[sprite]\nname = "dot"\npixels = "#"\n\n[colors."#"]\nred = "red"\ngreen = 0\nblue = 0\n',
        encoding='utf-8',
    )

    with pytest.raises(SpriteFileError, match=r'dot\.toml.*red'):
        SpriteFactory.load_sprite(filename=str(sprite_file))


def schema_keys(model: type[sprite_file_schema.BaseModel]) -> frozenset[str]:
    """Return the keys a schema section accepts, as a file spells them (aliases included).

    Returns:
        The keys.

    """
    return frozenset(field.alias or name for name, field in model.model_fields.items())


@pytest.mark.parametrize(
    ('model', 'writer_keys'),
    [
        (sprite_file_schema.SpriteFile, sprite_toml.DOCUMENT_KEYS),
        (sprite_file_schema.Sprite, sprite_toml.SPRITE_KEYS),
        (sprite_file_schema.Hitbox, frozenset(sprite_toml.HITBOX_KEYS)),
        (sprite_file_schema.Animation, sprite_toml.ANIMATION_KEYS),
        (sprite_file_schema.Frame, sprite_toml.FRAME_KEYS),
        (sprite_file_schema.Color, sprite_toml.COLOR_KEYS),
    ],
    ids=['document', 'sprite', 'hitbox', 'animation', 'frame', 'color'],
)
def test_the_schema_accepts_exactly_the_keys_the_writer_writes(model, writer_keys):
    """Each section's keys are the writer's (sprite_toml.py), so a written file always loads.

    Both ways: a key the writer writes but the schema refuses makes a file nothing can load
    (``profile`` and ``color_space``, 2026-11-18); one the schema accepts but the writer refuses
    makes a loaded sprite unsavable.
    """
    assert schema_keys(model) == writer_keys


@pytest.mark.parametrize(
    'header',
    [
        {'kind': 'sprite', 'version': 1},
        {'kind': 'sprite', 'version': 2},
    ],
)
def test_a_valid_header_passes_the_schema(header):
    """A header up to the current version is a known top-level table, not an extra one."""
    checked = validate_sprite_file(
        data={'glitchygames': header, 'colors': {'█': KEY_ENTRY}}, source_name='f.toml'
    )
    assert checked.glitchygames is not None
    assert (checked.glitchygames.kind, checked.glitchygames.version) == (
        'sprite',
        header['version'],
    )


@pytest.mark.parametrize(
    ('header', 'field'),
    [
        ({'kind': 'sounds', 'version': 1}, 'glitchygames.kind'),
        ({'kind': 'sprite', 'version': 0}, 'glitchygames.version'),
        ({'kind': 'sprite', 'version': 3}, 'glitchygames.version'),
        ({'kind': 'sprite', 'version': True}, 'glitchygames.version'),
        ({'kind': 'sprite', 'version': '1'}, 'glitchygames.version'),
        ({'kind': 'sprite', 'version': 1, 'extra': 1}, 'glitchygames.extra'),
    ],
)
def test_a_header_the_engine_cannot_read_fails_the_schema_naming_the_field(header, field):
    """A header is checked as strictly as any other table the engine reads."""
    with pytest.raises(SpriteFileError, match=f'f.toml: {field}'):
        validate_sprite_file(data={'glitchygames': header}, source_name='f.toml')
