"""Diode locomotion: walk_<dir> (a stiff forward march on long legs) and fly_<dir> (wingbeats).

Six frames each.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.diode.parts import Pose, render

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 6
WALK_INTERVAL: Final = 0.11
FLY_INTERVAL: Final = 0.09

LEFT_FOOT_STEP: Final = (3.2, 1.6, -1.6, -3.2, -1.6, 1.6)
LEFT_LIFT: Final = (0, 0, 0, 0, 2, 2)
RIGHT_LIFT: Final = (0, 2, 2, 0, 0, 0)
WALK_BODY_OFFSET_Y: Final = (0, -1, 0, 0, -1, 0)
WALK_BODY_OFFSET_X: Final = (0, 1, 0, 0, -1, 0)
WALK_TAIL: Final = (-1.5, 0.0, 1.5, 1.5, 0.0, -1.5)
WALK_CREST: Final = (0.0, 0.6, 0.0, 0.0, 0.6, 0.0)

WING_ANGLE: Final = (64.0, 40.0, 8.0, -30.0, -48.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -1, -2, -1, -1)
FLY_SHADOW: Final = (0.65, 0.6, 0.5, 0.4, 0.45, 0.55)
FLY_TAIL_LIFT: Final = (0, 0, 1, 2, 1, 0)
FLY_WING_SPAN: Final = 7.6
FLY_LEG_TUCK: Final = 2
FLY_CREST_LIFT: Final = -1.2
FLY_BAND_GLOW: Final = 0.7


def walk_pose(frame_index: int) -> Pose:
    """Return the walking pose for one frame: a stiff step, the body bobbing on each plant.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_x=WALK_BODY_OFFSET_X[frame_index],
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        foot_step=LEFT_FOOT_STEP[frame_index],
        left_lift=LEFT_LIFT[frame_index],
        right_lift=RIGHT_LIFT[frame_index],
        tail_sway=WALK_TAIL[frame_index],
        tail_lift=1 if WALK_BODY_OFFSET_Y[frame_index] else 0,
        crest_lift=WALK_CREST[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the flying pose for one frame: wings spread, legs tucked, band glowing.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=FLY_WING_SPAN,
        wing_sweep=WING_SWEEP[frame_index],
        leg_tuck=FLY_LEG_TUCK,
        shadow=FLY_SHADOW[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tail_spread=1.0,
        crest_lift=FLY_CREST_LIFT,
        band_glow=FLY_BAND_GLOW,
    )


def animations() -> list[Animation]:
    """Return the eight walk animations, then the eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    result: list[Animation] = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [render(direction, walk_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [render(direction, fly_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    return result
