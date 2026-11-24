"""Joule idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Elegant and a little vain: slow breathing, a blink, the head turning a touch to admire itself,
a facet of the emerald disc catching the light, and the crown crystals shimmering in turn.
"""

from owl import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BREATH = (0.0, 0.35, 0.8, 1.0, 0.65, 0.25)
LID = (0.0, 0.0, 0.0, 0.0, 0.6, 1.0)
HEAD_TURN = (0.0, 4.0, 8.0, 8.0, 3.0, 0.0)
HEAD_DX = (0, 0, 0, 0, 0, 0)
HEAD_DY = (0, 0, -1, -1, 0, 0)
SHARD_GLOW = (
    (0.0, 0.0, 0.0), (0.9, 0.0, 0.0), (0.0, 0.9, 0.0), (0.0, 0.0, 0.9), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0),
)  # fmt: skip
GLINT = (-1, -1, 2, 5, -1, -1)
TAIL_SWAY = (0.0, 0.5, 1.0, 0.5, -0.5, -1.0)
SHARD_SWAY = (0.0, 0.3, 0.6, 0.3, -0.3, -0.6)


def idle_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=1 if BREATH[frame_index] < 0.3 else 0,
        breath=BREATH[frame_index],
        head_turn=HEAD_TURN[frame_index],
        head_dy=HEAD_DY[frame_index],
        eye_lid=LID[frame_index],
        shard_sway=SHARD_SWAY[frame_index],
        shard_glow=SHARD_GLOW[frame_index],
        glint=GLINT[frame_index],
        tail_sway=TAIL_SWAY[frame_index],
        gem_glow=BREATH[frame_index],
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
