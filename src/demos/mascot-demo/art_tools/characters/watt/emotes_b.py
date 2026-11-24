"""Watt emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 5..17) and are drawn before finalize_canvas so they get the outline.
"""

import math

from owl import Canvas, Pose, draw_owl, finalize_canvas

FRAME_INTERVAL = 0.16
FRAME_COUNT = 8

# Reserved glyphs for this module: u U
PALETTE_EXTENSION = {
    'u': (255, 64, 32),  # anger red
    'U': (168, 24, 12),  # anger dark red
}


def stamp(canvas: Canvas, pattern: list[str], x: int, y: int) -> None:
    canvas.bitmap(pattern, x, y)


def finish(canvas: Canvas, pose: Pose) -> list[str]:
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: worried brows, drooping lids, head hangs, the bulb dims nearly out, tears roll.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[list[str]]:
    frames = []
    for index in range(FRAME_COUNT):
        sob = index in (2, 5)
        pose = Pose(
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_dy=1,
            body_dy=1 if sob else 0,
            eye_left='sad',
            eye_right='sad',
            eye_lid=0.3 if index not in (3, 7) else 0.5,
            brow_tilt=-2,
            brow_raise=0,
            tail_sway=-1.0,
            gem=0.1 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for side_x, phase in ((11, 0), (21, 3)):
            progress = (index + phase) % 8
            if progress < 6:
                tear_y = 11 + progress
                canvas.set(side_x, tear_y, 'G' if progress < 2 else 'p')
                canvas.set(side_x, tear_y + 1, 'p')
                canvas.set(side_x, tear_y + 2, 'q')
            elif progress == 6:
                canvas.set(side_x - 1, 17, 'q')
                canvas.set(side_x + 1, 17, 'q')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: glaring eyes, slammed brows, trembling, an anger vein, steam, a hot orange bulb.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, x: int, y: int, size: int) -> None:
    if size == 1:
        stamp(canvas, ['u.u', '.u.', 'u.u'], x, y)
    else:
        stamp(canvas, ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'], x, y)


def emote_angry() -> list[list[str]]:
    frames = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            body_dx=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            eye_left='glare_left',
            eye_right='glare_right',
            brow_tilt=2,
            brow_raise=-1,
            beak_open=1 if index in (2, 3, 6, 7) else 0,
            tail_sway=(-2.0, 2.0)[index % 2],
            gem=0.85 if hot else 0.6,
            glow=0.4 if hot else 0.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, 25, 2, veins[index])
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < 5:
                puff_y = 12 - step * 2
                canvas.set(puff_x, puff_y, 'G' if step < 3 else 'p')
                canvas.set(puff_x + (1 if puff_x < 16 else -1), puff_y + 1, 'p')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, the head bobs and jerks up, the bulb breathes dim, Z's float.
# ----------------------------------------------------------------------------------------
SMALL_Z = ['ccc', '.c.', 'ccc']
BIG_Z = ['cccc', '..c.', '.c..', 'cccc']


def emote_sleepy() -> list[list[str]]:
    frames = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= 0.85
        pose = Pose(
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_dy=nods[index],
            eye_left='closed' if closed else 'open',
            eye_right='closed' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            brow_raise=-1,
            tail_sway=0.0,
            gem=0.15 + 0.2 * (index in (3, 4, 5)),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= 4
            pattern = BIG_Z if big else SMALL_Z
            stamp(canvas, pattern, 24 + min(step, 7) // 3, 12 - step if big else 11 - step)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): the eyes glance up and around, the filament pulses and
# a comet of Lucid-cyan sparks orbits the bulb, loading dots count up beside the head.
# ----------------------------------------------------------------------------------------
GLANCES = (
    'look_up',
    'look_up',
    'look_right',
    'look_right',
    'look_up',
    'look_left',
    'look_left',
    'look_up',
)
ORBIT_CENTER = (16.0, 19.2)
ORBIT_RADIUS = (6.2, 5.2)


def orbit_position(step: float) -> tuple[int, int]:
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[list[str]]:
    frames = []
    pulse = (0.3, 0.5, 0.75, 0.95, 0.75, 0.5, 0.3, 0.2)
    for index in range(FRAME_COUNT):
        pose = Pose(
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_dx=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            eye_left=GLANCES[index],
            eye_right=GLANCES[index],
            brow_raise=1 if index % 4 < 2 else 0,
            brow_tilt=-1 if index % 4 >= 2 else 0,
            tail_sway=(0.0, 1.0, 1.0, 0.0, -1.0, -1.0, 0.0, 0.0)[index],
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        for trail, glyph in ((0, 'C'), (1, 'c'), (2, 'd')):
            x, y = orbit_position(index - trail)
            canvas.set(x, y, glyph)
            if trail == 0:  # a brighter, plus-shaped head
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    canvas.set(x + dx, y + dy, 'c')
        dots = (index // 2) % 4
        for dot_index in range(dots):
            stamp(canvas, ['cc', 'cd'], 21 + dot_index * 3, 2)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a puzzled glance up, a flicker, then the bulb blazes white-hot, rays burst out and
# the eyes turn to stars.
# ----------------------------------------------------------------------------------------
def emote_idea() -> list[list[str]]:
    frames = []
    gems = (0.4, 0.2, 0.6, 0.15, 1.0, 1.0, 1.0, 0.8)
    eyes = ('look_up', 'look_up', 'wide', 'wide', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 0, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_dy=-1 if index in (4, 5) else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.7, 0.7, 0.3, 0.1)[index],
            head_dy=-1 if index in (4, 5, 6) else 0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            brow_raise=2 if index in (4, 5, 6) else 0,
            tail_lift=2.0 if index in (4, 5, 6) else 0.0,
            gem=gems[index],
            glow=0.0 if rays[index] == 0 else (1.0 if rays[index] == 2 else 0.5),
        )
        canvas = draw_owl('s', pose, finalize=False)
        if rays[index] >= 1:
            for ray_x, ray_y in ((3, 16), (28, 16), (4, 24), (27, 24), (16, 27)):
                canvas.set(ray_x, ray_y, 'v')
        if rays[index] == 2:
            for ray_x, ray_y in (
                (2, 18),
                (29, 18),
                (3, 21),
                (28, 21),
                (6, 28),
                (25, 28),
                (11, 29),
                (21, 29),
            ):
                canvas.set(ray_x, ray_y, 'V')
            for sparkle_x, sparkle_y in ((26, 2), (5, 3)):
                stamp(canvas, ['.v.', 'vWv', '.v.'], sparkle_x, sparkle_y)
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
