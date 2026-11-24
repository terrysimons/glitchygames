"""Henry emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

import math
from operator import itemgetter
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.henry.emotes_a import build
from mascot_demo_art.owls.henry.owl import (
    TUFT_LENGTH,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.henry.emotes_a import Prop

FRAME_COUNT: Final = 8

Z_BIG: Final = ['gggg', '..g.', '.g..', 'gggg']
Z_SMALL: Final = ['ggg', '.g.', 'ggg']
STEAM: Final = ['.g.', 'ggg', '.g.']
ANGER_MARK: Final = ['u.u', '.u.', 'u.u']
TEAR_DROP: Final = ['p', 'q']
BULB: Final = [
    '..vvv..',
    '.vwvvV.',
    'vwvvvvV',
    'vvvvvvV',
    '.vvvvV.',
    '..vvV..',
    '..HiH..',
    '..hHh..',
    '...h...',
]

# Sad: the head dips deepest, the beak sighs and the monocle slips on these frames
DEEP_DIP_FRAMES: Final = frozenset({3, 4})
SIGH_FRAME: Final = 3
MONOCLE_SLIP_FRAMES: Final = frozenset({3, 4, 5})
# The right tear falls on the first six frames of each eight
RIGHT_TEAR_FRAMES: Final = 6


def emote_sad() -> list[Frame]:
    """Everything sags: coils droop, head dips, brows slope up in the middle, tears fall.

    The monocle slips, and a slow sigh lifts the chest.

    Returns:
        The frames.

    """
    sighs = (0.0, 0.3, 0.7, 1.0, 0.7, 0.3, 0.0, 0.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            head_offset_y=1 + (1 if index in DEEP_DIP_FRAMES else 0),
            breath=sighs[index],
            eye_left='open',
            eye_right='open',
            eye_lid=0.3,
            eye_tilt=-1.0,
            look_y=-0.3,
            brow_tilt=-1.0,
            brow_left=-0.4,
            brow_right=-0.4,
            beak_open=1 if index == SIGH_FRAME else 0,
            monocle_offset_y=1 if index in MONOCLE_SLIP_FRAMES else 0,
            tuft_length_left=TUFT_LENGTH - 1.2,
            tuft_length_right=TUFT_LENGTH - 1.2,
            tuft_angle_left=-8.0,
            tuft_angle_right=8.0,
            tuft_curl_left=-11.0,
            tuft_curl_right=11.0,
            coil_phase=0.02 * index,
            tail_lift=-1.0,
        )
        fall = (index * 2) % 8
        props: list[Prop] = []
        if index % 8 < RIGHT_TEAR_FRAMES:
            props.append((TEAR_DROP, 19, 16 + fall))
        props.append((TEAR_DROP, 12, 16 + (fall + 4) % 8))
        frames.append(build(pose, props))
    return frames


def emote_angry() -> list[Frame]:
    """Furious: brows slammed down, bristling coils, a trembling body, snapping beak.

    Steam puffs from both sides and a red anger mark flashes.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        shake = (1, -1, 1, -1, 1, -1, 1, -1)[index]
        pose = Pose(
            body_offset_x=shake if index % 2 == 0 else 0,
            breath=1.0,
            eye_left='open',
            eye_right='open',
            eye_lid=0.15,
            eye_tilt=1.0,
            brow_tilt=1.0,
            brow_left=-0.3,
            brow_right=-0.3,
            beak_open=1 if index % 3 == 0 else 0,
            tuft_angle_left=-14.0 + 3.0 * shake,
            tuft_angle_right=14.0 + 3.0 * shake,
            tuft_length_left=TUFT_LENGTH,
            tuft_length_right=TUFT_LENGTH,
            coil_phase=0.2 * index,
            tail_swing=2.0 * shake,
            tail_lift=3.0,
            monocle_offset_y=0,
        )
        rise = index % 4
        props: list[Prop] = [
            (STEAM, 2 - rise // 2, 12 - rise * 2),
            (STEAM, 27 + rise // 2, 12 - ((rise + 2) % 4) * 2),
        ]
        if index % 2 == 0:
            props.append((ANGER_MARK, 24, 3))
        frames.append(build(pose, props))
    return frames


# Sleepy: a lid this closed is drawn as the closed-eye arc; the yawn and the monocle slip frames
CLOSED_LID: Final = 0.95
YAWN_FRAMES: Final = frozenset({2, 3})
SLEEPY_MONOCLE_FRAMES: Final = frozenset({3, 4})


def emote_sleepy() -> list[Frame]:
    """Drowsing: the lids sink, the head nods toward the bow tie, the coils sag, a yawn, Zs.

    Returns:
        The frames.

    """
    lids = (0.35, 0.55, 0.8, 1.0, 1.0, 0.85, 0.6, 0.4)
    nod = (0, 1, 2, 3, 3, 2, 1, 0)
    breaths = (0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        closed = lids[index] >= CLOSED_LID
        pose = Pose(
            head_offset_y=nod[index],
            breath=breaths[index],
            eye_left='arc_down' if closed else 'open',
            eye_right='arc_down' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            look_y=-0.3,
            brow_tilt=-0.4,
            beak_open=1 if index in YAWN_FRAMES else 0,
            monocle_offset_y=1 if index in SLEEPY_MONOCLE_FRAMES else 0,
            tuft_length_left=TUFT_LENGTH - 0.3 * nod[index],
            tuft_length_right=TUFT_LENGTH - 0.3 * nod[index],
            tuft_angle_left=-3.0 * nod[index],
            tuft_angle_right=3.0 * nod[index],
            tuft_curl_left=-3.0 * nod[index],
            tuft_curl_right=3.0 * nod[index],
            coil_phase=0.02 * index,
            tail_lift=-0.5,
        )
        props: list[Prop] = []
        for shift, bitmap, column in ((0, Z_SMALL, 23), (4, Z_BIG, 26)):
            step = (index + shift) % 8
            row = 11 - step
            if row >= 0:
                props.append((bitmap, column - (1 if step % 2 else 0), row))
        frames.append(build(pose, props))
    return frames


def emote_thinking() -> list[Frame]:
    """The AI loading animation: eyes drift up and to the side, the coils spin.

    A cyan spark runs up both coils, a glint circles the monocle, and three cyan dots fill in.

    Returns:
        The frames.

    """
    lit_dots = (1, 1, 2, 2, 3, 3, 0, 0)
    breaths = (0.0, 0.2, 0.4, 0.2, 0.0, 0.2, 0.4, 0.2)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        spark = (index / 8.0) * 1.5 - 0.2
        pose = Pose(
            head_offset_x=1,
            head_turn=-8.0,
            eye_left='open',
            eye_right='open',
            eye_lid=0.15,
            look_x=-0.45,
            look_y=0.45,
            brow_left=-0.2,
            brow_right=0.7,
            monocle_glint=index / 8.0,
            coil_phase=index / 8.0,
            tuft_spark=spark if spark <= 1.0 else -1.0,
            tuft_angle_left=-2.0,
            tuft_angle_right=2.0,
            tuft_length_left=TUFT_LENGTH,
            tuft_length_right=TUFT_LENGTH,
            breath=breaths[index],
            tail_swing=math.sin(2 * math.pi * index / 8.0),
        )
        props: list[Prop] = []
        for dot in range(3):
            glyph = 'c' if dot < lit_dots[index] else 'd'
            props.append(([glyph * 2, glyph * 2], 23 + dot * 3, 12))
        frames.append(build(pose, props))
    return frames


# Idea: the eyes widen and the arc jumps from this frame; the bulb pops up from the next, full
# size from the one after, flashing its rays on those frames
IDEA_FRAME: Final = 2
BULB_FRAME: Final = 3
FULL_BULB_FRAME: Final = 4
FLASH_FRAMES: Final = frozenset({4, 5})
IDEA_BEAK_FRAMES: Final = frozenset({3, 4})
COIL_TIPS: Final = 2


def draw_current(canvas: Canvas, *, frame_index: int) -> None:
    """A zigzag arc of cyan current jumping between the two coil tips, if both were drawn."""
    if len(canvas.tips) != COIL_TIPS:
        return
    (left_x, left_y, _), (right_x, _, _) = sorted(canvas.tips, key=itemgetter(0))
    left_x += 1
    span = right_x - left_x
    for step in range(span + 1):
        zig = (-1, 0, 1, 0)[(step + frame_index) % 4]
        canvas.paint(
            x=left_x + step,
            y=left_y + 1 + zig,
            glyph='C' if (step + frame_index) % 2 == 0 else 'c',
        )


def draw_bulb(canvas: Canvas, *, frame_index: int) -> None:
    """The light bulb: small on the first frame it shows, then full size with rays."""
    if frame_index < BULB_FRAME:
        return
    full = frame_index >= FULL_BULB_FRAME
    rows = BULB if full else [row[1:-1] for row in BULB[1:-2]]
    offset = 0 if full else 1
    canvas.bitmap(rows=rows, x=23 + offset, y=2 + (0 if full else offset))
    if full:
        rays = ((22, 2), (30, 2), (21, 6), (30, 6)) if frame_index in FLASH_FRAMES else ((26, 0),)
        for x, y in rays:
            canvas.paint(x=x, y=y, glyph='v')


def emote_idea() -> list[Frame]:
    """Eureka: eyes widen, the coils spring straight up and a cyan arc jumps between the tips.

    Then a bulb pops up with rays; a small hop of delight.

    Returns:
        The frames.

    """
    hops = (0, 0, 0, -1, -1, 0, 0, 0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        lit = index >= IDEA_FRAME
        hop = hops[index]
        pose = Pose(
            body_offset_y=hop,
            eye_left='wide' if lit else 'open',
            eye_right='wide' if lit else 'open',
            look_y=0.0 if lit else 0.4,
            brow_left=1.0 if lit else 0.2,
            brow_right=1.0 if lit else 0.2,
            beak_open=1 if index in IDEA_BEAK_FRAMES else 0,
            left_foot_lift=-hop * 2,
            right_foot_lift=-hop * 2,
            shadow=1.0 + 0.2 * hop,
            tuft_angle_left=9.0 if lit else 0.0,
            tuft_angle_right=-9.0 if lit else 0.0,
            tuft_length_left=TUFT_LENGTH if lit else TUFT_LENGTH - 0.4,
            tuft_length_right=TUFT_LENGTH if lit else TUFT_LENGTH - 0.4,
            coil_phase=index * 0.17,
            tail_lift=1.5 if lit else 0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        finalize_canvas(canvas, pose)
        if lit:
            draw_current(canvas, frame_index=index)
        draw_bulb(canvas, frame_index=index)
        frames.append(canvas.rows())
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
        ('emote_thinking', 0.16, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
