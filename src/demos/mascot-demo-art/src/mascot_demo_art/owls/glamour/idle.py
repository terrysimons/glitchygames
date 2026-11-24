"""Glamour idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Glamour poses: a slow breath, a rainbow sheen sweeping once across the feathers per loop, a
plume that curls and uncurls, a tail fan that sways, glints that twinkle around it, and (on the
face views) a blink and a show-off's wink.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.glamour.owl import (
    DIRECTIONS,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 6
# The frames that blink (both eyes, on the views that show them) and wink (one eye)
BLINK_FRAME: Final = 2
WINK_FRAME: Final = 4
WINK_DIRECTIONS: Final = frozenset({'s', 'se', 'sw'})
BLINK_DIRECTIONS: Final = frozenset({'s', 'se', 'sw', 'e', 'w'})
# A glint is a big sparkle in these frames-and-spot phases, else a single pixel
BIG_SPARKLE_PHASES: Final = frozenset({0, 1, 2})
SPARKLE_PHASE_COUNT: Final = 6
SPARKLE_SPOT_PHASE_STEP: Final = 3
BREATH: Final = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
PLUME_LIFT: Final = (0.0, 0.5, 1.0, 0.5, 0.0, -0.5)
SPARKLE: Final = ['.Z.', 'ZKZ', '.Z.']
GLINT: Final = ['Z']
# Where the glints sit (x, y) per frame: two in view at once, drifting and twinkling.
SPARKLE_SPOTS: Final = (
    ((4, 6), (27, 12)), ((4, 7), (27, 11)), ((5, 20), (27, 10)),
    ((5, 21), (26, 21)), ((4, 20), (27, 22)), ((4, 7), (27, 21)),
)  # fmt: skip


def idle_pose(frame_index: int, direction: str) -> Pose:
    """Return the idle pose for one frame of one direction.

    Returns:
        The pose.

    """
    wink = frame_index == WINK_FRAME and direction in WINK_DIRECTIONS
    blink = frame_index == BLINK_FRAME and direction in BLINK_DIRECTIONS
    return Pose(
        breath=BREATH[frame_index],
        eye_left='closed' if blink else 'open',
        eye_right='closed' if blink or wink else 'open',
        hue_phase=frame_index / FRAME_COUNT,
        tail_phase=frame_index / FRAME_COUNT,
        tuft_lift=PLUME_LIFT[frame_index],
        glow=0.45 + 0.4 * BREATH[frame_index],
        gem=0.55 + 0.45 * BREATH[frame_index],
    )


def sparkle_frame(direction: str, frame_index: int) -> list[str]:
    """Return one idle frame: the posed owl with glints twinkling around it.

    Returns:
        The frame's 32 rows.

    """
    pose = idle_pose(frame_index, direction)
    canvas: Canvas = draw_owl(direction, pose, finalize=False)
    for spot_index, (x, y) in enumerate(SPARKLE_SPOTS[frame_index]):
        big = (
            frame_index + spot_index * SPARKLE_SPOT_PHASE_STEP
        ) % SPARKLE_PHASE_COUNT in BIG_SPARKLE_PHASES
        canvas.bitmap(rows=SPARKLE if big else GLINT, x=x - 1 if big else x, y=y - 1 if big else y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def animations() -> list[Animation]:
    """Return the eight idle animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each direction.

    """
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [sparkle_frame(direction, index) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
