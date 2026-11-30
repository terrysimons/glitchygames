"""Tests for scripts/flatten_sprite_shading.py: a shaded sprite's ramps become flat tones.

The owner, 2026-11-27: Bitmappy's redrawn library looks 3D (lit from the upper left, with
highlights, shadows and smooth ramps). The tool groups a sprite's colors into materials and keeps
each material's base tone and at most one shadow tone; highlights and in-between shades become the
base. Transparency, sizes, frames and the file's other values are kept.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from scripts.flatten_sprite_shading import (
    flattened_document,
    flattened_path,
    flattened_text,
    library_sprites,
    main,
)

from glitchygames.sprites import sprite_toml

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

KEY = sprite_toml.TRANSPARENCY_KEY_GLYPH


def _sprite_text(*, pixels: str, colors: dict[str, tuple[int, int, int, int]]) -> str:
    """Return a version 2 static sprite file's text with these pixel rows and colors.

    Returns:
        str: The text.

    """
    color_tables = '\n'.join(
        f'[colors."{glyph}"]\nred = {red}\ngreen = {green}\nblue = {blue}\nalpha = {alpha}\n'
        for glyph, (red, green, blue, alpha) in colors.items()
    )
    return (
        textwrap.dedent(
            """\
            [glitchygames]
            kind = "sprite"
            version = 2

            [sprite]
            name = "test"
            color_budget = "8-bit+"
            color_palette = "32-bit RGBA"
            pixels = \"\"\"
            {pixels}
            \"\"\"

            [colors]
            """
        ).format(pixels=pixels)
        + color_tables
    )


def _document(text: str) -> dict:
    return sprite_toml.parse_sprite_toml(text=text, source_name='test')


def _drawn_colors(document: dict) -> list[tuple[int, int, int, int]]:
    """Return each pixel's color, in order, with the key as (255, 0, 255, 0).

    Returns:
        list[tuple[int, int, int, int]]: The colors.

    """
    colors = document['colors']
    rows = document['sprite']['pixels'].strip('\n')
    return [
        tuple(colors[glyph].get(part, 255) for part in ('red', 'green', 'blue', 'alpha'))
        for glyph in rows.replace('\n', '')
    ]


# A red material: a highlight, a base (the most used), a mid shadow and a deep shadow
RED_RAMP = {
    KEY: (255, 0, 255, 0),
    'a': (255, 150, 140, 255),  # highlight
    'b': (200, 40, 40, 255),  # base
    'c': (150, 25, 30, 255),  # shadow
    'd': (110, 15, 25, 255),  # deeper shadow
    'o': (40, 12, 14, 255),  # outline: a near black with red in it (OKLab hue 18 degrees)
}
RED_RAMP_PIXELS = 'oooooo\noabbco\nobbbdo\nobbcco\n' + KEY * 6


def test_a_ramp_becomes_a_base_and_one_shadow():
    """The highlight becomes the base; the two shadows become one shadow; four tones become two."""
    document = flattened_document(
        document=_document(_sprite_text(pixels=RED_RAMP_PIXELS, colors=RED_RAMP))
    )

    reds = {color for color in _drawn_colors(document) if color[3] == 255 and color[0] > 50}
    assert reds == {(200, 40, 40, 255), (150, 25, 30, 255)}


def test_the_outline_is_kept_as_its_own_tone():
    """A near-black outline is not merged into a material's shadow, though its hue is red's."""
    document = flattened_document(
        document=_document(_sprite_text(pixels=RED_RAMP_PIXELS, colors=RED_RAMP))
    )

    drawn = _drawn_colors(document)
    assert drawn[:6] == [(40, 12, 14, 255)] * 6


def test_transparency_is_kept_exactly():
    """Every transparent pixel stays the key, and a translucent color keeps its alpha."""
    colors = {**RED_RAMP, 't': (200, 40, 40, 128)}
    pixels = 'oooooo\nottbco\nobbbdo\nobbcco\n' + KEY * 6
    before = _drawn_colors(_document(_sprite_text(pixels=pixels, colors=colors)))

    after = _drawn_colors(
        flattened_document(document=_document(_sprite_text(pixels=pixels, colors=colors)))
    )

    assert [color[3] for color in after] == [color[3] for color in before]
    assert (200, 40, 40, 128) in after


def test_distinct_materials_stay_distinct():
    """A green material beside the red one keeps its own base."""
    colors = {**RED_RAMP, 'g': (40, 170, 60, 255), 'h': (90, 220, 110, 255)}
    pixels = 'oooooo\noabggo\nobbbgo\nobbhgo\n' + KEY * 6

    drawn = set(
        _drawn_colors(
            flattened_document(document=_document(_sprite_text(pixels=pixels, colors=colors)))
        )
    )

    assert (40, 170, 60, 255) in drawn
    assert (200, 40, 40, 255) in drawn
    assert (90, 220, 110, 255) not in drawn


def test_merged_colors_merge_their_glyphs():
    """Each color is defined once: a color merged into another loses its glyph."""
    document = flattened_document(
        document=_document(_sprite_text(pixels=RED_RAMP_PIXELS, colors=RED_RAMP))
    )

    assert set(document['colors']) == {KEY, 'b', 'c', 'o'}


def test_the_text_is_the_same_every_run_and_reads_back():
    """The written text is the same each time and parses through the engine's reader."""
    text = _sprite_text(pixels=RED_RAMP_PIXELS, colors=RED_RAMP)

    first = flattened_text(text=text, source_name='test')
    second = flattened_text(text=text, source_name='test')

    assert first == second
    assert (
        sprite_toml.parse_sprite_toml(text=first, source_name='flattened')['sprite']['name']
        == 'test'
    )


