"""Patch emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.patch.owl import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 8

# Custom filament shapes, beside the owl's own. 'O P Q' orange, other glyphs are literal palette
# colors.
EYE_SHAPES: Final = {
    **EYE_GLYPHS,
    'sad': ['.O.', 'OPO', 'O.O', 'OQO', '.O.'],  # a drooping, wet "o"
    'one_based': ['.P.', 'OO.', '.O.', '.O.', 'OOO'],  # a 1 with a base serif
    'sad_small': ['...', '...', '.O.', 'OPO', '.O.'],
    'glare_left': ['uU.', '.uU', '.PQ', '.O.', '...'],  # slants down toward the beak
    'glare_right': ['.Uu', 'Uu.', 'QP.', '.O.', '...'],
    'glare_hot_left': ['Wu.', '.uU', '.Qu', '.O.', '...'],
    'glare_hot_right': ['.uW', 'Uu.', 'uQ.', '.O.', '...'],
}


def stamp(canvas: Canvas, *, pattern: list[str], x: int, y: int) -> None:
    """Stamp a bitmap of glyphs with its top-left at (x, y)."""
    canvas.bitmap(rows=pattern, x=x, y=y)


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Outline the canvas and return its rows.

    Returns:
        The frame's rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


# A tear bead falls for this many steps, then splashes for one
TEAR_FALL_STEPS: Final = 6
SOB_FLAT_FRAMES: Final = frozenset({3, 7})


# ----------------------------------------------------------------------------------------
# Sad: eyes sag, lids droop, head hangs, tufts fall, tears roll down both cheeks.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[Frame]:
    """Eyes sag, lids droop, the head hangs, the tufts fall and tears roll down both cheeks.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        flat = index in SOB_FLAT_FRAMES
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1,
            eye_left='flat' if flat else 'sine_low',
            eye_right='flat' if flat else 'sine_low',
            eye_lid=0.45 if flat else 0.25,
            tuft_lift=-2.0,
            glow=0.2,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % 8
            if progress < TEAR_FALL_STEPS:
                tear_y = 11 + progress
                canvas.paint(x=side_x, y=tear_y, glyph='p')
                canvas.paint(x=side_x, y=tear_y + 1, glyph='p')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='q')
            elif progress == TEAR_FALL_STEPS:
                canvas.paint(x=side_x - 1, y=17, glyph='q')
                canvas.paint(x=side_x + 1, y=17, glyph='q')
        # a little blue puddle forming under the owl is the shadow: leave it alone
        frames.append(finish(canvas, pose))
    return frames


# Steam puffs rise for this many steps, hot (pale) for the first of them; the column the puffs
# drift toward
PUFF_STEPS: Final = 5
PUFF_HOT_STEPS: Final = 3
CENTER_COLUMN: Final = 16
ANGER_MARKS: Final = {
    1: ['u.u', '.u.', 'u.u'],
    2: ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'],
}
BEAK_OPEN_FRAMES: Final = frozenset({2, 3, 6, 7})


# ----------------------------------------------------------------------------------------
# Angry: red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Stamp the anger vein at its size (0 none, 1 small, 2 large)."""
    if size in ANGER_MARKS:
        stamp(canvas, pattern=ANGER_MARKS[size], x=x, y=y)


