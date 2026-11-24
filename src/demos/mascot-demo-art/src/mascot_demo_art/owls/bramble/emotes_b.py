"""Bramble emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.bramble.owl import Canvas, Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 8

# New colors, only the glyphs reserved for emotes_b.
PALETTE_EXTENSION: Final = {
    'u': (255, 64, 32),  # anger red
    'U': (168, 24, 12),  # anger dark red
    'v': (255, 228, 90),  # bulb filament yellow
    'V': (214, 150, 28),  # bulb amber shade
    'W': (255, 251, 214),  # bulb white-hot
}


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
# Sad: the eyes close on these frames; a tear falls for this many frames, then splashes
SAD_CLOSED_FRAMES: Final = frozenset({3, 7})
TEAR_FALL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2
TEAR_CYCLE: Final = 8


def emote_sad() -> list[Frame]:
    """Eyes sag, lids droop, head hangs, tufts fall, tears roll down both cheeks.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        closed = index in SAD_CLOSED_FRAMES
        pose = Pose(
            tail_phase=index / 8.0,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1,
            eye_left='closed' if closed else 'sad',
            eye_right='closed' if closed else 'sad',
            eye_lid=0.5 if closed else 0.0,
            tuft_lift=-2.0,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % TEAR_CYCLE
            if progress < TEAR_FALL_FRAMES:
                tear_y = 11 + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='G' if progress < TEAR_BRIGHT_FRAMES else 'g'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='g')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='h')
            elif progress == TEAR_FALL_FRAMES:
                canvas.paint(x=side_x - 1, y=17, glyph='h')
                canvas.paint(x=side_x + 1, y=17, glyph='h')
        # a little blue puddle forming under the owl is the shadow: leave it alone
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
# Angry: the beak opens on these frames; a steam puff rises for this many frames
ANGRY_BEAK_FRAMES: Final = frozenset({2, 3, 6, 7})
STEAM_FRAMES: Final = 5
STEAM_DARK_FROM: Final = 3
STEAM_CYCLE: Final = 8
SMALL_VEIN: Final = 1
# Steam leans toward the owl: puffs left of this column lean right, others left
CENTER_COLUMN: Final = 16


