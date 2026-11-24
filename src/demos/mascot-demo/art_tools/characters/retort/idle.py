"""Retort idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Retort breathes (the bulb squashes and stretches a pixel), the liquid sloshes and bubbles, the
cork twitches, the copper spouts flick, the tail coil winds and unwinds, and the eyes do a slow,
unimpressed blink. From behind the cork, spouts, tail and liquid carry the motion.
"""

from parts import DIRECTIONS, Pose, render

FRAME_INTERVAL = 0.16
FRAME_COUNT = 6
SQUASH = (0.0, 0.4, 0.8, 1.0, 0.7, 0.3)
LID = (0.35, 0.35, 0.35, 0.7, 1.0, 0.55)
CORK_TILT = (0, 0, 1, 1, 0, 0)
SPOUT_LIFT = (0, 0, -1, 0, 0, 0)
BROW_RIGHT = (1, 1, 2, 2, 1, 1)
SLOSH = (0.0, 0.5, 0.8, 0.0, -0.8, -0.5)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        squash=SQUASH[frame_index] * 0.8,
        lid=LID[frame_index],
        tilt=CORK_TILT[frame_index],
        spout_lift=SPOUT_LIFT[frame_index],
        brow_right=BROW_RIGHT[frame_index],
        slosh=SLOSH[frame_index],
        tail_phase=frame_index / FRAME_COUNT,
        bubble_phase=frame_index / FRAME_COUNT,
        cyan_bubble_phase=frame_index / FRAME_COUNT,
        bubble_speed=1,
        wing_angle=-1.35 + 0.05 * (SQUASH[frame_index] - 0.5),
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [render(direction, idle_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
