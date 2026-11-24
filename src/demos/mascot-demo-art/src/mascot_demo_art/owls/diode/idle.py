"""Diode idle animations: idle_<dir>, 6 frames, looping.

Diode stands bolt upright and stubborn: a slow breath, a crest that twitches once, one blink
where the face shows, and the silver band pulsing a faint cyan like a standby LED.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.diode.parts import Pose, render

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.25
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
CREST: Final = (0.0, 0.0, 0.8, 0.0, 0.0, -0.6)
TAIL: Final = (0.0, 0.0, 0.0, 1.0, 1.0, 0.0)
GLOW: Final = (0.0, 0.0, 0.0, 0.6, 0.6, 0.0)
# The frame where the head dips
HEAD_DIP_FRAME: Final = 3


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        breath=BREATH[frame_index],
        lid=LID[frame_index],
        crest_lift=CREST[frame_index],
        tail_sway=TAIL[frame_index],
        band_glow=GLOW[frame_index],
        head_offset_y=-1 if frame_index == HEAD_DIP_FRAME else 0,
    )


def animations() -> list[Animation]:
    """Return the eight idle animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction.

    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [render(direction, idle_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
