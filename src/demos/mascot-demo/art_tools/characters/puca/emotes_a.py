"""Puca emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math

from owl import Pose, draw_owl, finalize_canvas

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


def mouth(canvas, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 15..16, y 15 before any offset)."""
    left = 15 + pose.body_dx + pose.head_dx
    top = 15 + pose.body_dy + pose.head_dy
    if size >= 2:  # wide laugh: dark pink interior, orange rim
        canvas.bitmap(['.BBBB.', 'mLLLLm', '.tttt.'], left - 2, top)
    else:  # small round gape
        canvas.bitmap(['BB', 'mm', 'tt'], left, top)


def build(
    direction_pose: Pose, props: list[tuple[list[str], int, int]], mouth_size: int = 0
) -> list[str]:
    canvas = draw_owl('s', direction_pose, finalize=False)
    if mouth_size:
        mouth(canvas, direction_pose, mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    finalize_canvas(canvas, direction_pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    # Glad little hops: crouch, spring (feet up, shadow shrinks), land. Happy arch eyes, the brow
    # lifts flat, and a horse's mane flares up on the springs (the trickster shifts shape for joy).
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    mane = (0.0, 0.4, 1.0, 0.6, 0.0, 0.4, 1.0, 0.6)
    frames = []
    for index in range(8):
        pose = Pose(
            tail_phase=index / 8.0,
            body_dy=crouch[index],
            breath=1.0 if crouch[index] else 0.3,
            eye_left='joy' if index % 2 == 0 else 'open',
            eye_right='joy' if index % 2 == 0 else 'open',
            brow_left=0.1,
            brow_right=0.1,
            mane=mane[index],
            glow=0.6,
            gem=0.9,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
            tail_lift=float(air[index]),
        )
        phase = index % 4
        props = [
            (SPARKLE if phase in (0, 2) else SPARKLE_DOT, 25 if phase < 2 else 26, 3 + phase),
            (SPARKLE_DOT if phase in (0, 2) else SPARKLE, 4 if phase in (0, 2) else 3, 6 - phase),
        ]
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[list[str]]:
    # Beak wide open, head and body shaking, squeezed > < eyes, hare ears bouncing, tears flung out.
    frames = []
    for index in range(8):
        beat = index % 2
        pose = Pose(
            tail_phase=index / 8.0,
            body_dy=beat,
            head_dx=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left' if index % 4 < 2 else 'joy',
            eye_right='laugh_right' if index % 4 < 2 else 'joy',
            brow_left=0.0,
            brow_right=0.0,
            hare=0.6 if beat else 0.2,
            tail_lift=float(beat),
            glow=0.6,
            gem=0.8 + 0.2 * beat,
        )
        spray = index % 4
        props = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        frames.append(build(pose, props, mouth_size=2 if beat == 0 else 1))
    return frames


def emote_love() -> list[list[str]]:
    # Heart eyes, a dreamy sway, ears drooping soft and floppy, hearts drifting up.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            tail_phase=index / 8.0,
            head_dx=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            brow_left=0.0,
            brow_right=0.0,
            hare=0.7,
            ear_bend=3.0 + pulse,
            glow=0.4 + 0.4 * pulse,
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
        if index in (3, 4, 5):
            props.append((HEART_BIG, 24, 1))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A startled jump: eyes snap wide, wings fling open, hare ears shoot straight up, beak gapes,
    # feet leave the ground, a gold "!" pops up beside the head.
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 40, 35, 25, 20, 20, 20, 20)
    hare = (0.0, 1.0, 1.0, 0.8, 0.5, 0.2, 0.0, 0.0)
    frames = []
    for index in range(8):
        spread = index in (1, 2, 3)
        pose = Pose(
            tail_phase=index / 8.0,
            eye_left='dot' if index == 0 else 'wide',
            eye_right='dot' if index == 0 else 'wide',
            brow_left=0.0,
            brow_right=0.0,
            hare=hare[index],
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=5,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0 if index in (1, 2) else 0.5,
            gem=1.0 if index in (1, 2, 3) else 0.7,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
            body_dy=-1 if index in (2, 3) else 0,
        )
        props = []
        if index in (1, 2, 3, 4, 5):
            props.append((EXCLAIM, 26, 1 if index != 5 else 2))
        if index in (1, 2):
            props.append((SWEAT, 5, 4))
        mouth_size = 1 if index in (1, 2, 3, 4, 5) else 0
        frames.append(build(pose, props, mouth_size=mouth_size))
    return frames


def emote_confused() -> list[list[str]]:
    # Head cocked side to side, mismatched eyes (open and question), one ear flopping, a half-grown
    # goat horn flickering, a puzzled swirl.
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = ('question', 'question', 'open', 'spiral', 'spiral', 'question', 'open', 'open')
    frames = []
    for index in range(8):
        pose = Pose(
            tail_phase=index / 8.0,
            head_dx=tilt[index],
            head_dy=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='open',
            eye_right=right_eye[index],
            eye_look_azimuth=10 * tilt[index],
            brow_left=0.0 if index % 4 < 2 else 0.8,
            brow_right=0.8 if index % 4 < 2 else 0.0,
            hare=0.5 + 0.2 * (index % 2),
            ear_bend=-2.0 * tilt[index] + 1.0,
            goat=0.5 if index in (3, 4) else 0.0,
            glow=0.4,
            gem=0.5 + 0.3 * (index % 2),
        )
        props = []
        question_y = (2, 1, 2, 1, 2, 1, 2, 3)[index]
        props.append((
            QUESTION_SMALL if index % 2 else QUESTION,
            25 if index % 2 == 0 else 26,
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
