"""Farad emote helpers: eye stamps, floating props and the shared frame builder.

Bitmaps use '.' for transparent. Eye stamps are 5x5 and are centered on a pixel; they replace
the open eyes (the pose uses eye_mode='stamp' so the owl leaves the eye sockets blank).
"""

import math

from owl import Pose, draw_owl, eye_screen_points, finalize_canvas

EYE_STAMPS: dict[str, tuple[list[str], list[str]]] = {
    # name: (left eye, right eye); symmetric shapes repeat, directional ones mirror
    'joy': (['.....', '..o..', '.o.o.', 'o...o', '.....'],) * 2,
    'arc': (['.....', '.....', 'o...o', '.ooo.', '.....'],) * 2,
    'line': (['.....', '.....', 'ooooo', '.....', '.....'],) * 2,
    'squeeze': (
        ['o....', '.oo..', '..oo.', '.oo..', 'o....'],
        ['....o', '..oo.', '.oo..', '..oo.', '....o'],
    ),
    'heart': (['.h.h.', 'hHhHh', 'hHgHh', '.hHh.', '..h..'],) * 2,
    'heart_small': (['.....', '.h.h.', 'hHHHh', '.hHh.', '..h..'],) * 2,
    'spiral': (['.ooo.', 'o...o', 'o.o.o', 'o.oo.', '.o...'],) * 2,
    'dot': (['.....', '.....', '..o..', '.....', '.....'],) * 2,
    'zig': (['.....', 'o.o.o', '.o.o.', '.....', '.....'],) * 2,
}

HEART_BIG = ['.hh.hh.', 'hHHhHHh', 'hHgHHHh', '.hHHHh.', '..hHh..', '...h...']
HEART_SMALL = ['.h.h.', 'hHHHh', '.hHh.', '..h..']
HEART_TINY = ['h.h', 'hHh', '.h.']
SPARKLE = ['.r.', 'rWr', '.r.']
SPARKLE_DOT = ['r']
TEAR = ['.q.', 'qQq', '.Q.']
DROP = ['q', 'Q']
QUESTION = ['.sss.', 'sS.sS', '...sS', '..sS.', '..s..', '.....', '..s..']
QUESTION_SMALL = ['sss', 'S.s', '.sS', '...', '.s.']
EXCLAIM = ['cC', 'cC', 'cC', 'c.', 'cC']
ZEE = ['qqq', '..q', '.q.', 'qqq']
ZEE_SMALL = ['qq', '.q', 'qq']
STEAM = ['.p.', 'pPp', '.p.']
STEAM_SMALL = ['p.', '.P']
VEIN = ['u.u', '.u.', 'u.u']
BULB = [
    '..RRR..',
    '.RrrrR.',
    'RrWrrrR',
    'RrWrrrR',
    'RrrrrrR',
    '.RrrrR.',
    '..RrR..',
    '..YyY..',
    '..yYy..',
]
RAYS = {
    0: [(-2, 1, 'r'), (-3, 4, 'r'), (7, 1, 'r'), (8, 4, 'r'), (3, -2, 'r')],
    1: [(-2, 0, 'r'), (-3, 3, 'r'), (-2, 6, 'r'), (7, 0, 'r'), (8, 3, 'r'), (7, 6, 'r')],
}
DOTS = ['c', 'C', 'd']


def stamp_eyes(canvas, pose: Pose, name: str, *, offset_y: int = 0) -> None:
    left_bitmap, right_bitmap = EYE_STAMPS[name]
    points = eye_screen_points(pose)
    for (x, y, _), bitmap in zip(points, (left_bitmap, right_bitmap), strict=True):
        canvas.bitmap(bitmap, math.floor(x) - 2, math.floor(y) - 2 + offset_y)


def build(
    pose: Pose, props: list[tuple[list[str], int, int]] | None = None, *, eyes: str | None = None
) -> list[str]:
    """One emote frame: the owl facing the viewer, optional eye stamps, then props, then outline."""
    if eyes is not None:
        pose = pose.model_copy(update={'eye_mode': 'stamp'})
    canvas = draw_owl('s', pose, finalize=False)
    if eyes is not None:
        stamp_eyes(canvas, pose, eyes)
    for bitmap, x, y in props or []:
        canvas.bitmap(bitmap, x, y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def wave(index: int, count: int) -> float:
    return math.sin(2.0 * math.pi * index / count)