def test_a_gradient_across_hues_keeps_its_far_hues():
    """A gradient does not chain into one material: hues are measured from the base.

    Red (OKLab hue 30) is the base; orange (40) joins it; yellow-orange (59) is 29 degrees from
    the base but 19 from orange, so only measuring from the base keeps it a material of its own.
    """
    colors = {
        KEY: (255, 0, 255, 0),
        'r': (230, 40, 20, 255),
        'o': (240, 90, 22, 255),
        'y': (245, 140, 28, 255),
    }
    pixels = 'rrrr\nrroo\nrooy\n' + KEY * 4

    drawn = set(
        _drawn_colors(
            flattened_document(document=_document(_sprite_text(pixels=pixels, colors=colors)))
        )
    )

    assert drawn == {(230, 40, 20, 255), (245, 140, 28, 255), (255, 0, 255, 0)}


def test_the_flattened_file_goes_to_the_output_directory_not_beside_the_sprite(tmp_path):
    """A flattened copy beside a library sprite would ship in Bitmappy's package: it goes apart."""
    library = tmp_path / 'library'
    library.mkdir()
    sprite_file = library / 'ramp.8-bit+.sprite.gg.toml'
    sprite_file.write_text(_sprite_text(pixels=RED_RAMP_PIXELS, colors=RED_RAMP), encoding='utf-8')
    output = tmp_path / 'comparison' / 'flattened'

    main(['--output-directory', str(output), str(sprite_file)])

    assert sorted(path.name for path in library.iterdir()) == ['ramp.8-bit+.sprite.gg.toml']
    assert [path.name for path in output.iterdir()] == ['ramp.8-bit+-flattened.sprite.gg.toml']


def test_every_library_sprite_is_flattened_by_default(tmp_path):
    """Library files are named <stem>.<budget>.sprite.gg.toml (the owner, 2026-11-27): all count."""
    for stem in ('bomb', 'sword'):
        (tmp_path / f'{stem}.8-bit+.sprite.gg.toml').write_text('', encoding='utf-8')

    assert [path.name for path in library_sprites(library=tmp_path)] == [
        'bomb.8-bit+.sprite.gg.toml',
        'sword.8-bit+.sprite.gg.toml',
    ]


def test_the_flattened_name_keeps_the_stem_and_labels_the_budget(tmp_path):
    """The flattened copy of bomb.8-bit+.sprite.gg.toml is bomb.8-bit+-flattened.sprite.gg.toml."""
    path = flattened_path(Path('library/bomb.8-bit+.sprite.gg.toml'), output_directory=tmp_path)

    assert path == tmp_path / 'bomb.8-bit+-flattened.sprite.gg.toml'
