"""Wyrd idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Solemn and still: a slow breath, a slow blink, a small turn of the great round head, a tail that
sways slightly, and gold light creeping along the wingtip threads over exactly one loop.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.wyrd.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.22
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
BLINK: Final = ('open', 'open', 'open', 'open', 'slit', 'closed')
HEAD_TURN: Final = (0.0, 3.0, 6.0, 3.0, 0.0, -3.0)
HEAD_OFFSET_Y: Final = (0, 0, 0, 0, 1, 0)


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    eyes = BLINK[frame_index]
    return Pose(
        breath=BREATH[frame_index],
        head_turn=HEAD_TURN[frame_index],
        head_offset_y=HEAD_OFFSET_Y[frame_index],
        eye_left=eyes,
        eye_right=eyes,
        thread_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_sway=0.8,
        gem=0.5 + 0.45 * BREATH[frame_index],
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
