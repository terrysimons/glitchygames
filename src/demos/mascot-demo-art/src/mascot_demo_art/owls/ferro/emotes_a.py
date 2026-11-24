"""Ferro emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math
from typing import Final

from mascot_demo_art.owls.ferro.parts import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

# Reserved glyphs for this module: L m M p q r s T
PALETTE_EXTENSION = {
    'L': (255, 92, 140),  # heart pink
    'm': (190, 36, 96),  # heart shade
    'M': (255, 184, 208),  # heart highlight
    'p': (150, 214, 255),  # tear / sweat light
    'q': (64, 140, 214),  # tear / sweat shade
    'r': (255, 232, 110),  # sparkle yellow
    's': (176, 128, 255),  # confusion violet
    'T': (104, 66, 190),  # confusion violet shade
}

# The base eye shapes and this module's own (3 wide, 5 tall). O pupil, P deep iris, Q glint.
EYE_SHAPES: Final = {
    **EYE_GLYPHS,
    'joy': ['...', '.O.', 'O.O', '...', '...'],  # a happy ^
    'laugh_left': ['O..', '.P.', '..Q', '.P.', 'O..'],
    'laugh_right': ['..O', '.P.', 'Q..', '.P.', '..O'],
    'heart': ['...', 'm.m', 'LML', '.L.', '...'],  # pink hearts in the irises
}

HEART_BIG = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY = ['m.m', 'mLm', '.m.']
SPARKLE = ['.r.', 'rQr', '.r.']
SPARKLE_DOT = ['r']
TEAR = ['.p.', 'pqp', '.q.']
SWEAT = ['.p', 'pq', '.q']
QUESTION = ['.sss.', 'sT.sT', '...sT', '..sT.', '..s..', '.....', '..s..']
QUESTION_SMALL = ['sss', 'T.s', '.sT', '...', '.s.']
EXCLAIM = ['OP', 'OP', 'OP', 'O.', 'OP', '..', 'OP']
SWIRL = ['sss', 's.T', 'sTT']

type Prop = tuple[list[str], int, int]  # a bitmap and the (x, y) of its top-left

WIDE_MOUTH: Final = 2  # mouth size of a wide laugh (1 is a small gape)
SPARKLE_FIRST_HALF: Final = 2  # the first frames of each 4 put the sparkle at the left column
LAUGH_OPEN_FRAMES: Final = 2  # the laugh eyes squeeze for the first frames of each 4
STARTLED_LAST_FRAME: Final = 5  # the "!" stays up to here; it sits one pixel lower on it


def mouth(canvas: Canvas, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 15..16, y 15 before any offset)."""
    left = 15 + pose.body_offset_x + pose.head_offset_x
    top = 16 + pose.body_offset_y + pose.head_offset_y
    if size >= WIDE_MOUTH:  # wide laugh: dark pink interior, orange rim
        canvas.bitmap(rows=['.BBBB.', 'mLLLLm', '.tttt.'], x=left - 2, y=top)
    else:  # small round gape
        canvas.bitmap(rows=['BB', 'mm', 'tt'], x=left, y=top)


