"""Puca emotes, set B: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer ('s'), 8 frames each, looping. Props sit in the free corners (the head
occupies x 7..25, y 1..19) and are drawn before finalize_canvas so they get the outline.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.puca.owl import Canvas, Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

FRAME_INTERVAL: Final = 0.16
FRAME_COUNT: Final = 8
# Sad: a tear rolls for this many frames (bright for the first), then splashes for one frame
TEAR_ROLL_FRAMES: Final = 6
TEAR_BRIGHT_FRAMES: Final = 2
# Angry: a steam puff rises for this many frames (bright for the first); puffs left of this
# column drift right, the others left
STEAM_FRAMES: Final = 5
STEAM_BRIGHT_FRAMES: Final = 3
STEAM_CENTER_COLUMN: Final = 16
# Sleepy: a lid this closed shuts the eyes; from this step of a Z's cycle it is the big one
CLOSED_LID: Final = 0.85
BIG_Z_FROM_STEP: Final = 4
# Idea: the frame the bulb comes on, and the ray count of the brightest frames
BULB_ON_FRAME: Final = 3
FULL_RAYS: Final = 2

# New colors, only the glyphs reserved for emotes_b in MODEL.md.
PALETTE_EXTENSION: Final = {
    'u': (255, 64, 32),  # anger red
    'U': (168, 24, 12),  # anger dark red
    'v': (255, 228, 90),  # bulb filament yellow
    'V': (214, 150, 28),  # bulb amber shade
    'W': (255, 251, 214),  # bulb white-hot
}


def stamp(canvas: Canvas, pattern: list[str], *, x: int, y: int) -> None:
    """Stamp a pattern of glyphs with its top-left at (x, y); '.' is transparent."""
    canvas.bitmap(rows=pattern, x=x, y=y)


def finish(canvas: Canvas, pose: Pose) -> Frame:
    """Outline the canvas and return its rows.

    Returns:
        The frame's rows.

    """
    finalize_canvas(canvas, pose)
    return canvas.rows()


# ----------------------------------------------------------------------------------------
# Sad: heavy lids, hare ears flopped down and out, head hanging, tears rolling down both cheeks.
# ----------------------------------------------------------------------------------------
def emote_sad() -> list[Frame]:
    """Sad: heavy lids, hare ears flopped down and out, head hanging, tears rolling down.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            tail_phase=index / 8.0,
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1,
            eye_left='open' if index not in {3, 7} else 'line',
            eye_right='open' if index not in {3, 7} else 'line',
            eye_lid=0.3 if index not in {3, 7} else 0.0,
            brow_left=0.0,
            brow_right=0.0,
            hare=0.8,
            ear_bend=4.0 + (index in {2, 3, 6}),
            tail_lift=-1.0,
            glow=0.15,
            gem=0.2 + 0.1 * (index % 2),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for side_x, phase in ((12, 0), (20, 3)):
            progress = (index + phase) % 8
            if progress < TEAR_ROLL_FRAMES:
                tear_y = 14 + progress
                canvas.paint(
                    x=side_x, y=tear_y, glyph='G' if progress < TEAR_BRIGHT_FRAMES else 'g'
                )
                canvas.paint(x=side_x, y=tear_y + 1, glyph='g')
                canvas.paint(x=side_x, y=tear_y + 2, glyph='h')
            elif progress == TEAR_ROLL_FRAMES:
                canvas.paint(x=side_x - 1, y=20, glyph='h')
                canvas.paint(x=side_x + 1, y=20, glyph='h')
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Angry: a steep brow, goat horns pushing out, trembling, an anger vein pulsing, steam.
# ----------------------------------------------------------------------------------------
def anger_vein(canvas: Canvas, *, x: int, y: int, size: int) -> None:
    """Stamp the pulsing anger vein: none, a small one (size 1) or a big one."""
    if size == 0:
        return
    if size == 1:
        stamp(canvas, ['u.u', '.u.', 'u.u'], x=x, y=y)
    else:
        stamp(canvas, ['uu.uu', 'uU.Uu', '..u..', 'uU.Uu', 'uu.uu'], x=x, y=y)


