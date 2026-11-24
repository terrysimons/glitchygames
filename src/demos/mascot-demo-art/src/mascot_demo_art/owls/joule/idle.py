"""Joule idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Elegant and a little vain: slow breathing, a blink, the head turning a touch to admire itself,
a facet of the emerald disc catching the light, and the crown crystals shimmering in turn.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.joule.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.2
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.35, 0.8, 1.0, 0.65, 0.25)
LID: Final = (0.0, 0.0, 0.0, 0.0, 0.6, 1.0)
HEAD_TURN: Final = (0.0, 4.0, 8.0, 8.0, 3.0, 0.0)
HEAD_OFFSET_Y: Final = (0, 0, -1, -1, 0, 0)
SHARD_GLOW: Final = (
    (0.0, 0.0, 0.0),
    (0.9, 0.0, 0.0),
    (0.0, 0.9, 0.0),
    (0.0, 0.0, 0.9),
    (0.0, 0.0, 0.0),
    (0.0, 0.0, 0.0),
)
GLINT: Final = (-1, -1, 2, 5, -1, -1)
TAIL_SWAY: Final = (0.0, 0.5, 1.0, 0.5, -0.5, -1.0)
SHARD_SWAY: Final = (0.0, 0.3, 0.6, 0.3, -0.3, -0.6)
# Breathing out below this, the body settles a pixel
SETTLED_BREATH: Final = 0.3


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=1 if BREATH[frame_index] < SETTLED_BREATH else 0,
        breath=BREATH[frame_index],
        head_turn=HEAD_TURN[frame_index],
        head_offset_y=HEAD_OFFSET_Y[frame_index],
        eye_lid=LID[frame_index],
        shard_sway=SHARD_SWAY[frame_index],
        shard_glow=SHARD_GLOW[frame_index],
        glint=GLINT[frame_index],
        tail_sway=TAIL_SWAY[frame_index],
        gem_glow=BREATH[frame_index],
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
