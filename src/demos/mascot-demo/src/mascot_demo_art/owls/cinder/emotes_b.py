"""Cinder emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.cinder.owl import (
    EYE_GLYPHS,
    KEY,
    SIZE,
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
    'v': (255, 228, 90),  # bulb filament yellow
    'V': (214, 150, 28),  # bulb amber shade
    'W': (255, 251, 214),  # bulb white-hot
}

# Custom filament shapes, beside the owl's own. 'O P Q' orange, other glyphs are literal colors.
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
                canvas.paint(x=side_x, y=tear_y, glyph='p')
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
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_emote_owl(pose)
        anger_vein(canvas, x=25, y=1, size=veins[index])
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < STEAM_RISE_FRAMES:
                puff_y = 12 - step * 2
                # ash-gray smoke
                canvas.paint(x=puff_x, y=puff_y, glyph='S' if step < STEAM_LIGHT_FRAMES else '9')
                canvas.paint(x=puff_x + (1 if puff_x < CENTER_X else -1), y=puff_y + 1, glyph='8')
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
                x=24 + min(step, Z_LAST_STEP) // 3,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): Cinder reboots. It crumbles to ash from the top, then
# re-forms from glowing embers; the eyes cycle, the power ring pulses, a comet of cyan sparks
# orbits it and loading dots count up.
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
# The right eye runs three numerals ahead on this frame of each four
RIGHT_EYE_AHEAD_FRAME: Final = 2
LOADING_DOT: Final = ['cc', 'cd']
# The crumble amount of each frame; the owl re-forms from this frame on
CRUMBLE_AMOUNTS: Final = (0.0, 0.2, 0.45, 0.7, 0.7, 0.45, 0.2, 0.05)
REFORM_FROM_FRAME: Final = 4
# Glyphs that keep burning through the crumble: eyes, flames and the power ring
BURNING_GLYPHS: Final = frozenset('OPQcCd')
# A pixel lets go once the crumble reaches its position (the top rows first); the first 55% of
# that range falls away, the rest turns to ash or embers
NOISE_SHARE: Final = 0.65
HEIGHT_SHARE: Final = 0.35
FALLEN_SHARE: Final = 0.55
# Chances (against the pixel's noise) of each ember or ash glyph, and of a flake leaving it
EMBER_YELLOW_CHANCE: Final = 0.3
EMBER_ORANGE_CHANCE: Final = 0.6
ASH_LIGHT_CHANCE: Final = 0.4
ASH_MID_CHANCE: Final = 0.6
FLAKE_CHANCE: Final = 0.45
FLAKE_ORANGE_CHANCE: Final = 0.5
NOISE_STEPS: Final = 1000


def orbit_position(step: float) -> tuple[int, int]:
    """Return a spark's pixel on its orbit around the chest, eight steps a turn.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def pixel_noise(*, x: int, y: int, salt: int) -> float:
    """Return a stable pseudo-random number 0..1 for a pixel, so a crumble never shimmers.

    Returns:
        The number.

    """
    value = (x * 73856093) ^ (y * 19349663) ^ (salt * 83492791)
    return (value % NOISE_STEPS) / float(NOISE_STEPS)


def _crumbled_glyph(*, x: int, y: int, reforming: bool) -> str:
    """Return what a pixel that let go becomes: an ember (re-forming) or ash (crumbling).

    Returns:
        The glyph.

    """
    if reforming:
        if pixel_noise(x=x, y=y, salt=2) < EMBER_YELLOW_CHANCE:
            return 'P'
        return 'O' if pixel_noise(x=x, y=y, salt=3) < EMBER_ORANGE_CHANCE else 'R'
    if pixel_noise(x=x, y=y, salt=2) < ASH_LIGHT_CHANCE:
        return 'S'
    return '9' if pixel_noise(x=x, y=y, salt=3) < ASH_MID_CHANCE else '8'


def _drop_flake(canvas: Canvas, *, x: int, y: int, amount: float, reforming: bool) -> None:
    """Leave a flake of a fallen pixel: ash falling, or an ember rising back into place."""
    if pixel_noise(x=x, y=y, salt=4) >= FLAKE_CHANCE:
        return
    if reforming:
        flake_y = y - 2 - int(amount * 3)
        flake = 'O' if pixel_noise(x=x, y=y, salt=5) < FLAKE_ORANGE_CHANCE else 'P'
    else:
        flake_y = y + 2 + int(amount * 5)
        flake = 'S'
    canvas.paint(x=x, y=flake_y, glyph=flake, only_empty=True)


def crumble(canvas: Canvas, *, amount: float, reforming: bool) -> None:
    """Turn a share of the owl into ash (crumbling) or glowing embers (re-forming), top first.

    amount 0..1 is how much has let go. Pixels that let go leave the body; some reappear as
    flakes (falling ash, or embers rising back into place). Eyes, props and the outline are not
    touched because this runs before they are drawn.
    """
    if amount <= 0.0:
        return
    solid = [
        (x, y, canvas.get(x=x, y=y)) for x, y in canvas.grid.cells() if canvas.get(x=x, y=y) != KEY
    ]
    for x, y, glyph in solid:
        if glyph in BURNING_GLYPHS:
            continue
        # top rows go first
        position = NOISE_SHARE * pixel_noise(x=x, y=y, salt=1) + HEIGHT_SHARE * (y / (SIZE - 1.0))
        if position >= amount:
            continue
        deep = position < amount * FALLEN_SHARE
        if deep:
            canvas.paint(x=x, y=y, glyph=KEY)
            _drop_flake(canvas, x=x, y=y, amount=amount, reforming=reforming)
        else:
            canvas.paint(x=x, y=y, glyph=_crumbled_glyph(x=x, y=y, reforming=reforming))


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
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = draw_emote_owl(pose)
        # the reboot: crumble to ash over frames 0-3, re-form from glowing embers over frames 4-7
        crumble(canvas, amount=CRUMBLE_AMOUNTS[index], reforming=index >= REFORM_FROM_FRAME)
        # comet of cyan sparks circling the power ring (the reboot loading ring)
        for trail, glyph in ((0, 'C'), (1, 'c'), (2, 'd')):
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
        # loading dots top right: count 1, 2, 3, then blank
        dots = (index // 2) % 4
        for dot_index in range(dots):
            canvas.bitmap(rows=LOADING_DOT, x=24 + dot_index * 3, y=1)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF: Final = ['.ggg.', 'gdddg', 'gdddg', '.gdg.', '..y..', '..Y..']
BULB_FLICKER: Final = ['.ggg.', 'gVvVg', 'gVvVg', '.gVg.', '..y..', '..Y..']
BULB_ON: Final = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT: Final = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']
# The frame the owl jumps, the frames its head lifts and those it glances up
JUMP_FRAME: Final = 3
LIFTED_FRAMES: Final = frozenset({3, 4, 5})
GLANCE_FRAMES: Final = frozenset({1, 2})
BRIGHT_RAYS: Final = 2


def emote_idea() -> list[Frame]:
    """Return the idea frames.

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
        bulb = bulbs[index]
        if bulb is not None:
            canvas.bitmap(rows=bulb, x=25, y=2)
        if rays[index] >= 1:
            canvas.paint(x=27, y=0, glyph='v')
            canvas.paint(x=24, y=3, glyph='v')
            canvas.paint(x=31, y=3, glyph='v')
        if rays[index] == BRIGHT_RAYS:
            canvas.paint(x=25, y=0, glyph='V')
            canvas.paint(x=29, y=0, glyph='V')
            canvas.paint(x=24, y=6, glyph='V')
            canvas.paint(x=31, y=6, glyph='V')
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
