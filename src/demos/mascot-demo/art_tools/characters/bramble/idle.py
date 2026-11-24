"""Bramble idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Bramble is calm: a slow breath, a sleepy blink, antlers that sway a pixel, mushrooms that bob
a little behind the body, and root fibers whose cyan light pulses toward the tips.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 0.7, 0.0)
ANTLER_SWAY = (0.0, 0.0, 1.0, 1.0, 0.0, -1.0)
MUSHROOM_BOB = (0, 0, 0, -1, 0, 0)
HEAD_DX = (0, 0, 0, 0, 0, 0)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        tail_phase=frame_index / 6.0,
        tuft_sway=ANTLER_SWAY[frame_index],
        tuft_lift=0.5 * BREATH[frame_index],
        mushroom_dy=MUSHROOM_BOB[frame_index],
        mushroom_glow=frame_index in (2, 3),
        gem=0.55 + 0.45 * BREATH[frame_index],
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
