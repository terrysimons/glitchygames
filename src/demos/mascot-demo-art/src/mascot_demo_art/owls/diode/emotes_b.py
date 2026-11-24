"""Diode emotes, part B: sad, angry, sleepy, thinking (the loading animation), idea."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.diode import symbols
from mascot_demo_art.owls.diode.parts import Pose, render_frames

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.diode.parts import Canvas

FRAME_COUNT: Final = 8
# The first and last frame of a falling tear, and where the second tear starts
SAD_TEAR_LAST_FRAME: Final = 7
SAD_SECOND_TEAR_FROM: Final = 3
SAD_TEAR_BOTTOM: Final = 28
ANGRY_SHAKE: Final = (0, 1, -1, 1, -1, 1, -1, 0)
ANGRY_STEAM_FROM_PHASE: Final = 2
SLEEPY_NOD: Final = (0, 0, 1, 1, 2, 1, 1, 0)
SLEEPY_BREATH: Final = (0, 0.5, 1, 1, 0.5, 0, 0, 0)
SLEEPY_GLOW_FRAMES: Final = frozenset({3, 4})
SLEEPY_ZEE_LIFETIME: Final = 6
THINKING_CHASE: Final = (0, 2, 3, 5, 6, 8, 9, 11)
THINKING_DOT_CYCLE: Final = 4
THINKING_HEAD_DIP_PHASE: Final = 2
THINKING_DARK_DOT_PHASE: Final = 3
IDEA_HOP: Final = (0, 0, -2, -3, -1, 0, 0, 0)
IDEA_CREST: Final = (0, 0, 1.5, 2, 1, 0.5, 0, 0)
IDEA_BULB_FROM: Final = 1
IDEA_LIT_FROM: Final = 2
IDEA_HIGH_TUCK: Final = -1
IDEA_SPARK_FRAMES: Final = frozenset({3, 4, 5})
IDEA_SHADOW_SHRINK: Final = 0.08


def _sad_pose(index: int) -> Pose:
    return Pose(
        eye_style='sad',
        brow_slant=-1,
        head_offset_y=1,
        squash=0.4,
        breath=(0, 0.5, 1, 0.5)[index % 4] * 0.6,
        crest_lift=-0.8,
        mark_glyph='d',
    )


def _sad_extras(canvas: Canvas, index: int) -> None:
    if index < SAD_TEAR_LAST_FRAME:
        canvas.bitmap(rows=symbols.TEAR, x=19, y=min(13 + index * 2, SAD_TEAR_BOTTOM))
    if index >= SAD_SECOND_TEAR_FROM:
        canvas.bitmap(rows=symbols.TEAR, x=13, y=14 + (index - SAD_SECOND_TEAR_FROM) * 2)


def sad() -> list[Frame]:
    """Droop with two tears running down.

    Returns:
        The frames.

    """
    return render_frames(count=FRAME_COUNT, pose_for=_sad_pose, extras_for=_sad_extras)


def _angry_pose(index: int) -> Pose:
    return Pose(
        eye_style='angry',
        brow_slant=1,
        body_offset_x=ANGRY_SHAKE[index],
        crest_lift=1.2 + 0.5 * (index % 2),
        mark_glyph='R',
        squash=0.2,
        beak_open=1 if index % 2 else 0,
        head_offset_y=1,
    )


def _angry_extras(canvas: Canvas, index: int) -> None:
    canvas.bitmap(rows=symbols.ANGER, x=23, y=2 + (index % 2))
    if index % 4 >= ANGRY_STEAM_FROM_PHASE:
        canvas.bitmap(rows=symbols.STEAM, x=4, y=4 - (index % 2))


def angry() -> list[Frame]:
    """Shake with a scowl, an anger mark and steam.

    Returns:
        The frames.

    """
    return render_frames(count=FRAME_COUNT, pose_for=_angry_pose, extras_for=_angry_extras)


def _sleepy_pose(index: int) -> Pose:
    return Pose(
        eye_style='sleepy',
        head_offset_y=SLEEPY_NOD[index],
        breath=SLEEPY_BREATH[index],
        squash=0.2,
        crest_lift=-0.8,
        mark_glyph='d',
        band_glow=0.3 if index in SLEEPY_GLOW_FRAMES else 0.0,
    )


def _sleepy_extras(canvas: Canvas, index: int) -> None:
    for slot in range(2):
        phase = (index + 4 * slot) % 8
        if phase < SLEEPY_ZEE_LIFETIME:
            bitmap = symbols.ZEE if slot == 0 else symbols.ZEE_SMALL
            canvas.bitmap(rows=bitmap, x=22 + slot * 2 + (phase % 2), y=10 - phase)


def sleepy() -> list[Frame]:
    """Nod off with Zs floating up.

    Returns:
        The frames.

    """
    return render_frames(count=FRAME_COUNT, pose_for=_sleepy_pose, extras_for=_sleepy_extras)


def _thinking_pose(index: int) -> Pose:
    return Pose(
        eye_style='spin',
        eye_phase=index,
        chase=THINKING_CHASE[index],
        crest_lift=0.6 if index % 4 == 1 else 0.0,
        head_offset_y=-1 if index % 4 == THINKING_HEAD_DIP_PHASE else 0,
        mark_glyph='c' if index % 2 else 'd',
    )


def _thinking_extras(canvas: Canvas, index: int) -> None:
    for dot in range(3):
        lit = (index // 2 + dot) % THINKING_DOT_CYCLE != THINKING_DARK_DOT_PHASE
        canvas.bitmap(rows=['C' if lit else 'd'], x=22 + dot * 3, y=5)


def thinking() -> list[Frame]:
    """Spin the eyes while the band chases and three dots pulse (the loading animation).

    Returns:
        The frames.

    """
    return render_frames(count=FRAME_COUNT, pose_for=_thinking_pose, extras_for=_thinking_extras)


def _idea_pose(index: int) -> Pose:
    return Pose(
        eye_style='wide',
        brow_offset_y=-1 if index >= IDEA_LIT_FROM else 0,
        body_offset_y=IDEA_HOP[index],
        leg_tuck=2 if IDEA_HOP[index] < IDEA_HIGH_TUCK else 0,
        crest_lift=IDEA_CREST[index],
        band_glow=1.0 if index >= IDEA_LIT_FROM else 0.0,
        mark_glyph='u' if index >= IDEA_LIT_FROM else 'c',
        shadow=1.0 + IDEA_SHADOW_SHRINK * IDEA_HOP[index],
    )


def _idea_extras(canvas: Canvas, index: int) -> None:
    if index >= IDEA_BULB_FROM:
        canvas.bitmap(rows=symbols.BULB, x=24, y=2)
    if index >= IDEA_LIT_FROM and index % 2 == 0:
        canvas.line(start=(23, 1), end=(22, 0), glyph='U')
        canvas.line(start=(30, 1), end=(30, 0), glyph='U')
        canvas.paint(x=22, y=6, glyph='U')
        canvas.paint(x=30, y=6, glyph='U')
    if index in IDEA_SPARK_FRAMES:
        canvas.paint(x=26, y=1, glyph='U')


def idea() -> list[Frame]:
    """Hop with a light bulb and rays of light.

    Returns:
        The frames.

    """
    return render_frames(count=FRAME_COUNT, pose_for=_idea_pose, extras_for=_idea_extras)


def animations() -> list[Animation]:
    """Return the five emotes of part B.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_sad', 0.25, sad()),
        ('emote_angry', 0.15, angry()),
        ('emote_sleepy', 0.3, sleepy()),
        ('emote_thinking', 0.2, thinking()),
        ('emote_idea', 0.18, idea()),
    ]
