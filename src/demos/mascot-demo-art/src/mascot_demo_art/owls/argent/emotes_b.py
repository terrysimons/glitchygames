"""Argent emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.argent.owl import (
    EYE_GLYPHS,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.argent.owl import Canvas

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

# The shapes the base owl has, and filament shapes of this module's own. 'O P Q' orange, other
# glyphs are literal palette colors.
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

# Frames of the sad and sleepy emotes that differ from the rest
SAD_FLAT_FRAMES: Final = frozenset({3, 7})
SAD_TEAR_FALL_FRAMES: Final = 6
SAD_TEAR_BRIGHT_FRAMES: Final = 2
SAD_TEAR_SPLASH_FRAME: Final = 6
ANGRY_BEAK_FRAMES: Final = frozenset({2, 3, 6, 7})
ANGRY_STEAM_FRAMES: Final = 5
ANGRY_STEAM_BRIGHT_FRAMES: Final = 3
ANGRY_SMALL_VEIN: Final = 1
ANGRY_MIDDLE_COLUMN: Final = 16
SLEEPY_CLOSED_LID: Final = 0.85
SLEEPY_BIG_Z_FROM: Final = 4
SLEEPY_NOD_DEEP: Final = 1
SLEEPY_PEAK_FRAMES: Final = frozenset({3, 4, 5})
SLEEPY_Z_DRIFT: Final = 3
SLEEPY_Z_MAXIMUM_STEP: Final = 7
THINKING_NUMERAL_SKIP: Final = 3
THINKING_SPLIT_PERIOD: Final = 4
THINKING_SPLIT_FRAME: Final = 2
IDEA_RAYS_FIRST: Final = 1
IDEA_RAYS_ALL: Final = 2
IDEA_LIFT_FRAMES: Final = frozenset({3, 4, 5})
IDEA_GLANCE_FRAMES: Final = frozenset({1, 2})
IDEA_JUMP_FRAME: Final = 3
LOADING_DOT_CYCLE: Final = 4


def stamp(canvas: Canvas, *, pattern: list[str], x: int, y: int) -> None:
    """Stamp a prop's bitmap on the canvas."""
    canvas.bitmap(rows=pattern, x=x, y=y)


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Give the canvas its outline, halo and shadow.

    Returns:
        The frame's 32 rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


def start(pose: Pose) -> Canvas:
    """Draw the owl facing the viewer, with this module's eye shapes, ready for props.

    Returns:
        The canvas.

    """
    return draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)


# ----------------------------------------------------------------------------------------
# Sad: eyes sag, lids droop, head hangs, tufts fall, tears roll down both cheeks.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[Frame]:
    """Sagging eyes, drooping lids, a hanging head and a tear rolling down each cheek.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1,
            body_offset_y=0,
            eye_left='sine_low' if index not in SAD_FLAT_FRAMES else 'flat',
            eye_right='sine_low' if index not in SAD_FLAT_FRAMES else 'flat',
            eye_lid=0.25 if index not in SAD_FLAT_FRAMES else 0.45,
            tuft_lift=-2.0,
            glow=0.2,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = start(pose)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % FRAME_COUNT
            if progress < SAD_TEAR_FALL_FRAMES:
                tear_y = 11 + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='G' if progress < SAD_TEAR_BRIGHT_FRAMES else 'g'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='g')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='h')
            elif progress == SAD_TEAR_SPLASH_FRAME:
                canvas.paint(x=side_x - 1, y=17, glyph='h')
                canvas.paint(x=side_x + 1, y=17, glyph='h')
        # a little blue puddle forming under the owl is the shadow: leave it alone
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Stamp the pulsing anger vein (nothing at size 0, a small one at 1, else a big one)."""
    if size == 0:
        return
    if size == ANGRY_SMALL_VEIN:
        stamp(canvas, pattern=['u.u', '.u.', 'u.u'], x=x, y=y)
    else:
        stamp(canvas, pattern=['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'], x=x, y=y)


