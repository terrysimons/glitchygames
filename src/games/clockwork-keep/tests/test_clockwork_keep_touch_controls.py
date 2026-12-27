"""Clockwork Keep's touch buttons press keys its game reads (browser/touch_controls.js).

Moved from the engine's tests (tests/test_browser_touch_controls.py, one case per game): a
button whose key nothing reads would do nothing, and the keys drift with the game.
"""

from __future__ import annotations

from scripts.build_browser_bundle import TOUCH_LAYOUTS

from clockwork_keep.game import ClockworkKeepScene
from tests.touch_controls import (
    assert_every_button_presses_a_key_its_scenes_read,
    assert_the_pause_button_presses_the_games_pause,
    bound_scancodes,
    scancodes_bound_to,
)


def test_every_button_presses_a_key_its_game_reads():
    """A button whose key nothing reads would do nothing (the keys drift with the games)."""
    assert_every_button_presses_a_key_its_scenes_read(
        layout=TOUCH_LAYOUTS['clockwork-keep'],
        scene_scancodes=[bound_scancodes(ClockworkKeepScene._create_action_map(options={}))],
    )


def test_the_pause_button_presses_the_games_pause():
    """The Pause button pauses the game: its key is one the floor's pause action binds."""
    assert_the_pause_button_presses_the_games_pause(
        layout=TOUCH_LAYOUTS['clockwork-keep'],
        pause_scancodes=[
            scancodes_bound_to(ClockworkKeepScene._create_action_map(options={}), action='pause')
        ],
    )
