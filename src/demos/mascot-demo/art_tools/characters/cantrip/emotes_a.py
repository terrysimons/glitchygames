"""Cantrip emotes, part A: happy, laugh, love, surprised, confused.  All face the viewer (south)."""

import math

from parts import (
    CROSS,
    DOT_GOLD,
    EXCLAIM,
    HASH,
    HEART,
    HEART_SMALL,
    PERCENT,
    QUESTION,
    SPARK,
    SPARK_BIG,
    TEAR,
    Pose,
    blit,
    render,
    rows_of,
)


def hat_for(rise, pop=0.0):
    """Hat height that keeps the tip inside the canvas while the body is lifted."""
    return 9.0 - 1.5 * rise - 1.6 * pop


def make(pose, overlays=(), behind=()):
    canvas = render(pose)
    for art, column, row in behind:
        blit(canvas, art, column, row, behind=True)
    for art, column, row in overlays:
        blit(canvas, art, column, row)
    return rows_of(canvas)


def happy():
    rise = (0.0, 2.0, 2.6, 1.8, 0.0, 0.0)
    squash = (0.92, 1.05, 1.05, 1.0, 0.93, 1.0)
    wing = (-80, -35, -10, -35, -80, -80)
    roll = (0, -5, 0, 5, 0, 0)
    sparks = {
        1: [(SPARK, 4, 10), (DOT_GOLD, 27, 14)],
        2: [(SPARK_BIG, 3, 8), (SPARK, 26, 12), (DOT_GOLD, 6, 18)],
        3: [(SPARK, 5, 6), (SPARK_BIG, 25, 10), (DOT_GOLD, 28, 20)],
        4: [(DOT_GOLD, 4, 12), (DOT_GOLD, 27, 8)],
    }
    frames = []
    for i in range(6):
        pose = Pose(
            body_dy=rise[i],
            squash=squash[i],
            eyes='happy',
            hat_lift=1.4,
            beak_open=1 if 1 <= i <= 3 else 0,
            blush=1,
            wing_angle=wing[i],
            wing_sweep=20 if wing[i] > -60 else 50,
            hat_roll=roll[i],
            tip_swing=-roll[i] * 0.5,
            hat_height=hat_for(rise[i], 1.4),
            tip_droop=0.6,
            stars=(1, 2, 1, 2, 1, 0)[i],
            shadow=1.0 - 0.12 * rise[i],
            feet='stand',
        )
        frames.append(make(pose, sparks.get(i, ())))
    return ('emote_happy', 0.15, frames)


def laugh():
    shake_x = (0, 1, 0, -1, 0, 1, 0, -1)
    rise = (0, 1.2, 0, 1.2, 0, 1.2, 0, 1.2)
    roll = (-6, 6, -6, 6, -6, 6, -6, 6)
    tears = {
        1: [(TEAR, 7, 16), (TEAR, 24, 16)],
        2: [(TEAR, 6, 18), (TEAR, 25, 18)],
        3: [(TEAR, 5, 15), (TEAR, 26, 15)],
        5: [(TEAR, 7, 17), (TEAR, 24, 17)],
        6: [(TEAR, 5, 19), (TEAR, 26, 19)],
        7: [(TEAR, 6, 16), (TEAR, 25, 16)],
    }
    frames = []
    for i in range(8):
        pose = Pose(
            body_dx=shake_x[i],
            body_dy=rise[i],
            squash=1.04 if i % 2 else 0.95,
            eyes='happy',
            hat_lift=1.4,
            beak_open=1,
            blush=1,
            wing_angle=-52 if i % 2 else -64,
            wing_sweep=40,
            hat_roll=roll[i],
            tip_swing=-roll[i] * 0.5,
            hat_height=hat_for(rise[i], 1.4),
            head_dy=0.5 if i % 2 else -0.3,
            shadow=1.0 - 0.1 * rise[i],
        )
        frames.append(make(pose, tears.get(i, ())))
    return ('emote_laugh', 0.1, frames)


