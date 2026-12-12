"""Byte emotes, part A: happy, laugh, love, surprised, confused (facing the viewer)."""

from mascot_demo_art.owls.byte.parts import Pose, owl_rows

# Laugh frames that show a tear on the left and on the right
LAUGH_LEFT_TEAR_FRAMES = frozenset({2, 3})
LAUGH_RIGHT_TEAR_FRAMES = frozenset({5, 6})
# Surprised: the first frame that is startled, and the frames that flare the wings
SURPRISED_FIRST_STARTLED_FRAME = 1
SURPRISED_FLARE_FRAMES = range(1, 5)
# Surprised: a body this high (offset_y below it) casts no shadow
SURPRISED_NO_SHADOW_BELOW = -2
SURPRISED_WING_FLARE = 2


def frames(poses: list[Pose]) -> list[list[str]]:
    """Return the frames of a pose list, facing the viewer.

    Args:
        poses: One pose per frame.

    Returns:
        The frames, each the owl's FRAME's rows of glyphs.

    """
    return [owl_rows(direction='s', pose=pose) for pose in poses]


def emote_happy() -> list[list[str]]:
    """Return the happy emote: a bouncing squint with sparkles.

    Returns:
        The emote's frames.

    """
    offsets_y = (0, -2, 0, 0, -2, 0, 0, -1)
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
            offset_y=offsets_y[frame_index],
            eyes='squint' if frame_index % 3 else 'open',
            mouth='smile',
            shadow=1 if offsets_y[frame_index] else 2,
            overlays=sparkles[frame_index],
        )
        for frame_index in range(8)
    ])


def emote_laugh() -> list[list[str]]:
    """Return the laugh emote: a shaking open-mouthed laugh with tears.

    Returns:
        The emote's frames.

    """
    offsets_y = (0, -1, 0, -1, 0, -1, 0, -1)
    offsets_x = (0, -1, 0, 1, 0, -1, 0, 1)
    return frames([
        Pose(
            offset_x=offsets_x[frame_index],
            offset_y=offsets_y[frame_index],
            eyes='squint',
            mouth='open' if frame_index % 2 == 0 else 'smile',
            shadow=1 if offsets_y[frame_index] else 2,
            overlays=(
                *((('tear', 3, 9),) if frame_index in LAUGH_LEFT_TEAR_FRAMES else ()),
                *((('tear', 11, 10),) if frame_index in LAUGH_RIGHT_TEAR_FRAMES else ()),
            ),
        )
        for frame_index in range(8)
    ])


def emote_love() -> list[list[str]]:
    """Return the love emote: heart eyes and floating hearts.

    Returns:
        The emote's frames.

    """
    offsets_x = (0, 0, 1, 0, 0, -1, 0, 0)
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
        Pose(
            offset_x=offsets_x[frame_index],
            eyes='love',
            mouth='smile',
            badge='C' if frame_index % 2 else 'c',
            overlays=hearts[frame_index],
        )
        for frame_index in range(8)
    ])


def emote_surprised() -> list[list[str]]:
    """Return the surprised emote: a jump, wide eyes and an exclamation mark.

    Returns:
        The emote's frames.

    """
    offsets_y = (0, -3, -4, -2, 0, 0, 0, 0)
    return frames([
        Pose(
            offset_y=offsets_y[frame_index],
            eyes='wide' if frame_index >= SURPRISED_FIRST_STARTLED_FRAME else 'open',
            mouth='open' if frame_index >= SURPRISED_FIRST_STARTLED_FRAME else 'closed',
            wing_flare=SURPRISED_WING_FLARE if frame_index in SURPRISED_FLARE_FRAMES else 0,
            shadow=0
            if offsets_y[frame_index] < SURPRISED_NO_SHADOW_BELOW
            else (1 if offsets_y[frame_index] else 2),
            overlays=(('exclaim', 12, 2),) if frame_index >= SURPRISED_FIRST_STARTLED_FRAME else (),
        )
        for frame_index in range(8)
    ])


def emote_confused() -> list[list[str]]:
    """Return the confused emote: a sway with question marks.

    Returns:
        The emote's frames.

    """
    offsets_x = (0, 0, 1, 1, 0, -1, -1, 0)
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
        Pose(
            offset_x=offsets_x[frame_index],
            eyes='confused',
            overlays=marks[frame_index],
            tail_offset_x=offsets_x[frame_index],
        )
        for frame_index in range(8)
    ])


def animations() -> list[tuple[str, float, list[list[str]]]]:
    """Return part A's emote animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_happy', 0.15, emote_happy()),
        ('emote_laugh', 0.1, emote_laugh()),
        ('emote_love', 0.18, emote_love()),
        ('emote_surprised', 0.12, emote_surprised()),
        ('emote_confused', 0.2, emote_confused()),
    ]
