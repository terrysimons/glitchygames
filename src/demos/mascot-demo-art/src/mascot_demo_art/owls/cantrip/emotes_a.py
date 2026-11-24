"""Cantrip emotes, part A: happy, laugh, love, surprised, confused.  All face the viewer (south)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.cantrip.parts import (
    CROSS,
    DOT_GOLD,
    EXCLAIM,
    HASH,
    HEART,
    HEART_SMALL,
    PERCENT,
    QUESTION,
    SPARK,
    SPARK_BIG,
    TEAR,
    Pose,
)
from mascot_demo_art.owls.cantrip.renderer import make_frame

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation
    from mascot_demo_art.owls.cantrip.renderer import Overlay

# A wing raised above this angle (degrees above horizontal) is swept less far back
RAISED_WING_ABOVE: Final = -60
RAISED_SWEEP: Final = 20
LOWERED_SWEEP: Final = 50

# Happy: a hop with a wing flap, sparks in the air
HAPPY_FRAME_COUNT: Final = 6
HAPPY_BEAK_OPEN_LAST: Final = 3
HAPPY_RISE: Final = (0.0, 2.0, 2.6, 1.8, 0.0, 0.0)
HAPPY_SQUASH: Final = (0.92, 1.05, 1.05, 1.0, 0.93, 1.0)
HAPPY_WING: Final = (-80, -35, -10, -35, -80, -80)
HAPPY_ROLL: Final = (0, -5, 0, 5, 0, 0)
HAPPY_STARS: Final = (1, 2, 1, 2, 1, 0)
HAPPY_SPARKS: Final = {
    1: [(SPARK, 4, 10), (DOT_GOLD, 27, 14)],
    2: [(SPARK_BIG, 3, 8), (SPARK, 26, 12), (DOT_GOLD, 6, 18)],
    3: [(SPARK, 5, 6), (SPARK_BIG, 25, 10), (DOT_GOLD, 28, 20)],
    4: [(DOT_GOLD, 4, 12), (DOT_GOLD, 27, 8)],
}

# Laugh: shaking with tears
LAUGH_FRAME_COUNT: Final = 8
LAUGH_SHAKE_X: Final = (0, 1, 0, -1, 0, 1, 0, -1)
LAUGH_RISE: Final = (0, 1.2, 0, 1.2, 0, 1.2, 0, 1.2)
LAUGH_ROLL: Final = (-6, 6, -6, 6, -6, 6, -6, 6)
LAUGH_TEARS: Final = {
    1: [(TEAR, 7, 16), (TEAR, 24, 16)],
    2: [(TEAR, 6, 18), (TEAR, 25, 18)],
    3: [(TEAR, 5, 15), (TEAR, 26, 15)],
    5: [(TEAR, 7, 17), (TEAR, 24, 17)],
    6: [(TEAR, 5, 19), (TEAR, 26, 19)],
    7: [(TEAR, 6, 16), (TEAR, 25, 16)],
}

# Love: swaying with hearts rising
LOVE_FRAME_COUNT: Final = 8
LOVE_HEART_COUNT: Final = 3
LOVE_SMALL_HEART: Final = 1
LOVE_SWAY: Final = (0, 3, 5, 3, 0, -3, -5, -3)
LOVE_SQUASH: Final = (1.0, 1.02, 1.03, 1.02, 1.0, 1.02, 1.03, 1.02)
LOVE_STARS: Final = (1, 2, 1, 0, 1, 2, 1, 0)
# The head bobs on the frames that are this far into each half of the loop
LOVE_BOB_PHASE: Final = 2
LOVE_BOB_PERIOD: Final = 4

# Surprised: a jump with a gasp
SURPRISED_FRAME_COUNT: Final = 6
SURPRISED_RISE: Final = (0.0, 3.0, 3.4, 3.0, 0.0, 0.0)
SURPRISED_POP: Final = (0.0, 2.6, 3.0, 2.2, -0.6, 0.0)
SURPRISED_SQUASH: Final = (1.0, 1.08, 1.08, 1.04, 0.9, 1.0)
SURPRISED_WING: Final = (-78, -20, -8, -20, -75, -78)
SURPRISED_BEAK_OPEN_LAST: Final = 4
SURPRISED_BRIGHT_STARS_LAST: Final = 3
SURPRISED_RESTING_FRAMES: Final = frozenset({0, 5})
SURPRISED_RECOVERING_FRAME: Final = 4
SURPRISED_BANGS: Final = {
    1: [(EXCLAIM, 26, 4)],
    2: [(EXCLAIM, 26, 3), (SPARK, 4, 8)],
    3: [(EXCLAIM, 26, 4), (DOT_GOLD, 5, 10)],
    4: [(EXCLAIM, 26, 5)],
}

# Confused: the hat rolls side to side while question marks rise and a spell fizzles
CONFUSED_FRAME_COUNT: Final = 8
CONFUSED_ROLL: Final = (0, 6, 10, 6, 0, -6, -10, -6)
CONFUSED_LOOK: Final = (0, -1, -1, 0, 1, 1, 0, 0)
CONFUSED_STARS: Final = (1, 0, 1, 2, 1, 0, 1, 2)
CONFUSED_QUESTIONS: Final = [
    (QUESTION, 25, 6),
    (QUESTION, 25, 5),
    (QUESTION, 25, 4),
    (QUESTION, 25, 5),
    (QUESTION, 25, 6),
    (QUESTION, 25, 5),
    (QUESTION, 25, 4),
    (QUESTION, 25, 5),
]
CONFUSED_FIZZLES: Final = {
    1: [(HASH, 3, 4)],
    2: [(HASH, 3, 3), (DOT_GOLD, 8, 5), (DOT_GOLD, 2, 8)],
    3: [(PERCENT, 3, 5), (DOT_GOLD, 8, 3)],
    5: [(CROSS, 3, 5)],
    6: [(CROSS, 3, 4), (DOT_GOLD, 7, 6)],
    7: [(PERCENT, 3, 4)],
}
CONFUSED_PUZZLED_FRAMES: Final = frozenset({2, 6})
CONFUSED_RAISED_WING_FRAMES: Final = frozenset({2, 3, 4})


def hat_for(rise: float, pop: float = 0.0) -> float:
    """Hat height that keeps the tip inside the canvas while the body is lifted.

    Returns:
        The hat height.

    """
    return 9.0 - 1.5 * rise - 1.6 * pop


def happy() -> Animation:
    """Return the happy emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(HAPPY_FRAME_COUNT):
        pose = Pose(
            body_offset_y=HAPPY_RISE[frame_index],
            squash=HAPPY_SQUASH[frame_index],
            eyes='happy',
            hat_lift=1.4,
            beak_open=1 if 1 <= frame_index <= HAPPY_BEAK_OPEN_LAST else 0,
            blush=1,
            wing_angle=HAPPY_WING[frame_index],
            wing_sweep=RAISED_SWEEP
            if HAPPY_WING[frame_index] > RAISED_WING_ABOVE
            else LOWERED_SWEEP,
            hat_roll=HAPPY_ROLL[frame_index],
            tip_swing=-HAPPY_ROLL[frame_index] * 0.5,
            hat_height=hat_for(HAPPY_RISE[frame_index], 1.4),
            tip_droop=0.6,
            stars=HAPPY_STARS[frame_index],
            shadow=1.0 - 0.12 * HAPPY_RISE[frame_index],
            feet='stand',
        )
        frames.append(make_frame(pose, overlays=HAPPY_SPARKS.get(frame_index, ())))
    return ('emote_happy', 0.15, frames)


