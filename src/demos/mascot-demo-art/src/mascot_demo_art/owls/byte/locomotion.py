"""Byte locomotion: walk_<dir> (a bouncy hop-waddle) and fly_<dir> (wingbeats), 6 frames each."""

from mascot_demo_art.owls.byte.parts import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.11
FLY_INTERVAL = 0.1

WALK_OFFSET_Y = (0, -1, 0, 0, -1, 0)
WALK_OFFSET_X = (-1, 0, 1, 1, 0, -1)
WALK_LEFT_LIFT = (0, 1, 1, 0, 0, 0)
WALK_RIGHT_LIFT = (0, 0, 0, 0, 1, 1)
WALK_TAIL = (-1, 0, 1, 1, 0, -1)

FLY_OFFSET_Y = (-2, -2, -3, -4, -3, -2)  # the body rises on the downstroke
FLY_SHADOW = (2, 2, 1, 1, 1, 2)
FLY_TAIL_OFFSET_Y = (0, 0, -1, -1, 0, 0)
# Walk frames that smile, and fly frames with wide eyes
WALK_SMILE_FRAMES = frozenset({1, 4})
FLY_WIDE_FRAMES = frozenset({3, 4})
# Directions in which the walk shifts the body sideways
WALK_SIDEWAYS_DIRECTIONS = frozenset({'s', 'n'})


def walk_pose(direction: str, index: int) -> Pose:
    """Return the pose of walk frame ``index`` facing ``direction``.

    Args:
        direction: The facing direction.
        index: The frame index.

    Returns:
        The pose.

    """
    return Pose(
        offset_x=WALK_OFFSET_X[index] if direction in WALK_SIDEWAYS_DIRECTIONS else 0,
        offset_y=WALK_OFFSET_Y[index],
        tail_offset_x=WALK_TAIL[index],
        left_foot_lift=WALK_LEFT_LIFT[index],
        right_foot_lift=WALK_RIGHT_LIFT[index],
        shadow=1 if WALK_OFFSET_Y[index] else 2,
        eyes='open',
        mouth='smile' if index in WALK_SMILE_FRAMES else 'closed',
    )


def fly_pose(index: int) -> Pose:
    """Return the pose of fly frame ``index`` (the wingbeat stroke).

    Args:
        index: The frame index.

    Returns:
        The pose.

    """
    return Pose(
        offset_y=FLY_OFFSET_Y[index],
        tail_offset_y=FLY_TAIL_OFFSET_Y[index],
        wing=index,
        feet=True,
        shadow=FLY_SHADOW[index],
        eyes='wide' if index in FLY_WIDE_FRAMES else 'open',
        mouth='closed',
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    """Return the walk and fly animations, one of each per direction.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction=direction, pose=walk_pose(direction, index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction=direction, pose=fly_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    return result
