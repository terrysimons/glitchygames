"""Diode idle animations: idle_<dir>, 6 frames, looping.

Diode stands bolt upright and stubborn: a slow breath, a crest that twitches once, one blink where the
face shows, and the silver band pulsing a faint cyan like a standby LED.
"""

from parts import DIRECTIONS, Pose, render

FRAME_INTERVAL = 0.25
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
CREST = (0.0, 0.0, 0.8, 0.0, 0.0, -0.6)
HEAD_DX = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
TAIL = (0.0, 0.0, 0.0, 1.0, 1.0, 0.0)
GLOW = (0.0, 0.0, 0.0, 0.6, 0.6, 0.0)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        breath=BREATH[frame_index],
        lid=LID[frame_index],
        crest_lift=CREST[frame_index],
        tail_sway=TAIL[frame_index],
        band_glow=GLOW[frame_index],
        head_dy=-1 if frame_index == 3 else 0,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [render(direction, idle_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
