"""emote_sad, emote_angry, emote_sleepy, emote_thinking (the AI loading animation), emote_idea."""

from functools import partial
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.ohm.parts import (
    BULB_OFF,
    BULB_ON,
    LARGE_Z,
    PUFF,
    SMALL_Z,
    VEIN,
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

COUNT: Final = 8

# Sad
SAD_DROP: Final = (0, 1, 2, 3, 4, 0, 1, 2)
SAD_SQUASH: Final = (0.95, 0.95, 0.94, 0.94, 0.94, 0.95, 0.95, 0.94)
SAD_GEM: Final = (1, 1, 0, 0, 0, 1, 1, 0)
SAD_TEAR_SPREAD: Final = 4.3
SAD_TEAR_FALL: Final = 1.6
SAD_TEAR_WELL: Final = 0.5
SAD_TEAR_WELL_LIMIT: Final = 2

# Angry
ANGRY_SHAKE: Final = (0, 1, 0, -1, 0, 1, 0, -1)
ANGRY_STEAM: Final = (0, 1, 2, 3, 0, 1, 2, 3)
ANGRY_SHAKING_FRAMES: Final = frozenset({1, 3, 5, 7})
ANGRY_STEAM_CYCLE: Final = 4
ANGRY_STEAM_VISIBLE: Final = 3

# Sleepy
SLEEPY_OPENNESS: Final = (0.4, 0.3, 0.2, 0.1, 0.0, 0.0, 0.1, 0.3)
SLEEPY_EYE_STYLE: Final = (
    'normal',
    'normal',
    'normal',
    'normal',
    'closed',
    'closed',
    'normal',
    'normal',
)
SLEEPY_MINIMUM_OPENNESS: Final = 0.15
SLEEPY_NOD: Final = (0, 0, 1, 1, 1, 1, 0, 0)
SLEEPY_SQUASH: Final = (1.0, 1.02, 1.03, 1.03, 1.02, 1.0, 0.98, 0.98)
SLEEPY_GEM: Final = (1, 1, 0, 0, 0, 0, 1, 1)
# The Z drifts up to the right over four frames and is small for the first four of eight; from the
# fifth frame on a second small Z follows it
SLEEPY_Z_CYCLE: Final = 4
SLEEPY_LARGE_Z_FROM: Final = 4
SLEEPY_SECOND_Z_FROM: Final = 4

# Thinking
THINKING_DOT_COUNT_CYCLE: Final = 4
THINKING_BAND_CYCLE: Final = 4
THINKING_BAND_LAST: Final = 3
THINKING_COMET_START: Final = -128
THINKING_COMET_STEP: Final = 32
THINKING_DOT_PITCH: Final = 3

# Idea
IDEA_HOP: Final = (0, 0, -1, -3, -2, -1, 0, 0)
IDEA_BULB_LIT: Final = (False, False, False, True, True, True, True, True)
IDEA_BRIGHT_FROM: Final = 3
IDEA_FEET_UP: Final = -2
IDEA_RAYS_FRAMES: Final = frozenset({3, 4})
IDEA_RAYS: Final = ((24, 2), (29, 2), (23, 6), (29, 7))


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


def _tears(canvas: Canvas, body: BodyFrame, *, drop: int) -> None:
    """Stamp the sad tears welling and falling from both eyes."""
    for side in (-1, 1):
        x = body.center_x + side * SAD_TEAR_SPREAD + (0.5 if side > 0 else -0.5)
        if drop > 0:
            put(canvas, x=x, y=17 + drop * SAD_TEAR_FALL, glyph='m')
            put(canvas, x=x, y=18 + drop * SAD_TEAR_FALL, glyph='M')
        put(canvas, x=x, y=16 + min(drop, SAD_TEAR_WELL_LIMIT) * SAD_TEAR_WELL, glyph='m')


def _sad_frame(index: int) -> tuple[Pose, Extras]:
    """Return the sad emote's pose and tears for one frame.

    Returns:
        The pose and the props.

    """
    return Pose(
        slant=-0.9,
        openness=0.5,
        look_offset_y=1,
        squash=SAD_SQUASH[index],
        halo_glow=1,
        gem=SAD_GEM[index],
        halo_offset_y=1,
        body_offset_y=0,
    ), partial(_tears, drop=SAD_DROP[index])


def sad() -> list[Frame]:
    """Return the sad emote: a drooping slump with falling tears.

    Returns:
        The frames.

    """
    return build(count=COUNT, make=_sad_frame)


def _steam(canvas: Canvas, _body: BodyFrame, *, index: int) -> None:
    """Stamp the steam puffs rising either side and the angry vein."""
    for side, offset in ((-1, 0), (1, 2)):
        rise = (ANGRY_STEAM[index] + offset) % ANGRY_STEAM_CYCLE
        if rise < ANGRY_STEAM_VISIBLE:
            stamp(canvas, x=2 if side < 0 else 26, y=10 - rise * 2, rows=PUFF)
    if index % 2 == 0:
        stamp(canvas, x=24, y=3, rows=VEIN)


def _angry_frame(index: int) -> tuple[Pose, Extras]:
    """Return the angry emote's pose and steam for one frame.

    Returns:
        The pose and the props.

    """
    return Pose(
        slant=1.0,
        openness=0.55,
        body_offset_x=ANGRY_SHAKE[index] * (1 if index in ANGRY_SHAKING_FRAMES else 0),
        squash=0.97 if index % 2 else 1.0,
        halo_glow=2 if index % 2 else 3,
        gem=3,
        gem_tint='red',
        band_lit=-1,
        look_offset_y=1,
    ), partial(_steam, index=index)


def angry() -> list[Frame]:
    """Return the angry emote: a trembling red-gemmed glare with steam.

    Returns:
        The frames.

    """
    return build(count=COUNT, make=_angry_frame)


def _sleepy_dreams(canvas: Canvas, _body: BodyFrame, *, phase: int) -> None:
    """Stamp the drifting Z, and a second small one once the sleeper is deep."""
    stamp(
        canvas,
        x=22 + (phase % SLEEPY_Z_CYCLE),
        y=8 - phase % SLEEPY_Z_CYCLE * 1,
        rows=SMALL_Z if phase % COUNT < SLEEPY_LARGE_Z_FROM else LARGE_Z,
    )
    if phase >= SLEEPY_SECOND_Z_FROM:
        stamp(canvas, x=24, y=max(2, 5 - (phase - SLEEPY_SECOND_Z_FROM) * 1), rows=SMALL_Z)


def _sleepy_frame(index: int) -> tuple[Pose, Extras]:
    """Return the sleepy emote's pose and Zs for one frame.

    Returns:
        The pose and the props.

    """
    return Pose(
        openness=max(SLEEPY_OPENNESS[index], SLEEPY_MINIMUM_OPENNESS),
        eye_style=SLEEPY_EYE_STYLE[index],
        look_offset_y=1,
        squash=SLEEPY_SQUASH[index],
        halo_glow=1,
        gem=SLEEPY_GEM[index],
        body_offset_y=SLEEPY_NOD[index],
    ), partial(_sleepy_dreams, phase=index)


def sleepy() -> list[Frame]:
    """Return the sleepy emote: a nodding blink-down with drifting Zs.

    Returns:
        The frames.

    """
    return build(count=COUNT, make=_sleepy_frame)


def _thinking_dots(canvas: Canvas, _body: BodyFrame, *, index: int) -> None:
    """Stamp the loading dots, one more each frame."""
    for dot in range(index % THINKING_DOT_COUNT_CYCLE):
        stamp(
            canvas, x=22 + dot * THINKING_DOT_PITCH, y=3 if dot % 2 == 0 else 4, rows=['CC', 'CC']
        )


def _thinking_frame(index: int) -> tuple[Pose, Extras]:
    """Return the thinking emote's pose and loading dots for one frame.

    Returns:
        The pose and the props.

    """
    band = index % THINKING_BAND_CYCLE
    return Pose(
        openness=0.7,
        look_offset_x=1,
        look_offset_y=-1,
        halo_comet=THINKING_COMET_START + index * THINKING_COMET_STEP,
        band_lit=band if band < THINKING_BAND_LAST else -1,
        halo_glow=2,
        gem=2,
        halo_offset_x=0,
    ), partial(_thinking_dots, index=index)


def thinking() -> list[Frame]:
    """Return the thinking emote, the AI loading animation: a halo comet, a band chase, dots.

    Returns:
        The frames.

    """
    return build(count=COUNT, make=_thinking_frame)


def _bulb(canvas: Canvas, _body: BodyFrame, *, index: int) -> None:
    """Stamp the idea bulb above the head, with rays when it flashes on."""
    if index >= 1:
        stamp(
            canvas,
            x=25,
            y=3 + (1 if index == 1 else 0),
            rows=BULB_ON if IDEA_BULB_LIT[index] else BULB_OFF,
        )
    if IDEA_BULB_LIT[index] and index in IDEA_RAYS_FRAMES:
        for ray_x, ray_y in IDEA_RAYS:
            put(canvas, x=ray_x, y=ray_y, glyph='Y')


def _idea_frame(index: int) -> tuple[Pose, Extras]:
    """Return the idea emote's pose and bulb for one frame.

    Returns:
        The pose and the props.

    """
    hop = IDEA_HOP[index]
    return Pose(
        openness=0.95 if index >= IDEA_BRIGHT_FROM else 0.7,
        look_offset_y=-1,
        body_offset_y=hop,
        legs='dangle' if hop < IDEA_FEET_UP else 'stand',
        halo_offset_y=-1 if hop < IDEA_FEET_UP else 0,
        halo_glow=3 if index >= IDEA_BRIGHT_FROM else 2,
        gem=3 if index >= IDEA_BRIGHT_FROM else 2,
        band_glow=1 if index in IDEA_RAYS_FRAMES else 0,
        left_lift=1 if hop else 0,
        right_lift=1 if hop else 0,
    ), partial(_bulb, index=index)


def idea() -> list[Frame]:
    """Return the idea emote: a hop and a light bulb switching on.

    Returns:
        The frames.

    """
    return build(count=COUNT, make=_idea_frame)


def animations() -> list[Animation]:
    """Return this module's five emotes.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_sad', 0.25, sad()),
        ('emote_angry', 0.15, angry()),
        ('emote_sleepy', 0.3, sleepy()),
        ('emote_thinking', 0.2, thinking()),
        ('emote_idea', 0.18, idea()),
    ]
