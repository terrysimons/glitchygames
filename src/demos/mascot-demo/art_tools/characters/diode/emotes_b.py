"""Diode emotes, part B: sad, angry, sleepy, thinking (the loading animation), idea."""

import symbols
from emotes_a import _frames
from parts import Pose


def sad() -> list[list[str]]:
    droop = (0, 0, 1, 1, 1, 1, 0, 0)

    def pose(i):
        return Pose(
            eye_style='sad',
            brow_slant=-1,
            head_dy=1 + droop[i] * 0,
            squash=0.4,
            breath=(0, 0.5, 1, 0.5)[i % 4] * 0.6,
            crest_lift=-0.8,
            mark_glyph='d',
            head_dx=0,
        )

    def extras(canvas, i):
        y = 13 + i * 2
        if i < 7:
            canvas.bitmap(['g', 'G'], 19, min(y, 28))
        canvas.bitmap(['h'], 13, 15 + (i % 4)) if False else None
        if i >= 3:
            canvas.bitmap(['g', 'G'], 13, 14 + (i - 3) * 2)

    return _frames(8, pose, extras)


def angry() -> list[list[str]]:
    shake = (0, 1, -1, 1, -1, 1, -1, 0)

    def pose(i):
        return Pose(
            eye_style='angry',
            brow_slant=1,
            body_dx=shake[i],
            crest_lift=1.2 + 0.5 * (i % 2),
            mark_glyph='R',
            band_glow=0.0,
            squash=0.2,
            beak_open=1 if i % 2 else 0,
            head_dy=1,
        )

    def extras(canvas, i):
        canvas.bitmap(symbols.ANGER, 23, 2 + (i % 2))
        if i % 4 >= 2:
            canvas.bitmap(symbols.STEAM, 4, 4 - (i % 2))

    return _frames(8, pose, extras)


def sleepy() -> list[list[str]]:
    nod = (0, 0, 1, 1, 2, 1, 1, 0)

    def pose(i):
        return Pose(
            eye_style='sleepy',
            head_dy=nod[i],
            breath=(0, 0.5, 1, 1, 0.5, 0, 0, 0)[i],
            squash=0.2,
            crest_lift=-0.8,
            mark_glyph='d',
            band_glow=0.3 if i in (3, 4) else 0.0,
        )

    def extras(canvas, i):
        for slot in range(2):
            phase = (i + 4 * slot) % 8
            if phase < 6:
                bitmap = symbols.ZEE if slot == 0 else symbols.ZEE_SMALL
                canvas.bitmap(bitmap, 22 + slot * 2 + (phase % 2), 10 - phase)

    return _frames(8, pose, extras)


def thinking() -> list[list[str]]:
    chase = (0, 2, 3, 5, 6, 8, 9, 11)

    def pose(i):
        return Pose(
            eye_style='spin',
            eye_phase=i,
            chase=chase[i],
            head_dx=0,
            brow_dy=0,
            crest_lift=0.6 if i % 4 == 1 else 0.0,
            head_dy=-1 if i % 4 == 2 else 0,
            mark_glyph='c' if i % 2 else 'd',
        )

    def extras(canvas, i):
        for dot in range(3):
            lit = (i // 2 + dot) % 4 != 3
            canvas.bitmap(['C' if lit else 'd'], 22 + dot * 3, 5)

    return _frames(8, pose, extras)


def idea() -> list[list[str]]:
    dy = (0, 0, -2, -3, -1, 0, 0, 0)

    def pose(i):
        return Pose(
            eye_style='wide',
            brow_dy=-1 if i >= 2 else 0,
            body_dy=dy[i],
            leg_tuck=2 if dy[i] < -1 else 0,
            crest_lift=(0, 0, 1.5, 2, 1, 0.5, 0, 0)[i],
            band_glow=1.0 if i >= 2 else 0.0,
            mark_glyph='u' if i >= 2 else 'c',
            shadow=1.0 + 0.08 * dy[i],
        )

    def extras(canvas, i):
        if i >= 1:
            canvas.bitmap(symbols.BULB, 24, 2)
        if i >= 2 and i % 2 == 0:
            canvas.line(23, 1, 22, 0, 'U')
            canvas.line(30, 1, 31 - 1, 0, 'U')
            canvas.set(22, 6, 'U')
            canvas.set(30, 6, 'U')
        if i in (3, 4, 5):
            canvas.set(26, 1, 'U')

    return _frames(8, pose, extras)


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.25, sad()),
        ('emote_angry', 0.15, angry()),
        ('emote_sleepy', 0.3, sleepy()),
        ('emote_thinking', 0.2, thinking()),
        ('emote_idea', 0.18, idea()),
    ]
