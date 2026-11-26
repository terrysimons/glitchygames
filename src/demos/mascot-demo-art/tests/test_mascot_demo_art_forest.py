"""The forest's generators rebuild the demo's forest sprite files, and the pieces keep their rules.

Each forest piece (``mascot_demo_art.forest``) is drawn in this process and its file must equal
the one the demo ships (``src/demos/mascot-demo/src/mascot_demo/sprites/forest/<piece>.toml``).
The backdrop fills the forest's 320x180 native pixels, opaque, its night shading baked in, and is
a clearing seen in three-quarter view: a high tree line, the floor below it most of the picture.
The pieces the light may reach (in mode A or B: every piece but the backdrop) are stored flat (a
base color and edges no lighter on one side than another, the key), so the light gives them their
shape; the firefly glows instead, its body in light yellow-greens, its wings flickering on two
frames. Trees and props are seen from above at an angle too: a trunk shows its bark and a
foreshortened foot, a leaf cluster is a crown seen from above. Every color is one of the NES
palette's, the 8-bit+ profile's (the NES's 64-color master palette) own colors as the engine
lists them. The build's command line,
run as ``python -m``, is tested in test_mascot_demo_art_entry_points.py.
"""

from __future__ import annotations

import ast
import itertools
import math
from pathlib import Path

import pydantic
import pytest

from glitchygames.color.palette import NES, ColorPalette
from glitchygames.exit_codes import ExitCode
from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH
from glitchygames.sprites.sprite_toml import (
    CURRENT_SPRITE_FORMAT_VERSION,
    TRANSPARENCY_KEY_ENTRY,
    parse_sprite_toml,
)
from mascot_demo_art import demo_files
from mascot_demo_art.forest import build
from mascot_demo_art.forest.backdrop import BLACK_GLYPH, tree_line_row
from mascot_demo_art.forest.build import ForestSpriteError, piece_sprite_text
from mascot_demo_art.forest.firefly import FIREFLY_BODY_COLORS, FIREFLY_GLOW_COLORS, HALO_COLOR
from mascot_demo_art.forest.outline import (
    OUTLINE_LEAST_DISTANCE,
    OUTLINE_MOST_DISTANCE,
    color_distance,
    lab_color,
    nes_palette_colors,
    outline_color,
)
from mascot_demo_art.forest.pieces import (
    FOREST_PIECES,
    ForestLayer,
    ForestPiece,
    PieceAnimation,
    PieceArt,
    PieceCanvas,
)
from mascot_demo_art.forest.trees import FrondCurve, fern_fronds

# src/demos/mascot-demo-art/tests/ -> the repository and the demo's forest sprites
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
FOREST_SPRITES_DIRECTORY = (
    REPOSITORY_ROOT / 'src' / 'demos' / 'mascot-demo' / 'src' / 'mascot_demo' / 'sprites' / 'forest'
)
# The demo's own copy of the pieces' descriptions (it never imports the art)
DEMO_FOREST_MODULE = FOREST_SPRITES_DIRECTORY.parents[1] / 'forest.py'
# The demo's own copy of the firefly's glow colors (it never imports the art)
DEMO_FIREFLY_MODULE = FOREST_SPRITES_DIRECTORY.parents[1] / 'firefly.py'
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
# In the front third of the floor, black is at most this share of the pixels, in clusters of at
# most this many (4-connected) pixels: larger black clusters read as holes punched through the
# floor at 6x. The review's first bound, 12%, passed the round-1 floor (7.9% black, clusters up to
# 60 pixels) that showed the holes, so the share is tighter and the cluster size is pinned too
FRONT_FLOOR_BLACK_MOST_SHARE = 0.03
FRONT_FLOOR_BLACK_LARGEST_CLUSTER = 6
# The four directions a rim pixel can face: (step, its opposite)
OPPOSITE_STEPS = (((0, -1), (0, 1)), ((-1, 0), (1, 0)))
MAGENTA = (255, 0, 255)
PIECE_NAMES = [piece.name for piece in FOREST_PIECES]
# The pieces stored flat: every piece some mode lights (A, or only B: the far trunk), so every one
# but the backdrop (never lit, its shading painted in) and the firefly (it glows; its body is
# declared emissive in the demo, so the light never shades it)
# The flat pieces not rim-outlined: the fern's leaflets are a pixel wide, so a rim would turn the
# whole fern the outline color; its midribs carry the outline color instead, its leaflets the base
UNRIMMED_PIECES = frozenset({'fern'})
# A frond's arch: its midrib bows at least this many pixels off the chord from its first pixel to
# its tip
FROND_LEAST_ARCH = 1.0
FLAT_PIECES = [
    piece
    for piece in FOREST_PIECES
    if piece.layer is not ForestLayer.BACKDROP and piece.name != 'firefly'
]
# The firefly (the design's 5.2): a 5x5 sprite whose flicker animation has two frames
FIREFLY_SIZE = 5
FIREFLY_FRAME_COUNT = 2
# Its body is three pixels down the middle column (head, then the two-pixel lantern), and its
# halo the lantern's neighbors left, right and below
FIREFLY_BODY_PIXELS = 3
FIREFLY_HALO_PIXELS = 5
# CIELAB of sRGB red (255, 0, 0), D65: (L*, a*, b*)
RED_LAB = (53.24, 80.09, 67.20)
# The firefly's wings stay darker than this L*: a light gray goes near white under its light
WING_MOST_LIGHTNESS = 60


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


