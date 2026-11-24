"""Ogham emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.ogham.owl import (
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
# Sad: a tear rolls for this many frames (bright for the first), then splashes for one frame
TEAR_ROLL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2
# Angry: a steam puff rises for this many frames (bright for the first); puffs left of this
# column drift right, the others left
STEAM_FRAMES: Final = 5
STEAM_BRIGHT_FRAMES: Final = 3
STEAM_CENTER_COLUMN: Final = 16
# Sleepy: a lid this closed shuts the eyes; from this step of a Z's cycle it is the big one
CLOSED_LID: Final = 0.85
BIG_Z_FROM_STEP: Final = 4
# Thinking: the numerals swap on this phase of a four-frame cycle
NUMERAL_SWAP_PHASE: Final = 2
# Idea: the frame the bulb comes on, and the ray count of the brightest frames
BULB_ON_FRAME: Final = 3
FULL_RAYS: Final = 2

# New colors, only the glyphs reserved for emotes_b in MODEL.md.
PALETTE_EXTENSION: Final = {
    'u': (255, 64, 32),  # anger red
    'U': (168, 24, 12),  # anger dark red
    'v': (255, 228, 90),  # bulb filament yellow
    'V': (214, 150, 28),  # bulb amber shade
    'W': (255, 251, 214),  # bulb white-hot
}

# Custom filament shapes. 'O P Q' orange, other glyphs are literal palette colors.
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


def stamp(canvas: Canvas, pattern: list[str], *, x: int, y: int) -> None:
    """Stamp a pattern of glyphs with its top-left at (x, y); '.' is transparent."""
    canvas.bitmap(rows=pattern, x=x, y=y)


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Outline the canvas and return its rows.

    Returns:
        The frame's rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: eyes sag, lids droop, head hangs, tufts fall, tears roll down both cheeks.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[Frame]:
    """Sad: heavy lids, a sob, tears rolling down both cheeks.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    sob = (0, 1, 1, 0, 1, 1, 0, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1 + sob[index] * 0,
            body_offset_y=sob[index] * 0,
            eye_left='sine_low' if index not in {3, 7} else 'flat',
            eye_right='sine_low' if index not in {3, 7} else 'flat',
            eye_lid=0.25 if index not in {3, 7} else 0.45,
            tuft_lift=-2.0,
            glow=0.2,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % 8
            if progress < TEAR_ROLL_FRAMES:
                tear_y = 11 + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='G' if progress < TEAR_BRIGHT_FRAMES else 'g'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='g')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='h')
            elif progress == TEAR_ROLL_FRAMES:
                canvas.paint(x=side_x - 1, y=17, glyph='h')
                canvas.paint(x=side_x + 1, y=17, glyph='h')
        # a little blue puddle forming under the owl is the shadow: leave it alone
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Stamp the pulsing anger vein: none, a small one (size 1) or a big one."""
    if size == 0:
        return
    if size == 1:
        stamp(canvas, pattern=['u.u', '.u.', 'u.u'], x=x, y=y)
    else:
        stamp(canvas, pattern=['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'][:5], x=x, y=y)


def emote_angry() -> list[Frame]:
    """Angry: a steep brow, trembling, a pulsing anger vein, steam.

    Returns:
        The eight frames.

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
            beak_open=1 if index in {2, 3, 6, 7} else 0,
            tuft_lift=2.0,
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        anger_vein(canvas, x=26, y=1, size=veins[index])
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < STEAM_FRAMES:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='g' if step < STEAM_BRIGHT_FRAMES else 'd')
                canvas.paint(
                    x=puff_x + (1 if puff_x < STEAM_CENTER_COLUMN else -1), y=puff_y + 1, glyph='d'
                )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ggg', '.g.', 'ggg']
BIG_Z: Final = ['gggg', '..g.', '.g..', 'gggg']


def emote_sleepy() -> list[Frame]:
    """Sleepy: eyes droop to slits, the head bobs and jerks up, Z's float into the corner.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= CLOSED_LID
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='flat' if closed else 'sine_slow',
            eye_right='flat' if closed else 'sine_slow',
            eye_lid=0.0 if closed else lids[index],
            tuft_lift=-1.0 - (nods[index] > 1),
            glow=0.2,
            gem=0.25 + 0.15 * (index in {3, 4, 5}),
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        # Z's drift up and right and grow; two of them in flight at once
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= BIG_Z_FROM_STEP
            pattern = BIG_Z if big else SMALL_Z
            stamp(
                canvas,
                pattern=pattern,
                x=26 + min(step, 7) // 4,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): numerals cycle in the eyes, the eyes glance up and
# around, the chest rune pulses and a comet of cyan sparks orbits it, dots count up.
# ----------------------------------------------------------------------------------------
NUMERALS: Final = ('open', 'ring', 'low', 'bar', 'plus', 'star', 'ring', 'open')
READING: Final = (-1, 0, 1, 2, 3, 4, 5, 5)  # the stroke the eyes are 'reading', bottom to top
ORBIT_CENTER: Final = (16.0, 21.0)
ORBIT_RADIUS: Final = (5.0, 3.5)


def orbit_position(step: float) -> tuple[int, int]:
    """Return where the thought sparkle is on its orbit around the head after ``step`` of 8.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Thinking: the eyes glance around and numerals orbit the head while the strokes are read.

    Returns:
        The eight frames.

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
            eye_right=NUMERALS[(index + 3) % 8]
            if index % 4 == NUMERAL_SWAP_PHASE
            else NUMERALS[index],
            eye_look_azimuth=0.0,
            eye_look_elevation=0.0,
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
            reading=READING[index],
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        # loading dots top right: count 1, 2, 3, then blank
        dots = (index // 2) % 4
        for dot_index in range(dots):
            stamp(canvas, pattern=['c', 'd'], x=25 + dot_index * 2, y=1)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF: Final = ['.ggg.', 'gdddg', 'gdddg', '.gdg.', '..y..', '..Y..']
BULB_FLICKER: Final = ['.ggg.', 'gVvVg', 'gVvVg', '.gVg.', '..y..', '..Y..']
BULB_ON: Final = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT: Final = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']


def emote_idea() -> list[Frame]:
    """Idea: a light bulb flickers on over the head and shines.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('sine', 'sine', 'dot', 'bang', 'star', 'star', 'star', 'sine_fast')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == BULB_ON_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if index in {3, 4, 5} else 0,
            eye_look_elevation=-6.0 if index in {1, 2} else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=2.0 if index in {3, 4, 5} else 0.0,
            glow=0.5 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, pattern=bulb, x=26, y=2)
        if rays[index] >= 1:
            canvas.paint(x=28, y=0, glyph='v')
            canvas.paint(x=25, y=3, glyph='v')
            canvas.paint(x=31, y=3, glyph='v')
        if rays[index] == FULL_RAYS:
            canvas.paint(x=26, y=0, glyph='V')
            canvas.paint(x=30, y=0, glyph='V')
            canvas.paint(x=25, y=6, glyph='V')
            canvas.paint(x=31, y=6, glyph='V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[Animation]:
    """Return the five emotes of part B.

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
