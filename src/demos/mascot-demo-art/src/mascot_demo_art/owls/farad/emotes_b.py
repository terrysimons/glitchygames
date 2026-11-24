"""Farad emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.farad.owl import Pose
from mascot_demo_art.owls.farad.props import (
    BULB,
    DROP,
    RAYS,
    SPARKLE,
    STEAM,
    STEAM_SMALL,
    TEAR,
    VEIN,
    ZEE,
    ZEE_SMALL,
    build,
    wave,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.farad.props import Prop

FRAME_COUNT: Final = 8
INTERVALS: Final = {'sad': 0.2, 'angry': 0.09, 'sleepy': 0.25, 'thinking': 0.16, 'idea': 0.14}

# Sad: the left tear falls for the first three frames of each four, then starts again
TEAR_FALL_FRAMES: Final = 3


def emote_sad() -> list[Frame]:
    """Slumped and drooping: squashed, leaning, heavy sad lids, flat vent tabs, tears running.

    The bar drains as it goes.

    Returns:
        The frames.

    """
    charges = (0.5, 0.4, 0.3, 0.25, 0.2, 0.25, 0.3, 0.4)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        drop = index % 4
        pose = Pose(
            squash=1.6 + 0.4 * wave(index, 8),
            lean=-1.5,
            eye_lid=0.3,
            eye_lid_slant=-0.45,
            look_y=1.0,
            look_x=-0.5,
            tuft_lift=-2.0,
            charge=charges[index],
            tail_phase=index / 16.0,
            breath=0.5 + 0.5 * wave(index, 8),
        )
        props: list[Prop] = [
            (TEAR, 7, 13 + drop * 3 if drop < TEAR_FALL_FRAMES else 13),
            (DROP, 21, 12 + (drop * 3 + 4) % 12),
        ]
        frames.append(build(pose, props))
    return frames


# Angry: the beak snaps open for the first half of each four frames; big steam on one side then
# the other
ANGRY_CYCLE: Final = 4
SNAP_FRAMES: Final = 2
STEAM_SWAP: Final = 2


def emote_angry() -> list[Frame]:
    """Furious: glaring lids, pinprick pupils, beak snapping, trembling can, tabs bristling.

    The bar flashes red, steam puffs off the vent, a vein throbs.

    Returns:
        The frames.

    """
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        flash = index % 2 == 0
        pose = Pose(
            body_offset_x=shake[index],
            eye_lid=0.3,
            eye_lid_slant=0.5,
            pupil=0.6,
            beak_open=1 if index % ANGRY_CYCLE < SNAP_FRAMES else 0,
            tuft_lift=3.0,
            squash=0.8 if flash else 0.2,
            charge=1.0 if flash else 0.75,
            bar_lit='u',
            bar_top='r',
            tail_phase=index / 4.0,
            lean=0.5 * (1 if flash else -1),
        )
        rise = index % 4
        props: list[Prop] = [
            (STEAM if rise < STEAM_SWAP else STEAM_SMALL, 6 - rise // 2, 3 - rise),
            (STEAM if rise >= STEAM_SWAP else STEAM_SMALL, 23 + rise // 2, 1 - (rise - 2) % 2 + 2),
        ]
        if flash:
            props.append((VEIN, 21, 7))
        frames.append(build(pose, props))
    return frames


# Sleepy: lids are drawn at most this closed; fully closed lids become soft arcs; the big Z shows
# for the second half of each four frames
MOST_CLOSED_LID: Final = 0.9
SHUT_LID: Final = 1.0
BIG_Z_FROM: Final = 2


def emote_sleepy() -> list[Frame]:
    """Drowsy: lids sink, the can nods, eyes shut into soft arcs, Zs drift up, the bar sinks.

    Returns:
        The frames.

    """
    lids = (0.35, 0.55, 0.8, 1.0, 1.0, 1.0, 0.75, 0.5)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_lid=min(MOST_CLOSED_LID, lids[index]),
            lean=1.5 * wave(index, 8),
            squash=0.6 + 0.6 * wave(index, 8),
            breath=0.5 + 0.5 * wave(index, 8),
            tuft_lift=-1.0,
            charge=0.25 - 0.05 * (index % 3),
            tail_phase=index / 16.0,
        )
        z_step = index % 4
        props: list[Prop] = [
            (ZEE_SMALL if z_step < BIG_Z_FROM else ZEE, 22 + z_step, 8 - z_step * 2),
            (ZEE_SMALL, 26, 14 - (z_step * 2 + 4) % 10 + 4),
        ]
        frames.append(build(pose, props, eyes='arc' if lids[index] >= SHUT_LID else None))
    return frames


# Thinking: the can hops on the last frame
THINKING_HOP_FRAME: Final = 7
LOADING_DOTS: Final = 3


def emote_thinking() -> list[Frame]:
    """The AI loading animation: the chest bar charges cell by cell, pupils sweep up and around.

    Three loading dots chase above the vent, a vent tab ticks.

    Returns:
        The frames.

    """
    looks = (
        (-1.2, -1.4),
        (0.0, -1.7),
        (1.2, -1.4),
        (1.5, -0.4),
        (1.2, -1.4),
        (0.0, -1.7),
        (-1.2, -1.4),
        (-1.5, -0.4),
    )
    charges = (0.0, 0.25, 0.25, 0.5, 0.5, 0.75, 0.75, 1.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            look_x=looks[index][0],
            look_y=looks[index][1],
            lean=0.8 * wave(index, 8),
            charge=charges[index],
            bar_top='C',
            tuft_lift=1.0 if index % 2 else 0.0,
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == THINKING_HOP_FRAME else 0,
            breath=0.4,
        )
        props: list[Prop] = [
            (['CC', 'cc'] if (index + dot) % 3 == 0 else ['dd', 'dd'], 11 + dot * 4, 0)
            for dot in range(LOADING_DOTS)
        ]
        frames.append(build(pose, props))
    return frames


# Idea: the eyes widen and the bulb shows from these frames; the bar blazes on the burst frames
WIDE_EYES_FROM: Final = 3
BULB_FROM: Final = 2
BURST_FRAMES: Final = frozenset({3, 4})
IDEA_BEAK_FRAME: Final = 3


def emote_idea() -> list[Frame]:
    """A sudden burst: the bar slams to full, the vent tabs fly open, the can hops, eyes widen.

    A lightbulb blazes at the upper right with flickering rays.

    Returns:
        The frames.

    """
    body_offset_y = (0, 0, -1, -3, -2, -1, -2, -1)
    tufts = (0, 1, 2, 4, 4, 3, 3, 2)
    charges = (0.25, 0.5, 0.75, 1.0, 1.0, 1.0, 1.0, 1.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        air = max(0, -body_offset_y[index])
        before = index < WIDE_EYES_FROM
        burst = index in BURST_FRAMES
        pose = Pose(
            body_offset_y=body_offset_y[index],
            eye_scale=1.0 if before else 1.15,
            pupil=1.0 if before else 0.7,
            look_x=-0.8 if before else 0.0,
            look_y=-1.0 if before else -0.5,
            tuft_lift=tufts[index],
            charge=charges[index],
            bar_lit='C' if burst else 'c',
            bar_top='W' if burst else 'C',
            left_foot_lift=air,
            right_foot_lift=air,
            shadow=1.0 - 0.1 * air,
            tail_phase=index / 8.0,
            beak_open=1 if index == IDEA_BEAK_FRAME else 0,
        )
        props: list[Prop] = []
        if index >= BULB_FROM:
            props.append((BULB, 21, 0))
            props.extend(([glyph], 21 + column, 0 + row) for column, row, glyph in RAYS[index % 2])
        if burst:
            props.append((SPARKLE, 3, 6))
        frames.append(build(pose, props))
    return frames


def animations() -> list[Animation]:
    """Return emotes sad, angry, sleepy, thinking and idea.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        (f'emote_{name}', INTERVALS[name], frames())
        for name, frames in (
            ('sad', emote_sad),
            ('angry', emote_angry),
            ('sleepy', emote_sleepy),
            ('thinking', emote_thinking),
            ('idea', emote_idea),
        )
    ]
