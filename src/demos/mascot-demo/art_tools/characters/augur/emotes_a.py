"""Emotes, part one: happy, laugh, love, surprised, confused (facing the viewer, 8 frames each)."""

import owl
import props

FRAMES = 8
BOUNCE = (0, -1, -1, -1, 0, -1, -1, -1)


def pose(**changes) -> owl.Pose:
    base = {'theta': 0, 'wing_spread': 16.0}
    base.update(changes)
    return owl.Pose(**base)


def happy(index: int) -> owl.Pose:
    flap = (-80, -60, -38, -50, -80, -60, -38, -50)[index]
    sparkles = (
        ((props.SPARKLE, 25, 4),),
        ((props.SPARKLE, 25, 3), (props.SPARKLE_DOT, 4, 7)),
        ((props.SPARKLE_DOT, 26, 6), (props.SPARKLE, 3, 5)),
        ((props.SPARKLE, 3, 4),),
    )[index % 4]
    return pose(
        lift=BOUNCE[index], wing_left=flap, wing_right=flap, cheeks=True, crest_angle=(-5, 0, 5, 0, -5, 0, 5, 0)[index],
        eye_style='arc' if index % 4 in (1, 2) else 'open', symbol_left='star', symbol_right='star',
        foot_left_lift=(0, 1, 0, 0, 0, 1, 0, 0)[index], extras=sparkles, beak_open=1 if index in (2, 6) else 0,
    )  # fmt: skip


def laugh(index: int) -> owl.Pose:
    shake = (-1, 1, -1, 1, -1, 1, -1, 1)[index]
    flap = (-70, -45, -70, -45, -70, -45, -70, -45)[index]
    tears = ()
    if index % 2 == 0:
        tears = ((props.TEAR, 10, 15), (props.TEAR, 22, 15))
    else:
        tears = ((props.TEAR, 9, 17), (props.TEAR, 23, 17))
    return pose(
        body_dx=shake * 0.0, head_dx=shake, lift=(0, -1, 0, -1, 0, -1, 0, -1)[index], wing_left=flap, wing_right=flap,
        eye_style='arc', beak_open=1, cheeks=True, crest_angle=shake * 6, extras=tears, symbol_left='none',
        squash=(0.0, 0.5, 0.0, 0.5, 0.0, 0.5, 0.0, 0.5)[index],
    )  # fmt: skip


def love(index: int) -> owl.Pose:
    rise = index
    hearts = (
        (props.HEART_SMALL, 24 - (index % 4), 8 - (index % 4) * 2 + 4),
        (props.HEART, 3 + (index % 3), 6 - index % 4),
    )
    if index % 2:
        hearts = ((props.HEART, 24, 5 - (index % 4) // 2), (props.HEART_SMALL, 5, 7 - index % 3))
    del rise
    return pose(
        lift=(0, -1, 0, -1, 0, -1, 0, -1)[index], head_dx=(-1, 0, 1, 0, -1, 0, 1, 0)[index],
        symbol_left='heart', symbol_right='heart', symbol_color='L', cheeks=True,
        wing_left=(-60, -45, -60, -75, -60, -45, -60, -75)[index], wing_right=(-60, -75, -60, -45, -60, -75, -60, -45)[index],
        extras=hearts, tail_swing=(-8, 0, 8, 0, -8, 0, 8, 0)[index],
    )  # fmt: skip


def surprised(index: int) -> owl.Pose:
    pop = (0, -2, -2, -2, -1, -1, -1, 0)[index]
    spread = (-70, 25, 40, 35, 30, 30, 20, 10)[index]
    marks = ((props.EXCLAMATION, 25, 3), (props.EXCLAMATION, 5, 4)) if index >= 1 else ()
    return pose(
        lift=pop, wing_left=spread, wing_right=spread, wing_mode='alternate', wing_cards=3, wing_spread=20.0,
        wing_length=7.5, wing_shoulder=5.0, symbol_left='dot', symbol_right='dot', beak_open=1 if index >= 1 else 0,
        crest_length=4.4 if index >= 1 else 5.2, crest_spread=44.0, feet_tucked=False, extras=marks,
        foot_left_lift=1 if index in (1, 2) else 0, foot_right_lift=1 if index in (1, 2) else 0,
    )  # fmt: skip


def confused(index: int) -> owl.Pose:
    tilt = (-1, -1, 0, 1, 1, 0, -1, 0)[index]
    spiral = ('spiral_a', 'spiral_b', 'spiral_c', 'spiral_d')
    marks = ((props.QUESTION, 24, 3 + (index % 3)),) if index % 4 < 3 else ((props.QUESTION, 4, 4),)
    return pose(
        head_dx=tilt, head_dy=0, crest_angle=tilt * 14,
        symbol_left=spiral[index % 4], symbol_right='question' if index % 2 else 'dot', brow='raised' if index in (2, 3, 4) else '',
        wing_left=(-80, -70, -55, -50, -60, -75, -80, -80)[index], wing_right=-80, tail_swing=tilt * 10,
        lid=0.0, extras=marks,
    )  # fmt: skip


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.15, [owl.render(happy(index)) for index in range(FRAMES)]),
        ('emote_laugh', 0.1, [owl.render(laugh(index)) for index in range(FRAMES)]),
        ('emote_love', 0.18, [owl.render(love(index)) for index in range(FRAMES)]),
        ('emote_surprised', 0.12, [owl.render(surprised(index)) for index in range(FRAMES)]),
        ('emote_confused', 0.2, [owl.render(confused(index)) for index in range(FRAMES)]),
    ]
