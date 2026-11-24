"""Hex emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.hex.owl import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_hex_digit,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 8

# New colors, only the glyphs reserved for emotes_b in MODEL.md.
PALETTE_EXTENSION: Final = {
    'u': (255, 64, 32),  # anger red
    'U': (168, 24, 12),  # anger dark red
    'v': (255, 228, 90),  # bulb filament yellow
    'V': (214, 150, 28),  # bulb amber shade
    'W': (255, 251, 214),  # bulb white-hot
}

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


def start_canvas(pose: Pose) -> Canvas:
    """Draw the owl facing the viewer, unfinished, so a frame can add its props first.

    Returns:
        The canvas.

    """
    return draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)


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
# Frames in which the screens flatten and the lids drop further
SAD_FLAT_FRAMES: Final = frozenset({3, 7})
# A tear bead falls for this many frames, is brightest for the first, then splashes for one
TEAR_FALL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2
TEAR_START_Y: Final = 11
TEAR_SPLASH_Y: Final = 17


def emote_sad() -> list[Frame]:
    """Return the sad frames: tears roll down both cheeks.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        flat = index in SAD_FLAT_FRAMES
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
        canvas = start_canvas(pose)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % FRAME_COUNT
            if progress < TEAR_FALL_FRAMES:
                tear_y = TEAR_START_Y + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='G' if progress < TEAR_BRIGHT_FRAMES else 'g'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='g')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='h')
            elif progress == TEAR_FALL_FRAMES:
                canvas.paint(x=side_x - 1, y=TEAR_SPLASH_Y, glyph='h')
                canvas.paint(x=side_x + 1, y=TEAR_SPLASH_Y, glyph='h')
        # a little blue puddle forming under the owl is the shadow: leave it alone
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
# Frames in which the owl curses (two dead hex digits spat to the left)
CURSE_FRAMES: Final = frozenset({1, 2, 5, 6})
# Frames in which the beak is open
SHOUT_FRAMES: Final = frozenset({2, 3, 6, 7})
# Steam rises for this many frames; it is pale for the first of them
STEAM_FRAMES: Final = 5
STEAM_PALE_FRAMES: Final = 3
# A puff to the left of this column drifts right, one to its right drifts left
STEAM_MIDDLE_X: Final = 16
SMALL_VEIN: Final = 1
VEIN_SMALL: Final = ['u.u', '.u.', 'u.u']
VEIN_LARGE: Final = ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu']


def anger_vein(canvas: Canvas, *, cell: tuple[int, int], size: int) -> None:
    """Stamp the anger vein (nothing at size 0, a small one at 1, a large one beyond)."""
    if size == 0:
        return
    canvas.bitmap(rows=VEIN_SMALL if size == SMALL_VEIN else VEIN_LARGE, x=cell[0], y=cell[1])


