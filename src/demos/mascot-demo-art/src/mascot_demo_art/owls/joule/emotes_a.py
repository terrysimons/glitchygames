"""Joule emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.joule.owl import (
    EXCLAIM,
    HEART_BIG,
    HEART_SMALL,
    HEART_TINY,
    QUESTION,
    QUESTION_SMALL,
    SPARKLE_BIG,
    SPARKLE_DOT,
    SPARKLE_SMALL,
    TEAR,
    Pose,
    combine,
    owl_rows,
    stamp,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.joule.owl import Overlay

FRAME_COUNT: Final = 8

# Happy: the left sparkle for the first half of each four frames, the right one for the second,
# and a dot on these frames
LEFT_SPARKLE_PHASES: Final = frozenset({0, 1})
RIGHT_SPARKLE_PHASES: Final = frozenset({2, 3})
DOT_FRAMES: Final = frozenset({1, 5})
HAPPY_SHARD_GLOW: Final = ((0.8, 0.0, 0.0), (0.0, 0.8, 0.0), (0.0, 0.0, 0.8), (0.0, 0.8, 0.0))


def happy_frames() -> list[Frame]:
    """Little bounces with closed ^ ^ eyes, the head turning, crystals glowing in turn, sparkles.

    Returns:
        The frames.

    """
    bounce = (0, -1, 0, -1, 0, -1, 0, -1)
    turn = (0.0, 5.0, 0.0, -5.0, 0.0, 5.0, 0.0, -5.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        sparkle = SPARKLE_BIG if index % 2 == 0 else SPARKLE_SMALL
        sparkles: list[Overlay] = []
        if index % 4 in LEFT_SPARKLE_PHASES:
            sparkles.append(stamp(sparkle, x=2, y=3))
        if index % 4 in RIGHT_SPARKLE_PHASES:
            sparkles.append(stamp(sparkle, x=25, y=2))
        if index in DOT_FRAMES:
            sparkles.append(stamp(SPARKLE_DOT, x=27, y=11))
        pose = Pose(
            body_offset_y=bounce[index],
            head_turn=turn[index],
            eye_left='happy',
            eye_right='happy',
            beak_open=1 if index % 2 == 1 else 0,
            shard_lift=1.0,
            shard_sway=(0.6, -0.6)[index % 2],
            shard_glow=HAPPY_SHARD_GLOW[index % 4],
            glint=index if index % 2 == 0 else -1,
            gem_glow=0.6,
            tail_sway=(1.0, -1.0)[index % 2],
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*sparkles)))
    return frames


# Laugh: tears fly on these frames, a pixel higher on the second of each pair
TEAR_FRAMES: Final = frozenset({1, 2, 5, 6})
HIGH_TEAR_FRAMES: Final = frozenset({2, 6})


def laugh_frames() -> list[Frame]:
    """Shaking with laughter: ^ ^ eyes, the beak snapping open, crystals flashing, tears flying.

    Returns:
        The frames.

    """
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    bounce = (0, -1, 0, -1, 0, -1, 0, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        tears: list[Overlay] = []
        if index in TEAR_FRAMES:
            tear_y = 10 - (1 if index in HIGH_TEAR_FRAMES else 0)
            tears.extend((stamp(TEAR, x=4, y=tear_y), stamp(TEAR, x=25, y=tear_y)))
        pose = Pose(
            body_offset_x=shake[index],
            body_offset_y=bounce[index],
            head_offset_y=-1 if index % 2 == 1 else 0,
            head_turn=(6.0, -6.0)[index % 2],
            eye_left='happy',
            eye_right='happy',
            beak_open=(1, 2)[index % 2],
            shard_lift=1.0,
            shard_sway=(1.0, -1.0)[index % 2],
            shard_glow=(0.0, 0.9, 0.0) if index % 2 else (0.9, 0.0, 0.9),
            glint=index * 3 if index % 2 == 0 else -1,
            gem_glow=0.8,
            tail_sway=(1.5, -1.5)[index % 2],
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*tears)))
    return frames


# Love: the tiny heart shows after these frames (not drawn before: until 2026-11-24 it was parked
# on row 40, off the 32x32 frame, which a frame grown to hold the art would show); the head dips
# on this frame of each four; a facet glints every third frame
TINY_HEART_AFTER: Final = 2
LOVE_DIP_PHASE: Final = 2
LOVE_GLINT_PERIOD: Final = 3


def love_frames() -> list[Frame]:
    """Heart eyes, a gentle sway, crystals and brooch pulsing, hearts rising beside the head.

    Returns:
        The frames.

    """
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        big_y = 14 - round(index * 1.6)  # rises from beside the head to the top of the frame
        small_y = 2 + (index * 3 + 5) % 14
        hearts = [stamp(HEART_BIG, x=23, y=big_y), stamp(HEART_SMALL, x=2, y=small_y)]
        if index > TINY_HEART_AFTER:
            hearts.append(stamp(HEART_TINY, x=27, y=16 - index * 2))
        pose = Pose(
            body_offset_x=sway[index],
            head_turn=(-6.0, 0.0, 6.0, 0.0)[index % 4],
            head_offset_y=1 if index % 4 == LOVE_DIP_PHASE else 0,
            eye_left='heart',
            eye_right='heart',
            shard_lift=0.0,
            shard_sway=(0.8, -0.8)[index % 2],
            shard_glow=(0.5, 0.5, 0.5) if index % 2 else (0.0, 0.0, 0.0),
            gem_glow=1.0 if index % 2 else 0.2,
            glint=index if index % LOVE_GLINT_PERIOD == 0 else -1,
            tail_sway=(-1.0, 1.0)[index % 2],
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*hearts)))
    return frames


# Surprised: the jolt frames (crystals flash, tail drops), the frames the chest swells and the
# tail fans; the wings dip on this frame
JOLT_FRAMES: Final = frozenset({1, 2})
SWELL_FRAMES: Final = frozenset({1, 2, 3, 4})
FAN_FRAMES: Final = frozenset({1, 2, 3})
WING_DIP_FRAME: Final = 3


def surprised_frames() -> list[Frame]:
    """A start: wide eyes, the beak dropping open, wings flaring, crystals flashing, a "!".

    Returns:
        The frames.

    """
    jump = (0, -1, -1, 0, 0, 0, 0, 0)
    flare = (False, True, True, True, False, False, False, False)
    beak = (0, 2, 2, 1, 1, 1, 1, 1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        shouts: list[Overlay] = []
        if index >= 1:
            shouts.append(stamp(EXCLAIM, x=26, y=1 + (index % 2)))
        jolt = index in JOLT_FRAMES
        pose = Pose(
            body_offset_y=jump[index],
            breath=1.0 if index in SWELL_FRAMES else 0.0,
            eye_left='wide',
            eye_right='wide',
            beak_open=beak[index],
            wings='spread' if flare[index] else 'folded',
            wing_angle=30.0 if index != WING_DIP_FRAME else 12.0,
            wing_span=8.0,
            wing_chord=4.5,
            shard_lift=-1.0 if jolt else 1.0,
            shard_sway=0.0,
            shard_glow=(0.9, 0.9, 0.9) if jolt else (0.0, 0.0, 0.0),
            gem_glow=1.0 if jolt else 0.2,
            tail_lift=-10.0 if jolt else 0.0,
            tail_fan=1.3 if index in FAN_FRAMES else 1.0,
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*shouts)))
    return frames


# Confused: the big question mark on three frames of each four, the small one on three others;
# the beak opens and the crystals droop on the widest tilts, the middle crystal glows after them
BIG_QUESTION_PHASES: Final = frozenset({0, 1, 2})
SMALL_QUESTION_PHASES: Final = frozenset({2, 3, 0})
WIDEST_TILT_FRAMES: Final = frozenset({2, 6})
AFTER_TILT_FRAMES: Final = frozenset({3, 7})


def confused_frames() -> list[Frame]:
    """The head tilts one way then the other, mismatched eyes, question marks bobbing.

    Returns:
        The frames.

    """
    turn = (0.0, -8.0, -14.0, -8.0, 0.0, 8.0, 14.0, 8.0)
    shift = (0, 0, -1, 0, 0, 0, 1, 0)
    shard_sway = (0.0, -1.0, -1.5, -1.0, 0.0, 1.0, 1.5, 1.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        marks: list[Overlay] = []
        if index % 4 in BIG_QUESTION_PHASES:
            marks.append(stamp(QUESTION, x=24, y=1 + (index % 2)))
        if index % 4 in SMALL_QUESTION_PHASES:
            marks.append(stamp(QUESTION_SMALL, x=3, y=5 - (1 if index % 3 == 0 else 0)))
        widest = index in WIDEST_TILT_FRAMES
        pose = Pose(
            head_offset_x=shift[index],
            head_turn=turn[index],
            eye_left='wide',
            eye_right='open',
            eye_lid=0.35,
            eye_look_azimuth=turn[index] * -0.4,
            beak_open=1 if widest else 0,
            shard_sway=shard_sway[index],
            shard_lift=-1.0 if widest else 0.0,
            shard_glow=(0.0, 0.7, 0.0) if index in AFTER_TILT_FRAMES else (0.0, 0.0, 0.0),
            gem_glow=0.3,
            tail_sway=shift[index] * 1.5,
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*marks)))
    return frames


def animations() -> list[Animation]:
    """Return emotes happy, laugh, love, surprised and confused.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_happy', 0.15, happy_frames()),
        ('emote_laugh', 0.1, laugh_frames()),
        ('emote_love', 0.18, love_frames()),
        ('emote_surprised', 0.12, surprised_frames()),
        ('emote_confused', 0.2, confused_frames()),
    ]
