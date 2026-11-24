"""Watt emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping).

Watt's bulb carries the mood: warm and steady when happy, flickering when puzzled, blazing when
startled. The head occupies x 7..25, y 5..17; props sit in the free corners.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.watt.owl import EYE_GLYPHS, Pose, draw_owl, finalize_canvas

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

# The owl's eye shapes, with pink hearts for eyes
EYE_SHAPES: Final = {**EYE_GLYPHS, 'heart': ['.m.m.', 'LMLLm', 'LLLLm', '.LLm.', '..m..']}

HEART_BIG: Final = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL: Final = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY: Final = ['m.m', 'mLm', '.m.']
SPARKLE: Final = ['.r.', 'rQr', '.r.']
SPARKLE_DOT: Final = ['r']
TEAR: Final = ['.p.', 'pqp', '.q.']
SWEAT: Final = ['.p', 'pq', '.q']
QUESTION: Final = ['.sss.', 'sT.sT', '...sT', '..sT.', '..s..', '.....', '..s..']
QUESTION_SMALL: Final = ['sss', 'T.s', '.sT', '...', '.s.']
EXCLAIM: Final = ['vW', 'vW', 'vW', 'V.', 'vW', '..', 'vW']
SWIRL: Final = ['sss', 's.T', 'sTT']

type Prop = tuple[list[str], int, int]


def build(pose: Pose, props: list[Prop]) -> Frame:
    """Draw the owl facing the viewer with its props, then outline it.

    Returns:
        The frame's rows.

    """
    canvas = draw_owl('s', pose, finalize=False, eye_glyphs=EYE_SHAPES)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


# Happy: a four-frame sparkle cycle; the first half of it draws the right sparkle further in
SPARKLE_CYCLE: Final = 4
SPARKLE_FULL_PHASES: Final = frozenset({0, 2})
SPARKLE_INNER_PHASES: Final = 2
# Higher than this in the air, the body rises with the feet
HIGH_AIR: Final = 1


def emote_happy() -> list[Frame]:
    """Glad little hops: crouch, spring (feet up, shadow shrinks), land.

    Joyful ^ ^ eyes, the bulb glowing warm with a soft halo, sparkles twinkling at the corners.

    Returns:
        The frames.

    """
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_offset_y=crouch[index] - (air[index] if air[index] > HIGH_AIR else 0),
            breath=1.0 if crouch[index] else 0.3,
            eye_left='joy',
            eye_right='joy',
            brow_raise=1 if index % 2 else 0,
            tail_sway=(-1.0, 1.0)[index % 2] * 2,
            gem=0.7 + 0.1 * (index % 2),
            glow=0.6,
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
            (SPARKLE_DOT if full else SPARKLE, 4 if full else 3, 6 - phase),
        ]
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[Frame]:
    """Beak wide open, head and body shaking, > < eyes, tears flung outward.

    The bulb flickers on every beat.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        beat = index % 2
        pose = Pose(
            body_offset_y=beat,
            head_offset_x=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left',
            eye_right='laugh_right',
            beak_open=3 if beat == 0 else 1,
            brow_raise=1,
            tail_sway=(-2.0, 2.0)[beat],
            gem=0.85 if beat else 0.55,
            glow=0.5 if beat else 0.0,
        )
        spray = index % 4
        props: list[Prop] = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        frames.append(build(pose, props))
    return frames


# Love: the big heart shows on these frames
BIG_HEART_FRAMES: Final = frozenset({3, 4, 5})


