"""Glamour emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math

from owl import Pose, draw_owl, finalize_canvas

SPARKLE = ['.Z.', 'ZKZ', '.Z.']
SPARKLE_DOT = ['Z']
HEART_BIG = ['.QQ.QQ.', 'QPPQPPQ', 'QPRPPPQ', '.QPPPQ.', '..QPQ..', '...Q...']
HEART_SMALL = ['.Q.Q.', 'QPPPQ', '.QPQ.', '..Q..']
HEART_TINY = ['Q.Q', 'QPQ', '.Q.']
TEAR = ['.S.', 'STS', '.T.']
SWEAT = ['.S', 'ST', '.T']
QUESTION = ['.xxx.', 'xw.xw', '...xw', '..xw.', '..x..', '.....', '..x..']
QUESTION_SMALL = ['xxx', 'w.x', '.xw', '...', '.x.']
EXCLAIM = ['cC', 'cC', 'cC', 'c.', 'cC', '..', 'cC']
SWIRL = ['xxx', 'x.w', 'xww']


def build(pose: Pose, props: list[tuple[list[str], int, int]]) -> list[str]:
    canvas = draw_owl('s', pose, finalize=False)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    # Glad hops with a show-off's wink; mid-loop the owl steps aside and its mirror-image decoy
    # appears beside it, winking the opposite eye (a mirror), then fades back into the glitter.
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 0, 0, 0)
    decoy = (0, 0, 0, 12, 12, 12, 12, 0)
    shift = (0, 0, 0, -6, -6, -6, -6, 0)
    frames = []
    for index in range(8):
        winking = index in (3, 4, 5, 6)
        pose = Pose(
            hue_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_dx=shift[index],
            body_dy=-air[index] if not decoy[index] else 0,
            breath=1.0 if crouch[index] else 0.3,
            eye_left='open' if winking else 'happy',
            eye_right='happy',
            tuft_lift=1.0 + air[index],
            glow=0.8,
            gem=0.9,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
            decoy_gap=decoy[index],
        )
        phase = index % 4
        props = [
            (SPARKLE if phase in (0, 2) else SPARKLE_DOT, 27 if phase < 2 else 28, 3 + phase),
            (SPARKLE_DOT if phase in (0, 2) else SPARKLE, 3 if phase in (0, 2) else 2, 7 - phase),
        ]
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[list[str]]:
    # Beak wide open, head and body shaking, >< eyes squeezing shut, tears flung outward.
    frames = []
    for index in range(8):
        beat = index % 2
        pose = Pose(
            hue_phase=index / 8.0,
            tail_phase=index / 8.0,
            tail_sway=0.3,
            body_dy=beat,
            head_dx=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='laugh_left',
            eye_right='laugh_right',
            beak_open=2 if beat == 0 else 1,
            tuft_lift=1.5 * beat,
            glow=0.85,
            gem=0.8 + 0.2 * beat,
        )
        spray = index % 4
        props = [(TEAR, 5 - spray // 2, 9 + spray), (TEAR, 24 + spray // 2, 9 + spray)]
        frames.append(build(pose, props))
    return frames


def emote_love() -> list[list[str]]:
    # Heart eyes and a dreamy sway; the owl blows hearts across to its decoy, which blows them back.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    decoy = (0, 0, 0, 0, 0, 0, 0, 0)
    frames = []
    for index in range(8):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            hue_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_dx=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            tuft_lift=pulse,
            glow=0.5 + 0.5 * pulse,
            gem=0.5 + 0.5 * pulse,
            decoy_gap=decoy[index],
        )
        props = [
            (HEART_SMALL if index % 2 == 0 else HEART_TINY, 2 + index % 3, 14 - index),
            (
                HEART_TINY if index % 2 == 0 else HEART_SMALL,
                24 + (index + 1) % 3,
                16 - ((index + 4) % 8),
            ),
        ]
        if index in (3, 4, 5):
            props.append((HEART_BIG, 24, 1))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A startled jump: eyes snap wide, plumes shoot up, wings fling open, feet leave the ground, "!" pops.
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 40, 35, 25, 20, 20, 20, 20)
    eyes = ('open', 'wide', 'dot', 'dot', 'wide', 'wide', 'open', 'open')
    frames = []
    for index in range(8):
        spread = index in (1, 2, 3)
        pose = Pose(
            hue_phase=index / 8.0,
            tail_phase=index / 8.0,
            tail_spread=1.0 if spread else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            body_dy=-(air[index] // 2),
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=10,
            wing_chord=7,
            shadow=1.0 - 0.2 * air[index],
            glow=1.0 if index in (1, 2) else 0.7,
            gem=1.0 if index in (1, 2, 3) else 0.7,
            tuft_lift=3.0 if index in (1, 2, 3) else 0.0,
            beak_open=1 if index in (1, 2, 3, 4) else 0,
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        props = []
        if index in (1, 2, 3, 4, 5):
            props.append((EXCLAIM, 27, 1 if index != 5 else 2))
        if index in (1, 2):
            props.append((SWEAT, 4, 5))
        frames.append(build(pose, props))
    return frames


def emote_confused() -> list[list[str]]:
    # Head cocked side to side, mismatched eyes (open and a question), a puzzled swirl.
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = ('question', 'question', 'spiral', 'spiral', 'spiral', 'question', 'open', 'half')
    frames = []
    for index in range(8):
        pose = Pose(
            hue_phase=index / 8.0,
            tail_phase=index / 8.0,
            head_dx=tilt[index],
            head_dy=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='open',
            eye_right=right_eye[index],
            eye_look_azimuth=8 * tilt[index],
            tuft_lift=(1.0, -1.0)[index % 2],
            glow=0.55,
            gem=0.5 + 0.3 * (index % 2),
        )
        question_y = (2, 1, 2, 1, 2, 1, 2, 3)[index]
        props = [
            (QUESTION_SMALL if index % 2 else QUESTION, 26 if index % 2 == 0 else 27, question_y)
        ]
        if index in (2, 3, 4):
            props.append((SWIRL, 3, 5 + (index - 2)))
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
