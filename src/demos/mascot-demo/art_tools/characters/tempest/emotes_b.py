"""Tempest emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, 8 frames).

Sad: the cloud darkens, droops, and rains around itself. Angry: a scowl, red anger mark, and
thunder: whole-body flashes with big bolts from the crest. Sleepy: shut lids and a slow breath
with drifting Zs. Thinking (the loading animation): a ring of lightning chases around the cloud
while the eyes look up. Idea: a bolt strikes the crest and lights a bulb.
"""

import math

from parts import (
    BULB,
    ORIGIN_X,
    Z_BIG,
    Z_SMALL,
    Pose,
    emote_rows,
    eye_screen,
    line,
    stamp,
)

PALETTE_EXTENSION = {
    'n': (225, 55, 50),
    'N': (255, 126, 92),
    's': (100, 150, 255),
    'S': (190, 214, 255),
}
FRAMES = 8


def wave(index: int, *, period: int = FRAMES) -> float:
    return math.sin(2 * math.pi * index / period)


def sad_frame(index: int) -> list[str]:
    sob = (0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5)[index]
    pose = Pose(
        body_dy=1.0 + 0.5 * sob,
        head_dy=-1.2 - 0.4 * sob,
        head_roll=-5.0,
        puff=-0.3,
        lid_left=0.35,
        lid_right=0.35,
        look_y=-1.0,
        brow_left=-24.0,
        brow_right=-24.0,
        brow_lift=0.2,
        crest_lift=-1.4,
        crest_sway=-0.5,
        tail_swing=-1.0,
        tail_lift=-1.5,
        wing_angle_left=-84.0,
        wing_angle_right=-84.0,
        shade=-0.14,
        bolt_phase=index,
        bolt_count=(0, 0, 1, 0, 0, 0, 1, 0)[index],
    )

    def rain(canvas, origin_x, origin_y):
        # a gloomy drizzle falls beside the cloud; two heavy tears run down the face
        for column_index, column in enumerate((3, 5, 7, 25, 27, 29)):
            for drop in range(3):
                y = (index * 3 + column_index * 5 + drop * 9) % 27 + 3
                canvas.put(column, y, 'S', only_empty=True)
                canvas.put(column, y + 1, 's', only_empty=True)
        for side in (-1, 1):
            eye_x, eye_y = eye_screen(pose, side)
            fall = (index + (0 if side < 0 else 3)) % 6
            canvas.put(eye_x - side, eye_y + 2 + fall // 2, 'S')
            canvas.put(eye_x - side, eye_y + 3 + fall // 2, 's')

    return emote_rows(pose, rain)


def angry_frame(index: int) -> list[str]:
    flash = index in (1, 5)
    shake = (0.0, 1.0, -1.0, 1.0, 0.0, 1.0, -1.0, 0.0)[index]
    pose = Pose(
        body_dx=shake,
        body_dy=-0.5 if index % 2 else 0.0,
        puff=0.8,
        head_dy=-0.4,
        lid_left=0.3,
        lid_right=0.3,
        eye_scale=0.95,
        brow_left=36.0,
        brow_right=36.0,
        brow_lift=-0.5,
        beak_open=0.5 + 0.5 * (index % 2),
        crest_lift=1.2,
        crest_sway=shake,
        tail_swing=shake * 2,
        wing_angle_left=-38.0,
        wing_angle_right=-38.0,
        shade=0.2 if flash else -0.04,
        bolt_phase=index,
        bolt_count=5,
    )

    def thunder(canvas, origin_x, origin_y):
        # anger mark on the upper right of the head, pulsing
        size = 1 if index % 2 else 0
        x, y = 22, 4
        for dx, dy in ((0, 0), (1, 1), (0, 2), (3, 0), (2, 1), (3, 2)):
            pass
        stamp(
            canvas,
            x,
            y,
            ['n.n', '.n.', 'n.n'] if not size else ['nn.nn', 'nN.Nn', '..n..', 'nN.Nn', 'nn.nn'],
        )
        # a big bolt from the crest on the flash frames
        if flash:
            top = (int(origin_x - 1), 1)
            points = [top, (top[0] + 3, 4), (top[0] - 1, 5), (top[0] + 2, 8)]
            for start, end in zip(points, points[1:]):
                line(canvas, start, end, 'j')
                line(canvas, (start[0] + 1, start[1]), (end[0] + 1, end[1]), 'Y')

    return emote_rows(pose, thunder)


def sleepy_frame(index: int) -> list[str]:
    breath = (math.sin(2 * math.pi * index / FRAMES) + 1) / 2
    nod = (0.0, 0.2, 0.5, 0.9, 1.0, 0.7, 0.3, 0.1)[index]
    pose = Pose(
        body_dy=0.5 * breath,
        head_dy=-0.9 * nod,
        head_roll=-7.0 * nod,
        puff=0.9 * breath - 0.2,
        lid_left=1.0 if index not in (0, 7) else 0.7,
        lid_right=1.0 if index not in (0, 7) else 0.7,
        brow_left=-8.0,
        brow_right=-8.0,
        brow_lift=-0.6,
        crest_lift=-0.6 * nod,
        wing_angle_left=-86.0,
        wing_angle_right=-86.0,
        tail_lift=-1.0,
        shade=-0.06,
        bolt_phase=index,
        bolt_count=1 if index in (2, 6) else 0,
    )

    def zzz(canvas, origin_x, origin_y):
        for slot in range(3):
            phase = (index + slot * 3) % FRAMES
            x = 21 + slot * 3 + phase // 3
            y = 12 - phase * 1 - slot * 3
            if y >= 1 and phase < 7:
                stamp(canvas, x, y, Z_BIG if slot == 2 else Z_SMALL)

    return emote_rows(pose, zzz)


def thinking_frame(index: int) -> list[str]:
    drift = wave(index)
    pose = Pose(
        body_dy=0.3 * abs(drift),
        head_roll=4.0 * drift,
        look_x=-0.9 if index % 8 < 4 else 0.9,
        look_y=1.0,
        brow_left=-6.0,
        brow_right=14.0,
        brow_lift=0.4,
        lid_left=0.0,
        lid_right=0.0,
        crest_sway=drift,
        puff=0.3,
        wing_angle_left=-72.0,
        wing_angle_right=-72.0,
        bolt_phase=index,
        bolt_count=0,
    )

    def ring(canvas, origin_x, origin_y):
        # the loading ring: a comet of lightning circles the cloud, drawn behind it
        center_x, center_y = ORIGIN_X, 17.0
        for trail in range(9):
            angle = 2 * math.pi * (index * 0.125 - trail * 0.04) - math.pi / 2
            x = round(center_x + 13.0 * math.cos(angle))
            y = round(center_y + 12.2 * math.sin(angle))
            glyph = 'C' if trail < 2 else ('c' if trail < 5 else 'D')
            canvas.put(x, y, glyph, only_empty=True)
            if trail < 4:
                canvas.put(x + 1, y, glyph, only_empty=True)
                canvas.put(x, y + 1, glyph, only_empty=True)
        # three loading dots beside the crest
        for dot in range(3):
            lit = (index // 2 + dot) % 3 == 0
            canvas.put(24 + dot * 2, 3, 'C' if lit else 'D', only_empty=False)

    return emote_rows(pose, ring)


def idea_frame(index: int) -> list[str]:
    # 0 calm, 1 bolt strikes the crest (flash), 2-3 the bulb ignites, 4-7 it glows and pulses
    strike = index == 1
    pose = Pose(
        body_dy=-2.0 if index in (1, 2) else (-1.0 if index == 3 else 0.0),
        puff=0.4 + (0.6 if index in (1, 2, 3) else 0.0),
        eye_scale=1.0 + (0.3 if index >= 1 else 0.0),
        brow_left=-8.0,
        brow_right=-8.0,
        brow_lift=0.9 if index >= 1 else 0.0,
        beak_open=0.6 if index >= 2 else 0.0,
        crest_lift=1.6 if index in (1, 2) else 0.4,
        crest_sway=0.0,
        wing_angle_left=-45.0 if index >= 2 else -70.0,
        wing_angle_right=-45.0 if index >= 2 else -70.0,
        shade=0.22 if strike else 0.0,
        bolt_phase=index,
        bolt_count=4 if index in (1, 2) else 1,
    )

    def bulb(canvas, origin_x, origin_y):
        if strike:
            points = [(25, 1), (21, 4), (24, 6), (19, 10)]
            for start, end in zip(points, points[1:]):
                line(canvas, start, end, 'j')
                line(canvas, (start[0] + 1, start[1]), (end[0] + 1, end[1]), 'c')
        if index >= 2:
            pulse = index % 2
            stamp(canvas, 22, 2, BULB)
            canvas.put(24, 3, '7')
            rays = ((20, 2), (19, 5), (29, 2), (30, 5), (25, 0)) if pulse or index == 2 else ()
            for x, y in rays:
                canvas.put(x, y, 'Y', only_empty=True)
            if index >= 4:
                for x, y in ((22, 10), (27, 10)):
                    canvas.put(x, y, 'C' if pulse else 'c', only_empty=True)

    return emote_rows(pose, bulb)


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, [sad_frame(index) for index in range(FRAMES)]),
        ('emote_angry', 0.1, [angry_frame(index) for index in range(FRAMES)]),
        ('emote_sleepy', 0.25, [sleepy_frame(index) for index in range(FRAMES)]),
        ('emote_thinking', 0.16, [thinking_frame(index) for index in range(FRAMES)]),
        ('emote_idea', 0.18, [idea_frame(index) for index in range(FRAMES)]),
    ]
