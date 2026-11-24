"""Watt idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Watt never quite understands what is going on: slow breathing, a puzzled glance left and right,
a blink, and a bulb whose filament wavers between dim and warm. From behind the tail twitches and
the head bobs, so the back views are not a still blob.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.watt.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.18
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.0, 0.6, 1.0)
EYES: Final = ('open', 'open', 'look_left', 'look_left', 'open', 'look_right')
HEAD_OFFSET_X: Final = (0, 0, -1, -1, 0, 1)
GEM: Final = (0.4, 0.45, 0.55, 0.4, 0.3, 0.4)
TAIL_SWAY: Final = (0.0, 0.0, 1.0, 2.0, 1.0, 0.0)
BROW: Final = (0, 0, 1, 1, 0, 0)


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        head_offset_x=HEAD_OFFSET_X[frame_index],
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        eye_left=EYES[frame_index],
        eye_right=EYES[frame_index],
        brow_raise=BROW[frame_index],
        tail_sway=TAIL_SWAY[frame_index],
        gem=GEM[frame_index],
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
