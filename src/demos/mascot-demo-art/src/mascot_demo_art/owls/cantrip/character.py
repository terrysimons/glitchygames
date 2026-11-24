"""Cantrip's ``CHARACTER``: its palette and drawing modules, for ``owl_sprite``'s build."""

from mascot_demo_art.owl_sprite import (
    BRIEF_CHARACTERS,
    DrawingModule,
    OwlCharacter,
    PosePreview,
)
from mascot_demo_art.owls.cantrip import (
    canvas,
    emotes_a,
    emotes_b,
    idle,
    locomotion,
    parts,
    renderer,
)


def preview_rows(direction: str, pose: parts.Pose) -> list[str]:
    """Return a pose's frame facing a direction (the pose's own direction is replaced).

    Returns:
        The frame's rows.

    """
    return renderer.rows_of(renderer.render(pose.model_copy(update={'direction': direction})))


CHARACTER = OwlCharacter(
    stem='cantrip',
    frame=canvas.FRAME,
    palette=parts.PALETTE,
    transparency_key=parts.KEY,
    modules=(
        DrawingModule(name='idle', animations=idle.idle_animations),
        DrawingModule(name='locomotion', animations=locomotion.animations),
        DrawingModule(name='emotes_a', animations=emotes_a.animations),
        DrawingModule(name='emotes_b', animations=emotes_b.animations),
    ),
    allowed_characters=BRIEF_CHARACTERS,
    pose_preview=PosePreview(pose_class=parts.Pose, draw=preview_rows),
)
