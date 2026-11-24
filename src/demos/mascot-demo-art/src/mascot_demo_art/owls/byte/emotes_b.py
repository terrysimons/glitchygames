"""Byte emotes, part B: sad, angry, sleepy, thinking, idea (facing the viewer)."""

from mascot_demo_art.owls.byte.parts import Pose, owl_rows

# Idea: the frames with wide eyes, and the first frame that smiles
IDEA_WIDE_FRAMES = frozenset({2, 3})
IDEA_FIRST_SMILE_FRAME = 2


def frames(poses: list[Pose]) -> list[list[str]]:
    """Return the frames of a pose list, facing the viewer.

    Args:
        poses: One pose per frame.

    Returns:
        The frames, each the owl's FRAME's rows of glyphs.

    """
    return [owl_rows(direction='s', pose=pose) for pose in poses]


def emote_sad() -> list[list[str]]:
    """Return the sad emote: drooping eyes and falling tears.

    Returns:
        The emote's frames.

    """
    offsets_y = (0, 0, 1, 1, 1, 1, 0, 0)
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
    return frames([
        Pose(offset_y=offsets_y[frame_index], eyes='sad', overlays=tears[frame_index], shadow=2)
        for frame_index in range(8)
    ])


def emote_angry() -> list[list[str]]:
    """Return the angry emote: a shake with an anger mark.

    Returns:
        The emote's frames.

    """
    offsets_x = (0, -1, 1, -1, 1, -1, 1, 0)
    return frames([
        Pose(
            offset_x=offsets_x[frame_index],
            eyes='angry',
            mouth='closed',
            badge='c',
            overlays=(('anger', 10, 3),) if frame_index % 2 == 0 else (('anger', 10, 2),),
            wing_flare=1 if frame_index % 2 else 0,
        )
        for frame_index in range(8)
    ])


def emote_sleepy() -> list[list[str]]:
    """Return the sleepy emote: closing eyes and drifting zees.

    Returns:
        The emote's frames.

    """
    offsets_y = (0, 0, 1, 1, 1, 0, 0, 0)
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
    return frames([
        Pose(
            offset_y=offsets_y[frame_index],
            eyes=eyes[frame_index],
            badge='d',
            overlays=zees[frame_index],
        )
        for frame_index in range(8)
    ])


def emote_thinking() -> list[list[str]]:
    """Return the thinking emote: eyes up and dots orbiting the head.

    Returns:
        The emote's frames.

    """
    badges = ('d', 'c', 'C', 'c', 'd', 'c', 'C', 'c')
    orbit = ((11, 7), (12, 5), (11, 3), (9, 2), (6, 2), (4, 3), (3, 5), (4, 7))
    dots = (0, 1, 2, 3, 3, 2, 1, 0)
    return frames([
        Pose(
            eyes='up',
            badge=badges[frame_index],
            offset_x=0,
            overlays=(
                ('dot', *orbit[frame_index]),
                *(('dot', 11 + 2 * dot_index - 2, 1) for dot_index in range(dots[frame_index] % 4)),
            ),
        )
        for frame_index in range(8)
    ])


def emote_idea() -> list[list[str]]:
    """Return the idea emote: a light bulb with rays.

    Returns:
        The emote's frames.

    """
    offsets_y = (0, 0, -1, -1, 0, 0, 0, 0)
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
            offset_y=offsets_y[frame_index],
            eyes='wide' if frame_index in IDEA_WIDE_FRAMES else 'open',
            mouth='smile' if frame_index >= IDEA_FIRST_SMILE_FRAME else 'closed',
            shadow=1 if offsets_y[frame_index] else 2,
            overlays=bulbs[frame_index],
        )
        for frame_index in range(8)
    ])


def animations() -> list[tuple[str, float, list[list[str]]]]:
    """Return part B's emote animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each emote.

    """
    return [
        ('emote_sad', 0.2, emote_sad()),
        ('emote_angry', 0.1, emote_angry()),
        ('emote_sleepy', 0.25, emote_sleepy()),
        ('emote_thinking', 0.16, emote_thinking()),
        ('emote_idea', 0.18, emote_idea()),
    ]
