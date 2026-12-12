"""Ogham locomotion: walk_<dir> (stone hop-waddle) and fly_<dir> (wingbeats), 6 frames, looping."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.ogham.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.14
FLY_INTERVAL: Final = 0.09

# Walk: a stone's hop-waddle. Two hops per loop, rocking side to side, both feet leaving the
# ground at the top of each hop so the hop reads from behind too.
HOP_OFFSET_Y: Final = (0, -2, -1, 0, -2, -1)
HOP_FEET: Final = (0, 2, 1, 0, 2, 1)
WALK_BODY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
WALK_HEAD_OFFSET_X: Final = (0, 1, 1, 0, -1, -1)
WALK_BREATH: Final = (1.0, 0.0, 0.2, 1.0, 0.0, 0.2)
LEFT_FOOT_STEP: Final = (2.0, 1.0, 0.0, -2.0, -1.0, 0.0)
TAIL_LIFT: Final = (0.0, 1.0, 0.5, 0.0, 1.0, 0.5)

# Fly: a wide stroke from high up through level to a deep downstroke. The wing tip trails the
# stroke (sweep), the body rises on the downstroke and the tail and tufts stream back.
WING_ANGLE: Final = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -2, -2, -2, -1)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_CREST: Final = (-1.0, -1.0, -1.5, -2.0, -2.0, -1.0)
FLY_TAIL_LIFT: Final = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)


def walk_pose(frame_index: int) -> Pose:
    """Return the pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_x=WALK_BODY_OFFSET_X[frame_index],
        body_offset_y=HOP_OFFSET_Y[frame_index],
        head_offset_x=WALK_HEAD_OFFSET_X[frame_index],
        breath=WALK_BREATH[frame_index],
        left_foot_step=LEFT_FOOT_STEP[frame_index],
        right_foot_step=-LEFT_FOOT_STEP[frame_index],
        left_foot_lift=HOP_FEET[frame_index],
        right_foot_lift=HOP_FEET[frame_index],
        shadow=1.0 - 0.15 * HOP_FEET[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        tail_lift=TAIL_LIFT[frame_index],
        tuft_lift=(0.0, 1.0, 0.5, 0.0, 1.0, 0.5)[frame_index],
        gem=0.7,
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        head_offset_y=-FLY_BODY_OFFSET_Y[
            frame_index
        ],  # the neck pulls in: the head stays level while the body lifts
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=9.0,
        wing_chord=8.5,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tuft_lift=FLY_CREST[frame_index],
        glow=0.0,
        gem=0.8,
    )


def animations() -> list[Animation]:
    """Return the animations of this module.

    Returns:
        ``(namespace, frame interval, frames)`` for each animation.

    """
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction, fly_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    return result
