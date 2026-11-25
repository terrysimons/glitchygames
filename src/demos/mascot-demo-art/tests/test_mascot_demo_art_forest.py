"""The forest's generators rebuild the demo's forest sprite files, and the pieces keep their rules.

Each forest piece (``mascot_demo_art.forest``) is drawn in this process and its file must equal
the one the demo ships (``src/demos/mascot-demo/src/mascot_demo/sprites/forest/<piece>.toml``).
The backdrop fills the forest's 320x180 native pixels, opaque, its night shading baked in, and is
a clearing seen in three-quarter view: a high tree line, the floor below it most of the picture.
The pieces the light may reach are stored flat (a base color and edges no lighter on one side
than another, the key), so the light gives them their shape. Every color is one of the NES
palette's, the 8-bit+ profile's (the NES's 64-color master palette) own colors as the engine
lists them. The build's command line,
run as ``python -m``, is tested in test_mascot_demo_art_entry_points.py.
"""

from __future__ import annotations

from pathlib import Path

import pydantic
import pytest

from glitchygames.color.palette import NES, ColorPalette
from glitchygames.exit_codes import ExitCode
from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH
from glitchygames.sprites.sprite_toml import parse_sprite_toml
from mascot_demo_art import demo_files
from mascot_demo_art.forest import build
from mascot_demo_art.forest.backdrop import tree_line_row
from mascot_demo_art.forest.build import ForestSpriteError, piece_sprite_text
from mascot_demo_art.forest.pieces import (
    FOREST_PIECES,
    ForestLayer,
    ForestPiece,
    PieceArt,
    PieceCanvas,
)

# src/demos/mascot-demo-art/tests/ -> the repository and the demo's forest sprites
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
FOREST_SPRITES_DIRECTORY = (
    REPOSITORY_ROOT / 'src' / 'demos' / 'mascot-demo' / 'src' / 'mascot_demo' / 'sprites' / 'forest'
)
# The forest's native size (the design, 5.1): the backdrop fills it
NATIVE_WIDTH = 320
NATIVE_HEIGHT = 180
# A flat piece's colors: at most its base, a darker and a lighter edge, and the transparency key
FLAT_PIECE_MAXIMUM_COLORS = 4
# The three-quarter view (the design, 5.1 and 6): the tree line's mean row across the backdrop is
# high, rows 36 to 54, never above row 10 (an 800x480 window shows only the central 266x160), and
# the floor below it covers at least 70% of the backdrop
TREE_LINE_MEAN_ROWS = (36, 54)
TREE_LINE_HIGHEST_ROW = 10
FLOOR_LEAST_SHARE = 0.70
# The four directions a rim pixel can face: (step, its opposite)
OPPOSITE_STEPS = (((0, -1), (0, 1)), ((-1, 0), (1, 0)))
MAGENTA = (255, 0, 255)
PIECE_NAMES = [piece.name for piece in FOREST_PIECES]


def piece_document(*, piece: ForestPiece) -> dict:
    """Return a piece's committed sprite file, parsed.

    Returns:
        The document.

    """
    path = FOREST_SPRITES_DIRECTORY / f'{piece.name}.toml'
    return parse_sprite_toml(text=path.read_text(encoding='utf-8'), source_name=str(path))


def piece_rows(*, piece: ForestPiece) -> list[str]:
    """Return a piece's committed pixel rows.

    Returns:
        The rows, top to bottom.

    """
    return piece_document(piece=piece)['sprite']['pixels'].strip('\n').split('\n')


def named_piece(*, name: str) -> ForestPiece:
    """Return the forest piece of this name.

    Returns:
        The piece.

    """
    return next(piece for piece in FOREST_PIECES if piece.name == name)


@pytest.mark.parametrize('piece', FOREST_PIECES, ids=PIECE_NAMES)
def test_every_forest_piece_regenerates_its_committed_file(piece):
    """Drawing a piece gives its committed file, character for character."""
    committed = (demo_files.forest_sprites_directory() / f'{piece.name}.toml').read_text(
        encoding='utf-8'
    )

    assert piece_sprite_text(piece=piece) == committed


def test_the_forest_sprites_directory_is_beside_the_owls_sprites():
    """The forest's files are ``sprites/forest/`` in the demo of the checkout the tools run in."""
    demo = demo_files.demo_directory()

    assert demo_files.forest_sprites_directory() == FOREST_SPRITES_DIRECTORY
    assert demo_files.forest_sprites_directory(demo=demo) == (
        demo_files.sprites_directory(demo=demo) / 'forest'
    )


