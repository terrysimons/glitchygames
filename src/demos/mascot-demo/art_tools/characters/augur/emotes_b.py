"""Emotes, part two: sad, angry, sleepy, thinking, idea (facing the viewer, 8 frames each)."""

import owl
import props

FRAMES = 8


def pose(**changes) -> owl.Pose:
    base = {'theta': 0, 'wing_spread': 16.0}
    base.update(changes)
    return owl.Pose(**base)


def sad(index: int) -> owl.Pose:
    drop = (0, 0, 1, 1, 1, 1, 0, 0)[index]
    fall = index % 4
    tears = ((props.TEAR, 10, 15 + fall * 2), (props.TEAR, 22, 16 + ((index + 2) % 4) * 2))
    return pose(
        head_dy=1 + drop * 0, squash=-0.4, lid=0.4, brow='sad', symbol_left='dot', symbol_right='dot',
        wing_left=-88, wing_right=-88, crest_angle=-14 if index % 2 else -18, crest_length=4.5, crest_spread=26.0,
        tail_swing=(-6, -4, 0, 4, 6, 4, 0, -4)[index], extras=tears, lift=0.0 if index < 4 else 0.0,
    )  # fmt: skip


def angry(index: int) -> owl.Pose:
    shake = (-1, 1, -1, 1, 0, 0, -1, 1)[index]
    pulse = index % 2
    veins = (
        ((props.ANGER_VEIN, 24, 3 + pulse), (props.STEAM, 5, 3 - pulse))
        if pulse
        else ((props.ANGER_VEIN, 24, 4),)
    )
    return pose(
        body_dx=shake, brow='angry', symbol_left='cross', symbol_right='cross', symbol_color='u',
        wing_left=-52 - pulse * 8, wing_right=-52 - pulse * 8, wing_cards=3, crest_length=6.0, crest_spread=42.0,
        beak_open=pulse, squash=0.5 * pulse, tail_swing=shake * 10, extras=veins,
        foot_left_lift=(0, 1, 0, 0, 0, 0, 0, 1)[index],
    )  # fmt: skip


def sleepy(index: int) -> owl.Pose:
    nod = (0, 0, 1, 1, 2, 1, 0, 0)[index]
    lid = (0.6, 0.8, 1.0, 1.0, 1.0, 1.0, 0.8, 0.6)[index]
    zeds = {
        0: (),
        1: ((props.Z_SMALL, 23, 7),),
        2: ((props.Z_SMALL, 23, 6),),
        3: ((props.Z_SMALL, 24, 5), (props.Z_LARGE, 22, 8)),
        4: ((props.Z_SMALL, 24, 4), (props.Z_LARGE, 23, 6)),
        5: ((props.Z_LARGE, 24, 4),),
        6: ((props.Z_LARGE, 25, 3),),
        7: (),
    }[index]
    return pose(
        head_dy=nod, squash=(0.0, 0.3, 0.5, 0.6, 0.5, 0.3, 0.0, 0.0)[index], lid=lid, symbol_left='dot', symbol_right='dot',
        wing_left=-86, wing_right=-86, crest_angle=-8 * nod, crest_length=5.0, extras=zeds,
        tail_swing=(0, 2, 3, 3, 3, 2, 0, 0)[index],
    )  # fmt: skip


def thinking(index: int) -> owl.Pose:
    spiral = ('spiral_a', 'spiral_b', 'spiral_c', 'spiral_d')[index % 4]
    lit = index % 4
    dots = tuple(
        (props.DOT_LIT if slot <= lit - 1 else props.DOT_DIM, 21 + slot * 3, 3) for slot in range(3)
    )
    return pose(
        head_dx=(-1, -1, 0, 1, 1, 1, 0, -1)[index], symbol_left=spiral, symbol_right=spiral,
        wing_left=-80, wing_right=-80 if index % 8 < 4 else -70, crest_angle=(-6, 0, 6, 0, -6, 0, 6, 0)[index],
        tail_swing=(-4, 0, 4, 0, -4, 0, 4, 0)[index], extras=dots, lid=0.0,
    )  # fmt: skip


def idea(index: int) -> owl.Pose:
    hop = (0, 0, -1, -1, -1, 0, 0, 0)[index]
    rays = ()
    bulb = ()
    if index >= 1:
        bulb = ((props.BULB, 22, 2 + (1 if index == 1 else 0)),)
    if index in (3, 4, 5):
        rays = (
            (props.RAY_SHORT, 21, 1),
            (props.RAY_SHORT, 29, 2),
            (props.RAY_SHORT, 20, 5),
            (props.RAY_SHORT, 29, 7),
        )
    return pose(
        lift=hop, symbol_left='bang' if index < 3 else 'star', symbol_right='bang' if index < 3 else 'star',
        wing_left=(-80, -80, -30, -5, -30, -60, -80, -80)[index], wing_right=(-80, -80, -30, -5, -30, -60, -80, -80)[index],
        wing_mode='alternate' if index in (2, 3, 4) else 'red', cheeks=index >= 3, beak_open=1 if index == 3 else 0,
        crest_angle=0, extras=bulb + rays,
    )  # fmt: skip


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, [owl.render(sad(index)) for index in range(FRAMES)]),
        ('emote_angry', 0.1, [owl.render(angry(index)) for index in range(FRAMES)]),
        ('emote_sleepy', 0.25, [owl.render(sleepy(index)) for index in range(FRAMES)]),
        ('emote_thinking', 0.16, [owl.render(thinking(index)) for index in range(FRAMES)]),
        ('emote_idea', 0.18, [owl.render(idea(index)) for index in range(FRAMES)]),
    ]
