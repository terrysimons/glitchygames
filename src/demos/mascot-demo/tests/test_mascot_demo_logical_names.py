"""The Mascot demo's Game has its logical name in the demos layer."""

from __future__ import annotations

from glitchygames.logical_names import logical_name
from mascot_demo import Game


def test_the_demo_is_named_in_the_demos_layer():
    """Game is defined in game.py, so its logical name is demos.mascot_demo.game:Game."""
    assert logical_name(scene_class=Game) == 'demos.mascot_demo.game:Game'
    assert Game.__module__ == 'mascot_demo.game'
