"""Glamour idle animations: idle_<dir> for the eight directions, 6 frames each, looping.

Glamour poses: a slow breath, a rainbow sheen sweeping once across the feathers per loop, a
plume that curls and uncurls, a tail fan that sways, glints that twinkle around it, and (on the
face views) a blink and a show-off's wink.
"""

from owl import DIRECTIONS, Canvas, Pose, draw_owl, finalize_canvas

FRAME_INTERVAL = 0.16
BREATH = (0.0, 0.4, 0.8, 1.0, 0.6, 0.2)
LID = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
PLUME_LIFT = (0.0, 0.5, 1.0, 0.5, 0.0, -0.5)
SPARKLE = ['.Z.', 'ZKZ', '.Z.']
GLINT = ['Z']
# Where the glints sit (x, y) per frame: two in view at once, drifting and twinkling.
SPARKLE_SPOTS = (
    ((4, 6), (27, 12)), ((4, 7), (27, 11)), ((5, 20), (27, 10)),
    ((5, 21), (26, 21)), ((4, 20), (27, 22)), ((4, 7), (27, 21)),
)  # fmt: skip


def idle_pose(frame_index: int, direction: str) -> Pose:
    wink = frame_index == 4 and direction in ('s', 'se', 'sw')
    blink = frame_index == 2 and direction in ('s', 'se', 'sw', 'e', 'w')
    return Pose(
        breath=BREATH[frame_index],
        eye_left='closed' if blink else 'open',
        eye_right='closed' if blink or wink else 'open',
        hue_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=PLUME_LIFT[frame_index],
        glow=0.45 + 0.4 * BREATH[frame_index],
        gem=0.55 + 0.45 * BREATH[frame_index],
    )


def sparkle_frame(direction: str, frame_index: int) -> list[str]:
    pose = idle_pose(frame_index, direction)
    canvas: Canvas = draw_owl(direction, pose, finalize=False)
    for spot_index, (x, y) in enumerate(SPARKLE_SPOTS[frame_index]):
        big = (frame_index + spot_index * 3) % 6 in (0, 1, 2)
        canvas.bitmap(SPARKLE if big else GLINT, x - 1 if big else x, y - 1 if big else y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        (
            f'idle_{direction}',
            FRAME_INTERVAL,
            [sparkle_frame(direction, index) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
