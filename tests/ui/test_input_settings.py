"""Test suite for glitchygames.ui.input_settings: a widget restores what it changes.

SDL's key repeat and text input are one setting per process. Every test starts a game with
settings of its own, takes the focus with stand-in widgets (real objects: the ledger holds them
weakly), and checks what the game has after the focus is lost, against real
``pygame.key.get_repeat()`` and the recorded ``start_text_input``/``stop_text_input`` calls.
"""

import gc

import pygame
import pytest

from glitchygames.engine_context import EngineContext
from glitchygames.render_target import set_render_target
from glitchygames.ui.input_settings import (
    gain_input_focus,
    holds_input_focus,
    release_every_input_focus,
    release_input_focus,
    set_key_repeat,
    set_text_input,
    text_input_is_on,
)
from tests.ui.key_repeat_support import BUSY_GAME, QUIET_GAME, watch_game_input


class Widget:
    """A stand-in for a widget that takes the focus."""


@pytest.fixture(params=[QUIET_GAME, BUSY_GAME], ids=['quiet-game', 'busy-game'])
def game_input(request, mocker):
    """The process in the state a game had before a widget took the focus.

    Yields:
        GameInputWatch: The watch on key repeat and text input.
    """
    yield from watch_game_input(mocker=mocker, scenario=request.param)


class TestGainAndRelease:
    """The game's settings are recorded at the first gain and restored at the last release."""

    def test_a_widget_has_its_own_settings_while_it_holds_the_focus(self, game_input):
        widget = Widget()

        gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)

        assert pygame.key.get_repeat() == (500, 50)
        assert text_input_is_on() is True
        assert holds_input_focus(holder=widget) is True

    def test_the_interval_is_the_delay_when_none_is_given(self, game_input):
        gain_input_focus(holder=Widget(), delay=200)

        assert pygame.key.get_repeat() == (200, 200)

    def test_losing_the_focus_gives_the_game_its_settings_back(self, game_input):
        widget = Widget()
        gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)

        release_input_focus(holder=widget)

        assert game_input.current_scenario() == game_input.scenario
        assert holds_input_focus(holder=widget) is False

    def test_a_widget_that_leaves_text_input_alone_leaves_it_as_the_game_had_it(self, game_input):
        widget = Widget()
        gain_input_focus(holder=widget, delay=200)

        release_input_focus(holder=widget)

        assert game_input.current_scenario() == game_input.scenario

    def test_losing_a_focus_never_held_changes_nothing(self, game_input):
        release_input_focus(holder=Widget())

        assert game_input.current_scenario() == game_input.scenario

    def test_gaining_twice_records_the_game_once(self, game_input):
        widget = Widget()
        gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)
        gain_input_focus(holder=widget, delay=200, text_input=True)

        release_input_focus(holder=widget)

        assert game_input.current_scenario() == game_input.scenario

    @pytest.mark.parametrize('first_to_release', [0, 1], ids=['first-gained', 'last-gained'])
    def test_focus_moving_from_one_widget_to_another_in_either_order(
        self, game_input, first_to_release
    ):
        widgets = [Widget(), Widget()]
        for widget in widgets:
            gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)

        release_input_focus(holder=widgets[first_to_release])
        # The other still holds it: its settings stay
        assert pygame.key.get_repeat() == (500, 50)
        release_input_focus(holder=widgets[1 - first_to_release])

        assert game_input.current_scenario() == game_input.scenario

    def test_a_widget_collected_while_holding_the_focus_gives_the_game_its_settings_back(
        self, game_input
    ):
        gain_input_focus(holder=Widget(), delay=500, interval=50, text_input=True)
        gc.collect()

        # The next widget to gain the focus finds the game's settings, not the lost widget's
        next_widget = Widget()
        gain_input_focus(holder=next_widget, delay=200)
        release_input_focus(holder=next_widget)

        assert game_input.current_scenario() == game_input.scenario

    def test_a_widget_that_never_gained_is_not_a_holder(self, game_input):
        gain_input_focus(holder=Widget(), delay=200)

        assert holds_input_focus(holder=Widget()) is False

    def test_releasing_every_focus_gives_the_game_its_settings_back(self, game_input):
        widgets = [Widget(), Widget()]
        for widget in widgets:
            gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)

        release_every_input_focus()

        assert game_input.current_scenario() == game_input.scenario
        assert [holds_input_focus(holder=widget) for widget in widgets] == [False, False]

    def test_releasing_every_focus_with_none_held_changes_nothing(self, game_input):
        release_every_input_focus()

        assert game_input.current_scenario() == game_input.scenario


class TestTextInputState:
    """pygame has no text input getter: the state is the last start or stop made here."""

    def test_it_starts_off(self):
        assert text_input_is_on() is False

    def test_it_follows_the_last_call(self, mocker):
        start = mocker.spy(pygame.key, 'start_text_input')
        stop = mocker.spy(pygame.key, 'stop_text_input')

        set_text_input(active=True)
        assert text_input_is_on() is True
        set_text_input(active=False)

        assert text_input_is_on() is False
        assert (start.call_count, stop.call_count) == (1, 1)

    def test_set_key_repeat_sets_sdls(self, game_input):
        set_key_repeat(delay=350, interval=20)

        assert pygame.key.get_repeat() == (350, 20)


class TestAnInnerContextLeavesTheOuterGamesSettingsAlone:
    """An Arcade tile does not own SDL's keyboard settings: every call does nothing there."""

    def test_every_call_does_nothing_in_a_context_with_a_render_target(self, game_input):
        tile = EngineContext(name='tile')
        widget = Widget()
        with tile.active():
            set_render_target(surface=pygame.Surface((4, 4)))

            set_key_repeat(delay=1)
            set_text_input(active=not game_input.scenario.text_input_on)
            gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)
            held = holds_input_focus(holder=widget)
            release_input_focus(holder=widget)
            release_every_input_focus()

        assert held is False
        assert game_input.current_scenario() == game_input.scenario
