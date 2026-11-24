"""Nyx locomotion: walk_<dir> (a soft hop-waddle) and fly_<dir> (slow deep wingbeats).

Both are 6 frames each, looping.

Back views get a clear hop: the whole owl rises two pixels with its feet off the ground, the
shadow shrinks, and the tail fan swings side to side so walking away never reads as idle.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.nyx.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 6

WALK_INTERVAL: Final = 0.12
FLY_INTERVAL: Final = 0.11

LEFT_FOOT_STEP: Final = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT: Final = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT: Final = (0, 2, 2, 0, 0, 0)
WALK_BODY_OFFSET_Y: Final = (0, -2, -1, 0, -2, -1)
WALK_BODY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
WALK_HEAD_OFFSET_X: Final = (0, 1, 1, 0, -1, -1)
WALK_HEAD_OFFSET_Y: Final = (0, 0, 1, 0, 0, 1)
WALK_SHADOW: Final = (1.0, 0.75, 0.9, 1.0, 0.75, 0.9)
WALK_TAIL_SWAY: Final = (0.0, 2.0, 1.0, 0.0, -2.0, -1.0)
WALK_EARS: Final = (0.0, 0.8, 0.0, 0.0, 0.8, 0.0)

# Fly: a wide stroke from high up through level to a deep downstroke.
WING_ANGLE: Final = (52.0, 32.0, 6.0, -30.0, -48.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -1, -2, -1, -1)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_EARS: Final = (-1.0, -1.0, -1.5, -2.0, -2.0, -1.0)
FLY_TAIL_LIFT: Final = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_TAIL_SWAY: Final = (0.0, 0.8, 0.0, -0.8, 0.0, 0.8)


def walk_pose(frame_index: int) -> Pose:
    """Return the pose of one walk frame: a soft hop-waddle.

    Returns:
        The pose.

    """
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_offset_x=WALK_BODY_OFFSET_X[frame_index],
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        head_offset_x=WALK_HEAD_OFFSET_X[frame_index],
        head_offset_y=WALK_HEAD_OFFSET_Y[frame_index],
        breath=0.2,
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        tail_sway=WALK_TAIL_SWAY[frame_index],
        tuft_lift=WALK_EARS[frame_index],
        star_phase=frame_index,
        glow=0.5,
        gem=0.7,
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the pose of one fly frame: a wide stroke from high up to a deep downstroke.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=8.4,
        wing_chord=11.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tail_sway=FLY_TAIL_SWAY[frame_index],
        tuft_lift=FLY_EARS[frame_index],
        star_phase=frame_index,
        glow=0.7,
        gem=0.8,
    )


def animations() -> list[Animation]:
    """Return the walk and fly animations for each direction.

    Returns:
        The animations.

    """
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction, fly_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    return result
