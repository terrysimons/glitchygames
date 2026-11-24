"""Farad idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A patient can: it breathes, blinks on the face views, a vent tab twitches, the chest bar slowly
charges and eases back, and the brass leads sway a little.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.farad.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.2
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.5, 1.0, 0.0)
CHARGE: Final = (0.5, 0.55, 0.7, 0.8, 0.7, 0.55)
LEAN: Final = (0.0, 0.0, 0.5, 0.5, 0.0, -0.5)
TUFT: Final = (0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
GLANCE: Final = (0.0, -0.7, -0.7, 0.0, 0.7, 0.7)


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        look_x=GLANCE[frame_index],
        lean=LEAN[frame_index],
        tuft_lift=TUFT[frame_index],
        tail_phase=frame_index / 6.0,
        charge=CHARGE[frame_index],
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
