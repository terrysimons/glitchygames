"""Kelvin idle animations: idle_<dir> for the eight directions, 8 frames each, looping.

Cool and unflappable. A slow, clear breath: the chest and belly swell and rise on the inhale
(frames 0-3, the head, shoulders and crown shards riding up with them) and settle on the exhale
(frames 4-7). Each exhale sends a cold-morning breath cloud out of the beak; it is born on
frame 4, billows, spreads, thins and has faded away by frame 3 of the next loop, so the loop is
seamless. In the back views a wisp rises past the head instead. A slow blink closes the cycle.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
FRAME_COUNT = 8
BREATH = (0.0, 0.35, 0.75, 1.0, 0.85, 0.5, 0.2, 0.0)
BLINK = ('open', 'open', 'open', 'open', 'open', 'open', 'half', 'closed')
SHARD = (0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0)


def fog_age(frame_index: int) -> int:
    """Frames since the exhale began (frame 4); ages above 6 draw nothing."""
    return (frame_index - 4) % FRAME_COUNT


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        breath=BREATH[frame_index],
        wing_raise=0.8 * BREATH[frame_index],
        eye_left=BLINK[frame_index],
        eye_right=BLINK[frame_index],
        crystal=SHARD[frame_index],
        fog_age=fog_age(frame_index),
        tail_swing=(0.0, 0.0, 1.0, 1.0, 0.0, 0.0, -1.0, 0.0)[frame_index],
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction, idle_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
