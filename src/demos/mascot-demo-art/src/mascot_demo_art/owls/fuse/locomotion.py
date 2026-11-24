"""Fuse locomotion: walk_<dir> (a stubby hop-waddle) and fly_<dir> (wingbeats), 6 frames each.

Walk is two hops per loop with a sideways rock of the whole tube, the tail wagging and the ear
tufts bouncing, so the back views (ne, n, nw) differ clearly from idle. Fly is one deep wingbeat
per loop with the wire running hotter (the effort) and a warm halo.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.fuse.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.1
FLY_INTERVAL: Final = 0.09
FRAME_COUNT: Final = 6
# The first hop (left foot) is the first half of the loop
SECOND_HOP_FROM: Final = 3

# Walk: hop on frames 1 and 4 (body up 1 px, both feet lifted), land on 2 and 5, rock side to side.
WALK_BODY_OFFSET_Y: Final = (0, -1, 0, 0, -1, 0)
WALK_BODY_OFFSET_X: Final = (-1, -1, 0, 1, 1, 0)
WALK_HEAD_OFFSET_X: Final = (1, 1, 0, -1, -1, 0)
WALK_FOOT_LIFT: Final = (0, 2, 1, 0, 2, 1)
LEFT_FOOT_STEP: Final = (2.0, 0.0, -1.0, -2.0, 0.0, 1.0)
WALK_TUFT: Final = (0.0, 1.0, 0.0, 0.0, 1.0, 0.0)
WALK_HEAT: Final = (0.34, 0.4, 0.34, 0.34, 0.4, 0.34)
WALK_SHADOW: Final = (1.0, 0.7, 0.85, 1.0, 0.7, 0.85)

# Fly: a wide stroke from high up through level to a deep downstroke. The wing tip trails the
# stroke (sweep), the body rises on the downstroke and the tail and tufts stream back.
WING_ANGLE: Final = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (0, 0, -1, -1, -1, 0)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TUFT: Final = (-1.0, -1.0, -1.5, -2.0, -2.0, -1.0)
FLY_TAIL_LIFT: Final = (0.0, 0.0, 1.0, 2.0, 1.0, 0.0)
FLY_HEAT: Final = (0.5, 0.56, 0.62, 0.7, 0.64, 0.56)


def walk_pose(frame_index: int) -> Pose:
    """Return the walk pose for one frame.

    Returns:
        The pose.

    """
    left_step = LEFT_FOOT_STEP[frame_index]
    lift = WALK_FOOT_LIFT[frame_index]
    return Pose(
        body_offset_x=WALK_BODY_OFFSET_X[frame_index],
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        head_offset_x=WALK_HEAD_OFFSET_X[frame_index],
        breath=0.2,
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=lift if frame_index < SECOND_HOP_FROM else 0,
        right_foot_lift=lift if frame_index >= SECOND_HOP_FROM else 0,
        shadow=WALK_SHADOW[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        wire_phase=frame_index / 3.0,
        tail_phase=frame_index / 3.0,
        tuft_lift=WALK_TUFT[frame_index],
        heat=WALK_HEAT[frame_index],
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
        wing_span=8.2,
        wing_chord=8.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        wire_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tuft_lift=FLY_TUFT[frame_index],
        heat=FLY_HEAT[frame_index],
        glow=0.5,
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
