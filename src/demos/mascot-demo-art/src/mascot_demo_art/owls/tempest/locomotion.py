"""Tempest locomotion: walk_<dir> (a bouncy hop-waddle) and fly_<dir> (wingbeats), 6 frames each."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.tempest.parts import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.1
FLY_INTERVAL: Final = 0.1
FRAME_COUNT: Final = 6

# Walk: two hops per loop. Contact (squashed, low), rising, apex (high, small shadow); the whole
# cloud rolls side to side, the tail bolt and crest puffs whip against the hop so the back views
# read as walking and not as idle.
WALK_BODY_OFFSET_Y: Final = (0.0, -1.0, -2.0, 0.0, -1.0, -2.0)
WALK_BODY_OFFSET_X: Final = (-1.0, -1.0, 0.0, 1.0, 1.0, 0.0)
WALK_PUFF: Final = (-0.6, 0.2, 0.9, -0.6, 0.2, 0.9)
WALK_SHADOW: Final = (1.0, 0.85, 0.65, 1.0, 0.85, 0.65)
WALK_FOOT_LEFT: Final = (2.0, 0.0, -2.0, -2.0, 0.0, 2.0)
WALK_LIFT_LEFT: Final = (0.0, 0.0, 0.0, 1.5, 2.5, 1.5)
WALK_LIFT_RIGHT: Final = (1.5, 2.5, 1.5, 0.0, 0.0, 0.0)
WALK_TAIL: Final = (1.6, -0.4, -1.8, -1.6, 0.4, 1.8)
WALK_TAIL_LIFT: Final = (0.0, 1.0, 1.5, 0.0, 1.0, 1.5)
WALK_CREST: Final = (0.8, -0.2, -1.0, -0.8, 0.2, 1.0)
WALK_WING: Final = (-82.0, -76.0, -66.0, -82.0, -76.0, -66.0)

# Fly: a big stroke from high up down past level; the body rises on the downstroke and the bolt
# tail trails below.
FLY_ANGLE: Final = (66.0, 42.0, 10.0, -28.0, -48.0, -12.0)
FLY_BODY_OFFSET_Y: Final = (-1.0, -2.0, -3.0, -4.0, -3.0, -2.0)
FLY_SHADOW: Final = (0.8, 0.7, 0.6, 0.5, 0.55, 0.65)
FLY_TAIL_LIFT: Final = (-0.5, 0.0, 0.8, 1.6, 1.0, 0.3)
FLY_CREST_LIFT: Final = (-0.6, -0.6, 0.0, 0.6, 0.6, 0.0)


def walk_pose(frame_index: int) -> Pose:
    """Return the walk pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_x=WALK_BODY_OFFSET_X[frame_index],
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        puff=WALK_PUFF[frame_index],
        foot_left=WALK_FOOT_LEFT[frame_index],
        foot_right=-WALK_FOOT_LEFT[frame_index],
        foot_lift_left=WALK_LIFT_LEFT[frame_index],
        foot_lift_right=WALK_LIFT_RIGHT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        tail_swing=WALK_TAIL[frame_index],
        tail_lift=WALK_TAIL_LIFT[frame_index],
        crest_sway=WALK_CREST[frame_index],
        crest_lift=0.6 * WALK_PUFF[frame_index],
        wing_angle_left=WALK_WING[frame_index],
        wing_angle_right=WALK_WING[frame_index],
        bolt_phase=frame_index,
        bolt_count=2,
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the flying pose for one frame.

    Returns:
        The pose.

    """
    angle = FLY_ANGLE[frame_index]
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        wing_mode='spread',
        wing_angle_left=angle,
        wing_angle_right=angle,
        wing_length=9.2,
        wing_chord=6.4,
        wing_shoulder=6.8,
        model_scale=0.74,
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tail_swing=0.5,
        crest_lift=FLY_CREST_LIFT[frame_index],
        bolt_phase=frame_index,
        bolt_count=3,
    )


def animations() -> list[Animation]:
    """Return the walk and fly animations, each for the eight directions.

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
