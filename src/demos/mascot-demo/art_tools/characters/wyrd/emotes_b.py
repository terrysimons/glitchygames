"""Wyrd emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 6..26, y 3..20) and are drawn before finalize_canvas so they get the outline, except
the weave in emote_thinking, which is laid over the finished chest.
"""

import math

from owl import EYE_GLYPHS, Canvas, Pose, draw_owl, finalize_canvas

FRAME_COUNT = 8

# Reserved glyphs for this module: r s T u U v V w
PALETTE_EXTENSION = {
    'u': (255, 70, 40),  # anger red
    'U': (160, 26, 20),  # anger dark red
    'v': (255, 232, 120),  # bulb glow
    'V': (214, 160, 40),  # bulb amber shade
    'w': (255, 252, 226),  # bulb white-hot
}

EYE_GLYPHS['sad_wet'] = ['000', 'Y0Y', 'pYp']
EYE_GLYPHS['glare_left'] = ['uu.', 'YuU', '.Y.']  # red brow slanting down toward the beak
EYE_GLYPHS['glare_right'] = ['.uu', 'UuY', '.Y.']
EYE_GLYPHS['glare_hot_left'] = ['uw.', 'YuU', '.Y.']
EYE_GLYPHS['glare_hot_right'] = ['.wu', 'UuY', '.Y.']
EYE_GLYPHS['look'] = ['yYy', 'Y0Y', 'yYy']


def stamp(canvas: Canvas, pattern: list[str], x: int, y: int) -> None:
    canvas.bitmap(pattern, x, y)


def finish(canvas: Canvas, pose: Pose) -> list[str]:
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: heavy lids, head hangs, threads droop, tears roll down both cheeks.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[list[str]]:
    frames = []
    for index in range(FRAME_COUNT):
        wet = index in (2, 3, 6)
        pose = Pose(
            thread_phase=index / 16.0,
            tail_phase=index / 16.0,
            tail_sway=0.4,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_dy=1,
            eye_left='sad_wet' if wet else 'sad',
            eye_right='sad_wet' if wet else 'sad',
            eye_look_elevation=-4.0,
            head_nod=-4.0,
            glow=0.1,
            gem=0.2 + 0.1 * (index % 2),
            thread=0.6,
        )
        canvas = draw_owl('s', pose, finalize=False)
        for side_x, phase in ((11, 0), (21, 3)):
            progress = (index + phase) % 8
            if progress < 6:
                tear_y = 13 + progress
                canvas.set(side_x, tear_y, 'G' if progress < 2 else 'g')
                canvas.set(side_x, tear_y + 1, 'g')
                canvas.set(side_x, tear_y + 2, 'c')
            elif progress == 6:
                canvas.set(side_x - 1, 19, 'c')
                canvas.set(side_x + 1, 19, 'c')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, trembling, threads whipping, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, x: int, y: int, size: int) -> None:
    if size == 1:
        stamp(canvas, ['u.u', '.u.', 'u.u'], x, y)
    elif size == 2:
        stamp(canvas, ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'], x, y)


def emote_angry() -> list[list[str]]:
    frames = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            thread_phase=index / 4.0,
            tail_phase=index / 4.0,
            tail_sway=2.0,
            body_dx=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            eye_left='glare_hot_left' if hot else 'glare_left',
            eye_right='glare_hot_right' if hot else 'glare_right',
            beak_open=1 if index in (2, 3, 6, 7) else 0,
            glow=0.8 if hot else 0.5,
            gem=0.9 if hot else 0.6,
            thread=1.5,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, 24, 1, veins[index])
        for puff_x, phase in ((3, 0), (27, 4)):
            step = (index + phase) % 8
            if step < 5:
                puff_y = 12 - step * 2
                canvas.set(puff_x, puff_y, 'g' if step < 3 else 'd')
                canvas.set(puff_x + (1 if puff_x < 16 else -1), puff_y + 1, 'd')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: lids drop, the head nods and jerks up, gold Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z = ['PPP', '.O.', 'PPP']
BIG_Z = ['PPPP', '..O.', '.O..', 'PPPP']