def emote_angry() -> list[Frame]:
    """Angry: a steep brow, goat horns pushing out, trembling, a pulsing vein, steam.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    veins = (1, 2, 2, 1, 1, 2, 2, 1)
    goat = (0.5, 0.8, 1.0, 1.0, 1.0, 1.0, 1.0, 0.8)
    for index in range(FRAME_COUNT):
        hot = index % 2 == 0
        pose = Pose(
            tail_phase=index / 8.0,
            body_offset_x=shake[index],
            breath=(0.9, 0.3, 0.9, 0.3, 0.9, 0.3, 0.9, 0.3)[index],
            eye_left='open',
            eye_right='open',
            brow_left=1.0,
            brow_right=1.0,
            goat=goat[index],
            beak_open=1 if index in {2, 3, 6, 7} else 0,
            tuft_lift=-1.0,
            glow=0.9 if hot else 0.6,
            gem=0.9 if hot else 0.6,
        )
        canvas = draw_owl('s', pose, finalize=False)
        anger_vein(canvas, x=25, y=1, size=veins[index])
        for puff_x, phase in ((5, 0), (27, 4)):
            step = (index + phase) % 8
            if step < STEAM_FRAMES:
                puff_y = 11 - step * 2
                canvas.paint(x=puff_x, y=puff_y, glyph='g' if step < STEAM_BRIGHT_FRAMES else 'd')
                canvas.paint(
                    x=puff_x + (1 if puff_x < STEAM_CENTER_COLUMN else -1), y=puff_y + 1, glyph='d'
                )
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Sleepy: eyes droop to slits, head bobs and jerks up, Z's float into the corner.
# ----------------------------------------------------------------------------------------
SMALL_Z: Final = ['ggg', '.g.', 'ggg']
BIG_Z: Final = ['gggg', '..g.', '.g..', 'gggg']


def emote_sleepy() -> list[Frame]:
    """Sleepy: eyes droop to slits, the head bobs and jerks up, Z's float into the corner.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    lids = (0.35, 0.5, 0.7, 0.9, 1.0, 1.0, 0.6, 0.4)
    nods = (0, 1, 1, 2, 2, 2, 0, 0)
    for index in range(FRAME_COUNT):
        closed = lids[index] >= CLOSED_LID
        pose = Pose(
            tail_phase=index / 8.0,
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            head_offset_y=nods[index],
            eye_left='sleep' if closed else 'open',
            eye_right='sleep' if closed else 'open',
            eye_lid=0.0 if closed else lids[index],
            brow_left=0.0,
            brow_right=0.0,
            tuft_lift=-1.0 - (nods[index] > 1),
            glow=0.15,
            gem=0.25 + 0.15 * (index in {3, 4, 5}),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for phase in (0, 4):
            step = (index + phase) % 8
            big = step >= BIG_Z_FROM_STEP
            pattern = BIG_Z if big else SMALL_Z
            stamp(canvas, pattern, x=25 + min(step, 7) // 3, y=12 - step if big else 11 - step)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Thinking (the AI loading animation): the trickster cycles through its shapes (hare ears, goat
# horns, a horse's mane) while its eyes glance around, a comet of cyan sparks orbits the chest
# crescent and loading dots count up.
# ----------------------------------------------------------------------------------------
ORBIT_CENTER: Final = (16.0, 20.5)
ORBIT_RADIUS: Final = (5.0, 3.5)
SHAPE_HARE: Final = (0.0, 0.6, 1.0, 0.6, 0.0, 0.0, 0.0, 0.0)
SHAPE_GOAT: Final = (0.0, 0.0, 0.0, 0.5, 1.0, 0.5, 0.0, 0.0)
SHAPE_MANE: Final = (0.0, 0.0, 0.0, 0.0, 0.0, 0.5, 1.0, 0.5)
LOOK: Final = (-14.0, -14.0, 0.0, 14.0, 14.0, 14.0, 0.0, -14.0)
THINK_EYES: Final = ('open', 'open', 'wide', 'open', 'open', 'wide', 'open', 'open')


def orbit_position(step: float) -> tuple[int, int]:
    """Return where the thought sparkle is on its orbit around the head after ``step`` of 8.

    Returns:
        The pixel.

    """
    angle = step / 8.0 * 2.0 * math.pi - math.pi / 2.0
    return (
        round(ORBIT_CENTER[0] + math.cos(angle) * ORBIT_RADIUS[0]),
        round(ORBIT_CENTER[1] + math.sin(angle) * ORBIT_RADIUS[1]),
    )


def emote_thinking() -> list[Frame]:
    """Thinking: the eyes glance around, a sparkle orbits the head, shapes flicker.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    pulse = (0.4, 0.6, 0.85, 1.0, 0.85, 0.6, 0.4, 0.3)
    for index in range(FRAME_COUNT):
        pose = Pose(
            tail_phase=index / 8.0,
            breath=0.3 + 0.2 * math.sin(index / 8.0 * 2 * math.pi),
            head_offset_x=(-1, -1, 0, 1, 1, 1, 0, -1)[index],
            eye_left=THINK_EYES[index],
            eye_right=THINK_EYES[index],
            eye_look_azimuth=LOOK[index],
            eye_look_elevation=-6.0 if index in {1, 2, 3} else 0.0,
            hare=SHAPE_HARE[index],
            goat=SHAPE_GOAT[index],
            mane=SHAPE_MANE[index],
            glow=0.3 + 0.4 * pulse[index],
            gem=pulse[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        for trail, glyph in ((0, 'c'), (1, 'N'), (2, 'K')):
            x, y = orbit_position(index - trail)
            canvas.paint(x=x, y=y, glyph=glyph)
        dots = (index // 2) % 4
        for dot_index in range(dots):
            stamp(canvas, ['cc', 'cd'], x=23 + dot_index * 3, y=1)
        frames.append(finish(canvas, pose))
    return frames


# ----------------------------------------------------------------------------------------
# Idea: a glance up, a flicker, then a bulb lights up with rays, the ears perk straight up and
# the eyes turn to stars.
# ----------------------------------------------------------------------------------------
BULB_OFF: Final = ['.ggg.', 'gdddg', 'gdddg', '.gdg.', '..y..', '..Y..']
BULB_FLICKER: Final = ['.ggg.', 'gVvVg', 'gVvVg', '.gVg.', '..y..', '..Y..']
BULB_ON: Final = ['.vvv.', 'vWvvV', 'vvvvV', '.vvV.', '..y..', '..Y..']
BULB_BRIGHT: Final = ['.vWv.', 'vWWvV', 'vWvvV', '.vvV.', '..Z..', '..Y..']


def emote_idea() -> list[Frame]:
    """Idea: a light bulb flickers on over the head and shines.

    Returns:
        The eight frames.

    """
    frames: list[Frame] = []
    bulbs = (None, BULB_OFF, BULB_FLICKER, BULB_ON, BULB_BRIGHT, BULB_BRIGHT, BULB_ON, BULB_ON)
    eyes = ('open', 'open', 'dot', 'bang', 'star', 'star', 'star', 'open')
    rays = (0, 0, 0, 1, 2, 2, 1, 0)
    hare = (0.0, 0.0, 0.3, 1.0, 1.0, 1.0, 0.6, 0.0)
    for index in range(FRAME_COUNT):
        pose = Pose(
            tail_phase=index / 8.0,
            body_offset_y=-1 if index == BULB_ON_FRAME else 0,
            breath=(0.0, 0.2, 0.4, 0.2, 0.6, 0.6, 0.3, 0.1)[index],
            head_offset_y=-1 if index in {3, 4, 5} else 0,
            eye_look_elevation=-6.0 if index in {1, 2} else 0.0,
            eye_left=eyes[index],
            eye_right=eyes[index],
            brow_left=0.55 if eyes[index] == 'open' else 0.0,
            brow_right=0.15 if eyes[index] == 'open' else 0.0,
            hare=hare[index],
            glow=0.4 + 0.1 * rays[index] * 4,
            gem=0.5 + 0.25 * rays[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        bulb = bulbs[index]
        if bulb is not None:
            stamp(canvas, bulb, x=25, y=2)
        if rays[index] >= 1:
            canvas.paint(x=27, y=1, glyph='v')
            canvas.paint(x=24, y=3, glyph='v')
            canvas.paint(x=30, y=3, glyph='v')
        if rays[index] == FULL_RAYS:
            canvas.paint(x=25, y=1, glyph='V')
            canvas.paint(x=29, y=1, glyph='V')
            canvas.paint(x=24, y=6, glyph='V')
            canvas.paint(x=30, y=6, glyph='V')
        frames.append(finish(canvas, pose))
    return frames


def animations() -> list[Animation]:
    """Return the five emotes of part B.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', FRAME_INTERVAL, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
