"""Fuse emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 8..25, y 3..16) and are drawn before finalize_canvas so they get the outline.
"""

import math

from owl import Canvas, Pose, draw_owl, finalize_canvas

FRAME_INTERVAL = 0.16
FRAME_COUNT = 8


def stamp(canvas: Canvas, pattern: list[str], x: int, y: int) -> None:
    canvas.bitmap(pattern, x, y)


def finish(canvas: Canvas, pose: Pose) -> list[str]:
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: the wire goes cold and straight, eyes droop, head hangs, tufts fall, tears roll.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[list[str]]:
    frames = []
    for index in range(FRAME_COUNT):
        sob = index in (3, 7)
        pose = Pose(
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_dy=1,
            eye_left='droop',
            eye_right='droop',
            eye_lid=0.25 if sob else 0.0,
            pupil_dy=1,
            wire_wiggle=0.0,
            wire_phase=index / 8.0,
            heat=0.05 if index not in (3, 7) else 0.15,
            tuft_lift=-2.0,
            glow=0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((11, 0), (21, 3)):
            progress = (index + phase) % 8
            if progress < 6:
                tear_y = 12 + progress
                canvas.set(side_x, tear_y, 'p' if progress < 2 else 'q')
                canvas.set(side_x, tear_y + 1, 'q')
            elif progress == 6:
                canvas.set(side_x - 1, 19, 'q')
                canvas.set(side_x + 1, 19, 'q')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: Fuse is short-tempered. The wire winds up from orange to red, the glass tints hot,
# tufts bristle, the body trembles, an anger vein pulses and steam puffs off the head.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, x: int, y: int, size: int) -> None:
    if size == 1:
        stamp(canvas, ['u.u', '.u.', 'u.u'], x, y)
    elif size == 2:
        stamp(canvas, ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'], x, y)


def emote_angry() -> list[list[str]]:
    frames = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (0, 1, 1, 2, 2, 2, 1, 1)
    heats = (0.45, 0.58, 0.72, 0.86, 1.0, 1.0, 0.86, 0.64)
    for index in range(FRAME_COUNT):
        hot = heats[index] > 0.8
        pose = Pose(
            body_dx=shake[index] if heats[index] > 0.6 else 0,
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            eye_left='glare_hot' if hot else 'glare',
            eye_right='glare_hot' if hot else 'glare',
            beak_open=1 if index in (3, 4, 5) else 0,
            tuft_lift=2.0,
            wire_phase=index / 4.0,
            wire_wiggle=1.0 + (heats[index] > 0.8),
            heat=heats[index],
            glow=0.35 + 0.6 * heats[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, 25, 2, veins[index])
        # steam puffs rising from the head sides
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < 5 and heats[index] > 0.6:
                puff_y = 12 - step * 2
                canvas.set(puff_x, puff_y, 'f' if step < 3 else 'e')
                canvas.set(puff_x + (1 if puff_x < 16 else -1), puff_y + 1, 'e')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, the wire dims to a faint glow, Zs drift.
# ----------------------------------------------------------------------------------------
SMALL_Z = ['fff', '.f.', 'fff']
BIG_Z = ['ffff', '..f.', '.f..', 'ffff']


def emote_sleepy() -> list[list[str]]:
    frames = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= 0.85
        pose = Pose(
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_dy=nods[index],
            eye_left='line' if closed else 'open',
            eye_right='line' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            wire_wiggle=0.0 if closed else 1.0,
            wire_phase=index / 8.0,
            heat=0.12 + 0.1 * (index in (3, 4, 5)),
            tuft_lift=-1.0 - (nods[index] > 1),
            glow=0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= 4
            pattern = BIG_Z if big else SMALL_Z
            stamp(canvas, pattern, 23 + min(step, 7) // 3, 12 - step if big else 11 - step)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): a bright bead runs up the wire over and over like a
# progress bar, the eyes glance up and around, loading dots count up in cyan.
# ----------------------------------------------------------------------------------------
def emote_thinking() -> list[list[str]]:
    frames = []
    glances = ((-1, -1), (0, -1), (1, -1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0))
    for index in range(FRAME_COUNT):
        pupil_dx, pupil_dy = glances[index]
        pose = Pose(
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_dx=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            eye_left='open',
            eye_right='open',
            pupil_dx=pupil_dx,
            pupil_dy=pupil_dy,
            wire_phase=index / 8.0,
            wire_bead=index / 7.0,
            wire_wiggle=0.0,
            heat=0.3,
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.2 + 0.2 * (index % 4 == 3),
        )
        canvas = draw_owl('s', pose, finalize=False)
        dots = (index // 2) % 4
        for dot_index in range(dots):
            stamp(canvas, ['cc', 'cd'], 22 + dot_index * 3, 2)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then the wire flares white-hot and a bulb lights up with rays.
# ----------------------------------------------------------------------------------------
BULB_OFF = ['.fff.', 'fdddf', 'fdddf', '.fdf.', '..y..', '..Y..']
BULB_FLICKER = ['.fff.', 'fVvVf', 'fVvVf', '.fVf.', '..y..', '..Y..']
BULB_ON = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']


def emote_idea() -> list[list[str]]:
    frames = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'dot', 'dot', 'wide', 'wide', 'wide', 'open', 'open')
    heats = (0.25, 0.3, 0.5, 1.5, 1.5, 1.5, 0.8, 0.4)
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_dy=0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_dy=-1 if index in (3, 4, 5) else 0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            pupil_dx=1 if index in (1, 2) else 0,
            pupil_dy=-1 if index in (1, 2) else 0,
            wire_phase=index / 8.0,
            tuft_lift=2.0 if index in (3, 4, 5) else 0.0,
            heat=heats[index],
            glow=0.2 + 0.2 * rays[index],
            beak_open=1 if index in (4, 5) else 0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, bulb, 25, 3)
        if rays[index] >= 1:
            canvas.set(27, 2, 'v')
            canvas.set(24, 5, 'v')
            canvas.set(29, 5, 'v')
        if rays[index] == 2:
            canvas.set(25, 2, 'V')
            canvas.set(29, 2, 'V')
            canvas.set(24, 8, 'V')
            canvas.set(29, 8, 'V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', FRAME_INTERVAL, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
