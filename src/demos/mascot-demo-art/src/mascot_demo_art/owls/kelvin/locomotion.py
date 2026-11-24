"""Kelvin locomotion: walk_<dir> (a stately hop-waddle) and fly_<dir> (broad wingbeats).

Six frames each.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.kelvin.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.12
FLY_INTERVAL: Final = 0.11
FRAME_COUNT: Final = 6

LEFT_FOOT_STEP: Final = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT: Final = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT: Final = (0, 2, 2, 0, 0, 0)
WALK_BODY_OFFSET_Y: Final = (0, -1, -2, 0, -1, -2)
WALK_BODY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
WALK_HEAD_OFFSET_X: Final = (0, 1, 1, 0, -1, -1)
WALK_TAIL: Final = (-2.0, -1.0, 1.0, 2.0, 1.0, -1.0)
WALK_BREATH: Final = (0.3, 0.5, 0.0, 0.3, 0.5, 0.0)
WALK_WING_RAISE: Final = (0.0, 0.6, 1.0, 0.0, 0.6, 1.0)
WALK_CRYSTAL: Final = (0.0, 1.0, 0.0, 0.0, 1.0, 0.0)
WALK_SQUASH: Final = (0.6, 0.0, 0.0, 0.6, 0.0, 0.0)

WING_ANGLE: Final = (22.0, 22.0, 8.0, -26.0, -42.0, -10.0)
WING_SWEEP: Final = (-1.0, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -2, -2, -2, -1)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TAIL_LIFT: Final = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_SHARD: Final = (-1.0, -1.0, -1.0, -1.0, -1.0, -1.0)


def walk_pose(frame_index: int) -> Pose:
    """Return the walk pose for one frame.

    Returns:
        The pose.

    """
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_offset_x=WALK_BODY_OFFSET_X[frame_index],
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        head_offset_x=WALK_HEAD_OFFSET_X[frame_index],
        squash=WALK_SQUASH[frame_index],
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        tail_swing=WALK_TAIL[frame_index],
        wing_raise=WALK_WING_RAISE[frame_index],
        crystal=WALK_CRYSTAL[frame_index],
        shadow=1.0 - 0.15 * (WALK_BODY_OFFSET_Y[frame_index] != 0),
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the fly pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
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


def animations() -> list[Animation]:
    """Return the eight walk and the eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction and movement.

    """
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction, fly_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    return result
