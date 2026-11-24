"""Triode idle animations: idle_<dir> for the eight directions, 6 frames each, looping."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.triode.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.2
FRAME_COUNT: Final = 6
# Breathing swells the body and lifts the head; the blink closes the lids over frames 3-5.
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.55, 1.0, 0.45)
HEAD_LIFT: Final = (0, 0, -1, -1, 0, 0)
GLYPH: Final = ('0', '0', '0', '0', 'line', '0')


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        breath=BREATH[frame_index],
        head_offset_y=HEAD_LIFT[frame_index],
        eye_lid=LID[frame_index] if GLYPH[frame_index] == '0' else 0.0,
        eye_left=GLYPH[frame_index],
        eye_right=GLYPH[frame_index],
        glow=0.45 + 0.4 * BREATH[frame_index],
        gem=0.55 + 0.45 * BREATH[frame_index],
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
