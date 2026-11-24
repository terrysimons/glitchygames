"""Diode emotes, part A: happy, laugh, love, surprised, confused. All face the viewer (south)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.diode import symbols
from mascot_demo_art.owls.diode.parts import Pose, render_frames

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.diode.parts import Canvas

# Happy: six frames of a hop, with sparkles at the corners
HAPPY_FRAME_COUNT: Final = 6
HAPPY_HOP: Final = (0, -1, -2, -1, 0, 0)
HAPPY_CREST: Final = (0, 0.5, 1, 0.5, 0, 0)
HAPPY_GLOW_FRAMES: Final = frozenset({2, 3})
HAPPY_RIGHT_SPARK_FRAMES: Final = frozenset({1, 2, 3, 4})
# The hop height past which the legs tuck
HAPPY_TUCK_HEIGHT: Final = -1
HAPPY_SHADOW_SHRINK: Final = 0.15

# Laugh: eight frames of shaking, tears flung to both sides
LAUGH_FRAME_COUNT: Final = 8
LAUGH_BOB: Final = (0, -1, 0, -1, 0, -1, 0, -1)
LAUGH_SHAKE: Final = (0, 1, 0, -1, 0, 1, 0, -1)
LAUGH_CREST: Final = (0, 1, 0, 1, 0, 1, 0, 1)
LAUGH_TEAR_CYCLE: Final = 4
LAUGH_TEAR_ROWS: Final = 3

# Love: eight frames of a sway, hearts floating up from three slots (x, first frame)
LOVE_FRAME_COUNT: Final = 8
LOVE_SWAY: Final = (0, 1, 1, 0, -1, -1, 0, 0)
LOVE_BREATH: Final = (0, 0.5, 1, 0.5)
LOVE_HEARTS: Final = ((22, 0), (3, 3), (25, 5))
LOVE_HEART_LIFETIME: Final = 7
LOVE_CYCLE: Final = 4
LOVE_HEAD_TURN_PHASE: Final = 1
LOVE_CREST_PHASE: Final = 2

# Surprised: six frames of a jump
SURPRISED_FRAME_COUNT: Final = 6
SURPRISED_JUMP: Final = (0, -3, -4, -2, 0, 0)
SURPRISED_CREST: Final = (0, 1.2, 1.5, 1.0, 0.5, 0)
SURPRISED_GAPE_FRAMES: Final = frozenset({1, 2, 3})
# The jump height past which the legs tuck by two
SURPRISED_HIGH_TUCK: Final = -2
SURPRISED_SHADOW_SHRINK: Final = 0.1

# Confused: eight frames of a head tilt with a question mark
CONFUSED_FRAME_COUNT: Final = 8
CONFUSED_TILT: Final = (0, -1, -1, 0, 1, 1, 0, 0)
CONFUSED_CREST: Final = (0, 0.6, 1.0, 0.6, 0, -0.6, -1.0, -0.6)
CONFUSED_CYCLE: Final = 4
CONFUSED_SLANT_CHANGE: Final = 2
CONFUSED_MARK_RAISED_PHASES: Final = frozenset({1, 2})
CONFUSED_DOT_PHASES: Final = frozenset({2, 3})


def _happy_pose(index: int) -> Pose:
    return Pose(
        eye_style='happy',
        body_offset_y=HAPPY_HOP[index],
        crest_lift=HAPPY_CREST[index],
        band_glow=0.6 if index in HAPPY_GLOW_FRAMES else 0.0,
        leg_tuck=1 if HAPPY_HOP[index] < HAPPY_TUCK_HEIGHT else 0,
        shadow=1.0 - HAPPY_SHADOW_SHRINK * (-HAPPY_HOP[index]),
        tail_sway=0,
    )


def _happy_extras(canvas: Canvas, index: int) -> None:
    canvas.bitmap(rows=symbols.SPARK_SMALL, x=5, y=4 if index % 2 else 5)
    if index in HAPPY_RIGHT_SPARK_FRAMES:
        canvas.bitmap(rows=symbols.SPARK_SMALL, x=24, y=6 - (index % 2))


def happy() -> list[Frame]:
    """Hop with sparkles at the corners.

    Returns:
        The frames.

    """
    return render_frames(count=HAPPY_FRAME_COUNT, pose_for=_happy_pose, extras_for=_happy_extras)


def _laugh_pose(index: int) -> Pose:
    return Pose(
        eye_style='happy',
        beak_open=1,
        body_offset_y=LAUGH_BOB[index],
        body_offset_x=LAUGH_SHAKE[index],
        squash=0.3 * (index % 2),
        crest_lift=LAUGH_CREST[index],
        head_offset_y=LAUGH_BOB[index],
        band_glow=0.6 if index % 2 else 0.0,
    )


def _laugh_extras(canvas: Canvas, index: int) -> None:
    offset = index % LAUGH_TEAR_CYCLE
    canvas.bitmap(rows=symbols.TEAR, x=10 - (index % 2), y=11 + offset % LAUGH_TEAR_ROWS)
    canvas.bitmap(rows=symbols.TEAR, x=22 + (index % 2), y=11 + (offset + 1) % LAUGH_TEAR_ROWS)


def laugh() -> list[Frame]:
    """Shake with the beak open, tears flung to both sides.

    Returns:
        The frames.

    """
    return render_frames(count=LAUGH_FRAME_COUNT, pose_for=_laugh_pose, extras_for=_laugh_extras)


def _love_pose(index: int) -> Pose:
    return Pose(
        eye_style='love',
        body_offset_x=LOVE_SWAY[index],
        head_offset_x=1 if index % LOVE_CYCLE == LOVE_HEAD_TURN_PHASE else 0,
        mark_glyph='p',
        band_glow=0.5 if index % 2 else 0.0,
        breath=LOVE_BREATH[index % LOVE_CYCLE],
        crest_lift=0.5 if index % LOVE_CYCLE == LOVE_CREST_PHASE else 0.0,
    )


def _love_extras(canvas: Canvas, index: int) -> None:
    for slot, (x, first_frame) in enumerate(LOVE_HEARTS):
        phase = (index + first_frame) % 8
        if phase < LOVE_HEART_LIFETIME:
            bitmap = symbols.HEART if slot == 0 else symbols.HEART_SMALL
            canvas.bitmap(rows=bitmap, x=x, y=10 - phase)


def love() -> list[Frame]:
    """Sway with pink hearts floating up.

    Returns:
        The frames.

    """
    return render_frames(count=LOVE_FRAME_COUNT, pose_for=_love_pose, extras_for=_love_extras)


def _surprised_pose(index: int) -> Pose:
    jump = SURPRISED_JUMP[index]
    leg_tuck = 2 if jump < SURPRISED_HIGH_TUCK else (1 if jump < 0 else 0)
    return Pose(
        eye_style='wide',
        brow_offset_y=-1,
        beak_open=1 if index in SURPRISED_GAPE_FRAMES else 0,
        body_offset_y=jump,
        leg_tuck=leg_tuck,
        crest_lift=SURPRISED_CREST[index],
        shadow=1.0 + SURPRISED_SHADOW_SHRINK * jump,
        squash=-0.3 if jump < 0 else 0.0,
    )


def _surprised_extras(canvas: Canvas, index: int) -> None:
    if index > 0:
        canvas.bitmap(rows=symbols.BANG, x=25, y=3 if index % 2 else 4)
        canvas.bitmap(rows=symbols.BANG, x=5, y=5 if index % 2 else 4)


def surprised() -> list[Frame]:
    """Jump with wide eyes and exclamation marks.

    Returns:
        The frames.

    """
    return render_frames(
        count=SURPRISED_FRAME_COUNT, pose_for=_surprised_pose, extras_for=_surprised_extras
    )


def _confused_pose(index: int) -> Pose:
    return Pose(
        eye_style='confused',
        head_offset_x=CONFUSED_TILT[index],
        brow_slant=-1 if index % CONFUSED_CYCLE < CONFUSED_SLANT_CHANGE else 1,
        crest_lift=CONFUSED_CREST[index],
    )


def _confused_extras(canvas: Canvas, index: int) -> None:
    phase = index % CONFUSED_CYCLE
    canvas.bitmap(
        rows=symbols.QUESTION, x=23, y=2 + (1 if phase in CONFUSED_MARK_RAISED_PHASES else 0)
    )
    if phase in CONFUSED_DOT_PHASES:
        canvas.bitmap(rows=symbols.CYAN_DOT, x=6, y=6)
        canvas.bitmap(rows=symbols.CYAN_DOT, x=5, y=4)


def confused() -> list[Frame]:
    """Tilt the head, a question mark above.

    Returns:
        The frames.

    """
    return render_frames(
        count=CONFUSED_FRAME_COUNT, pose_for=_confused_pose, extras_for=_confused_extras
    )


def animations() -> list[Animation]:
    """Return the five emotes of part A.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_happy', 0.15, happy()),
        ('emote_laugh', 0.1, laugh()),
        ('emote_love', 0.18, love()),
        ('emote_surprised', 0.14, surprised()),
        ('emote_confused', 0.2, confused()),
    ]
