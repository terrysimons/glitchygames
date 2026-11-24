"""Diode emotes, part A: happy, laugh, love, surprised, confused. All face the viewer (south)."""

import symbols
from parts import Pose, render


def _frames(count: int, pose_for, extras_for=None) -> list[list[str]]:
    result = []
    for index in range(count):
        extras = None
        if extras_for is not None:

            def extras(canvas, index=index):
                extras_for(canvas, index)

        result.append(render('s', pose_for(index), extras))
    return result


def happy() -> list[list[str]]:
    dy = (0, -1, -2, -1, 0, 0)

    def pose(i):
        return Pose(
            eye_style='happy',
            body_dy=dy[i],
            crest_lift=(0, 0.5, 1, 0.5, 0, 0)[i],
            band_glow=0.6 if i in (2, 3) else 0.0,
            leg_tuck=1 if dy[i] < -1 else 0,
            shadow=1.0 - 0.15 * (-dy[i]),
            tail_sway=0,
        )

    def extras(canvas, i):
        canvas.bitmap(symbols.SPARK_SMALL, 5, 4 if i % 2 else 5)
        if i in (1, 2, 3, 4):
            canvas.bitmap(symbols.SPARK_SMALL, 24, 6 - (i % 2))

    return _frames(6, pose, extras)


def laugh() -> list[list[str]]:
    dy = (0, -1, 0, -1, 0, -1, 0, -1)
    dx = (0, 1, 0, -1, 0, 1, 0, -1)

    def pose(i):
        return Pose(
            eye_style='happy',
            beak_open=1,
            body_dy=dy[i],
            body_dx=dx[i],
            squash=0.3 * (i % 2),
            crest_lift=(0, 1, 0, 1, 0, 1, 0, 1)[i],
            head_dy=(0, -1, 0, -1, 0, -1, 0, -1)[i],
            band_glow=0.6 if i % 2 else 0.0,
        )

    def extras(canvas, i):
        offset = i % 4
        canvas.bitmap(['g', 'G'], 10 - (i % 2), 11 + offset % 3)
        canvas.bitmap(['g', 'G'], 22 + (i % 2), 11 + (offset + 1) % 3)

    return _frames(8, pose, extras)


def love() -> list[list[str]]:
    sway = (0, 1, 1, 0, -1, -1, 0, 0)

    def pose(i):
        return Pose(
            eye_style='love',
            body_dx=sway[i],
            head_dx=sway[i] * -1 * 0 + (1 if i % 4 == 1 else 0),
            mark_glyph='p',
            band_glow=0.5 if i % 2 else 0.0,
            breath=(0, 0.5, 1, 0.5)[i % 4],
            crest_lift=0.5 if i % 4 == 2 else 0.0,
            brow_dy=0,
        )

    def extras(canvas, i):
        for slot, (x, start) in enumerate(((22, 0), (3, 3), (25, 5))):
            phase = (i + start) % 8
            if phase < 7:
                bitmap = symbols.HEART if slot == 0 else symbols.HEART_SMALL
                canvas.bitmap(bitmap, x, 10 - phase)

    return _frames(8, pose, extras)


def surprised() -> list[list[str]]:
    dy = (0, -3, -4, -2, 0, 0)

    def pose(i):
        return Pose(
            eye_style='wide',
            brow_dy=-1,
            beak_open=1 if i in (1, 2, 3) else 0,
            body_dy=dy[i],
            leg_tuck=2 if dy[i] < -2 else (1 if dy[i] < 0 else 0),
            crest_lift=(0, 1.2, 1.5, 1.0, 0.5, 0)[i],
            shadow=1.0 + 0.1 * dy[i],
            squash=-0.3 if dy[i] < 0 else 0.0,
        )

    def extras(canvas, i):
        if i > 0:
            canvas.bitmap(symbols.BANG, 25, 3 if i % 2 else 4)
            canvas.bitmap(symbols.BANG, 5, 5 if i % 2 else 4)

    return _frames(6, pose, extras)


def confused() -> list[list[str]]:
    tilt = (0, -1, -1, 0, 1, 1, 0, 0)

    def pose(i):
        return Pose(
            eye_style='confused',
            head_dx=tilt[i],
            brow_slant=-1 if i % 4 < 2 else 1,
            crest_lift=(0, 0.6, 1.0, 0.6, 0, -0.6, -1.0, -0.6)[i],
            body_dx=0,
            head_dy=0,
        )

    def extras(canvas, i):
        canvas.bitmap(symbols.QUESTION, 23, 2 + (1 if i % 4 in (1, 2) else 0))
        if i % 4 in (2, 3):
            canvas.bitmap(['c'], 6, 6)
            canvas.bitmap(['c'], 5, 4)

    return _frames(8, pose, extras)


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.15, happy()),
        ('emote_laugh', 0.1, laugh()),
        ('emote_love', 0.18, love()),
        ('emote_surprised', 0.14, surprised()),
        ('emote_confused', 0.2, confused()),
    ]
