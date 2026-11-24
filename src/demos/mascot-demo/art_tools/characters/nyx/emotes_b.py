"""Nyx emotes, set B: sad, angry, sleepy, thinking, idea (facing the viewer, 8 frames, looping).

Props sit in the corners around the head and are drawn before finalize_canvas so they get the outline.
"""

import math

from emotes_a import SPARKLE, SPARKLE_DOT, beak_cell, build
from owl import Pose, draw_owl, finalize_canvas

PALETTE_EXTENSION = {
    'j': (255, 72, 56),  # anger red
    'J': (170, 28, 28),  # anger dark red
    'p': (150, 214, 255),  # tear light
    'q': (64, 140, 214),  # tear shade
}

TEAR_DROP = ['.p.', 'ppq', '.q.']
SWEAT = ['.p', 'pq', '.q']
ANGER_MARK = ['j.j', '.j.', 'j.j']
Z_BIG = ['yyyy', '..y.', '.y..', 'yyyy']
Z_SMALL = ['YYY', '.Y.', 'YYY']
Z_TINY = ['Y']
STAR_BIG = ['..y..', '..Y..', 'yYQYy', '..Y..', '..y..']
STAR_MED = ['.y.', 'yQy', '.y.']


def sad_frames() -> list[list[str]]:
    frames = []
    for index in range(8):
        blink = index in (3, 7)
        pose = Pose(
            breath=(0.0, 0.2, 0.5, 0.2, 0.0, 0.2, 0.5, 0.2)[index],
            head_dy=1,
            eye_left='big',
            eye_right='big',
            eye_lid=0.45 if blink else 0.3,
            pupil_dy=0.8,
            tuft_lift=-2.0,
            tail_lift=2.0,
            star_dim=True,
            star_phase=index,
            glow=0.2,
            gem=0.2 + 0.1 * (index % 2),
        )
        left_fall = (index * 2) % 12
        right_fall = (index * 2 + 6) % 12
        props = [
            (TEAR_DROP, 9, 12 + left_fall),
            (TEAR_DROP, 20, 12 + right_fall),
            (SWEAT, 26, 6 + (index % 3)),
        ]
        frames.append(build(pose, [p for p in props if p[2] < 28]))
    return frames


