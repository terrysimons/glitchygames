"""The art code's classes have logical names in the demos layer, like every member's."""

from __future__ import annotations

from glitchygames.logical_names import logical_name
from mascot_demo_art.owl_sprite import OwlCharacter


def test_the_art_code_is_named_in_the_demos_layer():
    """OwlCharacter is in owl_sprite.py, so its logical name is demos.mascot_demo_art.owl_sprite.

    The art code holds no scene, but its package is a member's: a recording that ever named one
    of its classes would name it by its layer, not by where the package is installed.
    """
    assert logical_name(scene_class=OwlCharacter) == (
        'demos.mascot_demo_art.owl_sprite:OwlCharacter'
    )
