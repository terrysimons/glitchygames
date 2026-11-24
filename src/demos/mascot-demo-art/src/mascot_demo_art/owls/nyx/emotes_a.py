"""Nyx emotes, set A: happy, laugh, love, surprised, confused.

Each faces the viewer, 8 frames, looping.
"""

from __future__ import annotations

import math
from operator import itemgetter
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.nyx.owl import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_COUNT: Final = 8

PALETTE_EXTENSION: Final = {
    'L': (255, 120, 150),  # heart rose
    'm': (190, 52, 104),  # heart shade
    'M': (255, 200, 214),  # heart highlight
    's': (190, 150, 255),  # confusion violet
    'T': (118, 82, 206),  # confusion violet shade
}

# The owl's own eye shapes plus the hearts of the love emote
EYE_SHAPES: Final = {**EYE_GLYPHS, 'heart': ['...', 'm.m', 'LML', '.L.', '...']}

HEART_BIG: Final = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL: Final = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY: Final = ['m.m', 'mLm', '.m.']
SPARKLE: Final = ['.y.', 'yQy', '.y.']
SPARKLE_DOT: Final = ['y']
TEAR: Final = ['.y.', 'yOy', '.y.']
QUESTION: Final = ['.sss.', 'sT.sT', '...sT', '..sT.', '..s..', '.....', '..s..']
QUESTION_SMALL: Final = ['sss', 'T.s', '.sT', '...', '.s.']
EXCLAIM: Final = ['OP', 'OP', 'OP', 'O.', 'OP', '..', 'OP']

# A mouth this size or more is the wide laugh
WIDE_MOUTH: Final = 2
# The closed beak's top-left cell, where none is found
DEFAULT_BEAK_CELL: Final = (15, 15)
# A four-frame cycle's first half (frames before this) differs from its second
CYCLE_HALF: Final = 2
# Hearts shrink as they rise: big before the first progress, small before the second
HEART_BIG_UNTIL: Final = 3
HEART_SMALL_UNTIL: Final = 6

type Prop = tuple[list[str], int, int]


def beak_cell(canvas: Canvas) -> tuple[int, int]:
    """Find the top-left cell of the two-pixel beak (so poses that move the head need no math).

    Returns:
        The cell.

    """
    cells = [(x, y) for x, y in canvas.grid.cells() if canvas.get(x=x, y=y) == 'B']
    return min(cells, key=itemgetter(1, 0)) if cells else DEFAULT_BEAK_CELL


def mouth(canvas: Canvas, size: int) -> None:
    """Open beak over the closed one: size 1 a small gape, 2 a wide laugh."""
    left, top = beak_cell(canvas)
    if size >= WIDE_MOUTH:
        canvas.bitmap(rows=['BBBB', 'oVVo', '.oo.'], x=left - 1, y=top)
    else:
        canvas.bitmap(rows=['BB', 'oo', 'oo'], x=left, y=top)


