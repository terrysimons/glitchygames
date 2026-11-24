"""idle_<dir> for all eight directions: a slow breath, a blink, a pulsing halo."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.ohm.parts import Pose, draw_ohm

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.3
FRAME_COUNT: Final = 6
SQUASH: Final = (1.0, 1.02, 1.04, 1.04, 1.02, 1.0)  # the pebble swells on the inhale, base anchored
OPENNESS: Final = (0.6, 0.6, 0.6, 0.6, 0.0, 0.6)  # the blink lands on frame 4
EYE_STYLE: Final = ('normal', 'normal', 'normal', 'normal', 'closed', 'normal')
HALO_GLOW: Final = (1, 2, 3, 3, 2, 1)
GEM: Final = (1, 2, 3, 3, 2, 1)
HALO_OFFSET_Y: Final = (0.0, 0.0, -1.0, -1.0, 0.0, 0.0)


def idle_animations() -> list[Animation]:
    """Return the eight idle animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction.

    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [
                draw_ohm(
                    Pose(
                        direction=direction,
                        squash=SQUASH[index],
                        openness=OPENNESS[index],
                        halo_glow=HALO_GLOW[index],
                        gem=GEM[index],
                        halo_offset_y=HALO_OFFSET_Y[index],
                        eye_style=EYE_STYLE[index],
                    )
                )
                for index in range(FRAME_COUNT)
            ],
        )
        for direction in DIRECTIONS
    ]
