"""Watt emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping).

Watt's bulb carries the mood: warm and steady when happy, flickering when puzzled, blazing when
startled. The head occupies x 7..25, y 5..17; props sit in the free corners.
"""

import math

from owl import EYE_GLYPHS, Pose, draw_owl, finalize_canvas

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

EYE_GLYPHS['heart'] = ['.m.m.', 'LMLLm', 'LLLLm', '.LLm.', '..m..']  # pink hearts for eyes

HEART_BIG = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY = ['m.m', 'mLm', '.m.']
SPARKLE = ['.r.', 'rQr', '.r.']
SPARKLE_DOT = ['r']
TEAR = ['.p.', 'pqp', '.q.']
SWEAT = ['.p', 'pq', '.q']
QUESTION = ['.sss.', 'sT.sT', '...sT', '..sT.', '..s..', '.....', '..s..']
QUESTION_SMALL = ['sss', 'T.s', '.sT', '...', '.s.']
EXCLAIM = ['vW', 'vW', 'vW', 'V.', 'vW', '..', 'vW']
SWIRL = ['sss', 's.T', 'sTT']


def build(pose: Pose, props: list[tuple[list[str], int, int]]) -> list[str]:
    canvas = draw_owl('s', pose, finalize=False)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    # Glad little hops: crouch, spring (feet up, shadow shrinks), land. Joyful ^ ^ eyes, the
    # bulb glowing warm with a soft halo, sparkles twinkling at the corners.
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames = []
    for index in range(8):
        pose = Pose(
            body_dy=crouch[index] - (air[index] if air[index] > 1 else 0),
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
        phase = index % 4
        props = [
            (SPARKLE if phase in (0, 2) else SPARKLE_DOT, 25 if phase < 2 else 26, 3 + phase),
            (SPARKLE_DOT if phase in (0, 2) else SPARKLE, 4 if phase in (0, 2) else 3, 6 - phase),
        ]
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[list[str]]:
    # Beak wide open, head and body shaking, > < eyes, tears flung outward, the bulb flickering
    # on every beat.
    frames = []
    for index in range(8):
        beat = index % 2
        pose = Pose(
            body_dy=beat,
            head_dx=-1 if beat else 1,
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
        props = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        frames.append(build(pose, props))
    return frames


def emote_love() -> list[list[str]]:
    # Heart eyes, a dreamy sway, the filament pulsing like a heartbeat, hearts drifting up.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            head_dx=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            brow_raise=1,
            brow_tilt=-1,
            tail_sway=(0.0, 1.0, 2.0, 1.0, 0.0, -1.0, -2.0, -1.0)[index],
            gem=0.5 + 0.45 * pulse,
            glow=0.3 + 0.4 * pulse,
        )
        props = [
            (HEART_SMALL if index % 2 == 0 else HEART_TINY, 2 + index % 3, 12 - index),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                22 + (index + 1) % 3,
                14 - ((index + 4) % 8),
            ),
        ]
        if index in (3, 4, 5):
            props.append((HEART_BIG, 23, 2))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A startled jump: eyes snap wide with pinprick pupils, brows fly up, wings fling open, the
    # beak gapes, feet leave the ground, the bulb blazes and a "!" pops up beside the head.
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 38, 34, 26, 20, 20, 20, 20)
    eyes = ('open', 'wide', 'wide', 'wide', 'wide', 'wide', 'open', 'open')
    frames = []
    for index in range(8):
        spread = index in (1, 2, 3)
        pose = Pose(
            body_dy=-air[index] // 2,
            eye_left=eyes[index],
            eye_right=eyes[index],
            brow_raise=2 if index in (1, 2, 3, 4) else 0,
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=6,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0 if index in (1, 2) else (0.5 if index in (3, 4) else 0.0),
            gem=1.0 if index in (1, 2, 3) else (0.7 if index in (4, 5) else 0.4),
            beak_open=2 if index in (1, 2, 3, 4) else 0,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props = []
        if index in (1, 2, 3, 4, 5):
            props.append((EXCLAIM, 26, 2 if index != 5 else 3))
        if index in (1, 2):
            props.append((SWEAT, 5, 4))
        frames.append(build(pose, props))
    return frames


def emote_confused() -> list[list[str]]:
    # "Watt?": head cocked side to side, mismatched eyes (one wide, one a swirl), brows at odds,
    # the bulb flickering dim and warm, a question mark and a puzzled swirl.
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = ('open', 'small', 'spiral', 'spiral', 'spiral', 'small', 'look_up', 'open')
    left_eye = ('look_right', 'open', 'open', 'wide', 'open', 'open', 'look_left', 'open')
    flicker = (0.4, 0.1, 0.6, 0.1, 0.55, 0.15, 0.6, 0.4)
    frames = []
    for index in range(8):
        pose = Pose(
            head_dx=tilt[index],
            head_dy=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left=left_eye[index],
            eye_right=right_eye[index],
            brow_raise=1 if tilt[index] <= 0 else 0,
            brow_tilt=-1 if index % 2 else 0,
            tail_sway=-tilt[index] * 2.0,
            gem=flicker[index],
        )
        props = []
        question_y = (2, 2, 3, 2, 3, 2, 3, 3)[index]
        props.append((
            QUESTION_SMALL if index % 2 else QUESTION,
            24 if index % 2 == 0 else 25,
            question_y,
        ))
        if index in (2, 3, 4):
            props.append((SWIRL, 3, 4 + (index - 2)))
        if index in (3, 4):
            props.append((SWEAT, 5, 2))
        frames.append(build(pose, props))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
