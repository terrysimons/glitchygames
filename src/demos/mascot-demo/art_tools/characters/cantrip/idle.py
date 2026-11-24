"""Cantrip idle: a breath, the hat sliding down over the eyes and being pushed back, a blink, a tail wag."""

from parts import DIRECTIONS, Pose, render, rows_of

FRAME_COUNT = 6
INTERVAL = 0.3
SQUASH = (1.0, 1.015, 1.03, 1.015, 1.0, 0.985)
HAT_LIFT = (0.0, 0.0, -0.4, -1.3, -0.5, 0.2)
TIP_SWING = (0.0, 0.8, 1.6, 0.8, 0.0, -1.0)
WING = (-78, -77, -75, -77, -79, -80)
LOOK = (0, 0, 1, 1, 0, -1)
STARS = (1, 1, 2, 1, 0, 1)
TAIL = (0, 7, 0, -7, 0, 7)
BLINK_FRAME = 4


def idle_pose(direction, index):
    return Pose(
        direction=direction,
        squash=SQUASH[index],
        hat_lift=HAT_LIFT[index],
        tip_swing=TIP_SWING[index],
        wing_angle=WING[index],
        look_dx=LOOK[index],
        stars=STARS[index],
        tail_yaw=TAIL[index],
        openness=0.0 if index == BLINK_FRAME else 1.0,
    )


def idle_animations():
    return [
        (
            f'idle_{direction}',
            INTERVAL,
            [rows_of(render(idle_pose(direction, i))) for i in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
