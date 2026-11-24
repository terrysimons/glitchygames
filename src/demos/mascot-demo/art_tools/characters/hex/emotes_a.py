"""Hex emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math

from owl import EYE_GLYPHS, Pose, draw_hex_digit, draw_owl, finalize_canvas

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

# Extra filament shapes (3 wide, 5 tall), registered at import as MODEL.md allows.
EYE_GLYPHS['joy'] = ['.Q.', 'POP', 'O.O', '...', '...']
EYE_GLYPHS['laugh_left'] = ['O..', '.P.', '..Q', '.P.', 'O..']
EYE_GLYPHS['laugh_right'] = ['..O', '.P.', 'Q..', '.P.', '..O']
EYE_GLYPHS['heart'] = ['...', 'm.m', 'LML', '.L.', '...']  # pink hearts on the screens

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
    top = 16 + pose.body_dy + pose.head_dy
    if size >= 2:  # wide laugh: dark pink interior, orange rim
        canvas.bitmap(['.BBBB.', 'mLLLLm', '.tttt.'], left - 2, top)
    else:  # small round gape
        canvas.bitmap(['BB', 'mm', 'tt'], left, top)


def build(
    direction_pose: Pose,
    props: list[tuple[list[str], int, int]],
    mouth_size: int = 0,
    digits: list[tuple[str, int, int]] | None = None,
) -> list[str]:
    canvas = draw_owl('s', direction_pose, finalize=False)
    if mouth_size:
        mouth(canvas, direction_pose, mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    for digit, x, y in digits or []:
        draw_hex_digit(canvas, digit, x, y)
    finalize_canvas(canvas, direction_pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    # Glad little hops: crouch, spring (feet up, shadow shrinks), land. Joyful ^ ^ filaments,
    # sparkles twinkling at the corners.
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames = []
    for index in range(8):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_dy=crouch[index],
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
        props = [
            (SPARKLE if phase in (0, 2) else SPARKLE_DOT, 26, 14 - phase),
            (SPARKLE_DOT if phase in (0, 2) else SPARKLE, 3, 13 + phase),
        ]
        digits = [
            ('A' if index < 4 else '7', 25, 2 + phase % 2),
            ('F' if index % 2 else 'C', 3, 3 - phase % 2),
        ]
        frames.append(build(pose, props, digits=digits))
    return frames


def emote_laugh() -> list[list[str]]:
    # Beak wide open, head and body shaking, XD eyes squeezing between ^ ^, tears flung outward.
    frames = []
    for index in range(8):
        beat = index % 2
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_dy=beat,
            head_dx=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left' if index % 4 < 2 else 'spike_fast',
            eye_right='laugh_right' if index % 4 < 2 else 'spike_fast',
            glow=0.85,
            gem=0.8 + 0.2 * beat,
        )
        spray = index % 4
        props = [
            (TEAR, 6 - spray, 9 + spray),
            (TEAR, 23 + spray, 9 + spray),
        ]
        digits = [('1', 25, 1 + beat), ('0', 3, 2 - beat)]
        frames.append(build(pose, props, mouth_size=2 if beat == 0 else 1, digits=digits))
    return frames


def emote_love() -> list[list[str]]:
    # Heart-shaped filaments, a dreamy sway, and hearts drifting up from both sides.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_dx=sway[index],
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
        if index in (3, 4, 5):
            props.append((HEART_BIG, 23, 0))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A startled jump: filaments snap from a dot to wide zeros, wings fling open, beak gapes,
    # feet leave the ground, a "!" pops up beside the head.
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 40, 35, 25, 20, 20, 20, 20)
    glyphs = ('dot', 'spike_fast', 'spike_fast', 'spike', 'spike', 'spike', 'sine', 'dot')
    frames = []
    for index in range(8):
        spread = index in (1, 2, 3)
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
            glow=1.0 if index in (1, 2) else 0.7,
            gem=1.0 if index in (1, 2, 3) else 0.7,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props = []
        if index in (1, 2, 3, 4, 5):
            props.append((EXCLAIM, 25, 1 if index != 5 else 2))
        if index in (1, 2):
            props.append((SWEAT, 5, 4))
        digits = [('F', 2, 0), ('F', 6, 0)] if index in (2, 3, 4) else []
        mouth_size = 1 if index in (1, 2, 3, 4, 5) else 0
        frames.append(build(pose, props, mouth_size=mouth_size, digits=digits))
    return frames


def emote_confused() -> list[list[str]]:
    # Head cocked side to side, mismatched filaments (zero and question), a puzzled swirl.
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
    frames = []
    for index in range(8):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_dx=tilt[index],
            head_dy=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='sine',
            eye_right=right_eye[index],
            eye_look_azimuth=8 * tilt[index],
            glow=0.55,
            gem=0.5 + 0.3 * (index % 2),
        )
        props = []
        question_y = (2, 1, 2, 1, 2, 1, 2, 3)[index]
        props.append((
            QUESTION_SMALL if index % 2 else QUESTION,
            25 if index % 2 == 0 else 26,
            question_y,
        ))
        digits = [('E', 3, 1 + index % 3)] if index in (1, 2, 5, 6) else []
        if index in (2, 3, 4):
            props.append((SWIRL, 3, 4 + (index - 2)))
        if index in (3, 4):
            props.append((SWEAT, 5, 2))
        frames.append(build(pose, props, digits=digits))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