def emote_angry() -> list[Frame]:
    """Red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_x=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            head_offset_y=0,
            eye_left='glare_hot_left' if hot else 'glare_left',
            eye_right='glare_hot_right' if hot else 'glare_right',
            eye_lid=0.0,
            beak_open=1 if index in BEAK_OPEN_FRAMES else 0,
            tuft_lift=2.0,
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        anger_vein(canvas, x=25, y=1, size=veins[index])
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < PUFF_STEPS:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='P' if step < PUFF_HOT_STEPS else 'R')
                drift = 1 if puff_x < CENTER_COLUMN else -1
                canvas.paint(x=puff_x + drift, y=puff_y + 1, glyph='R')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ccc', '.c.', 'ccc']
BIG_Z: Final = ['cccc', '..c.', '.c..', 'cccc']
# A lid at least this far down closes the eyes; a Z this far along has grown big
EYES_CLOSED: Final = 0.85
BIG_Z_FROM: Final = 4
# The head has nodded low past this many pixels
NOD_LOW: Final = 1
DEEP_BREATH_FRAMES: Final = frozenset({3, 4, 5})


def emote_sleepy() -> list[Frame]:
    """Eyes droop to slits, the head bobs and jerks up, Z's float into the corner.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= EYES_CLOSED
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='flat' if closed else 'sine_slow',
            eye_right='flat' if closed else 'sine_slow',
            eye_lid=0.0 if closed else lids[index],
            tuft_lift=-1.0 - (nods[index] > NOD_LOW),
            glow=0.2,
            gem=0.25 + 0.15 * (index in DEEP_BREATH_FRAMES),
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        # Z's drift up and right and grow; two of them in flight at once
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= BIG_Z_FROM
            pattern = BIG_Z if big else SMALL_Z
            stamp(
                canvas,
                pattern=pattern,
                x=25 + min(step, 7) // 3,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): numerals cycle in the eyes, the eyes glance up and
# around, the chest rune pulses and a comet of cyan sparks orbits it, dots count up.
# ----------------------------------------------------------------------------------------
NUMERALS: Final = ('open',) * 8
GLANCE_AZIMUTH: Final = (-14.0, -7.0, 0.0, 7.0, 14.0, 7.0, 0.0, -7.0)
GLANCE_ELEVATION: Final = (10.0, 14.0, 16.0, 14.0, 10.0, 6.0, 4.0, 6.0)
ORBIT_CENTER: Final = (16.0, 21.0)
ORBIT_RADIUS: Final = (5.0, 3.5)
# The loading dots count 1, 2, 3, then blank, a step every two frames
LOADING_DOT_STEPS: Final = 4


def orbit_position(step: float) -> tuple[int, int]:
    """Return the pixel a spark of the comet occupies at an orbit step.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Numerals cycle in the eyes, the eyes glance around, the chest rune pulses, dots count up.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_offset_x=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            head_turn=0.0,
            eye_left=NUMERALS[index],
            eye_right=NUMERALS[index],
            eye_look_azimuth=GLANCE_AZIMUTH[index],
            eye_look_elevation=GLANCE_ELEVATION[index],
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        # comet of sparks circling the rune: cyan head, blue tail (dark enough to read on the belly)
        for trail, glyph in ((0, 'c'), (1, 'n'), (2, 'K')):
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
        # loading dots top right: count 1, 2, 3, then blank
        dots = (index // 2) % LOADING_DOT_STEPS
        for dot_index in range(dots):
            stamp(canvas, pattern=['cc', 'cd'], x=24 + dot_index * 3, y=1)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF: Final = ['.OOO.', 'OdddO', 'OdddO', '.OdO.', '..y..', '..Y..']
BULB_FLICKER: Final = ['.OOO.', 'OVvVO', 'OVvVO', '.OVO.', '..y..', '..Y..']
BULB_ON: Final = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT: Final = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']
# The idea's rays: from the first level the near rays show, at the second the far ones too
RAYS_FAR: Final = 2
# The frame the idea strikes: the body jumps
IDEA_JUMP_FRAME: Final = 3
IDEA_LIFT_FRAMES: Final = frozenset({3, 4, 5})
IDEA_GLANCE_FRAMES: Final = frozenset({1, 2})


def emote_idea() -> list[Frame]:
    """A glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('sine', 'sine', 'dot', 'bang', 'star', 'star', 'star', 'sine_fast')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == IDEA_JUMP_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if index in IDEA_LIFT_FRAMES else 0,
            eye_look_elevation=-6.0 if index in IDEA_GLANCE_FRAMES else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=2.0 if index in IDEA_LIFT_FRAMES else 0.0,
            glow=0.5 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, pattern=bulb, x=25, y=2)
        if rays[index] >= 1:
            canvas.paint(x=27, y=0, glyph='v')
            canvas.paint(x=24, y=3, glyph='v')
            canvas.paint(x=31, y=3, glyph='v')
        if rays[index] == RAYS_FAR:
            canvas.paint(x=25, y=0, glyph='V')
            canvas.paint(x=29, y=0, glyph='V')
            canvas.paint(x=24, y=6, glyph='V')
            canvas.paint(x=31, y=6, glyph='V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[Animation]:
    """Return the set B emotes.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', FRAME_INTERVAL, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
