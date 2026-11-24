"""Athanor idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

A patient sage: slow breathing like a bellows (the ember belly swells with each breath), a
wisp of smoke curling up from the crown, embers flickering, and a slow blink on the face views.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.55, 1.0, 0.45)
BODY_JITTER = (0, 0, 0, 0, 0, 0)
HEAD_JITTER = (0, 0, 0, 0, 0, 0)
CREST_TWITCH = (0.0, 0.0, 0.0, 0.0, -0.5, 0.0)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        body_dx=BODY_JITTER[frame_index],
        head_dx=HEAD_JITTER[frame_index],
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=CREST_TWITCH[frame_index],
        smoke=frame_index / 6.0,
        glow=0.45 + 0.4 * BREATH[frame_index],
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