def emote_angry() -> list[Frame]:
    """Return the angry frames: a red glare, trembling, a vein, steam.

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
            eye_left='glare_hot_left' if hot else 'glare_left',
            eye_right='glare_hot_right' if hot else 'glare_right',
            beak_open=1 if index in SHOUT_FRAMES else 0,
            tuft_lift=2.0,
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = start_canvas(pose)
        anger_vein(canvas, cell=(24, 1), size=veins[index])
        if index in CURSE_FRAMES:
            draw_hex_digit(canvas, digit='D', cell=(2, 2), glyph='u', hot='U')
            draw_hex_digit(canvas, digit='0', cell=(6, 1), glyph='u', hot='U')
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % FRAME_COUNT
            if step < STEAM_FRAMES:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='g' if step < STEAM_PALE_FRAMES else 'd')
                canvas.paint(
                    x=puff_x + (1 if puff_x < STEAM_MIDDLE_X else -1), y=puff_y + 1, glyph='d'
                )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ggg', '.g.', 'ggg']
BIG_Z: Final = ['gggg', '..g.', '.g..', 'gggg']
# A lid this far down (or more) closes the screens to a flat line
CLOSED_LID: Final = 0.85
# The head bobs further down than this: the tuft sags a second pixel
DEEP_NOD: Final = 1
# Frames of the deepest sleep: a dozing digit shows and the chest glows a little
DEEP_SLEEP_FRAMES: Final = frozenset({3, 4, 5})
# A Z is big from this step of its drift
BIG_Z_FROM_STEP: Final = 4
MAXIMUM_Z_STEP: Final = 7
Z_DRIFT_DIVISOR: Final = 3


def emote_sleepy() -> list[Frame]:
    """Return the sleepy frames: slit eyes, a bobbing head, drifting Z's.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= CLOSED_LID
        deep = index in DEEP_SLEEP_FRAMES
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='flat' if closed else 'sine_slow',
            eye_right='flat' if closed else 'sine_slow',
            eye_lid=0.0 if closed else lids[index],
            tuft_lift=-2.0 if nods[index] > DEEP_NOD else -1.0,
            glow=0.2,
            gem=0.25 + (0.15 if deep else 0.0),
        )
        canvas = start_canvas(pose)
        if deep:
            draw_hex_digit(canvas, digit='0', cell=(3, 5), glyph='R', hot='R')  # a dozing digit
        # Z's drift up and right and grow; two of them in flight at once
        for phase in (0, 4):
            step = (index + phase) % FRAME_COUNT
            big = step >= BIG_Z_FROM_STEP
            canvas.bitmap(
                rows=BIG_Z if big else SMALL_Z,
                x=24 + min(step, MAXIMUM_Z_STEP) // Z_DRIFT_DIVISOR,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): numerals cycle in the eyes, the eyes glance up and
# around, the chest rune pulses and a comet of cyan sparks orbits it, dots count up.
# ----------------------------------------------------------------------------------------
NUMERALS: Final = ('0', '1', '8', '7', '3', 'plus', 'x', 'star')
CAST_DIGITS: Final = '0123456789ABCDEF'
ORBIT_CENTER: Final = (16.0, 21.0)
ORBIT_RADIUS: Final = (5.0, 3.5)
# Every fourth frame, from the third, the right eye shows another numeral
GLANCE_PERIOD: Final = 4
GLANCE_FRAME: Final = 2
GLANCE_OFFSET: Final = 3
DIGIT_COUNT: Final = 16


def orbit_position(step: float) -> tuple[int, int]:
    """Return where the comet's head is on its orbit around the chest rune.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Return the thinking frames: cycling numerals, a spark comet, a hex counter.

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
            eye_left=NUMERALS[index],
            eye_right=(
                NUMERALS[(index + GLANCE_OFFSET) % FRAME_COUNT]
                if index % GLANCE_PERIOD == GLANCE_FRAME
                else NUMERALS[index]
            ),
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = start_canvas(pose)
        # comet of sparks circling the rune: cyan head, blue tail (dark enough to read on the belly)
        for trail, glyph in ((0, 'c'), (1, 'n'), (2, 'K')):
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
        # a hex counter top left ticks through digits like a loading readout, and two more
        # digits drift beside the head
        for place, offset in enumerate((0, 4)):
            digit = CAST_DIGITS[(index * 2 + place * 5) % DIGIT_COUNT]
            draw_hex_digit(canvas, digit=digit, cell=(2 + offset, 1))
        digit = CAST_DIGITS[(index * 3 + 7) % DIGIT_COUNT]
        draw_hex_digit(canvas, digit=digit, cell=(26, 2 + index % 3))
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF: Final = ['.ggg.', 'gdddg', 'gdddg', '.gdg.', '..y..', '..Y..']
BULB_FLICKER: Final = ['.ggg.', 'gVvVg', 'gVvVg', '.gVg.', '..y..', '..Y..']
BULB_ON: Final = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT: Final = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']
# The frame the idea strikes: the owl hops up. Digits show from the bulb's frame on
IDEA_FRAME: Final = 3
DIGITS_FROM_FRAME: Final = 4
# Rays: some from the first level, a full burst at the second
FULL_RAYS: Final = 2
# Frames in which the head lifts, and in which the eyes glance up
LIFTED_FRAMES: Final = frozenset({3, 4, 5})
GLANCE_UP_FRAMES: Final = frozenset({1, 2})


def emote_idea() -> list[Frame]:
    """Return the idea frames: a glance up, a flicker, then a lit bulb and star eyes.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('sine', 'sine', 'dot', 'bang', 'star', 'star', 'star', 'sine_fast')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        lifted = index in LIFTED_FRAMES
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == IDEA_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if lifted else 0,
            eye_look_elevation=-6.0 if index in GLANCE_UP_FRAMES else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=2.0 if lifted else 0.0,
            glow=0.5 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = start_canvas(pose)
        bulb = bulbs[index]
        if bulb is not None:
            canvas.bitmap(rows=bulb, x=24, y=2)
        if index >= DIGITS_FROM_FRAME:
            draw_hex_digit(canvas, digit='F' if index % 2 else 'E', cell=(2, 3 + index % 2))
            draw_hex_digit(canvas, digit='1' if index % 2 else 'D', cell=(6, 1 + index % 2))
        if rays[index] >= 1:
            canvas.paint(x=26, y=0, glyph='v')
            canvas.paint(x=23, y=3, glyph='v')
            canvas.paint(x=29, y=3, glyph='v')
        if rays[index] == FULL_RAYS:
            canvas.paint(x=24, y=0, glyph='V')
            canvas.paint(x=28, y=0, glyph='V')
            canvas.paint(x=23, y=6, glyph='V')
            canvas.paint(x=29, y=6, glyph='V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[Animation]:
    """Return the five emote animations of set B.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', FRAME_INTERVAL, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
