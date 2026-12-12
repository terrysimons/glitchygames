"""Cantrip's face features: eyes (many styles) and blush, placed on 3D points of the head."""

import math
from typing import Final

import numpy as np
from pydantic import BaseModel, ConfigDict

from mascot_demo_art.owls.cantrip.canvas import Canvas, put
from mascot_demo_art.owls.cantrip.parts import (
    HEAD_RADII,
    FloatArray,
    IntegerArray,
    Pose,
    radians_of,
)
from mascot_demo_art.owls.cantrip.raycast import ORIGIN_COLUMN, Renderer, part_index_at

ROUND_STYLES: Final = frozenset({'normal', 'wide', 'sparkle', 'dizzy', 'cross'})
LID_STYLES: Final = frozenset({'normal', 'wide', 'sparkle'})
# Each eye sits this many degrees of azimuth to a side of the face's middle, a little below the
# equator
EYE_AZIMUTH_DEGREES: Final = 32
EYE_ELEVATION_DEGREES: Final = -0.1 * 10
# An eye turned further than this away from the camera is not drawn
EYE_MINIMUM_FACING: Final = 0.24
EYE_HALF_SIZE: Final = 2.6
EYE_WIDE_HALF_SIZE: Final = 3.0
# An eye turned away narrows with the facing, but never below this share of its width
EYE_MINIMUM_NARROWING: Final = 0.5
EYE_NARROWING_EXPONENT: Final = 0.6
# Pixels within this squared radius of the eye's center (1.0 is its edge) are part of the eye
EYE_REACH: Final = 1.1
EYE_RIM_START: Final = 0.55
EYE_UPPER_HALF: Final = 0.6
PUPIL_HALF_SIZE: Final = 0.6
PUPIL_REACH: Final = 0.75
GLINT_START_X: Final = -0.2
GLINT_START_Y: Final = -0.4
GLINT_REACH: Final = 0.7
SPARKLE_START_X: Final = 0.4
SPARKLE_START_Y: Final = 0.3
DIZZY_CORE_REACH: Final = 0.5
CROSS_THICKNESS: Final = 0.8
LID_FEATHER_REACH: Final = 0.9
LID_SLANT_START: Final = 0.4
CLOSED_THICKNESS: Final = 0.6
HEART_ART: Final = ('.p.p.', 'ppppp', 'ppppp', '.ppp.', '..p..')
HEART_SIZE: Final = len(HEART_ART)
HEART_HIGHLIGHT_CELL: Final = (1, 1)
HEART_SHADE_FROM_ROW: Final = 3
# The blush sits this many degrees of azimuth to a side of the middle, low on the cheek
BLUSH_AZIMUTH_DEGREES: Final = 56
BLUSH_REACH: Final = 0.93
BLUSH_HEIGHT: Final = -0.38
BLUSH_MINIMUM_FACING: Final = 0.3
STRONG_BLUSH: Final = 1
# A frame's eyes with the lids this open or less are drawn closed
CLOSED_OPENNESS: Final = 0.08