def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Stamp the anger vein: none at size 0, a small one at size 1, a large one past it."""
    if size == 0:
        return
    if size == SMALL_VEIN:
        canvas.bitmap(rows=['u.u', '.u.', 'u.u'], x=x, y=y)
    else:
        canvas.bitmap(rows=['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'], x=x, y=y)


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
            tail_phase=index / 8.0,
            body_offset_x=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            head_offset_y=0,
            eye_left='angry',
            eye_right='angry',
            eye_lid=0.0,
            beak_open=1 if index in ANGRY_BEAK_FRAMES else 0,
            tuft_lift=2.0,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, x=25, y=1, size=veins[index])
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % STEAM_CYCLE
            if step < STEAM_FRAMES:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='g' if step < STEAM_DARK_FROM else 'd')
                canvas.paint(
                    x=puff_x + (1 if puff_x < CENTER_COLUMN else -1), y=puff_y + 1, glyph='d'
                )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ggg', '.g.', 'ggg']
BIG_Z: Final = ['gggg', '..g.', '.g..', 'gggg']
# Sleepy: the eyes close from this lid level; a Z grows from this step; the head nods past 1
SLEEPY_CLOSED_LID: Final = 0.85
BIG_Z_FROM: Final = 4
Z_CYCLE: Final = 8
Z_DRIFT_STEPS: Final = 3
Z_MAXIMUM_DRIFT_STEP: Final = 7
LOW_NOD: Final = 1
SLEEPY_BRIGHT_FRAMES: Final = frozenset({3, 4, 5})


def emote_sleepy() -> list[Frame]:
    """Eyes droop to slits, head bobs and jerks up, Z's float into the corner.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= SLEEPY_CLOSED_LID
        pose = Pose(
            tail_phase=index / 8.0,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='closed' if closed else 'open',
            eye_right='closed' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            tuft_lift=-1.0 - (nods[index] > LOW_NOD),
            gem=0.25 + 0.15 * (index in SLEEPY_BRIGHT_FRAMES),
        )
        canvas = draw_owl('s', pose, finalize=False)
        # Z's drift up and right and grow; two of them in flight at once
        for phase in (0, 4):
            step = (index + phase) % Z_CYCLE
            big = step >= BIG_Z_FROM
            canvas.bitmap(
                rows=BIG_Z if big else SMALL_Z,
                x=25 + min(step, Z_MAXIMUM_DRIFT_STEP) // Z_DRIFT_STEPS,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): numerals cycle in the eyes, the eyes glance up and
# around, the chest rune pulses and a comet of cyan sparks orbits it, dots count up.
# ----------------------------------------------------------------------------------------
NUMERALS: Final = ('open', 'pin', 'wide', 'spiral', 'open', 'leaf', 'wide', 'pin')
ORBIT_CENTER: Final = (16.0, 21.0)
ORBIT_RADIUS: Final = (5.0, 3.5)
# The comet: a glyph for the head and each trailing spark
COMET: Final = ((0, 'c'), (1, 'n'), (2, 'K'))
# The loading dots count 1, 2, 3, then blank, a step every two frames
LOADING_DOT_FRAMES: Final = 2
LOADING_DOT_STEPS: Final = 4


def orbit_position(step: float) -> tuple[int, int]:
    """Return where the comet's head is, ``step`` eighths of the way around its orbit.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Numerals cycle in the eyes, a comet of cyan sparks orbits the chest, dots count up.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    for index in range(FRAME_COUNT):
        pose = Pose(
            tail_phase=index / 8.0,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_offset_x=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            head_turn=0.0,
            eye_left=NUMERALS[index],
            eye_right=NUMERALS[index],
            eye_look_azimuth=(-14.0, -14.0, 0.0, 14.0, 14.0, 14.0, 0.0, -14.0)[index],
            eye_look_elevation=10.0,
            mushroom_glow=index % 2 == 0,
            tuft_lift=1.0 if index % 2 else 0.0,
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        # comet of sparks circling the rune: cyan head, blue tail (dark enough to read on the belly)
        for trail, glyph in COMET:
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
        # loading dots top right: count 1, 2, 3, then blank
        dots = (index // LOADING_DOT_FRAMES) % LOADING_DOT_STEPS
        for dot_index in range(dots):
            canvas.bitmap(rows=['cc', 'cd'], x=24 + dot_index * 3, y=1)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF: Final = ['..n..', '.nNn.', '..K..', '.nK..', '..K..', '..K..']  # a closed green bud
BULB_FLICKER: Final = ['..v..', '.vVv.', '..K..', '.nK..', '..K..', '..K..']
BULB_ON: Final = [
    '.vWv.',
    'vWWWv',
    '.vVv.',
    '.nK..',
    '..Kn.',
    '..K..',
]  # the bud opens into a glowing bloom
BULB_BRIGHT: Final = ['vWvWv', 'WWWWW', 'vWvWv', '.nKn.', '..K..', '..K..']
# Idea: the owl rises, its tufts lift and its eyes show stars on these frames
IDEA_RISING_FRAMES: Final = frozenset({3, 4, 5})
IDEA_JUMP_FRAME: Final = 3
IDEA_GLANCE_UP_FRAMES: Final = frozenset({1, 2})
# The rays: one level shows the first three sparks, the brightest also the amber ones
FIRST_RAY_LEVEL: Final = 1
BRIGHT_RAY_LEVEL: Final = 2


def emote_idea() -> list[Frame]:
    """A glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'open', 'pin', 'bang', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        rising = index in IDEA_RISING_FRAMES
        pose = Pose(
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == IDEA_JUMP_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if rising else 0,
            eye_look_elevation=-6.0 if index in IDEA_GLANCE_UP_FRAMES else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=2.0 if rising else 0.0,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            canvas.bitmap(rows=bulb, x=26, y=3)
        if rays[index] >= FIRST_RAY_LEVEL:
            canvas.paint(x=28, y=1, glyph='v')
            canvas.paint(x=25, y=4, glyph='v')
            canvas.paint(x=30, y=10, glyph='v')
        if rays[index] == BRIGHT_RAY_LEVEL:
            canvas.paint(x=26, y=1, glyph='V')
            canvas.paint(x=30, y=1, glyph='V')
            canvas.paint(x=25, y=8, glyph='V')
            canvas.paint(x=30, y=12, glyph='V')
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