def laugh() -> Animation:
    """Return the laugh emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(LAUGH_FRAME_COUNT):
        pose = Pose(
            body_offset_x=LAUGH_SHAKE_X[frame_index],
            body_offset_y=LAUGH_RISE[frame_index],
            squash=1.04 if frame_index % 2 else 0.95,
            eyes='happy',
            hat_lift=1.4,
            beak_open=1,
            blush=1,
            wing_angle=-52 if frame_index % 2 else -64,
            wing_sweep=40,
            hat_roll=LAUGH_ROLL[frame_index],
            tip_swing=-LAUGH_ROLL[frame_index] * 0.5,
            hat_height=hat_for(LAUGH_RISE[frame_index], 1.4),
            head_offset_y=0.5 if frame_index % 2 else -0.3,
            shadow=1.0 - 0.1 * LAUGH_RISE[frame_index],
        )
        frames.append(make_frame(pose, overlays=LAUGH_TEARS.get(frame_index, ())))
    return ('emote_laugh', 0.1, frames)


def love() -> Animation:
    """Return the love emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(LOVE_FRAME_COUNT):
        hearts: list[Overlay] = []
        for heart_index in range(LOVE_HEART_COUNT):
            phase = (frame_index / LOVE_FRAME_COUNT + heart_index / LOVE_HEART_COUNT) % 1.0
            column = 6 + heart_index * 8 + round(2 * math.sin(phase * math.tau + heart_index))
            row = round(14 - phase * 10)
            heart = HEART_SMALL if heart_index == LOVE_SMALL_HEART else HEART
            hearts.append((heart, column, row))
        pose = Pose(
            squash=LOVE_SQUASH[frame_index],
            eyes='heart',
            hat_lift=1.8,
            hat_height=6.0,
            blush=1,
            hat_roll=LOVE_SWAY[frame_index],
            tip_swing=-LOVE_SWAY[frame_index] * 0.3,
            wing_angle=-64,
            wing_sweep=60,
            stars=LOVE_STARS[frame_index],
            head_offset_y=0.3 if frame_index % LOVE_BOB_PERIOD == LOVE_BOB_PHASE else 0,
        )
        frames.append(make_frame(pose, overlays=hearts))
    return ('emote_love', 0.18, frames)


