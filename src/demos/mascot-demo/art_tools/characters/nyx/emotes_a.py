"""Nyx emotes, set A: happy, laugh, love, surprised, confused (facing the viewer, 8 frames, looping)."""

import math

from owl import EYE_GLYPHS, Pose, draw_owl, finalize_canvas

PALETTE_EXTENSION = {
    'L': (255, 120, 150),  # heart rose
    'm': (190, 52, 104),  # heart shade
    'M': (255, 200, 214),  # heart highlight
    's': (190, 150, 255),  # confusion violet
    'T': (118, 82, 206),  # confusion violet shade
}

EYE_GLYPHS['heart'] = ['...', 'm.m', 'LML', '.L.', '...']

HEART_BIG = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY = ['m.m', 'mLm', '.m.']
SPARKLE = ['.y.', 'yQy', '.y.']
SPARKLE_DOT = ['y']
TEAR = ['.y.', 'yOy', '.y.']
QUESTION = ['.sss.', 'sT.sT', '...sT', '..sT.', '..s..', '.....', '..s..']
QUESTION_SMALL = ['sss', 'T.s', '.sT', '...', '.s.']
EXCLAIM = ['OP', 'OP', 'OP', 'O.', 'OP', '..', 'OP']


def beak_cell(canvas) -> tuple[int, int]:
    """Top-left cell of the two-pixel beak (found, so poses that move the head need no math)."""
    cells = [(x, y) for y in range(32) for x in range(32) if canvas.get(x, y) == 'B']
    return min(cells, key=lambda cell: (cell[1], cell[0])) if cells else (15, 15)


def mouth(canvas, size: int) -> None:
    """Open beak over the closed one: size 1 a small gape, 2 a wide laugh."""
    left, top = beak_cell(canvas)
    if size >= 2:
        canvas.bitmap(['BBBB', 'oVVo', '.oo.'], left - 1, top)
    else:
        canvas.bitmap(['BB', 'oo', 'oo'], left, top)


def build(pose: Pose, props: list[tuple[list[str], int, int]], mouth_size: int = 0) -> list[str]:
    canvas = draw_owl('s', pose, finalize=False)
    if mouth_size:
        mouth(canvas, mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    # Glad little hops: crouch, spring (feet up, shadow shrinks), land. Joyful ^ ^ eyes, sparkles twinkling.
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames = []
    for index in range(8):
        eyes = 'joy' if index % 2 == 0 else 'happy'
        pose = Pose(
            body_dy=crouch[index] - (air[index] if air[index] > 1 else 0),
            breath=1.0 if crouch[index] else 0.3,
            eye_left=eyes,
            eye_right=eyes,
            tuft_lift=air[index] * 0.5,
            tail_sway=(1.5, 0.0, -1.5, 0.0)[index % 4],
            star_phase=index,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        phase = index % 4
        props = [
            (SPARKLE if phase < 2 else SPARKLE_DOT, 2, 5),
            (SPARKLE if phase >= 2 else SPARKLE_DOT, 27, 7),
            (SPARKLE_DOT if phase % 2 else SPARKLE, 26, 18),
            (SPARKLE if phase == 1 else SPARKLE_DOT, 3, 17),
        ]
        frames.append(build(pose, props, mouth_size=1 if air[index] else 0))
    return frames


def emote_laugh() -> list[list[str]]:
    # Whole body shakes with laughter: head thrown back, eyes squeezed shut, wide beak, tears of joy.
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    bounce = (0, -1, 0, -1, 0, -1, 0, -1)
    frames = []
    for index in range(8):
        pose = Pose(
            body_dx=shake[index],
            body_dy=bounce[index],
            head_dy=-1 if index % 2 else 0,
            breath=1.0 if index % 2 else 0.4,
            eye_left='laugh_left',
            eye_right='laugh_right',
            tuft_lift=0.5 * (index % 2),
            tail_sway=(2.0, -2.0)[index % 2],
            star_phase=index,
            head_nod=8.0,
            shadow=0.9,
        )
        drop = index % 4
        props = [
            (TEAR, 3 + (index % 2), 11 + drop * 2),
            (TEAR, 26 - (index % 2), 11 + ((drop + 2) % 4) * 2),
            (SPARKLE_DOT, 4, 4),
            (SPARKLE_DOT, 27, 5),
        ]
        frames.append(build(pose, props, mouth_size=2))
    return frames


def emote_love() -> list[list[str]]:
    # Swoony sway with heart eyes; hearts float up and out of the head, three at different heights.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        pose = Pose(
            body_dx=sway[index],
            head_dx=sway[index] // 1,
            breath=0.5 + 0.5 * math.sin(index * math.pi / 4),
            eye_left='heart',
            eye_right='heart',
            tuft_lift=0.6,
            tail_sway=2.0 * sway[index],
            star_phase=index,
            gem=1.0,
            glow=0.9,
        )
        props = []
        for slot, (x, start) in enumerate(((21, 0), (6, 3), (14, 5))):
            progress = (index + start) % 8
            y = 12 - progress * 1.3
            if y < 0:
                continue
            bitmap = HEART_BIG if progress < 3 else (HEART_SMALL if progress < 6 else HEART_TINY)
            props.append((bitmap, x, max(1, round(y))))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A startled jump: eyes go huge with pinprick pupils, ears shoot up, the owl rises with feet off the ground.
    rise = (0, -2, -2, -2, -1, -2, -2, -1)
    frames = []
    for index in range(8):
        pose = Pose(
            body_dy=rise[index],
            breath=1.0,
            eye_left='tiny' if index % 4 < 2 else 'wide',
            eye_right='tiny' if index % 4 < 2 else 'wide',
            tuft_lift=1.5,
            tail_lift=-2.0,
            tail_sway=(0.0, 1.0, 0.0, -1.0)[index % 4],
            star_phase=index,
            shadow=1.0 + rise[index] * 0.12,
            left_foot_lift=-rise[index],
            right_foot_lift=-rise[index],
        )
        flash = index % 2 == 0
        props = [
            (EXCLAIM, 27, 2 if flash else 3),
            (SPARKLE if flash else SPARKLE_DOT, 3, 6),
            (SPARKLE_DOT if flash else SPARKLE, 3, 20),
            (SPARKLE if not flash else SPARKLE_DOT, 27, 19),
        ]
        frames.append(build(pose, props, mouth_size=1))
    return frames


def emote_confused() -> list[list[str]]:
    # Head tilts side to side, one eye wide and one tiny, glancing around; violet question marks drift above.
    tilt = (0, 1, 1, 0, 0, -1, -1, 0)
    glance = (0, 20.0, 20.0, 0, 0, -20.0, -20.0, 0)
    frames = []
    for index in range(8):
        pose = Pose(
            head_dx=tilt[index],
            head_turn=glance[index] * 0.5,
            eye_left='wide' if index % 4 < 2 else 'open',
            eye_right='tiny' if index % 4 < 2 else 'open',
            eye_look_azimuth=glance[index] * 0.4,
            pupil_dx=glance[index] / 20.0,
            tuft_lift=(1.0 if tilt[index] > 0 else -1.0) * 0.5,
            tail_sway=-tilt[index] * 2.0,
            star_phase=index,
        )
        bob = (0, 1, 1, 0, 0, 1, 1, 0)[index]
        props = [(QUESTION, 22, 2 + bob), (QUESTION_SMALL, 4, 5 - bob if index % 2 == 0 else 5)]
        if index % 4 >= 2:
            props.append((QUESTION_SMALL, 26, 13))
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
