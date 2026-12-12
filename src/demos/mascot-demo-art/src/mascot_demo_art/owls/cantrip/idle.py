"""Cantrip idle: a breath, the hat slipping over the eyes and pushed back, a blink, a tail wag."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.cantrip.parts import Pose
from mascot_demo_art.owls.cantrip.renderer import make_frame

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 6
INTERVAL: Final = 0.3
SQUASH: Final = (1.0, 1.015, 1.03, 1.015, 1.0, 0.985)
HAT_LIFT: Final = (0.0, 0.0, -0.4, -1.3, -0.5, 0.2)
TIP_SWING: Final = (0.0, 0.8, 1.6, 0.8, 0.0, -1.0)
WING: Final = (-78, -77, -75, -77, -79, -80)
LOOK: Final = (0, 0, 1, 1, 0, -1)
STARS: Final = (1, 1, 2, 1, 0, 1)
TAIL: Final = (0, 7, 0, -7, 0, 7)
BLINK_FRAME: Final = 4


def idle_pose(*, direction: str, frame_index: int) -> Pose:
    """Return the idle pose for one frame in one direction.

    Returns:
        The pose.

    """
    return Pose(
        direction=direction,
        squash=SQUASH[frame_index],
        hat_lift=HAT_LIFT[frame_index],
        tip_swing=TIP_SWING[frame_index],
        wing_angle=WING[frame_index],
        look_offset_x=LOOK[frame_index],
        stars=STARS[frame_index],
        tail_yaw=TAIL[frame_index],
        openness=0.0 if frame_index == BLINK_FRAME else 1.0,
    )


def idle_animations() -> list[Animation]:
    """Return the eight idle animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction.

    """
    return [
        (
            f'idle_{direction}',
            INTERVAL,
            [
                make_frame(idle_pose(direction=direction, frame_index=frame_index))
                for frame_index in range(FRAME_COUNT)
            ],
        )
        for direction in DIRECTIONS
    ]
