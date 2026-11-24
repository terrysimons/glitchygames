"""Farad idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A patient can: it breathes, blinks on the face views, a vent tab twitches, the chest bar slowly
charges and eases back, and the brass leads sway a little.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.5, 1.0, 0.0)
CHARGE = (0.5, 0.55, 0.7, 0.8, 0.7, 0.55)
LEAN = (0.0, 0.0, 0.5, 0.5, 0.0, -0.5)
TUFT = (0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
GLANCE = (0.0, -0.7, -0.7, 0.0, 0.7, 0.7)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        look_x=GLANCE[frame_index],
        lean=LEAN[frame_index],
        tuft_lift=TUFT[frame_index],
        tail_phase=frame_index / 6.0,
        charge=CHARGE[frame_index],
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
