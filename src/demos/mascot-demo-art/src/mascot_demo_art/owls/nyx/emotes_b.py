"""Nyx emotes, set B: sad, angry, sleepy, thinking, idea.

Each faces the viewer, 8 frames, looping. Props sit in the corners around the head and are drawn
before finalize_canvas so they get the outline.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.nyx.emotes_a import (
    SPARKLE,
    SPARKLE_DOT,
    Prop,
    beak_cell,
    build,
)
from mascot_demo_art.owls.nyx.owl import Pose, draw_owl, finalize_canvas

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.nyx.owl import Canvas

FRAME_COUNT: Final = 8
# The lowest row a falling tear or sweat drop may reach before it is left out
DROP_FLOOR: Final = 28
# The sad owl blinks on these frames
BLINK_FRAMES: Final = frozenset({3, 7})
# The angry owl's mark pulses: it is the big one in the first half of a four-frame cycle
ANGER_PULSE_HALF: Final = 2
# The sleepy owl's stars dim when the lid is lower than this
SLEEPY_LID_DIM: Final = 0.7
# A sleepy Z drifts for this many frames before it is gone
Z_LIFETIME: Final = 6
# The idea star's size grows through these stages (each adds a ring)
IDEA_PLUS_SIZE: Final = 2
IDEA_RAYS_SIZE: Final = 3
# The idea owl's ears rise from this frame on, and its mouth opens on these frames
IDEA_EARS_FROM: Final = 2
IDEA_MOUTH_FRAMES: Final = frozenset({3, 4})

PALETTE_EXTENSION: Final = {
    'j': (255, 72, 56),  # anger red
    'J': (170, 28, 28),  # anger dark red
    'p': (150, 214, 255),  # tear light
    'q': (64, 140, 214),  # tear shade
}

TEAR_DROP: Final = ['.p.', 'ppq', '.q.']
SWEAT: Final = ['.p', 'pq', '.q']
ANGER_MARK: Final = ['j.j', '.j.', 'j.j']
Z_BIG: Final = ['yyyy', '..y.', '.y..', 'yyyy']
Z_SMALL: Final = ['YYY', '.Y.', 'YYY']
Z_TINY: Final = ['Y']
STAR_MED: Final = ['.y.', 'yQy', '.y.']


def sad_frames() -> list[Frame]:
    """Big wet eyes, drooping ears, dim stars, tears and a sweat drop falling.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        blink = index in BLINK_FRAMES
        pose = Pose(
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_offset_y=1,
            eye_left='big',
            eye_right='big',
            eye_lid=0.45 if blink else 0.3,
            pupil_offset_y=0.8,
            tuft_lift=-2.0,
            tail_lift=2.0,
            star_dim=True,
            star_phase=index,
            glow=0.2,
            gem=0.2 + 0.1 * (index % 2),
        )
        left_fall = (index * 2) % 12
        right_fall = (index * 2 + 6) % 12
        props: list[Prop] = [
            (TEAR_DROP, 9, 12 + left_fall),
            (TEAR_DROP, 20, 12 + right_fall),
            (SWEAT, 26, 6 + (index % 3)),
        ]
        frames.append(build(pose, [prop for prop in props if prop[2] < DROP_FLOOR]))
    return frames


