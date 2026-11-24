"""Byte idle: bouncy and wide-eyed. A small breathing bob, a blink, a tail flick; 6 frames."""

from mascot_demo_art.owls.byte.parts import DIRECTIONS, Pose, owl_rows

FRAME_INTERVAL = 0.2
BOB = (0, 0, -1, 0, 0, 0)
BLINK = (0, 0, 0, 0, 2, 1)
TAIL_FLICK = (0, 1, 1, 0, -1, 0)
FRONT_EYES = ('open', 'open', 'open', 'open', 'closed', 'squint')
BADGE = ('c', 'c', 'C', 'c', 'c', 'd')


def idle_pose(index: int) -> Pose:
    """Return the pose of idle frame ``index`` (the same for every direction).

    Args:
        index: The frame index.

    Returns:
        The pose.

    """
    return Pose(
        offset_y=BOB[index],
        tail_offset_x=TAIL_FLICK[index],
        blink=BLINK[index],
        eyes=FRONT_EYES[index],
        badge=BADGE[index],
        shadow=1 if BOB[index] else 2,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    """Return the idle animations, one per direction.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction.

    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [owl_rows(direction=direction, pose=idle_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
