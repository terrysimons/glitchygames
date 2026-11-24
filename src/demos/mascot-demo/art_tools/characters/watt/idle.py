"""Watt idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Watt never quite understands what is going on: slow breathing, a puzzled glance left and right,
a blink, and a bulb whose filament wavers between dim and warm. From behind the tail twitches and
the head bobs, so the back views are not a still blob.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.18
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 0.6, 1.0)
EYES = ('open', 'open', 'look_left', 'look_left', 'open', 'look_right')
HEAD_DX = (0, 0, -1, -1, 0, 1)
BODY_DY = (0, 0, 0, 0, 0, 0)
GEM = (0.4, 0.45, 0.55, 0.4, 0.3, 0.4)
TAIL_SWAY = (0.0, 0.0, 1.0, 2.0, 1.0, 0.0)
BROW = (0, 0, 1, 1, 0, 0)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        head_dx=HEAD_DX[frame_index],
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        eye_left=EYES[frame_index],
        eye_right=EYES[frame_index],
        brow_raise=BROW[frame_index],
        tail_sway=TAIL_SWAY[frame_index],
        gem=GEM[frame_index],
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
