"""Emotes, part one: happy, laugh, love, surprised, confused (facing the viewer, 8 frames each)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.augur import owl, props

if TYPE_CHECKING:
    from collections.abc import Callable

    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 8
BOUNCE: Final = (0, -1, -1, -1, 0, -1, -1, -1)
BOB: Final = (0, -1, 0, -1, 0, -1, 0, -1)

HAPPY_FLAP: Final = (-80, -60, -38, -50, -80, -60, -38, -50)
HAPPY_CREST: Final = (-5, 0, 5, 0, -5, 0, 5, 0)
HAPPY_FOOT: Final = (0, 1, 0, 0, 0, 1, 0, 0)
HAPPY_SPARKLES: Final[tuple[tuple[owl.Stamp, ...], ...]] = (
    ((props.SPARKLE, 25, 4),),
    ((props.SPARKLE, 25, 3), (props.SPARKLE_DOT, 4, 7)),
    ((props.SPARKLE_DOT, 26, 6), (props.SPARKLE, 3, 5)),
    ((props.SPARKLE, 3, 4),),
)
# Frames (of each 4) with arc eyes, and frames with the beak open
HAPPY_ARC_PHASES: Final = frozenset({1, 2})
HAPPY_BEAK_FRAMES: Final = frozenset({2, 6})

LAUGH_SHAKE: Final = (-1, 1, -1, 1, -1, 1, -1, 1)
LAUGH_FLAP: Final = (-70, -45, -70, -45, -70, -45, -70, -45)
LAUGH_SQUASH: Final = (0.0, 0.5, 0.0, 0.5, 0.0, 0.5, 0.0, 0.5)

LOVE_HEAD: Final = (-1, 0, 1, 0, -1, 0, 1, 0)
LOVE_WING_LEFT: Final = (-60, -45, -60, -75, -60, -45, -60, -75)
LOVE_WING_RIGHT: Final = (-60, -75, -60, -45, -60, -75, -60, -45)
LOVE_TAIL: Final = (-8, 0, 8, 0, -8, 0, 8, 0)

SURPRISED_POP: Final = (0, -2, -2, -2, -1, -1, -1, 0)
SURPRISED_SPREAD: Final = (-70, 25, 40, 35, 30, 30, 20, 10)
SURPRISED_FEET_FRAMES: Final = frozenset({1, 2})

CONFUSED_TILT: Final = (-1, -1, 0, 1, 1, 0, -1, 0)
CONFUSED_WING: Final = (-80, -70, -55, -50, -60, -75, -80, -80)
CONFUSED_BROW_FRAMES: Final = frozenset({2, 3, 4})
SPIRALS: Final = ('spiral_a', 'spiral_b', 'spiral_c', 'spiral_d')
# The question mark sits right for 3 frames of each 4, then left
QUESTION_RIGHT_PHASES: Final = 3


def happy(frame_index: int) -> owl.Pose:
    """Return a happy frame: bouncing, flapping, star eyes turning to arcs, sparkles.

    Returns:
        The pose.

    """
    flap = HAPPY_FLAP[frame_index]
    return owl.Pose(
        lift=BOUNCE[frame_index],
        wing_left=flap,
        wing_right=flap,
        cheeks=True,
        crest_angle=HAPPY_CREST[frame_index],
        eye_style='arc' if frame_index % 4 in HAPPY_ARC_PHASES else 'open',
        symbol_left='star',
        symbol_right='star',
        foot_left_lift=HAPPY_FOOT[frame_index],
        extras=HAPPY_SPARKLES[frame_index % 4],
        beak_open=1 if frame_index in HAPPY_BEAK_FRAMES else 0,
    )


def laugh(frame_index: int) -> owl.Pose:
    """Return a laugh frame: head shaking, arc eyes, tears flying.

    Returns:
        The pose.

    """
    shake = LAUGH_SHAKE[frame_index]
    flap = LAUGH_FLAP[frame_index]
    tears: tuple[owl.Stamp, ...] = (
        ((props.TEAR, 10, 15), (props.TEAR, 22, 15))
        if frame_index % 2 == 0
        else ((props.TEAR, 9, 17), (props.TEAR, 23, 17))
    )
    return owl.Pose(
        head_offset_x=shake,
        lift=BOB[frame_index],
        wing_left=flap,
        wing_right=flap,
        eye_style='arc',
        beak_open=1,
        cheeks=True,
        crest_angle=shake * 6,
        extras=tears,
        symbol_left='none',
        squash=LAUGH_SQUASH[frame_index],
    )


def love(frame_index: int) -> owl.Pose:
    """Return a love frame: heart eyes, swaying, hearts rising.

    Returns:
        The pose.

    """
    hearts: tuple[owl.Stamp, ...] = (
        (props.HEART_SMALL, 24 - (frame_index % 4), 8 - (frame_index % 4) * 2 + 4),
        (props.HEART, 3 + (frame_index % 3), 6 - frame_index % 4),
    )
    if frame_index % 2:
        hearts = (
            (props.HEART, 24, 5 - (frame_index % 4) // 2),
            (props.HEART_SMALL, 5, 7 - frame_index % 3),
        )
    return owl.Pose(
        lift=BOB[frame_index],
        head_offset_x=LOVE_HEAD[frame_index],
        symbol_left='heart',
        symbol_right='heart',
        symbol_color='L',
        cheeks=True,
        wing_left=LOVE_WING_LEFT[frame_index],
        wing_right=LOVE_WING_RIGHT[frame_index],
        extras=hearts,
        tail_swing=LOVE_TAIL[frame_index],
    )


def surprised(frame_index: int) -> owl.Pose:
    """Return a surprised frame: a pop up, wings flung open, dot eyes, exclamation marks.

    Returns:
        The pose.

    """
    spread = SURPRISED_SPREAD[frame_index]
    startled = frame_index >= 1
    marks: tuple[owl.Stamp, ...] = (
        ((props.EXCLAMATION, 25, 3), (props.EXCLAMATION, 5, 4)) if startled else ()
    )
    feet_lift = 1 if frame_index in SURPRISED_FEET_FRAMES else 0
    return owl.Pose(
        lift=SURPRISED_POP[frame_index],
        wing_left=spread,
        wing_right=spread,
        wing_mode='alternate',
        wing_cards=3,
        wing_spread=20.0,
        wing_length=7.5,
        wing_shoulder=5.0,
        symbol_left='dot',
        symbol_right='dot',
        beak_open=1 if startled else 0,
        crest_length=4.4 if startled else 5.2,
        crest_spread=44.0,
        extras=marks,
        foot_left_lift=feet_lift,
        foot_right_lift=feet_lift,
    )


def confused(frame_index: int) -> owl.Pose:
    """Return a confused frame: a tilting head, a spiral eye and a question mark.

    Returns:
        The pose.

    """
    tilt = CONFUSED_TILT[frame_index]
    marks: tuple[owl.Stamp, ...] = (
        ((props.QUESTION, 24, 3 + (frame_index % 3)),)
        if frame_index % 4 < QUESTION_RIGHT_PHASES
        else ((props.QUESTION, 4, 4),)
    )
    return owl.Pose(
        head_offset_x=tilt,
        crest_angle=tilt * 14,
        symbol_left=SPIRALS[frame_index % 4],
        symbol_right='question' if frame_index % 2 else 'dot',
        brow='raised' if frame_index in CONFUSED_BROW_FRAMES else '',
        wing_left=CONFUSED_WING[frame_index],
        wing_right=-80,
        tail_swing=tilt * 10,
        extras=marks,
    )


def emote(pose_for: Callable[[int], owl.Pose]) -> list[list[str]]:
    """Return an emote's eight frames.

    Returns:
        The frames.

    """
    return [owl.render(pose_for(index)) for index in range(FRAME_COUNT)]


def animations() -> list[Animation]:
    """Return the first five emotes.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_happy', 0.15, emote(happy)),
        ('emote_laugh', 0.1, emote(laugh)),
        ('emote_love', 0.18, emote(love)),
        ('emote_surprised', 0.12, emote(surprised)),
        ('emote_confused', 0.2, emote(confused)),
    ]
