"""Cantrip emotes, part B: sad, angry, sleepy, thinking (the AI loading animation), idea.  All face the viewer."""

import math

from parts import (
    BULB,
    DOT_GOLD,
    PUFF,
    PUFF_BIG,
    SPARK,
    TEAR,
    Z_BIG,
    Z_SMALL,
    Pose,
    blit,
    render,
    rows_of,
)


def make(pose, overlays=(), behind=()):
    canvas = render(pose)
    for art, column, row in behind:
        blit(canvas, art, column, row, behind=True)
    for art, column, row in overlays:
        blit(canvas, art, column, row)
    return rows_of(canvas)


def sad():
    droop = (0.9, 1.0, 1.0, 0.95, 0.9, 1.0, 1.0, 0.95)
    frames = []
    for i in range(8):
        tears = []
        for side_x, offset in ((8, 0), (23, 4)):
            phase = ((i + offset) % 8) / 8
            tears.append((TEAR, side_x, round(15 + phase * 11)))
        pfft = []
        if i in (2, 3, 4):  # a failed little spell: gray puff from the hat tip
            pfft = [(PUFF, 21 + (i - 2), 4 - (i - 2))]
        pose = Pose(
            squash=0.94 + 0.01 * (i % 2),
            hat_lift=-1.8,
            tip_droop=1.0,
            tip_swing=3.0 + 0.5 * (i % 2),
            tip_back=1.0,
            hat_height=9.0,
            eyes='normal',
            lid_slant=-1.0,
            look_dy=1,
            wing_angle=-88,
            wing_sweep=55,
            head_dy=-0.5,
            stars=0,
            tail_lift=2,
        )
        frames.append(make(pose, tears + pfft))
    return ('emote_sad', 0.25, frames)


def angry():
    shake = (0.0, 0.7, -0.7, 0.7, -0.7, 0.7, -0.7, 0.0)
    frames = []
    for i in range(8):
        steam = []
        for k, x in enumerate((3, 26)):
            phase = ((i + k * 4) % 8) / 8
            steam.append((PUFF_BIG if phase < 0.5 else PUFF, x, round(15 - phase * 12)))
        sparks = [(DOT_GOLD, 24, 3)] if i in (1, 4, 6) else []
        pose = Pose(
            body_dx=shake[i],
            squash=0.97 + 0.02 * (i % 2),
            hat_lift=-1.2,
            tip_droop=0.1,
            tip_swing=-1.0,
            tip_back=1.0,
            eyes='normal',
            lid_slant=1.0,
            beak_open=1 if i % 2 else 0,
            wing_angle=-55,
            wing_sweep=35,
            hat_roll=(-3, 3)[i % 2],
            stars=0,
            shadow=1.0,
        )
        frames.append(make(pose, steam + sparks))
    return ('emote_angry', 0.15, frames)


def sleepy():
    openness = (0.6, 0.45, 0.3, 0.15, 0.0, 0.0, 0.2, 0.4)
    lift = (0.0, -0.5, -1.0, -1.6, -2.0, -1.8, -1.0, -0.4)
    frames = []
    for i in range(8):
        zeds = []
        if i >= 2:
            zeds.append((Z_SMALL, 23 + (i - 2) % 3, 9 - (i - 2)))
        if i >= 5 or i == 0:
            zeds.append((Z_BIG, 25, 3 + (i % 8 if i < 5 else i - 5)))
        pose = Pose(
            squash=1.0 - 0.03 * math.sin(i / 8 * 6.283),
            hat_lift=lift[i],
            head_dy=-0.8 * (lift[i] / -2.0),
            tip_droop=0.9,
            tip_swing=2.0 + (i % 4) * 0.4,
            openness=openness[i],
            eyes='normal',
            wing_angle=-86,
            wing_sweep=55,
            stars=0,
            tail_lift=8,
        )
        frames.append(make(pose, zeds))
    return ('emote_sleepy', 0.3, frames)


