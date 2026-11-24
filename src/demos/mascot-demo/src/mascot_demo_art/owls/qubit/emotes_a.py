"""emote_happy, emote_laugh, emote_love, emote_surprised, emote_confused (all facing the viewer)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.qubit.parts import (
    BANG,
    HEART,
    HEART_TINY,
    QUESTION,
    SPARK_DOT,
    SPARKLE,
    Pose,
    draw_qubit,
    spin,
    stamp,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.qubit.parts import Canvas, Overlay

TEAR: Final = ['t']
QUESTION_ALTERNATE: Final = ['.T.', 'T.T', '..T', '.T.', '...', '.T.']

# Happy: a little hop, sparkles, a blush
HAPPY_COUNT: Final = 6
HAPPY_HOP: Final = (0, -1, -2, -1, 0, 0)
HAPPY_GHOST_OFFSET_X: Final = (5, 4, 3, 4, 5, 5)
HAPPY_STATE: Final = (0.0, 0.0, 0.5, 1.0, 1.0, 0.5)
HAPPY_TAIL_SWING: Final = (0, 1, 2, 1, 0, -1)
HAPPY_TUFT_FRAMES: Final = frozenset({1, 2, 3})
HAPPY_ORBIT_START_DEGREES: Final = 30
# Where the sparkles sit; each frame shows three
SPARKLE_SPOTS: Final = ((6, 6), (26, 5), (4, 13), (27, 12), (7, 3), (25, 9))
SPARKLES_PER_FRAME: Final = 3
# The shadow shrinks by this fraction of a pixel of hop
HAPPY_SHADOW_PER_HOP: Final = 0.1

# Laugh: a shake, tears
LAUGH_COUNT: Final = 8
LAUGH_SHAKE: Final = (0, 1, 0, -1, 0, 1, 0, -1)
LAUGH_SQUASH: Final = (1.0, 0.97, 1.03, 0.97, 1.03, 0.97, 1.03, 0.97)
LAUGH_STATE: Final = (0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5)
LAUGH_TUFT: Final = (0, 1, 0, 1, 0, 1, 0, 1)
LAUGH_ORBIT_START_DEGREES: Final = 10
TEAR_CENTER_X: Final = 16
TEAR_SIDE_DISTANCE: Final = 5.2
TEAR_TOP: Final = 15
TEAR_STEP: Final = 1.5
TEAR_PHASES: Final = 4

# Love: hearts rise, the ghost drifts in and entangles, then drifts out
LOVE_COUNT: Final = 8
LOVE_GHOST_OFFSET_X: Final = (5, 4, 3, 2, 1, 2, 3, 4)
LOVE_BODY_OFFSET_Y: Final = (0, -1, 0, -1, 0, -1, 0, -1)
LOVE_ORBIT_RADIUS: Final = 10.0
LOVE_TUFT_SPREAD: Final = 0.5
HEARTS: Final = 3
HEART_COLUMN: Final = (0, 4, 1)
HEART_LEFT: Final = 20
HEART_SWAY: Final = 1.5
HEART_TOP: Final = 12
HEART_RISE: Final = 1.4
HEART_PHASE_STEP: Final = 0.8
HEART_GONE_ABOVE: Final = -2
HEART_PHASES: Final = 8

# Surprised: a jump, an exclamation mark
SURPRISED_COUNT: Final = 6
SURPRISED_JUMP: Final = (0, -3, -2, -1, 0, 0)
SURPRISED_GHOST_OFFSET_X: Final = (5, 6, 6, 6, 5, 5)
SURPRISED_SQUASH: Final = (1.0, 1.08, 1.06, 1.0, 0.96, 1.0)
SURPRISED_STATE: Final = (0.0, 1.0, 0.0, 1.0, 0.5, 0.0)
SURPRISED_SHADOW: Final = (1.0, 0.6, 0.7, 0.9, 1.0, 1.0)
SURPRISED_ORBIT_START_DEGREES: Final = 40
# The beak opens and the tufts spring up on these frames
SURPRISED_BEAK_FRAMES: Final = frozenset({1, 2, 3})
SURPRISED_TUFT_FRAMES: Final = frozenset({1, 2})
# The exclamation mark appears on the second frame and drops a pixel after this one
BANG_FIRST_FRAME: Final = 1
BANG_DROP_AFTER_FRAME: Final = 3
BANG_X: Final = 25
BANG_Y: Final = 2

# Confused: the ghost cannot decide which side to stand on
CONFUSED_COUNT: Final = 8
CONFUSED_GHOST_OFFSET_X: Final = (5, 3, 0, -3, -5, -3, 0, 3)
CONFUSED_LOOK: Final = (-1, -1, 0, 1, 1, 1, 0, -1)
CONFUSED_SWAY: Final = (0, 1.5, 2, 1.5, 0, -1.5, -2, -1.5)
CONFUSED_STATE: Final = (0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5)
CONFUSED_TUFT: Final = (0, 0, 1.5, 0, 0, 0, 1.5, 0)
CONFUSED_TAIL_SWING: Final = (0, 1, 2, 1, 0, -1, -2, -1)
CONFUSED_OPENNESS_FAR: Final = 0.45
CONFUSED_TUFT_SPREAD: Final = -0.6
# The frame (within each group of four) the owl glances up on
CONFUSED_LOOK_UP_PHASE: Final = 2
CONFUSED_ORBIT_WOBBLE_DEGREES: Final = 25
QUESTION_MARKS: Final = 2
QUESTION_PHASES: Final = 8
QUESTION_VISIBLE_PHASES: Final = 6
QUESTION_LEFT: Final = 22
QUESTION_SPACING: Final = 4
QUESTION_TOP: Final = 8
QUESTION_RISE: Final = 0.9


def sparkle_overlay(index: int) -> Overlay:
    """Return the overlay of sparkles for one happy frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        for spot in range(SPARKLES_PER_FRAME):
            x, y = SPARKLE_SPOTS[(index + spot * 2) % 6]
            if (index + spot) % 2 == 0:
                stamp(canvas, x=x - 1, y=y - 1, rows=SPARKLE)
            else:
                stamp(canvas, x=x, y=y, rows=SPARK_DOT)

    return overlay


