"""Argent emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.argent.owl import EYE_GLYPHS, Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.argent.owl import Canvas

# A prop: its bitmap and where it is stamped
type Prop = tuple[list[str], int, int]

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

# The shapes the base owl has, and filament shapes of this module's own (3 wide, 5 tall).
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

# Beak sizes for ``build_frame``: a small round gape, and a wide laugh
GAPE: Final = 1
WIDE_LAUGH: Final = 2
# The closed beak sits at x 15..16, y 15 before any offset; the open one starts a row lower
BEAK_LEFT: Final = 15
BEAK_TOP: Final = 16
# Laugh frames alternate this many frames between the two eye shapes
LAUGH_EYE_HOLD: Final = 2
LAUGH_SHAKE_PERIOD: Final = 4
# Frames of the happy hop and the love sway cycle
HAPPY_SPARKLE_PERIOD: Final = 4
HAPPY_SPARKLE_SPLIT: Final = 2
LOVE_HEART_CYCLE: Final = 3
LOVE_RISE_CYCLE: Final = 8
LOVE_RISE_OFFSET: Final = 4
LOVE_BIG_HEART_FRAMES: Final = frozenset({3, 4, 5})
SURPRISED_FRAMES: Final = frozenset({1, 2, 3, 4, 5})
SPREAD_FRAMES: Final = frozenset({1, 2, 3})
SWEAT_FRAMES: Final = frozenset({1, 2})
SURPRISED_PEAK_FRAMES: Final = frozenset({1, 2})
SURPRISED_LAST_EXCLAIM: Final = 5
CONFUSED_SWIRL_FRAMES: Final = frozenset({2, 3, 4})
CONFUSED_SWEAT_FRAMES: Final = frozenset({3, 4})
CONFUSED_SWIRL_FIRST: Final = 2
CONFUSED_LOOK_DEGREES: Final = 8
CONFUSED_QUESTION_RISE: Final = (2, 1, 2, 1, 2, 1, 2, 3)


def mouth(canvas: Canvas, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one."""
    left = BEAK_LEFT + pose.body_offset_x + pose.head_offset_x
    top = BEAK_TOP + pose.body_offset_y + pose.head_offset_y
    if size >= WIDE_LAUGH:  # wide laugh: dark pink interior, orange rim
        canvas.bitmap(rows=['.BBBB.', 'mLLLLm', '.tttt.'], x=left - 2, y=top)
    else:  # small round gape
        canvas.bitmap(rows=['BB', 'mm', 'tt'], x=left, y=top)


def build_frame(direction_pose: Pose, props: list[Prop], mouth_size: int = 0) -> Frame:
    """Draw the owl facing the viewer with an open beak and props, finished with its outline.

    Returns:
        The frame's 32 rows.

    """
    canvas = draw_owl('s', direction_pose, finalize=False, eye_glyphs=EYE_SHAPES)
    if mouth_size:
        mouth(canvas, direction_pose, mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    finalize_canvas(canvas, direction_pose)
    return canvas.rows()


def emote_happy() -> list[Frame]:
    """Glad little hops: crouch, spring (feet up, shadow shrinks), land, with twinkling sparkles.

    Returns:
        The frames.

    """
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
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
        phase = index % HAPPY_SPARKLE_PERIOD
        props: list[Prop] = [
            (
                SPARKLE if phase in {0, 2} else SPARKLE_DOT,
                25 if phase < HAPPY_SPARKLE_SPLIT else 26,
                3 + phase,
            ),
            (SPARKLE_DOT if phase in {0, 2} else SPARKLE, 4 if phase in {0, 2} else 3, 6 - phase),
        ]
        frames.append(build_frame(pose, props))
    return frames


def emote_laugh() -> list[Frame]:
    """Beak wide open, head and body shaking, XD eyes squeezing between ^ ^, tears flung out.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        beat = index % 2
        pose = Pose(
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            body_offset_y=beat,
            head_offset_x=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left' if index % LAUGH_SHAKE_PERIOD < LAUGH_EYE_HOLD else 'spike_fast',
            eye_right=(
                'laugh_right' if index % LAUGH_SHAKE_PERIOD < LAUGH_EYE_HOLD else 'spike_fast'
            ),
            glow=0.85,
            gem=0.8 + 0.2 * beat,
        )
        spray = index % LAUGH_SHAKE_PERIOD
        props: list[Prop] = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        frames.append(build_frame(pose, props, mouth_size=WIDE_LAUGH if beat == 0 else GAPE))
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
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            head_offset_x=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            glow=0.5 + 0.5 * pulse,
            gem=0.5 + 0.5 * pulse,
        )
        props: list[Prop] = [
            (
                HEART_SMALL if index % 2 == 0 else HEART_TINY,
                2 + index % LOVE_HEART_CYCLE,
                12 - index,
            ),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                24 + (index + 1) % LOVE_HEART_CYCLE,
                14 - ((index + LOVE_RISE_OFFSET) % LOVE_RISE_CYCLE),
            ),
        ]
        if index in LOVE_BIG_HEART_FRAMES:
            props.append((HEART_BIG, 24, 0))
        frames.append(build_frame(pose, props))
    return frames


def emote_surprised() -> list[Frame]:
    """A startled jump: filaments snap to wide zeros, wings fling open, the beak gapes.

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
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            eye_left=glyphs[index],
            eye_right=glyphs[index],
            wings='spread' if index in SPREAD_FRAMES else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=5,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0 if index in SURPRISED_PEAK_FRAMES else 0.7,
            gem=1.0 if index in SPREAD_FRAMES else 0.7,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props: list[Prop] = []
        if index in SURPRISED_FRAMES:
            props.append((EXCLAIM, 26, 1 if index != SURPRISED_LAST_EXCLAIM else 2))
        if index in SWEAT_FRAMES:
            props.append((SWEAT, 5, 4))
        mouth_size = GAPE if index in SURPRISED_FRAMES else 0
        frames.append(build_frame(pose, props, mouth_size=mouth_size))
    return frames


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
            eye_phase=index / FRAME_COUNT,
            tail_phase=index / FRAME_COUNT,
            head_offset_x=tilt[index],
            head_offset_y=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='sine',
            eye_right=right_eye[index],
            eye_look_azimuth=CONFUSED_LOOK_DEGREES * tilt[index],
            glow=0.55,
            gem=0.5 + 0.3 * (index % 2),
        )
        props: list[Prop] = [
            (
                QUESTION_SMALL if index % 2 else QUESTION,
                25 if index % 2 == 0 else 26,
                CONFUSED_QUESTION_RISE[index],
            )
        ]
        if index in CONFUSED_SWIRL_FRAMES:
            props.append((SWIRL, 3, 4 + (index - CONFUSED_SWIRL_FIRST)))
        if index in CONFUSED_SWEAT_FRAMES:
            props.append((SWEAT, 5, 2))
        frames.append(build_frame(pose, props))
    return frames


def animations() -> list[Animation]:
    """Return the five emotes of this part.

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
