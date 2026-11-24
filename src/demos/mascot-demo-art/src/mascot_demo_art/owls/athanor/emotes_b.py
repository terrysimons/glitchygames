"""Athanor emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.athanor.emotes_a import EYE_SHAPES as EMOTES_A_EYE_SHAPES
from mascot_demo_art.owls.athanor.owl import (
    EYE_GLYPHS,
    KEY,
    Canvas,
    Pose,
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
    'v': (255, 228, 90),  # flame yellow
    'V': (226, 96, 22),  # flame orange-red
    'W': (255, 251, 214),  # flame white-hot
}

# Custom filament shapes, beside the owl's own. 'O P Q' orange, other glyphs are literal palette
# colors. The 'wide' eye is the one emotes_a draws (it replaces the owl's own wherever it is
# imported), so every module that shows it shows the same shape.
EYE_SHAPES: Final = {
    **EYE_GLYPHS,
    'wide': EMOTES_A_EYE_SHAPES['wide'],
    'sad': ['.O.', 'OPO', 'O.O', 'OQO', '.O.'],  # a drooping, wet "o"
    'sad_small': ['...', '...', '.O.', 'OPO', '.O.'],
    'glare_left': ['uU.', '.uU', '.PQ', '.O.', '...'],  # slants down toward the beak
    'glare_right': ['.Uu', 'Uu.', 'QP.', '.O.', '...'],
    'glare_hot_left': ['Wu.', '.uU', '.Qu', '.O.', '...'],
    'glare_hot_right': ['.uW', 'Uu.', 'uQ.', '.O.', '...'],
}


def draw_emote_owl(pose: Pose) -> Canvas:
    """Draw the owl facing the viewer, not yet outlined, so props can be added.

    Returns:
        The canvas.

    """
    return draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Outline the owl and its props and return the frame.

    Returns:
        The frame's rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: eyes sag, lids droop, head hangs, tufts fall, tears roll down both cheeks.
# ----------------------------------------------------------------------------------------
# The frames the trace goes flat; a tear falls for this many frames of each eight, then splashes
SAD_FLAT_FRAMES: Final = frozenset({3, 7})
TEAR_FALL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2


def emote_sad() -> list[Frame]:
    """Return the sad frames.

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
        canvas = draw_emote_owl(pose)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % 8
            if progress < TEAR_FALL_FRAMES:
                tear_y = 11 + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='G' if progress < TEAR_BRIGHT_FRAMES else 'p'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='p')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='q')
            elif progress == TEAR_FALL_FRAMES:
                canvas.paint(x=side_x - 1, y=17, glyph='q')
                canvas.paint(x=side_x + 1, y=17, glyph='q')
        # a little blue puddle forming under the owl is the shadow: leave it alone
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
SMALL_VEIN: Final = ['u.u', '.u.', 'u.u']
BIG_VEIN: Final = ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu']
OPEN_BEAK_FRAMES: Final = frozenset({2, 3, 6, 7})
# Steam: a puff rises for this many frames of each eight, light for the first few
STEAM_RISE_FRAMES: Final = 5
STEAM_LIGHT_FRAMES: Final = 3
CENTER_X: Final = 16


def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Draw the anger vein: none at size 0, small at 1, big beyond."""
    if size == 0:
        return
    canvas.bitmap(rows=SMALL_VEIN if size == 1 else BIG_VEIN, x=x, y=y)


def emote_angry() -> list[Frame]:
    """Return the angry frames.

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
            beak_open=1 if index in OPEN_BEAK_FRAMES else 0,
            tuft_lift=2.0,
            smoke=(index / 8.0) * 2 % 1.0,
            smoke_size=2,
            glow=0.9 if hot else 0.7,
            gem=1.0 if hot else 0.8,
        )
        canvas = draw_emote_owl(pose)
        anger_vein(canvas, x=25, y=1, size=veins[index])
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < STEAM_RISE_FRAMES:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='J' if step < STEAM_LIGHT_FRAMES else 'j')
                canvas.paint(x=puff_x + (1 if puff_x < CENTER_X else -1), y=puff_y + 1, glyph='j')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ggg', '.g.', 'ggg']
BIG_Z: Final = ['gggg', '..g.', '.g..', 'gggg']
# Lids this closed count as asleep; a nod this deep lowers the crest further
ASLEEP_LID: Final = 0.85
DEEP_NOD: Final = 1
DEEP_SLEEP_FRAMES: Final = frozenset({3, 4, 5})
# A Z grows big halfway through its eight-frame flight
BIG_Z_FROM: Final = 4
Z_LAST_STEP: Final = 7


