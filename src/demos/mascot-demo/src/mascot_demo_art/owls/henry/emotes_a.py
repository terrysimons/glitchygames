"""Henry emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.henry.owl import TUFT_LENGTH, Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_COUNT: Final = 8

HEART_BIG: Final = ['.mm.mm.', 'mLLmLLm', 'mLMLLLm', '.mLLLm.', '..mLm..', '...m...']
HEART_SMALL: Final = ['.m.m.', 'mLLLm', '.mLm.', '..m..']
HEART_TINY: Final = ['m.m', 'mLm', '.m.']
SPARKLE: Final = ['.v.', 'vwv', '.v.']
SPARKLE_DOT: Final = ['v']
TEAR: Final = ['.p.', 'pqp', '.q.']
QUESTION: Final = ['.jjj.', 'jJ.jJ', '...jJ', '..jJ.', '..j..', '.....', '..j..']
QUESTION_SMALL: Final = ['jjj', 'J.j', '.jJ', '...', '.j.']
EXCLAIM: Final = ['uU', 'uU', 'uU', 'u.', 'uU', '..', 'uU']

type Prop = tuple[list[str], int, int]


def build(pose: Pose, props: list[Prop]) -> Frame:
    """Draw the owl facing the viewer, outline it, then stamp its props (not outlined).

    Returns:
        The frame's rows.

    """
    canvas = draw_owl('s', pose, finalize=False)
    finalize_canvas(canvas, pose)
    for bitmap, x, y in props:
        canvas.bitmap(rows=bitmap, x=x, y=y)
    return canvas.rows()


# Happy: a four-frame cycle; the beak opens on one frame, the sparkle shows on one side per half
HAPPY_CYCLE: Final = 4
HAPPY_BEAK_FRAME: Final = 2
RIGHT_SPARKLE_PHASES: Final = frozenset({0, 1})
LEFT_SPARKLE_PHASES: Final = frozenset({2, 3})
SPARKLE_SIDE_SWAP: Final = 2


def emote_happy() -> list[Frame]:
    """Glad little hops with closed ^ ^ eyes, a blush, spinning coils and twinkling sparkles.

    Returns:
        The frames.

    """
    up = (0, -1, -2, -1, 0, -1, -2, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        hop = up[index]
        pose = Pose(
            body_offset_y=hop,
            breath=1.0 if hop == 0 else 0.0,
            eye_left='arc_up',
            eye_right='arc_up',
            blush=True,
            beak_open=1 if index % HAPPY_CYCLE == HAPPY_BEAK_FRAME else 0,
            left_foot_lift=-hop,
            right_foot_lift=-hop,
            shadow=1.0 + 0.12 * hop,
            tuft_length_left=TUFT_LENGTH + 0.4 * hop,
            tuft_length_right=TUFT_LENGTH + 0.4 * hop,
            tuft_angle_left=5.0 * math.sin(2 * math.pi * index / 4.0),
            tuft_angle_right=-5.0 * math.sin(2 * math.pi * index / 4.0),
            coil_phase=index / 8.0,
            tail_swing=2.0 * math.sin(2 * math.pi * index / 4.0),
            tail_lift=1.0,
        )
        props: list[Prop] = []
        phase = index % HAPPY_CYCLE
        if phase in RIGHT_SPARKLE_PHASES:
            props.append((SPARKLE, 24, 6 - phase))
        if phase in LEFT_SPARKLE_PHASES:
            props.append((SPARKLE, 4, 8 - (phase - 2)))
        props.append((SPARKLE_DOT, 27 if phase < SPARKLE_SIDE_SWAP else 6, 12 + phase % 2))
        frames.append(build(pose, props))
    return frames


def emote_laugh() -> list[Frame]:
    """Shaking with laughter: head thrown back, wide open beak, coils boinging, joy tears flying.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        shake = (1, -1)[index % 2]
        thrown_back = index % 2 == 0
        pose = Pose(
            body_offset_x=shake,
            body_offset_y=-1 if thrown_back else 0,
            head_offset_y=-1 if thrown_back else 0,
            breath=1.0 if index % 2 else 0.2,
            eye_left='arc_up',
            eye_right='arc_up',
            blush=True,
            beak_open=2 if thrown_back else 1,
            tuft_angle_left=10.0 * shake,
            tuft_angle_right=10.0 * shake,
            tuft_curl_left=6.0 * shake,
            tuft_curl_right=6.0 * shake,
            tuft_length_left=TUFT_LENGTH - (0.6 if thrown_back else 0.0),
            tuft_length_right=TUFT_LENGTH - (0.6 if thrown_back else 0.0),
            coil_phase=index / 4.0,
            tail_swing=2.5 * shake,
            tail_lift=1.5,
            monocle_offset_y=1 if thrown_back else 0,
            shadow=1.0,
        )
        reach = index % 4
        props: list[Prop] = [
            (TEAR, 6 - reach, 12 + reach * 2),
            (TEAR, 23 + reach, 12 + reach * 2),
        ]
        frames.append(build(pose, props))
    return frames