@pytest.mark.parametrize('piece', FLAT_PIECES, ids=lambda piece: piece.name)
def test_lit_pieces_are_stored_flat(piece):
    """A piece some mode lights holds at most its base, a darker and a lighter edge, and the key."""
    rows = piece_rows(piece=piece)
    colors = piece_document(piece=piece)['colors']

    assert len(rows) == piece.height
    assert {len(row) for row in rows} == {piece.width}
    assert len(set(''.join(rows)) | {TRANSPARENCY_KEY_GLYPH}) <= FLAT_PIECE_MAXIMUM_COLORS
    assert len(colors) <= FLAT_PIECE_MAXIMUM_COLORS


@pytest.mark.parametrize('piece', FLAT_PIECES, ids=lambda piece: piece.name)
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


def largest_cluster(*, cells: set[tuple[int, int]]) -> int:
    """Return the size of the largest 4-connected group among some pixels.

    Returns:
        Its pixel count (0 for none).

    """
    unvisited = set(cells)
    largest = 0
    while unvisited:
        stack = [unvisited.pop()]
        size = 0
        while stack:
            x, y = stack.pop()
            size += 1
            for step_x, step_y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                neighbor = (x + step_x, y + step_y)
                if neighbor in unvisited:
                    unvisited.remove(neighbor)
                    stack.append(neighbor)
        largest = max(largest, size)
    return largest


