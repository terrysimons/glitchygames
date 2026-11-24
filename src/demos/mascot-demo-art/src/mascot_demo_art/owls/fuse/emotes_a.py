"""Fuse emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping).

The head occupies x 8..25, y 3..16 and the tube x 11..22, so props sit in the corners and are
drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.fuse.owl import Canvas, Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_COUNT: Final = 8

HEART_BIG: Final = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL: Final = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY: Final = ['m.m', 'mLm', '.m.']
SPARKLE: Final = ['.r.', 'rWr', '.r.']
SPARKLE_CYAN: Final = ['.c.', 'cCc', '.c.']
SPARKLE_DOT: Final = ['r']
TEAR: Final = ['.p.', 'pqp', '.q.']
SWEAT: Final = ['.p', 'pq', '.q']
QUESTION: Final = ['.sss.', 'sT.sT', '...sT', '..sT.', '..s..', '.....', '..s..']
QUESTION_SMALL: Final = ['sss', 'T.s', '.sT', '...', '.s.']
EXCLAIM: Final = ['OP', 'OP', 'OP', 'O.', 'OP', '..', 'OP']
SWIRL: Final = ['sss', 's.T', 'sTT']

# A mouth this size or more is the wide laugh
WIDE_MOUTH: Final = 2
# The closed beak's top-left before any offset
BEAK_LEFT: Final = 15
BEAK_TOP: Final = 11

type Prop = tuple[list[str], int, int]


def mouth(canvas: Canvas, *, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 16, y 11..12 before any offset)."""
    left = BEAK_LEFT + pose.body_offset_x + pose.head_offset_x
    top = BEAK_TOP + pose.body_offset_y + pose.head_offset_y
    if size >= WIDE_MOUTH:  # wide laugh: dark pink interior, yellow rim
        canvas.bitmap(rows=['.BBB.', 'mLLLm', '.ttt.'], x=left - 1, y=top)
    else:  # small round gape
        canvas.bitmap(rows=['BBB', 'mLm', '.t.'], x=left, y=top)


