"""Tempest idle animations: idle_<dir>, 6 frames each, looping.

The cloud breathes (it puffs up and settles), a heavy-lidded blink on the face views, the crest
puffs sway like drifting vapor, the bolt tail twitches, and arcs of lightning crackle at a
different place every frame.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.tempest.parts import DIRECTIONS, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 6
PUFF: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID: Final = (0.0, 0.0, 0.0, 0.0, 0.7, 1.0)
CREST_SWAY: Final = (0.0, 0.6, 1.0, 0.6, 0.0, -0.6)
TAIL_SWING: Final = (0.0, 0.8, 1.2, 0.4, -0.8, -0.4)
BODY_OFFSET_Y: Final = (0.0, 0.0, -0.4, -0.4, 0.0, 0.0)


def idle_pose(frame_index: int) -> Pose:
    """Return the idle pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        puff=PUFF[frame_index],
        body_offset_y=BODY_OFFSET_Y[frame_index],
        lid_left=LID[frame_index],
        lid_right=LID[frame_index],
        crest_sway=CREST_SWAY[frame_index],
        crest_lift=0.5 * PUFF[frame_index],
        tail_swing=TAIL_SWING[frame_index],
        bolt_phase=frame_index,
    )


def animations() -> list[Animation]:
    """Return the eight idle animations.

    Returns:
        One animation per direction.

    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction, idle_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
