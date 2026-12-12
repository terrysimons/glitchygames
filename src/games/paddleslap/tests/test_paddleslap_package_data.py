"""PaddleSlap's rally demo ships inside its package, where the replay plugin finds it."""

from __future__ import annotations

from pathlib import Path

import paddleslap
from glitchygames.testing.replays import bundled_demo_paths

# The rally demo ships inside the package (package data), beside its __init__.py
RALLY_DEMO_PATH = Path(paddleslap.__file__).parent / 'demos' / 'rally.jsonl.gz'


def test_bundled_demos_are_found_in_member_packages():
    """The rally demo is found inside the paddleslap package and replayed by its console script."""
    assert ('paddleslap', RALLY_DEMO_PATH) in bundled_demo_paths(packages=('paddleslap',))
    assert RALLY_DEMO_PATH == paddleslap.PADDLESLAP_DEMO_PATH
    assert RALLY_DEMO_PATH.is_file()


def test_the_game_object_sprites_ship_inside_the_package():
    """The paddles' and ball's 8-bit+ sprite files are package data the game draws with."""
    sprites_directory = Path(paddleslap.__file__).parent / 'sprites'

    assert sprites_directory == paddleslap.SPRITES_DIRECTORY
    for sprite_file in (
        paddleslap.PADDLE_LEFT_SPRITE_FILE,
        paddleslap.PADDLE_RIGHT_SPRITE_FILE,
        paddleslap.BALL_SPRITE_FILE,
    ):
        assert sprite_file.parent == sprites_directory
        assert sprite_file.is_file()
