"""Emotes, part two: sad, angry, sleepy, thinking, idea (facing the viewer, 8 frames each)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.augur import owl, props
from mascot_demo_art.owls.augur.emotes_a import SPIRALS, emote

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

SAD_TAIL: Final = (-6, -4, 0, 4, 6, 4, 0, -4)

ANGRY_SHAKE: Final = (-1, 1, -1, 1, 0, 0, -1, 1)
ANGRY_FOOT: Final = (0, 1, 0, 0, 0, 0, 0, 1)

SLEEPY_NOD: Final = (0, 0, 1, 1, 2, 1, 0, 0)
SLEEPY_LID: Final = (0.6, 0.8, 1.0, 1.0, 1.0, 1.0, 0.8, 0.6)
SLEEPY_SQUASH: Final = (0.0, 0.3, 0.5, 0.6, 0.5, 0.3, 0.0, 0.0)
SLEEPY_TAIL: Final = (0, 2, 3, 3, 3, 2, 0, 0)
SLEEPY_ZEDS: Final[tuple[tuple[owl.Stamp, ...], ...]] = (
    (),
    ((props.Z_SMALL, 23, 7),),
    ((props.Z_SMALL, 23, 6),),
    ((props.Z_SMALL, 24, 5), (props.Z_LARGE, 22, 8)),
    ((props.Z_SMALL, 24, 4), (props.Z_LARGE, 23, 6)),
    ((props.Z_LARGE, 24, 4),),
    ((props.Z_LARGE, 25, 3),),
    (),
)

THINKING_HEAD: Final = (-1, -1, 0, 1, 1, 1, 0, -1)
THINKING_CREST: Final = (-6, 0, 6, 0, -6, 0, 6, 0)
THINKING_TAIL: Final = (-4, 0, 4, 0, -4, 0, 4, 0)
THINKING_DOTS: Final = 3
# The right wing lifts a little for the second half of the loop
THINKING_LIFT_FROM: Final = 4

IDEA_HOP: Final = (0, 0, -1, -1, -1, 0, 0, 0)
IDEA_WING: Final = (-80, -80, -30, -5, -30, -60, -80, -80)
IDEA_FLASH_FRAMES: Final = frozenset({2, 3, 4})
IDEA_RAY_FRAMES: Final = frozenset({3, 4, 5})
# The frame the idea lands on: eyes turn to stars, the beak opens, cheeks glow from here
IDEA_FRAME: Final = 3
IDEA_RAYS: Final[tuple[owl.Stamp, ...]] = (
    (props.RAY_SHORT, 21, 1),
    (props.RAY_SHORT, 29, 2),
    (props.RAY_SHORT, 20, 5),
    (props.RAY_SHORT, 29, 7),
)


def sad(frame_index: int) -> owl.Pose:
    """Return a sad frame: a low head, sad brows, drooping wings and crest, falling tears.

    Returns:
        The pose.

    """
    fall = frame_index % 4
    tears: tuple[owl.Stamp, ...] = (
        (props.TEAR, 10, 15 + fall * 2),
        (props.TEAR, 22, 16 + ((frame_index + 2) % 4) * 2),
    )
    return owl.Pose(
        head_offset_y=1,
        squash=-0.4,
        lid=0.4,
        brow='sad',
        symbol_left='dot',
        symbol_right='dot',
        wing_left=-88,
        wing_right=-88,
        crest_angle=-14 if frame_index % 2 else -18,
        crest_length=4.5,
        crest_spread=26.0,
        tail_swing=SAD_TAIL[frame_index],
        extras=tears,
        lift=0.0,
    )


def angry(frame_index: int) -> owl.Pose:
    """Return an angry frame: shaking, angry brows, red cross eyes, a pulsing vein and steam.

    Returns:
        The pose.

    """
    shake = ANGRY_SHAKE[frame_index]
    pulse = frame_index % 2
    veins: tuple[owl.Stamp, ...] = (
        ((props.ANGER_VEIN, 24, 3 + pulse), (props.STEAM, 5, 3 - pulse))
        if pulse
        else ((props.ANGER_VEIN, 24, 4),)
    )
    return owl.Pose(
        body_offset_x=shake,
        brow='angry',
        symbol_left='cross',
        symbol_right='cross',
        symbol_color='u',
        wing_left=-52 - pulse * 8,
        wing_right=-52 - pulse * 8,
        wing_cards=3,
        crest_length=6.0,
        crest_spread=42.0,
        beak_open=pulse,
        squash=0.5 * pulse,
        tail_swing=shake * 10,
        extras=veins,
        foot_left_lift=ANGRY_FOOT[frame_index],
    )


def sleepy(frame_index: int) -> owl.Pose:
    """Return a sleepy frame: nodding, lids closing, zeds rising.

    Returns:
        The pose.

    """
    nod = SLEEPY_NOD[frame_index]
    return owl.Pose(
        head_offset_y=nod,
        squash=SLEEPY_SQUASH[frame_index],
        lid=SLEEPY_LID[frame_index],
        symbol_left='dot',
        symbol_right='dot',
        wing_left=-86,
        wing_right=-86,
        crest_angle=-8 * nod,
        crest_length=5.0,
        extras=SLEEPY_ZEDS[frame_index],
        tail_swing=SLEEPY_TAIL[frame_index],
    )


def thinking(frame_index: int) -> owl.Pose:
    """Return a thinking frame (the AI loading animation): spiral eyes and three dots lighting.

    Returns:
        The pose.

    """
    spiral = SPIRALS[frame_index % 4]
    lit = frame_index % 4
    dots: tuple[owl.Stamp, ...] = tuple(
        (props.DOT_LIT if slot <= lit - 1 else props.DOT_DIM, 21 + slot * 3, 3)
        for slot in range(THINKING_DOTS)
    )
    return owl.Pose(
        head_offset_x=THINKING_HEAD[frame_index],
        symbol_left=spiral,
        symbol_right=spiral,
        wing_left=-80,
        wing_right=-80 if frame_index < THINKING_LIFT_FROM else -70,
        crest_angle=THINKING_CREST[frame_index],
        tail_swing=THINKING_TAIL[frame_index],
        extras=dots,
    )


def idea(frame_index: int) -> owl.Pose:
    """Return an idea frame: a bulb appears and lights, the wings fling up, star eyes.

    Returns:
        The pose.

    """
    bulb: tuple[owl.Stamp, ...] = ()
    if frame_index >= 1:
        bulb = ((props.BULB, 22, 2 + (1 if frame_index == 1 else 0)),)
    rays = IDEA_RAYS if frame_index in IDEA_RAY_FRAMES else ()
    symbol = 'bang' if frame_index < IDEA_FRAME else 'star'
    return owl.Pose(
        lift=IDEA_HOP[frame_index],
        symbol_left=symbol,
        symbol_right=symbol,
        wing_left=IDEA_WING[frame_index],
        wing_right=IDEA_WING[frame_index],
        wing_mode='alternate' if frame_index in IDEA_FLASH_FRAMES else 'red',
        cheeks=frame_index >= IDEA_FRAME,
        beak_open=1 if frame_index == IDEA_FRAME else 0,
        crest_angle=0,
        extras=bulb + rays,
    )


def animations() -> list[Animation]:
    """Return the last five emotes.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_sad', 0.2, emote(sad)),
        ('emote_angry', 0.1, emote(angry)),
        ('emote_sleepy', 0.25, emote(sleepy)),
        ('emote_thinking', 0.16, emote(thinking)),
        ('emote_idea', 0.18, emote(idea)),
    ]
