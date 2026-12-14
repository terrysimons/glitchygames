"""Test suite for glitchygames.ui.input_settings: a widget restores what it changes.

SDL's key repeat and text input are one setting per process. Every test starts a game with
settings of its own, takes the focus with stand-in widgets (real objects: the ledger holds them
weakly), and checks what the game has after the focus is lost, against real
``pygame.key.get_repeat()`` and the recorded ``start_text_input``/``stop_text_input`` calls.
"""

import gc

import pygame
import pytest

from glitchygames.checks import required
from glitchygames.engine_context import EngineContext
from glitchygames.render_target import set_render_target
from glitchygames.testing.input_focus import widgets_let_go_of_the_focus
from glitchygames.ui import InputBox
from glitchygames.ui.input_settings import (
    gain_input_focus,
    held_input_focus_names,
    holds_input_focus,
    release_every_input_focus,
    release_input_focus,
    set_key_repeat,
    set_text_input,
    text_input_is_on,
)
from tests.sdl_text_input_probe import NO_LIBRARY_REASON, sdl_text_input_is_active
from tests.ui.key_repeat_support import BUSY_GAME, QUIET_GAME, watch_game_input

# A color for the frame these tests present (the native driver compares drawing tests)
PRESENTED_COLOR = (10, 20, 30)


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


class TestOverlappingHolders:
    """Overlapping focus: SDL has the holder that gained last, then the one still holding it.

    The game has its own again when the last releases.
    """

    def test_the_earlier_holder_gets_its_settings_back_when_the_later_one_releases(
        self, game_input
    ):
        earlier, later = Widget(), Widget()
        gain_input_focus(holder=earlier, delay=500, interval=50, text_input=True)
        gain_input_focus(holder=later, delay=200, text_input=True)
        assert pygame.key.get_repeat() == (200, 200)

        release_input_focus(holder=later)

        assert pygame.key.get_repeat() == (500, 50)
        release_input_focus(holder=earlier)
        assert game_input.current_scenario() == game_input.scenario

    def test_a_holder_that_gains_again_is_the_one_whose_settings_are_left(self, game_input):
        first, second = Widget(), Widget()
        gain_input_focus(holder=first, delay=500, interval=50)
        gain_input_focus(holder=second, delay=200)
        gain_input_focus(holder=first, delay=500, interval=50)

        release_input_focus(holder=first)

        assert pygame.key.get_repeat() == (200, 200)
        release_input_focus(holder=second)
        assert game_input.current_scenario() == game_input.scenario

    def test_a_holder_that_asked_for_no_text_input_change_leaves_the_games(self, game_input):
        wants = Widget()
        indifferent = Widget()
        gain_input_focus(
            holder=wants, delay=500, interval=50, text_input=not (game_input.scenario.text_input_on)
        )
        gain_input_focus(holder=indifferent, delay=200)

        assert text_input_is_on() is game_input.scenario.text_input_on
        release_input_focus(holder=indifferent)
        release_input_focus(holder=wants)

        assert game_input.current_scenario() == game_input.scenario


class TestTheGameChangesItsOwnSettingsWhileAWidgetHoldsTheFocus:
    """What it chose is what it gets back; the widget keeps what it needs meanwhile."""

    def test_key_repeat_the_game_sets_is_what_is_restored(self, game_input):
        widget = Widget()
        gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)

        set_key_repeat(delay=123, interval=45)

        assert pygame.key.get_repeat() == (500, 50)
        release_input_focus(holder=widget)
        assert pygame.key.get_repeat() == (123, 45)

    def test_text_input_the_game_chooses_is_what_is_restored(self, game_input):
        widget = Widget()
        gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)

        set_text_input(active=not game_input.scenario.text_input_on)

        assert text_input_is_on() is True
        release_input_focus(holder=widget)
        assert text_input_is_on() is (not game_input.scenario.text_input_on)
        # A game that left things as they were then makes the restored state its own
        set_text_input(active=game_input.scenario.text_input_on)


