"""Henry idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A prim butler at rest: a slow breath, a dignified blink, one coil tuft that twitches, a tail
that gives a small flick (the only thing that moves from behind besides the tufts), and a
glint that crosses the monocle once per loop.
"""

import math

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 1.0, 0.4)
TWITCH_LEFT = (0.0, 0.0, 5.0, 8.0, -3.0, 0.0)
TWITCH_RIGHT = (0.0, 0.0, 0.0, 0.0, 2.0, -3.0)
HEAD_DX = (0, 0, 0, 1, 0, 0)
GLINT = (-1.0, -1.0, 0.2, 0.55, 0.9, -1.0)


def idle_pose(frame_index: int) -> Pose:
    lid = LID[frame_index]
    eye = 'arc_down' if lid >= 0.95 else 'open'
    return Pose(
        breath=BREATH[frame_index],
        head_dx=HEAD_DX[frame_index],
        eye_left=eye,
        eye_right=eye,
        eye_lid=0.0 if eye == 'arc_down' else lid,
        monocle_glint=GLINT[frame_index],
        tuft_angle_left=TWITCH_LEFT[frame_index],
        tuft_angle_right=TWITCH_RIGHT[frame_index],
        tuft_curl_left=0.4 * TWITCH_LEFT[frame_index],
        coil_phase=0.06 * math.sin(2.0 * math.pi * frame_index / 6.0),
        tail_swing=(0.0, 0.0, 0.0, 1.0, 1.5, 0.5)[frame_index],
        tail_lift=(0.0, 0.0, 0.0, 0.5, 1.0, 0.5)[frame_index],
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
