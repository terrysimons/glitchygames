"""Retort walk and fly animations, 6 frames each, for the eight directions.

Walk is a hop-waddle: the flask squashes on landing, springs up two pixels, sways a pixel to one
side, and the liquid sloshes the other way, so the hop reads from behind as well as from the
front. Fly is a wingbeat: copper feather fans sweep from high up to low down while the body
bobs, feet are tucked, and a small shadow shrinks as the body rises.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.retort.parts import Pose, render

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.1
FLY_INTERVAL: Final = 0.09
FRAME_COUNT: Final = 6

WALK_OFFSET_Y: Final = (0, -1, -2, -2, -1, 0)
WALK_SQUASH: Final = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
WALK_OFFSET_X: Final = (-1, -1, 0, 1, 1, 0)
WALK_FEET: Final = ((0, 0), (1, 0), (2, 1), (0, 2), (0, 1), (0, 0))
WALK_WING: Final = (-1.35, -1.2, -1.1, -1.1, -1.2, -1.45)
WALK_SLOSH: Final = (0.9, 0.6, -0.2, -0.9, -0.6, 0.2)
WALK_TILT: Final = (1, 1, 0, -1, -1, 0)

# The shadow shrinks at or above this height (negative is up)
HOP_APEX: Final = -2
FLY_ANGLE: Final = (0.75, 0.4, -0.1, -0.7, -0.2, 0.4)
FLY_OFFSET_Y: Final = (-1, -1, -2, -2, -2, -1)


def walk_pose(frame_index: int) -> Pose:
    """Return the walk pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_x=WALK_OFFSET_X[frame_index],
        body_offset_y=WALK_OFFSET_Y[frame_index],
        squash=WALK_SQUASH[frame_index],
        tilt=WALK_TILT[frame_index],
        feet=WALK_FEET[frame_index],
        wing_angle=WALK_WING[frame_index],
        slosh=WALK_SLOSH[frame_index],
        shadow=1 if WALK_OFFSET_Y[frame_index] <= HOP_APEX else 2,
        lid=0.3,
        brow_right=1,
        spout_lift=(0, -1, -1, 0, 1, 1)[frame_index],
        tail_phase=frame_index / FRAME_COUNT,
        bubble_phase=frame_index / FRAME_COUNT,
        bubble_speed=2,
        cyan_bubble_phase=frame_index / FRAME_COUNT,
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the fly pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_OFFSET_Y[frame_index],
        wing_angle=FLY_ANGLE[frame_index],
        wing_length=7.4,
        tuck_feet=True,
        shadow=1 if FLY_OFFSET_Y[frame_index] <= HOP_APEX else 2,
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


def animations() -> list[Animation]:
    """Return the sixteen walk and fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction, walks first.

    """
    walks = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [render(direction, walk_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    flights = [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [render(direction, fly_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    return walks + flights
