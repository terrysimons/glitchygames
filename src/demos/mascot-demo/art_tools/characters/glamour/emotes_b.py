"""Glamour emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners and are drawn
before finalize_canvas so they get the outline.
"""

import math

from owl import Canvas, Pose, draw_owl, finalize_canvas

FRAME_COUNT = 8


def finish(canvas: Canvas, pose: Pose) -> list[str]:
    finalize_canvas(canvas, pose)
    return canvas.rows()


def emote_sad() -> list[list[str]]:
    # Colors drain to one cool blue, lids droop, plumes fall, tears roll down both cheeks.
    frames = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            hue_phase=0.5,
            sheen_scale=0.12,
            tail_phase=index / 8.0,
            tail_sway=0.05,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_dy=1,
            eye_left='sad' if index not in (3, 7) else 'droop',
            eye_right='sad' if index not in (3, 7) else 'droop',
            eye_lid=0.3 if index not in (3, 7) else 0.0,
            tuft_lift=-3.0,
            glow=0.15,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for side_x, phase in ((10, 0), (22, 3)):
            progress = (index + phase) % 8
            if progress < 6:
                tear_y = 14 + progress
                canvas.set(side_x, tear_y, 'S' if progress < 2 else 'T')
                canvas.set(side_x, tear_y + 1, 'T')
            elif progress == 6:
                canvas.set(side_x - 1, 20, 'S')
                canvas.set(side_x + 1, 20, 'S')
        frames.append(finish(canvas, pose))
    return frames


def anger_vein(canvas: Canvas, x: int, y: int, size: int) -> None:
    if size == 1:
        canvas.bitmap(['U.U', '.U.', 'U.U'], x, y)
    else:
        canvas.bitmap(['UU.UU', 'UV.VU', '..U..', 'UV.VU', 'UU.UU'], x, y)


def emote_angry() -> list[list[str]]:
    # Glare, bristling plumes, trembling, an anger mark pulsing in the corner, steam; the sheen
    # strobes fast instead of drifting.
    frames = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            hue_phase=(index * 3 % 8) / 8.0,
            tail_phase=index / 8.0,
            tail_spread=1.0,
            tail_sway=0.25,
            body_dx=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            eye_left='glare_left',
            eye_right='glare_right',
            beak_open=1 if index in (2, 3, 6, 7) else 0,
            tuft_lift=3.0 if hot else 2.0,
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, 26, 1, veins[index])
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < 5:
                puff_y = 14 - step * 2
                canvas.set(puff_x, puff_y, 'Z' if step < 3 else 'b')
                canvas.set(puff_x + (1 if puff_x < 16 else -1), puff_y + 1, 'b')
        frames.append(finish(canvas, pose))
    return frames


SMALL_Z = ['ZZZ', '.Z.', 'ZZZ']
BIG_Z = ['ZZZZ', '..Z.', '.Z..', 'ZZZZ']


def emote_sleepy() -> list[list[str]]:
    # Eyes droop to closed, head bobs and jerks up, colors dim to a slow blue-violet, Z's float up.
    frames = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= 0.85
        pose = Pose(
            hue_phase=0.5,
            sheen_scale=0.15,
            tail_phase=index / 8.0,
            tail_sway=0.05,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_dy=nods[index],
            eye_left='closed' if closed else 'half',
            eye_right='closed' if closed else 'half',
            eye_lid=0.0 if closed else lids[index] * 0.6,
            tuft_lift=-2.0 - (nods[index] > 1),
            glow=0.15,
            gem=0.25 + 0.15 * (index in (3, 4, 5)),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= 4
            canvas.bitmap(
                BIG_Z if big else SMALL_Z, 25 + min(step, 7) // 3, 12 - step if big else 11 - step
            )
        frames.append(finish(canvas, pose))
    return frames


ORBIT_CENTER = (16.0, 21.0)
ORBIT_RADIUS = (5.0, 3.5)


def orbit_position(step: float) -> tuple[int, int]:
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[list[str]]:
    # The AI loading animation: eyes glance up and around, the rainbow sheen sweeps once, the
    # chest jewel pulses with a comet of cyan sparks orbiting it, dots count up in the corner.
    frames = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    looks = ((-10, 8), (-6, 12), (0, 12), (8, 10), (10, 4), (6, 0), (0, 4), (-8, 4))
    for index in range(FRAME_COUNT):
        pose = Pose(
            hue_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_dx=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            eye_look_azimuth=looks[index][0],
            eye_look_elevation=looks[index][1],
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        for trail, glyph in ((0, 'C'), (1, 'c'), (2, 'd')):
            x, y = orbit_position(index - trail)
            canvas.set(x, y, glyph)
        dots = (index // 2) % 4
        for dot_index in range(dots):
            canvas.bitmap(['cc', 'cd'], 23 + dot_index * 3, 1)
        frames.append(finish(canvas, pose))
    return frames


BULB_OFF = ['.bbb.', 'baaab', 'baaab', '.bab.', '..L..', '..L..']
BULB_FLICKER = ['.bbb.', 'bXWXb', 'bXWXb', '.bXb.', '..L..', '..L..']
BULB_ON = ['.WWW.', 'WYWWX', 'WWWWX', '.WWX.', '..L..', '..L..']
BULB_BRIGHT = ['.WYW.', 'WYYWX', 'WYWWX', '.WWX.', '..K..', '..L..']


def emote_idea() -> list[list[str]]:
    # A glance up, a flicker, then a bulb lights with rays, the eyes turn to gold stars and
    # the plumes shoot up.
    frames = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'open', 'dot', 'wide', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            hue_phase=index / 8.0,
            tail_phase=index / 8.0,
            tail_spread=0.6 if rays[index] else 0.0,
            body_dy=-1 if index == 3 else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_dy=-1 if index in (3, 4, 5) else 0,
            eye_look_elevation=-6.0 if index in (1, 2) else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=3.0 if index in (3, 4, 5) else 0.0,
            glow=0.5 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            canvas.bitmap(bulb, 25, 3)
        if rays[index] >= 1:
            canvas.set(27, 1, 'W')
            canvas.set(24, 4, 'W')
            canvas.set(30, 4, 'W')
        if rays[index] == 2:
            canvas.set(25, 1, 'X')
            canvas.set(29, 1, 'X')
            canvas.set(24, 7, 'X')
            canvas.set(30, 7, 'X')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', 0.16, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
