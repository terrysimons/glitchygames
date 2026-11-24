"""Joule emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

from owl import (
    ANGER,
    ANGER_SMALL,
    BULB,
    BULB_FLASH,
    TEAR,
    TEAR_SMALL,
    ZEE_BIG,
    ZEE_SMALL,
    Canvas,
    Pose,
    combine,
    owl_rows,
    stamp,
)


def sad_frames() -> list[list[str]]:
    breath = (0.0, 0.3, 0.6, 0.9, 0.6, 0.3, 0.0, 0.0)
    frames = []
    for index in range(8):
        tears = []
        if index >= 1:
            fall = index - 1
            tears.append(
                stamp(TEAR if fall % 2 == 0 else TEAR_SMALL, 20, 11 + fall * 2 if fall < 5 else 40)
            )
        pose = Pose(
            body_dy=1,
            head_dy=1 + (index in (3, 4)),
            breath=breath[index],
            head_turn=(-5.0, -4.0, -3.0, -3.0, -3.0, -4.0, -5.0, -5.0)[index],
            eye_left='sad',
            eye_right='sad',
            eye_look_elevation=-4.0,
            shard_lift=-2.0,
            shard_sway=-1.0,
            gem_glow=0.0,
            tail_lift=-18.0,
            tail_fan=0.9,
            tail_sway=-0.6,
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*tears)))
    return frames


def angry_frames() -> list[list[str]]:
    shake = (0, 1, -1, 1, 0, -1, 1, -1)
    frames = []
    for index in range(8):
        marks = [
            stamp(
                ANGER if index % 2 == 0 else ANGER_SMALL,
                25 if index % 2 == 0 else 26,
                2 if index % 2 == 0 else 3,
            )
        ]
        pose = Pose(
            body_dx=shake[index],
            breath=1.0 if index % 2 == 0 else 0.4,
            head_dy=0 if index % 2 else 1,
            eye_left='angry',
            eye_right='angry',
            beak_open=1 if index % 4 in (1, 2) else 0,
            shard_lift=2.0,
            shard_sway=0.0,
            shard_glow=(0.0, 0.0, 0.0),
            gem_glow=0.0,
            tail_lift=12.0,
            tail_fan=1.2,
            tail_sway=shake[index] * 1.0,
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*marks)))
    return frames


def sleepy_frames() -> list[list[str]]:
    lid = (0.5, 0.7, 1.0, 1.0, 1.0, 0.8, 0.55, 0.5)
    nod = (0, 0, 1, 1, 2, 1, 0, 0)
    breath = (0.0, 0.4, 0.8, 1.0, 0.8, 0.4, 0.1, 0.0)
    frames = []
    for index in range(8):
        zees = []
        zees.append(stamp(ZEE_SMALL, 24, 11 - index) if index < 6 else stamp(ZEE_SMALL, 24, 4))
        if index >= 2:
            zees.append(stamp(ZEE_BIG, 25, 2 + (index % 2) if index < 7 else 1))
        pose = Pose(
            body_dy=1 if nod[index] > 0 else 0,
            head_dy=nod[index],
            head_turn=(0.0, 0.0, 3.0, 5.0, 6.0, 3.0, 0.0, 0.0)[index],
            breath=breath[index],
            eye_lid=lid[index],
            shard_lift=-1.0 - (nod[index] > 0),
            shard_sway=-0.5 * nod[index],
            gem_glow=breath[index] * 0.5,
            tail_lift=-10.0,
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*zees)))
    return frames


def thinking_frames() -> list[list[str]]:
    scan = tuple(index / 7.0 * 1.25 - 0.1 for index in range(8))
    frames = []
    for index in range(8):
        lit = (1, 2, 3, 3, 2, 1, 0, 0)[index]

        def dots(canvas: Canvas, *, lit: int = lit) -> None:
            for position in range(3):
                glyph = 'C' if position < lit else 'd'
                for dy in (0, 1):
                    for dx in (0, 1):
                        canvas.set(23 + position * 3 + dx, 2 + dy, glyph)

        glow = [0.0, 0.0, 0.0]
        glow[index % 3] = 0.9
        pose = Pose(
            head_turn=(-10.0, -10.0, -8.0, -4.0, 0.0, 4.0, 8.0, 6.0)[index],
            eye_look_azimuth=(-6.0, -6.0, -4.0, 0.0, 4.0, 6.0, 6.0, 0.0)[index],
            eye_look_elevation=7.0,
            scan=scan[index],
            shard_glow=(glow[0], glow[1], glow[2]),
            shard_sway=0.0,
            gem_glow=(0.0, 0.5, 1.0, 1.0, 0.5, 0.0, 0.0, 0.0)[index],
            breath=0.2,
        )
        frames.append(owl_rows('s', pose, after_outline=dots))
    return frames


def idea_frames() -> list[list[str]]:
    frames = []
    for index in range(8):
        props = []
        if index == 1:
            props.append(stamp(['m'], 26, 6))
        if index >= 2:
            bulb = BULB_FLASH if index == 3 else BULB
            props.append(stamp(bulb, 22, 2))
            rays_a = index % 2 == 0
            ray = stamp(['L'], 0, 0)
            _ = ray
            if index >= 3:
                if rays_a:
                    props.append(stamp(['L.L'], 24, 11))
                    props.append(stamp(['L'], 21, 4))
                    props.append(stamp(['L'], 29, 4))
                else:
                    props.append(stamp(['L'], 21, 6))
                    props.append(stamp(['L'], 29, 6))
                    props.append(stamp(['L'], 25, 11))
        pose = Pose(
            body_dy=-1 if index in (2, 3) else 0,
            head_dy=-1 if index in (2, 3) else 0,
            head_turn=(0.0, 0.0, 6.0, 6.0, 4.0, 2.0, 0.0, 0.0)[index],
            eye_left='wide' if index in (1, 2, 3) else 'open',
            eye_right='wide' if index in (1, 2, 3) else 'open',
            eye_look_azimuth=8.0 if index in (2, 3, 4) else 0.0,
            eye_look_elevation=6.0 if index in (2, 3, 4, 5) else 0.0,
            beak_open=1 if index in (3, 4) else 0,
            shard_lift=1.0 if index >= 3 else 0.0,
            shard_glow=(0.9, 0.9, 0.9) if index >= 3 else (0.0, 0.0, 0.0),
            gem_glow=1.0 if index >= 3 else 0.2,
            glint=index if index in (3, 5) else -1,
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*props)))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, sad_frames()),
        ('emote_angry', 0.1, angry_frames()),
        ('emote_sleepy', 0.25, sleepy_frames()),
        ('emote_thinking', 0.16, thinking_frames()),
        ('emote_idea', 0.18, idea_frames()),
    ]
