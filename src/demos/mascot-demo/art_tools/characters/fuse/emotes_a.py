"""Fuse emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping).

The head occupies x 8..25, y 3..16 and the tube x 11..22, so props sit in the corners and are
drawn before finalize_canvas so they get the outline.
"""

import math

from owl import Pose, draw_owl, finalize_canvas

HEART_BIG = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY = ['m.m', 'mLm', '.m.']
SPARKLE = ['.r.', 'rWr', '.r.']
SPARKLE_CYAN = ['.c.', 'cCc', '.c.']
SPARKLE_DOT = ['r']
TEAR = ['.p.', 'pqp', '.q.']
SWEAT = ['.p', 'pq', '.q']
QUESTION = ['.sss.', 'sT.sT', '...sT', '..sT.', '..s..', '.....', '..s..']
QUESTION_SMALL = ['sss', 'T.s', '.sT', '...', '.s.']
EXCLAIM = ['OP', 'OP', 'OP', 'O.', 'OP', '..', 'OP']
SWIRL = ['sss', 's.T', 'sTT']


def mouth(canvas, pose: Pose, size: int) -> None:
    """Open beak, drawn over the closed one (which sits at x 16, y 11..12 before any offset)."""
    left = 15 + pose.body_dx + pose.head_dx
    top = 11 + pose.body_dy + pose.head_dy
    if size >= 2:  # wide laugh: dark pink interior, yellow rim
        canvas.bitmap(['.BBB.', 'mLLLm', '.ttt.'], left - 1, top)
    else:  # small round gape
        canvas.bitmap(['BBB', 'mLm', '.t.'], left, top)


def build(pose: Pose, props: list[tuple[list[str], int, int]], mouth_size: int = 0) -> list[str]:
    canvas = draw_owl('s', pose, finalize=False)
    if mouth_size:
        mouth(canvas, pose, mouth_size)
    for bitmap, x, y in props:
        canvas.bitmap(bitmap, x, y)
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_happy() -> list[list[str]]:
    # Glad little hops: crouch, spring (feet up, shadow shrinks), land. Joyful ^ ^ eyes, a warm
    # glowing wire, sparkles twinkling at the corners.
    crouch = (1, 0, 0, 0, 1, 0, 0, 0)
    air = (0, 1, 2, 1, 0, 1, 2, 1)
    frames = []
    for index in range(8):
        pose = Pose(
            body_dy=0,
            breath=1.0 if crouch[index] else 0.3,
            eye_left='joy' if index % 2 == 0 else 'open',
            eye_right='joy' if index % 2 == 0 else 'open',
            wire_phase=index / 8.0,
            tail_phase=index / 8.0,
            heat=0.3 + 0.08 * (index % 2),
            glow=0.3,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
        )
        phase = index % 4
        props = [
            (SPARKLE if phase in (0, 2) else SPARKLE_DOT, 25 if phase < 2 else 26, 3 + phase),
            (
                SPARKLE_CYAN if phase in (1, 3) else SPARKLE_DOT,
                4 if phase in (0, 2) else 3,
                6 - phase,
            ),
        ]
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[list[str]]:
    # Beak wide open, body and head shaking, eyes squeezed shut, tears flung outward, the wire
    # giggling (it flickers brighter and dimmer on every beat).
    frames = []
    for index in range(8):
        beat = index % 2
        pose = Pose(
            body_dy=0,
            head_dx=-1 if beat else 1,
            breath=1.0 if beat else 0.2,
            eye_left='joy',
            eye_right='joy',
            wire_phase=index / 4.0,
            wire_wiggle=1.0,
            heat=0.45 if beat else 0.25,
            glow=0.3,
            tail_phase=index / 4.0,
            tuft_lift=1.0 if beat else 0.0,
        )
        spray = index % 4
        props = [
            (TEAR, 5 - spray // 2, 8 + spray),
            (TEAR, 24 + spray // 2, 8 + spray),
        ]
        frames.append(build(pose, props, mouth_size=2 if beat == 0 else 1))
    return frames


def emote_love() -> list[list[str]]:
    # Heart eyes, a dreamy sway, the wire swelling like a heartbeat, and hearts drifting up.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        pulse = 0.5 + 0.5 * math.sin(index * math.pi / 2)
        pose = Pose(
            head_dx=sway[index],
            breath=pulse,
            eye_left='heart',
            eye_right='heart',
            wire_phase=index / 8.0,
            tail_phase=index / 8.0,
            heat=0.22 + 0.25 * pulse,
            glow=0.15 + 0.25 * pulse,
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
            props.append((HEART_BIG, 23, 2))
        frames.append(build(pose, props))
    return frames


def emote_surprised() -> list[list[str]]:
    # A startled jump: the wire flares white-hot, eyes go huge, wings fling open, beak gapes,
    # feet leave the ground, a "!" pops up beside the head.
    air = (0, 2, 3, 2, 1, 0, 0, 0)
    wing_angle = (20, 40, 35, 25, 20, 20, 20, 20)
    heats = (0.25, 1.5, 1.5, 0.9, 0.6, 0.4, 0.3, 0.25)
    eyes = ('open', 'wide', 'wide', 'wide', 'wide', 'open', 'open', 'open')
    frames = []
    for index in range(8):
        spread = index in (1, 2, 3)
        pose = Pose(
            body_dy=-(air[index] > 1),
            eye_left=eyes[index],
            eye_right=eyes[index],
            wings='spread' if spread else 'folded',
            wing_angle=wing_angle[index],
            wing_span=8,
            wing_chord=5,
            wire_phase=index / 8.0,
            wire_wiggle=2.0 if index in (1, 2) else 1.0,
            tail_phase=index / 8.0,
            tuft_lift=2.0 if index in (1, 2, 3) else 0.0,
            heat=heats[index],
            glow=0.8 if index in (1, 2) else 0.3,
            shadow=1.0 - 0.2 * air[index],
            left_foot_lift=air[index],
            right_foot_lift=air[index],
            beak_open=1 if index in (1, 2, 3, 4) else 0,
        )
        props = []
        if index in (1, 2, 3, 4, 5):
            props.append((EXCLAIM, 26, 2 if index != 5 else 3))
        if index in (1, 2):
            props.append((SWEAT, 5, 4))
        frames.append(build(pose, props))
    return frames


def emote_confused() -> list[list[str]]:
    # Head cocked side to side, mismatched eyes, a wire that flickers and breaks, question marks.
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)
    right_eye = ('open', 'question', 'spiral', 'spiral', 'spiral', 'question', 'open', 'open')
    frames = []
    for index in range(8):
        pose = Pose(
            head_dx=tilt[index],
            head_dy=1 if abs(tilt[index]) else 0,
            breath=0.3 + 0.2 * (index % 2),
            eye_left='open',
            eye_right=right_eye[index],
            pupil_dx=tilt[index],
            wire_phase=index / 8.0,
            wire_wiggle=2.0,
            wire_gap=(2, 5, 3, 6, 4, 2, 5, -1)[index],
            heat=0.28 + 0.1 * (index % 2),
            tail_phase=index / 8.0,
        )
        question_y = (3, 2, 3, 2, 3, 2, 3, 4)[index]
        props = [
            (QUESTION_SMALL if index % 2 else QUESTION, 25 if index % 2 == 0 else 26, question_y)
        ]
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
