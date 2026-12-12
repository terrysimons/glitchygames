"""Diode's ``CHARACTER``: its palette and drawing modules, for ``owl_sprite``'s build."""

from mascot_demo_art.owl_sprite import BRIEF_CHARACTERS, DrawingModule, OwlCharacter
from mascot_demo_art.owls.diode import emotes_a, emotes_b, idle, locomotion, parts

CHARACTER = OwlCharacter(
    stem='diode',
    frame=parts.FRAME,
    palette=parts.PALETTE,
    transparency_key=parts.KEY,
    modules=(
        DrawingModule(name='idle', animations=idle.animations),
        DrawingModule(name='locomotion', animations=locomotion.animations),
        DrawingModule(name='emotes_a', animations=emotes_a.animations),
        DrawingModule(name='emotes_b', animations=emotes_b.animations),
    ),
    allowed_characters=BRIEF_CHARACTERS - {'.'},
    flight_border_characters=frozenset({parts.KEY, *parts.SHADOW_GLYPHS}),
)
