"""Farad emote helpers: eye stamps, floating props and the shared frame builder.

Bitmaps use '.' for transparent. Eye stamps are 5x5 and are centered on a pixel; they replace
the open eyes (the pose uses eye_mode='stamp' so the owl leaves the eye sockets blank).
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.farad.owl import (
    Canvas,
    Pose,
    draw_owl,
    eye_screen_points,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Frame

type EyePair = tuple[list[str], list[str]]  # (left eye, right eye)
type Prop = tuple[list[str], int, int]


def _both(bitmap: list[str]) -> EyePair:
    """Return a symmetric eye stamp for both eyes.

    Returns:
        The same stamp for the left and right eye.

    """
    return bitmap, bitmap


# name: (left eye, right eye); symmetric shapes repeat, directional ones mirror
EYE_STAMPS: Final[dict[str, EyePair]] = {
    'joy': _both(['.....', '..o..', '.o.o.', 'o...o', '.....']),
    'arc': _both(['.....', '.....', 'o...o', '.ooo.', '.....']),
    'line': _both(['.....', '.....', 'ooooo', '.....', '.....']),
    'squeeze': (
        ['o....', '.oo..', '..oo.', '.oo..', 'o....'],
        ['....o', '..oo.', '.oo..', '..oo.', '....o'],
    ),
    'heart': _both(['.h.h.', 'hHhHh', 'hHgHh', '.hHh.', '..h..']),
    'heart_small': _both(['.....', '.h.h.', 'hHHHh', '.hHh.', '..h..']),
    'spiral': _both(['.ooo.', 'o...o', 'o.o.o', 'o.oo.', '.o...']),
    'dot': _both(['.....', '.....', '..o..', '.....', '.....']),
    'zig': _both(['.....', 'o.o.o', '.o.o.', '.....', '.....']),
}

HEART_BIG: Final = ['.hh.hh.', 'hHHhHHh', 'hHgHHHh', '.hHHHh.', '..hHh..', '...h...']
HEART_SMALL: Final = ['.h.h.', 'hHHHh', '.hHh.', '..h..']
HEART_TINY: Final = ['h.h', 'hHh', '.h.']
SPARKLE: Final = ['.r.', 'rWr', '.r.']
SPARKLE_DOT: Final = ['r']
TEAR: Final = ['.q.', 'qQq', '.Q.']
DROP: Final = ['q', 'Q']
QUESTION: Final = ['.sss.', 'sS.sS', '...sS', '..sS.', '..s..', '.....', '..s..']
QUESTION_SMALL: Final = ['sss', 'S.s', '.sS', '...', '.s.']
EXCLAIM: Final = ['cC', 'cC', 'cC', 'c.', 'cC']
ZEE: Final = ['qqq', '..q', '.q.', 'qqq']
ZEE_SMALL: Final = ['qq', '.q', 'qq']
STEAM: Final = ['.p.', 'pPp', '.p.']
STEAM_SMALL: Final = ['p.', '.P']
VEIN: Final = ['u.u', '.u.', 'u.u']
BULB: Final = [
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
# The bulb's rays on alternating frames: (column, row offset from the bulb, glyph)
RAYS: Final = {
    0: [(-2, 1, 'r'), (-3, 4, 'r'), (7, 1, 'r'), (8, 4, 'r'), (3, -2, 'r')],
    1: [(-2, 0, 'r'), (-3, 3, 'r'), (-2, 6, 'r'), (7, 0, 'r'), (8, 3, 'r'), (7, 6, 'r')],
}
DOTS: Final = ['c', 'C', 'd']


def stamp_eyes(canvas: Canvas, *, pose: Pose, name: str, offset_y: int = 0) -> None:
    """Stamp a pair of eye shapes centered on the owl's eyes (facing the viewer)."""
    left_bitmap, right_bitmap = EYE_STAMPS[name]
    points = eye_screen_points(pose)
    for (x, y, _), bitmap in zip(points, (left_bitmap, right_bitmap), strict=True):
        canvas.bitmap(rows=bitmap, x=math.floor(x) - 2, y=math.floor(y) - 2 + offset_y)


def build(pose: Pose, props: list[Prop] | None = None, *, eyes: str | None = None) -> Frame:
    """One emote frame: the owl facing the viewer, optional eye stamps, then props, then outline.

    Returns:
        The frame's rows.

    """
    if eyes is not None:
        pose = pose.model_copy(update={'eye_mode': 'stamp'})
    canvas = draw_owl('s', pose, finalize=False)
    if eyes is not None:
        stamp_eyes(canvas, pose=pose, name=eyes)
    for bitmap, x, y in props or []:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def wave(index: int, count: int) -> float:
    """Return a sine wave over ``count`` frames at frame ``index``.

    Returns:
        The wave's height, -1..1.

    """
    return math.sin(2.0 * math.pi * index / count)
