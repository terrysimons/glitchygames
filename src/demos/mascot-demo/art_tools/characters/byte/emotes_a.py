"""Byte emotes, part A: happy, laugh, love, surprised, confused (facing the viewer)."""

from parts import Pose, owl_rows


def frames(poses: list[Pose]) -> list[list[str]]:
    return [owl_rows('s', pose) for pose in poses]


def emote_happy() -> list[list[str]]:
    dys = (0, -2, 0, 0, -2, 0, 0, -1)
    sparkles = (
        (),
        (('sparkle', 11, 3),),
        (('sparkle', 11, 2),),
        (('sparkle', 2, 3),),
        (('sparkle', 2, 2),),
        (('sparkle', 11, 4),),
        (),
        (),
    )
    return frames([
        Pose(
            dy=dys[i],
            eyes='squint' if i % 3 else 'open',
            mouth='smile',
            shadow=1 if dys[i] else 2,
            overlays=sparkles[i],
        )
        for i in range(8)
    ])


def emote_laugh() -> list[list[str]]:
    dys = (0, -1, 0, -1, 0, -1, 0, -1)
    dxs = (0, -1, 0, 1, 0, -1, 0, 1)
    return frames([
        Pose(
            dx=dxs[i],
            dy=dys[i],
            eyes='squint',
            mouth='open' if i % 2 == 0 else 'smile',
            shadow=1 if dys[i] else 2,
            overlays=((('tear', 3, 9),) if i in (2, 3) else ())
            + ((('tear', 11, 10),) if i in (5, 6) else ()),
        )
        for i in range(8)
    ])


def emote_love() -> list[list[str]]:
    dxs = (0, 0, 1, 0, 0, -1, 0, 0)
    hearts = (
        (('heart', 6, 3),),
        (('heart', 6, 2), ('heart_small', 11, 4)),
        (('heart', 6, 1), ('heart_small', 11, 3), ('heart_small', 3, 4)),
        (('heart', 7, 1), ('heart_small', 11, 2), ('heart_small', 3, 3)),
        (('heart_small', 11, 2), ('heart_small', 3, 2)),
        (('heart_small', 11, 1), ('heart_small', 2, 1)),
        (),
        (('heart', 6, 4),),
    )
    return frames([
        Pose(dx=dxs[i], eyes='love', mouth='smile', badge='C' if i % 2 else 'c', overlays=hearts[i])
        for i in range(8)
    ])


def emote_surprised() -> list[list[str]]:
    dys = (0, -3, -4, -2, 0, 0, 0, 0)
    return frames([
        Pose(
            dy=dys[i],
            eyes='wide' if i >= 1 else 'open',
            mouth='open' if i >= 1 else 'closed',
            wing_flare=2 if 1 <= i <= 4 else 0,
            shadow=0 if dys[i] < -2 else (1 if dys[i] else 2),
            overlays=(('exclaim', 12, 2),) if i >= 1 else (),
        )
        for i in range(8)
    ])


def emote_confused() -> list[list[str]]:
    dxs = (0, 0, 1, 1, 0, -1, -1, 0)
    marks = (
        (),
        (('question', 11, 1),),
        (('question', 11, 1),),
        (('question', 11, 2),),
        (('question', 11, 1), ('dot', 3, 3)),
        (('question', 11, 1),),
        (('question', 11, 2),),
        (),
    )
    return frames([
        Pose(dx=dxs[i], eyes='confused', overlays=marks[i], tail_dx=dxs[i]) for i in range(8)
    ])


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
