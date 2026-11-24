"""idle_<dir> for all eight directions: a slow breath, a blink, the state flicker, the orbit."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.qubit.parts import Pose, draw_qubit

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_INTERVAL: Final = 0.25
FRAME_COUNT: Final = 6
# The frame the owl blinks on
BLINK_FRAME: Final = 4
ORBIT_STEP_DEGREES: Final = 60.0
ORBIT_START_DEGREES: Final = 20
SQUASH: Final = (1.0, 1.02, 1.04, 1.04, 1.02, 1.0)
# One full cyan -> amber -> cyan cycle over the loop
FLICKER: Final = (0.0, 0.0, 0.5, 1.0, 1.0, 0.5)
OPENNESS: Final = (1.0, 1.0, 1.0, 1.0, 0.0, 1.0)
TUFT: Final = (0.0, 0.0, 0.5, 1.0, 0.5, 0.0)
TAIL_SWING: Final = (0, 0, 1, 1, 0, -1)
GHOST_OFFSET_Y: Final = (-1, -1, -2, -2, -1, -1)


def idle_frames(direction: str) -> list[Frame]:
    """Return the six idle frames facing one direction.

    Returns:
        The frames.

    """
    return [
        draw_qubit(
            Pose(
                direction=direction,
                squash=SQUASH[index],
                state=FLICKER[index],
                orbit=index * ORBIT_STEP_DEGREES + ORBIT_START_DEGREES,
                openness=OPENNESS[index],
                eye_style='closed' if index == BLINK_FRAME else 'normal',
                tuft_offset_y=TUFT[index],
                tail_swing=TAIL_SWING[index],
                ghost_offset_y=GHOST_OFFSET_Y[index],
            )
        )
        for index in range(FRAME_COUNT)
    ]


def animations() -> list[Animation]:
    """Return the eight idle animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction.

    """
    return [
        (f'idle_{direction}', FRAME_INTERVAL, idle_frames(direction)) for direction in DIRECTIONS
    ]