def surprised() -> Animation:
    """Return the surprised emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(SURPRISED_FRAME_COUNT):
        if frame_index in SURPRISED_RESTING_FRAMES:
            hat_height = 9.0
        elif frame_index != SURPRISED_RECOVERING_FRAME:
            hat_height = 3.8
        else:
            hat_height = 8.0
        pose = Pose(
            body_offset_y=SURPRISED_RISE[frame_index],
            squash=SURPRISED_SQUASH[frame_index],
            hat_lift=SURPRISED_POP[frame_index],
            eyes='wide' if frame_index else 'normal',
            beak_open=1 if 1 <= frame_index <= SURPRISED_BEAK_OPEN_LAST else 0,
            wing_angle=SURPRISED_WING[frame_index],
            wing_sweep=(
                RAISED_SWEEP if SURPRISED_WING[frame_index] > RAISED_WING_ABOVE else LOWERED_SWEEP
            ),
            tip_droop=0.45 if frame_index == 0 else 0.0,
            tip_swing=-2.0 if frame_index else 0.0,
            tip_back=0.5 if frame_index else 3.5,
            hat_height=hat_height,
            stars=2 if 1 <= frame_index <= SURPRISED_BRIGHT_STARS_LAST else 1,
            feet='stand',
            shadow=1.0 - 0.1 * SURPRISED_RISE[frame_index],
            hat_pitch=-4 if frame_index else 0,
        )
        frames.append(make_frame(pose, overlays=SURPRISED_BANGS.get(frame_index, ())))
    return ('emote_surprised', 0.14, frames)


def confused() -> Animation:
    """Return the confused emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(CONFUSED_FRAME_COUNT):
        pose = Pose(
            squash=1.0 + 0.01 * (frame_index % 2),
            hat_roll=CONFUSED_ROLL[frame_index],
            tip_swing=-CONFUSED_ROLL[frame_index] * 0.5,
            tip_droop=0.6,
            eyes='normal',
            look_offset_x=CONFUSED_LOOK[frame_index],
            look_offset_y=-1 if frame_index in CONFUSED_PUZZLED_FRAMES else 0,
            lid_slant=0.0,
            wing_angle=-78,
            wing_left_angle=-40 if frame_index in CONFUSED_RAISED_WING_FRAMES else -78,
            wing_sweep=40,
            stars=CONFUSED_STARS[frame_index],
            head_offset_y=0.4 if frame_index in CONFUSED_PUZZLED_FRAMES else 0,
        )
        overlays = [CONFUSED_QUESTIONS[frame_index], *CONFUSED_FIZZLES.get(frame_index, [])]
        frames.append(make_frame(pose, overlays=overlays))
    return ('emote_confused', 0.2, frames)


def animations() -> list[Animation]:
    """Return the five emotes of part A.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [happy(), laugh(), love(), surprised(), confused()]
