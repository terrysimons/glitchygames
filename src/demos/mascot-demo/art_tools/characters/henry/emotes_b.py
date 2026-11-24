"""Henry emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

import math

from emotes_a import TEAR, build
from owl import TUFT_LENGTH, Pose, draw_owl, finalize_canvas

Z_BIG = ['gggg', '..g.', '.g..', 'gggg']
Z_SMALL = ['ggg', '.g.', 'ggg']
STEAM = ['.g.', 'ggg', '.g.']
ANGER_MARK = ['u.u', '.u.', 'u.u']
BULB = [
    '..vvv..',
    '.vwvvV.',
    'vwvvvvV',
    'vvvvvvV',
    '.vvvvV.',
    '..vvV..',
    '..HiH..',
    '..hHh..',
    '...h...',
]
RAY_SHORT = ['v']


def emote_sad() -> list[list[str]]:
    # Everything sags: coils droop, head dips, brows slope up in the middle, tears fall, the
    # monocle slips, and a slow sigh lifts the chest.
    frames = []
    for index in range(8):
        sigh = (0.0, 0.3, 0.7, 1.0, 0.7, 0.3, 0.0, 0.0)[index]
        pose = Pose(
            head_dy=1 + (1 if index in (3, 4) else 0),
            breath=sigh,
            eye_left='open',
            eye_right='open',
            eye_lid=0.3,
            eye_tilt=-1.0,
            look_y=-0.3,
            brow_tilt=-1.0,
            brow_left=-0.4,
            brow_right=-0.4,
            beak_open=1 if index == 3 else 0,
            monocle_dy=1 if index in (3, 4, 5) else 0,
            tuft_length_left=TUFT_LENGTH - 1.2,
            tuft_length_right=TUFT_LENGTH - 1.2,
            tuft_angle_left=-8.0,
            tuft_angle_right=8.0,
            tuft_curl_left=-11.0,
            tuft_curl_right=11.0,
            coil_phase=0.02 * index,
            tail_lift=-1.0,
        )
        fall = (index * 2) % 8
        props = []
        if index % 8 < 6:
            props.append((['p', 'q'], 19, 16 + fall))
        props.append((['p', 'q'], 12, 16 + (fall + 4) % 8))
        frames.append(build(pose, props))
    return frames


def emote_angry() -> list[list[str]]:
    # Furious: brows slammed down, bristling coils, a trembling body, snapping beak, steam
    # puffing from both sides and a red anger mark flashing.
    frames = []
    for index in range(8):
        shake = (1, -1, 1, -1, 1, -1, 1, -1)[index]
        pose = Pose(
            body_dx=shake if index % 2 == 0 else 0,
            breath=1.0,
            eye_left='open',
            eye_right='open',
            eye_lid=0.15,
            eye_tilt=1.0,
            brow_tilt=1.0,
            brow_left=-0.3,
            brow_right=-0.3,
            beak_open=1 if index % 3 == 0 else 0,
            tuft_angle_left=-14.0 + 3.0 * shake,
            tuft_angle_right=14.0 + 3.0 * shake,
            tuft_length_left=TUFT_LENGTH,
            tuft_length_right=TUFT_LENGTH,
            coil_phase=0.2 * index,
            tail_swing=2.0 * shake,
            tail_lift=3.0,
            monocle_dy=0,
        )
        props = []
        rise = index % 4
        props.append((STEAM, 2 - rise // 2, 12 - rise * 2))
        props.append((STEAM, 27 + rise // 2, 12 - ((rise + 2) % 4) * 2))
        if index % 2 == 0:
            props.append((ANGER_MARK, 24, 3))
        frames.append(build(pose, props))
    return frames


def emote_sleepy() -> list[list[str]]:
    # Drowsing: the lids sink, the head nods toward the bow tie, the coils sag, a yawn, and Zs float up.
    lids = (0.35, 0.55, 0.8, 1.0, 1.0, 0.85, 0.6, 0.4)
    nod = (0, 1, 2, 3, 3, 2, 1, 0)
    frames = []
    for index in range(8):
        closed = lids[index] >= 0.95
        pose = Pose(
            head_dy=nod[index],
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            eye_left='arc_down' if closed else 'open',
            eye_right='arc_down' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            look_y=-0.3,
            brow_tilt=-0.4,
            beak_open=1 if index in (2, 3) else 0,
            monocle_dy=1 if index in (3, 4) else 0,
            tuft_length_left=TUFT_LENGTH - 0.3 * nod[index],
            tuft_length_right=TUFT_LENGTH - 0.3 * nod[index],
            tuft_angle_left=-3.0 * nod[index],
            tuft_angle_right=3.0 * nod[index],
            tuft_curl_left=-3.0 * nod[index],
            tuft_curl_right=3.0 * nod[index],
            coil_phase=0.02 * index,
            tail_lift=-0.5,
        )
        props = []
        for shift, bitmap, column in ((0, Z_SMALL, 23), (4, Z_BIG, 26)):
            step = (index + shift) % 8
            row = 11 - step
            if row >= 0:
                props.append((bitmap, column - (1 if step % 2 else 0), row))
        frames.append(build(pose, props))
    return frames


def emote_thinking() -> list[list[str]]:
    # The AI loading animation: eyes drift up and to the side, the coils spin and a cyan spark
    # runs up both of them, a glint circles the monocle, and three cyan dots fill in.
    lit_dots = (1, 1, 2, 2, 3, 3, 0, 0)
    frames = []
    for index in range(8):
        spark = (index / 8.0) * 1.5 - 0.2
        pose = Pose(
            head_dx=1,
            head_turn=-8.0,
            eye_left='open',
            eye_right='open',
            eye_lid=0.15,
            look_x=-0.45,
            look_y=0.45,
            brow_left=-0.2,
            brow_right=0.7,
            monocle_glint=index / 8.0,
            coil_phase=index / 8.0,
            tuft_spark=spark if spark <= 1.0 else -1.0,
            tuft_angle_left=-2.0,
            tuft_angle_right=2.0,
            tuft_length_left=TUFT_LENGTH,
            tuft_length_right=TUFT_LENGTH,
            breath=(0.0, 0.2, 0.4, 0.2, 0.0, 0.2, 0.4, 0.2)[index],
            tail_swing=math.sin(2 * math.pi * index / 8.0),
        )
        props = []
        for dot in range(3):
            glyph = 'c' if dot < lit_dots[index] else 'd'
            props.append(([glyph * 2, glyph * 2], 23 + dot * 3, 12))
        frames.append(build(pose, props))
    return frames


def emote_idea() -> list[list[str]]:
    # Eureka: eyes widen, the coils spring straight up and a cyan arc of current jumps between
    # the tips, then a bulb pops up with rays; a small hop of delight.
    frames = []
    for index in range(8):
        arc = index >= 2
        hop = (0, 0, 0, -1, -1, 0, 0, 0)[index]
        pose = Pose(
            body_dy=hop,
            eye_left='wide' if index >= 2 else 'open',
            eye_right='wide' if index >= 2 else 'open',
            look_y=0.4 if index < 2 else 0.0,
            brow_left=0.2 if index < 2 else 1.0,
            brow_right=0.2 if index < 2 else 1.0,
            beak_open=1 if index in (3, 4) else 0,
            left_foot_lift=-hop * 2,
            right_foot_lift=-hop * 2,
            shadow=1.0 + 0.2 * hop,
            tuft_angle_left=9.0 if index >= 2 else 0.0,
            tuft_angle_right=-9.0 if index >= 2 else 0.0,
            tuft_length_left=TUFT_LENGTH if index >= 2 else TUFT_LENGTH - 0.4,
            tuft_length_right=TUFT_LENGTH if index >= 2 else TUFT_LENGTH - 0.4,
            coil_phase=index * 0.17,
            tail_lift=1.5 if index >= 2 else 0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        finalize_canvas(canvas, pose)
        if arc and len(canvas.tips) == 2:
            (left_x, left_y, _), (right_x, right_y, _) = sorted(canvas.tips, key=lambda tip: tip[0])
            left_x += 1
            span = right_x - left_x
            for step in range(span + 1):
                zig = (-1, 0, 1, 0)[(step + index) % 4]
                canvas.set(left_x + step, left_y + 1 + zig, 'C' if (step + index) % 2 == 0 else 'c')
        if index >= 3:
            size = BULB if index >= 4 else [row[1:-1] for row in BULB[1:-2]]
            offset = 0 if index >= 4 else 1
            canvas.bitmap(size, 23 + offset, 2 + (offset if index < 4 else 0))
            if index >= 4:
                flash = index in (4, 5)
                for x, y in ((22, 2), (30, 2), (21, 6), (30, 6)) if flash else ((26, 0),):
                    canvas.set(x, y, 'v')
        frames.append(canvas.rows())
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', 0.16, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
