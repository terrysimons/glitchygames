"""Hex emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math

from owl import EYE_GLYPHS, Canvas, Pose, draw_hex_digit, draw_owl, finalize_canvas

FRAME_INTERVAL = 0.16
FRAME_COUNT = 8

# New colors, only the glyphs reserved for emotes_b in MODEL.md.
PALETTE_EXTENSION = {
    'u': (255, 64, 32),  # anger red
    'U': (168, 24, 12),  # anger dark red
    'v': (255, 228, 90),  # bulb filament yellow
    'V': (214, 150, 28),  # bulb amber shade
    'W': (255, 251, 214),  # bulb white-hot
}

# Custom filament shapes. 'O P Q' orange, other glyphs are literal palette colors.
EYE_GLYPHS['sad'] = ['.O.', 'OPO', 'O.O', 'OQO', '.O.']  # a drooping, wet "o"
EYE_GLYPHS['one_based'] = ['.P.', 'OO.', '.O.', '.O.', 'OOO']  # a 1 with a base serif
EYE_GLYPHS['sad_small'] = ['...', '...', '.O.', 'OPO', '.O.']
EYE_GLYPHS['glare_left'] = ['uU.', '.uU', '.PQ', '.O.', '...']  # slants down toward the beak
EYE_GLYPHS['glare_right'] = ['.Uu', 'Uu.', 'QP.', '.O.', '...']
EYE_GLYPHS['glare_hot_left'] = ['Wu.', '.uU', '.Qu', '.O.', '...']
EYE_GLYPHS['glare_hot_right'] = ['.uW', 'Uu.', 'uQ.', '.O.', '...']


def stamp(canvas: Canvas, pattern: list[str], x: int, y: int) -> None:
    canvas.bitmap(pattern, x, y)


def finish(canvas: Canvas, pose: Pose) -> list[str]:
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: eyes sag, lids droop, head hangs, tufts fall, tears roll down both cheeks.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[list[str]]:
    frames = []
    sob = (0, 1, 1, 0, 1, 1, 0, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_dy=1 + sob[index] * 0,
            body_dy=sob[index] * 0,
                        eye_left='sine_low' if index not in (3, 7) else 'flat',
            eye_right='sine_low' if index not in (3, 7) else 'flat',
            eye_lid=0.25 if index not in (3, 7) else 0.45,
            tuft_lift=-2.0,
            glow=0.2,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False)
        # two tear streams from the eyes: a falling bead each, offset in phase
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % 8
            if progress < 6:
                tear_y = 11 + progress
                canvas.set(side_x, tear_y, 'G' if progress < 2 else 'g')
                canvas.set(side_x, tear_y + 1, 'g')
                canvas.set(side_x, tear_y + 2, 'h')
            elif progress == 6:
                canvas.set(side_x - 1, 17, 'h')
                canvas.set(side_x + 1, 17, 'h')
        # a little blue puddle forming under the owl is the shadow: leave it alone
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: red glare, bristling tufts, trembling, an anger vein pulsing in the corner, steam.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, x: int, y: int, size: int) -> None:
    if size == 0:
        return
    if size == 1:
        stamp(canvas, ['u.u', '.u.', 'u.u'], x, y)
    else:
        stamp(canvas, ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'][:5], x, y)


def emote_angry() -> list[list[str]]:
    frames = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_dx=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            head_dy=0,
                        eye_left='glare_hot_left' if hot else 'glare_left',
            eye_right='glare_hot_right' if hot else 'glare_right',
            eye_lid=0.0,
            beak_open=1 if index in (2, 3, 6, 7) else 0,
            tuft_lift=2.0,
            glow=0.9 if hot else 0.7,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, 24, 1, veins[index])
        if index in (1, 2, 5, 6):  # a curse: two dead hex digits spat to the left
            draw_hex_digit(canvas, 'D', 2, 2, glyph='u', hot='U')
            draw_hex_digit(canvas, '0', 6, 1, glyph='u', hot='U')
        # steam puffs rising from the head sides on alternating frames
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < 5:
                puff_y = 12 - step * 2
                canvas.set(puff_x, puff_y, 'g' if step < 3 else 'd')
                canvas.set(puff_x + (1 if puff_x < 16 else -1), puff_y + 1, 'd')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z = ['ggg', '.g.', 'ggg']
BIG_Z = ['gggg', '..g.', '.g..', 'gggg']


def emote_sleepy() -> list[list[str]]:
    frames = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= 0.85
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_dy=nods[index],
                        eye_left='flat' if closed else 'sine_slow',
            eye_right='flat' if closed else 'sine_slow',
            eye_lid=0.0 if closed else lids[index],
            tuft_lift=-1.0 - (nods[index] > 1),
            glow=0.2,
            gem=0.25 + 0.15 * (index in (3, 4, 5)),
        )
        canvas = draw_owl('s', pose, finalize=False)
        if index in (3, 4, 5):
            draw_hex_digit(canvas, '0', 3, 5, glyph='R', hot='R')  # a dozing hex digit
        # Z's drift up and right and grow; two of them in flight at once
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= 4
            pattern = BIG_Z if big else SMALL_Z
            stamp(canvas, pattern, 24 + min(step, 7) // 3, 12 - step if big else 11 - step)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): numerals cycle in the eyes, the eyes glance up and
# around, the chest rune pulses and a comet of cyan sparks orbits it, dots count up.
# ----------------------------------------------------------------------------------------
NUMERALS = ('0', '1', '8', '7', '3', 'plus', 'x', 'star')
CAST_DIGITS = '0123456789ABCDEF'
ORBIT_CENTER = (16.0, 21.0)
ORBIT_RADIUS = (5.0, 3.5)


def orbit_position(step: float) -> tuple[int, int]:
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[list[str]]:
    frames = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_dx=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            head_turn=0.0,
            eye_left=NUMERALS[index],
            eye_right=NUMERALS[(index + 3) % 8] if index % 4 == 2 else NUMERALS[index],
            eye_look_azimuth=0.0,
            eye_look_elevation=0.0,
            tuft_lift=1.0 if index % 2 else 0.0,
            glow=0.4 + 0.5 * pulse[index],
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        # comet of sparks circling the rune: cyan head, blue tail (dark enough to read on the belly)
        for trail, glyph in ((0, 'c'), (1, 'n'), (2, 'K')):
            x, y = orbit_position(index - trail)
            canvas.set(x, y, glyph)
        # a hex counter top left ticks through digits like a loading readout, and two more
        # digits drift beside the head
        for place, offset in enumerate((0, 4)):
            draw_hex_digit(canvas, CAST_DIGITS[(index * 2 + place * 5) % 16], 2 + offset, 1)
        draw_hex_digit(canvas, CAST_DIGITS[(index * 3 + 7) % 16], 26, 2 + index % 3)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays and the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF = ['.ggg.', 'gdddg', 'gdddg', '.gdg.', '..y..', '..Y..']
BULB_FLICKER = ['.ggg.', 'gVvVg', 'gVvVg', '.gVg.', '..y..', '..Y..']
BULB_ON = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']


def emote_idea() -> list[list[str]]:
    frames = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('sine', 'sine', 'dot', 'bang', 'star', 'star', 'star', 'sine_fast')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            eye_phase=index / 8.0,
            tail_phase=index / 8.0,
            body_dy=-1 if index == 3 else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_dy=-1 if index in (3, 4, 5) else 0,
                        eye_look_elevation=-6.0 if index in (1, 2) else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            tuft_lift=2.0 if index in (3, 4, 5) else 0.0,
            glow=0.5 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, bulb, 24, 2)
        if index >= 4:
            draw_hex_digit(canvas, 'F' if index % 2 else 'E', 2, 3 + index % 2)
            draw_hex_digit(canvas, '1' if index % 2 else 'D', 6, 1 + index % 2)
        if rays[index] >= 1:
            canvas.set(26, 0, 'v')
            canvas.set(23, 3, 'v')
            canvas.set(29, 3, 'v')
        if rays[index] == 2:
            canvas.set(24, 0, 'V')
            canvas.set(28, 0, 'V')
            canvas.set(23, 6, 'V')
            canvas.set(29, 6, 'V')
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