def test_the_backdrop_fills_the_native_forest():
    """The backdrop is 320x180 and every pixel is opaque: no key, no translucent color."""
    backdrop = named_piece(name='backdrop')
    rows = piece_rows(piece=backdrop)
    colors = piece_document(piece=backdrop)['colors']

    assert (backdrop.width, backdrop.height) == (NATIVE_WIDTH, NATIVE_HEIGHT)
    assert len(rows) == NATIVE_HEIGHT
    assert {len(row) for row in rows} == {NATIVE_WIDTH}
    used = set(''.join(rows))
    assert TRANSPARENCY_KEY_GLYPH not in used
    assert all(
        (colors[glyph]['red'], colors[glyph]['green'], colors[glyph]['blue']) != MAGENTA
        and 'alpha' not in colors[glyph]
        for glyph in used
    )


@pytest.mark.parametrize(
    'piece', [piece for piece in FOREST_PIECES if piece.lit_in_mode_a], ids=lambda piece: piece.name
)
def test_lit_pieces_are_stored_flat(piece):
    """A lit piece holds at most its base, a darker and a lighter edge, and the key."""
    rows = piece_rows(piece=piece)
    colors = piece_document(piece=piece)['colors']

    assert len(rows) == piece.height
    assert {len(row) for row in rows} == {piece.width}
    assert len(set(''.join(rows)) | {TRANSPARENCY_KEY_GLYPH}) <= FLAT_PIECE_MAXIMUM_COLORS
    assert len(colors) <= FLAT_PIECE_MAXIMUM_COLORS


@pytest.mark.parametrize(
    'piece', [piece for piece in FOREST_PIECES if piece.lit_in_mode_a], ids=lambda piece: piece.name
)
def test_lit_pieces_carry_no_light_direction_in_their_edges(piece):
    """A lit piece's top and bottom rims use the same glyphs, and so do its left and right.

    A rim pixel faces a direction when the pixel that way is the key (or past the piece). Baked
    light (a lighter top edge, a darker underside) shows as a glyph on one side only.
    """
    rows = piece_rows(piece=piece)
    key = TRANSPARENCY_KEY_GLYPH

    def glyph_at(x: int, y: int) -> str:
        inside = 0 <= y < len(rows) and 0 <= x < len(rows[y])
        return rows[y][x] if inside else key

    for step, opposite in OPPOSITE_STEPS:
        facing = {
            glyph
            for y, row in enumerate(rows)
            for x, glyph in enumerate(row)
            if glyph != key and glyph_at(x + step[0], y + step[1]) == key
        }
        facing_away = {
            glyph
            for y, row in enumerate(rows)
            for x, glyph in enumerate(row)
            if glyph != key and glyph_at(x + opposite[0], y + opposite[1]) == key
        }
        assert facing == facing_away, (step, facing, facing_away)


def test_the_backdrop_is_a_clearing_seen_from_above_at_an_angle():
    """The tree line is high and the floor below it covers most of the backdrop.

    Three-quarter view (the owner's decision, design section 6): the mean tree-line row is within
    rows 36 to 54, no column's above row 10, and at least 70% of the pixels are floor.
    """
    lines = [tree_line_row(x=x) for x in range(NATIVE_WIDTH)]
    floor_pixels = sum(NATIVE_HEIGHT - line for line in lines)

    assert TREE_LINE_MEAN_ROWS[0] <= sum(lines) / len(lines) <= TREE_LINE_MEAN_ROWS[1]
    assert min(lines) > TREE_LINE_HIGHEST_ROW
    assert floor_pixels / (NATIVE_WIDTH * NATIVE_HEIGHT) >= FLOOR_LEAST_SHARE


@pytest.mark.parametrize('piece', FOREST_PIECES, ids=PIECE_NAMES)
def test_every_piece_uses_only_the_nes_palette_and_the_key(piece):
    """Every color but the magenta key is one the engine's NES palette lists."""
    palette = ColorPalette(colors=None, filename=NES)
    nes_colors = {
        tuple(color)[:3]
        for index in range(64)
        if (color := palette.get_color(palette_index=index)) is not None
    }
    colors = piece_document(piece=piece)['colors']

    assert colors[TRANSPARENCY_KEY_GLYPH] == {'red': 255, 'green': 0, 'blue': 255}
    assert all(
        (color['red'], color['green'], color['blue']) in nes_colors
        for glyph, color in colors.items()
        if glyph != TRANSPARENCY_KEY_GLYPH
    )


@pytest.mark.parametrize('piece', FOREST_PIECES, ids=PIECE_NAMES)
def test_every_piece_declares_the_8_bit_plus_profile_and_its_name(piece):
    """Each file is the engine's version 1 sprite, ``8-bit+``, named after its piece."""
    document = piece_document(piece=piece)

    assert document['glitchygames'] == {'kind': 'sprite', 'version': 1}
    assert document['sprite']['profile'] == '8-bit+'
    assert document['sprite']['name'] == piece.name


def test_the_backdrop_is_never_lit_and_the_floor_is_lit_in_mode_a():
    """The backdrop is the backdrop layer and unlit; moss, roots and stones are the lit floor."""
    layers = {piece.name: (piece.layer, piece.lit_in_mode_a) for piece in FOREST_PIECES}

    assert layers == {
        'backdrop': (ForestLayer.BACKDROP, False),
        'moss': (ForestLayer.FLOOR, True),
        'roots': (ForestLayer.FLOOR, True),
        'stones': (ForestLayer.FLOOR, True),
    }


