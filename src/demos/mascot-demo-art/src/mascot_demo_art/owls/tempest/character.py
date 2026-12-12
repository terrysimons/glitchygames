"""Tempest's ``CHARACTER``: its palette and drawing modules, for ``owl_sprite``'s build."""

from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter, PosePreview
from mascot_demo_art.owls.tempest import emotes_a, emotes_b, idle, locomotion, parts

CHARACTER = OwlCharacter(
    stem='tempest',
    frame=parts.FRAME,
    palette=parts.PALETTE,
    transparency_key=parts.KEY,
    modules=(
        DrawingModule(name='idle', animations=idle.animations),
        DrawingModule(
            name='locomotion',
            animations=locomotion.animations,
            reserved_characters=parts.MODULE_GLYPHS['locomotion'],
        ),
        DrawingModule(
            name='emotes_a',
            animations=emotes_a.animations,
            palette_extension=emotes_a.PALETTE_EXTENSION,
            reserved_characters=parts.MODULE_GLYPHS['emotes_a'],
        ),
        DrawingModule(
            name='emotes_b',
            animations=emotes_b.animations,
            palette_extension=emotes_b.PALETTE_EXTENSION,
            reserved_characters=parts.MODULE_GLYPHS['emotes_b'],
        ),
    ),
    pose_preview=PosePreview(pose_class=parts.Pose, draw=parts.owl_rows),
)
