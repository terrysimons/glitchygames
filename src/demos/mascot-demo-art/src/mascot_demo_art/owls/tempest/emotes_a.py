"""Tempest emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, 8 frames).

A storm wears its feelings loudly: a happy storm hops and fizzes with sparks, a laughing one
shakes with thunder-tears, a loving one sprouts hearts for pupils, a surprised one throws a big
zap, and a confused one tilts its head while its crackle sputters out.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.tempest.parts import (
    EXCLAMATION,
    HEART,
    HEART_SMALL,
    QUESTION,
    Canvas,
    Point,
    Pose,
    emote_rows,
    eye_screen,
    stamp,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

PALETTE_EXTENSION: Final = {
    'g': (255, 96, 128),
    'G': (255, 172, 190),
    'k': (150, 120, 235),
    'K': (205, 190, 255),
    # One blue step below emotes_b's s and S, so every color in the palette is unique
    # (plans/2026-11-24-sprite-light-data.md, Task 0)
    'l': (100, 150, 254),
    'L': (190, 214, 254),
}
FRAMES: Final = 8
# The happy sparkles twinkle: lit for this many frames of every period
SPARKLE_PERIOD: Final = 4
SPARKLE_LIT_FRAMES: Final = 2
# A heart that has risen this far through its phase is gone
HEART_LAST_PHASE: Final = 7
# A jolt stronger than this throws the big zap
BIG_ZAP_JOLT: Final = 0.5
# From this frame on the exclamation mark has settled one row lower
EXCLAMATION_SETTLED_FRAME: Final = 4
# The question mark bobs: raised one row on these phases of its period
QUESTION_PERIOD: Final = 4
QUESTION_RAISED_PHASES: Final = frozenset({1, 2})


def wave(index: int, *, period: int = FRAMES) -> float:
    """Return one sine cycle over ``period`` frames.

    Returns:
        The sine at this frame.

    """
    return math.sin(2 * math.pi * index / period)


def happy_frame(index: int) -> Frame:
    """Return one frame of the happy emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    hop = abs(math.sin(math.pi * index / 4))  # two hops per loop
    pose = Pose(
        body_offset_y=-round(2.5 * hop * 2) / 2,
        puff=0.4 + 0.5 * hop,
        lid_left=0.55,
        lid_right=0.55,
        brow_left=-10.0,
        brow_right=-10.0,
        brow_lift=0.6,
        beak_open=0.4 + 0.4 * hop,
        crest_lift=0.8 * hop,
        crest_sway=wave(index) * 0.8,
        tail_swing=wave(index) * 1.5,
        wing_angle_left=-60.0 + 25 * hop,
        wing_angle_right=-60.0 + 25 * hop,
        shadow=1.0 - 0.3 * hop,
        bolt_phase=index,
        bolt_count=3,
    )

    def sparkle(canvas: Canvas, origin: Point) -> None:
        origin_x, origin_y = origin
        # little stars twinkle around the head
        for slot, (star_offset_x, star_offset_y) in enumerate((
            (-12, -12),
            (12, -13),
            (-13, -3),
            (13, -6),
        )):
            if (index + slot) % SPARKLE_PERIOD < SPARKLE_LIT_FRAMES:
                x, y = int(origin_x + star_offset_x), int(origin_y + star_offset_y - 2 * hop)
                for pixel_offset_x, pixel_offset_y in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                    is_center = (pixel_offset_x, pixel_offset_y) == (0, 0)
                    canvas.put(
                        x=x + pixel_offset_x, y=y + pixel_offset_y, glyph='j' if is_center else 'Y'
                    )

    return emote_rows(pose, sparkle)


