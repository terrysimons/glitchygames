"""Henry idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A prim butler at rest: a slow breath, a dignified blink, one coil tuft that twitches, a tail
that gives a small flick (the only thing that moves from behind besides the tufts), and a
glint that crosses the monocle once per loop.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.henry.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.2
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.0, 1.0, 0.4)
TWITCH_LEFT: Final = (0.0, 0.0, 5.0, 8.0, -3.0, 0.0)
TWITCH_RIGHT: Final = (0.0, 0.0, 0.0, 0.0, 2.0, -3.0)
HEAD_OFFSET_X: Final = (0, 0, 0, 1, 0, 0)
GLINT: Final = (-1.0, -1.0, 0.2, 0.55, 0.9, -1.0)
TAIL_SWING: Final = (0.0, 0.0, 0.0, 1.0, 1.5, 0.5)
TAIL_LIFT: Final = (0.0, 0.0, 0.0, 0.5, 1.0, 0.5)
# A lid this closed is drawn as the closed-eye arc
CLOSED_LID: Final = 0.95


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    lid = LID[frame_index]
    eye = 'arc_down' if lid >= CLOSED_LID else 'open'
    return Pose(
        breath=BREATH[frame_index],
        head_offset_x=HEAD_OFFSET_X[frame_index],
        eye_left=eye,
        eye_right=eye,
        eye_lid=0.0 if eye == 'arc_down' else lid,
        monocle_glint=GLINT[frame_index],
        tuft_angle_left=TWITCH_LEFT[frame_index],
        tuft_angle_right=TWITCH_RIGHT[frame_index],
        tuft_curl_left=0.4 * TWITCH_LEFT[frame_index],
        coil_phase=0.06 * math.sin(2.0 * math.pi * frame_index / 6.0),
        tail_swing=TAIL_SWING[frame_index],
        tail_lift=TAIL_LIFT[frame_index],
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
            [owl_rows(direction, idle_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
