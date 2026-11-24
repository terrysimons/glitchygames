"""Kelvin emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

from owl import Pose, owl_rows


def render(poses: list[Pose]) -> list[list[str]]:
    return [owl_rows('s', pose) for pose in poses]


def emote_sad() -> list[list[str]]:
    # Slumped, shards drooping; a small snow cloud follows it and tears freeze into icicles.
    flakes = (
        (('flake', 22, 5), ('flake', 25, 7)),
        (('flake', 23, 7), ('flake', 20, 6)),
        (('flake', 21, 8), ('flake', 25, 9)),
        (('flake', 24, 10), ('flake', 22, 9)),
        (('flake', 20, 11), ('flake', 23, 11)),
        (('flake', 25, 12), ('flake', 21, 13)),
    )
    tears = (
        (('drop', 9, 15),),
        (('drop', 9, 17),),
        (('drop', 9, 19),),
        (('icicle', 9, 15),),
        (('icicle', 9, 15), ('drop', 22, 16)),
        (('icicle_long', 9, 15), ('drop', 22, 18)),
    )
    return render([
        Pose(
            head_dy=1,
            body_dy=0,
            squash=0.7,
            eye_left='open',
            eye_right='open',
            eye_look_y=1,
            brow='sad',
            breath=(0.0, 0.3, 0.6, 0.6, 0.3, 0.0)[i],
            crystal=-1.5,
            wing_raise=-1.0,
            stamps=(('cloud', 20, 1),) + flakes[i] + tears[i],
        )
        for i in range(6)
    ])


def emote_angry() -> list[list[str]]:
    # Cold fury: scowl, shards bristle, body puffs and trembles, steam and an anger mark.
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    return render([
        Pose(
            body_dx=shake[i],
            eye_left='open',
            eye_right='open',
            brow='angry',
            beak_open=1 if i % 4 == 2 else 0,
            squash=-0.6,
            breath=0.5 if i % 2 else 0.2,
            crystal=1.0,
            bristle=2.0,
            wing_raise=2.0,
            fog_age=(0, 1, 2, 3, 4, 5, 6, -1)[i],
            fog_scale=0.8,
            stamps=(('anger', 24, 3 + (i % 2)), ('steam', 8, 2 - (i % 3)))
            if i % 2 == 0
            else (('anger', 24, 4), ('steam', 7, 1)),
        )
        for i in range(8)
    ])


def emote_sleepy() -> list[list[str]]:
    # Drowsy nods, eyes sinking shut, an ice bubble swelling at the beak, rising Zs.
    nod = (0, 0, 1, 2, 2, 1, 0, 0)
    eyes = ('half', 'half', 'closed', 'closed', 'closed', 'closed', 'half', 'half')
    bubbles = (None, None, 'bubble_small', 'bubble_small', 'bubble', 'bubble', 'bubble_small', None)
    zeds = (
        (),
        (('z_small', 22, 6),),
        (('z_small', 22, 5),),
        (('z_small', 22, 4), ('z_big', 25, 1)),
        (('z_big', 24, 2),),
        (('z_big', 25, 1),),
        (),
        (),
    )
    return render([
        Pose(
            head_dy=nod[i],
            squash=0.4 + 0.1 * nod[i],
            eye_left=eyes[i],
            eye_right=eyes[i],
            crystal=-1.0 if nod[i] else 0.0,
            breath=(0.0, 0.4, 0.8, 1.0, 0.8, 0.4, 0.0, 0.0)[i],
            stamps=zeds[i] + (((bubbles[i], 19, 15),) if bubbles[i] else ()),
        )
        for i in range(8)
    ])


def emote_thinking() -> list[list[str]]:
    # The AI loading animation: eyes drift up and aside while three cyan dots chase a pulse.
    dots = ((23, 3), (26, 3), (29, 3))
    sequences = []
    for i in range(6):
        stamps = tuple(
            ('dot_big' if (i // 2) % 3 == k else 'dot', x, y + (0 if (i // 2) % 3 == k else 1))
            for k, (x, y) in enumerate(dots)
        )
        sequences.append(
            Pose(
                head_dx=1 if i % 6 < 3 else 0,
                eye_left='open',
                eye_right='open',
                eye_look_x=1,
                eye_look_y=-1 if i % 2 == 0 else 0,
                brow='raised',
                wing_raise=0.0,
                breath=(0.0, 0.5, 1.0, 0.5, 0.0, 0.0)[i],
                fog_age=(3, 4, 5, 0, 1, 2)[i],
                fog_scale=0.8,
                crystal=(0.0, 0.0, 1.0, 1.0, 0.0, 0.0)[i],
                stamps=stamps,
            )
        )
    return render(sequences)


def emote_idea() -> list[list[str]]:
    # A spark: eyes widen, an ice-glass bulb flares with rays, the owl hops and its shards glow.
    dy = (0, 0, -1, -2, -1, 0)
    rays = (
        (),
        (('spark1', 27, 1),),
        (('ray_up', 27, 0), ('ray_side', 23, 5), ('ray_side', 30, 5)),
        (
            ('ray_up', 27, 0),
            ('ray_side', 23, 5),
            ('ray_side', 30, 5),
            ('spark1', 24, 1),
            ('spark1', 30, 1),
        ),
        (('ray_side', 23, 5), ('ray_side', 30, 5), ('spark1', 25, 1)),
        (('spark1', 30, 2),),
    )
    return render([
        Pose(
            body_dy=dy[i],
            eye_left='wide' if i else 'open',
            eye_right='wide' if i else 'open',
            beak_open=1 if i == 3 else 0,
            feet=dy[i] > -2,
            left_foot_lift=-dy[i] // 2,
            right_foot_lift=-dy[i] // 2,
            wing_raise=(0.0, 1.0, 2.0, 3.0, 2.0, 0.0)[i],
            crystal=(0.0, 1.0, 2.0, 2.0, 1.0, 0.0)[i],
            shadow=1.0 + dy[i] * 0.12,
            stamps=(('bulb', 25, 3),) + rays[i] if i >= 1 else (),
        )
        for i in range(6)
    ])


def animations() -> list[tuple[str, float, list[list[str]]]]:
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.2, emote_sleepy()),
        ('emote_thinking', 0.18, emote_thinking()),
        ('emote_idea', 0.14, emote_idea()),
    ]
