"""Retort emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.retort.parts import Pose, render

if TYPE_CHECKING:
    from collections.abc import Callable

    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.retort.parts import Stamp

FRAME_COUNT: Final = 8
# Beats of the shake and puff cycles, which run twice over the eight frames
BEAT: Final = 4
# A sigh deeper than this lifts the spouts a second pixel
DEEP_SIGH: Final = 0.3
# The angry shake rests on this beat of the four
SHAKE_REST_BEAT: Final = 3
# Sleepy: the small zed floats up until frame 7; the big one shows from frame 3 (and at 0)
SMALL_ZED_END: Final = 7
BIG_ZED_START: Final = 3
# The sleepy bubble shows from frame 2 to frame 5
SLEEPY_BUBBLE: Final = range(2, 6)
EYES_SHUT: Final = frozenset({3, 4, 5})
# The nod at which the spouts droop a second pixel
DEEPEST_NOD: Final = 2
# The idea: the bulb lights from frame 2, and the cork pops on these frames
IDEA_LIT_FROM: Final = 2
CORK_POP_FRAMES: Final = frozenset({2, 3})


def _frames(pose_for_frame: Callable[[int], Pose]) -> list[Frame]:
    """Draw the eight frames of an emote, facing the viewer.

    Returns:
        The frames.

    """
    return [render('s', pose_for_frame(index)) for index in range(FRAME_COUNT)]


def sad(index: int) -> Pose:
    """Return the sad pose for one frame.

    Returns:
        The pose.

    """
    sigh = 0.5 + 0.5 * math.sin(math.tau * index / FRAME_COUNT)
    tear_y = 21 + (index % BEAT) * 2
    return Pose(
        squash=0.4 + 0.8 * sigh,
        lid=0.5,
        lid_slant=-0.9,
        eye_mode='open',
        look=(0.0, 1.2),
        brow_left=1,
        brow_right=1,
        wing_angle=-1.45,
        wing_length=7.0,
        tilt=-1,
        spout_lift=2 if sigh > DEEP_SIGH else 1,
        level=0.8,
        slosh=0.3 * math.sin(math.tau * index / FRAME_COUNT),
        bubble_speed=1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=0.1 * index / FRAME_COUNT,
        stamps=(('tear', 11, tear_y), ('tear', 20, 21 + ((index + 2) % BEAT) * 2)),
    )


def angry(index: int) -> Pose:
    """Return the angry pose for one frame.

    Returns:
        The pose.

    """
    shake = (1, -1)[index % 2]
    puff_height = index % BEAT
    stamps = [
        ('anger', 25, 2 + (index % 2)),
        ('puff_small', 6 - (puff_height % 2), 7 - puff_height),
        ('puff_small', 23 + (puff_height % 2), 7 - ((puff_height + 2) % BEAT)),
    ]
    return Pose(
        body_offset_x=shake if index % BEAT != SHAKE_REST_BEAT else 0,
        squash=0.0 if index % 2 else 0.6,
        lid=0.3,
        lid_slant=0.9,
        eye_mode='open',
        look=(0.0, 0.3),
        brow_left=0,
        brow_right=0,
        brow_color='R',
        beak_open=1 if index % 2 else 0,
        wing_angle=-1.2,
        wing_length=7.0,
        cork_offset_y=-1 if index % 2 else 0,
        tilt=shake,
        glow=1,
        slosh=0.8 * shake,
        bubble_speed=4,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT * 2,
        tail_phase=index / BEAT,
        spout_lift=-1 if index % 2 else 0,
        feet=(0, 0),
        stamps=tuple(stamps),
    )


def sleepy(index: int) -> Pose:
    """Return the sleepy pose for one frame.

    Returns:
        The pose.

    """
    breath = 0.5 + 0.5 * math.sin(math.tau * index / FRAME_COUNT)
    nod = (0, 0, 1, 1, 2, 1, 0, 0)[index]
    stamps: list[Stamp] = []
    if index < SMALL_ZED_END:
        stamps.append(('zed_small', 23, 11 - index))
    if index >= BIG_ZED_START or index == 0:
        stamps.append(('zed_big', 26, 5 - (index % 3) if index else 3))
    if index in SLEEPY_BUBBLE:
        stamps.append(('bubble_big', 17, 20))
    return Pose(
        squash=breath * 1.2,
        lid=1.0,
        eye_mode='closed' if index in EYES_SHUT else 'open',
        brow_left=0,
        brow_right=0,
        beak_open=0,
        wing_angle=-1.45,
        tilt=nod - 1,
        body_offset_y=0,
        spout_lift=1 + (1 if nod == DEEPEST_NOD else 0),
        slosh=0.2 * math.sin(math.tau * index / FRAME_COUNT),
        level=0.3,
        bubble_speed=1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=0.05 * index,
        stamps=tuple(stamps),
    )


def thinking(index: int) -> Pose:
    """Return the thinking pose for one frame.

    Returns:
        The pose.

    """
    angle = math.tau * index / FRAME_COUNT
    lit = (0, 1, 2, 3, 3, 2, 1, 0)[index]
    dots = [
        ('dot' if dot_index < lit else 'dot_dim', dot_x, 3)
        for dot_index, dot_x in enumerate((21, 24, 27))
    ]
    return Pose(
        lid=0.2,
        eye_mode='open',
        look=(math.cos(angle - 1.2) * 1.5, math.sin(angle - 1.2) * 1.5 - 0.6),
        brow_left=0,
        brow_right=2,
        tilt=(0, 0, 1, 1, 1, 0, 0, 0)[index],
        slosh=math.sin(angle) * 0.7,
        wing_angle=-1.3,
        bubble_speed=2,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / FRAME_COUNT,
        spout_lift=(0, 0, -1, -1, -1, 0, 0, 0)[index],
        glow=1 if index % BEAT == 0 else 0,
        stamps=tuple(dots),
    )


def idea(index: int) -> Pose:
    """Return the idea pose for one frame.

    Returns:
        The pose.

    """
    lit = index >= IDEA_LIT_FROM
    stamps: list[Stamp] = []
    if index < IDEA_LIT_FROM:
        stamps.append(('sparkle_small', 25, 5 - index))
    else:
        stamps.append(('bulb', 24, 1))
        if index % 2 == 1:
            stamps.extend([('sparkle_small', 21, 2), ('sparkle_small', 27, 10)])
    hop = (0, 0, -1, -1, 0, 0, -1, 0)[index]
    return Pose(
        body_offset_y=hop,
        squash=(1.0, 0.8, 0.0, 0.0, 0.5, 0.5, 0.0, 0.5)[index],
        eye_mode='wide',
        lid=0.0,
        brow_left=2,
        brow_right=3,
        beak_open=1 if lit else 0,
        wing_angle=(-1.35, -1.35, 0.4, 0.9, 0.7, 0.4, 0.9, 0.5)[index],
        wing_length=7.5,
        glow=2 if lit else 0,
        cork_offset_y=-1 if index in CORK_POP_FRAMES else 0,
        slosh=(0, 0, 0.6, -0.6, 0.4, -0.4, 0.2, 0)[index],
        bubble_speed=3 if lit else 1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / FRAME_COUNT,
        spout_lift=-2 if lit else 0,
        feet=(0, 0) if hop == 0 else (1, 1),
        stamps=tuple(stamps),
    )


def animations() -> list[Animation]:
    """Return the five emote animations of this module.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_sad', 0.16, _frames(sad)),
        ('emote_angry', 0.08, _frames(angry)),
        ('emote_sleepy', 0.2, _frames(sleepy)),
        ('emote_thinking', 0.14, _frames(thinking)),
        ('emote_idea', 0.12, _frames(idea)),
    ]
