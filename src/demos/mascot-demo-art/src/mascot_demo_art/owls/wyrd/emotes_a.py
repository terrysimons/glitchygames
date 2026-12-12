"""Wyrd emotes, set A: happy, laugh, love, surprised, confused (facing the viewer, looping).

Eight frames each.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.wyrd.owl import (
    EYE_GLYPHS,
    Canvas,
    Pose,
    draw_owl,
    finalize_canvas,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_COUNT: Final = 8

# Reserved glyphs for this module: j J l L m M p q
PALETTE_EXTENSION: Final = {
    'L': (255, 104, 150),  # heart pink
    'm': (190, 40, 100),  # heart shade
    'M': (255, 190, 212),  # heart highlight
    'p': (156, 216, 255),  # tear light
    'q': (70, 142, 214),  # tear shade
    'j': (190, 150, 255),  # confusion violet
    'J': (110, 76, 190),  # confusion violet shade
}

# The eye shapes the owl's own set holds plus this module's (the owl's set is never changed)
EYE_SHAPES: Final = {
    **EYE_GLYPHS,
    'heart': ['L.L', 'LML', '.L.'],  # pink hearts for eyes
    'mismatch_small': ['...', 'Y0Y', '...'],
}
# Laugh: a mouth of at least this size is the wide gape
WIDE_MOUTH: Final = 2
# Sparkle frames of a happy cycle: the phases with the large sparkle on top
BIG_SPARKLE_PHASES: Final = frozenset({0, 2})
# The first of these phases (0 and 1) put the sparkle at the left of its pair
LEFT_SPARKLE_PHASES: Final = 2
# Love: frames with the big heart; surprised: frames with the wings spread, the exclamation mark
# and the sweat drop; confused: frames of the swirl and the sweat drop
BIG_HEART_FRAMES: Final = frozenset({3, 4, 5})
SPREAD_FRAMES: Final = frozenset({1, 2, 3})
STARTLED_FRAMES: Final = frozenset({1, 2})
EXCLAIM_FRAMES: Final = frozenset({1, 2, 3, 4, 5})
LAST_EXCLAIM_FRAME: Final = 5
SWIRL_FRAMES: Final = frozenset({2, 3, 4})
CONFUSED_SWEAT_FRAMES: Final = frozenset({3, 4})

HEART_BIG = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY = ['m.m', 'mLm', '.m.']
SPARKLE = ['.P.', 'PQP', '.P.']
SPARKLE_DOT = ['P']
TEAR = ['.p.', 'pqp', '.q.']
SWEAT = ['.p', 'pq', '.q']
QUESTION = ['.jjj.', 'j...J', '...jJ', '..jJ.', '..j..', '.....', '..j..']
QUESTION_SMALL = ['jjj', 'J.j', '.jJ', '...', '.j.']
EXCLAIM = ['OP', 'OP', 'OP', 'O.', 'OP', '..', 'OP']
SWIRL = ['jjj', 'j.J', 'jJJ']


def mouth(canvas: Canvas, *, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 15..16 before any offset)."""
    left = 15 + pose.body_offset_x + pose.head_offset_x
    top = round(11.6 + 4.0) + pose.body_offset_y + pose.head_offset_y
    if size >= WIDE_MOUTH:  # wide laugh: dark gape, pale rim
        canvas.bitmap(rows=['.BBBB.', 'B0000B', '.0mm0.', '..tt..'], x=left - 2, y=top - 1)
    else:  # small round gape
        canvas.bitmap(rows=['BB', '00', 'tt'], x=left, y=top)


