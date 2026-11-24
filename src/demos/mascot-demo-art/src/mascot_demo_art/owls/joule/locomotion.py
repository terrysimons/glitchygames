"""Joule locomotion: walk_<dir> (a dainty hop-step) and fly_<dir> (elegant wingbeats), 6 frames.

Walk: two hops per loop, one per foot. The body rises and falls, leans into the step, the tail
bobs against the body and the crown crystals swing, so the back views (ne, n, nw) move clearly.
Fly: a wing angle from high up through level to a deep downstroke; the underside shows white on
the upstroke and the tawny back on the downstroke, so the beat reads in every direction.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.joule.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.11
FLY_INTERVAL: Final = 0.1
FRAME_COUNT: Final = 6

# Two hops, six frames: contact, rise, peak, contact (other foot), rise, peak.
WALK_BODY_OFFSET_Y: Final = (1, -1, -3, 1, -1, -3)
WALK_LEAN: Final = (0, 1, 1, 0, -1, -1)  # sideways sway in screen x, mirrored for the second hop
LEFT_FOOT_STEP: Final = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT: Final = (0, 0, 0, 0, 2, 3)
RIGHT_FOOT_LIFT: Final = (0, 2, 3, 0, 0, 0)
WALK_TAIL_LIFT: Final = (14.0, 2.0, -16.0, 14.0, 2.0, -16.0)
WALK_TAIL_SWAY: Final = (0.0, 1.5, 2.0, 0.0, -1.5, -2.0)
WALK_SHARD_SWAY: Final = (0.0, 1.0, 1.6, 0.0, -1.0, -1.6)
WALK_SHADOW: Final = (1.0, 0.8, 0.55, 1.0, 0.8, 0.55)

WING_ANGLE: Final = (62.0, 40.0, 8.0, -28.0, -48.0, -12.0)
WING_SWEEP: Final = (0.5, 0.5, 1.5, 2.5, 2.0, 1.0)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -2, -2, -2, -1)
FLY_SHADOW: Final = (0.5, 0.45, 0.4, 0.3, 0.35, 0.45)
FLY_TAIL_LIFT: Final = (-8.0, -4.0, 4.0, 14.0, 8.0, 0.0)
FLY_SHARD_LIFT: Final = (-1.0, -1.0, -1.0, -2.0, -1.0, -1.0)
FLY_TAIL_FAN: Final = (1.2, 1.2, 1.3, 1.4, 1.3, 1.2)
# The middle crystal glows on the downstroke frames
GLOWING_FLY_FRAMES: Final = frozenset({2, 3})


def walk_pose(frame_index: int) -> Pose:
    """Return the walk pose for one frame.

    Returns:
        The pose.

    """
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_offset_x=WALK_LEAN[frame_index],
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        head_offset_y=1 if WALK_BODY_OFFSET_Y[frame_index] < 0 else 0,
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        shadow_offset_x=WALK_LEAN[frame_index],
        tail_lift=WALK_TAIL_LIFT[frame_index],
        tail_sway=WALK_TAIL_SWAY[frame_index],
        shard_sway=WALK_SHARD_SWAY[frame_index],
        gem_glow=0.3,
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
        wing_span=9.0,
        wing_chord=7.5,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tail_fan=FLY_TAIL_FAN[frame_index],
        shard_lift=FLY_SHARD_LIFT[frame_index],
        shard_sway=-0.8,
        shard_glow=(0.0, 0.4 if frame_index in GLOWING_FLY_FRAMES else 0.0, 0.0),
        gem_glow=0.6,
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
