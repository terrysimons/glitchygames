"""Wyrd emotes, set A: happy, laugh, love, surprised, confused (facing the viewer, 8 frames, looping)."""

import math

from owl import EYE_GLYPHS, Pose, draw_owl, finalize_canvas

# Reserved glyphs for this module: j J l L m M p q
PALETTE_EXTENSION = {
    'L': (255, 104, 150),  # heart pink
    'm': (190, 40, 100),  # heart shade
    'M': (255, 190, 212),  # heart highlight
    'p': (156, 216, 255),  # tear light
    'q': (70, 142, 214),  # tear shade
    'j': (190, 150, 255),  # confusion violet
    'J': (110, 76, 190),  # confusion violet shade
}

EYE_GLYPHS['heart'] = ['L.L', 'LML', '.L.']  # pink hearts for eyes
EYE_GLYPHS['mismatch_small'] = ['...', 'Y0Y', '...']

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


def mouth(canvas, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 15..16 before any offset)."""
    left = 15 + pose.body_dx + pose.head_dx
    top = round(11.6 + 4.0) + pose.body_dy + pose.head_dy
    if size >= 2:  # wide laugh: dark gape, pale rim
        canvas.bitmap(['.BBBB.', 'B0000B', '.0mm0.', '..tt..'], left - 2, top - 1)
    else:  # small round gape
        canvas.bitmap(['BB', '00', 'tt'], left, top)


def build(pose: Pose, props: list[tuple[list[str], int, int]], mouth_size: int = 0) -> list[str]:
    canvas = draw_owl('s', pose, finalize=False)
    if mouth_size:
        mouth(canvas, pose, mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    # Glad little hops with ^ ^ eyes, threads streaming up and out, gold sparkles twinkling.
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames = []
    for index in range(8):
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_dy=crouch[index] - air[index] // 2,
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
            (SPARKLE if phase in (0, 2) else SPARKLE_DOT, 26 if phase < 2 else 27, 4 + phase),
            (SPARKLE_DOT if phase in (0, 2) else SPARKLE, 3 if phase in (0, 2) else 2, 7 - phase),
        ]
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[list[str]]:
    # Beak wide, head and body shaking, squeezed > < eyes, tears flung outward.
    frames = []
    for index in range(8):
        beat = index % 2
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            tail_sway=2.0,
            body_dy=beat,
            head_dx=-1 if beat else 1,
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
        frames.append(build(pose, props, mouth_size=2 if beat == 0 else 1))
    return frames


def emote_love() -> list[list[str]]:
    # Heart eyes, a dreamy sway, the spindle bead pulsing, hearts drifting up on both sides.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_dx=sway[index],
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
        if index in (3, 4, 5):
            props.append((HEART_BIG, 23, 0))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A startled jump: eyes snap wide, wings fling open, beak gapes, feet leave the ground, "!" pops up.
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 36, 30, 22, 20, 20, 20, 20)
    eyes = ('open', 'wide', 'wide', 'wide', 'wide', 'open', 'open', 'open')
    frames = []
    for index in range(8):
        spread = index in (1, 2, 3)
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            body_dy=-(air[index] // 2),
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=8.5,
            wing_chord=5,
            shadow=1.0 - 0.2 * air[index],
            glow=0.8 if index in (1, 2) else 0.4,
            gem=1.0 if index in (1, 2, 3) else 0.7,
            thread=1.4 if spread else 1.0,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props = []
        if index in (1, 2, 3, 4, 5):
            props.append((EXCLAIM, 26, 1 if index != 5 else 2))
        if index in (1, 2):
            props.append((SWEAT, 4, 4))
        frames.append(build(pose, props, mouth_size=1 if index in (1, 2, 3, 4, 5) else 0))
    return frames


def emote_confused() -> list[list[str]]:
    # Head cocked side to side, mismatched eyes (wide and slit), a slow swirl and a question mark.
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    left_eye = ('open', 'open', 'wide', 'wide', 'slit', 'open', 'open', 'open')
    right_eye = ('open', 'slit', 'slit', 'open', 'wide', 'wide', 'slit', 'open')
    frames = []
    for index in range(8):
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_dx=tilt[index],
            head_dy=1 if abs(tilt[index]) else 0,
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
        if index in (2, 3, 4):
            props.append((SWIRL, 2, 4 + (index - 2)))
        if index in (3, 4):
            props.append((SWEAT, 4, 2))
        frames.append(build(pose, props))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.16, emote_happy()),
        ('emote_laugh', 0.11, emote_laugh()),
        ('emote_love', 0.2, emote_love()),
        ('emote_surprised', 0.13, emote_surprised()),
        ('emote_confused', 0.22, emote_confused()),
    ]
