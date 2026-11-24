"""Wyrd emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 6..26, y 3..20) and are drawn before finalize_canvas so they get the outline, except
the weave in emote_thinking, which is laid over the finished chest.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.wyrd.owl import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_COUNT: Final = 8

# Reserved glyphs for this module: r s T u U v V w
PALETTE_EXTENSION: Final = {
    'u': (255, 70, 40),  # anger red
    'U': (160, 26, 20),  # anger dark red
    'v': (255, 232, 120),  # bulb glow
    'V': (214, 160, 40),  # bulb amber shade
    'w': (255, 252, 226),  # bulb white-hot
}

# The eye shapes the owl's own set holds plus this module's (the owl's set is never changed)
EYE_SHAPES: Final = {
    **EYE_GLYPHS,
    'sad_wet': ['000', 'Y0Y', 'pYp'],
    'glare_left': ['uu.', 'YuU', '.Y.'],  # red brow slanting down toward the beak
    'glare_right': ['.uu', 'UuY', '.Y.'],
    'glare_hot_left': ['uw.', 'YuU', '.Y.'],
    'glare_hot_right': ['.wu', 'UuY', '.Y.'],
    'look': ['yYy', 'Y0Y', 'yYy'],
}
# Sad: frames in which the eyes are wet; a tear falls this many frames, splashes on the next
WET_FRAMES: Final = frozenset({2, 3, 6})
TEAR_FALL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2
# Angry: the vein's two sizes, frames with the beak open, and the steam
SMALL_VEIN: Final = 1
LARGE_VEIN: Final = 2
BEAK_OPEN_FRAMES: Final = frozenset({2, 3, 6, 7})
STEAM_FRAMES: Final = 5
STEAM_BRIGHT_FRAMES: Final = 3
CENTER_COLUMN: Final = 16
# Sleepy: a Z of the larger kind from this step of its drift
BIG_Z_STEP: Final = 4
LAST_STEP: Final = 7
GLOWING_GEM_FRAMES: Final = frozenset({3, 4, 5})
# Thinking: the last frame's shuttle is gone
LAST_FRAME: Final = 7
# Idea: the frame the bulb flickers on, frames of a raised head, and the rays' brightest level
SURPRISE_FRAME: Final = 3
RAISED_HEAD_FRAMES: Final = frozenset({3, 4, 5})
LOOKING_UP_FRAMES: Final = frozenset({1, 2})
FULL_RAYS: Final = 2


def stamp(canvas: Canvas, *, pattern: list[str], x: int, y: int) -> None:
    """Stamp a bitmap onto the canvas, top-left at (x, y)."""
    canvas.bitmap(rows=pattern, x=x, y=y)


def finish(canvas: Canvas, pose: Pose) -> list[str]:
    """Finalize the canvas (outline, halo, threads, shadow).

    Returns:
        The frame's rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: heavy lids, head hangs, threads droop, tears roll down both cheeks.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[Frame]:
    """Return the sad emote's frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        wet = index in WET_FRAMES
        pose = Pose(
            thread_phase=index / 16.0,
            tail_phase=index / 16.0,
            tail_sway=0.4,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1,
            eye_left='sad_wet' if wet else 'sad',
            eye_right='sad_wet' if wet else 'sad',
            eye_look_elevation=-4.0,
            head_nod=-4.0,
            glow=0.1,
            gem=0.2 + 0.1 * (index % 2),
            thread=0.6,
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        for side_x, phase in ((11, 0), (21, 3)):
            progress = (index + phase) % 8
            if progress < TEAR_FALL_FRAMES:
                tear_y = 13 + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='G' if progress < TEAR_BRIGHT_FRAMES else 'g'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='g')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='c')
            elif progress == TEAR_FALL_FRAMES:
                canvas.paint(x=side_x - 1, y=19, glyph='c')
                canvas.paint(x=side_x + 1, y=19, glyph='c')
        frames.append(finish(canvas, pose=pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, trembling, threads whipping, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Stamp the anger vein (size 1 small, 2 large) with its top-left at (x, y)."""
    if size == SMALL_VEIN:
        stamp(canvas, pattern=['u.u', '.u.', 'u.u'], x=x, y=y)
    elif size == LARGE_VEIN:
        stamp(canvas, pattern=['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'], x=x, y=y)


