"""Wyrd idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Solemn and still: a slow breath, a slow blink, a small turn of the great round head, a tail that
sways slightly, and gold light creeping along the wingtip threads over exactly one loop.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.22
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
BLINK = ('open', 'open', 'open', 'open', 'slit', 'closed')
HEAD_TURN = (0.0, 3.0, 6.0, 3.0, 0.0, -3.0)
HEAD_DY = (0, 0, 0, 0, 1, 0)


def idle_pose(frame_index: int) -> Pose:
    eyes = BLINK[frame_index]
    return Pose(
        breath=BREATH[frame_index],
        head_turn=HEAD_TURN[frame_index],
        head_dy=HEAD_DY[frame_index],
        eye_left=eyes,
        eye_right=eyes,
        thread_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_sway=0.8,
        gem=0.5 + 0.45 * BREATH[frame_index],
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
