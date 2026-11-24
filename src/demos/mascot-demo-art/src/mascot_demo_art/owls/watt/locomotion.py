"""Watt locomotion: walk_<dir> (a stocky hop-waddle) and fly_<dir> (wingbeats), 6 frames each."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.watt.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.12
FLY_INTERVAL: Final = 0.1
FRAME_COUNT: Final = 6

# Walk: a plump little hop on every step. The body rises 2 px with both feet off the ground, the
# tail swings the other way, and the head bobs against the body, so it differs from idle even from
# behind.
LEFT_FOOT_STEP: Final = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT: Final = (0, 1, 2, 0, 0, 0)
RIGHT_FOOT_LIFT: Final = (0, 0, 0, 0, 1, 2)
WALK_BODY_OFFSET_Y: Final = (0, -1, -2, 0, -1, -2)
WALK_BODY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
WALK_HEAD_OFFSET_X: Final = (0, 1, 1, 0, -1, -1)
WALK_HEAD_OFFSET_Y: Final = (0, 0, 1, 0, 0, 1)
WALK_BREATH: Final = (0.6, 0.0, 0.0, 0.6, 0.0, 0.0)
WALK_TAIL_SWAY: Final = (2.0, 1.0, -1.0, -2.0, -1.0, 1.0)
WALK_SHADOW: Final = (1.0, 0.85, 0.7, 1.0, 0.85, 0.7)

# Fly: a wide stroke from high up through level to a deep downstroke; the body rises on the
# downstroke and the tail trails.
WING_ANGLE: Final = (46.0, 28.0, 6.0, -28.0, -46.0, -14.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TAIL_LIFT: Final = (1.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_TAIL_SWAY: Final = (0.0, 1.0, 0.0, -1.0, 0.0, 1.0)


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
        head_offset_y=WALK_HEAD_OFFSET_Y[frame_index],
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        eye_left='open',
        eye_right='open',
        tail_sway=WALK_TAIL_SWAY[frame_index],
        gem=0.5 + 0.2 * (frame_index % 2),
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
        wing_span=8.6,
        wing_chord=8.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        eye_left='wide',
        eye_right='wide',
        brow_raise=1,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tail_sway=FLY_TAIL_SWAY[frame_index],
        gem=0.75,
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
