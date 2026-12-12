"""Patch emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.patch.owl import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_COUNT: Final = 8

# Extra sewn pupil shapes (3 wide, 5 tall), beside the owl's own
EYE_SHAPES: Final = {
    **EYE_GLYPHS,
    'joy': ['.Q.', 'POP', 'O.O', '...', '...'],
    'laugh_left': ['O..', '.P.', '..Q', '.P.', 'O..'],
    'laugh_right': ['..O', '.P.', 'Q..', '.P.', '..O'],
    'wide': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
    'heart': ['...', 'm.m', 'LML', '.L.', '...'],  # pink hearts on the screens
}

HEART_BIG: Final = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL: Final = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY: Final = ['m.m', 'mLm', '.m.']
SPARKLE: Final = ['.r.', 'rQr', '.r.']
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
BEAK_TOP: Final = 16

type Prop = tuple[list[str], int, int]


def mouth(canvas: Canvas, *, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 15..16, y 15 before any offset)."""
    left = BEAK_LEFT + pose.body_offset_x + pose.head_offset_x
    top = BEAK_TOP + pose.body_offset_y + pose.head_offset_y
    if size >= WIDE_MOUTH:  # wide laugh: dark pink interior, orange rim
        canvas.bitmap(rows=['.BBBB.', 'mLLLLm', '.tttt.'], x=left - 2, y=top)
    else:  # small round gape
        canvas.bitmap(rows=['BB', 'mm', 'tt'], x=left, y=top)


def build(pose: Pose, props: list[Prop], mouth_size: int = 0) -> Frame:
    """Draw the owl facing the viewer with its props, then outline it.

    Returns:
        The frame's rows.

    """
    canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
    if mouth_size:
        mouth(canvas, pose=pose, size=mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


# The sparkles twinkle in a four-frame cycle; their phases 0 and 2 are the big ones, and the
# first two phases put the right-hand one a column further left
SPARKLE_BIG_PHASES: Final = frozenset({0, 2})
SPARKLE_NEAR_PHASES: Final = frozenset({0, 1})


def emote_happy() -> list[Frame]:
    """Glad little hops: crouch, spring (feet up, shadow shrinks), land.

    Joyful sewn eyes, sparkles twinkling at the corners.

    Returns:
        The frames.

    """
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=crouch[index],
            breath=1.0 if crouch[index] else 0.3,
            eye_left='joy' if index % 2 == 0 else 'sine_fast',
            eye_right='joy' if index % 2 == 0 else 'sine_fast',
            glow=0.8,
            gem=0.9,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        phase = index % 4
        big = phase in SPARKLE_BIG_PHASES
        props = [
            (
                SPARKLE if big else SPARKLE_DOT,
                25 if phase in SPARKLE_NEAR_PHASES else 26,
                3 + phase,
            ),
            (SPARKLE_DOT if big else SPARKLE, 4 if big else 3, 6 - phase),
        ]
        frames.append(build(pose, props))
    return frames


# The laugh's eyes squeeze between ^ ^ for this many frames of each four
LAUGH_EYES_FRAMES: Final = 2


def emote_laugh() -> list[Frame]:
    """Beak wide open, head and body shaking, XD eyes squeezing between ^ ^, tears flung outward.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        beat = index % 2
        squeezed = index % 4 < LAUGH_EYES_FRAMES
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=beat,
            head_offset_x=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left' if squeezed else 'spike_fast',
            eye_right='laugh_right' if squeezed else 'spike_fast',
            glow=0.85,
            gem=0.8 + 0.2 * beat,
        )
        spray = index % 4
        props = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        frames.append(build(pose, props, mouth_size=2 if beat == 0 else 1))
    return frames


def emote_love() -> list[Frame]:
    """Heart-shaped filaments, a dreamy sway, and hearts drifting up from both sides.

    Returns:
        The frames.

    """
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_offset_x=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            glow=0.5 + 0.5 * pulse,
            gem=0.5 + 0.5 * pulse,
        )
        props = [
            (HEART_SMALL if index % 2 == 0 else HEART_TINY, 2 + index % 3, 12 - index),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                24 + (index + 1) % 3,
                14 - ((index + 4) % 8),
            ),
        ]
        if index in {3, 4, 5}:
            props.append((HEART_BIG, 24, 0))
        frames.append(build(pose, props))
    return frames


# The startled jump: the wings fling open on these frames, the "!" shows on these (dropping a
# row on the last) and the sweat on the first two
SURPRISED_WINGS_OPEN: Final = frozenset({1, 2, 3})
SURPRISED_BRIGHT: Final = frozenset({1, 2})
SURPRISED_EXCLAIM: Final = frozenset({1, 2, 3, 4, 5})
SURPRISED_EXCLAIM_LOW: Final = 5


def emote_surprised() -> list[Frame]:
    """A startled jump: filaments snap from a dot to wide zeros, wings fling open, beak gapes.

    The feet leave the ground and a "!" pops up beside the head.

    Returns:
        The frames.

    """
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 40, 35, 25, 20, 20, 20, 20)
    glyphs = ('dot', 'spike_fast', 'spike_fast', 'spike', 'spike', 'spike', 'sine', 'dot')
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            eye_left=glyphs[index],
            eye_right=glyphs[index],
            wings='spread' if index in SURPRISED_WINGS_OPEN else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=5,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0 if index in SURPRISED_BRIGHT else 0.7,
            gem=1.0 if index in SURPRISED_WINGS_OPEN else 0.7,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props: list[Prop] = []
        if index in SURPRISED_EXCLAIM:
            props.append((EXCLAIM, 26, 1 if index != SURPRISED_EXCLAIM_LOW else 2))
        if index in SURPRISED_BRIGHT:
            props.append((SWEAT, 5, 4))
        mouth_size = 1 if index in SURPRISED_EXCLAIM else 0
        frames.append(build(pose, props, mouth_size=mouth_size))
    return frames


# The confused swirl shows on these frames, and the sweat on the last two of them
CONFUSED_SWIRL: Final = frozenset({2, 3, 4})
CONFUSED_SWEAT: Final = frozenset({3, 4})


def emote_confused() -> list[Frame]:
    """Head cocked side to side, mismatched filaments (zero and question), a puzzled swirl.

    Returns:
        The frames.

    """
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = (
        'question',
        'question',
        'square',
        'spiral',
        'spiral',
        'question',
        'square',
        'sine_slow',
    )
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_offset_x=tilt[index],
            head_offset_y=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='sine',
            eye_right=right_eye[index],
            eye_look_azimuth=8 * tilt[index],
            glow=0.55,
            gem=0.5 + 0.3 * (index % 2),
        )
        props: list[Prop] = []
        question_y = (2, 1, 2, 1, 2, 1, 2, 3)[index]
        props.append((
            QUESTION_SMALL if index % 2 else QUESTION,
            25 if index % 2 == 0 else 26,
            question_y,
        ))
        if index in CONFUSED_SWIRL:
            props.append((SWIRL, 3, 4 + (index - 2)))
        if index in CONFUSED_SWEAT:
            props.append((SWEAT, 5, 2))
        frames.append(build(pose, props))
    return frames


def animations() -> list[Animation]:
    """Return the set A emotes.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
