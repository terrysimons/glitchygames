"""Triode idle animations: idle_<dir> for the eight directions, 6 frames each, looping."""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
# Breathing swells the body and lifts the head; the blink closes the lids over frames 3-5.
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.55, 1.0, 0.45)
HEAD_LIFT = (0, 0, -1, -1, 0, 0)
GLYPH = ('0', '0', '0', '0', 'line', '0')


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        breath=BREATH[frame_index],
        head_dy=HEAD_LIFT[frame_index],
        eye_lid=LID[frame_index] if GLYPH[frame_index] == '0' else 0.0,
        eye_left=GLYPH[frame_index],
        eye_right=GLYPH[frame_index],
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
