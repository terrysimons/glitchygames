"""Byte emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer)."""

from parts import Pose, owl_rows


def frames(poses: list[Pose]) -> list[list[str]]:
    return [owl_rows('s', pose) for pose in poses]


def emote_sad() -> list[list[str]]:
    dys = (0, 0, 1, 1, 1, 1, 0, 0)
    tears = (
        (),
        (('drop', 5, 10),),
        (('drop', 5, 11),),
        (('drop', 5, 12),),
        (('drop', 9, 10),),
        (('drop', 9, 11),),
        (('drop', 9, 12),),
        (),
    )
    return frames([Pose(dy=dys[i], eyes='sad', overlays=tears[i], shadow=2) for i in range(8)])


def emote_angry() -> list[list[str]]:
    dxs = (0, -1, 1, -1, 1, -1, 1, 0)
    return frames([
        Pose(
            dx=dxs[i],
            eyes='angry',
            mouth='closed',
            badge='c',
            overlays=(('anger', 10, 3),) if i % 2 == 0 else (('anger', 10, 2),),
            wing_flare=1 if i % 2 else 0,
        )
        for i in range(8)
    ])


def emote_sleepy() -> list[list[str]]:
    dys = (0, 0, 1, 1, 1, 0, 0, 0)
    eyes = ('sleepy', 'closed', 'closed', 'closed', 'closed', 'closed', 'sleepy', 'sleepy')
    zees = (
        (),
        (('zee_small', 11, 4),),
        (('zee_small', 11, 3),),
        (('zee_small', 11, 2), ('zee', 11, 4)),
        (('zee', 11, 2),),
        (('zee', 11, 2), ('zee_small', 3, 4)),
        (('zee', 11, 1),),
        (),
    )
    return frames([Pose(dy=dys[i], eyes=eyes[i], badge='d', overlays=zees[i]) for i in range(8)])


def emote_thinking() -> list[list[str]]:
    badges = ('d', 'c', 'C', 'c', 'd', 'c', 'C', 'c')
    orbit = ((11, 7), (12, 5), (11, 3), (9, 2), (6, 2), (4, 3), (3, 5), (4, 7))
    dots = (0, 1, 2, 3, 3, 2, 1, 0)
    return frames([
        Pose(
            eyes='up',
            badge=badges[i],
            dx=0,
            overlays=(('dot', *orbit[i]),)
            + tuple(('dot', 11 + 2 * k - 2, 1) for k in range(dots[i] % 4)),
        )
        for i in range(8)
    ])


def emote_idea() -> list[list[str]]:
    dys = (0, 0, -1, -1, 0, 0, 0, 0)
    bulbs = (
        (),
        (('ray', 8, 3),),
        (('bulb', 7, 1),),
        (('bulb', 7, 1), ('ray', 4, 2), ('ray', 11, 2)),
        (('bulb', 7, 1), ('ray', 4, 2), ('ray', 11, 2), ('ray', 3, 3), ('ray', 12, 3)),
        (('bulb', 7, 1), ('ray', 4, 2), ('ray', 11, 2)),
        (('bulb', 7, 1),),
        (('bulb', 7, 1),),
    )
    return frames([
        Pose(
            dy=dys[i],
            eyes='wide' if i in (2, 3) else 'open',
            mouth='smile' if i >= 2 else 'closed',
            shadow=1 if dys[i] else 2,
            overlays=bulbs[i],
        )
        for i in range(8)
    ])


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', 0.16, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