COMET_CENTER = (15.5, 14.5)
COMET_RADIUS = 13.0


def comet(i, count=8):
    """Three cyan pixels chasing round the sprite, drawn behind it."""
    result = []
    for tail, glyph in ((0, 'C'), (1, 'c'), (2, 'd'), (3, 'D')):
        angle = -math.pi / 2 + (i - tail * 0.45) / count * 2 * math.pi
        result.append((
            ((glyph * 2,) * 2) if tail == 0 else ((glyph,)),
            round(COMET_CENTER[0] + COMET_RADIUS * math.cos(angle)),
            round(COMET_CENTER[1] + COMET_RADIUS * math.sin(angle) * 0.95),
        ))
    return result


def thinking():
    look = ((1, -1), (1, -1), (0, -1), (-1, -1), (-1, -1), (-1, 0), (0, -1), (1, -1))
    roll = (3, 4, 5, 4, 3, 2, 3, 4)
    frames = []
    for i in range(8):
        pose = Pose(
            squash=1.0 + 0.012 * (i % 2),
            hat_roll=roll[i],
            tip_swing=1.5 - roll[i] * 0.3,
            tip_droop=0.55,
            look_dx=look[i][0],
            look_dy=look[i][1],
            eyes='normal',
            lid_slant=0.0,
            wing_angle=-78,
            wing_left_angle=-20 if True else -78,
            wing_sweep=60,
            stars=(0, 1, 2, 1, 0, 1, 2, 1)[i],
        )
        overlays = [(art, x, y) for art, x, y in comet(i)]
        frames.append(make(pose, behind=overlays))
    return ('emote_thinking', 0.2, frames)


def idea():
    rise = (0.0, 2.2, 1.6, 1.0, 1.0, 1.0, 0.5, 0.0)
    bulb_dim = (
        '..ggg..',
        '.gYYYg.',
        'gYYYYYg',
        'gYYYYYg',
        '.gYYYg.',
        '..gYg..',
        '..zZz..',
        '..zzz..',
    )
    frames = []
    for i in range(8):
        overlays = []
        if i == 1:
            overlays = [(DOT_GOLD, 6, 6), (SPARK, 4, 3)]
        elif i == 2:
            overlays = [(bulb_dim, 3, 2)]
        elif i >= 3:
            overlays = [(BULB, 3, 2)]
            if i % 2:
                overlays += [(('Y',), 2, 6), (('Y',), 11, 2), (('Y',), 2, 3)]
            else:
                overlays += [(('y',), 2, 5), (('y',), 11, 4), (('y',), 5, 1)]
            if i in (4, 5):
                overlays += [(('c',), 27, 9), (('C',), 28, 12), (('c',), 26, 15)]
        pose = Pose(
            body_dy=rise[i],
            squash=(1.0, 1.06, 1.03, 1.0, 1.0, 1.0, 1.0, 1.0)[i],
            eyes='sparkle' if i >= 2 else 'normal',
            beak_open=1 if 1 <= i <= 5 else 0,
            wing_angle=(-78, -15, -15, -30, -30, -30, -50, -78)[i],
            wing_sweep=25,
            hat_lift=(0, 1.5, 1.2, 0.8, 0.8, 0.8, 0.4, 0)[i],
            tip_droop=0.0 if 1 <= i <= 6 else 0.45,
            tip_swing=0.0,
            tip_back=0.5 if 1 <= i <= 6 else 3.5,
            hat_height=(4.2 if i == 1 else 5.5) if 1 <= i <= 6 else 9.0,
            stars=(1, 2, 2, 1, 2, 1, 2, 1)[i],
            shadow=1.0 - 0.1 * rise[i],
        )
        frames.append(make(pose, overlays))
    return ('emote_idea', 0.18, frames)


def animations():
    return [sad(), angry(), sleepy(), thinking(), idea()]
