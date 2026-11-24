"""Glamour emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners and are drawn
before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.glamour.owl import Canvas, Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

type Frame = list[str]

FRAME_COUNT: Final = 8
# Sad: a tear rolls down from this row for this many frames, then splashes at the row below it
TEAR_START_Y: Final = 14
TEAR_ROLL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2
TEAR_SPLASH_Y: Final = 20
TEAR_SIDES: Final = ((10, 0), (22, 3))  # (x, frame phase) of each cheek's tear
DROOP_FRAMES: Final = frozenset({3, 7})
# Angry: steam puffs rise this many frames, bright for the first few, on the side they sit
PUFF_FRAMES: Final = 5
PUFF_BRIGHT_FRAMES: Final = 3
PUFF_START_Y: Final = 14
PUFFS: Final = ((5, 0), (27, 4))  # (x, frame phase) of each puff
FRAME_CENTER_X: Final = 16
BEAK_OPEN_FRAMES: Final = frozenset({2, 3, 6, 7})
# Sleepy: the lid is shut from this level, and the Z grows big from this step
SHUT_LID: Final = 0.85
BIG_Z_FROM_STEP: Final = 4
LAST_Z_STEP: Final = 7
Z_PHASES: Final = (0, 4)
# Idea: the frame the bulb lights, the frames the eyes turn to stars and the plumes shoot up
LIGHT_FRAME: Final = 3
EXCITED_FRAMES: Final = frozenset({3, 4, 5})
FULL_RAYS: Final = 2


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Outline a canvas the props are drawn on.

    Returns:
        The frame's 32 rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_sad() -> list[Frame]:
    """Return the sad emote's frames.

    Returns:
        The frames.

    """
    # Colors drain to one cool blue, lids droop, plumes fall, tears roll down both cheeks.
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            hue_phase=0.5,
            sheen_scale=0.12,
            tail_phase=index / FRAME_COUNT,
            tail_sway=0.05,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1,
            eye_left='sad' if index not in DROOP_FRAMES else 'droop',
            eye_right='sad' if index not in DROOP_FRAMES else 'droop',
            eye_lid=0.3 if index not in DROOP_FRAMES else 0.0,
            tuft_lift=-3.0,
            glow=0.15,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for side_x, phase in TEAR_SIDES:
            progress = (index + phase) % FRAME_COUNT
            if progress < TEAR_ROLL_FRAMES:
                tear_y = TEAR_START_Y + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='S' if progress < TEAR_BRIGHT_FRAMES else 'T'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='T')
            elif progress == TEAR_ROLL_FRAMES:
                canvas.paint(x=side_x - 1, y=TEAR_SPLASH_Y, glyph='S')
                canvas.paint(x=side_x + 1, y=TEAR_SPLASH_Y, glyph='S')
        frames.append(finish(canvas, pose))
    return frames


def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Draw the anger mark, small (size 1) or big."""
    if size == 1:
        canvas.bitmap(rows=['U.U', '.U.', 'U.U'], x=x, y=y)
    else:
        canvas.bitmap(rows=['UU.UU', 'UV.VU', '..U..', 'UV.VU', 'UU.UU'], x=x, y=y)


def emote_angry() -> list[Frame]:
    """Return the angry emote's frames.

    Returns:
        The frames.

    """
    # Glare, bristling plumes, trembling, an anger mark pulsing in the corner, steam; the sheen
    # strobes fast instead of drifting.
    frames: list[Frame] = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            hue_phase=(index * 3 % 8) / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            tail_spread=1.0,
            tail_sway=0.25,
            body_offset_x=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            eye_left='glare_left',
            eye_right='glare_right',
            beak_open=1 if index in BEAK_OPEN_FRAMES else 0,
            tuft_lift=3.0 if hot else 2.0,
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, x=26, y=1, size=veins[index])
        for puff_x, phase in PUFFS:
            step = (index + phase) % FRAME_COUNT
            if step < PUFF_FRAMES:
                puff_y = PUFF_START_Y - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='Z' if step < PUFF_BRIGHT_FRAMES else 'b')
                canvas.paint(
                    x=puff_x + (1 if puff_x < FRAME_CENTER_X else -1), y=puff_y + 1, glyph='b'
                )
        frames.append(finish(canvas, pose))
    return frames


SMALL_Z: Final = ['ZZZ', '.Z.', 'ZZZ']
BIG_Z: Final = ['ZZZZ', '..Z.', '.Z..', 'ZZZZ']


