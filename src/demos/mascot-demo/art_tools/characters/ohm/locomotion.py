"""walk_<dir> and fly_<dir> for all eight directions.

Walk is a calm hop-waddle: the pebble rocks side to side, one wire foot lifts at a time.  Fly is gentle
levitation with real wingbeats: small wings sweep from a high up-stroke (lit underside) to a low
down-stroke while the body rises and sinks and the shadow shrinks and grows beneath it.
"""

from parts import DIRECTIONS, Pose, draw_ohm

WALK_INTERVAL = 0.14
FLY_INTERVAL = 0.12

WALK_BODY_DY = [0, -1, 0, 0, -1, 0]
WALK_BODY_DX = [0, -1, 0, 0, 1, 0]
WALK_LEFT_LIFT = [0, 2, 1, 0, 0, 0]
WALK_RIGHT_LIFT = [0, 0, 0, 0, 2, 1]
WALK_HALO_DY = [0, 0, -1, 0, 0, -1]
WALK_SQUASH = [1.0, 1.03, 1.0, 1.0, 1.03, 1.0]

# Fly: +1 is the top of the up-stroke, -1 the bottom of the down-stroke.
FLY_FLAP = [1.0, 0.45, -0.55, -1.0, -0.2, 0.7]
FLY_BODY_DY = [
    -3,
    -2,
    -1,
    -2,
    -3,
    -4,
]  # the body sinks as the wings go up and is thrown up by the down-stroke
FLY_SHADOW = [0.55, 0.65, 0.8, 0.65, 0.55, 0.5]
FLY_HALO_DY = [0, 0, 0, 0, 0, 0]


def walk_frames(direction):
    return [
        draw_ohm(
            Pose(
                direction=direction,
                body_dy=WALK_BODY_DY[index],
                body_dx=WALK_BODY_DX[index],
                left_lift=WALK_LEFT_LIFT[index],
                right_lift=WALK_RIGHT_LIFT[index],
                halo_dy=WALK_HALO_DY[index],
                squash=WALK_SQUASH[index],
                halo_glow=2,
                gem=2,
            )
        )
        for index in range(6)
    ]


def fly_frames(direction):
    return [
        draw_ohm(
            Pose(
                direction=direction,
                wings='spread',
                flap=FLY_FLAP[index],
                body_dy=FLY_BODY_DY[index],
                legs='dangle',
                shadow=FLY_SHADOW[index],
                halo_glow=3 if index in (0, 5) else 2,
                gem=3 if index in (0, 5) else 2,
            )
        )
        for index in range(6)
    ]


def animations():
    result = [
        (f'walk_{direction}', WALK_INTERVAL, walk_frames(direction)) for direction in DIRECTIONS
    ]
    result += [
        (f'fly_{direction}', FLY_INTERVAL, fly_frames(direction)) for direction in DIRECTIONS
    ]
    return result
