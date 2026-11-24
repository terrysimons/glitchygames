"""Fuse idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Fuse simmers: the wire shimmers and breathes between a dull orange and a warmer one, the
ear tufts twitch, the owl blinks on the face views and the tail flicks from behind.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.16
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.55, 1.0, 0.45)
HEAD_DX = (0, 0, 0, 0, 0, 0)
TUFT = (0.0, 0.0, 0.5, 0.0, -1.0, 0.0)
HEAT = (0.2, 0.26, 0.32, 0.36, 0.3, 0.24)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        wire_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=TUFT[frame_index],
        heat=HEAT[frame_index],
        glow=0.0,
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
