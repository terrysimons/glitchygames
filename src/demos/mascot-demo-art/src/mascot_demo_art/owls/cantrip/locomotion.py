"""Cantrip walk (a bouncy hop-waddle) and flight (hat streaming, wings beating, feet tucked)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.cantrip.parts import Pose
from mascot_demo_art.owls.cantrip.renderer import make_frame

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 6
WALK_INTERVAL: Final = 0.12
FLY_INTERVAL: Final = 0.1
# The first three frames of a hop have the left foot planted, the last three the right
LEFT_PLANTED_FRAMES: Final = 3
# A hop this high (pixels) droops the hat tip and lifts the tail further
HIGH_HOP: Final = 1.5
HOP_RISE: Final = (0.0, 1.8, 0.9, 0.0, 1.8, 0.9)
HOP_SQUASH: Final = (0.92, 1.06, 1.0, 0.92, 1.06, 1.0)
HOP_ROLL: Final = (-7, -3, 4, 7, 3, -4)  # the hat leans with the waddle
HOP_TAIL: Final = (-16, -6, 10, 16, 6, -10)
HOP_WING: Final = (-82, -52, -64, -82, -52, -64)
HOP_STARS: Final = (1, 2, 1, 1, 2, 1)
# Wing angle above horizontal: up-stroke high, down-stroke low
FLAP_ANGLE: Final = (58, 30, -6, -42, -12, 30)
FLAP_BODY: Final = (-0.6, -0.1, 0.8, 0.5, -0.2, -0.5)
FLY_TIP: Final = (1.5, 0.5, -1.5, -2.5, -0.5, 1.0)
FLY_STARS: Final = (1, 2, 1, 1, 2, 1)


def walk_pose(*, direction: str, frame_index: int) -> Pose:
    """Return the walk pose for one frame in one direction.

    Returns:
        The pose.

    """
    left_planted = frame_index < LEFT_PLANTED_FRAMES
    hop_rise = HOP_RISE[frame_index]
    return Pose(
        direction=direction,
        body_offset_y=hop_rise,
        squash=HOP_SQUASH[frame_index],
        hat_roll=HOP_ROLL[frame_index],
        tip_swing=-HOP_ROLL[frame_index] * 0.4,
        tip_droop=0.45 + (0.2 if hop_rise > HIGH_HOP else 0.0),
        hat_height=9.0 - 1.4 * hop_rise,
        wing_angle=HOP_WING[frame_index],
        wing_sweep=8.0,
        tail_yaw=HOP_TAIL[frame_index],
        tail_lift=24 + (10 if hop_rise > HIGH_HOP else 0),
        left_foot_forward=0.9 if left_planted else -0.8,
        right_foot_forward=-0.8 if left_planted else 0.9,
        right_foot_lift=0.0 if left_planted else 0.4,
        left_foot_lift=0.4 if left_planted else 0.0,
        shadow=1.0 - 0.14 * hop_rise,
        stars=HOP_STARS[frame_index],
    )


def fly_pose(*, direction: str, frame_index: int) -> Pose:
    """Return the flight pose for one frame in one direction.

    Returns:
        The pose.

    """
    flap = FLAP_ANGLE[frame_index]
    return Pose(
        direction=direction,
        body_offset_y=2.4 + FLAP_BODY[frame_index],
        squash=1.0,
        hat_pitch=-6.0,
        tip_droop=0.8,
        tip_back=7.0,
        tip_swing=FLY_TIP[frame_index],
        wing_angle=flap,
        wing_length=4.1,
        wing_thickness=1.5,
        wing_chord=4.0,
        wing_sweep=20.0,
        wing_roll=-flap * 0.3,
        feet='tuck',
        tail_lift=14 + flap * 0.25,
        tail_yaw=math.sin(frame_index) * 5,
        shadow=0.7 - 0.08 * FLAP_BODY[frame_index],
        stars=FLY_STARS[frame_index],
        hat_height=7.0,
    )


def animations() -> list[Animation]:
    """Return the eight walk animations, then the eight flight animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    walks: list[Animation] = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [
                make_frame(walk_pose(direction=direction, frame_index=frame_index))
                for frame_index in range(FRAME_COUNT)
            ],
        )
        for direction in DIRECTIONS
    ]
    flights: list[Animation] = [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [
                make_frame(fly_pose(direction=direction, frame_index=frame_index))
                for frame_index in range(FRAME_COUNT)
            ],
        )
        for direction in DIRECTIONS
    ]
    return walks + flights
