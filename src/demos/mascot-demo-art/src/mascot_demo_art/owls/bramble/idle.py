"""Bramble idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Bramble is calm: a slow breath, a sleepy blink, antlers that sway a pixel, mushrooms that bob
a little behind the body, and root fibers whose cyan light pulses toward the tips.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.bramble.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.2
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.0, 0.7, 0.0)
ANTLER_SWAY: Final = (0.0, 0.0, 1.0, 1.0, 0.0, -1.0)
MUSHROOM_BOB: Final = (0, 0, 0, -1, 0, 0)
# The mushrooms glow on these frames
MUSHROOM_GLOW_FRAMES: Final = frozenset({2, 3})


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        tail_phase=frame_index / 6.0,
        tuft_sway=ANTLER_SWAY[frame_index],
        tuft_lift=0.5 * BREATH[frame_index],
        mushroom_offset_y=MUSHROOM_BOB[frame_index],
        mushroom_glow=frame_index in MUSHROOM_GLOW_FRAMES,
        gem=0.55 + 0.45 * BREATH[frame_index],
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
