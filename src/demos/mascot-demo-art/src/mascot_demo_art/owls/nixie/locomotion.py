"""Nixie locomotion: walk_<dir> (hop-waddle) and fly_<dir> (wingbeats), 6 frames each, looping."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.nixie.owl import DIRECTIONS, YAW, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.12
FLY_INTERVAL: Final = 0.1
FRAME_COUNT: Final = 6

# Walk: feet swap places over the cycle (a foot is lifted while it swings forward), the body
# bobs one pixel on each passing step and rocks side to side like a waddle.
LEFT_FOOT_STEP: Final = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT: Final = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT: Final = (0, 2, 2, 0, 0, 0)
WALK_BODY_OFFSET_Y: Final = (0, -1, 0, 0, -1, 0)
WALK_BODY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
WALK_HEAD_OFFSET_X: Final = (0, 1, 1, 0, -1, -1)  # the head counter-sways against the body
WALK_BREATH: Final = (0.2, 0.0, 0.2, 0.2, 0.0, 0.2)

# Fly: wings go from up, through level, to a full downstroke and back; the body rises on the
# downstroke. The head clears the frame top by only 1-2 px, so the lift is small and the
# shrunken shadow does the rest of the work of reading as height.
WING_ANGLE: Final = (55.0, 35.0, 10.0, -25.0, -40.0, 0.0)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -1, -2, -2, -1)
FLY_SHADOW: Final = (0.55, 0.5, 0.45, 0.35, 0.35, 0.45)
FLY_GLOW: Final = (0.6, 0.6, 0.7, 0.85, 0.85, 0.7)
FLY_TUFT_LIFT: Final = (0.0, 0.0, 0.0, -1.0, -1.0, 0.0)  # tufts stream back on the downstroke


def wing_span_for(direction: str) -> float:
    """Spread wings clip in the front and back views: shorter there, longer in side views.

    Returns:
        The wing span in pixels.

    """
    sideways = abs(math.sin(math.radians(YAW[direction])))
    return 10.0 + 2.0 * sideways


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
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        glow=0.5,
        gem=0.7,
    )


def fly_pose(direction: str, frame_index: int) -> Pose:
    """Return the fly pose for one frame in one direction.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=wing_span_for(direction),
        wing_chord=6.0,
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        glow=FLY_GLOW[frame_index],
        gem=0.8,
        tuft_lift=FLY_TUFT_LIFT[frame_index],
    )


def animations() -> list[Animation]:
    """Return the eight walk and eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    walks: list[Animation] = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    flights: list[Animation] = [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction, fly_pose(direction, index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    return walks + flights
