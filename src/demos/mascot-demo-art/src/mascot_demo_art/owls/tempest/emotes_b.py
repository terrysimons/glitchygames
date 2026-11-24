"""Tempest emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, 8 frames).

Sad: the cloud darkens, droops, and rains around itself. Angry: a scowl, red anger mark, and
thunder: whole-body flashes with big bolts from the crest. Sleepy: shut lids and a slow breath
with drifting Zs. Thinking (the loading animation): a ring of lightning chases around the cloud
while the eyes look up. Idea: a bolt strikes the crest and lights a bulb.
"""

import math
from itertools import pairwise
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.tempest.parts import (
    BULB,
    ORIGIN_X,
    Z_BIG,
    Z_SMALL,
    Canvas,
    Point,
    Pose,
    emote_rows,
    eye_screen,
    line,
    stamp,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

PALETTE_EXTENSION: Final = {
    'n': (225, 55, 50),
    'N': (255, 126, 92),
    's': (100, 150, 255),
    'S': (190, 214, 255),
}
FRAMES: Final = 8
# Angry: the frames on which the whole body flashes
ANGRY_FLASH_FRAMES: Final = frozenset({1, 5})
# Sleepy: the frames with the lids only partly shut, and the frames a spark crackles
SLEEPY_LIDS_PARTLY_OPEN_FRAMES: Final = frozenset({0, 7})
SLEEPY_SPARK_FRAMES: Final = frozenset({2, 6})
# A drifting Z is gone once it has risen this far through its phase; the third is the big one
ZZZ_LAST_PHASE: Final = 7
BIG_Z_SLOT: Final = 2
# Thinking: the eyes look one way for this many frames, then the other
LOOK_HALF_FRAMES: Final = 4
# The comet's trail: white head, cyan body, dark tail; the head is drawn thick
TRAIL_WHITE_LENGTH: Final = 2
TRAIL_CYAN_LENGTH: Final = 5
TRAIL_THICK_LENGTH: Final = 4
# Idea: the bolt strikes on these frames, the cloud is puffed on these, the bulb lights up on
# BULB_LIT_FRAME and glows from BULB_GLOW_FRAME
BOLT_STRIKE_FRAMES: Final = frozenset({1, 2})
PUFFED_FRAMES: Final = frozenset({1, 2, 3})
BULB_LIT_FRAME: Final = 2
BULB_IGNITING_FRAME: Final = 3
BULB_GLOW_FRAME: Final = 4


def wave(index: int, *, period: int = FRAMES) -> float:
    """Return one sine cycle over ``period`` frames.

    Returns:
        The sine at this frame.

    """
    return math.sin(2 * math.pi * index / period)


def sad_frame(index: int) -> Frame:
    """Return one frame of the sad emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    sob = (0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5)[index]
    pose = Pose(
        body_offset_y=1.0 + 0.5 * sob,
        head_offset_y=-1.2 - 0.4 * sob,
        head_roll=-5.0,
        puff=-0.3,
        lid_left=0.35,
        lid_right=0.35,
        look_y=-1.0,
        brow_left=-24.0,
        brow_right=-24.0,
        brow_lift=0.2,
        crest_lift=-1.4,
        crest_sway=-0.5,
        tail_swing=-1.0,
        tail_lift=-1.5,
        wing_angle_left=-84.0,
        wing_angle_right=-84.0,
        shade=-0.14,
        bolt_phase=index,
        bolt_count=(0, 0, 1, 0, 0, 0, 1, 0)[index],
    )

    def rain(canvas: Canvas, _origin: Point) -> None:
        # a gloomy drizzle falls beside the cloud; two heavy tears run down the face
        for column_index, column in enumerate((3, 5, 7, 25, 27, 29)):
            for drop in range(3):
                y = (index * 3 + column_index * 5 + drop * 9) % 27 + 3
                canvas.put(x=column, y=y, glyph='S', only_empty=True)
                canvas.put(x=column, y=y + 1, glyph='s', only_empty=True)
        for side in (-1, 1):
            eye_x, eye_y = eye_screen(pose, side)
            fall = (index + (0 if side < 0 else 3)) % 6
            canvas.put(x=eye_x - side, y=eye_y + 2 + fall // 2, glyph='S')
            canvas.put(x=eye_x - side, y=eye_y + 3 + fall // 2, glyph='s')

    return emote_rows(pose, rain)


def angry_frame(index: int) -> Frame:
    """Return one frame of the angry emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    flash = index in ANGRY_FLASH_FRAMES
    shake = (0.0, 1.0, -1.0, 1.0, 0.0, 1.0, -1.0, 0.0)[index]
    pose = Pose(
        body_offset_x=shake,
        body_offset_y=-0.5 if index % 2 else 0.0,
        puff=0.8,
        head_offset_y=-0.4,
        lid_left=0.3,
        lid_right=0.3,
        eye_scale=0.95,
        brow_left=36.0,
        brow_right=36.0,
        brow_lift=-0.5,
        beak_open=0.5 + 0.5 * (index % 2),
        crest_lift=1.2,
        crest_sway=shake,
        tail_swing=shake * 2,
        wing_angle_left=-38.0,
        wing_angle_right=-38.0,
        shade=0.2 if flash else -0.04,
        bolt_phase=index,
        bolt_count=5,
    )

    def thunder(canvas: Canvas, origin: Point) -> None:
        origin_x = origin[0]
        # anger mark on the upper right of the head, pulsing
        size = 1 if index % 2 else 0
        x, y = 22, 4
        stamp(
            canvas,
            left=x,
            top=y,
            bitmap=['n.n', '.n.', 'n.n']
            if not size
            else ['nn.nn', 'nN.Nn', '..n..', 'nN.Nn', 'nn.nn'],
        )
        # a big bolt from the crest on the flash frames
        if flash:
            top = (int(origin_x - 1), 1)
            points = [top, (top[0] + 3, 4), (top[0] - 1, 5), (top[0] + 2, 8)]
            for start, end in pairwise(points):
                line(canvas, start=start, end=end, glyph='j')
                line(canvas, start=(start[0] + 1, start[1]), end=(end[0] + 1, end[1]), glyph='Y')

    return emote_rows(pose, thunder)


def sleepy_frame(index: int) -> Frame:
    """Return one frame of the sleepy emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    breath = (math.sin(2 * math.pi * index / FRAMES) + 1) / 2
    nod = (0.0, 0.2, 0.5, 0.9, 1.0, 0.7, 0.3, 0.1)[index]
    pose = Pose(
        body_offset_y=0.5 * breath,
        head_offset_y=-0.9 * nod,
        head_roll=-7.0 * nod,
        puff=0.9 * breath - 0.2,
        lid_left=1.0 if index not in SLEEPY_LIDS_PARTLY_OPEN_FRAMES else 0.7,
        lid_right=1.0 if index not in SLEEPY_LIDS_PARTLY_OPEN_FRAMES else 0.7,
        brow_left=-8.0,
        brow_right=-8.0,
        brow_lift=-0.6,
        crest_lift=-0.6 * nod,
        wing_angle_left=-86.0,
        wing_angle_right=-86.0,
        tail_lift=-1.0,
        shade=-0.06,
        bolt_phase=index,
        bolt_count=1 if index in SLEEPY_SPARK_FRAMES else 0,
    )

    def zzz(canvas: Canvas, _origin: Point) -> None:
        for slot in range(3):
            phase = (index + slot * 3) % FRAMES
            x = 21 + slot * 3 + phase // 3
            y = 12 - phase * 1 - slot * 3
            if y >= 1 and phase < ZZZ_LAST_PHASE:
                stamp(canvas, left=x, top=y, bitmap=Z_BIG if slot == BIG_Z_SLOT else Z_SMALL)

    return emote_rows(pose, zzz)


def thinking_frame(index: int) -> Frame:
    """Return one frame of the thinking emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    drift = wave(index)
    pose = Pose(
        body_offset_y=0.3 * abs(drift),
        head_roll=4.0 * drift,
        look_x=-0.9 if index % FRAMES < LOOK_HALF_FRAMES else 0.9,
        look_y=1.0,
        brow_left=-6.0,
        brow_right=14.0,
        brow_lift=0.4,
        lid_left=0.0,
        lid_right=0.0,
        crest_sway=drift,
        puff=0.3,
        wing_angle_left=-72.0,
        wing_angle_right=-72.0,
        bolt_phase=index,
        bolt_count=0,
    )

    def ring(canvas: Canvas, _origin: Point) -> None:
        # the loading ring: a comet of lightning circles the cloud, drawn behind it
        center_x, center_y = ORIGIN_X, 17.0
        for trail in range(9):
            angle = 2 * math.pi * (index * 0.125 - trail * 0.04) - math.pi / 2
            x = round(center_x + 13.0 * math.cos(angle))
            y = round(center_y + 12.2 * math.sin(angle))
            glyph = (
                'C' if trail < TRAIL_WHITE_LENGTH else ('c' if trail < TRAIL_CYAN_LENGTH else 'D')
            )
            canvas.put(x=x, y=y, glyph=glyph, only_empty=True)
            if trail < TRAIL_THICK_LENGTH:
                canvas.put(x=x + 1, y=y, glyph=glyph, only_empty=True)
                canvas.put(x=x, y=y + 1, glyph=glyph, only_empty=True)
        # three loading dots beside the crest
        for dot in range(3):
            lit = (index // 2 + dot) % 3 == 0
            canvas.put(x=24 + dot * 2, y=3, glyph='C' if lit else 'D', only_empty=False)

    return emote_rows(pose, ring)


def idea_frame(index: int) -> Frame:
    """Return one frame of the idea emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    # 0 calm, 1 bolt strikes the crest (flash), 2-3 the bulb ignites, 4-7 it glows and pulses
    strike = index == 1
    pose = Pose(
        body_offset_y=-2.0
        if index in BOLT_STRIKE_FRAMES
        else (-1.0 if index == BULB_IGNITING_FRAME else 0.0),
        puff=0.4 + (0.6 if index in PUFFED_FRAMES else 0.0),
        eye_scale=1.0 + (0.3 if index >= 1 else 0.0),
        brow_left=-8.0,
        brow_right=-8.0,
        brow_lift=0.9 if index >= 1 else 0.0,
        beak_open=0.6 if index >= BULB_LIT_FRAME else 0.0,
        crest_lift=1.6 if index in BOLT_STRIKE_FRAMES else 0.4,
        crest_sway=0.0,
        wing_angle_left=-45.0 if index >= BULB_LIT_FRAME else -70.0,
        wing_angle_right=-45.0 if index >= BULB_LIT_FRAME else -70.0,
        shade=0.22 if strike else 0.0,
        bolt_phase=index,
        bolt_count=4 if index in BOLT_STRIKE_FRAMES else 1,
    )

    def bulb(canvas: Canvas, _origin: Point) -> None:
        if strike:
            points = [(25, 1), (21, 4), (24, 6), (19, 10)]
            for start, end in pairwise(points):
                line(canvas, start=start, end=end, glyph='j')
                line(canvas, start=(start[0] + 1, start[1]), end=(end[0] + 1, end[1]), glyph='c')
        if index >= BULB_LIT_FRAME:
            pulse = index % 2
            stamp(canvas, left=22, top=2, bitmap=BULB)
            canvas.put(x=24, y=3, glyph='7')
            rays = (
                ((20, 2), (19, 5), (29, 2), (30, 5), (25, 0))
                if pulse or index == BULB_LIT_FRAME
                else ()
            )
            for x, y in rays:
                canvas.put(x=x, y=y, glyph='Y', only_empty=True)
            if index >= BULB_GLOW_FRAME:
                for x, y in ((22, 10), (27, 10)):
                    canvas.put(x=x, y=y, glyph='C' if pulse else 'c', only_empty=True)

    return emote_rows(pose, bulb)


def animations() -> list[Animation]:
    """Return the five emote animations.

    Returns:
        The animations.

    """
    return [
        ('emote_sad', 0.2, [sad_frame(index) for index in range(FRAMES)]),
        ('emote_angry', 0.1, [angry_frame(index) for index in range(FRAMES)]),
        ('emote_sleepy', 0.25, [sleepy_frame(index) for index in range(FRAMES)]),
        ('emote_thinking', 0.16, [thinking_frame(index) for index in range(FRAMES)]),
        ('emote_idea', 0.18, [idea_frame(index) for index in range(FRAMES)]),
    ]