def love():
    sway = (0, 3, 5, 3, 0, -3, -5, -3)
    squash = (1.0, 1.02, 1.03, 1.02, 1.0, 1.02, 1.03, 1.02)
    frames = []
    for i in range(8):
        hearts = []
        for k in range(3):
            phase = (i / 8 + k / 3) % 1.0
            x = 6 + k * 8 + round(2 * math.sin(phase * 6.28 + k))
            y = round(14 - phase * 10)
            hearts.append((HEART if k != 1 else HEART_SMALL, x, y))
        pose = Pose(
            squash=squash[i],
            eyes='heart',
            hat_lift=1.8,
            hat_height=6.0,
            blush=1,
            hat_roll=sway[i],
            tip_swing=-sway[i] * 0.3,
            wing_angle=-64,
            wing_sweep=60,
            stars=(1, 2, 1, 0, 1, 2, 1, 0)[i],
            head_dy=0.3 if i % 4 == 2 else 0,
        )
        frames.append(make(pose, hearts))
    return ('emote_love', 0.18, frames)


def surprised():
    rise = (0.0, 3.0, 3.4, 3.0, 0.0, 0.0)
    pop = (0.0, 2.6, 3.0, 2.2, -0.6, 0.0)
    squash = (1.0, 1.08, 1.08, 1.04, 0.9, 1.0)
    wing = (-78, -20, -8, -20, -75, -78)
    bangs = {
        1: [(EXCLAIM, 26, 4)],
        2: [(EXCLAIM, 26, 3), (SPARK, 4, 8)],
        3: [(EXCLAIM, 26, 4), (DOT_GOLD, 5, 10)],
        4: [(EXCLAIM, 26, 5)],
    }
    frames = []
    for i in range(6):
        pose = Pose(
            body_dy=rise[i],
            squash=squash[i],
            hat_lift=pop[i],
            eyes='wide' if i else 'normal',
            beak_open=1 if 1 <= i <= 4 else 0,
            wing_angle=wing[i],
            wing_sweep=20 if wing[i] > -60 else 50,
            tip_droop=0.45 if i == 0 else 0.0,
            tip_swing=-2.0 if i else 0.0,
            tip_back=0.5 if i else 3.5,
            hat_height=(9.0 if i in (0, 5) else 3.8 if i != 4 else 8.0),
            stars=2 if 1 <= i <= 3 else 1,
            feet='stand',
            shadow=1.0 - 0.1 * rise[i],
            hat_pitch=-4 if i else 0,
        )
        frames.append(make(pose, bangs.get(i, ())))
    return ('emote_surprised', 0.14, frames)


def confused():
    roll = (0, 6, 10, 6, 0, -6, -10, -6)
    look = (0, -1, -1, 0, 1, 1, 0, 0)
    glyphs = [
        (QUESTION, 25, 6),
        (QUESTION, 25, 5),
        (QUESTION, 25, 4),
        (QUESTION, 25, 5),
        (QUESTION, 25, 6),
        (QUESTION, 25, 5),
        (QUESTION, 25, 4),
        (QUESTION, 25, 5),
    ]
    fizzles = {
        1: [(HASH, 3, 4)],
        2: [(HASH, 3, 3), (DOT_GOLD, 8, 5), (DOT_GOLD, 2, 8)],
        3: [(PERCENT, 3, 5), (DOT_GOLD, 8, 3)],
        5: [(CROSS, 3, 5)],
        6: [(CROSS, 3, 4), (DOT_GOLD, 7, 6)],
        7: [(PERCENT, 3, 4)],
    }
    frames = []
    for i in range(8):
        pose = Pose(
            squash=1.0 + 0.01 * (i % 2),
            hat_roll=roll[i],
            tip_swing=-roll[i] * 0.5,
            tip_droop=0.6,
            eyes='normal',
            look_dx=look[i],
            look_dy=-1 if i in (2, 6) else 0,
            lid_slant=0.0,
            wing_angle=-78,
            wing_left_angle=-40 if i in (2, 3, 4) else -78,
            wing_sweep=40,
            stars=(1, 0, 1, 2, 1, 0, 1, 2)[i],
            head_dy=0.4 if i in (2, 6) else 0,
        )
        frames.append(make(pose, [glyphs[i]] + fizzles.get(i, [])))
    return ('emote_confused', 0.2, frames)


def animations():
    return [happy(), laugh(), love(), surprised(), confused()]
