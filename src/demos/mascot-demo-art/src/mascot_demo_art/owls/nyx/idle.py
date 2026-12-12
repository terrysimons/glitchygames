"""Nyx idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Nyx is dreamy and quiet: a slow breath, a slow blink, ear bumps that drift a little, and stars
that twinkle one after another across the loop.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.nyx.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 6
FRAME_INTERVAL: Final = 0.2
BREATH: Final = (0.0, 0.35, 0.8, 1.0, 0.65, 0.25)
LID: Final = (0.0, 0.0, 0.0, 0.0, 0.6, 0.0)
EAR_DRIFT: Final = (0.0, 0.0, 0.4, 0.0, -0.5, 0.0)
TAIL_SWAY: Final = (0.0, 0.5, 1.0, 0.5, -0.5, -1.0)


def idle_pose(frame_index: int) -> Pose:
    """Return the pose of one idle frame: a slow breath, a slow blink, drifting ears.

    Returns:
        The pose.

    """
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        tuft_lift=EAR_DRIFT[frame_index],
        tail_sway=TAIL_SWAY[frame_index],
        star_phase=frame_index,
        glow=0.45 + 0.4 * BREATH[frame_index],
        gem=0.5 + 0.5 * BREATH[frame_index],
    )


def animations() -> list[Animation]:
    """Return the idle animation for each direction.

    Returns:
        The animations.

    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction, idle_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
