"""idle_<dir> for all eight directions: breathing, a blink where the face shows, rune pulse."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.grimwire.owl import (
    BLAZING_LEVEL,
    DIRECTIONS,
    Look,
    Pose,
    draw_owl,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.3
FRAME_COUNT: Final = 6
BREATH: Final = (0, 0, -1, -1, -1, 0)  # head rises on the inhale
OPENNESS: Final = (4, 4, 4, 4, 0, 3)  # the blink lands on frame 4
RUNE: Final = (2, 2, 3, 3, 3, 2)
WIGGLE: Final = (0, 0, 0, 1, 1, 0)


def idle_animations() -> list[Animation]:
    """Return the eight idle animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction.

    """
    animations: list[Animation] = []
    for direction in DIRECTIONS:
        frames: list[list[str]] = []
        for index in range(FRAME_COUNT):
            pose = Pose(direction=direction, head_offset_y=BREATH[index], tuft_wiggle=WIGGLE[index])
            glowing = OPENNESS[index] and RUNE[index] == BLAZING_LEVEL
            look = Look(
                openness=OPENNESS[index],
                rune_intensity=RUNE[index],
                brightness=3 if glowing else 2,
            )
            frames.append(draw_owl(pose, look=look))
        animations.append((f'idle_{direction}', FRAME_INTERVAL, frames))
    return animations
