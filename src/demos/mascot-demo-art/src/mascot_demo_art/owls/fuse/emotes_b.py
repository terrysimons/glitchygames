"""Fuse emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 8..25, y 3..16) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.fuse.owl import Canvas, Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 8


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Outline the owl and its props and return the frame.

    Returns:
        The frame's rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: the wire goes cold and straight, eyes droop, head hangs, tufts fall, tears roll.
# ----------------------------------------------------------------------------------------
SOB_FRAMES: Final = frozenset({3, 7})
# A tear falls for this many frames of each eight, light for the first few, then splashes
TEAR_FALL_FRAMES: Final = 6
TEAR_LIGHT_FRAMES: Final = 2


def emote_sad() -> list[Frame]:
    """Return the sad frames.

    Returns:
        The frames.

    """
    breaths = (0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        sob = index in SOB_FRAMES
        pose = Pose(
            breath=breaths[index],
            head_offset_y=1,
            eye_left='droop',
            eye_right='droop',
            eye_lid=0.25 if sob else 0.0,
            pupil_offset_y=1,
            wire_wiggle=0.0,
            wire_phase=index / 8.0,
            heat=0.15 if sob else 0.05,
            tuft_lift=-2.0,
            glow=0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((11, 0), (21, 3)):
            progress = (index + phase) % 8
            if progress < TEAR_FALL_FRAMES:
                tear_y = 12 + progress
                canvas.paint(x=side_x, y=tear_y, glyph='p' if progress < TEAR_LIGHT_FRAMES else 'q')
                canvas.paint(x=side_x, y=tear_y + 1, glyph='q')
            elif progress == TEAR_FALL_FRAMES:
                canvas.paint(x=side_x - 1, y=19, glyph='q')
                canvas.paint(x=side_x + 1, y=19, glyph='q')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: Fuse is short-tempered. The wire winds up from orange to red, the glass tints hot,
# tufts bristle, the body trembles, an anger vein pulses and steam puffs off the head.
# ----------------------------------------------------------------------------------------
SMALL_VEIN: Final = ['u.u', '.u.', 'u.u']
BIG_VEIN: Final = ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu']
BIG_VEIN_SIZE: Final = 2
OPEN_BEAK_FRAMES: Final = frozenset({3, 4, 5})
# The body trembles and steam puffs above the first heat; the glare turns hot above the second
TREMBLE_HEAT: Final = 0.6
HOT_GLARE_HEAT: Final = 0.8
# Steam: a puff rises for this many frames of each eight, light for the first few
STEAM_RISE_FRAMES: Final = 5
STEAM_LIGHT_FRAMES: Final = 3
CENTER_X: Final = 16


def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Draw the anger vein: none at size 0, small at 1, big at 2."""
    if size == 1:
        canvas.bitmap(rows=SMALL_VEIN, x=x, y=y)
    elif size == BIG_VEIN_SIZE:
        canvas.bitmap(rows=BIG_VEIN, x=x, y=y)