def emote_angry() -> list[Frame]:
    """Return the angry emote's frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            thread_phase=index / 4.0,
            tail_phase=index / 4.0,
            tail_sway=2.0,
            body_offset_x=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            eye_left='glare_hot_left' if hot else 'glare_left',
            eye_right='glare_hot_right' if hot else 'glare_right',
            beak_open=1 if index in BEAK_OPEN_FRAMES else 0,
            glow=0.8 if hot else 0.5,
            gem=0.9 if hot else 0.6,
            thread=1.5,
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        anger_vein(canvas, x=24, y=1, size=veins[index])
        for puff_x, phase in ((3, 0), (27, 4)):
            step = (index + phase) % 8
            if step < STEAM_FRAMES:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='g' if step < STEAM_BRIGHT_FRAMES else 'd')
                canvas.paint(
                    x=puff_x + (1 if puff_x < CENTER_COLUMN else -1), y=puff_y + 1, glyph='d'
                )
        frames.append(finish(canvas, pose=pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: lids drop, the head nods and jerks up, gold Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z = ['PPP', '.O.', 'PPP']
BIG_Z = ['PPPP', '..O.', '.O..', 'PPPP']


def emote_sleepy() -> list[Frame]:
    """Return the sleepy emote's frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    eyes = ('sleepy', 'sleepy', 'slit', 'closed', 'closed', 'closed', 'slit', 'sleepy')
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            thread_phase=index / 16.0,
            tail_phase=index / 16.0,
            tail_sway=0.3,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            head_nod=-3.0 * (nods[index] > 0),
            eye_left=eyes[index],
            eye_right=eyes[index],
            glow=0.1,
            gem=0.25 + 0.15 * (index in GLOWING_GEM_FRAMES),
            thread=0.5,
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= BIG_Z_STEP
            pattern = BIG_Z if big else SMALL_Z
            stamp(
                canvas,
                pattern=pattern,
                x=24 + min(step, LAST_STEP) // BIG_Z_STEP,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose=pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): Wyrd weaves. The wingtip threads draw into a swatch of
# cloth on the belly that fills from left to right (loading), a shuttle of white-hot light runs
# along the weft, the eyes glance up and around, and loading dots count up.
# ----------------------------------------------------------------------------------------
WEAVE_LEFT, WEAVE_TOP, WEAVE_COLUMNS, WEAVE_ROWS = 11, 23, 10, 4


def lay_weave(canvas: Canvas, *, columns: int, shuttle_column: int) -> None:
    """Lay the first ``columns`` columns of woven cloth on the belly, with the shuttle in one."""
    for column in range(WEAVE_COLUMNS):
        for row in range(WEAVE_ROWS):
            x, y = WEAVE_LEFT + column, WEAVE_TOP + row
            if column < columns:
                canvas.paint(x=x, y=y, glyph='O' if (column + row) % 2 == 0 else 'R')
            elif column == columns and row == 0:
                canvas.paint(x=x, y=y, glyph='S')
    if 0 <= shuttle_column < WEAVE_COLUMNS:
        for row in range(WEAVE_ROWS):
            canvas.paint(
                x=WEAVE_LEFT + shuttle_column, y=WEAVE_TOP + row, glyph='Q' if row % 2 == 0 else 'P'
            )


def emote_thinking() -> list[Frame]:
    """Return the thinking emote's frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    looks = ((-10, 8), (0, 10), (10, 8), (10, 0), (0, 6), (-10, 6), (-10, 0), (0, 0))
    columns = (1, 2, 4, 5, 7, 8, 10, 10)
    for index in range(FRAME_COUNT):
        azimuth, elevation = looks[index]
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            tail_sway=0.6,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_turn=azimuth * 0.5,
            eye_left='look',
            eye_right='look',
            eye_look_azimuth=azimuth,
            eye_look_elevation=elevation,
            glow=0.3 + 0.3 * math.sin(index / 8.0 * math.pi) ** 2,
            gem=0.5 + 0.5 * (index % 2),
            thread=1.0,
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        dots = (index // 2) % 4
        for dot_index in range(dots):
            stamp(canvas, pattern=['cc', 'cd'], x=22 + dot_index * 3, y=0)
        finalize_canvas(canvas, pose)
        lay_weave(
            canvas,
            columns=columns[index],
            shuttle_column=columns[index] - 1 if index < LAST_FRAME else -1,
        )
        frames.append(canvas.rows())
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF = ['.ggg.', 'gdddg', 'gdddg', '.gdg.', '..8..', '..7..']
BULB_FLICKER = ['.ggg.', 'gVvVg', 'gVvVg', '.gVg.', '..8..', '..7..']
BULB_ON = ['.vvv.', 'vwvvV', 'vvvvV', '.vvV.', '..8..', '..7..']
BULB_BRIGHT = ['.vwv.', 'vwwvV', 'vwvvV', '.vvV.', '..9..', '..7..']


def emote_idea() -> list[Frame]:
    """Return the idea emote's frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'open', 'wide', 'wide', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == SURPRISE_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if index in RAISED_HEAD_FRAMES else 0,
            eye_look_elevation=-6.0 if index in LOOKING_UP_FRAMES else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            glow=0.3 + 0.2 * rays[index],
            gem=0.5 + 0.25 * rays[index],
            thread=1.0 + 0.3 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, pattern=bulb, x=25, y=2)
        if rays[index] >= 1:
            canvas.paint(x=27, y=0, glyph='v')
            canvas.paint(x=24, y=3, glyph='v')
            canvas.paint(x=29, y=3, glyph='v')
        if rays[index] == FULL_RAYS:
            canvas.paint(x=25, y=0, glyph='V')
            canvas.paint(x=29, y=0, glyph='V')
            canvas.paint(x=24, y=6, glyph='V')
            canvas.paint(x=29, y=6, glyph='V')
        frames.append(finish(canvas, pose=pose))
    return frames


def animations() -> list[Animation]:
    """Return the five emote animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_sad', 0.22, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.26, emote_sleepy()),
        ('emote_thinking', 0.17, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
