"""emote_happy, emote_laugh, emote_love, emote_surprised, emote_confused (all facing the viewer)."""

import math

from parts import BANG, HEART, HEART_TINY, QUESTION, SPARKLE, Pose, draw_qubit, stamp


def spin(index, count, offset=0.0, turns=1):
    return offset + 360.0 * turns * index / count


def happy():
    count = 6
    hop = [0, -1, -2, -1, 0, 0]
    ghost_dx = [5, 4, 3, 4, 5, 5]
    state = [0.0, 0.0, 0.5, 1.0, 1.0, 0.5]
    sparkle_spots = [(6, 6), (26, 5), (4, 13), (27, 12), (7, 3), (25, 9)]
    frames = []
    for index in range(count):

        def overlay(canvas, index=index):
            for spot in range(3):
                x, y = sparkle_spots[(index + spot * 2) % 6]
                if (index + spot) % 2 == 0:
                    stamp(canvas, x - 1, y - 1, SPARKLE, {})
                else:
                    stamp(canvas, x, y, ['V'], {})

        frames.append(
            draw_qubit(
                Pose(
                    body_dy=hop[index],
                    eye_style='happy',
                    ghost_dx=ghost_dx[index],
                    state=state[index],
                    orbit=spin(index, count, 30),
                    tuft_dy=1.0 if index in (1, 2, 3) else 0.0,
                    shadow=1.0 + 0.1 * hop[index] / 2,
                    wings='folded',
                    blush=1,
                    tail_swing=[0, 1, 2, 1, 0, -1][index],
                ),
                overlay,
            )
        )
    return ('emote_happy', 0.15, frames)


def laugh():
    count = 8
    frames = []
    for index in range(count):
        shake = [0, 1, 0, -1, 0, 1, 0, -1][index]
        squash = [1.0, 0.97, 1.03, 0.97, 1.03, 0.97, 1.03, 0.97][index]
        tear_phase = index % 4

        def overlay(canvas, tear_phase=tear_phase):
            for side in (-1, 1):
                x = 16 + side * 5.2
                for drop in range(2):
                    y = 15 + (tear_phase + drop * 2) % 4 * 1.5
                    stamp(canvas, x + side * (1 + drop * 0.5), y, ['t'], {})

        frames.append(
            draw_qubit(
                Pose(
                    body_dx=shake,
                    squash=squash,
                    eye_style='happy',
                    beak_open=1 if index % 2 == 0 else 0,
                    state=[0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5][index],
                    ghost_dx=5 + shake * -2,
                    ghost_dy=-1 - (index % 2) * 2,
                    orbit=spin(index, count, 10),
                    tuft_dy=[0, 1, 0, 1, 0, 1, 0, 1][index],
                    sway=shake * 0.8,
                    tail_swing=shake * 2,
                    blush=1,
                ),
                overlay,
            )
        )
    return ('emote_laugh', 0.1, frames)


def love():
    count = 8
    frames = []
    ghost = [5, 4, 3, 2, 1, 2, 3, 4]  # the ghost drifts in and entangles, then drifts out
    for index in range(count):

        def overlay(canvas, index=index):
            for heart in range(3):
                phase = (index + heart * 3) % 8
                x = 20 + [0, 4, 1][heart] + int(math.sin(phase * 0.8) * 1.5)
                y = 12 - phase * 1.4
                if y > -2:
                    stamp(canvas, x, y, HEART if heart == 0 else HEART_TINY, {})
            stamp(canvas, 4, 4 + (index % 3), HEART_TINY, {})

        frames.append(
            draw_qubit(
                Pose(
                    eye_style='heart',
                    blush=1,
                    ghost_dx=ghost[index],
                    ghost_dy=-1 - index % 2,
                    state=0.5 + 0.5 * math.sin(index * math.pi / 4),
                    body_dy=[0, -1, 0, -1, 0, -1, 0, -1][index],
                    orbit=spin(index, count, 0),
                    orbit_radius=10.0,
                    tuft_spread=0.5,
                    sway=math.sin(index * math.pi / 4) * 1.0,
                ),
                overlay,
            )
        )
    return ('emote_love', 0.18, frames)


def surprised():
    count = 6
    jump = [0, -3, -2, -1, 0, 0]
    ghost = [5, 6, 6, 6, 5, 5]
    frames = []
    for index in range(count):

        def overlay(canvas, index=index):
            if index >= 1:
                stamp(canvas, 25, 2 + (1 if index > 3 else 0), BANG, {})

        frames.append(
            draw_qubit(
                Pose(
                    body_dy=jump[index],
                    squash=[1.0, 1.08, 1.06, 1.0, 0.96, 1.0][index],
                    openness=1.0,
                    beak_open=1 if index in (1, 2, 3) else 0,
                    ghost_dx=ghost[index],
                    ghost_dy=-1,
                    state=[0.0, 1.0, 0.0, 1.0, 0.5, 0.0][index],
                    orbit=spin(index, count, 40, turns=1),
                    tuft_dy=2.0 if index in (1, 2) else 0.0,
                    tuft_spread=1.0 if index in (1, 2) else 0.0,
                    shadow=[1.0, 0.6, 0.7, 0.9, 1.0, 1.0][index],
                    wings='folded',
                    look_dy=0,
                ),
                overlay,
            )
        )
    return ('emote_surprised', 0.14, frames)


def confused():
    count = 8
    frames = []
    ghost = [5, 3, 0, -3, -5, -3, 0, 3]  # the ghost cannot decide which side to stand on
    looks = [-1, -1, 0, 1, 1, 1, 0, -1]
    for index in range(count):

        def overlay(canvas, index=index):
            for mark in range(2):
                phase = (index + mark * 4) % 8
                if phase < 6:
                    x = 22 + mark * 4 + (phase % 2)
                    stamp(
                        canvas,
                        x,
                        8 - phase * 0.9,
                        QUESTION if mark == 0 else ['.T.', 'T.T', '..T', '.T.', '...', '.T.'],
                        {},
                    )

        frames.append(
            draw_qubit(
                Pose(
                    sway=[0, 1.5, 2, 1.5, 0, -1.5, -2, -1.5][index],
                    openness=1.0,
                    openness_far=0.45,
                    slant=0.0,
                    look_dx=looks[index],
                    look_dy=-1 if index % 4 == 2 else 0,
                    ghost_dx=ghost[index],
                    state=[0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5][index],
                    orbit=spin(index, count, 0) + (25 if index % 2 else 0),
                    orbit_radius=11.0,
                    tuft_dy=[0, 0, 1.5, 0, 0, 0, 1.5, 0][index],
                    tuft_spread=-0.6,
                    tail_swing=[0, 1, 2, 1, 0, -1, -2, -1][index],
                ),
                overlay,
            )
        )
    return ('emote_confused', 0.2, frames)


def animations():
    return [happy(), laugh(), love(), surprised(), confused()]
