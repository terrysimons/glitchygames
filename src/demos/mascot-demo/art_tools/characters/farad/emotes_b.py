"""Farad emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

from owl import Pose
from props import (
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
)  # fmt: skip

INTERVALS = {'sad': 0.2, 'angry': 0.09, 'sleepy': 0.25, 'thinking': 0.16, 'idea': 0.14}


def emote_sad() -> list[list[str]]:
    # Slumped and drooping: squashed, head leaning, lids heavy with sad slant, vent tabs lying flat,
    # the bar draining, tears running.
    frames = []
    for index in range(8):
        drop = index % 4
        pose = Pose(
            squash=1.6 + 0.4 * wave(index, 8), lean=-1.5, eye_lid=0.3, eye_lid_slant=-0.45,
            look_y=1.0, look_x=-0.5, tuft_lift=-2.0, charge=(0.5, 0.4, 0.3, 0.25, 0.2, 0.25, 0.3, 0.4)[index],
            tail_phase=index / 16.0, breath=0.5 + 0.5 * wave(index, 8),
        )  # fmt: skip
        props = [
            (TEAR, 7, 13 + drop * 3 if drop < 3 else 13),
            (DROP, 21, 12 + (drop * 3 + 4) % 12),
        ]
        frames.append(build(pose, props))
    return frames


def emote_angry() -> list[list[str]]:
    # Furious: glaring lids, pinprick pupils, beak snapping, trembling can, tabs bristling,
    # the bar flashing red, steam puffing off the vent, a throbbing vein.
    frames = []
    for index in range(8):
        flash = index % 2 == 0
        pose = Pose(
            body_dx=(0, 1, 0, -1, 0, 1, 0, -1)[index], eye_lid=0.3, eye_lid_slant=0.5, pupil=0.6,
            beak_open=1 if index % 4 < 2 else 0, tuft_lift=3.0, squash=0.8 if flash else 0.2,
            charge=1.0 if flash else 0.75, bar_lit='u', bar_top='r', tail_phase=index / 4.0,
            lean=0.5 * (1 if flash else -1),
        )  # fmt: skip
        rise = index % 4
        props = [
            (STEAM if rise < 2 else STEAM_SMALL, 6 - rise // 2, 3 - rise),
            (STEAM if rise >= 2 else STEAM_SMALL, 23 + rise // 2, 1 - (rise - 2) % 2 + 2),
        ]
        if flash:
            props.append((VEIN, 21, 7))
        frames.append(build(pose, props))
    return frames


def emote_sleepy() -> list[list[str]]:
    # Drowsy: lids sink, the can nods, eyes shut into soft arcs, Zs drift up, the bar sinks low.
    frames = []
    lids = (0.35, 0.55, 0.8, 1.0, 1.0, 1.0, 0.75, 0.5)
    for index in range(8):
        pose = Pose(
            eye_lid=min(0.9, lids[index]), lean=1.5 * wave(index, 8), squash=0.6 + 0.6 * wave(index, 8),
            breath=0.5 + 0.5 * wave(index, 8), tuft_lift=-1.0, charge=0.25 - 0.05 * (index % 3),
            tail_phase=index / 16.0,
        )  # fmt: skip
        z_step = index % 4
        props = [
            (ZEE_SMALL if z_step < 2 else ZEE, 22 + z_step, 8 - z_step * 2),
            (ZEE_SMALL, 26, 14 - (z_step * 2 + 4) % 10 + 4),
        ]
        frames.append(build(pose, props, eyes='arc' if lids[index] >= 1.0 else None))
    return frames


def emote_thinking() -> list[list[str]]:
    # The AI loading animation: the chest bar charges cell by cell, pupils sweep up and around,
    # three loading dots chase above the vent, a vent tab ticks.
    frames = []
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
    for index in range(8):
        pose = Pose(
            look_x=looks[index][0], look_y=looks[index][1], lean=0.8 * wave(index, 8),
            charge=charges[index], bar_top='C', tuft_lift=1.0 if index % 2 else 0.0, tail_phase=index / 8.0,
            body_dy=-1 if index == 7 else 0, breath=0.4,
        )  # fmt: skip
        props = [
            ((['CC', 'cc'] if (index + k) % 3 == 0 else ['dd', 'dd']), 11 + k * 4, 0)
            for k in range(3)
        ]
        frames.append(build(pose, props))
    return frames


def emote_idea() -> list[list[str]]:
    # A sudden burst: the bar slams to full, the vent tabs fly open, the can hops, eyes go wide and a
    # lightbulb blazes at the upper right with flickering rays.
    body_dy = (0, 0, -1, -3, -2, -1, -2, -1)
    frames = []
    for index in range(8):
        air = max(0, -body_dy[index])
        pose = Pose(
            body_dy=body_dy[index], eye_scale=1.0 if index < 3 else 1.15, pupil=1.0 if index < 3 else 0.7,
            look_x=-0.8 if index < 3 else 0.0, look_y=-1.0 if index < 3 else -0.5,
            tuft_lift=(0, 1, 2, 4, 4, 3, 3, 2)[index], charge=(0.25, 0.5, 0.75, 1.0, 1.0, 1.0, 1.0, 1.0)[index],
            bar_lit='C' if index in (3, 4) else 'c', bar_top='W' if index in (3, 4) else 'C',
            left_foot_lift=air, right_foot_lift=air, shadow=1.0 - 0.1 * air, tail_phase=index / 8.0,
            beak_open=1 if index == 3 else 0,
        )  # fmt: skip
        props = []
        if index >= 2:
            props.append((BULB, 21, 0))
            ray_set = RAYS[index % 2]
            props.extend(([glyph], 21 + dx, 0 + dy) for dx, dy, glyph in ray_set)
        if index in (3, 4):
            props.append((SPARKLE, 3, 6))
        frames.append(build(pose, props))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (f'emote_{name}', INTERVALS[name], frames())
        for name, frames in (
            ('sad', emote_sad), ('angry', emote_angry), ('sleepy', emote_sleepy),
            ('thinking', emote_thinking), ('idea', emote_idea),
        )
    ]  # fmt: skip
