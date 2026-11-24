"""Wyrd locomotion: walk_<dir> (a grave, wide hop-waddle) and fly_<dir> (slow wingbeats).

Six frames each, looping.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.wyrd.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.14
FLY_INTERVAL: Final = 0.11
FRAME_COUNT: Final = 6
# Fly frames (the downstroke) in which the eyes narrow to slits
SLIT_FRAMES: Final = frozenset({3, 4})

# Walk: a clear two-pixel hop on each step (so it reads from behind too), head lagging the body,
# tail swinging, gold threads whipping.
LEFT_FOOT_STEP: Final = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT: Final = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT: Final = (0, 2, 2, 0, 0, 0)
WALK_BODY_OFFSET_Y: Final = (0, -2, -1, 0, -2, -1)
WALK_BODY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
WALK_HEAD_OFFSET_X: Final = (0, 1, 1, 0, -1, -1)
WALK_SHADOW: Final = (1.0, 0.8, 0.9, 1.0, 0.8, 0.9)

# Fly: a broad slow stroke from high up through level to a deep downstroke; the body rises on
# the downstroke and the tail and threads stream back.
WING_ANGLE: Final = (44.0, 30.0, 8.0, -26.0, -44.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TAIL_LIFT: Final = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)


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
        breath=0.2,
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        thread_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_sway=2.0,
        gem=0.7,
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the fly pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=8.5,
        wing_chord=8.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        eye_left='slit' if frame_index in SLIT_FRAMES else 'open',
        eye_right='slit' if frame_index in SLIT_FRAMES else 'open',
        thread_phase=frame_index / 6.0,
        thread=1.3,
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        glow=0.5,
        gem=0.8,
    )


def animations() -> list[Animation]:
    """Return the walk and fly animations, each in the eight directions.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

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
