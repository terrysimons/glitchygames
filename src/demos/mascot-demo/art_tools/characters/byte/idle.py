"""Byte idle: bouncy and wide-eyed. A small breathing bob, a blink, a tail flick; 6 frames."""

from parts import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BOB = (0, 0, -1, 0, 0, 0)
BLINK = (0, 0, 0, 0, 2, 1)
TAIL_FLICK = (0, 1, 1, 0, -1, 0)
FRONT_EYES = ('open', 'open', 'open', 'open', 'closed', 'squint')
BADGE = ('c', 'c', 'C', 'c', 'c', 'd')


def idle_pose(direction: str, index: int) -> Pose:
    return Pose(
        dy=BOB[index],
        tail_dx=TAIL_FLICK[index],
        blink=BLINK[index],
        eyes=FRONT_EYES[index],
        badge=BADGE[index],
        shadow=1 if BOB[index] else 2,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction, idle_pose(direction, index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