def build(pose: Pose, props: list[Prop], mouth_size: int = 0) -> Frame:
    """Draw the owl facing the viewer with its props, then outline it.

    Returns:
        The frame's rows.

    """
    canvas = draw_owl('s', pose, finalize=False)
    if mouth_size:
        mouth(canvas, pose=pose, size=mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


# Happy: a four-frame sparkle cycle; the first half of it draws the right sparkle further in
SPARKLE_CYCLE: Final = 4
SPARKLE_FULL_PHASES: Final = frozenset({0, 2})
CYAN_SPARKLE_PHASES: Final = frozenset({1, 3})
SPARKLE_INNER_PHASES: Final = 2


def emote_happy() -> list[Frame]:
    """Glad little hops: crouch, spring (feet up, shadow shrinks), land.

    Joyful ^ ^ eyes, a warm glowing wire, sparkles twinkling at the corners.

    Returns:
        The frames.

    """
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            breath=1.0 if crouch[index] else 0.3,
            eye_left='joy' if index % 2 == 0 else 'open',
            eye_right='joy' if index % 2 == 0 else 'open',
            wire_phase=index / 8.0,
            tail_phase=index / 8.0,
            heat=0.3 + 0.08 * (index % 2),
            glow=0.3,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        phase = index % SPARKLE_CYCLE
        full = phase in SPARKLE_FULL_PHASES
        props: list[Prop] = [
            (
                SPARKLE if full else SPARKLE_DOT,
                25 if phase < SPARKLE_INNER_PHASES else 26,
                3 + phase,
            ),
            (
                SPARKLE_CYAN if phase in CYAN_SPARKLE_PHASES else SPARKLE_DOT,
                4 if full else 3,
                6 - phase,
            ),
        ]
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[Frame]:
    """Beak wide open, body and head shaking, eyes squeezed shut, tears flung outward.

    The wire giggles (it flickers brighter and dimmer on every beat).

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        beat = index % 2
        pose = Pose(
            head_offset_x=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='joy',
            eye_right='joy',
            wire_phase=index / 4.0,
            wire_wiggle=1.0,
            heat=0.45 if beat else 0.25,
            glow=0.3,
            tail_phase=index / 4.0,
            tuft_lift=1.0 if beat else 0.0,
        )
        spray = index % 4
        props: list[Prop] = [
            (TEAR, 5 - spray // 2, 8 + spray),
            (TEAR, 24 + spray // 2, 8 + spray),
        ]
        frames.append(build(pose, props, mouth_size=2 if beat == 0 else 1))
    return frames


# Love: the big heart shows on these frames
BIG_HEART_FRAMES: Final = frozenset({3, 4, 5})


def emote_love() -> list[Frame]:
    """Heart eyes, a dreamy sway, the wire swelling like a heartbeat, and hearts drifting up.

    Returns:
        The frames.

    """
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            head_offset_x=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            wire_phase=index / 8.0,
            tail_phase=index / 8.0,
            heat=0.22 + 0.25 * pulse,
            glow=0.15 + 0.25 * pulse,
        )
        props: list[Prop] = [
            (HEART_SMALL if index % 2 == 0 else HEART_TINY, 2 + index % 3, 12 - index),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                23 + (index + 1) % 3,
                14 - ((index + 4) % 8),
            ),
        ]
        if index in BIG_HEART_FRAMES:
            props.append((HEART_BIG, 23, 2))
        frames.append(build(pose, props))
    return frames


# Surprised: the wings fling open, the wire flares and the halo blazes, the beak gapes, the "!"
# shows and the sweat drop on these frames; higher than this in the air, the body rises
SPREAD_FRAMES: Final = frozenset({1, 2, 3})
FLARE_FRAMES: Final = frozenset({1, 2})
GAPE_FRAMES: Final = frozenset({1, 2, 3, 4})
EXCLAIM_FRAMES: Final = frozenset({1, 2, 3, 4, 5})
EXCLAIM_LOW_FRAME: Final = 5
HIGH_AIR: Final = 1


def emote_surprised() -> list[Frame]:
    """A startled jump: the wire flares white-hot, eyes go huge, wings fling open, beak gapes.

    The feet leave the ground and a "!" pops up beside the head.

    Returns:
        The frames.

    """
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 40, 35, 25, 20, 20, 20, 20)
    heats = (0.25, 1.5, 1.5, 0.9, 0.6, 0.4, 0.3, 0.25)
    eyes = ('open', 'wide', 'wide', 'wide', 'wide', 'open', 'open', 'open')
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        spread = index in SPREAD_FRAMES
        flare = index in FLARE_FRAMES
        pose = Pose(
            body_offset_y=-1 if air[index] > HIGH_AIR else 0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=8,
            wing_chord=5,
            wire_phase=index / 8.0,
            wire_wiggle=2.0 if flare else 1.0,
            tail_phase=index / 8.0,
            tuft_lift=2.0 if spread else 0.0,
            heat=heats[index],
            glow=0.8 if flare else 0.3,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
            beak_open=1 if index in GAPE_FRAMES else 0,
        )
        props: list[Prop] = []
        if index in EXCLAIM_FRAMES:
            props.append((EXCLAIM, 26, 2 if index != EXCLAIM_LOW_FRAME else 3))
        if flare:
            props.append((SWEAT, 5, 4))
        frames.append(build(pose, props))
    return frames


# Confused: the frames the swirl and the sweat drop show
SWIRL_FRAMES: Final = frozenset({2, 3, 4})
SWIRL_FIRST_FRAME: Final = 2
CONFUSED_SWEAT_FRAMES: Final = frozenset({3, 4})


def emote_confused() -> list[Frame]:
    """Head cocked side to side, mismatched eyes, a wire that flickers and breaks, question marks.

    Returns:
        The frames.

    """
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = ('open', 'question', 'spiral', 'spiral', 'spiral', 'question', 'open', 'open')
    gaps = (2, 5, 3, 6, 4, 2, 5, -1)
    question_rows = (3, 2, 3, 2, 3, 2, 3, 4)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            head_offset_x=tilt[index],
            head_offset_y=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='open',
            eye_right=right_eye[index],
            pupil_offset_x=tilt[index],
            wire_phase=index / 8.0,
            wire_wiggle=2.0,
            wire_gap=gaps[index],
            heat=0.28 + 0.1 * (index % 2),
            tail_phase=index / 8.0,
        )
        props: list[Prop] = [
            (
                QUESTION_SMALL if index % 2 else QUESTION,
                25 if index % 2 == 0 else 26,
                question_rows[index],
            )
        ]
        if index in SWIRL_FRAMES:
            props.append((SWIRL, 3, 4 + (index - SWIRL_FIRST_FRAME)))
        if index in CONFUSED_SWEAT_FRAMES:
            props.append((SWEAT, 5, 2))
        frames.append(build(pose, props))
    return frames


def animations() -> list[Animation]:
    """Return emotes happy, laugh, love, surprised and confused.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
