"""emote_happy, emote_laugh, emote_love, emote_surprised, emote_confused (all facing the viewer)."""

from functools import partial
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.ohm.parts import (
    BANG,
    HEART,
    QUESTION,
    SPARKLE,
    BodyFrame,
    Canvas,
    Extras,
    Pose,
    draw_ohm,
    put,
    stamp,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from mascot_demo_art.owl_sprite import Animation, Frame

type FrameMaker = Callable[[int], tuple[Pose, Extras]]

# Happy
HAPPY_COUNT: Final = 6
HAPPY_HOP: Final = (0, -2, -3, -1, 0, 0)
HAPPY_TWINKLE: Final = (None, 0, 1, 2, 1, None)
HAPPY_GLOW: Final = (2, 3, 3, 3, 2, 2)
HAPPY_BEAK_OPEN_FRAMES: Final = frozenset({2, 3})
# The feet dangle and the halo rises when the hop is higher than these
HAPPY_FEET_UP: Final = -2
HAPPY_HALO_UP: Final = -1
HAPPY_SPARKLE_ORIGIN: Final = (24, 2)

# Laugh
LAUGH_COUNT: Final = 8
LAUGH_BOUNCE: Final = (0, -1, 0, -2, 0, -1, 0, -2)
LAUGH_SQUASH: Final = (1.0, 1.04, 0.96, 1.04, 0.96, 1.04, 0.96, 1.04)
LAUGH_TEARS: Final = (0, 1, 2, 3, 0, 1, 2, 3)
LAUGH_HALO_UP: Final = -1
LAUGH_TEAR_ORIGIN: Final = (16, 14)
LAUGH_TEAR_REACH: Final = 7.5
LAUGH_TEAR_DRIFT: Final = 0.7
LAUGH_TEAR_FALL: Final = 1.2
LAUGH_TEAR_SPACING: Final = 3

# Love
LOVE_COUNT: Final = 8
LOVE_BODY_OFFSET_Y: Final = (0, -1, 0, -1, 0, -1, 0, -1)
LOVE_SQUASH: Final = (1.0, 1.03, 1.0, 1.03, 1.0, 1.03, 1.0, 1.03)
LOVE_HALO_GLOW: Final = (2, 3, 3, 2, 2, 3, 3, 2)
# Two hearts float up the sides, half a cycle apart; each is gone for the last of its cycle
LOVE_CYCLE: Final = 8
LOVE_RIGHT_HEART_LIFT_END: Final = 6
LOVE_RIGHT_HEART_VISIBLE: Final = 7
LOVE_LEFT_HEART_VISIBLE: Final = 6

# Surprised
SURPRISED_COUNT: Final = 6
SURPRISED_JUMP: Final = (0, -3, -4, -3, -1, 0)
SURPRISED_BANG_VISIBLE: Final = (False, True, True, True, True, True)
# Frames with the beak wide open and the shock marks showing
SURPRISED_SHOCK_FRAMES: Final = frozenset({1, 2})
SURPRISED_OPEN_BEAK_FRAMES: Final = frozenset({3, 4})
SURPRISED_BRIGHT_FRAMES: Final = frozenset({1, 2, 3})
SURPRISED_BANG_LOWERED_AFTER: Final = 3
SURPRISED_FEET_UP: Final = -2
SURPRISED_SHOCK_MARKS: Final = ((-9, -3), (-8, -1), (9, -3), (8, -1))

# Confused
CONFUSED_COUNT: Final = 8
CONFUSED_SWAY: Final = (0, 1, 1, 0, -1, -1, 0, 0)
CONFUSED_LOOK: Final = (0, 1, 1, 0, -1, -1, 0, 0)
CONFUSED_BOB: Final = (0, 0, -1, -1, 0, 0, -1, 0)
CONFUSED_GEM: Final = (2, 3, 3, 2, 1, 1, 2, 2)
CONFUSED_RAISED_FRAMES: Final = frozenset({2, 3})
CONFUSED_SLANT: Final = 0.4
CONFUSED_SLANT_HALF: Final = 2
CONFUSED_SLANT_PERIOD: Final = 4


def build(*, count: int, make: FrameMaker) -> list[Frame]:
    """Draw an emote: each frame's pose and props come from ``make``.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(count):
        pose, extras = make(index)
        frames.append(draw_ohm(pose, extras))
    return frames


def _twinkle(canvas: Canvas, _body: BodyFrame, *, step: int | None) -> None:
    """Stamp the happy sparkle, drifting diagonally as it twinkles."""
    if step is not None:
        stamp(
            canvas,
            x=HAPPY_SPARKLE_ORIGIN[0] + step,
            y=HAPPY_SPARKLE_ORIGIN[1] + step,
            rows=SPARKLE,
        )


def _happy_frame(index: int) -> tuple[Pose, Extras]:
    """Return the happy emote's pose and sparkle for one frame.

    Returns:
        The pose and the props.

    """
    hop = HAPPY_HOP[index]
    return Pose(
        eye_style='happy',
        blush=1,
        body_offset_y=hop,
        halo_glow=HAPPY_GLOW[index],
        gem=HAPPY_GLOW[index],
        beak_open=1 if index in HAPPY_BEAK_OPEN_FRAMES else 0,
        left_lift=1 if hop else 0,
        right_lift=1 if hop else 0,
        legs='dangle' if hop < HAPPY_FEET_UP else 'stand',
        halo_offset_y=-1 if hop < HAPPY_HALO_UP else 0,
        shadow=1.0 + 0.1 * hop,
    ), partial(_twinkle, step=HAPPY_TWINKLE[index])


def happy() -> list[Frame]:
    """Return the happy emote: a hop with a twinkling sparkle.

    Returns:
        The frames.

    """
    return build(count=HAPPY_COUNT, make=_happy_frame)


def _tears(canvas: Canvas, _body: BodyFrame, *, tears: int) -> None:
    """Stamp the laugh's tears streaming from both eyes."""
    for side in (-1, 1):
        for step in range(2):
            x = LAUGH_TEAR_ORIGIN[0] + side * LAUGH_TEAR_REACH + side * step * LAUGH_TEAR_DRIFT
            y = LAUGH_TEAR_ORIGIN[1] + tears * LAUGH_TEAR_FALL + step * LAUGH_TEAR_SPACING
            if tears or step == 0:
                put(canvas, x=x, y=y, glyph='m')
                put(canvas, x=x, y=y + 1, glyph='M')


def _laugh_frame(index: int) -> tuple[Pose, Extras]:
    """Return the laugh emote's pose and tears for one frame.

    Returns:
        The pose and the props.

    """
    return Pose(
        eye_style='happy',
        blush=1,
        body_offset_y=LAUGH_BOUNCE[index],
        squash=LAUGH_SQUASH[index],
        beak_open=2 if index % 2 == 0 else 1,
        halo_glow=3 if index % 2 else 2,
        gem=3 if index % 2 else 2,
        halo_offset_y=-1 if LAUGH_BOUNCE[index] < LAUGH_HALO_UP else 0,
        left_lift=index % 2,
        right_lift=(index + 1) % 2,
    ), partial(_tears, tears=LAUGH_TEARS[index])


def laugh() -> list[Frame]:
    """Return the laugh emote: bouncing squashes with streaming tears.

    Returns:
        The frames.

    """
    return build(count=LAUGH_COUNT, make=_laugh_frame)


def _hearts(canvas: Canvas, _body: BodyFrame, *, index: int) -> None:
    """Stamp the two hearts floating up either side of the head."""
    rise = index % LOVE_CYCLE
    if rise < LOVE_RIGHT_HEART_VISIBLE:
        stamp(canvas, x=23, y=8 - rise if rise < LOVE_RIGHT_HEART_LIFT_END else 2, rows=HEART)
    left_rise = (rise + 4) % LOVE_CYCLE
    if left_rise < LOVE_LEFT_HEART_VISIBLE:
        stamp(canvas, x=3, y=6 - left_rise * 0.6, rows=HEART)


def _love_frame(index: int) -> tuple[Pose, Extras]:
    """Return the love emote's pose and hearts for one frame.

    Returns:
        The pose and the props.

    """
    return Pose(
        eye_style='heart',
        blush=1,
        body_offset_y=LOVE_BODY_OFFSET_Y[index],
        squash=LOVE_SQUASH[index],
        band_glow=1 if index % 2 else 0,
        halo_glow=LOVE_HALO_GLOW[index],
        gem=3,
    ), partial(_hearts, index=index)


def love() -> list[Frame]:
    """Return the love emote: heart eyes and hearts floating up.

    Returns:
        The frames.

    """
    return build(count=LOVE_COUNT, make=_love_frame)


def _surprise_marks(canvas: Canvas, body: BodyFrame, *, index: int) -> None:
    """Stamp the exclamation mark, and the shock marks either side of the head at the start."""
    if SURPRISED_BANG_VISIBLE[index]:
        stamp(canvas, x=26, y=3 + (1 if index > SURPRISED_BANG_LOWERED_AFTER else 0), rows=BANG)
    if index in SURPRISED_SHOCK_FRAMES:  # shock marks either side of the head
        for offset_x, offset_y in SURPRISED_SHOCK_MARKS:
            put(
                canvas,
                x=body.center_x + offset_x + (1 if offset_x > 0 else 0),
                y=body.center_y + offset_y - 1,
                glyph='Y',
            )


def _surprised_frame(index: int) -> tuple[Pose, Extras]:
    """Return the surprised emote's pose and marks for one frame.

    Returns:
        The pose and the props.

    """
    jump = SURPRISED_JUMP[index]
    if index in SURPRISED_SHOCK_FRAMES:
        beak_open = 2
    else:
        beak_open = 1 if index in SURPRISED_OPEN_BEAK_FRAMES else 0
    return Pose(
        openness=1.0,
        beak_open=beak_open,
        body_offset_y=jump,
        legs='dangle' if jump < SURPRISED_FEET_UP else 'stand',
        halo_offset_y=-1 if jump < SURPRISED_FEET_UP else 0,
        halo_glow=3 if index in SURPRISED_BRIGHT_FRAMES else 2,
        gem=3,
        shadow=1.0 + 0.1 * jump,
        left_lift=1 if jump else 0,
        right_lift=1 if jump else 0,
    ), partial(_surprise_marks, index=index)


def surprised() -> list[Frame]:
    """Return the surprised emote: a jump, wide eyes and an exclamation mark.

    Returns:
        The frames.

    """
    return build(count=SURPRISED_COUNT, make=_surprised_frame)


def _question(canvas: Canvas, _body: BodyFrame, *, bob: int) -> None:
    """Stamp the question mark, bobbing with the head."""
    stamp(canvas, x=25, y=3 + bob * -1, rows=QUESTION)


def _confused_frame(index: int) -> tuple[Pose, Extras]:
    """Return the confused emote's pose and question mark for one frame.

    Returns:
        The pose and the props.

    """
    raised = index in CONFUSED_RAISED_FRAMES
    return Pose(
        halo_offset_x=CONFUSED_SWAY[index],
        look_offset_x=CONFUSED_LOOK[index],
        look_offset_y=-1 if raised else 0,
        openness=0.75,
        slant=CONFUSED_SLANT * (1 if index % CONFUSED_SLANT_PERIOD < CONFUSED_SLANT_HALF else -1),
        halo_glow=2,
        gem=CONFUSED_GEM[index],
        body_offset_y=CONFUSED_BOB[index] if raised else 0,
    ), partial(_question, bob=CONFUSED_BOB[index])


def confused() -> list[Frame]:
    """Return the confused emote: a sway, a sideways look and a bobbing question mark.

    Returns:
        The frames.

    """
    return build(count=CONFUSED_COUNT, make=_confused_frame)


def animations() -> list[Animation]:
    """Return this module's five emotes.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_happy', 0.15, happy()),
        ('emote_laugh', 0.1, laugh()),
        ('emote_love', 0.18, love()),
        ('emote_surprised', 0.14, surprised()),
        ('emote_confused', 0.2, confused()),
    ]
