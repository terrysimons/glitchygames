"""Tempest idle animations: idle_<dir>, 6 frames each, looping.

The cloud breathes (it puffs up and settles), a heavy-lidded blink on the face views, the crest
puffs sway like drifting vapor, the bolt tail twitches, and arcs of lightning crackle at a
different place every frame.
"""

from parts import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.16
PUFF = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 0.7, 1.0)
CREST_SWAY = (0.0, 0.6, 1.0, 0.6, 0.0, -0.6)
TAIL_SWING = (0.0, 0.8, 1.2, 0.4, -0.8, -0.4)
BODY_DY = (0.0, 0.0, -0.4, -0.4, 0.0, 0.0)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        puff=PUFF[frame_index],
        body_dy=BODY_DY[frame_index],
        lid_left=LID[frame_index],
        lid_right=LID[frame_index],
        crest_sway=CREST_SWAY[frame_index],
        crest_lift=0.5 * PUFF[frame_index],
        tail_swing=TAIL_SWING[frame_index],
        bolt_phase=frame_index,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction, idle_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
