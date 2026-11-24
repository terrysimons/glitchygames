"""Farad emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.farad.owl import Pose
from mascot_demo_art.owls.farad.props import (
    DROP,
    EXCLAIM,
    HEART_BIG,
    HEART_SMALL,
    HEART_TINY,
    QUESTION,
    QUESTION_SMALL,
    SPARKLE,
    SPARKLE_DOT,
    TEAR,
    build,
    wave,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.farad.props import Prop

FRAME_COUNT: Final = 8
INTERVALS: Final = {'happy': 0.12, 'laugh': 0.09, 'love': 0.16, 'surprised': 0.12, 'confused': 0.18}

# Happy: the beak opens at the top of the hop; the left sparkle shows big for the first half of
# each four frames and the right one for the second
TOP_OF_HOP: Final = 3
LEFT_SPARKLE_PHASES: Final = frozenset({0, 1})
RIGHT_SPARKLE_PHASES: Final = frozenset({2, 3})


def emote_happy() -> list[Frame]:
    """Glad hops: crouch, spring (feet up, shadow shrinks), land. Joyful ^ ^ eyes, sparkles.

    Returns:
        The frames.

    """
    body_offset_y = (1, -1, -3, -2, 1, -1, -3, -2)
    squash = (1.8, 0.0, -0.6, -0.2, 1.8, 0.0, -0.6, -0.2)
    charge = (0.5, 0.6, 0.75, 0.9, 1.0, 0.9, 0.75, 0.6)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        air = max(0, -body_offset_y[index])
        pose = Pose(
            body_offset_y=body_offset_y[index],
            squash=squash[index],
            lean=1.0 * wave(index, 4),
            left_foot_lift=air,
            right_foot_lift=air,
            shadow=1.0 - 0.12 * air,
            tuft_lift=min(3, air),
            tail_phase=index / 8.0,
            charge=charge[index],
            beak_open=1 if air >= TOP_OF_HOP else 0,
        )
        phase = index % 4
        props: list[Prop] = [
            (SPARKLE if phase in LEFT_SPARKLE_PHASES else SPARKLE_DOT, 2, 3 + phase),
            (SPARKLE if phase in RIGHT_SPARKLE_PHASES else SPARKLE_DOT, 27, 5 - phase // 2 + 2),
            (SPARKLE_DOT, 4 + phase * 2, 1),
        ]
        frames.append(build(pose, props, eyes='joy'))
    return frames


# Laugh: the eyes squeeze shut except on this frame of each four, when they arc
LAUGH_ARC_PHASE: Final = 3


def emote_laugh() -> list[Frame]:
    """Shaking with laughter: > < squeezed eyes, beak wide open, can jittering, tears flying.

    Returns:
        The frames.

    """
    bounce = (0, -1, 0, -1, 0, -1, 0, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        even = index % 2 == 0
        pose = Pose(
            body_offset_y=bounce[index],
            lean=1.5 * (1 if even else -1),
            squash=0.8 if even else -0.3,
            beak_open=2 if even else 1,
            tuft_lift=0.0 if even else 1.0,
            tail_phase=index / 4.0,
            charge=(0.4, 0.8)[index % 2],
        )
        tear_out = index % 4
        props: list[Prop] = [
            (DROP, 7 - tear_out, 11 + tear_out),
            (DROP, 24 + tear_out, 11 + tear_out),
            (SPARKLE_DOT, 3, 3 + (index % 3)),
            (SPARKLE_DOT, 28, 4 + (index % 3)),
        ]
        frames.append(build(pose, props, eyes='squeeze' if index % 4 != LAUGH_ARC_PHASE else 'arc'))
    return frames


# Love: big hearts (and big heart eyes) for the first half of each four frames
LOVE_CYCLE: Final = 4
BIG_HEART_PHASES: Final = 2


def emote_love() -> list[Frame]:
    """Heart eyes that pulse, a slow sway, hearts rising off the vent, the bar glowing pink.

    Returns:
        The frames.

    """
    bob = (0, 0, -1, -1, 0, 0, -1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        big = index % LOVE_CYCLE < BIG_HEART_PHASES
        pose = Pose(
            lean=1.2 * wave(index, 8),
            body_offset_y=bob[index],
            breath=0.5 + 0.5 * wave(index, 8),
            tail_phase=index / 8.0,
            charge=1.0,
            bar_lit='H',
            bar_top='g',
            tuft_lift=0.0 if index % 2 else 1.0,
        )
        rise = index
        props: list[Prop] = [
            (HEART_BIG if big else HEART_SMALL, 22 + (index % 2), 14 - rise * 2 % 14),
            (HEART_SMALL, 3 - index % 2, 12 - (rise * 2 + 6) % 12),
            (HEART_TINY, 26, 24 - (rise * 3) % 20),
            (HEART_TINY, 3, 22 - (rise * 3 + 7) % 18),
        ]
        frames.append(build(pose, props, eyes='heart' if big else 'heart_small'))
    return frames


# Surprised: the can lands squashed on one frame; the beak gapes and the "!" shows in between,
# a little lower on its first and last frames
LANDING_FRAME: Final = 5
GAPE_FIRST_FRAME: Final = 2
GAPE_LAST_FRAME: Final = 5
EXCLAIM_FIRST_FRAME: Final = 1
EXCLAIM_LAST_FRAME: Final = 6
EXCLAIM_LOW_FRAMES: Final = frozenset({1, 6})


def emote_surprised() -> list[Frame]:
    """A jolt: the can jumps, vent tabs spring up, eyes go wide with pinprick pupils, bar full.

    Returns:
        The frames.

    """
    body_offset_y = (0, -1, -4, -3, -1, 0, 0, 0)
    tuft = (0.0, 1.0, 4.0, 4.0, 3.0, 2.0, 1.0, 0.0)
    charge = (0.4, 0.6, 1.0, 1.0, 1.0, 0.8, 0.6, 0.4)
    lean = (0, 0, 0, 0.5, -0.5, 0.3, 0, 0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        air = max(0, -body_offset_y[index])
        pose = Pose(
            body_offset_y=body_offset_y[index],
            squash=-0.6 if air else (1.0 if index == LANDING_FRAME else 0.0),
            eye_scale=1.0 if index == 0 else 1.2,
            pupil=1.0 if index == 0 else 0.55,
            beak_open=2 if GAPE_FIRST_FRAME <= index <= GAPE_LAST_FRAME else 0,
            tuft_lift=tuft[index],
            left_foot_lift=air,
            right_foot_lift=air,
            shadow=1.0 - 0.12 * air,
            charge=charge[index],
            tail_phase=index / 8.0,
            lean=lean[index],
        )
        props: list[Prop] = []
        if EXCLAIM_FIRST_FRAME <= index <= EXCLAIM_LAST_FRAME:
            props.extend((
                (EXCLAIM, 25, 3 + (1 if index in EXCLAIM_LOW_FRAMES else 0)),
                (SPARKLE_DOT, 3, 6 - (index % 2)),
            ))
        frames.append(build(pose, props))
    return frames


# Confused: the big question mark for the first half of each four frames; spiral eyes and a
# sweat drop on these frames
CONFUSED_CYCLE: Final = 4
BIG_QUESTION_PHASES: Final = 2
SPIRAL_FRAMES: Final = frozenset({3, 4})


def emote_confused() -> list[Frame]:
    """The can tilts one way then the other, pupils wander, spiral eyes, question marks.

    Returns:
        The frames.

    """
    glances = (-1.2, -0.6, 0.6, 1.2, 1.2, 0.6, -0.6, -1.2)
    charges = (0.3, 0.7, 0.4, 0.9, 0.3, 0.6, 0.5, 0.8)
    tufts = (0, 1, 0, -1, 0, 1, 0, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        glance = glances[index]
        pose = Pose(
            lean=2.0 * wave(index, 8),
            look_x=glance,
            look_y=-0.6 * abs(glance),
            charge=charges[index],
            tuft_lift=tufts[index],
            tail_phase=index / 8.0,
        )
        props: list[Prop] = [
            (
                QUESTION if index % CONFUSED_CYCLE < BIG_QUESTION_PHASES else QUESTION_SMALL,
                24,
                2 + (index % 2),
            ),
            (QUESTION_SMALL, 3, 5 + (index % 3)),
        ]
        spiral = index in SPIRAL_FRAMES
        if spiral:
            props.append((TEAR, 5, 7))  # a sweat drop
        frames.append(build(pose, props, eyes='spiral' if spiral else None))
    return frames


def animations() -> list[Animation]:
    """Return emotes happy, laugh, love, surprised and confused.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        (f'emote_{name}', INTERVALS[name], frames())
        for name, frames in (
            ('happy', emote_happy),
            ('laugh', emote_laugh),
            ('love', emote_love),
            ('surprised', emote_surprised),
            ('confused', emote_confused),
        )
    ]
