"""Farad locomotion: walk_<dir> (a waddling hop) and fly_<dir> (foil wingbeats), 6 frames each.

Walk is two hops per loop, alternating sides: land (can squashed, tilted), rise, apex (the
whole can clears the ground, shadow shrinks). The hop is big enough to read from behind.
Fly lifts the can, tucks the feet, streams the brass leads and flares the vent tabs.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.farad.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.11
FLY_INTERVAL: Final = 0.09
FRAME_COUNT: Final = 6

WALK_BODY_OFFSET_Y: Final = (1, -1, -3, 1, -1, -3)
WALK_SQUASH: Final = (2.0, 0.0, -0.8, 2.0, 0.0, -0.8)
WALK_LEAN: Final = (-1.0, -1.5, -1.0, 1.0, 1.5, 1.0)
WALK_TUFT: Final = (0.0, 1.0, 2.0, 0.0, 1.0, 2.0)
WALK_SHADOW: Final = (1.0, 0.85, 0.7, 1.0, 0.85, 0.7)
LEFT_STEP: Final = (2.0, 1.0, 0.0, -2.0, -1.0, 0.0)
LEFT_LIFT: Final = (0, 0, 0, 0, 2, 3)
RIGHT_LIFT: Final = (0, 2, 3, 0, 0, 0)

WING_ANGLE: Final = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-2, -2, -3, -4, -3, -2)
FLY_SHADOW: Final = (0.65, 0.6, 0.5, 0.4, 0.45, 0.55)
FLY_TUFT: Final = (-1.0, 0.0, 1.0, 3.0, 2.0, 0.0)
FLY_TAIL_LIFT: Final = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_SQUASH: Final = (-0.5, 0.0, 0.3, 0.8, 0.3, 0.0)


def walk_pose(frame_index: int) -> Pose:
    """Return the walk pose for one frame.

    Returns:
        The pose.

    """
    step = LEFT_STEP[frame_index]
    return Pose(
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        squash=WALK_SQUASH[frame_index],
        lean=WALK_LEAN[frame_index],
        left_foot_step=step,
        right_foot_step=-step,
        left_foot_lift=LEFT_LIFT[frame_index],
        right_foot_lift=RIGHT_LIFT[frame_index],
        tuft_lift=WALK_TUFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        tail_phase=frame_index / 3.0,
        charge=0.5 + 0.1 * (frame_index % 3),
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the fly pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        squash=FLY_SQUASH[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=6.6,
        wing_chord=8.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tuft_lift=FLY_TUFT[frame_index],
        charge=0.8,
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
            [owl_rows(direction, fly_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    return walks + flights
