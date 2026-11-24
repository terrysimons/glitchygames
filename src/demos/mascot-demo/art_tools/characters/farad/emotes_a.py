"""Farad emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

from owl import Pose
from props import (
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
)  # fmt: skip

INTERVALS = {'happy': 0.12, 'laugh': 0.09, 'love': 0.16, 'surprised': 0.12, 'confused': 0.18}


def emote_happy() -> list[list[str]]:
    # Glad hops: crouch, spring (feet up, shadow shrinks), land. Joyful ^ ^ eyes, sparkles twinkling.
    body_dy = (1, -1, -3, -2, 1, -1, -3, -2)
    squash = (1.8, 0.0, -0.6, -0.2, 1.8, 0.0, -0.6, -0.2)
    charge = (0.5, 0.6, 0.75, 0.9, 1.0, 0.9, 0.75, 0.6)
    frames = []
    for index in range(8):
        air = max(0, -body_dy[index])
        pose = Pose(
            body_dy=body_dy[index], squash=squash[index], lean=1.0 * wave(index, 4),
            left_foot_lift=air, right_foot_lift=air, shadow=1.0 - 0.12 * air,
            tuft_lift=min(3, air), tail_phase=index / 8.0, charge=charge[index],
            beak_open=1 if air >= 3 else 0,
        )  # fmt: skip
        phase = index % 4
        props = [
            (SPARKLE if phase in (0, 1) else SPARKLE_DOT, 2, 3 + phase),
            (SPARKLE if phase in (2, 3) else SPARKLE_DOT, 27, 5 - phase // 2 + 2),
            (SPARKLE_DOT, 4 + phase * 2, 1),
        ]
        frames.append(build(pose, props, eyes='joy'))
    return frames


def emote_laugh() -> list[list[str]]:
    # Shaking with laughter: > < squeezed eyes, beak wide open, can jittering, tears flying.
    frames = []
    for index in range(8):
        pose = Pose(
            body_dy=(0, -1, 0, -1, 0, -1, 0, -1)[index],
            lean=1.5 * (1 if index % 2 == 0 else -1),
            squash=0.8 if index % 2 == 0 else -0.3,
            beak_open=2 if index % 2 == 0 else 1,
            tuft_lift=1.0 if index % 2 else 0.0,
            tail_phase=index / 4.0, charge=(0.4, 0.8)[index % 2],
        )  # fmt: skip
        tear_out = index % 4
        props = [
            (DROP, 7 - tear_out, 11 + tear_out), (DROP, 24 + tear_out, 11 + tear_out),
            (SPARKLE_DOT, 3, 3 + (index % 3)), (SPARKLE_DOT, 28, 4 + (index % 3)),
        ]  # fmt: skip
        frames.append(build(pose, props, eyes='squeeze' if index % 4 != 3 else 'arc'))
    return frames


def emote_love() -> list[list[str]]:
    # Heart eyes that pulse, a slow sway, hearts rising off the vent, the bar glowing pink and full.
    frames = []
    for index in range(8):
        pose = Pose(
            lean=1.2 * wave(index, 8), body_dy=(0, 0, -1, -1, 0, 0, -1, -1)[index],
            breath=0.5 + 0.5 * wave(index, 8), tail_phase=index / 8.0, charge=1.0,
            bar_lit='H', bar_top='g', tuft_lift=0.0 if index % 2 else 1.0,
        )  # fmt: skip
        rise = index
        props = [
            (HEART_BIG if index % 4 < 2 else HEART_SMALL, 22 + (index % 2), 14 - rise * 2 % 14),
            (HEART_SMALL, 3 - index % 2, 12 - (rise * 2 + 6) % 12),
            (HEART_TINY, 26, 24 - (rise * 3) % 20),
            (HEART_TINY, 3, 22 - (rise * 3 + 7) % 18),
        ]
        frames.append(build(pose, props, eyes='heart' if index % 4 < 2 else 'heart_small'))
    return frames


def emote_surprised() -> list[list[str]]:
    # A jolt: the can jumps, vent tabs spring up, eyes go wide with pinprick pupils, bar slams full.
    body_dy = (0, -1, -4, -3, -1, 0, 0, 0)
    tuft = (0.0, 1.0, 4.0, 4.0, 3.0, 2.0, 1.0, 0.0)
    charge = (0.4, 0.6, 1.0, 1.0, 1.0, 0.8, 0.6, 0.4)
    frames = []
    for index in range(8):
        air = max(0, -body_dy[index])
        pose = Pose(
            body_dy=body_dy[index], squash=-0.6 if air else (1.0 if index == 5 else 0.0),
            eye_scale=1.0 if index == 0 else 1.2, pupil=1.0 if index == 0 else 0.55,
            beak_open=2 if 1 < index < 6 else 0, tuft_lift=tuft[index],
            left_foot_lift=air, right_foot_lift=air, shadow=1.0 - 0.12 * air,
            charge=charge[index], tail_phase=index / 8.0, lean=(0, 0, 0, 0.5, -0.5, 0.3, 0, 0)[index],
        )  # fmt: skip
        props = []
        if 1 <= index <= 6:
            props.append((EXCLAIM, 25, 3 + (1 if index in (1, 6) else 0)))
            props.append((SPARKLE_DOT, 3, 6 - (index % 2)))
        frames.append(build(pose, props))
    return frames


def emote_confused() -> list[list[str]]:
    # The can tilts one way then the other, pupils wander, one frame of spiral eyes, question marks.
    frames = []
    for index in range(8):
        glance = (-1.2, -0.6, 0.6, 1.2, 1.2, 0.6, -0.6, -1.2)[index]
        pose = Pose(
            lean=2.0 * wave(index, 8), look_x=glance, look_y=-0.6 * abs(glance),
            eye_lid=0.0, eye_lid_slant=0.0, charge=(0.3, 0.7, 0.4, 0.9, 0.3, 0.6, 0.5, 0.8)[index],
            tuft_lift=(0, 1, 0, -1, 0, 1, 0, -1)[index], tail_phase=index / 8.0,
            body_dx=0, shadow=1.0,
        )  # fmt: skip
        props = [
            (QUESTION if index % 4 < 2 else QUESTION_SMALL, 24, 2 + (index % 2)),
            (QUESTION_SMALL, 3, 5 + (index % 3)),
        ]
        if index in (3, 4):
            props.append((TEAR, 5, 7))  # a sweat drop
        frames.append(build(pose, props, eyes='spiral' if index in (3, 4) else None))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (f'emote_{name}', INTERVALS[name], frames())
        for name, frames in (
            ('happy', emote_happy), ('laugh', emote_laugh), ('love', emote_love),
            ('surprised', emote_surprised), ('confused', emote_confused),
        )
    ]  # fmt: skip