def build(*, pose: Pose, props: list[tuple[list[str], int, int]], mouth_size: int = 0) -> list[str]:
    """Draw the owl facing the viewer, add the props and the mouth, and finalize.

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


def emote_happy() -> list[Frame]:
    """Return the happy emote's frames.

    Returns:
        The frames.

    """
    # Glad little hops with ^ ^ eyes, threads streaming up and out, gold sparkles twinkling.
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_offset_y=crouch[index] - air[index] // 2,
            breath=1.0 if crouch[index] else 0.3,
            eye_left='happy',
            eye_right='happy',
            glow=0.6,
            gem=0.9,
            thread=1.3,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        phase = index % 4
        props = [
            (
                SPARKLE if phase in BIG_SPARKLE_PHASES else SPARKLE_DOT,
                26 if phase < LEFT_SPARKLE_PHASES else 27,
                4 + phase,
            ),
            (
                SPARKLE_DOT if phase in BIG_SPARKLE_PHASES else SPARKLE,
                3 if phase in BIG_SPARKLE_PHASES else 2,
                7 - phase,
            ),
        ]
        frames.append(build(pose=pose, props=props))
    return frames


def emote_laugh() -> list[Frame]:
    """Return the laugh emote's frames.

    Returns:
        The frames.

    """
    # Beak wide, head and body shaking, squeezed > < eyes, tears flung outward.
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        beat = index % 2
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            tail_sway=2.0,
            body_offset_y=beat,
            head_offset_x=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left',
            eye_right='laugh_right',
            glow=0.6,
            gem=0.8 + 0.2 * beat,
            thread=1.2,
        )
        spray = index % 4
        props = [
            (TEAR, 3 - min(spray, 1), 9 + spray),
            (TEAR, 26 + min(spray, 1), 9 + spray),
        ]
        frames.append(build(pose=pose, props=props, mouth_size=2 if beat == 0 else 1))
    return frames


def emote_love() -> list[Frame]:
    """Return the love emote's frames.

    Returns:
        The frames.

    """
    # Heart eyes, a dreamy sway, the spindle bead pulsing, hearts drifting up on both sides.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_offset_x=sway[index],
            head_turn=(0, 0, 4, 4, 0, 0, -4, -4)[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            glow=0.4 + 0.5 * pulse,
            gem=0.5 + 0.5 * pulse,
        )
        props = [
            (HEART_SMALL if index % 2 == 0 else HEART_TINY, 2 + index % 3, 14 - index),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                23 + (index + 1) % 3,
                15 - ((index + 4) % 8),
            ),
        ]
        if index in BIG_HEART_FRAMES:
            props.append((HEART_BIG, 23, 0))
        frames.append(build(pose=pose, props=props))
    return frames


def emote_surprised() -> list[Frame]:
    """Return the surprised emote's frames.

    Returns:
        The frames.

    """
    # A startled jump: eyes snap wide, wings fling open, beak gapes, feet leave the ground, "!" pops
    # up.
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 36, 30, 22, 20, 20, 20, 20)
    eyes = ('open', 'wide', 'wide', 'wide', 'wide', 'open', 'open', 'open')
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        spread = index in SPREAD_FRAMES
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            body_offset_y=-(air[index] // 2),
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=8.5,
            wing_chord=5,
            shadow=1.0 - 0.2 * air[index],
            glow=0.8 if index in STARTLED_FRAMES else 0.4,
            gem=1.0 if index in SPREAD_FRAMES else 0.7,
            thread=1.4 if spread else 1.0,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props: list[tuple[list[str], int, int]] = []
        if index in EXCLAIM_FRAMES:
            props.append((EXCLAIM, 26, 1 if index != LAST_EXCLAIM_FRAME else 2))
        if index in STARTLED_FRAMES:
            props.append((SWEAT, 4, 4))
        frames.append(build(pose=pose, props=props, mouth_size=1 if index in EXCLAIM_FRAMES else 0))
    return frames


def emote_confused() -> list[Frame]:
    """Return the confused emote's frames.

    Returns:
        The frames.

    """
    # Head cocked side to side, mismatched eyes (wide and slit), a slow swirl and a question mark.
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    left_eye = ('open', 'open', 'wide', 'wide', 'slit', 'open', 'open', 'open')
    right_eye = ('open', 'slit', 'slit', 'open', 'wide', 'wide', 'slit', 'open')
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_offset_x=tilt[index],
            head_offset_y=1 if abs(tilt[index]) else 0,
            head_turn=12.0 * tilt[index],
            breath=0.3 + 0.2 * (index % 2),
            eye_left=left_eye[index],
            eye_right=right_eye[index],
            eye_look_azimuth=8 * tilt[index],
            glow=0.3,
            gem=0.5 + 0.3 * (index % 2),
        )
        props = [
            (
                QUESTION_SMALL if index % 2 else QUESTION,
                25 if index % 2 == 0 else 26,
                (2, 1, 2, 1, 2, 1, 2, 3)[index],
            )
        ]
        if index in SWIRL_FRAMES:
            props.append((SWIRL, 2, 4 + (index - 2)))
        if index in CONFUSED_SWEAT_FRAMES:
            props.append((SWEAT, 4, 2))
        frames.append(build(pose=pose, props=props))
    return frames


def animations() -> list[Animation]:
    """Return the five emote animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        ('emote_happy', 0.16, emote_happy()),
        ('emote_laugh', 0.11, emote_laugh()),
        ('emote_love', 0.2, emote_love()),
        ('emote_surprised', 0.13, emote_surprised()),
        ('emote_confused', 0.22, emote_confused()),
    ]
