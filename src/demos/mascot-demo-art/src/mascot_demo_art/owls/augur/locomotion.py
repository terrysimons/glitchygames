"""Walk (an owl's hop-waddle) and fly (wingbeat, lifted body, shadow) for all eight directions."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.augur import owl

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 6
WALK_INTERVAL: Final = 0.1
FLY_INTERVAL: Final = 0.09
WALK_LIFT: Final = (0.0, -1.0, -1.0, -1.0, 0.0, 0.0)
WALK_SWAY: Final = (-1, -1, 0, 1, 1, 0)
WALK_FOOT_LEFT: Final = (0, 2, 2, 0, 0, 0)
WALK_FOOT_RIGHT: Final = (0, 0, 0, 0, 2, 2)
WALK_TAIL: Final = (12, 8, 0, -12, -8, 0)
WALK_WING: Final = (-80, -70, -62, -80, -70, -62)
# The walk's squash lands on the frames whose feet are both down
WALK_SQUASH_FRAMES: Final = frozenset({0, 4})
FLY_WING_ANGLES: Final = (64, 38, 6, -30, -50, -14)
FLY_LIFT: Final = (-2.0, -3.0, -2.0, -1.0, -1.0, -2.0)
# Wings below this angle (degrees) are on the down-stroke
DOWNSTROKE_ANGLE: Final = -10
# Facing (yaw cosine) beyond which flying wings show their cream fronts or red backs
WING_FACE_COSINE: Final = 0.5
SYMBOLS: Final = ('plus', 'star', 'moon', 'hourglass', 'cross', 'ring')


def walk_pose(direction: str, frame_index: int) -> owl.Pose:
    """Return the walk pose for one direction and frame.

    Returns:
        The pose.

    """
    yaw = owl.DIRECTION_ANGLES[direction]
    yaw_cosine = math.cos(math.radians(yaw))
    # The tail swings the other way when the owl faces away
    mirror = 1 if yaw_cosine > owl.BACK_FACING_COSINE else -1
    return owl.Pose(
        yaw=yaw,
        lift=WALK_LIFT[frame_index],
        body_offset_x=WALK_SWAY[frame_index],
        squash=0.8 if WALK_LIFT[frame_index] == 0 and frame_index in WALK_SQUASH_FRAMES else 0.0,
        wing_left=WALK_WING[frame_index],
        wing_right=WALK_WING[(frame_index + 3) % FRAME_COUNT],
        tail_swing=WALK_TAIL[frame_index] * mirror,
        crest_angle=-WALK_TAIL[frame_index] * 0.6,
        foot_left_lift=WALK_FOOT_LEFT[frame_index],
        foot_right_lift=WALK_FOOT_RIGHT[frame_index],
        symbol_left=SYMBOLS[frame_index],
        symbol_right=SYMBOLS[frame_index],
    )


def fly_pose(direction: str, frame_index: int) -> owl.Pose:
    """Return the fly pose for one direction and frame.

    Returns:
        The pose.

    """
    yaw = owl.DIRECTION_ANGLES[direction]
    yaw_cosine = math.cos(math.radians(yaw))
    yaw_sine = math.sin(math.radians(yaw))
    angle = FLY_WING_ANGLES[frame_index]
    if yaw_cosine > WING_FACE_COSINE:
        mode = 'cream'
    elif yaw_cosine < -WING_FACE_COSINE:
        mode = 'red'
    else:
        mode = 'alternate'
    downstroke = angle < DOWNSTROKE_ANGLE
    return owl.Pose(
        yaw=yaw,
        lift=FLY_LIFT[frame_index],
        wing_left=angle,
        wing_right=angle,
        wing_back=0.75,
        wing_length=11.0 - 2.5 * abs(yaw_cosine),
        wing_spread=21.0,
        wing_width=6.4,
        wing_shoulder=4.8,
        wing_far_offset=14.0,
        wing_cards=3,
        wing_mode=mode,
        tail_swing=(6 if downstroke else -4) * (1 if yaw_sine >= 0 else -1),
        tail_length=5.0,
        crest_length=2.8,
        crest_spread=40.0,
        crest_angle=(-10 if downstroke else 8),
        feet_tucked=True,
        shadow_width=6.5 + (1.0 if angle > 0 else 0.0),
        symbol_left=SYMBOLS[frame_index],
        symbol_right=SYMBOLS[frame_index],
    )


def animations() -> list[Animation]:
    """Return the eight walk animations, then the eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    walks: list[Animation] = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl.render(walk_pose(direction, index)) for index in range(FRAME_COUNT)],
        )
        for direction in owl.DIRECTIONS
    ]
    flights: list[Animation] = [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl.render(fly_pose(direction, index)) for index in range(FRAME_COUNT)],
        )
        for direction in owl.DIRECTIONS
    ]
    return walks + flights
