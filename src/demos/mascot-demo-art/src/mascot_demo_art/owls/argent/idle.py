"""Argent idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Argent never quite holds still: a slippery sway, a crest that flows, a tail that ripples,
beads of mercury drifting once around the body, and rings spreading across its puddle.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.argent.owl import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 6
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.55, 1.0, 0.45)
BODY_JITTER: Final = (0, 1, 0, 0, -1, 0)
HEAD_JITTER: Final = (0, 0, -1, 0, 1, 0)
CREST_TWITCH: Final = (0.0, 0.0, 0.4, 0.0, -1.0, 0.0)
# The ripple ring grows over this many frames, then the third frame of each run has none
RIPPLE_FRAMES: Final = 3
RIPPLE_NONE_FRAME: Final = 2


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_x=BODY_JITTER[frame_index],
        head_offset_x=HEAD_JITTER[frame_index],
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        eye_phase=frame_index / FRAME_COUNT,
        tail_phase=frame_index / FRAME_COUNT,
        tuft_lift=CREST_TWITCH[frame_index],
        bead_phase=frame_index / FRAME_COUNT,
        ripple=(
            (frame_index % RIPPLE_FRAMES) / RIPPLE_FRAMES
            if frame_index % RIPPLE_FRAMES != RIPPLE_NONE_FRAME
            else -1.0
        ),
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