def test_the_floor_pieces_have_their_sizes():
    """Moss 32x12, roots 24x8, stones 8x6 (the brief's sizes)."""
    sizes = {piece.name: (piece.width, piece.height) for piece in FOREST_PIECES}

    assert sizes['moss'] == (32, 12)
    assert sizes['roots'] == (24, 8)
    assert sizes['stones'] == (8, 6)


def test_a_forest_piece_is_frozen_and_refuses_unknown_fields():
    """``ForestPiece`` is a frozen model with no extra fields and a positive size."""
    piece = named_piece(name='moss')

    assert ForestPiece.model_config.get('frozen') is True
    assert hash(piece) == hash(piece.model_copy())
    with pytest.raises(pydantic.ValidationError, match='color'):
        ForestPiece.model_validate({**piece.model_dump(), 'color': 'green'})
    with pytest.raises(pydantic.ValidationError, match='height'):
        ForestPiece.model_validate({**piece.model_dump(), 'height': 0})


def test_a_piece_with_no_drawing_is_refused():
    """A piece the forest has no drawing for is refused, not written empty."""
    unknown = ForestPiece(
        name='bramble_patch', width=8, height=8, lit_in_mode_a=True, layer=ForestLayer.MIDDLE
    )

    with pytest.raises(ForestSpriteError, match='bramble_patch: no drawing'):
        piece_sprite_text(piece=unknown)


def test_art_of_the_wrong_size_or_with_unknown_glyphs_is_refused():
    """The writer checks the drawing against its piece: its size, and every glyph has a color."""
    piece = named_piece(name='stones')
    wrong_size = PieceArt(rows=('ab',), palette=(('a', (0, 0, 0)), ('b', (0, 0, 0))))
    unknown_glyph = PieceArt(rows=tuple('z' * piece.width for _ in range(piece.height)), palette=())

    with pytest.raises(ForestSpriteError, match='stones: not 8x6'):
        build.piece_file_text(piece=piece, art=wrong_size)
    with pytest.raises(ForestSpriteError, match=r"stones: glyphs with no color: \['z'\]"):
        build.piece_file_text(piece=piece, art=unknown_glyph)


def test_art_with_more_colors_than_the_profile_allows_is_refused():
    """8-bit+ allows 64 colors a sprite, the key among them: a 65th is refused."""
    glyphs = [chr(code) for code in range(0x100, 0x100 + 64)]
    piece = ForestPiece(
        name='quilt', width=64, height=1, lit_in_mode_a=False, layer=ForestLayer.FAR
    )
    art = PieceArt(rows=(''.join(glyphs),), palette=tuple((glyph, (0, 0, 0)) for glyph in glyphs))

    with pytest.raises(ForestSpriteError, match='quilt: 65 colors'):
        build.piece_file_text(piece=piece, art=art)


def test_a_piece_canvas_draws_in_the_pieces_own_coordinates_and_crops_to_it():
    """Pixel (0, 0) is the piece's top-left; paints past the piece are cropped away."""
    piece = ForestPiece(
        name='pebble', width=5, height=3, lit_in_mode_a=True, layer=ForestLayer.FLOOR
    )
    canvas = PieceCanvas(piece=piece)

    canvas.paint(x=0, y=0, glyph='a')
    canvas.line(start=(4, 2), end=(9, 2), glyph='b')
    canvas.paint(x=-1, y=1, glyph='c')

    key = TRANSPARENCY_KEY_GLYPH
    assert canvas.rows() == ['a' + key * 4, key * 5, key * 4 + 'b']
    assert canvas.get(x=0, y=0) == 'a'
    assert canvas.get(x=5, y=2) == key


def test_the_build_writes_every_piece_into_the_output_directory(tmp_path, run_art_tool):
    """``--output-directory DIR`` writes each piece's file there, equal to the committed one."""
    exit_code, output = run_art_tool(build.main, '--output-directory', str(tmp_path))

    assert exit_code == ExitCode.SUCCESS, output
    for piece in FOREST_PIECES:
        written = tmp_path / f'{piece.name}.toml'
        assert f'wrote {written}' in output
        assert written.read_text(encoding='utf-8') == (
            FOREST_SPRITES_DIRECTORY / f'{piece.name}.toml'
        ).read_text(encoding='utf-8')


def test_the_build_outside_the_repository_is_refused(tmp_path, monkeypatch, run_art_tool):
    """With no demo above the working directory and no output directory, it exits 66."""
    monkeypatch.chdir(tmp_path)

    exit_code, output = run_art_tool(build.main)

    assert exit_code == ExitCode.MISSING_INPUT
    assert 'run the art tools from inside the glitchygames repository' in output
