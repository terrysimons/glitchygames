"""Retort emotes, part B: sad, angry, sleepy, thinking, idea. Facing the viewer, 8 frames each."""

import math

from parts import Pose, render

FRAME_COUNT = 8


def _frames(pose_for_frame) -> list[list[str]]:
    return [render('s', pose_for_frame(index)) for index in range(FRAME_COUNT)]


def sad(index: int) -> Pose:
    sigh = 0.5 + 0.5 * math.sin(math.tau * index / FRAME_COUNT)
    tear_y = 21 + (index % 4) * 2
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
        spout_lift=2 if sigh > 0.3 else 1,
        level=0.8,
        slosh=0.3 * math.sin(math.tau * index / FRAME_COUNT),
        bubble_speed=1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=0.1 * index / FRAME_COUNT,
        stamps=(('tear', 11, tear_y), ('tear', 20, 21 + ((index + 2) % 4) * 2)),
    )


def angry(index: int) -> Pose:
    shake = (1, -1)[index % 2]
    puff_height = index % 4
    stamps = [('anger', 25, 2 + (index % 2))]
    stamps.append(('puff_small', 6 - (puff_height % 2), 7 - puff_height))
    stamps.append(('puff_small', 23 + (puff_height % 2), 7 - ((puff_height + 2) % 4)))
    return Pose(
        body_dx=shake if index % 4 != 3 else 0,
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
        cork_dy=-1 if index % 2 else 0,
        tilt=shake,
        glow=1,
        slosh=0.8 * shake,
        bubble_speed=4,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT * 2,
        tail_phase=index / 4,
        spout_lift=-1 if index % 2 else 0,
        feet=(0, 0),
        stamps=tuple(stamps),
    )


def sleepy(index: int) -> Pose:
    breath = 0.5 + 0.5 * math.sin(math.tau * index / FRAME_COUNT)
    nod = (0, 0, 1, 1, 2, 1, 0, 0)[index]
    stamps = []
    if index < 7:
        stamps.append(('zed_small', 23, 11 - index))
    if index >= 3 or index == 0:
        stamps.append(('zed_big', 26, 5 - (index % 3) if index else 3))
    if 2 <= index <= 5:
        size = ('bubble_big',)
        stamps.append((size[0], 17, 20))
    return Pose(
        squash=breath * 1.2,
        lid=1.0,
        eye_mode='closed' if index in (3, 4, 5) else 'open',
        brow_left=0,
        brow_right=0,
        beak_open=0,
        wing_angle=-1.45,
        tilt=nod - 1,
        body_dy=0,
        spout_lift=1 + (1 if nod == 2 else 0),
        slosh=0.2 * math.sin(math.tau * index / FRAME_COUNT),
        level=0.3,
        bubble_speed=1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=0.05 * index,
        stamps=tuple(stamps),
    )


def thinking(index: int) -> Pose:
    angle = math.tau * index / FRAME_COUNT
    lit = (0, 1, 2, 3, 3, 2, 1, 0)[index]
    dots = []
    for dot_index, dot_x in enumerate((21, 24, 27)):
        dots.append(('dot' if dot_index < lit else 'dot_dim', dot_x, 3))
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
        glow=1 if index % 4 == 0 else 0,
        stamps=tuple(dots),
    )


def idea(index: int) -> Pose:
    lit = index >= 2
    stamps = []
    if index < 2:
        stamps.append(('sparkle_small', 25, 5 - index))
    else:
        stamps.append(('bulb', 24, 1))
        if index % 2 == 1:
            stamps.extend([('sparkle_small', 21, 2), ('sparkle_small', 29 - 2, 10)])
    hop = (0, 0, -1, -1, 0, 0, -1, 0)[index]
    return Pose(
        body_dy=hop,
        squash=(1.0, 0.8, 0.0, 0.0, 0.5, 0.5, 0.0, 0.5)[index],
        eye_mode='wide',
        lid=0.0,
        brow_left=2,
        brow_right=3,
        beak_open=1 if lit else 0,
        wing_angle=(-1.35, -1.35, 0.4, 0.9, 0.7, 0.4, 0.9, 0.5)[index],
        wing_length=7.5,
        glow=2 if lit else 0,
        cork_dy=-1 if index in (2, 3) else 0,
        slosh=(0, 0, 0.6, -0.6, 0.4, -0.4, 0.2, 0)[index],
        bubble_speed=3 if lit else 1,
        bubble_phase=index / FRAME_COUNT,
        cyan_bubble_phase=index / FRAME_COUNT,
        tail_phase=index / FRAME_COUNT,
        spout_lift=-2 if lit else 0,
        feet=(0, 0) if hop == 0 else (1, 1),
        stamps=tuple(stamps),
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.16, _frames(sad)),
        ('emote_angry', 0.08, _frames(angry)),
        ('emote_sleepy', 0.2, _frames(sleepy)),
        ('emote_thinking', 0.14, _frames(thinking)),
        ('emote_idea', 0.12, _frames(idea)),
    ]
