"""Henry emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math

from owl import TUFT_LENGTH, Pose, draw_owl, finalize_canvas

HEART_BIG = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY = ['m.m', 'mLm', '.m.']
SPARKLE = ['.v.', 'vwv', '.v.']
TEAR = ['.p.', 'pqp', '.q.']
QUESTION = ['.jjj.', 'jJ.jJ', '...jJ', '..jJ.', '..j..', '.....', '..j..']
QUESTION_SMALL = ['jjj', 'J.j', '.jJ', '...', '.j.']
EXCLAIM = ['uU', 'uU', 'uU', 'u.', 'uU', '..', 'uU']


def build(pose: Pose, props: list[tuple[list[str], int, int]]) -> list[str]:
    canvas = draw_owl('s', pose, finalize=False)
    finalize_canvas(canvas, pose)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    return canvas.rows()


def straight_tufts(length: float) -> dict[str, float]:
    """Pose fields that point both coils straight up (the default leans outward by 9 degrees)."""
    return {
        'tuft_angle_left': 9.0,
        'tuft_angle_right': -9.0,
        'tuft_length_left': length,
        'tuft_length_right': length,
    }


def emote_happy() -> list[list[str]]:
    # Glad little hops with closed ^ ^ eyes, a blush, spinning coils and twinkling sparkles.
    up = (0, -1, -2, -1, 0, -1, -2, -1)
    frames = []
    for index in range(8):
        dy = up[index]
        pose = Pose(
            body_dy=dy,
            breath=1.0 if dy == 0 else 0.0,
            eye_left='arc_up',
            eye_right='arc_up',
            blush=True,
            beak_open=1 if index % 4 == 2 else 0,
            left_foot_lift=-dy,
            right_foot_lift=-dy,
            shadow=1.0 + 0.12 * dy,
            tuft_length_left=TUFT_LENGTH + 0.4 * dy,
            tuft_length_right=TUFT_LENGTH + 0.4 * dy,
            tuft_angle_left=5.0 * math.sin(2 * math.pi * index / 4.0),
            tuft_angle_right=-5.0 * math.sin(2 * math.pi * index / 4.0),
            coil_phase=index / 8.0,
            tail_swing=2.0 * math.sin(2 * math.pi * index / 4.0),
            tail_lift=1.0,
        )
        props = []
        phase = index % 4
        if phase in (0, 1):
            props.append((SPARKLE, 24, 6 - phase))
        if phase in (2, 3):
            props.append((SPARKLE, 4, 8 - (phase - 2)))
        props.append((['v'], 27 if phase < 2 else 6, 12 + phase % 2))
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[list[str]]:
    # Shaking with laughter: head thrown back, wide open beak, coils boinging, joy tears flying.
    frames = []
    for index in range(8):
        shake = (1, -1)[index % 2]
        pose = Pose(
            body_dx=shake,
            body_dy=-1 if index % 2 == 0 else 0,
            head_dy=-1 if index % 2 == 0 else 0,
            breath=1.0 if index % 2 else 0.2,
            eye_left='arc_up',
            eye_right='arc_up',
            blush=True,
            beak_open=2 if index % 2 == 0 else 1,
            tuft_angle_left=10.0 * shake,
            tuft_angle_right=10.0 * shake,
            tuft_curl_left=6.0 * shake,
            tuft_curl_right=6.0 * shake,
            tuft_length_left=TUFT_LENGTH - (0.6 if index % 2 == 0 else 0.0),
            tuft_length_right=TUFT_LENGTH - (0.6 if index % 2 == 0 else 0.0),
            coil_phase=index / 4.0,
            tail_swing=2.5 * shake,
            tail_lift=1.5,
            monocle_dy=1 if index % 2 == 0 else 0,
            shadow=1.0,
        )
        reach = index % 4
        props = [
            (TEAR, 6 - reach, 12 + reach * 2),
            (TEAR, 23 + reach, 12 + reach * 2),
        ]
        frames.append(build(pose, props))
    return frames


def emote_love() -> list[list[str]]:
    # Heart eyes, a blush, a gentle sway, coils leaning together, hearts floating up.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        pulse = index % 4 < 2
        pose = Pose(
            body_dx=sway[index],
            head_dx=-sway[index] // 1 if index % 4 == 2 else 0,
            breath=1.0 if pulse else 0.2,
            eye_left='heart',
            eye_right='heart',
            blush=True,
            tuft_angle_left=14.0 + 3.0 * math.sin(2 * math.pi * index / 8.0),
            tuft_angle_right=-14.0 - 3.0 * math.sin(2 * math.pi * index / 8.0),
            tuft_curl_left=5.0,
            tuft_curl_right=-5.0,
            tuft_length_left=TUFT_LENGTH - 0.6,
            tuft_length_right=TUFT_LENGTH - 0.6,
            coil_phase=index / 16.0,
            tail_swing=1.5 * sway[index],
            tail_lift=1.0,
        )
        props = []
        for shift, bitmap, column in ((0, HEART_BIG, 23), (3, HEART_SMALL, 3), (6, HEART_TINY, 27)):
            step = (index + shift) % 8
            row = 14 - step * 2
            if row >= -1:
                props.append((bitmap, column + (1 if step % 2 else 0), row))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A jolt: the monocle pops out of the eye, bounces up and falls back; wide eyes, an open
    # beak, both coils spring straight up and boing.
    pop_dy = (0, -3, -7, -9, -7, -3, 0, 0)
    pop_dx = (0, 1, 3, 4, 4, 2, 0, 0)
    jolt = (0, -1, -1, 0, 0, 0, 0, 0)
    frames = []
    for index in range(8):
        boing = (0.0, 7.0, -6.0, 5.0, -4.0, 3.0, -1.0, 0.0)[index]
        pose = Pose(
            body_dy=jolt[index],
            eye_left='wide',
            eye_right='wide',
            brow_left=1.0,
            brow_right=1.0,
            beak_open=2 if index in (1, 2, 3) else 1 if index < 7 else 0,
            monocle_dx=pop_dx[index],
            monocle_dy=pop_dy[index],
            left_foot_lift=-jolt[index] * 2,
            right_foot_lift=-jolt[index] * 2,
            shadow=1.0 + 0.2 * jolt[index],
            tuft_curl_left=boing,
            tuft_curl_right=-boing,
            coil_phase=index * 0.12,
            tail_lift=2.0,
            **{**straight_tufts(7.0 + 0.3 * jolt[index])},
        )
        props = []
        if 0 < index < 6:
            props.append((EXCLAIM, 25, 4 + (index % 2)))
        frames.append(build(pose, props))
    return frames


def emote_confused() -> list[list[str]]:
    # Head wobble, wandering eyes (one wide, one squinting), one coil droops while the other
    # hooks into a question mark, and a violet ? bobs beside the head.
    wobble = (0, 1, 1, 0, -1, -1, 0, 0)
    frames = []
    for index in range(8):
        look = (-0.4, -0.2, 0.2, 0.4, 0.2, -0.2, -0.4, -0.4)[index]
        pose = Pose(
            head_dx=wobble[index],
            head_turn=(0.0, 6.0, 10.0, 6.0, 0.0, -6.0, -10.0, -6.0)[index],
            eye_left='wide',
            eye_right='open',
            eye_lid=0.45,
            look_x=look,
            look_y=0.2,
            brow_left=-0.5,
            brow_right=1.0,
            brow_tilt=-0.5,
            beak_open=0,
            tuft_length_left=TUFT_LENGTH - 1.2,
            tuft_angle_left=14.0,
            tuft_curl_left=-9.0,
            tuft_angle_right=-9.0,
            tuft_curl_right=6.0 + 2.0 * math.sin(2 * math.pi * index / 8.0),
            tuft_length_right=TUFT_LENGTH + 0.2,
            coil_phase=index / 16.0,
            tail_swing=1.5 * wobble[index],
        )
        row = 3 + (1 if index % 4 in (1, 2) else 0)
        props = [(QUESTION, 24, row)]
        if index % 4 >= 2:
            props.append((QUESTION_SMALL, 3, 8 + (index % 2)))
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