def test_the_front_of_the_floor_is_not_punched_with_black():
    """In the front third of the floor (per column, below its tree line), black is rare and small.

    At most 3% of the pixels, in no cluster larger than 6 pixels.
    """
    rows = piece_rows(piece=named_piece(name='backdrop'))
    front = {
        (x, y)
        for x in range(NATIVE_WIDTH)
        for y in range(NATIVE_HEIGHT - (NATIVE_HEIGHT - tree_line_row(x=x)) // 3, NATIVE_HEIGHT)
    }
    black = {(x, y) for x, y in front if rows[y][x] == BLACK_GLYPH}

    assert len(black) / len(front) <= FRONT_FLOOR_BLACK_MOST_SHARE
    assert largest_cluster(cells=black) <= FRONT_FLOOR_BLACK_LARGEST_CLUSTER


def lit_piece_base_and_outline(*, piece: ForestPiece) -> tuple[tuple, tuple]:
    """Return a lit piece's two colors from its file: (base, outline), the outline the darker.

    Returns:
        The two (red, green, blue) colors.

    """
    colors = [
        (color['red'], color['green'], color['blue'])
        for glyph, color in piece_document(piece=piece)['colors'].items()
        if glyph != TRANSPARENCY_KEY_GLYPH
    ]
    assert len(colors) == 2, colors
    outline, base = sorted(colors, key=lambda color: lab_color(color=color)[0])
    return base, outline


@pytest.mark.parametrize('piece', FLAT_PIECES, ids=lambda piece: piece.name)
def test_a_lit_pieces_outline_is_the_darker_nes_color_nearest_its_base(piece):
    """The outline is visibly apart and close; no darker NES color as far apart is nearer."""
    base, outline = lit_piece_base_and_outline(piece=piece)
    distance = color_distance(first=base, second=outline)
    base_lightness = lab_color(color=base)[0]

    assert lab_color(color=outline)[0] < base_lightness
    assert all(
        color_distance(first=base, second=color) >= distance
        for color in nes_palette_colors()
        if lab_color(color=color)[0] < base_lightness
        and color_distance(first=base, second=color) >= OUTLINE_LEAST_DISTANCE
    )
    assert OUTLINE_LEAST_DISTANCE <= distance <= OUTLINE_MOST_DISTANCE


@pytest.mark.parametrize(
    ('color', 'lightness'),
    [((255, 255, 255), 100.0), ((0, 0, 0), 0.0), ((119, 119, 119), 50.0), ((0, 0, 255), 32.3)],
)
def test_lab_lightness_matches_the_cielab_reference_values(color, lightness):
    """L* of white, black, mid gray (119: L* 50) and sRGB blue (L* 32.3), to 0.1."""
    assert lab_color(color=color)[0] == pytest.approx(lightness, abs=0.1)


def test_lab_color_matches_the_cielab_reference_for_red():
    """Pure sRGB red is about (53.24, 80.09, 67.20) in CIELAB: L*, a* and b* each within 0.1."""
    assert lab_color(color=(255, 0, 0)) == pytest.approx(RED_LAB, abs=0.1)


def test_the_outline_rule_picks_the_next_green_and_refuses_black():
    """(0, 168, 0)'s outline is the NES's next green down; black has nothing darker."""
    assert outline_color(base=(0, 168, 0)) == (0, 120, 0)
    with pytest.raises(ValueError, match='no NES color is darker'):
        outline_color(base=(0, 0, 0))


def test_the_outline_rule_skips_a_darker_color_too_close_to_see():
    """Near white's nearest darker color, 1.4 away, is skipped for the next one, 22.1 away."""
    near_white = (252, 252, 252)

    assert color_distance(first=near_white, second=(248, 248, 248)) < OUTLINE_LEAST_DISTANCE
    assert outline_color(base=near_white) == (248, 216, 248)


@pytest.mark.parametrize(
    'base',
    [(124, 124, 124), (1, 1, 1)],
    ids=['medium gray: next visible is 31.4 away', 'near black: only black, too close'],
)
def test_the_outline_rule_refuses_a_base_with_no_visible_outline_close_enough(base):
    """Medium gray's only visible darker colors are past the ceiling; near black has none."""
    with pytest.raises(ValueError, match=r'no darker NES color within 26\.0 that is visible'):
        outline_color(base=base)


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

    assert colors[TRANSPARENCY_KEY_GLYPH] == TRANSPARENCY_KEY_ENTRY
    assert all(
        (color['red'], color['green'], color['blue']) in nes_colors
        for glyph, color in colors.items()
        if glyph != TRANSPARENCY_KEY_GLYPH
    )


@pytest.mark.parametrize('piece', FOREST_PIECES, ids=PIECE_NAMES)
def test_every_piece_declares_the_8_bit_plus_color_budget_and_its_name(piece):
    """Each file is the engine's current sprite, ``8-bit+``, named after its piece."""
    document = piece_document(piece=piece)

    assert document['glitchygames'] == {'kind': 'sprite', 'version': CURRENT_SPRITE_FORMAT_VERSION}
    assert document['sprite']['color_budget'] == '8-bit+'
    assert document['sprite']['name'] == piece.name


def test_each_piece_has_its_layer_and_mode_a_lights_all_but_the_backdrop_and_far_trunk():
    """The backdrop and far trunk are unlit in mode A; the floor and the middle layer are lit."""
    layers = {piece.name: (piece.layer, piece.lit_in_mode_a) for piece in FOREST_PIECES}

    assert layers == {
        'backdrop': (ForestLayer.BACKDROP, False),
        'far_trunk': (ForestLayer.FAR, False),
        'moss': (ForestLayer.FLOOR, True),
        'roots': (ForestLayer.FLOOR, True),
        'stones': (ForestLayer.FLOOR, True),
        'near_trunk': (ForestLayer.MIDDLE, True),
        'stump': (ForestLayer.MIDDLE, True),
        'fern': (ForestLayer.MIDDLE, True),
        'leaf_cluster': (ForestLayer.MIDDLE, True),
        'firefly': (ForestLayer.MIDDLE, True),
    }


def test_the_pieces_have_their_sizes():
    """Every piece's size in native pixels (the brief's sizes)."""
    sizes = {piece.name: (piece.width, piece.height) for piece in FOREST_PIECES}

    assert sizes == {
        'backdrop': (320, 180),
        'far_trunk': (16, 96),
        'moss': (32, 12),
        'roots': (24, 8),
        'stones': (8, 6),
        'near_trunk': (16, 180),
        'stump': (24, 20),
        'fern': (24, 16),
        'leaf_cluster': (32, 24),
        'firefly': (5, 5),
    }


def solid_columns(*, row: str) -> int:
    """Return how many pixels of a row are solid (not the transparency key).

    Returns:
        The count.

    """
    return sum(glyph != TRANSPARENCY_KEY_GLYPH for glyph in row)


@pytest.mark.parametrize('name', ['far_trunk', 'near_trunk'])
def test_a_trunk_is_full_height_bark_on_a_foreshortened_foot(name):
    """A trunk fills its piece top to bottom, and its foot, seen from above, is wider than its bark.

    Three-quarter view: the bark front runs the piece's height (row 0 solid), and where it meets
    the ground the foot spreads into the ground plane, wider than the bark above it.
    """
    rows = piece_rows(piece=named_piece(name=name))
    bark = solid_columns(row=rows[len(rows) // 2])
    foot = max(solid_columns(row=row) for row in rows[-6:])

    assert all(solid_columns(row=row) > 0 for row in rows)
    assert foot > bark


def test_the_far_trunk_is_no_lighter_than_the_near_trunk():
    """The far trunk's base L* is at most the near trunk's, so it reads behind it in every mode."""
    far_base, _ = lit_piece_base_and_outline(piece=named_piece(name='far_trunk'))
    near_base, _ = lit_piece_base_and_outline(piece=named_piece(name='near_trunk'))

    assert lab_color(color=far_base)[0] <= lab_color(color=near_base)[0]


def frond_side(*, midrib: tuple[tuple[int, int], ...], cell: tuple[int, int]) -> int:
    """Return which side of a midrib a pixel is on (1 or -1; 0 on its line), by its nearest part.

    Returns:
        The sign of the cross product of the midrib's direction there and the pixel's offset.

    """
    index = min(range(len(midrib)), key=lambda at: math.dist(midrib[at], cell))
    before = midrib[max(index - 1, 0)]
    after = midrib[min(index + 1, len(midrib) - 1)]
    cross = (after[0] - before[0]) * (cell[1] - midrib[index][1]) - (after[1] - before[1]) * (
        cell[0] - midrib[index][0]
    )
    return (cross > 0) - (cross < 0)


def midrib_arch(*, midrib: tuple[tuple[int, int], ...]) -> float:
    """Return how far a midrib's pixels bow off the chord from its first pixel to its last.

    Each pixel is counted once, so a midrib that doubles back over itself gains nothing.

    Returns:
        The largest perpendicular distance from the chord, in pixels.

    """
    cells = list(dict.fromkeys(midrib))
    (start_x, start_y), (end_x, end_y) = cells[0], cells[-1]
    chord = math.hypot(end_x - start_x, end_y - start_y)
    return max(
        abs((end_x - start_x) * (start_y - y) - (start_x - x) * (end_y - start_y)) / chord
        for x, y in cells
    )


def test_a_frond_curve_rises_off_its_chord_then_falls_back_to_it():
    """Along a frond, the curve leaves the heart-to-tip chord upward, peaks, and returns to it."""
    curve = FrondCurve(heart=(0.0, 0.0), run=(10.0, 0.0), length=10.0)
    heights = [-curve.point(along=step / 10)[1] for step in range(11)]
    peak = heights.index(max(heights))

    assert heights[0] == pytest.approx(0.0)
    assert heights[-1] == pytest.approx(0.0, abs=1e-9)
    assert 0 < peak < 10
    assert all(earlier < later for earlier, later in itertools.pairwise(heights[: peak + 1]))
    assert all(earlier > later for earlier, later in itertools.pairwise(heights[peak:]))


def rim_cells(*, rows: list[str]) -> set[tuple[int, int]]:
    """Return a piece's rim: its solid pixels with the key (or the piece's edge) beside them.

    Returns:
        The rim's pixels.

    """
    key = TRANSPARENCY_KEY_GLYPH

    def glyph_at(x: int, y: int) -> str:
        inside = 0 <= y < len(rows) and 0 <= x < len(rows[y])
        return rows[y][x] if inside else key

    return {
        (x, y)
        for y, row in enumerate(rows)
        for x, glyph in enumerate(row)
        if glyph != key
        and any(
            glyph_at(x + step_x, y + step_y) == key
            for step_x, step_y in ((1, 0), (-1, 0), (0, 1), (0, -1))
        )
    }


@pytest.mark.parametrize(
    'piece',
    [piece for piece in FLAT_PIECES if piece.name not in UNRIMMED_PIECES],
    ids=lambda piece: piece.name,
)
def test_a_flat_pieces_rim_is_its_outline_color(piece):
    """Every rim pixel of a rimmed flat piece is its outline (darker) color."""
    rows = piece_rows(piece=piece)
    outline_glyph = rows_glyph_of_color(piece=piece, lightest=False)

    assert {rows[y][x] for x, y in rim_cells(rows=rows)} == {outline_glyph}


def test_the_unrimmed_fern_draws_midribs_in_its_outline_and_leaflets_in_its_base():
    """The fern's exception to the rim: midrib pixels are the outline color, leaflets the base.

    Its edges still carry no light direction (``test_lit_pieces_carry_no_light_direction_in_their_
    edges`` covers it with every flat piece).
    """
    piece = named_piece(name='fern')
    rows = piece_rows(piece=piece)
    fronds = fern_fronds(piece=piece)
    outline_glyph = rows_glyph_of_color(piece=piece, lightest=False)
    base_glyph = rows_glyph_of_color(piece=piece, lightest=True)

    def inside(cell: tuple[int, int]) -> bool:
        return 0 <= cell[0] < piece.width and 0 <= cell[1] < piece.height

    midribs = {cell for frond in fronds for cell in frond.midrib if inside(cell)}
    leaflets = {
        cell
        for frond in fronds
        for leaflet in frond.leaflets
        for cell in leaflet
        if inside(cell) and cell not in midribs
    }

    assert 'fern' in UNRIMMED_PIECES
    assert {rows[y][x] for x, y in midribs} == {outline_glyph}
    assert {rows[y][x] for x, y in leaflets} == {base_glyph}
    assert {
        (x, y) for y, row in enumerate(rows) for x, glyph in enumerate(row) if glyph != '█'
    } == midribs | leaflets


def test_each_fern_frond_is_pinnate_and_arched():
    """Each frond has leaflets on both sides of its midrib, and its midrib visibly arches.

    The arch is measured on the pixels: the midrib, each pixel once, bows at least a pixel off the
    chord from its first pixel to its tip (a straight frond, or one bending back over its own
    line, does not). The fronds' lengths vary, and the leaflets are in the file.
    """
    piece = named_piece(name='fern')
    fronds = fern_fronds(piece=piece)
    rows = piece_rows(piece=piece)
    base_glyph = rows_glyph_of_color(piece=piece, lightest=True)

    for frond in fronds:
        sides = {
            frond_side(midrib=frond.midrib, cell=cell)
            for leaflet in frond.leaflets
            for cell in leaflet
        }
        assert {1, -1} <= sides, frond
        assert midrib_arch(midrib=frond.midrib) >= FROND_LEAST_ARCH, frond
    assert len({len(frond.midrib) for frond in fronds}) > 1
    leaflet_cells = {
        (x, y)
        for frond in fronds
        for leaflet in frond.leaflets
        for x, y in leaflet
        if 0 <= x < piece.width and 0 <= y < piece.height
    }
    assert any(rows[y][x] == base_glyph for x, y in leaflet_cells)


def test_the_fern_is_centered_and_short_of_its_top_edge():
    """Its solid columns' margins differ by at most one, and its top row is empty."""
    rows = piece_rows(piece=named_piece(name='fern'))
    solid = [
        x for x in range(len(rows[0])) if any(row[x] != TRANSPARENCY_KEY_GLYPH for row in rows)
    ]

    assert abs(solid[0] - (len(rows[0]) - 1 - solid[-1])) <= 1
    assert solid_columns(row=rows[0]) == 0


def rows_glyph_of_color(*, piece: ForestPiece, lightest: bool) -> str:
    """Return a flat piece's base glyph (``lightest``) or its outline glyph, from its file.

    Returns:
        The glyph.

    """
    colors = {
        glyph: (color['red'], color['green'], color['blue'])
        for glyph, color in piece_document(piece=piece)['colors'].items()
        if glyph != TRANSPARENCY_KEY_GLYPH
    }
    ordered = sorted(colors, key=lambda glyph: lab_color(color=colors[glyph])[0])
    return ordered[-1] if lightest else ordered[0]


def test_the_stump_has_a_ringed_elliptical_top_and_a_foot():
    """Across its top's middle row, the outline crosses five or more times (rim, rings, rim).

    Its top is an ellipse narrower than its foot, the widest rows in its last few.
    """
    piece = named_piece(name='stump')
    rows = piece_rows(piece=piece)
    outline_glyph = rows_glyph_of_color(piece=piece, lightest=False)
    top_row = rows[5]
    outline_runs = sum(
        1
        for x, glyph in enumerate(top_row)
        if glyph == outline_glyph and (x == 0 or top_row[x - 1] != outline_glyph)
    )
    widths = [solid_columns(row=row) for row in rows]

    assert outline_runs >= 5
    assert widths[0] < max(widths[:5])
    assert max(widths[-5:]) > max(widths[:9])
    assert widths[-1] < max(widths[-5:])


def test_the_leaf_cluster_is_a_crown_seen_from_above():
    """Its solid pixels form an oval: wider than tall, widest across its middle rows."""
    rows = piece_rows(piece=named_piece(name='leaf_cluster'))
    solid = [index for index, row in enumerate(rows) if solid_columns(row=row) > 0]
    widths = [solid_columns(row=row) for row in rows]
    widest = max(widths)
    spread = max(
        sum(glyph != TRANSPARENCY_KEY_GLYPH for glyph in column)
        for column in zip(*rows, strict=True)
    )

    assert widest > len(solid)
    assert widest > spread
    assert widths.index(widest) in range(len(rows) // 4, 3 * len(rows) // 4)
    assert widths[solid[0]] < widest
    assert widths[solid[-1]] < widest


def test_the_firefly_flickers_on_two_frames():
    """Its ``flicker`` animation has two 5x5 frames, each holding every glow color, wings moving.

    The glowing glyphs (those colored in ``FIREFLY_GLOW_COLORS``: the body and its halo) stay put;
    the other pixels (the wings) are not where they were, raised above the head in a V in the
    first frame, and are a darker gray that won't compete with the glow.
    """
    document = piece_document(piece=named_piece(name='firefly'))
    (animation,) = document['animation']
    frames = [frame['pixels'].strip('\n').split('\n') for frame in animation['frame']]
    colors = {
        glyph: (color['red'], color['green'], color['blue'])
        for glyph, color in document['colors'].items()
    }
    glow_glyphs = {glyph for glyph, color in colors.items() if color in FIREFLY_GLOW_COLORS}

    def cells(rows: list[str], *, glow: bool) -> set[tuple[int, int, str]]:
        return {
            (x, y, glyph)
            for y, row in enumerate(rows)
            for x, glyph in enumerate(row)
            if glyph != TRANSPARENCY_KEY_GLYPH and (glyph in glow_glyphs) == glow
        }

    assert animation['namespace'] == 'flicker'
    assert len(frames) == FIREFLY_FRAME_COUNT
    for rows in frames:
        assert len(rows) == FIREFLY_SIZE
        assert {len(row) for row in rows} == {FIREFLY_SIZE}
        assert {colors[glyph] for row in rows for glyph in row} >= set(FIREFLY_GLOW_COLORS)
        wing_colors = {colors[glyph] for _x, _y, glyph in cells(rows, glow=False)}
        assert all(lab_color(color=color)[0] < WING_MOST_LIGHTNESS for color in wing_colors)
    assert len(cells(frames[0], glow=True)) == FIREFLY_BODY_PIXELS + FIREFLY_HALO_PIXELS
    assert cells(frames[0], glow=True) == cells(frames[1], glow=True)
    assert cells(frames[0], glow=False)
    assert cells(frames[0], glow=False).isdisjoint(cells(frames[1], glow=False))
    # The first frame's wings are raised above the head in a V (beside it, they made a T)
    body_top = min(y for _x, y, _glyph in cells(frames[0], glow=True))
    assert all(y < body_top for _x, y, _glyph in cells(frames[0], glow=False))


def test_the_firefly_glows_in_light_yellow_greens():
    """The body's colors are NES colors, light (L* above 85) and yellow-green (a* < 0 < b*)."""
    assert FIREFLY_BODY_COLORS
    assert (*FIREFLY_BODY_COLORS, HALO_COLOR) == FIREFLY_GLOW_COLORS
    for color in FIREFLY_BODY_COLORS:
        lightness, green_to_red, blue_to_yellow = lab_color(color=color)
        assert color in nes_palette_colors()
        assert lightness > 85
        assert green_to_red < 0 < blue_to_yellow


def test_the_firefly_has_a_dim_halo_around_its_lantern():
    """In both frames the halo is the lantern's neighbors left, right and below, in a dimmer green.

    The halo color is an NES green (a* < 0) darker than either body color and lighter than the
    wings' ceiling, so it reads as glow spreading from the lantern; the firefly stays 5x5.
    """
    document = piece_document(piece=named_piece(name='firefly'))
    (animation,) = document['animation']
    colors = {
        glyph: (color['red'], color['green'], color['blue'])
        for glyph, color in document['colors'].items()
    }
    halo_lightness, halo_green_to_red, _ = lab_color(color=HALO_COLOR)

    assert HALO_COLOR in nes_palette_colors()
    assert halo_green_to_red < 0
    assert halo_lightness > WING_MOST_LIGHTNESS
    assert all(halo_lightness < lab_color(color=color)[0] for color in FIREFLY_BODY_COLORS)
    for frame in animation['frame']:
        rows = frame['pixels'].strip('\n').split('\n')
        assert len(rows) == FIREFLY_SIZE
        cells_of = {
            color: {
                (x, y)
                for y, row in enumerate(rows)
                for x, glyph in enumerate(row)
                if colors[glyph] == color
            }
            for color in (*FIREFLY_BODY_COLORS, HALO_COLOR)
        }
        (head,) = cells_of[FIREFLY_BODY_COLORS[0]]
        lantern = cells_of[FIREFLY_BODY_COLORS[1]]
        neighbors = {
            (x + step_x, y + step_y)
            for x, y in lantern
            for step_x, step_y in ((-1, 0), (1, 0), (0, -1), (0, 1))
        }
        assert cells_of[HALO_COLOR] == neighbors - lantern - {head}
        assert len(cells_of[HALO_COLOR]) == FIREFLY_HALO_PIXELS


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


def test_art_giving_a_glyph_two_colors_is_refused():
    """A glyph listed twice, or the key the writer adds, is refused rather than one dropped."""
    piece = named_piece(name='stones')
    rows = tuple('a' * piece.width for _ in range(piece.height))
    twice = PieceArt(rows=rows, palette=(('a', (0, 0, 0)), ('a', (124, 124, 124))))
    keyed = PieceArt(rows=rows, palette=(('a', (0, 0, 0)), (TRANSPARENCY_KEY_GLYPH, MAGENTA)))

    with pytest.raises(
        ForestSpriteError, match=r"stones: glyphs given more than one color: \['a'\]"
    ):
        build.piece_file_text(piece=piece, art=twice)
    with pytest.raises(ForestSpriteError, match='more than one color'):
        build.piece_file_text(piece=piece, art=keyed)


def test_an_animation_with_a_frame_of_the_wrong_size_is_refused():
    """Each frame of a moving piece is checked against the piece's size, as a still piece is."""
    piece = named_piece(name='firefly')
    rows = tuple('a' * piece.width for _ in range(piece.height))
    animation = PieceAnimation(
        namespace='flicker',
        frame_interval=0.1,
        frames=(rows, rows[:-1]),
        palette=(('a', (0, 0, 0)),),
    )

    with pytest.raises(ForestSpriteError, match='firefly: not 5x5'):
        build.piece_file_text(piece=piece, art=animation)


def test_an_animation_with_no_frames_is_refused():
    """A ``PieceAnimation`` holds at least one frame."""
    with pytest.raises(pydantic.ValidationError, match='frames'):
        PieceAnimation(namespace='flicker', frame_interval=0.1, frames=(), palette=())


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


def demo_forest_pieces() -> list[tuple[str, str, bool]]:
    """Return the demo's ``ForestPiece(...)`` descriptions: (name, layer member name, lit in A).

    Read from the demo's source, as the art never imports the demo (nor the demo the art).

    Returns:
        One tuple per ``ForestPiece(...)`` call in ``mascot_demo/forest.py``, in source order.

    """
    source = DEMO_FOREST_MODULE.read_text(encoding='utf-8')
    descriptions = []
    for node in ast.walk(ast.parse(source)):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == 'ForestPiece'
        ):
            continue
        keywords = {keyword.arg: keyword.value for keyword in node.keywords}
        layer = keywords['layer']
        assert isinstance(layer, ast.Attribute)
        descriptions.append((
            ast.literal_eval(keywords['name']),
            layer.attr,
            ast.literal_eval(keywords['lit_in_mode_a']),
        ))
    return descriptions


def test_the_demo_copy_of_the_forest_pieces_matches():
    """The demo's description of each piece (name, layer, lit in mode A) is the art's, in order.

    The demo places the pieces and sorts the middle layer by its own copy, and the lighting
    modes will read its ``lit_in_mode_a``: a piece renamed, moved to another layer or lit
    otherwise here must change there too.
    """
    expected = [(piece.name, piece.layer.name, piece.lit_in_mode_a) for piece in FOREST_PIECES]

    assert demo_forest_pieces() == expected


def demo_firefly_glow_colors() -> object:
    """Return the value the demo's ``mascot_demo/firefly.py`` gives ``FIREFLY_GLOW_COLORS``.

    Read from the demo's source, as the art never imports the demo (nor the demo the art).

    Returns:
        The literal assigned, evaluated (``ast.literal_eval``).

    Raises:
        AssertionError: If the module assigns no ``FIREFLY_GLOW_COLORS``.

    """
    source = DEMO_FIREFLY_MODULE.read_text(encoding='utf-8')
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == 'FIREFLY_GLOW_COLORS'
            and node.value is not None
        ):
            return ast.literal_eval(node.value)
    message = f'{DEMO_FIREFLY_MODULE.name} assigns no FIREFLY_GLOW_COLORS'
    raise AssertionError(message)


def test_the_demo_copy_of_the_glow_colors_matches():
    """The demo declares emissive exactly the art's glow colors, in order.

    The demo keeps the firefly's body bright with its own copy (``set_emissive``): a glow color
    changed here and not there would leave a body pixel lit like any other.
    """
    assert demo_firefly_glow_colors() == FIREFLY_GLOW_COLORS