def happy() -> Animation:
    """Return the happy emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames = [
        draw_qubit(
            Pose(
                body_offset_y=HAPPY_HOP[index],
                eye_style='happy',
                ghost_offset_x=HAPPY_GHOST_OFFSET_X[index],
                state=HAPPY_STATE[index],
                orbit=spin(index=index, count=HAPPY_COUNT, offset=HAPPY_ORBIT_START_DEGREES),
                tuft_offset_y=1.0 if index in HAPPY_TUFT_FRAMES else 0.0,
                shadow=1.0 + HAPPY_SHADOW_PER_HOP * HAPPY_HOP[index] / 2,
                wings='folded',
                blush=1,
                tail_swing=HAPPY_TAIL_SWING[index],
            ),
            sparkle_overlay(index),
        )
        for index in range(HAPPY_COUNT)
    ]
    return ('emote_happy', 0.15, frames)


def tear_overlay(tear_phase: int) -> Overlay:
    """Return the overlay of tears for one laugh frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        for side in (-1, 1):
            x = TEAR_CENTER_X + side * TEAR_SIDE_DISTANCE
            for drop in range(2):
                y = TEAR_TOP + (tear_phase + drop * 2) % TEAR_PHASES * TEAR_STEP
                stamp(canvas, x=x + side * (1 + drop * 0.5), y=y, rows=TEAR)

    return overlay


def laugh() -> Animation:
    """Return the laugh emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[Frame] = []
    for index in range(LAUGH_COUNT):
        shake = LAUGH_SHAKE[index]
        frames.append(
            draw_qubit(
                Pose(
                    body_offset_x=shake,
                    squash=LAUGH_SQUASH[index],
                    eye_style='happy',
                    beak_open=1 if index % 2 == 0 else 0,
                    state=LAUGH_STATE[index],
                    ghost_offset_x=5 + shake * -2,
                    ghost_offset_y=-1 - (index % 2) * 2,
                    orbit=spin(index=index, count=LAUGH_COUNT, offset=LAUGH_ORBIT_START_DEGREES),
                    tuft_offset_y=LAUGH_TUFT[index],
                    sway=shake * 0.8,
                    tail_swing=shake * 2,
                    blush=1,
                ),
                tear_overlay(index % TEAR_PHASES),
            )
        )
    return ('emote_laugh', 0.1, frames)


def heart_overlay(index: int) -> Overlay:
    """Return the overlay of rising hearts for one love frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        for heart in range(HEARTS):
            phase = (index + heart * 3) % HEART_PHASES
            x = (
                HEART_LEFT
                + HEART_COLUMN[heart]
                + int(math.sin(phase * HEART_PHASE_STEP) * HEART_SWAY)
            )
            y = HEART_TOP - phase * HEART_RISE
            if y > HEART_GONE_ABOVE:
                stamp(canvas, x=x, y=y, rows=HEART if heart == 0 else HEART_TINY)
        stamp(canvas, x=4, y=4 + (index % 3), rows=HEART_TINY)

    return overlay


