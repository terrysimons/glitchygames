"""Retort walk and fly animations, 6 frames each, for the eight directions.

Walk is a hop-waddle: the flask squashes on landing, springs up two pixels, sways a pixel to one
side, and the liquid sloshes the other way, so the hop reads from behind as well as from the
front. Fly is a wingbeat: copper feather fans sweep from high up to low down while the body
bobs, feet are tucked, and a small shadow shrinks as the body rises.
"""

from parts import DIRECTIONS, Pose, render

WALK_INTERVAL = 0.1
FLY_INTERVAL = 0.09
FRAME_COUNT = 6

WALK_DY = (0, -1, -2, -2, -1, 0)
WALK_SQUASH = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
WALK_DX = (-1, -1, 0, 1, 1, 0)
WALK_FEET = ((0, 0), (1, 0), (2, 1), (0, 2), (0, 1), (0, 0))
WALK_WING = (-1.35, -1.2, -1.1, -1.1, -1.2, -1.45)
WALK_SLOSH = (0.9, 0.6, -0.2, -0.9, -0.6, 0.2)
WALK_TILT = (1, 1, 0, -1, -1, 0)

FLY_ANGLE = (0.75, 0.4, -0.1, -0.7, -0.2, 0.4)
FLY_DY = (-1, -1, -2, -2, -2, -1)


def walk_pose(frame_index: int) -> Pose:
    return Pose(
        body_dx=WALK_DX[frame_index],
        body_dy=WALK_DY[frame_index],
        squash=WALK_SQUASH[frame_index],
        tilt=WALK_TILT[frame_index],
        feet=WALK_FEET[frame_index],
        wing_angle=WALK_WING[frame_index],
        slosh=WALK_SLOSH[frame_index],
        shadow=1 if WALK_DY[frame_index] <= -2 else 2,
        lid=0.3,
        brow_right=1,
        spout_lift=(0, -1, -1, 0, 1, 1)[frame_index],
        tail_phase=frame_index / FRAME_COUNT,
        bubble_phase=frame_index / FRAME_COUNT,
        bubble_speed=2,
        cyan_bubble_phase=frame_index / FRAME_COUNT,
    )


def fly_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_DY[frame_index],
        wing_angle=FLY_ANGLE[frame_index],
        wing_length=7.4,
        tuck_feet=True,
        shadow=1 if FLY_DY[frame_index] <= -2 else 2,
        lid=0.25,
        brow_right=1,
        slosh=(0.6, 0.3, -0.3, -0.6, -0.3, 0.3)[frame_index],
        spout_lift=(1, 0, -1, -1, 0, 1)[frame_index],
        tail_phase=frame_index / FRAME_COUNT,
        bubble_phase=frame_index / FRAME_COUNT,
        bubble_speed=2,
        cyan_bubble_phase=frame_index / FRAME_COUNT,
        tilt=(0, 0, 0, 1, 0, 0)[frame_index],
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    result = []
    for direction in DIRECTIONS:
        result.append((
            f'walk_{direction}',
            WALK_INTERVAL,
            [render(direction, walk_pose(index)) for index in range(FRAME_COUNT)],
        ))
    for direction in DIRECTIONS:
        result.append((
            f'fly_{direction}',
            FLY_INTERVAL,
            [render(direction, fly_pose(index)) for index in range(FRAME_COUNT)],
        ))
    return result
