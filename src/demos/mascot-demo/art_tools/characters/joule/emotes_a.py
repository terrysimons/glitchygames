"""Joule emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping)."""

from owl import (
    EXCLAIM,
    HEART_BIG,
    HEART_SMALL,
    HEART_TINY,
    QUESTION,
    QUESTION_SMALL,
    SPARKLE_BIG,
    SPARKLE_DOT,
    SPARKLE_SMALL,
    TEAR,
    Pose,
    combine,
    owl_rows,
    stamp,
)


def happy_frames() -> list[list[str]]:
    dy = (0, -1, 0, -1, 0, -1, 0, -1)
    turn = (0.0, 5.0, 0.0, -5.0, 0.0, 5.0, 0.0, -5.0)
    frames = []
    for index in range(8):
        sparkles = []
        if index % 4 in (0, 1):
            sparkles.append(stamp(SPARKLE_BIG if index % 2 == 0 else SPARKLE_SMALL, 2, 3))
        if index % 4 in (2, 3):
            sparkles.append(stamp(SPARKLE_BIG if index % 2 == 0 else SPARKLE_SMALL, 25, 2))
        if index in (1, 5):
            sparkles.append(stamp(SPARKLE_DOT, 27, 11))
        pose = Pose(
            body_dy=dy[index],
            head_turn=turn[index],
            eye_left='happy',
            eye_right='happy',
            beak_open=1 if index % 2 == 1 else 0,
            shard_lift=1.0,
            shard_sway=(0.6, -0.6)[index % 2],
            shard_glow=((0.8, 0.0, 0.0), (0.0, 0.8, 0.0), (0.0, 0.0, 0.8), (0.0, 0.8, 0.0))[
                index % 4
            ],
            glint=index if index % 2 == 0 else -1,
            gem_glow=0.6,
            tail_sway=(1.0, -1.0)[index % 2],
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*sparkles)))
    return frames


def laugh_frames() -> list[list[str]]:
    dx = (0, 1, 0, -1, 0, 1, 0, -1)
    dy = (0, -1, 0, -1, 0, -1, 0, -1)
    frames = []
    for index in range(8):
        tears = []
        if index in (1, 2, 5, 6):
            tears.append(stamp(TEAR, 4 + (index in (2, 6)) * 0, 10 - (index in (2, 6))))
            tears.append(stamp(TEAR, 25, 10 - (index in (2, 6))))
        pose = Pose(
            body_dx=dx[index],
            body_dy=dy[index],
            head_dy=-1 if index % 2 == 1 else 0,
            head_turn=(6.0, -6.0)[index % 2],
            eye_left='happy',
            eye_right='happy',
            beak_open=(1, 2)[index % 2],
            shard_lift=1.0,
            shard_sway=(1.0, -1.0)[index % 2],
            shard_glow=(0.0, 0.9, 0.0) if index % 2 else (0.9, 0.0, 0.9),
            glint=index * 3 if index % 2 == 0 else -1,
            gem_glow=0.8,
            tail_sway=(1.5, -1.5)[index % 2],
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*tears)))
    return frames


def love_frames() -> list[list[str]]:
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    frames = []
    for index in range(8):
        big_y = 14 - round(index * 1.6)  # rises from beside the head to the top of the frame
        small_y = 2 + (index * 3 + 5) % 14
        hearts = [
            stamp(HEART_BIG, 23, big_y),
            stamp(HEART_SMALL, 2, small_y),
            stamp(HEART_TINY, 27, 16 - index * 2) if index > 2 else stamp(HEART_TINY, 27, 40),
        ]
        pose = Pose(
            body_dx=sway[index],
            head_turn=(-6.0, 0.0, 6.0, 0.0)[index % 4],
            head_dy=1 if index % 4 == 2 else 0,
            eye_left='heart',
            eye_right='heart',
            shard_lift=0.0,
            shard_sway=(0.8, -0.8)[index % 2],
            shard_glow=(0.5, 0.5, 0.5) if index % 2 else (0.0, 0.0, 0.0),
            gem_glow=1.0 if index % 2 else 0.2,
            glint=index if index % 3 == 0 else -1,
            tail_sway=(-1.0, 1.0)[index % 2],
        )
        frames.append(owl_rows('s', pose, before_outline=combine(*hearts)))
    return frames


def surprised_frames() -> list[list[str]]:
    dy = (0, -1, -1, 0, 0, 0, 0, 0)
    flare = (False, True, True, True, False, False, False, False)
    frames = []
    for index in range(8):
        shouts = []
        if index >= 1:
            shouts.append(stamp(EXCLAIM, 26, 1 + (index % 2)))
        pose = Pose(
            body_dy=dy[index],
            breath=1.0 if index in (1, 2, 3, 4) else 0.0,
            eye_left='wide',
            eye_right='wide',
            beak_open=(0, 2, 2, 1, 1, 1, 1, 1)[index],
            wings='spread' if flare[index] else 'folded',
            wing_angle=30.0 if index != 3 else 12.0,
            wing_span=8.0,
            wing_chord=4.5,
            shard_lift=-1.0 if index in (1, 2) else 1.0,
            shard_sway=0.0,
            shard_glow=(0.9, 0.9, 0.9) if index in (1, 2) else (0.0, 0.0, 0.0),
            gem_glow=1.0 if index in (1, 2) else 0.2,
            tail_lift=-10.0 if index in (1, 2) else 0.0,
            tail_fan=1.3 if index in (1, 2, 3) else 1.0,
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*shouts)))
    return frames


def confused_frames() -> list[list[str]]:
    turn = (0.0, -8.0, -14.0, -8.0, 0.0, 8.0, 14.0, 8.0)
    dx = (0, 0, -1, 0, 0, 0, 1, 0)
    frames = []
    for index in range(8):
        marks = []
        if index % 4 in (0, 1, 2):
            marks.append(stamp(QUESTION, 24, 1 + (index % 2)))
        if index % 4 in (2, 3, 0):
            marks.append(stamp(QUESTION_SMALL, 3, 5 - (index % 3 == 0)))
        pose = Pose(
            head_dx=dx[index],
            head_turn=turn[index],
            eye_left='wide',
            eye_right='open',
            eye_lid=0.35,
            eye_look_azimuth=turn[index] * -0.4,
            beak_open=1 if index in (2, 6) else 0,
            shard_sway=(0.0, -1.0, -1.5, -1.0, 0.0, 1.0, 1.5, 1.0)[index],
            shard_lift=-1.0 if index in (2, 6) else 0.0,
            shard_glow=(0.0, 0.7, 0.0) if index in (3, 7) else (0.0, 0.0, 0.0),
            gem_glow=0.3,
            tail_sway=dx[index] * 1.5,
        )
        frames.append(owl_rows('s', pose, after_outline=combine(*marks)))
    return frames


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.15, happy_frames()),
        ('emote_laugh', 0.1, laugh_frames()),
        ('emote_love', 0.18, love_frames()),
        ('emote_surprised', 0.12, surprised_frames()),
        ('emote_confused', 0.2, confused_frames()),
    ]