def emote_sleepy() -> list[list[str]]:
    frames = []
    eyes = ('sleepy', 'sleepy', 'slit', 'closed', 'closed', 'closed', 'slit', 'sleepy')
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            thread_phase=index / 16.0,
            tail_phase=index / 16.0,
            tail_sway=0.3,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_dy=nods[index],
            head_nod=-3.0 * (nods[index] > 0),
            eye_left=eyes[index],
            eye_right=eyes[index],
            glow=0.1,
            gem=0.25 + 0.15 * (index in (3, 4, 5)),
            thread=0.5,
        )
        canvas = draw_owl('s', pose, finalize=False)
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= 4
            pattern = BIG_Z if big else SMALL_Z
            stamp(canvas, pattern, 24 + min(step, 7) // 4, 12 - step if big else 11 - step)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): Wyrd weaves. The wingtip threads draw into a swatch of
# cloth on the belly that fills from left to right (loading), a shuttle of white-hot light runs
# along the weft, the eyes glance up and around, and loading dots count up.
# ----------------------------------------------------------------------------------------
WEAVE_LEFT, WEAVE_TOP, WEAVE_COLUMNS, WEAVE_ROWS = 11, 23, 10, 4


def lay_weave(canvas: Canvas, columns: int, shuttle_column: int) -> None:
    for column in range(WEAVE_COLUMNS):
        for row in range(WEAVE_ROWS):
            x, y = WEAVE_LEFT + column, WEAVE_TOP + row
            if column < columns:
                canvas.set(x, y, 'O' if (column + row) % 2 == 0 else 'R')
            elif column == columns and row == 0:
                canvas.set(x, y, 'S')
    if 0 <= shuttle_column < WEAVE_COLUMNS:
        for row in range(WEAVE_ROWS):
            canvas.set(WEAVE_LEFT + shuttle_column, WEAVE_TOP + row, 'Q' if row % 2 == 0 else 'P')


def emote_thinking() -> list[list[str]]:
    frames = []
    looks = ((-10, 8), (0, 10), (10, 8), (10, 0), (0, 6), (-10, 6), (-10, 0), (0, 0))
    columns = (1, 2, 4, 5, 7, 8, 10, 10)
    for index in range(FRAME_COUNT):
        azimuth, elevation = looks[index]
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            tail_sway=0.6,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_turn=azimuth * 0.5,
            eye_left='look',
            eye_right='look',
            eye_look_azimuth=azimuth,
            eye_look_elevation=elevation,
            glow=0.3 + 0.3 * math.sin(index / 8.0 * math.pi) ** 2,
            gem=0.5 + 0.5 * (index % 2),
            thread=1.0,
        )
        canvas = draw_owl('s', pose, finalize=False)
        dots = (index // 2) % 4
        for dot_index in range(dots):
            stamp(canvas, ['cc', 'cd'], 22 + dot_index * 3, 0)
        finalize_canvas(canvas, pose)
        lay_weave(canvas, columns[index], columns[index] - 1 if index < 7 else -1)
        frames.append(canvas.rows())
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF = ['.ggg.', 'gdddg', 'gdddg', '.gdg.', '..8..', '..7..']
BULB_FLICKER = ['.ggg.', 'gVvVg', 'gVvVg', '.gVg.', '..8..', '..7..']
BULB_ON = ['.vvv.', 'vwvvV', 'vvvvV', '.vvV.', '..8..', '..7..']
BULB_BRIGHT = ['.vwv.', 'vwwvV', 'vwvvV', '.vvV.', '..9..', '..7..']


def emote_idea() -> list[list[str]]:
    frames = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'open', 'wide', 'wide', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            thread_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_dy=-1 if index == 3 else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_dy=-1 if index in (3, 4, 5) else 0,
            eye_look_elevation=-6.0 if index in (1, 2) else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            glow=0.3 + 0.2 * rays[index],
            gem=0.5 + 0.25 * rays[index],
            thread=1.0 + 0.3 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, bulb, 25, 2)
        if rays[index] >= 1:
            canvas.set(27, 0, 'v')
            canvas.set(24, 3, 'v')
            canvas.set(29, 3, 'v')
        if rays[index] == 2:
            canvas.set(25, 0, 'V')
            canvas.set(29, 0, 'V')
            canvas.set(24, 6, 'V')
            canvas.set(29, 6, 'V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.22, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.26, emote_sleepy()),
        ('emote_thinking', 0.17, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
