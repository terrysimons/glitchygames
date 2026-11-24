"""Watt emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 5..17) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.drawing.canvas import NEIGHBOR_STEPS
from mascot_demo_art.owls.watt.owl import (
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 8

# Reserved glyphs for this module: u U
PALETTE_EXTENSION: Final = {
    'u': (255, 64, 32),  # anger red
    'U': (168, 24, 12),  # anger dark red
}


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Outline the owl and its props and return the frame.

    Returns:
        The frame's rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: worried brows, drooping lids, head hangs, the bulb dims nearly out, tears roll.
# ----------------------------------------------------------------------------------------
SOB_FRAMES: Final = frozenset({2, 5})
HEAVY_LID_FRAMES: Final = frozenset({3, 7})
# A tear falls for this many frames of each eight, bright for the first few, then splashes
TEAR_FALL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2


def emote_sad() -> list[Frame]:
    """Return the sad frames.

    Returns:
        The frames.

    """
    breaths = (0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            breath=breaths[index],
            head_offset_y=1,
            body_offset_y=1 if index in SOB_FRAMES else 0,
            eye_left='sad',
            eye_right='sad',
            eye_lid=0.5 if index in HEAVY_LID_FRAMES else 0.3,
            brow_tilt=-2,
            brow_raise=0,
            tail_sway=-1.0,
            gem=0.1 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for side_x, phase in ((11, 0), (21, 3)):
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
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: glaring eyes, slammed brows, trembling, an anger vein, steam, a hot orange bulb.
# ----------------------------------------------------------------------------------------
SMALL_VEIN: Final = ['u.u', '.u.', 'u.u']
BIG_VEIN: Final = ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu']
OPEN_BEAK_FRAMES: Final = frozenset({2, 3, 6, 7})
# Steam: a puff rises for this many frames of each eight, light for the first few
STEAM_RISE_FRAMES: Final = 5
STEAM_LIGHT_FRAMES: Final = 3
CENTER_X: Final = 16


def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Draw the anger vein: small at size 1, big otherwise."""
    canvas.bitmap(rows=SMALL_VEIN if size == 1 else BIG_VEIN, x=x, y=y)


