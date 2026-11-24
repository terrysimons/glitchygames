"""Ogham idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A quiet, ancient stillness: slow breathing, a slow blink on the face views, the twig tufts
stirring in a breeze, and the cyan ogham strokes brightening and dimming with the breath.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.ogham.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.2
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.0, 0.6, 1.0)
HEAD_SHIFT: Final = (0, 0, 0, 0, 0, 0)
TUFT_SWAY: Final = (0.0, 0.0, 1.0, 1.0, 0.0, -0.5)
GEM: Final = (0.55, 0.65, 0.8, 0.9, 0.8, 0.65)


def idle_pose(frame_index: int) -> Pose:
    """Return the pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        head_offset_x=HEAD_SHIFT[frame_index],
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        tuft_lift=TUFT_SWAY[frame_index],
        gem=GEM[frame_index],
    )


def animations() -> list[Animation]:
    """Return the animations of this module.

    Returns:
        ``(namespace, frame interval, frames)`` for each animation.

    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction, idle_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