# Love: the head counter-sways on this frame of each four; the breath pulses for the first half
LOVE_CYCLE: Final = 4
LOVE_HEAD_SWAY_FRAME: Final = 2
LOVE_PULSE_FRAMES: Final = 2
# Hearts rise two rows a frame and stop being drawn above this row
HEART_TOP_ROW: Final = -1


def emote_love() -> list[Frame]:
    """Heart eyes, a blush, a gentle sway, coils leaning together, hearts floating up.

    Returns:
        The frames.

    """
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pulse = index % LOVE_CYCLE < LOVE_PULSE_FRAMES
        pose = Pose(
            body_offset_x=sway[index],
            head_offset_x=-sway[index] if index % LOVE_CYCLE == LOVE_HEAD_SWAY_FRAME else 0,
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
        props: list[Prop] = []
        for shift, bitmap, column in ((0, HEART_BIG, 23), (3, HEART_SMALL, 3), (6, HEART_TINY, 27)):
            step = (index + shift) % 8
            row = 14 - step * 2
            if row >= HEART_TOP_ROW:
                props.append((bitmap, column + (1 if step % 2 else 0), row))
        frames.append(build(pose, props))
    return frames


# Surprised: the beak gapes widest on these frames and closes on the last; the "!" shows between
WIDE_BEAK_FRAMES: Final = frozenset({1, 2, 3})
LAST_FRAME: Final = 7
EXCLAIM_FIRST_FRAME: Final = 1
EXCLAIM_LAST_FRAME: Final = 5


def emote_surprised() -> list[Frame]:
    """A jolt: the monocle pops out of the eye, bounces up and falls back.

    Wide eyes, an open beak, both coils spring straight up and boing.

    Returns:
        The frames.

    """
    pop_offset_y = (0, -3, -7, -9, -7, -3, 0, 0)
    pop_offset_x = (0, 1, 3, 4, 4, 2, 0, 0)
    jolt = (0, -1, -1, 0, 0, 0, 0, 0)
    boing = (0.0, 7.0, -6.0, 5.0, -4.0, 3.0, -1.0, 0.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        straight_length = 7.0 + 0.3 * jolt[index]
        pose = Pose(
            body_offset_y=jolt[index],
            eye_left='wide',
            eye_right='wide',
            brow_left=1.0,
            brow_right=1.0,
            beak_open=2 if index in WIDE_BEAK_FRAMES else 1 if index < LAST_FRAME else 0,
            monocle_offset_x=pop_offset_x[index],
            monocle_offset_y=pop_offset_y[index],
            left_foot_lift=-jolt[index] * 2,
            right_foot_lift=-jolt[index] * 2,
            shadow=1.0 + 0.2 * jolt[index],
            tuft_curl_left=boing[index],
            tuft_curl_right=-boing[index],
            coil_phase=index * 0.12,
            tail_lift=2.0,
            # both coils straight up (the default leans outward by 9 degrees)
            tuft_angle_left=9.0,
            tuft_angle_right=-9.0,
            tuft_length_left=straight_length,
            tuft_length_right=straight_length,
        )
        props: list[Prop] = []
        if EXCLAIM_FIRST_FRAME <= index <= EXCLAIM_LAST_FRAME:
            props.append((EXCLAIM, 25, 4 + (index % 2)))
        frames.append(build(pose, props))
    return frames


# Confused: the question mark bobs down on these frames of each four; the small one shows late
CONFUSED_CYCLE: Final = 4
QUESTION_LOW_PHASES: Final = frozenset({1, 2})
SMALL_QUESTION_FROM: Final = 2


def emote_confused() -> list[Frame]:
    """Head wobble, wandering eyes (one wide, one squinting), mismatched coils, a violet ?.

    One coil droops while the other hooks into a question mark, and a ? bobs beside the head.

    Returns:
        The frames.

    """
    wobble = (0, 1, 1, 0, -1, -1, 0, 0)
    looks = (-0.4, -0.2, 0.2, 0.4, 0.2, -0.2, -0.4, -0.4)
    turns = (0.0, 6.0, 10.0, 6.0, 0.0, -6.0, -10.0, -6.0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            head_offset_x=wobble[index],
            head_turn=turns[index],
            eye_left='wide',
            eye_right='open',
            eye_lid=0.45,
            look_x=looks[index],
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
        row = 3 + (1 if index % CONFUSED_CYCLE in QUESTION_LOW_PHASES else 0)
        props: list[Prop] = [(QUESTION, 24, row)]
        if index % CONFUSED_CYCLE >= SMALL_QUESTION_FROM:
            props.append((QUESTION_SMALL, 3, 8 + (index % 2)))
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