def angry_frames() -> list[Frame]:
    """A shaking owl with red brows slanting toward the beak, anger marks and a glow.

    Returns:
        The frames.

    """
    shake = (0, 1, -1, 1, 0, -1, 1, -1)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_offset_x=shake[index],
            breath=1.0 if index % 2 else 0.5,
            eye_left='tiny' if index % 2 else 'open',
            eye_right='tiny' if index % 2 else 'open',
            eye_lid=0.35,
            tuft_lift=1.5,
            tail_lift=-1.0,
            tail_sway=3.0 * shake[index],
            star_phase=index,
            glow=0.9,
            gem=0.3,
            shadow=0.9,
        )
        canvas = draw_owl('s', pose, finalize=False)
        left, top = beak_cell(canvas)
        # angry brows: red slashes slanting down toward the beak over each eye
        for step in range(4):
            canvas.paint(x=left - 6 + step, y=top - 8 + step, glyph='j')
            canvas.paint(x=left + 6 - step, y=top - 8 + step, glyph='j')
        pulse = index % 4
        for bitmap, x, y in (
            (ANGER_MARK, 24, 2 + (pulse // 2)),
            (ANGER_MARK if pulse < ANGER_PULSE_HALF else ['.j.', 'jjj', '.j.'], 3, 3),
        ):
            canvas.bitmap(rows=bitmap, x=x, y=y)
        if index % 2:
            canvas.bitmap(rows=['.J.', 'JjJ'], x=27, y=9)
        finalize_canvas(canvas, pose)
        frames.append(canvas.rows())
    return frames


def sleepy_frames() -> list[Frame]:
    """Lids sink, the head nods, the stars dim and Zs drift up.

    Returns:
        The frames.

    """
    lids = (0.2, 0.4, 0.6, 0.85, 1.0, 0.85, 0.5, 0.3)
    nod = (0, 0, 1, 1, 2, 1, 0, 0)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            head_offset_y=nod[index],
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            eye_left='open',
            eye_right='open',
            eye_lid=lids[index],
            tuft_lift=-1.0,
            star_dim=lids[index] > SLEEPY_LID_DIM,
            star_phase=index // 2,
            glow=0.3,
            gem=0.3,
        )
        props: list[Prop] = []
        for bitmap, x, start, rise in (
            (Z_TINY, 22, 0, 1.4),
            (Z_SMALL, 23, 3, 1.3),
            (Z_BIG, 25, 6, 1.1),
        ):
            progress = (index + start) % 8
            if progress < Z_LIFETIME:
                props.append((
                    bitmap,
                    min(x + progress // 2, 28 - len(bitmap[0]) + 1),
                    10 - round(progress * rise),
                ))
        frames.append(build(pose, [prop for prop in props if prop[2] >= 1]))
    return frames


def thinking_frames() -> list[Frame]:
    """AI loading: three stars orbit the head, the chest constellation lights node by node.

    The eyes glance up and around as if reading.

    Returns:
        The frames.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        angle = index * math.pi / 4
        look = (-1.0, -0.7, 0.0, 0.7, 1.0, 0.7, 0.0, -0.7)[index]
        pose = Pose(
            eye_left='open',
            eye_right='open',
            eye_look_azimuth=look * 14.0,
            eye_look_elevation=10.0,
            pupil_offset_x=look,
            pupil_offset_y=-0.8,
            head_turn=look * 8.0,
            tuft_lift=0.5,
            star_phase=index,
            gem=0.4 + 0.6 * ((index % 4) / 3.0),
            glow=0.6 + 0.3 * math.sin(angle),
        )
        canvas = draw_owl('s', pose, finalize=False)
        for orbit in range(3):
            theta = angle + orbit * 2.0 * math.pi / 3.0
            x = round(15.5 + 12.5 * math.cos(theta))
            y = max(3, round(11.0 + 9.0 * math.sin(theta)))
            canvas.bitmap(
                rows=STAR_MED if orbit == 0 else SPARKLE_DOT,
                x=x - (1 if orbit == 0 else 0),
                y=y - (1 if orbit == 0 else 0),
            )
            if orbit == 0:
                for trail in range(1, 3):  # a little comet tail behind the lead star
                    orbit_x = round(15.5 + 12.5 * math.cos(theta - trail * 0.35))
                    orbit_y = round(11.0 + 9.0 * math.sin(theta - trail * 0.35))
                    canvas.paint(x=orbit_x, y=orbit_y, glyph='Y' if trail == 1 else 'Z')
        # a loading indicator in the corner: Lucid-cyan dots light one after another
        for node in range(3):
            canvas.paint(x=24 + node * 2, y=29, glyph='c' if node <= index % 4 else 'd')
        finalize_canvas(canvas, pose)
        frames.append(canvas.rows())
    return frames


def _paint_idea_star(canvas: Canvas, *, size: int, index: int) -> None:
    """Paint the idea star above the right ear, growing ring by ring with its size (0 to 3)."""
    star_x, star_y = 26, 6
    if size >= 1:
        canvas.paint(x=star_x, y=star_y, glyph='Q')
    if size >= IDEA_PLUS_SIZE:
        for offset_x, offset_y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            canvas.paint(x=star_x + offset_x, y=star_y + offset_y, glyph='P')
    if size >= IDEA_RAYS_SIZE:
        for offset_x, offset_y in ((2, 0), (-2, 0), (0, 2), (0, -2)):
            canvas.paint(x=star_x + offset_x, y=star_y + offset_y, glyph='O')
        for offset_x, offset_y in ((1, 1), (-1, -1), (1, -1), (-1, 1)):
            canvas.paint(
                x=star_x + offset_x, y=star_y + offset_y, glyph='y' if index % 2 == 0 else 'Y'
            )
        for offset_x, offset_y in ((3, 0), (-3, 0), (0, 3), (0, -3)):
            canvas.paint(x=star_x + offset_x, y=star_y + offset_y, glyph='R')


def idea_frames() -> list[Frame]:
    """A star bursts into being above the right ear, the owl hops and the eyes go wide.

    The star grows and flashes white-hot; the crown star flares.

    Returns:
        The frames.

    """
    hop = (0, 0, -1, -2, -2, -1, 0, 0)
    sizes = (0, 1, 2, 3, 3, 2, 3, 2)
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            body_offset_y=hop[index],
            breath=1.0,
            eye_left='wide',
            eye_right='wide',
            tuft_lift=2.0 if index >= IDEA_EARS_FROM else 0.0,
            tail_lift=-1.0,
            star_phase=index,
            glow=1.0,
            gem=1.0,
            shadow=1.0 + hop[index] * 0.1,
            left_foot_lift=-hop[index],
            right_foot_lift=-hop[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        _paint_idea_star(canvas, size=sizes[index], index=index)
        for bitmap, x, y in (
            (SPARKLE_DOT, 4, 4),
            (SPARKLE if index % 2 else SPARKLE_DOT, 3, 14),
            (SPARKLE_DOT, 28, 16),
        ):
            canvas.bitmap(rows=bitmap, x=x, y=y)
        if index in IDEA_MOUTH_FRAMES:
            mouth_left, mouth_top = beak_cell(canvas)
            canvas.bitmap(rows=['BB', 'oo'], x=mouth_left, y=mouth_top)
        finalize_canvas(canvas, pose)
        frames.append(canvas.rows())
    return frames


def animations() -> list[Animation]:
    """Return the five emote animations of this set.

    Returns:
        The animations.

    """
    return [
        ('emote_sad', 0.2, sad_frames()),
        ('emote_angry', 0.1, angry_frames()),
        ('emote_sleepy', 0.25, sleepy_frames()),
        ('emote_thinking', 0.16, thinking_frames()),
        ('emote_idea', 0.18, idea_frames()),
    ]
