"""Kelvin locomotion: walk_<dir> (a stately hop-waddle) and fly_<dir> (broad wingbeats), 6 frames."""

from owl import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.12
FLY_INTERVAL = 0.11

LEFT_FOOT_STEP = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT = (0, 2, 2, 0, 0, 0)
WALK_BODY_DY = (0, -1, -2, 0, -1, -2)
WALK_BODY_DX = (0, -1, -1, 0, 1, 1)
WALK_HEAD_DX = (0, 1, 1, 0, -1, -1)
WALK_TAIL = (-2.0, -1.0, 1.0, 2.0, 1.0, -1.0)
WALK_BREATH = (0.3, 0.5, 0.0, 0.3, 0.5, 0.0)
WALK_SQUASH = (0.6, 0.0, 0.0, 0.6, 0.0, 0.0)

WING_ANGLE = (22.0, 22.0, 8.0, -26.0, -42.0, -10.0)
WING_SWEEP = (-1.0, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_DY = (-1, -1, -2, -2, -2, -1)
FLY_SHADOW = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TAIL_LIFT = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_SHARD = (-1.0, -1.0, -1.0, -1.0, -1.0, -1.0)


def walk_pose(frame_index: int) -> Pose:
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_dx=WALK_BODY_DX[frame_index],
        body_dy=WALK_BODY_DY[frame_index],
        head_dx=WALK_HEAD_DX[frame_index],
        squash=WALK_SQUASH[frame_index],
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow_dx=WALK_BODY_DX[frame_index],
        tail_swing=WALK_TAIL[frame_index],
        wing_raise=(0.0, 0.6, 1.0, 0.0, 0.6, 1.0)[frame_index],
        crystal=(0.0, 1.0, 0.0, 0.0, 1.0, 0.0)[frame_index],
        shadow=1.0 - 0.15 * (WALK_BODY_DY[frame_index] != 0),
    )


def fly_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_BODY_DY[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=8.0,
        wing_chord=10.5,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        crystal=FLY_SHARD[frame_index],
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction, fly_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    return result
