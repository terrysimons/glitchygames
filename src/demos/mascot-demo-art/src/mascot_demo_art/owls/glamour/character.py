"""Glamour's ``CHARACTER``: its palette and drawing modules, for ``owl_sprite``'s build."""

from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter
from mascot_demo_art.owls.glamour import emotes_a, emotes_b, idle, locomotion, owl

CHARACTER = OwlCharacter(
    stem='glamour',
    frame=owl.FRAME,
    palette=owl.PALETTE,
    transparency_key=owl.KEY,
    modules=(
        DrawingModule(name='idle', animations=idle.animations),
        DrawingModule(name='locomotion', animations=locomotion.animations),
        DrawingModule(name='emotes_a', animations=emotes_a.animations),
        DrawingModule(name='emotes_b', animations=emotes_b.animations),
    ),
)
