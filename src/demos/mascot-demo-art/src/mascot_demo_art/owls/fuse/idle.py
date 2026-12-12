"""Fuse idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Fuse simmers: the wire shimmers and breathes between a dull orange and a warmer one, the
ear tufts twitch, the owl blinks on the face views and the tail flicks from behind.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.fuse.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.55, 1.0, 0.45)
TUFT: Final = (0.0, 0.0, 0.5, 0.0, -1.0, 0.0)
HEAT: Final = (0.2, 0.26, 0.32, 0.36, 0.3, 0.24)


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        wire_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=TUFT[frame_index],
        heat=HEAT[frame_index],
        glow=0.0,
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
