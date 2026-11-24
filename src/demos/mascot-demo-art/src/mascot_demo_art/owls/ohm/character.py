"""Ohm's ``CHARACTER``: its palette and drawing modules, for ``owl_sprite``'s build."""

from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter
from mascot_demo_art.owls.ohm import emotes_a, emotes_b, idle, locomotion, parts

CHARACTER = OwlCharacter(
    stem='ohm',
    frame=parts.FRAME,
    palette=parts.PALETTE,
    transparency_key=parts.KEY,
    modules=(
        DrawingModule(name='idle', animations=idle.idle_animations),
        DrawingModule(name='locomotion', animations=locomotion.animations),
        DrawingModule(name='emotes_a', animations=emotes_a.animations),
        DrawingModule(name='emotes_b', animations=emotes_b.animations),
    ),
    transparency_key_first=True,
)