def build(pose: Pose, props: list[Prop], mouth_size: int = 0) -> Frame:
    """Draw the owl facing the viewer with its props (and a mouth, when ``mouth_size`` is set).

    Returns:
        The frame's rows.

    """
    canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
    if mouth_size:
        mouth(canvas, mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_happy() -> list[Frame]:
    """Glad little hops: crouch, spring (feet up, shadow shrinks), land.

    Joyful ^ ^ eyes, sparkles twinkling.

    Returns:
        The frames.

    """
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        eyes = 'joy' if index % 2 == 0 else 'happy'
        pose = Pose(
            body_offset_y=crouch[index] - (air[index] if air[index] > 1 else 0),
            breath=1.0 if crouch[index] else 0.3,
            eye_left=eyes,
            eye_right=eyes,
            tuft_lift=air[index] * 0.5,
            tail_sway=(1.5, 0.0, -1.5, 0.0)[index % 4],
            star_phase=index,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        phase = index % 4
        props: list[Prop] = [
            (SPARKLE if phase < CYCLE_HALF else SPARKLE_DOT, 2, 5),
            (SPARKLE if phase >= CYCLE_HALF else SPARKLE_DOT, 27, 7),
            (SPARKLE_DOT if phase % 2 else SPARKLE, 26, 18),
            (SPARKLE if phase == 1 else SPARKLE_DOT, 3, 17),
        ]
        frames.append(build(pose, props, mouth_size=1 if air[index] else 0))
    return frames


def emote_laugh() -> list[Frame]:
    """Whole body shakes with laughter: head thrown back, eyes squeezed shut, wide beak.

    Tears of joy fall.

    Returns:
        The frames.

    """
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    bounce = (0, -1, 0, -1, 0, -1, 0, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_offset_x=shake[index],
            body_offset_y=bounce[index],
            head_offset_y=-1 if index % 2 else 0,
            breath=1.0 if index % 2 else 0.4,
            eye_left='laugh_left',
            eye_right='laugh_right',
            tuft_lift=0.5 * (index % 2),
            tail_sway=(2.0, -2.0)[index % 2],
            star_phase=index,
            head_nod=8.0,
            shadow=0.9,
        )
        drop = index % 4
        props: list[Prop] = [
            (TEAR, 3 + (index % 2), 11 + drop * 2),
            (TEAR, 26 - (index % 2), 11 + ((drop + 2) % 4) * 2),
            (SPARKLE_DOT, 4, 4),
            (SPARKLE_DOT, 27, 5),
        ]
        frames.append(build(pose, props, mouth_size=2))
    return frames


def emote_love() -> list[Frame]:
    """Swoony sway with heart eyes; hearts float up and out of the head, at three heights.

    Returns:
        The frames.

    """
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_offset_x=sway[index],
            head_offset_x=sway[index],
            breath=0.5 + 0.5 * math.sin(index * math.pi / 4),
            eye_left='heart',
            eye_right='heart',
            tuft_lift=0.6,
            tail_sway=2.0 * sway[index],
            star_phase=index,
            gem=1.0,
            glow=0.9,
        )
        props: list[Prop] = []
        for x, start in ((21, 0), (6, 3), (14, 5)):
            progress = (index + start) % 8
            # The lowest heart rises to y 2.9 (progress 7 at most): every heart is on the frame
            y = 12 - progress * 1.3
            bitmap = (
                HEART_BIG
                if progress < HEART_BIG_UNTIL
                else (HEART_SMALL if progress < HEART_SMALL_UNTIL else HEART_TINY)
            )
            props.append((bitmap, x, max(1, round(y))))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[Frame]:
    """A startled jump: eyes go huge with pinprick pupils, ears shoot up, feet leave the ground.

    Returns:
        The frames.

    """
    rise = (0, -2, -2, -2, -1, -2, -2, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_offset_y=rise[index],
            breath=1.0,
            eye_left='tiny' if index % 4 < CYCLE_HALF else 'wide',
            eye_right='tiny' if index % 4 < CYCLE_HALF else 'wide',
            tuft_lift=1.5,
            tail_lift=-2.0,
            tail_sway=(0.0, 1.0, 0.0, -1.0)[index % 4],
            star_phase=index,
            shadow=1.0 + rise[index] * 0.12,
            left_foot_lift=-rise[index],
            right_foot_lift=-rise[index],
        )
        flash = index % 2 == 0
        props: list[Prop] = [
            (EXCLAIM, 27, 2 if flash else 3),
            (SPARKLE if flash else SPARKLE_DOT, 3, 6),
            (SPARKLE_DOT if flash else SPARKLE, 3, 20),
            (SPARKLE if not flash else SPARKLE_DOT, 27, 19),
        ]
        frames.append(build(pose, props, mouth_size=1))
    return frames


def emote_confused() -> list[Frame]:
    """Head tilts side to side, one eye wide and one tiny, glancing around.

    Violet question marks drift above.

    Returns:
        The frames.

    """
    tilt = (0, 1, 1, 0, 0, -1, -1, 0)
    glance = (0, 20.0, 20.0, 0, 0, -20.0, -20.0, 0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            head_offset_x=tilt[index],
            head_turn=glance[index] * 0.5,
            eye_left='wide' if index % 4 < CYCLE_HALF else 'open',
            eye_right='tiny' if index % 4 < CYCLE_HALF else 'open',
            eye_look_azimuth=glance[index] * 0.4,
            pupil_offset_x=glance[index] / 20.0,
            tuft_lift=(1.0 if tilt[index] > 0 else -1.0) * 0.5,
            tail_sway=-tilt[index] * 2.0,
            star_phase=index,
        )
        bob = (0, 1, 1, 0, 0, 1, 1, 0)[index]
        props: list[Prop] = [
            (QUESTION, 22, 2 + bob),
            (QUESTION_SMALL, 4, 5 - bob if index % 2 == 0 else 5),
        ]
        if index % 4 >= CYCLE_HALF:
            props.append((QUESTION_SMALL, 26, 13))
        frames.append(build(pose, props))
    return frames


def animations() -> list[Animation]:
    """Return the five emote animations of this set.

    Returns:
        The animations.

    """
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
