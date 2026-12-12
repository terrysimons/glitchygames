"""Kelvin emotes, part A: happy, laugh, love, surprised, confused (facing the viewer, looping).

Kelvin is cool and unflappable, so feeling shows as frost: bloom sparkles when happy, melting
drips and a growing puddle when in love, crown shards that bristle when startled.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.kelvin.owl import Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.kelvin.owl import EyeStyle

FRAME_COUNT: Final = 8

# A hop higher than this lifts the feet off the ground (body offsets are negative going up)
AIRBORNE_OFFSET: Final = -2
# A hop at least this high (so the offset is at most this) raises the crown shards
HIGH_HOP_OFFSET: Final = -1

# Frames where the love emote's puddle has formed
PUDDLE_FRAMES: Final = frozenset({3, 4, 5, 6, 7})
# Frames of the surprise emote that are startled (eyes wide and beak open, shards bristled)
STARTLED_FRAMES: Final = range(1, 6)
SQUASHED_FRAMES: Final = range(1, 5)
EXCLAIM_FRAMES: Final = range(1, 7)
# Frames of the confused emote with the second eye half shut or wide, and a raised question mark
HALF_SHUT_PHASES: Final = frozenset({2, 3})
QUESTION_RAISED_FRAMES: Final = frozenset({2, 3, 6, 7})
# Laugh and confused cycle through these many phases
LAUGH_FOG_CYCLE: Final = 4
CONFUSED_EYE_CYCLE: Final = 4
SPARKLE_CYCLE: Final = 3
# The love emote's head and shards change over a cycle of four frames, at its halfway point
LOVE_CYCLE: Final = 4
LOVE_HALF_CYCLE: Final = 2


def render(poses: list[Pose]) -> list[Frame]:
    """Render poses facing the viewer.

    Returns:
        One frame per pose.

    """
    return [owl_rows('s', pose) for pose in poses]


def emote_happy() -> list[Frame]:
    """Glad little hops with ^ ^ eyes; frost blooms twinkle around the head.

    Returns:
        The frames.

    """
    offset_y = (0, -1, -2, -2, -2, -1, 0, 0)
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
    wing_raise = (0.0, 1.0, 2.0, 2.0, 2.0, 1.0, 0.0, 0.0)
    return render([
        Pose(
            body_offset_y=offset_y[frame_index],
            squash=squash[frame_index],
            eye_left='happy',
            eye_right='happy',
            feet=offset_y[frame_index] > AIRBORNE_OFFSET,
            left_foot_lift=-offset_y[frame_index] // 2,
            right_foot_lift=-offset_y[frame_index] // 2,
            wing_raise=wing_raise[frame_index],
            crystal=1.0 if offset_y[frame_index] < HIGH_HOP_OFFSET else 0.0,
            shadow=1.0 + offset_y[frame_index] * 0.12,
            stamps=blooms[frame_index],
        )
        for frame_index in range(FRAME_COUNT)
    ])


def emote_laugh() -> list[Frame]:
    """Shaking with laughter: happy eyes, beak wide, tears, puffs of fog.

    Returns:
        The frames.

    """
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
            body_offset_x=shake[frame_index],
            body_offset_y=bob[frame_index],
            head_offset_y=-1 if frame_index % 2 else 0,
            eye_left='happy',
            eye_right='happy',
            beak_open=1 + (frame_index % 2),
            fog_age=frame_index % LAUGH_FOG_CYCLE,
            fog_scale=0.7,
            wing_raise=1.5 if frame_index % 2 else 0.0,
            squash=0.3 * (frame_index % 2),
            crystal=float(frame_index % 2),
            stamps=tears[frame_index]
            + ((('spark1', 4, 5),) if frame_index % SPARKLE_CYCLE == 0 else ()),
        )
        for frame_index in range(FRAME_COUNT)
    ])


def emote_love() -> list[Frame]:
    """Heart eyes, hearts drifting up, and a little melt.

    Drips fall from a crown shard and a puddle slowly forms at its feet.

    Returns:
        The frames.

    """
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
    breath = (0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5)
    return render([
        Pose(
            body_offset_x=sway[frame_index],
            head_offset_x=sway[frame_index] * 0.5,
            head_offset_y=1 if frame_index % LOVE_CYCLE < LOVE_HALF_CYCLE else 0,
            eye_left='love',
            eye_right='love',
            breath=breath[frame_index],
            wing_raise=1.0,
            crystal=-1.0 if frame_index % LOVE_CYCLE >= LOVE_HALF_CYCLE else 0.0,
            stamps=hearts[frame_index]
            + drips[frame_index]
            + ((puddle,) if frame_index in PUDDLE_FRAMES else ()),
        )
        for frame_index in range(FRAME_COUNT)
    ])


def emote_surprised() -> list[Frame]:
    """A start: jump, wide eyes, beak open, crown shards bristle, a cyan exclamation mark.

    Returns:
        The frames.

    """
    offset_y = (0, -1, -1, -1, -1, 0, 0, 0)
    wing_raise = (0.0, 2.0, 3.0, 3.0, 2.0, 1.0, 0.0, 0.0)
    crystal = (0.0, 1.0, 2.0, 2.0, 1.0, 1.0, 0.0, 0.0)
    bristle = (0.0, 1.0, 2.0, 2.0, 1.5, 1.0, 0.0, 0.0)
    return render([
        Pose(
            body_offset_y=offset_y[frame_index],
            head_offset_y=0,
            eye_left='wide' if frame_index else 'open',
            eye_right='wide' if frame_index else 'open',
            beak_open=1 if frame_index in STARTLED_FRAMES else 0,
            feet=offset_y[frame_index] > AIRBORNE_OFFSET,
            left_foot_lift=-offset_y[frame_index] // 2,
            right_foot_lift=-offset_y[frame_index] // 2,
            wing_raise=wing_raise[frame_index],
            crystal=crystal[frame_index],
            bristle=bristle[frame_index],
            squash=-0.4 if frame_index in SQUASHED_FRAMES else 0.0,
            shadow=1.0 + offset_y[frame_index] * 0.12,
            stamps=(('exclaim', 24, 1 + (frame_index % 2)),)
            if frame_index in EXCLAIM_FRAMES
            else (),
        )
        for frame_index in range(FRAME_COUNT)
    ])


def confused_second_eye(*, frame_index: int) -> EyeStyle:
    """Return the confused owl's second eye: half shut, wide or open, by phase.

    Returns:
        The eye state.

    """
    phase = frame_index % CONFUSED_EYE_CYCLE
    if phase in HALF_SHUT_PHASES:
        return 'half'
    return 'wide' if phase == 0 else 'open'


def emote_confused() -> list[Frame]:
    """Head tilts side to side, eyes disagree, a bent shard, a question mark that wobbles.

    Returns:
        The frames.

    """
    tilt = (0, 0, 1, 1, 0, 0, -1, -1)
    looks = (-1, -1, 0, 1, 1, 1, 0, -1)
    breath = (0.0, 0.3, 0.6, 0.9, 0.6, 0.3, 0.1, 0.0)
    return render([
        Pose(
            head_offset_x=tilt[frame_index],
            body_offset_x=0,
            head_offset_y=0,
            eye_left='open',
            eye_right=confused_second_eye(frame_index=frame_index),
            eye_look_x=looks[frame_index],
            brow='raised',
            beak_open=0,
            breath=breath[frame_index],
            bristle=tilt[frame_index] * 1.5,
            crystal=0.0,
            wing_raise=0.0 if frame_index % 2 else 1.0,
            stamps=(
                (
                    'question',
                    23 + (frame_index % 2),
                    1 + (1 if frame_index in QUESTION_RAISED_FRAMES else 0),
                ),
            )
            + ((('spark1', 4, 6),) if frame_index % SPARKLE_CYCLE == 0 else ()),
        )
        for frame_index in range(FRAME_COUNT)
    ])


def animations() -> list[Animation]:
    """Return the five emotes of this module.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_happy', 0.12, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.16, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.16, emote_confused()),
    ]