class Eye(BaseModel):
    """One eye on the screen: its center, its half size, which way the other eye is, its style."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    column: float
    row: float
    half_width: float
    half_height: float
    inner: int  # screen direction toward the other eye
    style: str


def lid_glyph(glyph: str, *, distance: float) -> str:
    """Return a lidded pixel: the iris and white turn to feather brown, the dark rim stays dark.

    Returns:
        The glyph after the lid covers it.

    """
    return 'B' if glyph != 'k' or distance < LID_FEATHER_REACH else 'k'


def round_eye_glyph(
    *, eye: Eye, pose: Pose, offset_x: float, offset_y: float, distance: float
) -> str | None:
    """Return a round-style eye's glyph at an offset from its center (before any lid).

    Returns:
        The glyph, or None for a pixel the style leaves empty.

    """
    if eye.style == 'cross':
        return 'k' if abs(abs(offset_x) - abs(offset_y)) < CROSS_THICKNESS else None
    if eye.style == 'dizzy':
        core = abs(offset_x) < PUPIL_HALF_SIZE and abs(offset_y) < PUPIL_HALF_SIZE
        return 'k' if (distance > DIZZY_CORE_REACH or core) else 'C'
    glyph = 'k' if distance > EYE_RIM_START else ('c' if offset_y < EYE_UPPER_HALF else 'd')
    pupil_x, pupil_y = offset_x - pose.look_offset_x, offset_y - pose.look_offset_y
    if (
        abs(pupil_x) < PUPIL_HALF_SIZE
        and abs(pupil_y) < PUPIL_HALF_SIZE
        and distance <= PUPIL_REACH
    ):
        glyph = 'k'
    if (
        glyph == 'c'
        and offset_x < GLINT_START_X
        and offset_y < GLINT_START_Y
        and distance < GLINT_REACH
    ):
        glyph = 'C'
    if (
        eye.style == 'sparkle'
        and glyph in {'c', 'd'}
        and offset_x > SPARKLE_START_X
        and offset_y > SPARKLE_START_Y
    ):
        glyph = 'C'
    return glyph


def heart_eye_glyph(
    *, column: int, row: int, center_column: float, center_row: float
) -> str | None:
    """Return a heart-eye pixel's glyph.

    Returns:
        The glyph, or None for a pixel outside the heart.

    """
    art_column = column - round(center_column - 2.5)
    art_row = row - round(center_row - 2.5)
    if not (0 <= art_row < HEART_SIZE and 0 <= art_column < HEART_SIZE):
        return None
    if HEART_ART[art_row][art_column] == '.':
        return None
    if (art_column, art_row) == HEART_HIGHLIGHT_CELL:
        return 'P'
    return 'q' if art_row >= HEART_SHADE_FROM_ROW else 'p'


def eye_pixel_glyph(
    *,
    eye: Eye,
    pose: Pose,
    column: int,
    row: int,
    center: tuple[float, float],
) -> str | None:
    """Return the glyph of one pixel near an eye, before the lids.

    Returns:
        The glyph, or None when the eye's style leaves the pixel empty.

    """
    center_column, center_row = center
    offset_x, offset_y = column + 0.5 - center_column, row + 0.5 - center_row
    distance = (offset_x / eye.half_width) ** 2 + (offset_y / eye.half_height) ** 2
    if eye.style in ROUND_STYLES:
        if distance > EYE_REACH:
            return None
        return round_eye_glyph(
            eye=eye, pose=pose, offset_x=offset_x, offset_y=offset_y, distance=distance
        )
    if (
        eye.style == 'closed'
        and abs(offset_y) < CLOSED_THICKNESS
        and abs(offset_x) <= eye.half_width
    ):
        return 'k'
    if eye.style == 'happy' and abs(offset_x) <= eye.half_width:
        lift = round(-1.4 * (1 - (offset_x / eye.half_width) ** 2))
        return 'k' if row == round(center_row - 0.5 + lift + 0.5) else None
    if eye.style == 'heart':
        return heart_eye_glyph(
            column=column, row=row, center_column=center_column, center_row=center_row
        )
    return None


def lidded_glyph(*, eye: Eye, pose: Pose, glyph: str, offset: tuple[float, float]) -> str:
    """Cover a pixel with the lids (the blink, and the angry or sad slant).

    Returns:
        The glyph after the lids.

    """
    offset_x, offset_y = offset
    distance = (offset_x / eye.half_width) ** 2 + (offset_y / eye.half_height) ** 2
    if (
        pose.openness < 1.0
        and offset_y < (1.0 - pose.openness) * 2 * eye.half_height - eye.half_height
    ):
        glyph = lid_glyph(glyph, distance=distance)
    toward_inner = offset_x * eye.inner
    if (
        pose.lid_slant > 0
        and offset_y
        < -eye.half_height * LID_SLANT_START
        + pose.lid_slant * (toward_inner + eye.half_width) * 0.5
    ):
        glyph = lid_glyph(glyph, distance=distance)
    if (
        pose.lid_slant < 0
        and offset_y
        < -eye.half_height * LID_SLANT_START
        - pose.lid_slant * (toward_inner - eye.half_width) * 0.5
    ):
        glyph = lid_glyph(glyph, distance=distance)
    return glyph


def draw_eye(
    canvas: Canvas,
    identity: IntegerArray,
    *,
    eye: Eye,
    pose: Pose,
    allowed: set[int],
) -> None:
    """Draw one eye on the pixels that belong to the allowed parts (the face).

    The lid test needs the pixel's offset and distance again, so they are worked out here
    from the same center the glyph used.
    """
    left = math.floor(eye.column - eye.half_width - 1)
    right = math.ceil(eye.column + eye.half_width + 1)
    top = math.floor(eye.row - eye.half_height - 1)
    bottom = math.ceil(eye.row + eye.half_height + 1)
    center = (round(eye.column - 0.5) + 0.5, round(eye.row - 0.5) + 0.5)
    for row in range(top, bottom + 1):
        for column in range(left, right + 1):
            if part_index_at(identity, canvas, column=column, row=row) not in allowed:
                continue
            glyph = eye_pixel_glyph(eye=eye, pose=pose, column=column, row=row, center=center)
            if glyph is None:
                continue
            if eye.style in LID_STYLES:
                offset = (column + 0.5 - center[0], row + 0.5 - center[1])
                glyph = lidded_glyph(eye=eye, pose=pose, glyph=glyph, offset=offset)
            canvas.set(x=column, y=row, glyph=glyph)


def head_normal(surface_unit: FloatArray) -> FloatArray:
    """Return the unit normal of the head's ellipsoid where a unit direction meets it.

    Returns:
        The normal.

    """
    normal = surface_unit / np.array(HEAD_RADII)
    normal /= np.linalg.norm(normal)
    return normal


def place_eye(
    *,
    side: int,
    pose: Pose,
    renderer: Renderer,
    head_center: tuple[float, float, float],
) -> Eye | None:
    """Put the eye on one side of the head on the screen.

    Returns:
        The eye, or None when the head is turned too far for it to show.

    """
    azimuth = side * radians_of(EYE_AZIMUTH_DEGREES)
    elevation = radians_of(EYE_ELEVATION_DEGREES)
    unit = np.array([
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    ])
    point = np.array(head_center) + unit * np.array(HEAD_RADII) * np.array([1, pose.squash, 1])
    facing = renderer.facing(head_normal(unit))
    if facing < EYE_MINIMUM_FACING:
        return None
    column, row = renderer.project(point)
    narrowing = max(EYE_MINIMUM_NARROWING, facing**EYE_NARROWING_EXPONENT)
    if pose.eyes == 'wide':
        half_width = EYE_WIDE_HALF_SIZE * narrowing
        half_height = EYE_WIDE_HALF_SIZE
    else:
        half_width = EYE_HALF_SIZE * narrowing
        half_height = EYE_HALF_SIZE * (0.6 + 0.4 * pose.squash)
    style = pose.eyes
    if pose.openness <= CLOSED_OPENNESS and style in LID_STYLES:
        style = 'closed'
    screen_side = 1 if column > ORIGIN_COLUMN + pose.body_offset_x else -1
    return Eye(
        column=column,
        row=row,
        half_width=half_width,
        half_height=half_height,
        inner=-1 if screen_side > 0 else 1,
        style=style,
    )


def draw_blush(
    canvas: Canvas,
    *,
    side: int,
    pose: Pose,
    renderer: Renderer,
    head_center: tuple[float, float, float],
) -> None:
    """Draw two blush pixels on the cheek on one side, when that cheek faces the camera."""
    blush_unit = np.array([
        math.sin(side * radians_of(BLUSH_AZIMUTH_DEGREES)) * BLUSH_REACH,
        BLUSH_HEIGHT,
        math.cos(side * radians_of(BLUSH_AZIMUTH_DEGREES)) * BLUSH_REACH,
    ])
    if renderer.facing(head_normal(blush_unit)) <= BLUSH_MINIMUM_FACING:
        return
    blush_column, blush_row = renderer.project(
        np.array(head_center) + blush_unit * np.array(HEAD_RADII)
    )
    for offset in (0, 1):
        put(
            canvas,
            column=math.floor(blush_column) + offset - 1,
            row=math.floor(blush_row),
            glyph='p' if pose.blush > STRONG_BLUSH else 'X',
        )