def emote_sleepy() -> list[Frame]:
    """Return the sleepy frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= ASLEEP_LID
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='flat' if closed else 'sine_slow',
            eye_right='flat' if closed else 'sine_slow',
            eye_lid=0.0 if closed else lids[index],
            tuft_lift=-1.0 - (1 if nods[index] > DEEP_NOD else 0),
            glow=0.2,
            gem=0.25 + 0.15 * (1 if index in DEEP_SLEEP_FRAMES else 0),
        )
        canvas = draw_emote_owl(pose)
        # Z's drift up and right and grow; two of them in flight at once
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= BIG_Z_FROM
            pattern = BIG_Z if big else SMALL_Z
            canvas.bitmap(
                rows=pattern,
                x=25 + min(step, Z_LAST_STEP) // 3,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking: stoking the fire. The belly ember swells and fades, sparks rise from the grate,
# smoke curls up from the crown, the eyes shift between coal shapes and the head sways.
# ----------------------------------------------------------------------------------------
NUMERALS: Final = ('open', 'plus', 'x', 'bar', 'spiral', 'star', 'wide', 'half')
SPARK_COLUMNS: Final = (12, 14, 17, 19, 15, 18, 13, 16)
# The right eye runs three numerals ahead on this frame of each four
RIGHT_EYE_AHEAD_FRAME: Final = 2
LOADING_DOT: Final = ['cc', 'cd']
# A spark rises for this many frames of each eight, drifting sideways after the first few
SPARK_RISE_FRAMES: Final = 6
SPARK_DRIFT_FROM: Final = 3
SPARK_GLYPHS: Final = ('P', 'P', 'O', 'O', 'R', 'S')


def draw_sparks(canvas: Canvas, *, index: int) -> None:
    """Draw the sparks leaving the grate: two at once, rising and cooling from yellow to red.

    A spark is painted only on an empty pixel. Every spark the thinking emote's frames place
    lands on the owl's body, so the shipped frames show none (plans/future-work.md, "Assets and
    art"); a canvas with room for them shows them.
    """
    for phase, column_shift in ((0, 0), (4, 4)):
        step = (index + phase) % 8
        if step < SPARK_RISE_FRAMES:
            drift = 0 if step < SPARK_DRIFT_FROM else (1 if column_shift else -1)
            spark_x = SPARK_COLUMNS[(index + column_shift) % 8] + drift
            spark_y = 21 - step * 2
            if canvas.get(x=spark_x, y=spark_y) == KEY:
                canvas.paint(x=spark_x, y=spark_y, glyph=SPARK_GLYPHS[step])


def emote_thinking() -> list[Frame]:
    """Return the thinking frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    for index in range(FRAME_COUNT):
        ahead = index % 4 == RIGHT_EYE_AHEAD_FRAME
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_offset_x=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            eye_left=NUMERALS[index],
            eye_right=NUMERALS[(index + 3) % 8] if ahead else NUMERALS[index],
            tuft_lift=1.0 if index % 2 else 0.0,
            smoke=index / 8.0,
            smoke_size=2,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = draw_emote_owl(pose)
        draw_sparks(canvas, index=index)
        # loading dots top right: count 1, 2, 3, then blank
        dots = (index // 2) % 4
        for dot_index in range(dots):
            canvas.bitmap(rows=LOADING_DOT, x=24 + dot_index * 3, y=1)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a flame roars up beside the head with rays and the eyes
# turn to stars.
# ----------------------------------------------------------------------------------------
FLAME_SPARK: Final = ['.V.', 'VvV', '.V.']
FLAME_SMALL: Final = ['..V..', '.VvV.', '.VvvV', 'VvWvV', '.VVV.']
FLAME_BIG: Final = ['..V...', '.VvV..', '.VvvV.', 'VvWvvV', 'VvWWvV', '.VvvV.', '..VV..']
FLAME_BRIGHT: Final = ['..W...', '.VWV..', '.vWvV.', 'vWWWvV', 'vWWWvV', '.vvvV.', '..VV..']
# The frame the owl jumps, the frames its head lifts and those it glances up
JUMP_FRAME: Final = 3
LIFTED_FRAMES: Final = frozenset({3, 4, 5})
GLANCE_FRAMES: Final = frozenset({1, 2})
BRIGHT_RAYS: Final = 2


def emote_idea() -> list[Frame]:
    """A glance up, a flicker, then a flame roars up beside the head, the belly blazes.

    The eyes flare to stars and sparks fly.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    flames = (
        None,
        FLAME_SPARK,
        FLAME_SMALL,
        FLAME_BIG,
        FLAME_BRIGHT,
        FLAME_BRIGHT,
        FLAME_BIG,
        FLAME_SMALL,
    )
    eyes = ('open', 'open', 'dot', 'bang', 'star', 'star', 'star', 'wide')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        lifted = index in LIFTED_FRAMES
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == JUMP_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if lifted else 0,
            eye_look_elevation=-6.0 if index in GLANCE_FRAMES else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=2.0 if lifted else 0.0,
            glow=0.5 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_emote_owl(pose)
        flame = flames[index]
        if flame is not None:
            canvas.bitmap(rows=flame, x=25, y=3)
        if rays[index] >= 1:
            canvas.paint(x=28, y=0, glyph='v')
            canvas.paint(x=24, y=2, glyph='v')
            canvas.paint(x=31, y=3, glyph='v')
        if rays[index] == BRIGHT_RAYS:
            canvas.paint(x=25, y=0, glyph='V')
            canvas.paint(x=30, y=1, glyph='V')
            canvas.paint(x=24, y=9, glyph='V')
            canvas.paint(x=31, y=8, glyph='V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[Animation]:
    """Return emotes sad, angry, sleepy, thinking and idea.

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
