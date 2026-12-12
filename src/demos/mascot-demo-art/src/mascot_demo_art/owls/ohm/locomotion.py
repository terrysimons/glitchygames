"""walk_<dir> and fly_<dir> for all eight directions.

Walk is a calm hop-waddle: the pebble rocks side to side, one wire foot lifts at a time.  Fly is
gentle levitation with real wingbeats: small wings sweep from a high up-stroke (lit underside) to
a low down-stroke while the body rises and sinks and the shadow shrinks and grows beneath it.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owl_sprite import DIRECTIONS
from mascot_demo_art.owls.ohm.parts import Pose, draw_ohm

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.ohm.parts import Direction

FRAME_COUNT: Final = 6
WALK_INTERVAL: Final = 0.14
FLY_INTERVAL: Final = 0.12

WALK_BODY_OFFSET_Y: Final = (0, -1, 0, 0, -1, 0)
WALK_BODY_OFFSET_X: Final = (0, -1, 0, 0, 1, 0)
WALK_LEFT_LIFT: Final = (0, 2, 1, 0, 0, 0)
WALK_RIGHT_LIFT: Final = (0, 0, 0, 0, 2, 1)
WALK_HALO_OFFSET_Y: Final = (0, 0, -1, 0, 0, -1)
WALK_SQUASH: Final = (1.0, 1.03, 1.0, 1.0, 1.03, 1.0)

# Fly: +1 is the top of the up-stroke, -1 the bottom of the down-stroke.
FLY_FLAP: Final = (1.0, 0.45, -0.55, -1.0, -0.2, 0.7)
# The body sinks as the wings go up and is thrown up by the down-stroke
FLY_BODY_OFFSET_Y: Final = (-3, -2, -1, -2, -3, -4)
FLY_SHADOW: Final = (0.55, 0.65, 0.8, 0.65, 0.55, 0.5)
# The frames where the wings are at an extreme and the halo and gem glow brightest
FLY_BRIGHT_FRAMES: Final = frozenset({0, 5})


def walk_frames(direction: Direction) -> list[Frame]:
    """Return one direction's walk cycle.

    Returns:
        The frames.

    """
    return [
        draw_ohm(
            Pose(
                direction=direction,
                body_offset_y=WALK_BODY_OFFSET_Y[index],
                body_offset_x=WALK_BODY_OFFSET_X[index],
                left_lift=WALK_LEFT_LIFT[index],
                right_lift=WALK_RIGHT_LIFT[index],
                halo_offset_y=WALK_HALO_OFFSET_Y[index],
                squash=WALK_SQUASH[index],
                halo_glow=2,
                gem=2,
            )
        )
        for index in range(FRAME_COUNT)
    ]


def fly_frames(direction: Direction) -> list[Frame]:
    """Return one direction's flight cycle.

    Returns:
        The frames.

    """
    return [
        draw_ohm(
            Pose(
                direction=direction,
                wings='spread',
                flap=FLY_FLAP[index],
                body_offset_y=FLY_BODY_OFFSET_Y[index],
                legs='dangle',
                shadow=FLY_SHADOW[index],
                halo_glow=3 if index in FLY_BRIGHT_FRAMES else 2,
                gem=3 if index in FLY_BRIGHT_FRAMES else 2,
            )
        )
        for index in range(FRAME_COUNT)
    ]


def animations() -> list[Animation]:
    """Return the eight walk and the eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    result = [
        (f'walk_{direction}', WALK_INTERVAL, walk_frames(direction)) for direction in DIRECTIONS
    ]
    result += [
        (f'fly_{direction}', FLY_INTERVAL, fly_frames(direction)) for direction in DIRECTIONS
    ]
    return result
