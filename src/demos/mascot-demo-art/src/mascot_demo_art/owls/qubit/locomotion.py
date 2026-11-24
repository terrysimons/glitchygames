"""walk_<dir> and fly_<dir> for all eight directions.

Walk is a quick hop-step: the body lifts 2 px on each step, the feet alternate, the tail and ear
tufts lag the hop, the head leans into it, so the back views read as a hop and not as an idle.
Fly is a real wingbeat: wings sweep from a high up-stroke (underside lit) to a low down-stroke
while the body is thrown up by the down-stroke and the shadow shrinks.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.qubit.parts import Pose, draw_qubit

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

WALK_INTERVAL: Final = 0.12
FLY_INTERVAL: Final = 0.1
FRAME_COUNT: Final = 6
ORBIT_STEP_DEGREES: Final = 60.0
WALK_ORBIT_START_DEGREES: Final = 50
FLY_ORBIT_START_DEGREES: Final = 80
FLY_ORBIT_RADIUS: Final = 10.0
FLY_TAIL_FLAP_SWING: Final = 1.5
FLY_TUFT_OFFSET_Y: Final = 2.0
FLY_SQUASH: Final = 0.96

WALK_BODY_OFFSET_Y: Final = (0, -2, -3, 0, -2, -3)
WALK_LEFT: Final = (0, 2, 2, 0, 0, 0)
WALK_RIGHT: Final = (0, 0, 0, 0, 2, 2)
WALK_SWAY: Final = (0.0, 0.8, 0.0, 0.0, -0.8, 0.0)
WALK_TAIL: Final = (0, -2, -1, 0, 2, 1)
WALK_TUFT: Final = (0.0, 1.0, 0.0, 0.0, 1.0, 0.0)
WALK_SHADOW: Final = (1.0, 0.85, 0.75, 1.0, 0.85, 0.75)
WALK_SQUASH: Final = (0.97, 1.0, 1.02, 0.97, 1.0, 1.02)
WALK_STATE: Final = (0.0, 0.0, 0.5, 1.0, 1.0, 0.5)

# Fly: +1 is the top of the up-stroke, -1 the bottom of the down-stroke.
FLY_FLAP: Final = (1.0, 0.45, -0.5, -1.0, -0.3, 0.7)
FLY_BODY_OFFSET_Y: Final = (0, 0, -1, -2, -2, -1)
FLY_SHADOW: Final = (0.8, 0.8, 0.7, 0.6, 0.6, 0.7)
FLY_STATE: Final = (0.0, 0.0, 0.5, 1.0, 1.0, 0.5)


def walk_frames(direction: str) -> list[Frame]:
    """Return the six walk frames facing one direction.

    Returns:
        The frames.

    """
    return [
        draw_qubit(
            Pose(
                direction=direction,
                body_offset_y=WALK_BODY_OFFSET_Y[index],
                left_lift=WALK_LEFT[index],
                right_lift=WALK_RIGHT[index],
                sway=WALK_SWAY[index],
                tail_swing=WALK_TAIL[index],
                tuft_offset_y=WALK_TUFT[index],
                shadow=WALK_SHADOW[index],
                squash=WALK_SQUASH[index],
                state=WALK_STATE[index],
                orbit=index * ORBIT_STEP_DEGREES + WALK_ORBIT_START_DEGREES,
                ghost_offset_y=-1 - (index % 2),
            )
        )
        for index in range(FRAME_COUNT)
    ]


def fly_frames(direction: str) -> list[Frame]:
    """Return the six fly frames facing one direction.

    Returns:
        The frames.

    """
    return [
        draw_qubit(
            Pose(
                direction=direction,
                wings='spread',
                flap=FLY_FLAP[index],
                body_offset_y=FLY_BODY_OFFSET_Y[index],
                shadow=FLY_SHADOW[index],
                state=FLY_STATE[index],
                orbit=index * ORBIT_STEP_DEGREES + FLY_ORBIT_START_DEGREES,
                orbit_radius=FLY_ORBIT_RADIUS,
                tail_swing=-FLY_FLAP[index] * FLY_TAIL_FLAP_SWING,
                tuft_offset_y=FLY_TUFT_OFFSET_Y,
                squash=FLY_SQUASH,
                ghost_offset_y=-2 if index % 2 else -1,
            )
        )
        for index in range(FRAME_COUNT)
    ]


def animations() -> list[Animation]:
    """Return the eight walk and eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    walks: list[Animation] = [
        (f'walk_{direction}', WALK_INTERVAL, walk_frames(direction)) for direction in DIRECTIONS
    ]
    flights: list[Animation] = [
        (f'fly_{direction}', FLY_INTERVAL, fly_frames(direction)) for direction in DIRECTIONS
    ]
    return walks + flights