def emote_sleepy() -> list[Frame]:
    """Return the sleepy emote's frames.

    Returns:
        The frames.

    """
    # Eyes droop to closed, head bobs and jerks up, colors dim to a slow blue-violet, Z's float up.
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= SHUT_LID
        pose = Pose(
            hue_phase=0.5,
            sheen_scale=0.15,
            tail_phase=index / FRAME_COUNT,
            tail_sway=0.05,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='closed' if closed else 'half',
            eye_right='closed' if closed else 'half',
            eye_lid=0.0 if closed else lids[index] * 0.6,
            tuft_lift=-2.0 - (nods[index] > 1),
            glow=0.15,
            gem=0.25 + 0.15 * (index in {3, 4, 5}),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for phase in Z_PHASES:
            step = (index + phase) % FRAME_COUNT
            big = step >= BIG_Z_FROM_STEP
            canvas.bitmap(
                rows=BIG_Z if big else SMALL_Z,
                x=25 + min(step, LAST_Z_STEP) // 3,
                y=12 - step if big else 11 - step,
            )
        frames.append(finish(canvas, pose))
    return frames


ORBIT_CENTER: Final = (16.0, 21.0)
ORBIT_RADIUS: Final = (5.0, 3.5)


def orbit_position(step: float) -> tuple[int, int]:
    """Return the pixel a spark is at, ``step`` eighths of the way around the chest jewel.

    Returns:
        The pixel.

    """
    angle = step / FRAME_COUNT * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Return the thinking emote's frames.

    Returns:
        The frames.

    """
    # The AI loading animation: eyes glance up and around, the rainbow sheen sweeps once, the
    # chest jewel pulses with a comet of cyan sparks orbiting it, dots count up in the corner.
    frames: list[Frame] = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    looks = ((-10, 8), (-6, 12), (0, 12), (8, 10), (10, 4), (6, 0), (0, 4), (-8, 4))
    for index in range(FRAME_COUNT):
        pose = Pose(
            hue_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            breath=0.3 + 0.2 * math.sin(index / FRAME_COUNT * 2 * math.pi),
            head_offset_x=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            eye_look_azimuth=looks[index][0],
            eye_look_elevation=looks[index][1],
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        for trail, glyph in ((0, 'C'), (1, 'c'), (2, 'd')):
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
        dots = (index // 2) % 4
        for dot_index in range(dots):
            canvas.bitmap(rows=['cc', 'cd'], x=23 + dot_index * 3, y=1)
        frames.append(finish(canvas, pose))
    return frames


BULB_OFF: Final = ['.bbb.', 'baaab', 'baaab', '.bab.', '..L..', '..L..']
BULB_FLICKER: Final = ['.bbb.', 'bXWXb', 'bXWXb', '.bXb.', '..L..', '..L..']
BULB_ON: Final = ['.WWW.', 'WYWWX', 'WWWWX', '.WWX.', '..L..', '..L..']
BULB_BRIGHT: Final = ['.WYW.', 'WYYWX', 'WYWWX', '.WWX.', '..K..', '..L..']


def emote_idea() -> list[Frame]:
    """Return the idea emote's frames.

    Returns:
        The frames.

    """
    # A glance up, a flicker, then a bulb lights with rays, the eyes turn to gold stars and
    # the plumes shoot up.
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'open', 'dot', 'wide', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            hue_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            tail_spread=0.6 if rays[index] else 0.0,
            body_offset_y=-1 if index == LIGHT_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if index in EXCITED_FRAMES else 0,
            eye_look_elevation=-6.0 if index in {1, 2} else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=3.0 if index in EXCITED_FRAMES else 0.0,
            glow=0.5 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            canvas.bitmap(rows=bulb, x=25, y=3)
        if rays[index] >= 1:
            canvas.paint(x=27, y=1, glyph='W')
            canvas.paint(x=24, y=4, glyph='W')
            canvas.paint(x=30, y=4, glyph='W')
        if rays[index] == FULL_RAYS:
            canvas.paint(x=25, y=1, glyph='X')
            canvas.paint(x=29, y=1, glyph='X')
            canvas.paint(x=24, y=7, glyph='X')
            canvas.paint(x=30, y=7, glyph='X')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[Animation]:
    """Return the five emotes of set B.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', 0.16, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
