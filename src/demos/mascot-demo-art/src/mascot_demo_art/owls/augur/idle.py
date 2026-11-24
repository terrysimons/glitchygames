"""Idle animations: breathing, a symbol cycling in the eyes, one blink, crest and tail sway."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.augur import owl

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.2
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.3, 0.6, 0.6, 0.3, 0.0)
SWAY: Final = (0, 3, 5, 3, 0, -3)
BLINK_FRAME: Final = 4


def idle_pose(direction: str, frame_index: int) -> owl.Pose:
    """Return the idle pose for one direction and frame.

    Returns:
        The pose.

    """
    symbol = owl.SYMBOL_CYCLE[frame_index % len(owl.SYMBOL_CYCLE)]
    return owl.Pose(
        yaw=owl.DIRECTION_ANGLES[direction],
        squash=BREATH[frame_index],
        crest_angle=SWAY[frame_index] * 0.8,
        tail_swing=SWAY[frame_index],
        symbol_left=symbol,
        symbol_right=symbol,
        lid=1.0 if frame_index == BLINK_FRAME else 0.0,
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
            [owl.render(idle_pose(direction, index)) for index in range(FRAME_COUNT)],
        )
        for direction in owl.DIRECTIONS
    ]
