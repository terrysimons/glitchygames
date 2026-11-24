"""Cinder locomotion: walk_<dir> (quick hop-scurry) and fly_<dir> (wingbeats), 6 frames each."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.cinder.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.1
FLY_INTERVAL: Final = 0.09
FRAME_COUNT: Final = 6

# Walk: quick little steps, a bigger bob than a calm owl, tail rippling, waveforms scrolling.
LEFT_FOOT_STEP: Final = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT: Final = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT: Final = (0, 2, 2, 0, 0, 0)
# a clear hop on each step, so walk never reads as idle from behind
WALK_BODY_OFFSET_Y: Final = (0, -2, 0, 0, -2, 0)
WALK_BODY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
WALK_HEAD_OFFSET_X: Final = (0, 1, 1, 0, -1, -1)
WALK_BREATH: Final = (0.2, 0.0, 0.2, 0.2, 0.0, 0.2)
WALK_SHADOW: Final = (1.0, 0.7, 1.0, 1.0, 0.7, 1.0)
WALK_TAIL_LIFT: Final = (0.0, 2.0, 0.0, 0.0, 2.0, 0.0)
WALK_CREST: Final = (0.0, 1.5, 0.0, 0.0, 1.5, 0.0)

# Fly: a wide stroke from high up through level to a deep downstroke. The wing tip trails the
# stroke (sweep), the body rises on the downstroke and the tail and crest stream back.
WING_ANGLE: Final = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_CREST: Final = (-1.0, -1.0, -1.5, -2.0, -2.0, -1.0)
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
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        shadow=WALK_SHADOW[frame_index],
        tail_lift=WALK_TAIL_LIFT[frame_index],
        eye_left='sine_fast',
        eye_right='sine_fast',
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=WALK_CREST[frame_index],
        glow=0.5,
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
        wing_span=9.5,
        wing_chord=8.5,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        eye_left='sine_fast',
        eye_right='sine_fast',
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tuft_lift=FLY_CREST[frame_index],
        glow=0.7,
        gem=0.8,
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
