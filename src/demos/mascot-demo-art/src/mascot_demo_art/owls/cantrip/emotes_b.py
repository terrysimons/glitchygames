"""Cantrip emotes, part B: sad, angry, sleepy, thinking (the AI loading animation), idea.

All face the viewer.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.cantrip.parts import (
    BULB,
    DOT_GOLD,
    PUFF,
    PUFF_BIG,
    SPARK,
    TEAR,
    Z_BIG,
    Z_SMALL,
    Pose,
)
from mascot_demo_art.owls.cantrip.renderer import make_frame

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation
    from mascot_demo_art.owls.cantrip.renderer import Overlay

FRAME_COUNT: Final = 8

# Sad: drooping, crying, with a failed little spell
# (column of the tear, frame offset into its fall)
SAD_TEAR_SOURCES: Final = ((8, 0), (23, 4))
SAD_PUFF_FRAMES: Final = frozenset({2, 3, 4})
SAD_PUFF_FIRST_FRAME: Final = 2

# Angry: shaking, steaming
ANGRY_SHAKE: Final = (0.0, 0.7, -0.7, 0.7, -0.7, 0.7, -0.7, 0.0)
ANGRY_STEAM_COLUMNS: Final = (3, 26)
ANGRY_STEAM_BIG_BELOW: Final = 0.5
ANGRY_SPARK_FRAMES: Final = frozenset({1, 4, 6})

# Sleepy: the lids close, the hat slips, Zs rise
SLEEPY_OPENNESS: Final = (0.6, 0.45, 0.3, 0.15, 0.0, 0.0, 0.2, 0.4)
SLEEPY_LIFT: Final = (0.0, -0.5, -1.0, -1.6, -2.0, -1.8, -1.0, -0.4)
SLEEPY_SMALL_Z_FIRST_FRAME: Final = 2
SLEEPY_BIG_Z_FIRST_FRAME: Final = 5
SLEEPY_BIG_Z_RESET_FRAME: Final = 5
# A full turn rounded to three places: the breathing rhythm was tuned on it, and a full-precision
# tau shifts a squash value enough to change a pixel
SLEEPY_BREATH_TURN: Final = float(round(math.tau, 3))

# Thinking: the comet chasing around the sprite
COMET_CENTER: Final = (15.5, 14.5)
COMET_RADIUS: Final = 13.0
COMET_SQUASH: Final = 0.95
COMET_TAIL_SPACING: Final = 0.45
# Glyph of each pixel of the comet, head first
COMET_GLYPHS: Final = ('C', 'c', 'd', 'D')
THINKING_LOOK: Final = ((1, -1), (1, -1), (0, -1), (-1, -1), (-1, -1), (-1, 0), (0, -1), (1, -1))
THINKING_ROLL: Final = (3, 4, 5, 4, 3, 2, 3, 4)
THINKING_STARS: Final = (0, 1, 2, 1, 0, 1, 2, 1)

# Idea: a bulb lights up above the head
IDEA_RISE: Final = (0.0, 2.2, 1.6, 1.0, 1.0, 1.0, 0.5, 0.0)
IDEA_SQUASH: Final = (1.0, 1.06, 1.03, 1.0, 1.0, 1.0, 1.0, 1.0)
IDEA_WING: Final = (-78, -15, -15, -30, -30, -30, -50, -78)
IDEA_HAT_LIFT: Final = (0, 1.5, 1.2, 0.8, 0.8, 0.8, 0.4, 0)
IDEA_STARS: Final = (1, 2, 2, 1, 2, 1, 2, 1)
IDEA_SPARKLE_START: Final = 1
IDEA_DIM_FRAME: Final = 2
IDEA_BULB_FIRST_FRAME: Final = 3
IDEA_BEAK_OPEN_LAST: Final = 5
IDEA_EYES_SPARKLE_FROM: Final = 2
IDEA_HAT_UP_LAST: Final = 6
IDEA_FIRST_RISE_FRAME: Final = 1
IDEA_CYAN_FRAMES: Final = frozenset({4, 5})
IDEA_BULB_DIM: Final = (
    '..ggg..',
    '.gYYYg.',
    'gYYYYYg',
    'gYYYYYg',
    '.gYYYg.',
    '..gYg..',
    '..zZz..',
    '..zzz..',
)


def sad() -> Animation:
    """Return the sad emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(FRAME_COUNT):
        overlays: list[Overlay] = []
        for column, offset in SAD_TEAR_SOURCES:
            phase = ((frame_index + offset) % FRAME_COUNT) / FRAME_COUNT
            overlays.append((TEAR, column, round(15 + phase * 11)))
        if frame_index in SAD_PUFF_FRAMES:  # a failed little spell: gray puff from the hat tip
            step = frame_index - SAD_PUFF_FIRST_FRAME
            overlays.append((PUFF, 21 + step, 4 - step))
        pose = Pose(
            squash=0.94 + 0.01 * (frame_index % 2),
            hat_lift=-1.8,
            tip_droop=1.0,
            tip_swing=3.0 + 0.5 * (frame_index % 2),
            tip_back=1.0,
            hat_height=9.0,
            eyes='normal',
            lid_slant=-1.0,
            look_offset_y=1,
            wing_angle=-88,
            wing_sweep=55,
            head_offset_y=-0.5,
            stars=0,
            tail_lift=2,
        )
        frames.append(make_frame(pose, overlays=overlays))
    return ('emote_sad', 0.25, frames)