def build(direction_pose: Pose, props: list[Prop], mouth_size: int = 0) -> list[str]:
    """Draw one frame facing the viewer: the owl, its open beak, the props, the outline.

    Returns:
        The frame's 32 rows.
    """
    canvas = draw_owl('s', direction_pose, finalize=False, eye_glyphs=EYE_SHAPES)
    if mouth_size:
        mouth(canvas, pose=direction_pose, size=mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    finalize_canvas(canvas, direction_pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    """Glad little hops: crouch, spring (feet up, shadow shrinks), land.

    Joyful ^ ^ eyes, sparkles twinkling at the corners.

    Returns:
        The frames.
    """
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames: list[list[str]] = []
    for index in range(8):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=crouch[index],
            breath=1.0 if crouch[index] else 0.3,
            eye_left='joy' if index % 2 == 0 else 'open',
            eye_right='joy' if index % 2 == 0 else 'open',
            glow=0.8,
            gem=0.9,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        phase = index % 4
        props: list[Prop] = [
            (
                SPARKLE if phase in {0, 2} else SPARKLE_DOT,
                25 if phase < SPARKLE_FIRST_HALF else 26,
                3 + phase,
            ),
            (SPARKLE_DOT if phase in {0, 2} else SPARKLE, 4 if phase in {0, 2} else 3, 6 - phase),
        ]
        frames.append(build(direction_pose=pose, props=props))
    return frames


def emote_laugh() -> list[list[str]]:
    """Beak wide open, head and body shaking, tears flung outward.

    XD eyes squeezing between ^ ^.

    Returns:
        The frames.
    """
    frames: list[list[str]] = []
    for index in range(8):
        beat = index % 2
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=beat,
            head_offset_x=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left' if index % 4 < LAUGH_OPEN_FRAMES else 'wide',
            eye_right='laugh_right' if index % 4 < LAUGH_OPEN_FRAMES else 'wide',
            glow=0.85,
            gem=0.8 + 0.2 * beat,
        )
        spray = index % 4
        props: list[Prop] = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        frames.append(build(direction_pose=pose, props=props, mouth_size=2 if beat == 0 else 1))
    return frames


def emote_love() -> list[list[str]]:
    """Heart-shaped pupils, a dreamy sway, and hearts drifting up from both sides.

    Returns:
        The frames.
    """
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames: list[list[str]] = []
    for index in range(8):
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
        props: list[Prop] = [
            (HEART_SMALL if index % 2 == 0 else HEART_TINY, 3 + index % 3, 12 - index),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                22 + (index + 1) % 3,
                14 - ((index + 4) % 8),
            ),
        ]
        if index in {3, 4, 5}:
            props.append((HEART_BIG, 23, 0))
        frames.append(build(direction_pose=pose, props=props))
    return frames


def emote_surprised() -> list[list[str]]:
    """A startled jump: pupils snap from a pinprick to wide, wings fling open, beak gapes.

    The feet leave the ground and a "!" pops up beside the head.

    Returns:
        The frames.
    """
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 40, 35, 25, 20, 20, 20, 20)
    glyphs = ('dot', 'wide', 'wide', 'wide', 'wide', 'wide', 'open', 'dot')
    frames: list[list[str]] = []
    for index in range(8):
        spread = index in {1, 2, 3}
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            eye_left=glyphs[index],
            eye_right=glyphs[index],
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=5,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0 if index in {1, 2} else 0.7,
            gem=1.0 if index in {1, 2, 3} else 0.7,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props: list[Prop] = []
        if index in {1, 2, 3, 4, 5}:
            props.append((EXCLAIM, 26, 1 if index != STARTLED_LAST_FRAME else 2))
        if index in {1, 2}:
            props.append((SWEAT, 5, 4))
        mouth_size = 1 if index in {1, 2, 3, 4, 5} else 0
        frames.append(build(direction_pose=pose, props=props, mouth_size=mouth_size))
    return frames


def emote_confused() -> list[list[str]]:
    """Head cocked side to side, mismatched eyes (round pupil and question mark), a swirl.

    Returns:
        The frames.
    """
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = ('question', 'question', 'open', 'spiral', 'spiral', 'question', 'open', 'open')
    frames: list[list[str]] = []
    for index in range(8):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_offset_x=tilt[index],
            head_offset_y=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='open',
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
        if index in {2, 3, 4}:
            props.append((SWIRL, 3, 4 + (index - 2)))
        if index in {3, 4}:
            props.append((SWEAT, 5, 2))
        frames.append(build(direction_pose=pose, props=props))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    """Return the module's animations: (namespace, frame interval, frames).

    Returns:
        The animations.
    """
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