def emote_angry() -> list[Frame]:
    """Return the angry frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (0, 1, 1, 2, 2, 2, 1, 1)
    heats = (0.45, 0.58, 0.72, 0.86, 1.0, 1.0, 0.86, 0.64)
    breaths = (0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)
    for index in range(FRAME_COUNT):
        heat = heats[index]
        hot = heat > HOT_GLARE_HEAT
        trembling = heat > TREMBLE_HEAT
        pose = Pose(
            body_offset_x=shake[index] if trembling else 0,
            breath=breaths[index],
            eye_left='glare_hot' if hot else 'glare',
            eye_right='glare_hot' if hot else 'glare',
            beak_open=1 if index in OPEN_BEAK_FRAMES else 0,
            tuft_lift=2.0,
            wire_phase=index / 4.0,
            wire_wiggle=1.0 + (1 if hot else 0),
            heat=heat,
            glow=0.35 + 0.6 * heat,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, x=25, y=2, size=veins[index])
        # steam puffs rising from the head sides
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < STEAM_RISE_FRAMES and trembling:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='f' if step < STEAM_LIGHT_FRAMES else 'e')
                canvas.paint(x=puff_x + (1 if puff_x < CENTER_X else -1), y=puff_y + 1, glyph='e')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, the wire dims to a faint glow, Zs drift.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['fff', '.f.', 'fff']
BIG_Z: Final = ['ffff', '..f.', '.f..', 'ffff']
# Lids this closed count as asleep; a nod this deep lowers the tufts further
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
    breaths = (0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= ASLEEP_LID
        pose = Pose(
            breath=breaths[index],
            head_offset_y=nods[index],
            eye_left='line' if closed else 'open',
            eye_right='line' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            wire_wiggle=0.0 if closed else 1.0,
            wire_phase=index / 8.0,
            heat=0.12 + 0.1 * (1 if index in DEEP_SLEEP_FRAMES else 0),
            tuft_lift=-1.0 - (1 if nods[index] > DEEP_NOD else 0),
            glow=0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= BIG_Z_FROM
            pattern = BIG_Z if big else SMALL_Z
            canvas.bitmap(
                rows=pattern,
                x=23 + min(step, Z_LAST_STEP) // 3,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): a bright bead runs up the wire over and over like a
# progress bar, the eyes glance up and around, loading dots count up in cyan.
# ----------------------------------------------------------------------------------------
LOADING_DOT: Final = ['cc', 'cd']
# The halo brightens on this frame of each four
THINKING_CYCLE: Final = 4
BRIGHT_HALO_PHASE: Final = 3


def emote_thinking() -> list[Frame]:
    """Return the thinking frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    glances = ((-1, -1), (0, -1), (1, -1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0))
    head_sway = (-1, -1, 0, 1, 1, 1, 0, -1)
    for index in range(FRAME_COUNT):
        glance_x, glance_y = glances[index]
        bright = index % THINKING_CYCLE == BRIGHT_HALO_PHASE
        pose = Pose(
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_offset_x=head_sway[index],
            eye_left='open',
            eye_right='open',
            pupil_offset_x=glance_x,
            pupil_offset_y=glance_y,
            wire_phase=index / 8.0,
            wire_bead=index / 7.0,
            wire_wiggle=0.0,
            heat=0.3,
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.2 + 0.2 * (1 if bright else 0),
        )
        canvas = draw_owl('s', pose, finalize=False)
        dots = (index // 2) % 4
        for dot_index in range(dots):
            canvas.bitmap(rows=LOADING_DOT, x=22 + dot_index * 3, y=2)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then the wire flares white-hot and a bulb lights up with rays.
# ----------------------------------------------------------------------------------------
BULB_OFF: Final = ['.fff.', 'fdddf', 'fdddf', '.fdf.', '..y..', '..Y..']
BULB_FLICKER: Final = ['.fff.', 'fVvVf', 'fVvVf', '.fVf.', '..y..', '..Y..']
BULB_ON: Final = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT: Final = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']
# The frames the head lifts, the eyes glance up and the beak opens
LIFTED_FRAMES: Final = frozenset({3, 4, 5})
GLANCE_FRAMES: Final = frozenset({1, 2})
IDEA_BEAK_FRAMES: Final = frozenset({4, 5})
BRIGHT_RAYS: Final = 2


def emote_idea() -> list[Frame]:
    """Return the idea frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'dot', 'dot', 'wide', 'wide', 'wide', 'open', 'open')
    heats = (0.25, 0.3, 0.5, 1.5, 1.5, 1.5, 0.8, 0.4)
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    breaths = (0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)
    for index in range(FRAME_COUNT):
        lifted = index in LIFTED_FRAMES
        glance = index in GLANCE_FRAMES
        pose = Pose(
            breath=breaths[index],
            head_offset_y=-1 if lifted else 0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            pupil_offset_x=1 if glance else 0,
            pupil_offset_y=-1 if glance else 0,
            wire_phase=index / 8.0,
            tuft_lift=2.0 if lifted else 0.0,
            heat=heats[index],
            glow=0.2 + 0.2 * rays[index],
            beak_open=1 if index in IDEA_BEAK_FRAMES else 0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            canvas.bitmap(rows=bulb, x=25, y=3)
        if rays[index] >= 1:
            canvas.paint(x=27, y=2, glyph='v')
            canvas.paint(x=24, y=5, glyph='v')
            canvas.paint(x=29, y=5, glyph='v')
        if rays[index] == BRIGHT_RAYS:
            canvas.paint(x=25, y=2, glyph='V')
            canvas.paint(x=29, y=2, glyph='V')
            canvas.paint(x=24, y=8, glyph='V')
            canvas.paint(x=29, y=8, glyph='V')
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
