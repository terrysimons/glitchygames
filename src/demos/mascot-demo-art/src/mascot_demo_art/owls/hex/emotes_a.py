"""Hex emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.hex.owl import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_hex_digit,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_COUNT: Final = 8

# Reserved glyphs for this module: L m M p q r s T
PALETTE_EXTENSION: Final = {
    'L': (255, 92, 140),  # heart pink
    'm': (190, 36, 96),  # heart shade
    'M': (255, 184, 208),  # heart highlight
    'p': (150, 214, 255),  # tear / sweat light
    'q': (64, 140, 214),  # tear / sweat shade
    'r': (255, 232, 110),  # sparkle yellow
    's': (176, 128, 255),  # confusion violet
    'T': (104, 66, 190),  # confusion violet shade
}

# Extra filament shapes (3 wide, 5 tall), beside the owl's own.
EYE_SHAPES: Final = {
    **EYE_GLYPHS,
    'joy': ['.Q.', 'POP', 'O.O', '...', '...'],
    'laugh_left': ['O..', '.P.', '..Q', '.P.', 'O..'],
    'laugh_right': ['..O', '.P.', 'Q..', '.P.', '..O'],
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
type Digit = tuple[str, int, int]


def mouth(canvas: Canvas, *, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 15..16, y 15 before any offset)."""
    left = BEAK_LEFT + pose.body_offset_x + pose.head_offset_x
    top = BEAK_TOP + pose.body_offset_y + pose.head_offset_y
    if size >= WIDE_MOUTH:  # wide laugh: dark pink interior, orange rim
        canvas.bitmap(rows=['.BBBB.', 'mLLLLm', '.tttt.'], x=left - 2, y=top)
    else:  # small round gape
        canvas.bitmap(rows=['BB', 'mm', 'tt'], x=left, y=top)


def build(
    pose: Pose, props: list[Prop], mouth_size: int = 0, digits: list[Digit] | None = None
) -> Frame:
    """Draw the owl facing the viewer with its props, mouth and digits, then outline it.

    Returns:
        The frame's rows.

    """
    canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
    if mouth_size:
        mouth(canvas, pose=pose, size=mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    for digit, x, y in digits or []:
        draw_hex_digit(canvas, digit=digit, cell=(x, y))
    finalize_canvas(canvas, pose)
    return canvas.rows()


# Happy: a four-frame sparkle cycle; the first half of it draws the right sparkle further in
SPARKLE_CYCLE: Final = 4
SPARKLE_FULL_PHASES: Final = frozenset({0, 2})
# Happy: the first half of the loop shows the high digit and the second the low one
HAPPY_FIRST_HALF: Final = 4


def emote_happy() -> list[Frame]:
    """Return the happy frames: glad little hops, joyful ^ ^ filaments, twinkling sparkles.

    Returns:
        The frames.

    """
    # Glad little hops: crouch, spring (feet up, shadow shrinks), land.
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
        phase = index % SPARKLE_CYCLE
        full = phase in SPARKLE_FULL_PHASES
        props = [
            (SPARKLE if full else SPARKLE_DOT, 26, 14 - phase),
            (SPARKLE_DOT if full else SPARKLE, 3, 13 + phase),
        ]
        digits = [
            ('A' if index < HAPPY_FIRST_HALF else '7', 25, 2 + phase % 2),
            ('F' if index % 2 else 'C', 3, 3 - phase % 2),
        ]
        frames.append(build(pose, props, digits=digits))
    return frames


# Laugh: the first half of each four-frame beat squeezes the eyes into ^ ^
LAUGH_BEAT: Final = 4
LAUGH_SQUEEZED_FRAMES: Final = 2


def emote_laugh() -> list[Frame]:
    """Return the laugh frames: beak wide open, shaking, XD eyes, tears flung outward.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        beat = index % 2
        squeezed = index % LAUGH_BEAT < LAUGH_SQUEEZED_FRAMES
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
        spray = index % LAUGH_BEAT
        props = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        digits = [('1', 25, 1 + beat), ('0', 3, 2 - beat)]
        frames.append(build(pose, props, mouth_size=2 if beat == 0 else 1, digits=digits))
    return frames


# Love: frames in which a big heart floats up the right side
BIG_HEART_FRAMES: Final = frozenset({3, 4, 5})


def emote_love() -> list[Frame]:
    """Return the love frames: heart filaments, a dreamy sway, hearts drifting up.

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
                23 + (index + 1) % 3,
                14 - ((index + 4) % 8),
            ),
        ]
        if index in BIG_HEART_FRAMES:
            props.append((HEART_BIG, 23, 0))
        frames.append(build(pose, props))
    return frames


# Surprised: the startled frames, in which the "!" shows, the wings fling open and the beak gapes
JUMP_FRAMES: Final = frozenset({1, 2})
SPREAD_FRAMES: Final = frozenset({1, 2, 3})
EXCLAIM_FRAMES: Final = frozenset({1, 2, 3, 4, 5})
SWEAT_FRAMES: Final = frozenset({1, 2})
SHOCK_DIGIT_FRAMES: Final = frozenset({2, 3, 4})
# The "!" drops a pixel on the last frame it shows
LOWEST_EXCLAIM_FRAME: Final = 5


def emote_surprised() -> list[Frame]:
    """Return the surprised frames: a startled jump, wings flung open, a "!" by the head.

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
            wings='spread' if index in SPREAD_FRAMES else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=5,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0 if index in JUMP_FRAMES else 0.7,
            gem=1.0 if index in SPREAD_FRAMES else 0.7,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props: list[Prop] = []
        if index in EXCLAIM_FRAMES:
            props.append((EXCLAIM, 25, 2 if index == LOWEST_EXCLAIM_FRAME else 1))
        if index in SWEAT_FRAMES:
            props.append((SWEAT, 5, 4))
        digits = [('F', 2, 0), ('F', 6, 0)] if index in SHOCK_DIGIT_FRAMES else []
        mouth_size = 1 if index in EXCLAIM_FRAMES else 0
        frames.append(build(pose, props, mouth_size=mouth_size, digits=digits))
    return frames


# Confused: frames in which the swirl and the sweat drop show, and in which a digit floats up
SWIRL_FRAMES: Final = frozenset({2, 3, 4})
SWIRL_FIRST_FRAME: Final = 2
CONFUSED_SWEAT_FRAMES: Final = frozenset({3, 4})
CONFUSED_DIGIT_FRAMES: Final = frozenset({1, 2, 5, 6})


def emote_confused() -> list[Frame]:
    """Return the confused frames: a cocked head, mismatched filaments, a puzzled swirl.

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
        question_y = (2, 1, 2, 1, 2, 1, 2, 3)[index]
        props = [
            (
                QUESTION_SMALL if index % 2 else QUESTION,
                25 if index % 2 == 0 else 26,
                question_y,
            )
        ]
        digits = [('E', 3, 1 + index % 3)] if index in CONFUSED_DIGIT_FRAMES else []
        if index in SWIRL_FRAMES:
            props.append((SWIRL, 3, 4 + (index - SWIRL_FIRST_FRAME)))
        if index in CONFUSED_SWEAT_FRAMES:
            props.append((SWEAT, 5, 2))
        frames.append(build(pose, props, digits=digits))
    return frames


def animations() -> list[Animation]:
    """Return the five emote animations of part A.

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