def emote_angry() -> list[Frame]:
    """A red glare, bristling tufts, trembling, a pulsing anger vein and steam.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            body_offset_x=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            head_offset_y=0,
            eye_left='glare_hot_left' if hot else 'glare_left',
            eye_right='glare_hot_right' if hot else 'glare_right',
            eye_lid=0.0,
            beak_open=1 if index in ANGRY_BEAK_FRAMES else 0,
            tuft_lift=2.0,
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = start(pose)
        anger_vein(canvas, x=25, y=1, size=veins[index])
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % FRAME_COUNT
            if step < ANGRY_STEAM_FRAMES:
                puff_y = 12 - step * 2
                canvas.paint(
                    x=puff_x, y=puff_y, glyph='g' if step < ANGRY_STEAM_BRIGHT_FRAMES else 'd'
                )
                canvas.paint(
                    x=puff_x + (1 if puff_x < ANGRY_MIDDLE_COLUMN else -1), y=puff_y + 1, glyph='d'
                )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ggg', '.g.', 'ggg']
BIG_Z: Final = ['gggg', '..g.', '.g..', 'gggg']


def emote_sleepy() -> list[Frame]:
    """Eyes drooping to slits, the head bobbing and jerking up, Z's floating into the corner.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= SLEEPY_CLOSED_LID
        pose = Pose(
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='flat' if closed else 'sine_slow',
            eye_right='flat' if closed else 'sine_slow',
            eye_lid=0.0 if closed else lids[index],
            tuft_lift=-1.0 - (nods[index] > SLEEPY_NOD_DEEP),
            glow=0.2,
            gem=0.25 + 0.15 * (index in SLEEPY_PEAK_FRAMES),
        )
        canvas = start(pose)
        # Z's drift up and right and grow; two of them in flight at once
        for phase in (0, 4):
            step = (index + phase) % FRAME_COUNT
            big = step >= SLEEPY_BIG_Z_FROM
            pattern = BIG_Z if big else SMALL_Z
            stamp(
                canvas,
                pattern=pattern,
                x=25 + min(step, SLEEPY_Z_MAXIMUM_STEP) // SLEEPY_Z_DRIFT,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): numerals cycle in the eyes, the eyes glance up and
# around, the chest rune pulses and a comet of cyan sparks orbits it, dots count up.
# ----------------------------------------------------------------------------------------
NUMERALS: Final = (
    'sine',
    'square',
    'spike',
    'sine_fast',
    'blip',
    'square_fast',
    'spike_fast',
    'sine_slow',
)
ORBIT_CENTER: Final = (16.0, 21.0)
ORBIT_RADIUS: Final = (5.0, 3.5)


def orbit_position(step: float) -> tuple[int, int]:
    """Return the pixel a spark of the comet circling the chest rune is at.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Numerals cycling in the eyes, a comet of sparks circling the rune, dots counting up.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_offset_x=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            head_turn=0.0,
            eye_left=NUMERALS[index],
            eye_right=(
                NUMERALS[(index + THINKING_NUMERAL_SKIP) % FRAME_COUNT]
                if index % THINKING_SPLIT_PERIOD == THINKING_SPLIT_FRAME
                else NUMERALS[index]
            ),
            eye_look_azimuth=0.0,
            eye_look_elevation=0.0,
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = start(pose)
        # comet of sparks circling the rune: cyan head, blue tail (dark enough to read on the belly)
        for trail, glyph in ((0, 'c'), (1, 'n'), (2, 'K')):
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
        # loading dots top right: count 1, 2, 3, then blank
        dots = (index // 2) % LOADING_DOT_CYCLE
        for dot_index in range(dots):
            stamp(canvas, pattern=['cc', 'cd'], x=24 + dot_index * 3, y=1)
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
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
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
        canvas = start(pose)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, pattern=bulb, x=25, y=2)
        if rays[index] >= IDEA_RAYS_FIRST:
            canvas.paint(x=27, y=0, glyph='v')
            canvas.paint(x=24, y=3, glyph='v')
            canvas.paint(x=31, y=3, glyph='v')
        if rays[index] == IDEA_RAYS_ALL:
            canvas.paint(x=25, y=0, glyph='V')
            canvas.paint(x=29, y=0, glyph='V')
            canvas.paint(x=24, y=6, glyph='V')
            canvas.paint(x=31, y=6, glyph='V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[Animation]:
    """Return the five emotes of this part.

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
