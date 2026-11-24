"""Cantrip's frame renderer: the ray-cast owl with its shadow, hat stars, face and outline."""

import math
from collections.abc import Iterable, Sequence
from typing import Final

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owl_sprite import FIGURE_SIZE
from mascot_demo_art.owls.cantrip.canvas import FRAME, KEY, Canvas, blit, put
from mascot_demo_art.owls.cantrip.eyes import (
    draw_blush,
    draw_eye,
    place_eye,
)
from mascot_demo_art.owls.cantrip.parts import (
    ORIGIN_ROW,
    HatStar,
    IntegerArray,
    Pose,
    build_parts,
)
from mascot_demo_art.owls.cantrip.raycast import Renderer, part_index_at

SHADOW_GLYPH: Final = 's'
OUTLINE_GLYPH: Final = 'o'
# Glyphs the outline does not grow from: the key and the soft shadow
OUTLINE_EXEMPT: Final = frozenset({KEY, SHADOW_GLYPH})
OUTLINE_NEIGHBORS: Final = ((1, 0), (-1, 0), (0, 1), (0, -1))
FACE_KEYS: Final = frozenset({'head', 'beak', 'mouth'})
HAT_KEY: Final = 'hat'
# The shadow's center sits this far below the origin row, and spans this much at full size
SHADOW_BELOW_ORIGIN: Final = 7.9
SHADOW_RADIUS_X: Final = 8.0
SHADOW_RADIUS_Y: Final = 1.6
# A hat star turned further than this away from the camera is not drawn
STAR_MINIMUM_FACING: Final = 0.25
# The star twinkle phases: 0 is dim, 1 is the steady one, 2 is the bright flash
STAR_STEADY: Final = 1
STAR_FLASH: Final = 2
BIG_STAR_FLASH: Final = ('.Y.', 'YyY', '.Y.')
BIG_STAR_STEADY: Final = ('.y.', 'yYy', '.y.')
# The column the figure's center sits at
CENTER_COLUMN: Final = FIGURE_SIZE // 2

type Overlay = tuple[Sequence[str], int, int]


def draw_shadow(canvas: Canvas, *, pose: Pose) -> None:
    """Draw the ground shadow, only where nothing else is."""
    base_row = ORIGIN_ROW + SHADOW_BELOW_ORIGIN
    radius_x = SHADOW_RADIUS_X * pose.shadow
    radius_y = SHADOW_RADIUS_Y * pose.shadow
    for column, row in canvas.cells():
        if (
            canvas.get(x=column, y=row) == KEY
            and ((column + 0.5 - CENTER_COLUMN - pose.body_offset_x) / radius_x) ** 2
            + ((row + 0.5 - base_row) / radius_y) ** 2
            <= 1.0
        ):
            canvas.set(x=column, y=row, glyph=SHADOW_GLYPH)


def draw_hat_stars(
    canvas: Canvas,
    *,
    stars: list[HatStar],
    renderer: Renderer,
    identity: IntegerArray,
    hat_parts: set[int],
) -> None:
    """Draw the stars that face the camera and sit on the hat."""
    pose = renderer.pose
    for star in stars:
        if renderer.facing(star.normal) < STAR_MINIMUM_FACING:
            continue
        column, row = renderer.project(star.position)
        pixel_column, pixel_row = math.floor(column), math.floor(row)
        if part_index_at(identity, canvas, column=pixel_column, row=pixel_row) not in hat_parts:
            continue
        if star.big:
            art = BIG_STAR_FLASH if pose.stars != STAR_STEADY else BIG_STAR_STEADY
            blit(canvas, art, column=pixel_column - 1, row=pixel_row - 1)
        else:
            glyph = 'Y' if pose.stars == STAR_FLASH else 'y'
            put(canvas, column=pixel_column, row=pixel_row, glyph=glyph)


def outline(canvas: Canvas) -> Canvas:
    """Return the canvas with an outline around the owl.

    Returns:
        A new canvas: every key pixel beside an owl pixel becomes the outline glyph.

    """
    result = GlyphGrid(fill=KEY, frame=FRAME)
    result.copy_from(other=canvas)
    for column, row in canvas.cells():
        if canvas.get(x=column, y=row) != KEY:
            continue
        for step_column, step_row in OUTLINE_NEIGHBORS:
            # Off the canvas a neighbor is the key, which the outline does not grow from
            neighbor = canvas.get(x=column + step_column, y=row + step_row)
            if neighbor not in OUTLINE_EXEMPT:
                result.set(x=column, y=row, glyph=OUTLINE_GLYPH)
                break
    return result


def render(pose: Pose) -> Canvas:
    """Render one frame of the owl in a pose.

    Returns:
        The canvas (Cantrip's frame), outlined, before any overlay.

    """
    parts, stars, head_center = build_parts(pose)
    renderer = Renderer(pose)
    canvas = GlyphGrid(fill=KEY, frame=FRAME)
    glyphs, identity = renderer.cast(parts, canvas=canvas)
    for column, row in canvas.cells():
        canvas.set(x=column, y=row, glyph=str(glyphs[row - canvas.low_y][column - canvas.low_x]))
    keys = [part.key for part in parts]
    face_parts = {index for index, key in enumerate(keys) if key in FACE_KEYS}
    hat_parts = {index for index, key in enumerate(keys) if key == HAT_KEY}
    if pose.shadow > 0:
        draw_shadow(canvas, pose=pose)
    draw_hat_stars(canvas, stars=stars, renderer=renderer, identity=identity, hat_parts=hat_parts)
    for side in (-1, 1):
        eye = place_eye(side=side, pose=pose, renderer=renderer, head_center=head_center)
        if eye is None:
            continue
        draw_eye(canvas, identity, eye=eye, pose=pose, allowed=face_parts)
        if pose.blush:
            draw_blush(canvas, side=side, pose=pose, renderer=renderer, head_center=head_center)
    return outline(canvas)


def rows_of(canvas: Canvas) -> list[str]:
    """Return a canvas as its rows of characters.

    Returns:
        One string per row.

    """
    return canvas.rows()


def make_frame(
    pose: Pose,
    *,
    overlays: Iterable[Overlay] = (),
    behind: Iterable[Overlay] = (),
) -> list[str]:
    """Render a pose and draw overlay art on it.

    ``behind`` art goes first (only where nothing is), then ``overlays``.

    Returns:
        The frame's rows.

    """
    canvas = render(pose)
    for art, column, row in behind:
        blit(canvas, art, column=column, row=row, behind=True)
    for art, column, row in overlays:
        blit(canvas, art, column=column, row=row)
    return rows_of(canvas)