def laugh_frame(index: int) -> Frame:
    """Return one frame of the laughing emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    shake = (1.0, -1.0)[index % 2]
    pose = Pose(
        body_offset_x=shake,
        body_offset_y=-1.0 if index % 2 == 0 else 0.0,
        head_offset_y=0.6 * shake,
        puff=0.9,
        lid_left=0.8,
        lid_right=0.8,
        brow_left=-14.0,
        brow_right=-14.0,
        brow_lift=0.8,
        beak_open=1.6 if index % 2 == 0 else 1.0,
        crest_sway=shake,
        crest_lift=1.0,
        tail_swing=shake * 2,
        wing_angle_left=-50.0 + 10 * shake,
        wing_angle_right=-50.0 - 10 * shake,
        bolt_phase=index,
        bolt_count=4,
        shade=0.05 if index % 2 == 0 else 0.0,
    )

    def tears(canvas: Canvas, origin: Point) -> None:
        origin_x, origin_y = origin
        for side in (-1, 1):
            eye_x, eye_y = eye_screen(pose, side)
            drop = (index * 2) % 8
            for step in range(2):
                canvas.put(
                    x=eye_x + side * 3, y=eye_y + 2 + drop // 2 + step, glyph='l' if step else 'L'
                )
        # thunder "ha ha": little zaps pop off the shaking sides
        x = int(origin_x + (-12 if index % 2 == 0 else 12))
        stamp(canvas, left=x - 1, top=int(origin_y - 11), bitmap=['.Y', 'Yj', 'Y.'])

    return emote_rows(pose, tears)


def love_frame(index: int) -> Frame:
    """Return one frame of the loving emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    sway = wave(index)
    pose = Pose(
        body_offset_y=-0.5 * abs(sway),
        puff=0.5 + 0.4 * abs(sway),
        head_roll=6.0 * sway,
        brow_left=-18.0,
        brow_right=-18.0,
        brow_lift=0.5,
        eye_scale=1.1,
        beak_open=0.2,
        crest_sway=sway,
        wing_angle_left=-55.0,
        wing_angle_right=-55.0,
        tail_swing=sway * 1.5,
        bolt_phase=index,
        bolt_count=1,
    )

    def hearts(canvas: Canvas, origin: Point) -> None:
        origin_x, origin_y = origin
        for side in (-1, 1):
            eye_x, eye_y = eye_screen(pose, side)
            stamp(canvas, left=eye_x - 1, top=eye_y - 1, bitmap=HEART_SMALL, outline=False)
            canvas.put(x=eye_x + side * 3, y=eye_y + 3, glyph='g')  # blush
            canvas.put(x=eye_x + side * 3 + side, y=eye_y + 3, glyph='G')
        # three hearts drift up from the head, offset in time
        for slot in range(3):
            phase = (index + slot * 3) % FRAMES
            rise = phase * 3
            x = int(origin_x - 9 + slot * 9 + 2 * math.sin(phase * 0.8 + slot))
            y = int(origin_y - 8 - rise)
            if y >= 1 and phase < HEART_LAST_PHASE:
                stamp(canvas, left=x, top=y, bitmap=HEART if slot == 1 else HEART_SMALL)

    return emote_rows(pose, hearts)


def surprised_frame(index: int) -> Frame:
    """Return one frame of the surprised emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    # frame 0 calm, 1 the jolt (big zap, flash), 2-3 rebound, then wide-eyed freeze
    jolt = (0.0, 1.0, 0.7, 0.3, 0.1, 0.1, 0.0, 0.0)[index]
    pose = Pose(
        body_offset_y=-3.0 * jolt,
        puff=1.0 * jolt + 0.2,
        eye_scale=1.0 + 0.3 * min(1.0, jolt * 3),
        brow_left=-6.0,
        brow_right=-6.0,
        brow_lift=1.6 * min(1.0, jolt * 3),
        beak_open=1.8 * min(1.0, jolt * 3),
        look_x=0.0,
        crest_lift=2.0 * jolt,
        crest_sway=0.0,
        tail_swing=-2.0 * jolt,
        wing_angle_left=-30.0 * jolt - 60.0 * (1 - jolt),
        wing_angle_right=-30.0 * jolt - 60.0 * (1 - jolt),
        shadow=1.0 - 0.4 * jolt,
        shade=0.18 if index == 1 else 0.0,
        bolt_phase=index * 2,
        bolt_count=5 if jolt > BIG_ZAP_JOLT else 2,
    )

    def mark(canvas: Canvas, _origin: Point) -> None:
        if index >= 1:
            stamp(
                canvas,
                left=25,
                top=2 + (1 if index >= EXCLAMATION_SETTLED_FRAME else 0),
                bitmap=EXCLAMATION,
            )

    return emote_rows(pose, mark)


def confused_frame(index: int) -> Frame:
    """Return one frame of the confused emote.

    Args:
        index: The frame number.

    Returns:
        The frame's rows.

    """
    tilt = wave(index)
    pose = Pose(
        head_roll=12.0 * tilt,
        head_offset_x=0.7 * tilt,
        brow_left=22.0,
        brow_right=-16.0,
        brow_lift=0.3,
        look_x=1.0 * math.sin(2 * math.pi * index / FRAMES + 1.5),
        look_y=0.5 * wave(index + 2),
        lid_left=0.0,
        lid_right=0.3,
        beak_open=0.0 if index % 4 else 0.5,
        crest_sway=-tilt,
        wing_angle_left=-70.0,
        wing_angle_right=-70.0,
        tail_swing=-tilt,
        bolt_phase=index,
        bolt_count=(0, 1, 0, 0, 1, 0, 0, 1)[index],  # sputters
    )

    def question(canvas: Canvas, _origin: Point) -> None:
        stamp(
            canvas,
            left=24,
            top=1 + (index % QUESTION_PERIOD in QUESTION_RAISED_PHASES),
            bitmap=QUESTION,
        )

    return emote_rows(pose, question)


def animations() -> list[Animation]:
    """Return the five emote animations.

    Returns:
        The animations.

    """
    return [
        ('emote_happy', 0.14, [happy_frame(index) for index in range(FRAMES)]),
        ('emote_laugh', 0.1, [laugh_frame(index) for index in range(FRAMES)]),
        ('emote_love', 0.18, [love_frame(index) for index in range(FRAMES)]),
        ('emote_surprised', 0.12, [surprised_frame(index) for index in range(FRAMES)]),
        ('emote_confused', 0.2, [confused_frame(index) for index in range(FRAMES)]),
    ]
