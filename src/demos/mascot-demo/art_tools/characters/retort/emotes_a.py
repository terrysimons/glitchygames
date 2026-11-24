"""Retort emotes, part A: happy, laugh, love, surprised, confused. Facing the viewer, 8 frames each."""

import math

from parts import Pose, render

FRAME_COUNT = 8


def _frames(pose_for_frame) -> list[list[str]]:
    return [render('s', pose_for_frame(index)) for index in range(FRAME_COUNT)]


def happy(index: int) -> Pose:
    hop = (0, -1, -2, -1, 0, -1, -2, -1)[index]
    sparkles = []
    if index % 4 in (0, 1):
        sparkles.append(('sparkle_small', 3, 6 + (index % 2)))
    if index % 4 in (2, 3):
        sparkles.append(('sparkle_small', 27, 5 + (index % 2)))
    return Pose(
        body_dy=hop,
        squash=1.0 if hop == 0 else 0.0,
        eye_mode='happy',
        wings_behind=True,
        lid=0.0,
        brow_left=1,
        brow_right=2,
        beak_open=0,
        wing_angle=-0.9 + 0.35 * math.sin(math.tau * index / 4),
        wing_length=7.2,
        shadow=1 if hop <= -2 else 2,
        bubble_speed=2,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / 4,
        tilt=(0, 1, 0, -1, 0, 1, 0, -1)[index],
        spout_lift=(0, -1, -1, 0, 0, -1, -1, 0)[index],
        feet=(0, 0) if hop == 0 else (1, 1),
        stamps=tuple(sparkles),
    )


def laugh(index: int) -> Pose:
    shake = 1 if index % 2 else -1
    tears = (
        (('tear', 7, 22 + index % 3), ('tear', 24, 22 + (index + 1) % 3))
        if index % 2 == 0
        else (('tear', 6, 21), ('tear', 25, 21))
    )
    return Pose(
        body_dx=shake if index % 4 < 2 else 0,
        body_dy=-1 if index % 2 else 0,
        squash=0.8 if index % 2 == 0 else 0.0,
        eye_mode='squeeze',
        wings_behind=True,
        lid=0.0,
        brow_left=1,
        brow_right=2,
        beak_open=2 if index % 2 else 1,
        wing_angle=-1.0 + 0.3 * shake,
        wing_length=7.2,
        slosh=1.0 * shake,
        glow=1,
        cork_dy=-1 if index % 2 else 0,
        tilt=shake,
        bubble_speed=3,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / 4,
        spout_lift=-1 if index % 2 else 1,
        stamps=tears,
    )


def love(index: int) -> Pose:
    sway = (0, 1, 1, 0, 0, -1, -1, 0)[index]
    hearts = []
    for heart_index in range(2):
        progress = ((index + heart_index * 4) % 8) / 8.0
        y = 14 - int(progress * 13)
        wobble = int(round(math.sin(math.tau * (progress + heart_index * 0.5)) * 1.5))
        x = (24 if heart_index == 0 else 3) + wobble
        if y >= 1:
            hearts.append(('heart_small', x, y))
    return Pose(
        body_dx=sway,
        body_dy=(0, 0, -1, -1, 0, 0, -1, -1)[index],
        squash=0.5 + 0.5 * math.sin(math.tau * index / 4),
        eye_mode='heart',
        wings_behind=True,
        lid=0.0,
        brow_left=1,
        brow_right=1,
        wing_angle=-0.95 + 0.2 * math.sin(math.tau * index / 8),
        wing_length=7.2,
        tilt=sway,
        glow=1 if index % 2 else 0,
        bubble_speed=1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / FRAME_COUNT,
        spout_lift=-1 if index % 4 < 2 else 0,
        stamps=tuple(hearts),
    )


def surprised(index: int) -> Pose:
    squash = (1.2, 1.5, 0.0, 0.0, 0.0, 0.0, 0.6, 0.0)[index]
    dy = (0, 0, -1, -2, -2, -1, 0, 0)[index]
    cork = (0, 0, -1, -2, -1, 0, 0, 0)[index]
    marks = (('exclaim', 25, 3),) if index >= 2 else ()
    return Pose(
        body_dy=dy,
        squash=squash,
        cork_dy=0 if dy < -1 else cork,
        eye_mode='wide',
        lid=0.0,
        brow_left=2,
        brow_right=3,
        beak_open=1 if index >= 2 else 0,
        wing_angle=(-1.35, -1.35, 0.4, 0.8, 0.8, 0.3, -1.2, -1.35)[index],
        wing_length=7.5,
        feet=(0, 0) if dy == 0 else (2, 2),
        shadow=1 if dy <= -2 else 2,
        slosh=(0, 0, 0.8, -0.8, 0.8, -0.4, 0, 0)[index],
        level=-0.5 if 2 <= index <= 5 else 0.0,
        glow=1 if 2 <= index <= 4 else 0,
        bubble_speed=2,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / FRAME_COUNT,
        spout_lift=-2 if 2 <= index <= 5 else 0,
        stamps=marks,
    )


def confused(index: int) -> Pose:
    angle = math.tau * index / FRAME_COUNT
    bob = (0, 1, 0, 0, 0, 1, 0, 0)[index]
    return Pose(
        body_dx=(0, 0, 1, 1, 0, 0, -1, -1)[index],
        lid=0.25,
        eye_mode='open',
        look=(math.cos(angle) * 1.2, math.sin(angle) * 0.9),
        brow_left=0,
        brow_right=3 if index % 4 < 3 else 2,
        beak_open=0,
        tilt=(0, 1, 1, 0, 0, -1, -1, 0)[index],
        slosh=math.sin(angle) * 1.0,
        wing_angle=(-1.35, -1.3, -1.2, -1.3, -1.35, -1.3, -1.2, -1.3)[index],
        bubble_speed=1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / FRAME_COUNT,
        spout_lift=(0, -1, 0, 1, 0, -1, 0, 1)[index],
        stamps=(('question', 24, 2 + bob),),
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.12, _frames(happy)),
        ('emote_laugh', 0.1, _frames(laugh)),
        ('emote_love', 0.14, _frames(love)),
        ('emote_surprised', 0.11, _frames(surprised)),
        ('emote_confused', 0.15, _frames(confused)),
    ]
