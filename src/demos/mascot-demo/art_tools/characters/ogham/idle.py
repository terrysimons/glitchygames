"""Ogham idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A quiet, ancient stillness: slow breathing, a slow blink on the face views, the twig tufts
stirring in a breeze, and the cyan ogham strokes brightening and dimming with the breath.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 0.6, 1.0)
HEAD_SHIFT = (0, 0, 0, 0, 0, 0)
TUFT_SWAY = (0.0, 0.0, 1.0, 1.0, 0.0, -0.5)
GEM = (0.55, 0.65, 0.8, 0.9, 0.8, 0.65)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        head_dx=HEAD_SHIFT[frame_index],
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        tuft_lift=TUFT_SWAY[frame_index],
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