def angry() -> Animation:
    """Return the angry emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(FRAME_COUNT):
        overlays: list[Overlay] = []
        for steam_index, column in enumerate(ANGRY_STEAM_COLUMNS):
            phase = ((frame_index + steam_index * 4) % FRAME_COUNT) / FRAME_COUNT
            puff = PUFF_BIG if phase < ANGRY_STEAM_BIG_BELOW else PUFF
            overlays.append((puff, column, round(15 - phase * 12)))
        if frame_index in ANGRY_SPARK_FRAMES:
            overlays.append((DOT_GOLD, 24, 3))
        pose = Pose(
            body_offset_x=ANGRY_SHAKE[frame_index],
            squash=0.97 + 0.02 * (frame_index % 2),
            hat_lift=-1.2,
            tip_droop=0.1,
            tip_swing=-1.0,
            tip_back=1.0,
            eyes='normal',
            lid_slant=1.0,
            beak_open=1 if frame_index % 2 else 0,
            wing_angle=-55,
            wing_sweep=35,
            hat_roll=(-3, 3)[frame_index % 2],
            stars=0,
            shadow=1.0,
        )
        frames.append(make_frame(pose, overlays=overlays))
    return ('emote_angry', 0.15, frames)


def sleepy() -> Animation:
    """Return the sleepy emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(FRAME_COUNT):
        overlays: list[Overlay] = []
        if frame_index >= SLEEPY_SMALL_Z_FIRST_FRAME:
            step = frame_index - SLEEPY_SMALL_Z_FIRST_FRAME
            overlays.append((Z_SMALL, 23 + step % 3, 9 - step))
        if frame_index >= SLEEPY_BIG_Z_FIRST_FRAME or frame_index == 0:
            big_step = (
                frame_index
                if frame_index < SLEEPY_BIG_Z_RESET_FRAME
                else frame_index - SLEEPY_BIG_Z_RESET_FRAME
            )
            overlays.append((Z_BIG, 25, 3 + big_step))
        pose = Pose(
            squash=1.0 - 0.03 * math.sin(frame_index / 8 * SLEEPY_BREATH_TURN),
            hat_lift=SLEEPY_LIFT[frame_index],
            head_offset_y=-0.8 * (SLEEPY_LIFT[frame_index] / -2.0),
            tip_droop=0.9,
            tip_swing=2.0 + (frame_index % 4) * 0.4,
            openness=SLEEPY_OPENNESS[frame_index],
            eyes='normal',
            wing_angle=-86,
            wing_sweep=55,
            stars=0,
            tail_lift=8,
        )
        frames.append(make_frame(pose, overlays=overlays))
    return ('emote_sleepy', 0.3, frames)


