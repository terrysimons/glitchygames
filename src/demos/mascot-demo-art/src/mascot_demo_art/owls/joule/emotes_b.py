"""Joule emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.joule.owl import (
    ANGER,
    ANGER_SMALL,
    BULB,
    BULB_FLASH,
    TEAR,
    TEAR_SMALL,
    ZEE_BIG,
    ZEE_SMALL,
    Canvas,
    Pose,
    combine,
    owl_rows,
    stamp,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.joule.owl import Overlay

FRAME_COUNT: Final = 8

# Sad: the tear falls for this many frames, then is gone (not drawn: until 2026-11-24 it was
# parked on row 40, off the 32x32 frame, which a frame grown to hold the art would show); the
# head dips deeper on these frames
TEAR_FALL_FRAMES: Final = 5
DEEP_DIP_FRAMES: Final = frozenset({3, 4})


def sad_frames() -> list[Frame]:
    """Drooping: sad lids, the head low and turned away, crystals down, a tear falling.

    Returns:
        The frames.

    """
    breath = (0.0, 0.3, 0.6, 0.9, 0.6, 0.3, 0.0, 0.0)
    turn = (-5.0, -4.0, -3.0, -3.0, -3.0, -4.0, -5.0, -5.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        tears: list[Overlay] = []
        fall = index - 1
        if 0 <= fall < TEAR_FALL_FRAMES:
            tear = TEAR if fall % 2 == 0 else TEAR_SMALL
            tears.append(stamp(tear, x=20, y=11 + fall * 2))
        pose = Pose(
            body_offset_y=1,
            head_offset_y=1 + (1 if index in DEEP_DIP_FRAMES else 0),
            breath=breath[index],
            head_turn=turn[index],
            eye_left='sad',
            eye_right='sad',
            eye_look_elevation=-4.0,
            shard_lift=-2.0,
            shard_sway=-1.0,
            gem_glow=0.0,
            tail_lift=-18.0,
            tail_fan=0.9,
            tail_sway=-0.6,
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*tears)))
    return frames


# Angry: the beak snaps on the middle frames of each four
SNAP_PHASES: Final = frozenset({1, 2})


def angry_frames() -> list[Frame]:
    """Furious: slanted lids, a trembling body, crystals bristling, an anger mark flashing.

    Returns:
        The frames.

    """
    shake = (0, 1, -1, 1, 0, -1, 1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        big = index % 2 == 0
        marks = [stamp(ANGER if big else ANGER_SMALL, x=25 if big else 26, y=2 if big else 3)]
        pose = Pose(
            body_offset_x=shake[index],
            breath=1.0 if big else 0.4,
            head_offset_y=0 if index % 2 else 1,
            eye_left='angry',
            eye_right='angry',
            beak_open=1 if index % 4 in SNAP_PHASES else 0,
            shard_lift=2.0,
            shard_sway=0.0,
            shard_glow=(0.0, 0.0, 0.0),
            gem_glow=0.0,
            tail_lift=12.0,
            tail_fan=1.2,
            tail_sway=shake[index] * 1.0,
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*marks)))
    return frames


# Sleepy: the small Z rises for this many frames then waits; the big Z shows from this frame and
# jumps up on the last
SMALL_Z_RISE_FRAMES: Final = 6
BIG_Z_FROM: Final = 2
BIG_Z_LAST_FRAME: Final = 7


def sleepy_frames() -> list[Frame]:
    """Nodding off: lids closing, the head nodding and turning, crystals sagging, Zs rising.

    Returns:
        The frames.

    """
    lid = (0.5, 0.7, 1.0, 1.0, 1.0, 0.8, 0.55, 0.5)
    nod = (0, 0, 1, 1, 2, 1, 0, 0)
    breath = (0.0, 0.4, 0.8, 1.0, 0.8, 0.4, 0.1, 0.0)
    turn = (0.0, 0.0, 3.0, 5.0, 6.0, 3.0, 0.0, 0.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        zees: list[Overlay] = [
            stamp(ZEE_SMALL, x=24, y=11 - index)
            if index < SMALL_Z_RISE_FRAMES
            else stamp(ZEE_SMALL, x=24, y=4)
        ]
        if index >= BIG_Z_FROM:
            zees.append(stamp(ZEE_BIG, x=25, y=2 + (index % 2) if index < BIG_Z_LAST_FRAME else 1))
        nodding = nod[index] > 0
        pose = Pose(
            body_offset_y=1 if nodding else 0,
            head_offset_y=nod[index],
            head_turn=turn[index],
            breath=breath[index],
            eye_lid=lid[index],
            shard_lift=-1.0 - (1 if nodding else 0),
            shard_sway=-0.5 * nod[index],
            gem_glow=breath[index] * 0.5,
            tail_lift=-10.0,
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*zees)))
    return frames


LOADING_DOTS: Final = 3


def loading_dots(*, lit: int) -> Overlay:
    """Three 2x2 loading dots at the top right, the first ``lit`` of them bright.

    Returns:
        The overlay.

    """

    def draw(canvas: Canvas) -> None:
        for position in range(LOADING_DOTS):
            glyph = 'C' if position < lit else 'd'
            for row in (0, 1):
                for column in (0, 1):
                    canvas.paint(x=23 + position * 3 + column, y=2 + row, glyph=glyph)

    return draw


def thinking_frames() -> list[Frame]:
    """The AI loading animation: a bright band scans the disc, the eyes look up and across.

    The crystals glow in turn, the brooch pulses, and three dots fill and empty.

    Returns:
        The frames.

    """
    scan = tuple(index / 7.0 * 1.25 - 0.1 for index in range(FRAME_COUNT))
    lit_dots = (1, 2, 3, 3, 2, 1, 0, 0)
    turn = (-10.0, -10.0, -8.0, -4.0, 0.0, 4.0, 8.0, 6.0)
    look = (-6.0, -6.0, -4.0, 0.0, 4.0, 6.0, 6.0, 0.0)
    gem = (0.0, 0.5, 1.0, 1.0, 0.5, 0.0, 0.0, 0.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        glow = [0.0, 0.0, 0.0]
        glow[index % 3] = 0.9
        pose = Pose(
            head_turn=turn[index],
            eye_look_azimuth=look[index],
            eye_look_elevation=7.0,
            scan=scan[index],
            shard_glow=(glow[0], glow[1], glow[2]),
            shard_sway=0.0,
            gem_glow=gem[index],
            breath=0.2,
        )
        frames.append(owl_rows('s', pose, after_outline=loading_dots(lit=lit_dots[index])))
    return frames


# Idea: a spark on the first frame, the bulb from the next (flashing on this frame), rays from
# the flash on, alternating between two sets
SPARK_FRAME: Final = 1
BULB_FROM: Final = 2
FLASH_FRAME: Final = 3
RAYS_FROM: Final = 3
HOP_FRAMES: Final = frozenset({2, 3})
WIDE_EYE_FRAMES: Final = frozenset({1, 2, 3})
LOOK_ACROSS_FRAMES: Final = frozenset({2, 3, 4})
LOOK_UP_FRAMES: Final = frozenset({2, 3, 4, 5})
IDEA_BEAK_FRAMES: Final = frozenset({3, 4})
IDEA_GLINT_FRAMES: Final = frozenset({3, 5})
LIT_FROM: Final = 3


def _idea_props(*, frame_index: int) -> list[Overlay]:
    """Return the idea's props for a frame: a spark, then the bulb and its flickering rays.

    Returns:
        The overlays.

    """
    props: list[Overlay] = []
    if frame_index == SPARK_FRAME:
        props.append(stamp(['m'], x=26, y=6))
    if frame_index >= BULB_FROM:
        props.append(stamp(BULB_FLASH if frame_index == FLASH_FRAME else BULB, x=22, y=2))
        if frame_index >= RAYS_FROM:
            if frame_index % 2 == 0:
                props.extend((
                    stamp(['L.L'], x=24, y=11),
                    stamp(['L'], x=21, y=4),
                    stamp(['L'], x=29, y=4),
                ))
            else:
                props.extend((
                    stamp(['L'], x=21, y=6),
                    stamp(['L'], x=29, y=6),
                    stamp(['L'], x=25, y=11),
                ))
    return props


def idea_frames() -> list[Frame]:
    """A bright idea: eyes widen, a hop, a lightbulb flashes on with rays, crystals blaze.

    Returns:
        The frames.

    """
    turn = (0.0, 0.0, 6.0, 6.0, 4.0, 2.0, 0.0, 0.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        hop = index in HOP_FRAMES
        wide = index in WIDE_EYE_FRAMES
        lit = index >= LIT_FROM
        pose = Pose(
            body_offset_y=-1 if hop else 0,
            head_offset_y=-1 if hop else 0,
            head_turn=turn[index],
            eye_left='wide' if wide else 'open',
            eye_right='wide' if wide else 'open',
            eye_look_azimuth=8.0 if index in LOOK_ACROSS_FRAMES else 0.0,
            eye_look_elevation=6.0 if index in LOOK_UP_FRAMES else 0.0,
            beak_open=1 if index in IDEA_BEAK_FRAMES else 0,
            shard_lift=1.0 if lit else 0.0,
            shard_glow=(0.9, 0.9, 0.9) if lit else (0.0, 0.0, 0.0),
            gem_glow=1.0 if lit else 0.2,
            glint=index if index in IDEA_GLINT_FRAMES else -1,
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*_idea_props(frame_index=index))))
    return frames


def animations() -> list[Animation]:
    """Return emotes sad, angry, sleepy, thinking and idea.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_sad', 0.2, sad_frames()),
        ('emote_angry', 0.1, angry_frames()),
        ('emote_sleepy', 0.25, sleepy_frames()),
        ('emote_thinking', 0.16, thinking_frames()),
        ('emote_idea', 0.18, idea_frames()),
    ]