def emote_love() -> list[Frame]:
    """Heart eyes, a dreamy sway, the filament pulsing like a heartbeat, hearts drifting up.

    Returns:
        The frames.

    """
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    tail_sway = (0.0, 1.0, 2.0, 1.0, 0.0, -1.0, -2.0, -1.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            head_offset_x=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            brow_raise=1,
            brow_tilt=-1,
            tail_sway=tail_sway[index],
            gem=0.5 + 0.45 * pulse,
            glow=0.3 + 0.4 * pulse,
        )
        props: list[Prop] = [
            (HEART_SMALL if index % 2 == 0 else HEART_TINY, 2 + index % 3, 12 - index),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                22 + (index + 1) % 3,
                14 - ((index + 4) % 8),
            ),
        ]
        if index in BIG_HEART_FRAMES:
            props.append((HEART_BIG, 23, 2))
        frames.append(build(pose, props))
    return frames


# Surprised: the wings fling open, the glow and bulb are brightest, the brows and beak fly open,
# the "!" shows and the sweat drop on these frames
SPREAD_FRAMES: Final = frozenset({1, 2, 3})
BRIGHTEST_FRAMES: Final = frozenset({1, 2})
FADING_GLOW_FRAMES: Final = frozenset({3, 4})
WARM_BULB_FRAMES: Final = frozenset({4, 5})
STARTLED_FRAMES: Final = frozenset({1, 2, 3, 4})
EXCLAIM_FRAMES: Final = frozenset({1, 2, 3, 4, 5})
EXCLAIM_LOW_FRAME: Final = 5


def emote_surprised() -> list[Frame]:
    """A startled jump: eyes snap wide with pinprick pupils, brows fly up, wings fling open.

    The beak gapes, feet leave the ground, the bulb blazes and a "!" pops up beside the head.

    Returns:
        The frames.

    """
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 38, 34, 26, 20, 20, 20, 20)
    eyes = ('open', 'wide', 'wide', 'wide', 'wide', 'wide', 'open', 'open')
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        startled = index in STARTLED_FRAMES
        pose = Pose(
            body_offset_y=-air[index] // 2,
            eye_left=eyes[index],
            eye_right=eyes[index],
            brow_raise=2 if startled else 0,
            wings='spread' if index in SPREAD_FRAMES else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=6,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0
            if index in BRIGHTEST_FRAMES
            else (0.5 if index in FADING_GLOW_FRAMES else 0.0),
            gem=1.0 if index in SPREAD_FRAMES else (0.7 if index in WARM_BULB_FRAMES else 0.4),
            beak_open=2 if startled else 0,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props: list[Prop] = []
        if index in EXCLAIM_FRAMES:
            props.append((EXCLAIM, 26, 2 if index != EXCLAIM_LOW_FRAME else 3))
        if index in BRIGHTEST_FRAMES:
            props.append((SWEAT, 5, 4))
        frames.append(build(pose, props))
    return frames


# Confused: the frames the swirl and the sweat drop show
SWIRL_FRAMES: Final = frozenset({2, 3, 4})
SWIRL_FIRST_FRAME: Final = 2
CONFUSED_SWEAT_FRAMES: Final = frozenset({3, 4})


def emote_confused() -> list[Frame]:
    """Watt? Head cocked side to side, mismatched eyes (one wide, one a swirl), odd brows.

    The bulb flickers dim and warm; a question mark and a puzzled swirl.

    Returns:
        The frames.

    """
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = ('open', 'small', 'spiral', 'spiral', 'spiral', 'small', 'look_up', 'open')
    left_eye = ('look_right', 'open', 'open', 'wide', 'open', 'open', 'look_left', 'open')
    flicker = (0.4, 0.1, 0.6, 0.1, 0.55, 0.15, 0.6, 0.4)
    question_rows = (2, 2, 3, 2, 3, 2, 3, 3)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            head_offset_x=tilt[index],
            head_offset_y=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left=left_eye[index],
            eye_right=right_eye[index],
            brow_raise=1 if tilt[index] <= 0 else 0,
            brow_tilt=-1 if index % 2 else 0,
            tail_sway=-tilt[index] * 2.0,
            gem=flicker[index],
        )
        props: list[Prop] = [
            (
                QUESTION_SMALL if index % 2 else QUESTION,
                24 if index % 2 == 0 else 25,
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
