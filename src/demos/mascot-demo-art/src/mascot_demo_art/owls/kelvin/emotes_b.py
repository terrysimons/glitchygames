"""Kelvin emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer, looping)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.kelvin.owl import Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame

SAD_FRAME_COUNT: Final = 6
FRAME_COUNT: Final = 8
SHORT_FRAME_COUNT: Final = 6

# A hop higher than this lifts the feet off the ground (body offsets are negative going up)
AIRBORNE_OFFSET: Final = -2

# The angry owl's beak opens on this frame of every four, and its steam and anger mark alternate
ANGRY_BEAK_PHASE: Final = 2
ANGRY_BEAK_CYCLE: Final = 4
# The thinking owl's head leans for the first three frames of a cycle of six
THINKING_LEAN_FRAMES: Final = 3
THINKING_CYCLE: Final = 6
# The idea emote's beak opens on this frame, and the bulb appears from the first
IDEA_BEAK_FRAME: Final = 3
IDEA_BULB_FRAME: Final = 1


def render(poses: list[Pose]) -> list[Frame]:
    """Render poses facing the viewer.

    Returns:
        One frame per pose.

    """
    return [owl_rows('s', pose) for pose in poses]


def emote_sad() -> list[Frame]:
    """Slumped, shards drooping; a small snow cloud follows it and tears freeze into icicles.

    Returns:
        The frames.

    """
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
    breath = (0.0, 0.3, 0.6, 0.6, 0.3, 0.0)
    return render([
        Pose(
            head_offset_y=1,
            body_offset_y=0,
            squash=0.7,
            eye_left='open',
            eye_right='open',
            eye_look_y=1,
            brow='sad',
            breath=breath[frame_index],
            crystal=-1.5,
            wing_raise=-1.0,
            stamps=(('cloud', 20, 1),) + flakes[frame_index] + tears[frame_index],
        )
        for frame_index in range(SAD_FRAME_COUNT)
    ])


def angry_stamps(*, frame_index: int) -> tuple[tuple[str, int, int], ...]:
    """Return the anger mark and the steam, which jitter on even frames.

    Returns:
        The stamps.

    """
    if frame_index % 2 == 0:
        return (('anger', 24, 3 + (frame_index % 2)), ('steam', 8, 2 - (frame_index % 3)))
    return (('anger', 24, 4), ('steam', 7, 1))


def emote_angry() -> list[Frame]:
    """Cold fury: scowl, shards bristle, body puffs and trembles, steam and an anger mark.

    Returns:
        The frames.

    """
    shake = (0, 1, 0, -1, 0, 1, 0, -1)
    fog_age = (0, 1, 2, 3, 4, 5, 6, -1)
    return render([
        Pose(
            body_offset_x=shake[frame_index],
            eye_left='open',
            eye_right='open',
            brow='angry',
            beak_open=1 if frame_index % ANGRY_BEAK_CYCLE == ANGRY_BEAK_PHASE else 0,
            squash=-0.6,
            breath=0.5 if frame_index % 2 else 0.2,
            crystal=1.0,
            bristle=2.0,
            wing_raise=2.0,
            fog_age=fog_age[frame_index],
            fog_scale=0.8,
            stamps=angry_stamps(frame_index=frame_index),
        )
        for frame_index in range(FRAME_COUNT)
    ])


def emote_sleepy() -> list[Frame]:
    """Drowsy nods, eyes sinking shut, an ice bubble swelling at the beak, rising Zs.

    Returns:
        The frames.

    """
    nod = (0, 0, 1, 2, 2, 1, 0, 0)
    eyes = ('half', 'half', 'closed', 'closed', 'closed', 'closed', 'half', 'half')
    small_bubble = (('bubble_small', 19, 15),)
    big_bubble = (('bubble', 19, 15),)
    bubbles = ((), (), small_bubble, small_bubble, big_bubble, big_bubble, small_bubble, ())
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
    breath = (0.0, 0.4, 0.8, 1.0, 0.8, 0.4, 0.0, 0.0)
    return render([
        Pose(
            head_offset_y=nod[frame_index],
            squash=0.4 + 0.1 * nod[frame_index],
            eye_left=eyes[frame_index],
            eye_right=eyes[frame_index],
            crystal=-1.0 if nod[frame_index] else 0.0,
            breath=breath[frame_index],
            stamps=zeds[frame_index] + bubbles[frame_index],
        )
        for frame_index in range(FRAME_COUNT)
    ])


def emote_thinking() -> list[Frame]:
    """The AI loading animation: eyes drift up and aside while three cyan dots chase a pulse.

    Returns:
        The frames.

    """
    dots = ((23, 3), (26, 3), (29, 3))
    breath = (0.0, 0.5, 1.0, 0.5, 0.0, 0.0)
    fog_age = (3, 4, 5, 0, 1, 2)
    crystal = (0.0, 0.0, 1.0, 1.0, 0.0, 0.0)
    poses: list[Pose] = []
    for frame_index in range(SHORT_FRAME_COUNT):
        stamps = tuple(
            (
                'dot_big' if (frame_index // 2) % 3 == dot_index else 'dot',
                x,
                y + (0 if (frame_index // 2) % 3 == dot_index else 1),
            )
            for dot_index, (x, y) in enumerate(dots)
        )
        poses.append(
            Pose(
                head_offset_x=1 if frame_index % THINKING_CYCLE < THINKING_LEAN_FRAMES else 0,
                eye_left='open',
                eye_right='open',
                eye_look_x=1,
                eye_look_y=-1 if frame_index % 2 == 0 else 0,
                brow='raised',
                wing_raise=0.0,
                breath=breath[frame_index],
                fog_age=fog_age[frame_index],
                fog_scale=0.8,
                crystal=crystal[frame_index],
                stamps=stamps,
            )
        )
    return render(poses)


def emote_idea() -> list[Frame]:
    """A spark: eyes widen, an ice-glass bulb flares with rays, the owl hops and its shards glow.

    Returns:
        The frames.

    """
    offset_y = (0, 0, -1, -2, -1, 0)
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
    wing_raise = (0.0, 1.0, 2.0, 3.0, 2.0, 0.0)
    crystal = (0.0, 1.0, 2.0, 2.0, 1.0, 0.0)
    return render([
        Pose(
            body_offset_y=offset_y[frame_index],
            eye_left='wide' if frame_index else 'open',
            eye_right='wide' if frame_index else 'open',
            beak_open=1 if frame_index == IDEA_BEAK_FRAME else 0,
            feet=offset_y[frame_index] > AIRBORNE_OFFSET,
            left_foot_lift=-offset_y[frame_index] // 2,
            right_foot_lift=-offset_y[frame_index] // 2,
            wing_raise=wing_raise[frame_index],
            crystal=crystal[frame_index],
            shadow=1.0 + offset_y[frame_index] * 0.12,
            stamps=(('bulb', 25, 3),) + rays[frame_index] if frame_index >= IDEA_BULB_FRAME else (),
        )
        for frame_index in range(SHORT_FRAME_COUNT)
    ])


def animations() -> list[Animation]:
    """Return the five emotes of this module.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.2, emote_sleepy()),
        ('emote_thinking', 0.18, emote_thinking()),
        ('emote_idea', 0.14, emote_idea()),
    ]