def angry_frames() -> list[list[str]]:
    shake = (0, 1, -1, 1, 0, -1, 1, -1)
    frames = []
    for index in range(8):
        pose = Pose(
            body_dx=shake[index],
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
            canvas.set(left - 6 + step, top - 8 + step, 'j')
            canvas.set(left + 6 - step, top - 8 + step, 'j')
        pulse = index % 4
        for bitmap, x, y in (
            (ANGER_MARK, 24, 2 + (pulse // 2)),
            (ANGER_MARK if pulse < 2 else ['.j.', 'jjj', '.j.'], 3, 3),
        ):
            canvas.bitmap(bitmap, x, y)
        if index % 2:
            canvas.bitmap(['.J.', 'JjJ'], 27, 9)
        finalize_canvas(canvas, pose)
        frames.append(canvas.rows())
    return frames


def sleepy_frames() -> list[list[str]]:
    lids = (0.2, 0.4, 0.6, 0.85, 1.0, 0.85, 0.5, 0.3)
    nod = (0, 0, 1, 1, 2, 1, 0, 0)
    frames = []
    for index in range(8):
        pose = Pose(
            head_dy=nod[index],
            breath=(0.0, 0.3, 0.7, 1.0, 1.0, 0.7, 0.3, 0.0)[index],
            eye_left='open',
            eye_right='open',
            eye_lid=lids[index],
            tuft_lift=-1.0,
            star_dim=lids[index] > 0.7,
            star_phase=index // 2,
            glow=0.3,
            gem=0.3,
        )
        props = []
        for bitmap, x, start, rise in (
            (Z_TINY, 22, 0, 1.4),
            (Z_SMALL, 23, 3, 1.3),
            (Z_BIG, 25, 6, 1.1),
        ):
            progress = (index + start) % 8
            if progress < 6:
                props.append((
                    bitmap,
                    min(x + progress // 2, 28 - len(bitmap[0]) + 1),
                    10 - round(progress * rise),
                ))
        frames.append(build(pose, [p for p in props if p[2] >= 1]))
    return frames


def thinking_frames() -> list[list[str]]:
    # AI loading: three stars orbit the head, the chest constellation lights node by node,
    # and the eyes glance up and around as if reading.
    frames = []
    for index in range(8):
        angle = index * math.pi / 4
        look = (-1.0, -0.7, 0.0, 0.7, 1.0, 0.7, 0.0, -0.7)[index]
        pose = Pose(
            eye_left='open',
            eye_right='open',
            eye_look_azimuth=look * 14.0,
            eye_look_elevation=10.0,
            pupil_dx=look,
            pupil_dy=-0.8,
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
                STAR_MED if orbit == 0 else SPARKLE_DOT,
                x - (1 if orbit == 0 else 0),
                y - (1 if orbit == 0 else 0),
            )
            if orbit == 0:
                for trail in range(1, 3):  # a little comet tail behind the lead star
                    tx = round(15.5 + 12.5 * math.cos(theta - trail * 0.35))
                    ty = round(11.0 + 9.0 * math.sin(theta - trail * 0.35))
                    canvas.set(tx, ty, 'Y' if trail == 1 else 'Z')
        # a loading indicator in the corner: Lucid-cyan dots light one after another
        for node in range(3):
            canvas.set(24 + node * 2, 29, 'c' if node <= index % 4 else 'd')
        finalize_canvas(canvas, pose)
        frames.append(canvas.rows())
    return frames


def idea_frames() -> list[list[str]]:
    # A star bursts into being above the right ear (growing, flashing white-hot), the owl hops, the
    # eyes go wide and the crown star flares.
    hop = (0, 0, -1, -2, -2, -1, 0, 0)
    sizes = (0, 1, 2, 3, 3, 2, 3, 2)
    frames = []
    for index in range(8):
        pose = Pose(
            body_dy=hop[index],
            breath=1.0,
            eye_left='wide',
            eye_right='wide',
            tuft_lift=2.0 if index >= 2 else 0.0,
            tail_lift=-1.0,
            star_phase=index,
            glow=1.0,
            gem=1.0,
            shadow=1.0 + hop[index] * 0.1,
            left_foot_lift=-hop[index],
            right_foot_lift=-hop[index],
        )
        canvas = draw_owl('s', pose, finalize=False)
        size = sizes[index]
        cx, cy = 26, 6
        if size >= 1:
            canvas.set(cx, cy, 'Q')
        if size >= 2:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                canvas.set(cx + dx, cy + dy, 'P')
        if size >= 3:
            for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                canvas.set(cx + dx, cy + dy, 'O')
            for dx, dy in ((1, 1), (-1, -1), (1, -1), (-1, 1)):
                canvas.set(cx + dx, cy + dy, 'y' if index % 2 == 0 else 'Y')
            for dx, dy in ((3, 0), (-3, 0), (0, 3), (0, -3)):
                canvas.set(cx + dx, cy + dy, 'R')
        for bitmap, x, y in (
            (SPARKLE_DOT, 4, 4),
            (SPARKLE if index % 2 else SPARKLE_DOT, 3, 14),
            (SPARKLE_DOT, 28, 16),
        ):
            canvas.bitmap(bitmap, x, y)
        if index in (3, 4):
            mouth_left, mouth_top = beak_cell(canvas)
            canvas.bitmap(['BB', 'oo'], mouth_left, mouth_top)
        finalize_canvas(canvas, pose)
        frames.append(canvas.rows())
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, sad_frames()),
        ('emote_angry', 0.1, angry_frames()),
        ('emote_sleepy', 0.25, sleepy_frames()),
        ('emote_thinking', 0.16, thinking_frames()),
        ('emote_idea', 0.18, idea_frames()),
    ]
