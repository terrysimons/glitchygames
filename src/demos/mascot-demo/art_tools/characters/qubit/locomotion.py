"""walk_<dir> and fly_<dir> for all eight directions.

Walk is a quick hop-step: the body lifts 2 px on each step, the feet alternate, the tail and ear tufts lag the
hop, the head leans into it, so the back views read as a hop and not as an idle.  Fly is a real wingbeat: wings
sweep from a high up-stroke (underside lit) to a low down-stroke while the body is thrown up by the down-stroke
and the shadow shrinks.
"""

from parts import DIRECTIONS, Pose, draw_qubit

WALK_INTERVAL = 0.12
FLY_INTERVAL = 0.1

WALK_BODY_DY = [0, -2, -3, 0, -2, -3]
WALK_LEFT = [0, 2, 2, 0, 0, 0]
WALK_RIGHT = [0, 0, 0, 0, 2, 2]
WALK_SWAY = [0.0, 0.8, 0.0, 0.0, -0.8, 0.0]
WALK_TAIL = [0, -2, -1, 0, 2, 1]
WALK_TUFT = [0.0, 1.0, 0.0, 0.0, 1.0, 0.0]
WALK_SHADOW = [1.0, 0.85, 0.75, 1.0, 0.85, 0.75]
WALK_SQUASH = [0.97, 1.0, 1.02, 0.97, 1.0, 1.02]
WALK_STATE = [0.0, 0.0, 0.5, 1.0, 1.0, 0.5]

# Fly: +1 is the top of the up-stroke, -1 the bottom of the down-stroke.
FLY_FLAP = [1.0, 0.45, -0.5, -1.0, -0.3, 0.7]
FLY_BODY_DY = [0, 0, -1, -2, -2, -1]
FLY_SHADOW = [0.8, 0.8, 0.7, 0.6, 0.6, 0.7]
FLY_STATE = [0.0, 0.0, 0.5, 1.0, 1.0, 0.5]


def walk_frames(direction):
    return [
        draw_qubit(
            Pose(
                direction=direction,
                body_dy=WALK_BODY_DY[index],
                left_lift=WALK_LEFT[index],
                right_lift=WALK_RIGHT[index],
                sway=WALK_SWAY[index],
                tail_swing=WALK_TAIL[index],
                tuft_dy=WALK_TUFT[index],
                shadow=WALK_SHADOW[index],
                squash=WALK_SQUASH[index],
                state=WALK_STATE[index],
                orbit=index * 60.0 + 50,
                ghost_dy=-1 - (index % 2),
            )
        )
        for index in range(6)
    ]


def fly_frames(direction):
    return [
        draw_qubit(
            Pose(
                direction=direction,
                wings='spread',
                flap=FLY_FLAP[index],
                body_dy=FLY_BODY_DY[index],
                shadow=FLY_SHADOW[index],
                state=FLY_STATE[index],
                orbit=index * 60.0 + 80,
                orbit_radius=10.0,
                tail_swing=-FLY_FLAP[index] * 1.5,
                tuft_dy=2.0,
                squash=0.96,
                ghost_dy=-2 if index % 2 else -1,
                ghost_dx=None,
                left_lift=0,
                right_lift=0,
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
