"""Kelvin emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping).

Kelvin is cool and unflappable, so feeling shows as frost: bloom sparkles when happy, melting
drips and a growing puddle when in love, crown shards that bristle when startled.
"""

from owl import Pose, owl_rows


def render(poses: list[Pose]) -> list[list[str]]:
    return [owl_rows('s', pose) for pose in poses]


def emote_happy() -> list[list[str]]:
    # Glad little hops with ^ ^ eyes; frost blooms twinkle around the head.
    dy = (0, -1, -2, -2, -2, -1, 0, 0)
    squash = (0.7, 0.0, 0.0, 0.0, 0.0, 0.0, 0.7, 0.3)
    blooms = (
        (('spark5', 3, 4), ('spark1', 27, 8)),
        (('spark3', 4, 6), ('spark5', 25, 3)),
        (('spark1', 5, 3), ('spark3', 26, 6), ('spark1', 4, 10)),
        (('spark5', 4, 2), ('spark1', 28, 4), ('spark3', 24, 10)),
        (('spark3', 2, 7), ('spark5', 26, 2)),
        (('spark1', 3, 5), ('spark3', 27, 5), ('spark1', 24, 2)),
        (('spark5', 3, 3), ('spark1', 27, 9)),
        (('spark3', 4, 8), ('spark1', 26, 3)),
    )
    return render([
        Pose(
            body_dy=dy[i],
            squash=squash[i],
            eye_left='happy',
            eye_right='happy',
            feet=dy[i] > -2,
            left_foot_lift=-dy[i] // 2,
            right_foot_lift=-dy[i] // 2,
            wing_raise=(0.0, 1.0, 2.0, 2.0, 2.0, 1.0, 0.0, 0.0)[i],
            crystal=1.0 if dy[i] < -1 else 0.0,
            shadow=1.0 + dy[i] * 0.12,
            stamps=blooms[i],
        )
        for i in range(8)
    ])


def emote_laugh() -> list[list[str]]:
    # Shaking with laughter: happy eyes, beak wide, tears, puffs of fog.
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    bob = (0, -1, 0, -1, 0, -1, 0, -1)
    tears = (
        (('drop', 9, 15), ('drop', 22, 15)),
        (('drop', 8, 17), ('drop', 23, 17)),
        (('drop', 7, 19), ('drop', 24, 19)),
        (('drop', 9, 15), ('drop', 22, 16)),
        (('drop', 8, 18), ('drop', 23, 17)),
        (('drop', 7, 20), ('drop', 24, 20)),
        (('drop', 9, 15), ('drop', 22, 15)),
        (('drop', 8, 17), ('drop', 23, 18)),
    )
    return render([
        Pose(
            body_dx=shake[i],
            body_dy=bob[i],
            head_dy=-1 if i % 2 else 0,
            eye_left='happy',
            eye_right='happy',
            beak_open=1 + (i % 2),
            fog_age=i % 4,
            fog_scale=0.7,
            wing_raise=1.5 if i % 2 else 0.0,
            squash=0.3 * (i % 2),
            crystal=float(i % 2),
            stamps=tears[i] + ((('spark1', 4, 5),) if i % 3 == 0 else ()),
        )
        for i in range(8)
    ])


def emote_love() -> list[list[str]]:
    # Heart eyes, hearts drifting up, and a little melt: drips fall from a crown shard and a
    # puddle slowly forms at its feet.
    sway = (0, 0, 1, 1, 0, 0, -1, -1)
    hearts = (
        (('heart_small', 24, 10), ('heart_small', 4, 14)),
        (('heart_small', 25, 7), ('heart_small', 4, 11)),
        (('heart', 25, 3), ('heart_small', 3, 8)),
        (('heart', 24, 0), ('heart_small', 4, 4)),
        (('heart_small', 25, 11), ('heart_small', 3, 13)),
        (('heart_small', 24, 8), ('heart_small', 4, 10)),
        (('heart', 25, 4), ('heart_small', 3, 6)),
        (('heart_small', 24, 2), ('heart_small', 4, 8)),
    )
    drips = (
        (('drop', 16, 3),),
        (('drop', 16, 5),),
        (('drop', 16, 8),),
        (),
        (('drop', 16, 4),),
        (('drop', 16, 7),),
        (('drop', 16, 10),),
        (),
    )
    puddle = ('puddle', 14, 30)
    return render([
        Pose(
            body_dx=sway[i],
            head_dx=sway[i] * 0.5,
            head_dy=1 if i % 4 < 2 else 0,
            eye_left='love',
            eye_right='love',
            breath=(0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5)[i],
            wing_raise=1.0,
            crystal=-1.0 if i % 4 >= 2 else 0.0,
            stamps=hearts[i] + drips[i] + ((puddle,) if i in (3, 4, 5, 6, 7) else ()),
        )
        for i in range(8)
    ])


def emote_surprised() -> list[list[str]]:
    # A start: jump, wide eyes, beak open, crown shards bristle, a cyan exclamation mark.
    dy = (0, -1, -1, -1, -1, 0, 0, 0)
    return render([
        Pose(
            body_dy=dy[i],
            head_dy=0,
            eye_left='wide' if i else 'open',
            eye_right='wide' if i else 'open',
            beak_open=1 if 1 <= i <= 5 else 0,
            feet=dy[i] > -2,
            left_foot_lift=-dy[i] // 2,
            right_foot_lift=-dy[i] // 2,
            wing_raise=(0.0, 2.0, 3.0, 3.0, 2.0, 1.0, 0.0, 0.0)[i],
            crystal=(0.0, 1.0, 2.0, 2.0, 1.0, 1.0, 0.0, 0.0)[i],
            bristle=(0.0, 1.0, 2.0, 2.0, 1.5, 1.0, 0.0, 0.0)[i],
            squash=-0.4 if 1 <= i <= 4 else 0.0,
            shadow=1.0 + dy[i] * 0.12,
            stamps=(('exclaim', 24, 1 + (i % 2)),) if 1 <= i <= 6 else (),
        )
        for i in range(8)
    ])


def emote_confused() -> list[list[str]]:
    # Head tilts side to side, eyes disagree, a bent shard, a question mark that wobbles.
    tilt = (0, 0, 1, 1, 0, 0, -1, -1)
    looks = (-1, -1, 0, 1, 1, 1, 0, -1)
    return render([
        Pose(
            head_dx=tilt[i],
            body_dx=0,
            head_dy=0,
            eye_left='open',
            eye_right='half' if i % 4 in (2, 3) else 'wide' if i % 4 == 0 else 'open',
            eye_look_x=looks[i],
            brow='raised',
            beak_open=0,
            breath=(0.0, 0.3, 0.6, 0.9, 0.6, 0.3, 0.1, 0.0)[i],
            bristle=tilt[i] * 1.5,
            crystal=0.0,
            wing_raise=0.0 if i % 2 else 1.0,
            stamps=(('question', 23 + (i % 2), 1 + (1 if i in (2, 3, 6, 7) else 0)),)
            + ((('spark1', 4, 6),) if i % 3 == 0 else ()),
        )
        for i in range(8)
    ])


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_happy', 0.12, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.16, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.16, emote_confused()),
    ]