def comet(frame_index: int, count: int = FRAME_COUNT) -> list[Overlay]:
    """Three cyan pixels chasing round the sprite, drawn behind it.

    Returns:
        One overlay per comet pixel, the head first.

    """
    result: list[Overlay] = []
    for tail, glyph in enumerate(COMET_GLYPHS):
        angle = -math.pi / 2 + (frame_index - tail * COMET_TAIL_SPACING) / count * 2 * math.pi
        result.append((
            ((glyph * 2,) * 2) if tail == 0 else ((glyph,)),
            round(COMET_CENTER[0] + COMET_RADIUS * math.cos(angle)),
            round(COMET_CENTER[1] + COMET_RADIUS * math.sin(angle) * COMET_SQUASH),
        ))
    return result


def thinking() -> Animation:
    """Return the thinking emote (the AI loading animation).

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(FRAME_COUNT):
        pose = Pose(
            squash=1.0 + 0.012 * (frame_index % 2),
            hat_roll=THINKING_ROLL[frame_index],
            tip_swing=1.5 - THINKING_ROLL[frame_index] * 0.3,
            tip_droop=0.55,
            look_offset_x=THINKING_LOOK[frame_index][0],
            look_offset_y=THINKING_LOOK[frame_index][1],
            eyes='normal',
            lid_slant=0.0,
            wing_angle=-78,
            wing_left_angle=-20,
            wing_sweep=60,
            stars=THINKING_STARS[frame_index],
        )
        frames.append(make_frame(pose, behind=comet(frame_index)))
    return ('emote_thinking', 0.2, frames)


def idea_overlays(frame_index: int) -> list[Overlay]:
    """Return the idea emote's overlays: sparks, then the dim bulb, then the lit bulb with glints.

    Returns:
        The overlays for the frame.

    """
    if frame_index == IDEA_SPARKLE_START:
        return [(DOT_GOLD, 6, 6), (SPARK, 4, 3)]
    if frame_index == IDEA_DIM_FRAME:
        return [(IDEA_BULB_DIM, 3, 2)]
    if frame_index < IDEA_BULB_FIRST_FRAME:
        return []
    overlays: list[Overlay] = [(BULB, 3, 2)]
    if frame_index % 2:
        overlays += [(('Y',), 2, 6), (('Y',), 11, 2), (('Y',), 2, 3)]
    else:
        overlays += [(('y',), 2, 5), (('y',), 11, 4), (('y',), 5, 1)]
    if frame_index in IDEA_CYAN_FRAMES:
        overlays += [(('c',), 27, 9), (('C',), 28, 12), (('c',), 26, 15)]
    return overlays


def idea() -> Animation:
    """Return the idea emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[list[str]] = []
    for frame_index in range(FRAME_COUNT):
        hat_up = IDEA_FIRST_RISE_FRAME <= frame_index <= IDEA_HAT_UP_LAST
        pose = Pose(
            body_offset_y=IDEA_RISE[frame_index],
            squash=IDEA_SQUASH[frame_index],
            eyes='sparkle' if frame_index >= IDEA_EYES_SPARKLE_FROM else 'normal',
            beak_open=1 if IDEA_FIRST_RISE_FRAME <= frame_index <= IDEA_BEAK_OPEN_LAST else 0,
            wing_angle=IDEA_WING[frame_index],
            wing_sweep=25,
            hat_lift=IDEA_HAT_LIFT[frame_index],
            tip_droop=0.0 if hat_up else 0.45,
            tip_swing=0.0,
            tip_back=0.5 if hat_up else 3.5,
            hat_height=(4.2 if frame_index == IDEA_FIRST_RISE_FRAME else 5.5) if hat_up else 9.0,
            stars=IDEA_STARS[frame_index],
            shadow=1.0 - 0.1 * IDEA_RISE[frame_index],
        )
        frames.append(make_frame(pose, overlays=idea_overlays(frame_index)))
    return ('emote_idea', 0.18, frames)


def animations() -> list[Animation]:
    """Return the five emotes of part B.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [sad(), angry(), sleepy(), thinking(), idea()]