def emote_angry() -> list[Frame]:
    """Return the angry frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    breaths = (0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            body_offset_x=shake[index],
            breath=breaths[index],
            eye_left='glare_left',
            eye_right='glare_right',
            brow_tilt=2,
            brow_raise=-1,
            beak_open=1 if index in OPEN_BEAK_FRAMES else 0,
            tail_sway=(-2.0, 2.0)[index % 2],
            gem=0.85 if hot else 0.6,
            glow=0.4 if hot else 0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, x=25, y=2, size=veins[index])
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < STEAM_RISE_FRAMES:
                puff_y = 12 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='G' if step < STEAM_LIGHT_FRAMES else 'p')
                canvas.paint(x=puff_x + (1 if puff_x < CENTER_X else -1), y=puff_y + 1, glyph='p')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, the head bobs and jerks up, the bulb breathes dim, Z's float.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ccc', '.c.', 'ccc']
BIG_Z: Final = ['cccc', '..c.', '.c..', 'cccc']
# Lids this closed count as asleep; the bulb glows a little on the deep-sleep frames
ASLEEP_LID: Final = 0.85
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
            eye_left='closed' if closed else 'open',
            eye_right='closed' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            brow_raise=-1,
            tail_sway=0.0,
            gem=0.15 + 0.2 * (1 if index in DEEP_SLEEP_FRAMES else 0),
        )
        canvas = draw_owl('s', pose, finalize=False)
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
# Thinking (the AI loading animation): the eyes glance up and around, the filament pulses and
# a comet of Lucid-cyan sparks orbits the bulb, loading dots count up beside the head.
# ----------------------------------------------------------------------------------------
GLANCES: Final = (
    'look_up',
    'look_up',
    'look_right',
    'look_right',
    'look_up',
    'look_left',
    'look_left',
    'look_up',
)
ORBIT_CENTER: Final = (16.0, 19.2)
ORBIT_RADIUS: Final = (6.2, 5.2)
LOADING_DOT: Final = ['cc', 'cd']
# The brows rise for the first half of each four frames and tilt worried for the second
THINKING_CYCLE: Final = 4
BROWS_RAISED_FRAMES: Final = 2


def orbit_position(step: float) -> tuple[int, int]:
    """Return a spark's pixel on its orbit around the bulb, eight steps a turn.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Return the thinking frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    pulse = (0.3, 0.5, 0.75, 0.95, 0.75, 0.5, 0.3, 0.2)
    head_sway = (-1, -1, 0, 1, 1, 1, 0, -1)
    tail_sway = (0.0, 1.0, 1.0, 0.0, -1.0, -1.0, 0.0, 0.0)
    for index in range(FRAME_COUNT):
        raised = index % THINKING_CYCLE < BROWS_RAISED_FRAMES
        pose = Pose(
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_offset_x=head_sway[index],
            eye_left=GLANCES[index],
            eye_right=GLANCES[index],
            brow_raise=1 if raised else 0,
            brow_tilt=0 if raised else -1,
            tail_sway=tail_sway[index],
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        for trail, glyph in ((0, 'C'), (1, 'c'), (2, 'd')):
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
            if trail == 0:  # a brighter, plus-shaped head
                for step_x, step_y in NEIGHBOR_STEPS:
                    canvas.paint(x=x + step_x, y=y + step_y, glyph='c')
        dots = (index // 2) % 4
        for dot_index in range(dots):
            canvas.bitmap(rows=LOADING_DOT, x=21 + dot_index * 3, y=2)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a puzzled glance up, a flicker, then the bulb blazes white-hot, rays burst out and
# the eyes turn to stars.
# ----------------------------------------------------------------------------------------
JUMP_FRAMES: Final = frozenset({4, 5})
LIFTED_FRAMES: Final = frozenset({4, 5, 6})
BRIGHT_RAYS: Final = 2
RAYS: Final = ((3, 16), (28, 16), (4, 24), (27, 24), (16, 27))
BRIGHT_RAYS_PIXELS: Final = (
    (2, 18),
    (29, 18),
    (3, 21),
    (28, 21),
    (6, 28),
    (25, 28),
    (11, 29),
    (21, 29),
)
IDEA_SPARKLE: Final = ['.v.', 'vWv', '.v.']
IDEA_SPARKLES: Final = ((26, 2), (5, 3))


def emote_idea() -> list[Frame]:
    """Return the idea frames.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    gems = (0.4, 0.2, 0.6, 0.15, 1.0, 1.0, 1.0, 0.8)
    eyes = ('look_up', 'look_up', 'wide', 'wide', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 0, 1, 2, 2, 1)
    breaths = (0.0, 0.2, 0.4, 0.2, 0.7, 0.7, 0.3, 0.1)
    for index in range(FRAME_COUNT):
        lifted = index in LIFTED_FRAMES
        pose = Pose(
            body_offset_y=-1 if index in JUMP_FRAMES else 0,
            breath=breaths[index],
            head_offset_y=-1 if lifted else 0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            brow_raise=2 if lifted else 0,
            tail_lift=2.0 if lifted else 0.0,
            gem=gems[index],
            glow=0.0 if rays[index] == 0 else (1.0 if rays[index] == BRIGHT_RAYS else 0.5),
        )
        canvas = draw_owl('s', pose, finalize=False)
        if rays[index] >= 1:
            for ray_x, ray_y in RAYS:
                canvas.paint(x=ray_x, y=ray_y, glyph='v')
        if rays[index] == BRIGHT_RAYS:
            for ray_x, ray_y in BRIGHT_RAYS_PIXELS:
                canvas.paint(x=ray_x, y=ray_y, glyph='V')
            for sparkle_x, sparkle_y in IDEA_SPARKLES:
                canvas.bitmap(rows=IDEA_SPARKLE, x=sparkle_x, y=sparkle_y)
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