def love() -> Animation:
    """Return the love emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames = [
        draw_qubit(
            Pose(
                eye_style='heart',
                blush=1,
                ghost_offset_x=LOVE_GHOST_OFFSET_X[index],
                ghost_offset_y=-1 - index % 2,
                state=0.5 + 0.5 * math.sin(index * math.pi / 4),
                body_offset_y=LOVE_BODY_OFFSET_Y[index],
                orbit=spin(index=index, count=LOVE_COUNT, offset=0),
                orbit_radius=LOVE_ORBIT_RADIUS,
                tuft_spread=LOVE_TUFT_SPREAD,
                sway=math.sin(index * math.pi / 4) * 1.0,
            ),
            heart_overlay(index),
        )
        for index in range(LOVE_COUNT)
    ]
    return ('emote_love', 0.18, frames)


def bang_overlay(index: int) -> Overlay:
    """Return the overlay of the exclamation mark for one surprised frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        if index >= BANG_FIRST_FRAME:
            stamp(
                canvas,
                x=BANG_X,
                y=BANG_Y + (1 if index > BANG_DROP_AFTER_FRAME else 0),
                rows=BANG,
            )

    return overlay


def surprised() -> Animation:
    """Return the surprised emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames = [
        draw_qubit(
            Pose(
                body_offset_y=SURPRISED_JUMP[index],
                squash=SURPRISED_SQUASH[index],
                openness=1.0,
                beak_open=1 if index in SURPRISED_BEAK_FRAMES else 0,
                ghost_offset_x=SURPRISED_GHOST_OFFSET_X[index],
                ghost_offset_y=-1,
                state=SURPRISED_STATE[index],
                orbit=spin(
                    index=index,
                    count=SURPRISED_COUNT,
                    offset=SURPRISED_ORBIT_START_DEGREES,
                    turns=1,
                ),
                tuft_offset_y=2.0 if index in SURPRISED_TUFT_FRAMES else 0.0,
                tuft_spread=1.0 if index in SURPRISED_TUFT_FRAMES else 0.0,
                shadow=SURPRISED_SHADOW[index],
                wings='folded',
            ),
            bang_overlay(index),
        )
        for index in range(SURPRISED_COUNT)
    ]
    return ('emote_surprised', 0.14, frames)


def question_overlay(index: int) -> Overlay:
    """Return the overlay of the two drifting question marks for one confused frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        for mark in range(QUESTION_MARKS):
            phase = (index + mark * 4) % QUESTION_PHASES
            if phase < QUESTION_VISIBLE_PHASES:
                x = QUESTION_LEFT + mark * QUESTION_SPACING + (phase % 2)
                stamp(
                    canvas,
                    x=x,
                    y=QUESTION_TOP - phase * QUESTION_RISE,
                    rows=QUESTION if mark == 0 else QUESTION_ALTERNATE,
                )

    return overlay


def confused() -> Animation:
    """Return the confused emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames = [
        draw_qubit(
            Pose(
                sway=CONFUSED_SWAY[index],
                openness=1.0,
                openness_far=CONFUSED_OPENNESS_FAR,
                look_offset_x=CONFUSED_LOOK[index],
                look_offset_y=-1 if index % 4 == CONFUSED_LOOK_UP_PHASE else 0,
                ghost_offset_x=CONFUSED_GHOST_OFFSET_X[index],
                state=CONFUSED_STATE[index],
                orbit=spin(index=index, count=CONFUSED_COUNT, offset=0)
                + (CONFUSED_ORBIT_WOBBLE_DEGREES if index % 2 else 0),
                orbit_radius=11.0,
                tuft_offset_y=CONFUSED_TUFT[index],
                tuft_spread=CONFUSED_TUFT_SPREAD,
                tail_swing=CONFUSED_TAIL_SWING[index],
            ),
            question_overlay(index),
        )
        for index in range(CONFUSED_COUNT)
    ]
    return ('emote_confused', 0.2, frames)


def animations() -> list[Animation]:
    """Return the five emotes of this module.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [happy(), laugh(), love(), surprised(), confused()]
