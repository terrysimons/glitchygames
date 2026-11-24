"""Puca idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A calm, watchful breath, a slow blink on the face views, a swaying tail fan and, in the middle of
the loop, a hint of the hare: the ear tufts stretch into long ears and settle back. The brow
stays lopsided and grinning throughout.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.16
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 0.9, 0.35)
HARE = (0.0, 0.0, 0.5, 1.0, 0.5, 0.0)
TUFT_TWITCH = (0.0, 0.0, 0.0, 0.0, -1.0, 0.0)
HEAD_BOB = (0, 0, 0, 1, 0, 0)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        head_dy=HEAD_BOB[frame_index],
        hare=HARE[frame_index],
        tuft_lift=TUFT_TWITCH[frame_index],
        tail_phase=frame_index / 6.0,
        glow=0.3 + 0.2 * BREATH[frame_index],
        gem=0.55 + 0.45 * BREATH[frame_index],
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
