"""Byte locomotion: walk_<dir> (a bouncy hop-waddle) and fly_<dir> (wingbeats), 6 frames each."""

from parts import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.11
FLY_INTERVAL = 0.1

WALK_DY = (0, -1, 0, 0, -1, 0)
WALK_DX = (-1, 0, 1, 1, 0, -1)
WALK_LEFT_LIFT = (0, 1, 1, 0, 0, 0)
WALK_RIGHT_LIFT = (0, 0, 0, 0, 1, 1)
WALK_TAIL = (-1, 0, 1, 1, 0, -1)

FLY_DY = (-2, -2, -3, -4, -3, -2)  # the body rises on the downstroke
FLY_SHADOW = (2, 2, 1, 1, 1, 2)
FLY_TAIL_DY = (0, 0, -1, -1, 0, 0)


def walk_pose(direction: str, index: int) -> Pose:
    return Pose(
        dx=WALK_DX[index] if direction in ('s', 'n') else 0,
        dy=WALK_DY[index],
        tail_dx=WALK_TAIL[index],
        left_foot_lift=WALK_LEFT_LIFT[index],
        right_foot_lift=WALK_RIGHT_LIFT[index],
        shadow=1 if WALK_DY[index] else 2,
        eyes='open',
        mouth='smile' if index in (1, 4) else 'closed',
    )


def fly_pose(index: int) -> Pose:
    return Pose(
        dy=FLY_DY[index],
        tail_dy=FLY_TAIL_DY[index],
        wing=index,
        feet=True,
        shadow=FLY_SHADOW[index],
        eyes='wide' if index in (3, 4) else 'open',
        mouth='closed',
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(direction, index)) for index in range(6)],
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
