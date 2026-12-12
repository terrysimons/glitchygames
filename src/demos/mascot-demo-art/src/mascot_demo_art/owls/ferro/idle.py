"""Ferro idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Ferro is gruff and steady: a slow breath, a small head sway, a slow blink where the face shows,
a barely moving tail, and loose filings that drift around the head.
"""

from mascot_demo_art.owls.ferro.parts import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.14
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.55, 1.0, 0.45)
BODY_JITTER = (0, 1, 0, 0, -1, 0)
HEAD_JITTER = (0, 0, -1, 0, 1, 0)
CREST_TWITCH = (0.0, 0.0, 0.4, 0.0, -1.0, 0.0)


def idle_pose(frame_index: int) -> Pose:
    """Return the pose of an idle frame.

    Returns:
        The pose.
    """
    return Pose(
        body_offset_x=BODY_JITTER[frame_index],
        head_offset_x=HEAD_JITTER[frame_index],
        breath=BREATH[frame_index],
        eye_lid=LID[frame_index],
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=CREST_TWITCH[frame_index],
        glow=0.45 + 0.4 * BREATH[frame_index],
        gem=0.55 + 0.45 * BREATH[frame_index],
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    """Return the module's animations: (namespace, frame interval, frames).

    Returns:
        The animations.
    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction, idle_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