class TestTheCleanUpHelper:
    """glitchygames.testing.input_focus: what a test class that ends focused asks for."""

    def test_each_holder_is_deactivated_by_its_own_method(self, game_input):
        box = InputBox(x=1, y=1, width=50, height=20, name='cleaned-up')
        box.activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        assert list(cleanup) == []

        assert box.is_active is False
        assert game_input.current_scenario() == game_input.scenario

    def test_a_holder_without_a_deactivate_method_is_released(self, game_input):
        widget = Widget()
        gain_input_focus(holder=widget, delay=200, text_input=True)
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        assert list(cleanup) == []

        assert holds_input_focus(holder=widget) is False
        assert game_input.current_scenario() == game_input.scenario

    def test_held_widgets_are_named_for_a_failure_message(self, game_input):
        box = InputBox(x=1, y=1, width=50, height=20, name='the-box')
        box.activate()

        assert held_input_focus_names() == ["InputBox 'the-box'"]
        box.deactivate()


class TestTextInputState:
    """pygame-ce has no text input getter: the state is the last start or stop made here."""

    def test_it_starts_on_as_sdl2_does(self):
        assert text_input_is_on() is True

    def test_it_follows_the_last_call(self, mocker):
        start = mocker.spy(pygame.key, 'start_text_input')
        stop = mocker.spy(pygame.key, 'stop_text_input')

        set_text_input(active=False)
        assert text_input_is_on() is False
        set_text_input(active=True)

        assert text_input_is_on() is True
        assert (start.call_count, stop.call_count) == (1, 1)

    def test_a_game_that_never_touched_it_still_has_it_on_after_a_text_box_gains_and_releases(self):
        widget = Widget()

        gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)
        release_input_focus(holder=widget)

        assert text_input_is_on() is True

    def test_set_key_repeat_sets_sdls(self, game_input):
        set_key_repeat(delay=350, interval=20)

        assert pygame.key.get_repeat() == (350, 20)


class TestTheTrackingIsSdlsRealState:
    """The engine's tracked text input state equals ``SDL_IsTextInputActive`` (a ctypes probe).

    The probe reads the SDL library pygame-ce ships (tests/sdl_text_input_probe.py): with no
    such library on a platform these skip, and the leaked-state guard falls back to the tracking.
    """

    @pytest.fixture(autouse=True)
    def sdl_can_be_asked(self):
        """Skip where SDL cannot be asked; else present a frame, so the native driver runs these."""
        if sdl_text_input_is_active() is None:
            pytest.skip(NO_LIBRARY_REASON)
        screen = required(pygame.display.get_surface(), what='the display')
        screen.fill(PRESENTED_COLOR)
        pygame.display.flip()

    @pytest.mark.draws_frames
    def test_text_input_starts_on_in_sdl_itself(self):
        assert sdl_text_input_is_active() is True
        assert text_input_is_on() is True

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('active', [False, True], ids=['stopped', 'started'])
    def test_the_tracked_state_equals_sdls_after_a_call(self, active):
        try:
            set_text_input(active=active)

            assert sdl_text_input_is_active() is active
            assert text_input_is_on() is active
        finally:
            set_text_input(active=True)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scenario', [QUIET_GAME, BUSY_GAME], ids=['quiet-game', 'busy-game'])
    def test_the_tracked_state_equals_sdls_while_a_widget_holds_the_focus_and_after(
        self, mocker, scenario
    ):
        # Real calls still run: the watch records them and the probe asks SDL
        for watch in watch_game_input(mocker=mocker, scenario=scenario):
            assert sdl_text_input_is_active() is scenario.text_input_on
            widget = Widget()

            gain_input_focus(holder=widget, delay=500, interval=50, text_input=True)
            assert sdl_text_input_is_active() is True
            assert text_input_is_on() is True
            release_input_focus(holder=widget)

            assert sdl_text_input_is_active() is scenario.text_input_on
            assert text_input_is_on() is scenario.text_input_on
            assert watch.current_scenario() == scenario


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
