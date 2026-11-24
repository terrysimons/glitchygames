"""Cantrip walk (a bouncy hop-waddle) and flight (hat streaming, wings beating, feet tucked)."""

import math

from parts import DIRECTIONS, Pose, render, rows_of

HOP_RISE = (0.0, 1.8, 0.9, 0.0, 1.8, 0.9)
HOP_SQUASH = (0.92, 1.06, 1.0, 0.92, 1.06, 1.0)
HOP_ROLL = (-7, -3, 4, 7, 3, -4)  # the hat leans with the waddle
HOP_TAIL = (-16, -6, 10, 16, 6, -10)
HOP_WING = (-82, -52, -64, -82, -52, -64)
FLAP_ANGLE = (
    58,
    30,
    -6,
    -42,
    -12,
    30,
)  # wing angle above horizontal: up-stroke high, down-stroke low
FLAP_BODY = (-0.6, -0.1, 0.8, 0.5, -0.2, -0.5)
FLY_TIP = (1.5, 0.5, -1.5, -2.5, -0.5, 1.0)


def walk_pose(direction, index):
    left_planted = index < 3
    return Pose(
        direction=direction,
        body_dy=HOP_RISE[index],
        squash=HOP_SQUASH[index],
        hat_roll=HOP_ROLL[index],
        tip_swing=-HOP_ROLL[index] * 0.4,
        tip_droop=0.45 + (0.2 if HOP_RISE[index] > 1.5 else 0.0),
        hat_height=9.0 - 1.4 * HOP_RISE[index],
        wing_angle=HOP_WING[index],
        wing_sweep=8.0,
        tail_yaw=HOP_TAIL[index],
        tail_lift=24 + (10 if HOP_RISE[index] > 1.5 else 0),
        left_foot_forward=0.9 if left_planted else -0.8,
        right_foot_forward=-0.8 if left_planted else 0.9,
        right_foot_lift=0.0 if left_planted else 0.4,
        left_foot_lift=0.4 if left_planted else 0.0,
        shadow=1.0 - 0.14 * HOP_RISE[index],
        stars=(1, 2, 1, 1, 2, 1)[index],
    )


def fly_pose(direction, index):
    flap = FLAP_ANGLE[index]
    return Pose(
        direction=direction,
        body_dy=2.4 + FLAP_BODY[index],
        squash=1.0,
        hat_pitch=-6.0,
        tip_droop=0.8,
        tip_back=7.0,
        tip_swing=FLY_TIP[index],
        wing_angle=flap,
        wing_length=4.1,
        wing_thickness=1.5,
        wing_chord=4.0,
        wing_sweep=20.0,
        wing_roll=-flap * 0.3,
        feet='tuck',
        tail_lift=14 + flap * 0.25,
        tail_yaw=math.sin(index) * 5,
        shadow=0.7 - 0.08 * FLAP_BODY[index],
        stars=(1, 2, 1, 1, 2, 1)[index],
        hat_height=7.0,
    )


def animations():
    result = []
    for direction in DIRECTIONS:
        result.append((
            f'walk_{direction}',
            0.12,
            [rows_of(render(walk_pose(direction, i))) for i in range(6)],
        ))
    for direction in DIRECTIONS:
        result.append((
            f'fly_{direction}',
            0.1,
            [rows_of(render(fly_pose(direction, i))) for i in range(6)],
        ))
    return result
