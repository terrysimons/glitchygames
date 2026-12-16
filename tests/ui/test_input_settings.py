"""Test suite for glitchygames.ui.input_settings: a widget restores what it changes.

SDL's key repeat and text input are one setting per process. Every test starts a game with
settings of its own, takes the focus with stand-in widgets (real objects: the ledger holds them
weakly), and checks what the game has after the focus is lost, against real
``pygame.key.get_repeat()`` and the recorded ``start_text_input``/``stop_text_input`` calls.
"""

import gc
import types
from typing import ClassVar

import pygame
import pytest

from glitchygames.checks import required
from glitchygames.engine_context import EngineContext
from glitchygames.render_target import set_render_target
from glitchygames.scenes import Scene
from glitchygames.testing.input_focus import InputFocusLeftHeldError, widgets_let_go_of_the_focus
from glitchygames.ui import InputBox
from glitchygames.ui.dialogs import InputConfirmationDialogScene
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
from tests import sdl_text_input_probe
from tests.sdl_text_input_probe import (
    SKIP_ENVIRONMENT_VARIABLE,
    SdlProbeError,
    loaded_sdl_library,
    probe_skip_reason,
    sdl_library_in_wheel_folders,
    sdl_text_input_is_active,
    windows_loaded_sdl_library,
)
from tests.ui.key_repeat_support import BUSY_GAME, QUIET_GAME, watch_game_input

# A color for the frame these tests present (the native driver compares drawing tests)
PRESENTED_COLOR = (10, 20, 30)


class Widget:
    """A stand-in for a widget that takes the focus (or a parent of one: it has a rect)."""

    parent: object | None = None
    rect: pygame.Rect
    x: int = 0
    y: int = 0

    def __init__(self):
        """Give it the rect a box's parent exposes."""
        self.rect = pygame.Rect(0, 0, 1, 1)


class FailingWidget(Widget):
    """A widget that raises instead of letting go of the focus."""

    name = 'failing-widget'

    def deactivate(self):
        """Fail.

        Raises:
            RuntimeError: Always.
        """
        message = 'planted: deactivate'
        raise RuntimeError(message)


class SceneWithABoxParentsRect(Scene):
    """A scene as the parent of a box, which wants a rect and a position of it."""

    x: int = 0
    y: int = 0
    boxes: list[InputBox]


class CarefulScene(SceneWithABoxParentsRect):
    """A scene whose cleanup deactivates the box it opened."""

    cleanups_run = 0

    def cleanup(self):
        """Let go of the box's focus, as a real scene's cleanup does."""
        self.cleanups_run += 1
        for box in self.boxes:
            box.deactivate()


class ForgetfulScene(SceneWithABoxParentsRect):
    """A scene whose cleanup forgets the box it opened (the editor's debug box, once)."""

    def cleanup(self):
        """Do nothing about the box."""


class BoxDroppingScene(SceneWithABoxParentsRect):
    """A scene whose cleanup lets go of its box and forgets it, so a second one can't let go."""

    def cleanup(self):
        """Let go of each box and drop it."""
        while self.boxes:
            self.boxes.pop().deactivate()


class CleanupFailsOnceScene(CarefulScene):
    """A scene whose first cleanup raises before it lets go of its box."""

    def cleanup(self):
        """Fail the first time, let go after that.

        Raises:
            RuntimeError: The first time.
        """
        if self.cleanups_run == 0:
            self.cleanups_run += 1
            message = 'planted: the first cleanup'
            raise RuntimeError(message)
        super().cleanup()


class CleanupFailsTwiceScene(CarefulScene):
    """A scene whose cleanup may run only once, as one that frees what it uses."""

    def cleanup(self):
        """Let go the first time, fail after that.

        Raises:
            RuntimeError: Every time but the first.
        """
        if self.cleanups_run > 0:
            message = 'planted: the second cleanup'
            raise RuntimeError(message)
        super().cleanup()


class CleanupAlwaysFailsScene(SceneWithABoxParentsRect):
    """A scene whose cleanup raises before it lets go of its box, every time."""

    def cleanup(self):
        """Fail.

        Raises:
            RuntimeError: Always.
        """
        message = f'planted: {self.boxes[0].name}'
        raise RuntimeError(message)


class StoppedScene(SceneWithABoxParentsRect):
    """A scene whose cleanup is stopped by what must end the run (Ctrl-C), before it lets go."""

    stopped_by: type[BaseException]

    def cleanup(self):
        """Stop, with the exception the test chose."""
        raise self.stopped_by


def unmanaged_scene_with_a_box(*, scene_class, name):
    """Build a scene the scene manager never had, with one box, focused.

    Returns:
        The scene; its box is ``scene.boxes[0]``.
    """
    scene = scene_class()
    scene.boxes = [InputBox(x=1, y=1, width=50, height=20, name=name, parent=scene)]
    scene.boxes[0].activate()
    return scene


class SetupFailsScene(Scene):
    """A scene that can't be switched to."""

    def setup(self):
        """Fail.

        Raises:
            RuntimeError: Always.
        """
        message = 'planted: setup'
        raise RuntimeError(message)


def failed_switch_from(*, scene):
    """Switch to a scene whose setup raises: the one left was cleaned up and stays active."""
    with pytest.raises(RuntimeError, match='planted: setup'):
        scene.scene_manager.switch_to_scene(SetupFailsScene())
    assert scene.scene_manager.active_scene is scene


class TakeoverScene(Scene):
    """A pause screen: the scene it takes over from waits behind it, still set up."""

    PAUSES_PREVIOUS_SCENE: ClassVar[bool] = True


def switched_away_from(*, scene):
    """Leave the scene for another one."""
    scene.scene_manager.switch_to_scene(Scene())


def left_from_behind_a_pause_screen(*, scene):
    """Pause the scene, then leave the pause screen for another scene, not for it."""
    scene.scene_manager.switch_to_scene(TakeoverScene())
    scene.scene_manager.switch_to_scene(Scene())


def ended_with_the_run(*, scene):
    """End the run, as the last scene's quit does."""
    scene.scene_manager.switch_to_scene(None)


def scene_with_a_box(*, scene_class, name):
    """Build a scene that is the active one and owns one box.

    Returns:
        The scene; its box is ``scene.boxes[0]``.
    """
    scene = scene_class()
    scene.boxes = [InputBox(x=1, y=1, width=50, height=20, name=name, parent=scene)]
    scene.scene_manager.switch_to_scene(scene)
    return scene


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

    def test_a_widget_whose_scene_cleans_up_properly_is_let_go_of(self, game_input):
        scene = CarefulScene()
        scene.boxes = [InputBox(x=1, y=1, width=50, height=20, name='kept-in-order', parent=scene)]
        scene.boxes[0].activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        assert list(cleanup) == []

        assert scene.cleanups_run == 1
        assert game_input.current_scenario() == game_input.scenario

    def test_a_widget_still_held_after_its_scenes_cleanup_fails_naming_it(self, game_input):
        scene = ForgetfulScene()
        box = InputBox(x=1, y=1, width=50, height=20, name='forgotten-box', parent=scene)
        box.activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(InputFocusLeftHeldError, match="InputBox 'forgotten-box'"):
            list(cleanup)

        # Put back anyway, so the next test starts clean
        assert holds_input_focus(holder=box) is False
        assert game_input.current_scenario() == game_input.scenario

    def test_a_scene_with_two_held_widgets_is_cleaned_up_once(self, game_input):
        scene = CarefulScene()
        scene.boxes = [
            InputBox(x=1, y=1, width=50, height=20, name='first', parent=scene),
            InputBox(x=1, y=30, width=50, height=20, name='second', parent=scene),
        ]
        for box in scene.boxes:
            box.activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        assert list(cleanup) == []

        assert scene.cleanups_run == 1

    def test_a_widget_without_a_scene_in_its_parent_chain_is_released(self, game_input):
        box = InputBox(x=1, y=1, width=50, height=20, name='no-scene', parent=Widget())
        box.activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        assert list(cleanup) == []

        assert box.is_active is False
        assert game_input.current_scenario() == game_input.scenario

    def test_a_widget_whose_deactivate_does_not_let_go_is_named_and_released(self, game_input):
        """No scene to name; the next test starts clean all the same."""

        class Stubborn(Widget):
            name = 'stubborn'

            def deactivate(self):
                """Forget to release the focus."""

        widget = Stubborn()
        gain_input_focus(holder=widget, delay=200, text_input=True)
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(InputFocusLeftHeldError, match=r"still held .*: Stubborn 'stubborn' \("):
            list(cleanup)

        assert holds_input_focus(holder=widget) is False
        assert game_input.current_scenario() == game_input.scenario

    @pytest.mark.parametrize('has_a_scene', [False, True])
    def test_a_widget_whose_deactivate_raises_is_named_and_every_hold_released(
        self, game_input, has_a_scene
    ):
        """The one after it is let go of too, and the test shows the error and the report."""
        widget = FailingWidget()
        if has_a_scene:
            widget.parent = ForgetfulScene()
        gain_input_focus(holder=widget, delay=200, text_input=True)
        forgetful = unmanaged_scene_with_a_box(scene_class=ForgetfulScene, name='forgotten-box')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert "FailingWidget 'failing-widget'" in str(raised.value)
        assert f'{forgetful.boxes[0].name!r} of ForgetfulScene' in str(raised.value)
        assert str(raised.value.__cause__) == 'planted: deactivate'
        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario

    def test_a_widget_reached_through_another_widget_finds_its_scene(self, game_input):
        scene = ForgetfulScene()
        outer = Widget()
        outer.parent = scene
        box = InputBox(x=1, y=1, width=50, height=20, name='nested', parent=outer)
        box.activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(InputFocusLeftHeldError, match="InputBox 'nested'"):
            list(cleanup)

    def test_it_patches_nothing_and_leaves_an_earlier_patch_as_it_was(self, monkeypatch):
        """A cleanup patched before the fixture stays exactly that patch; no wrapper remains."""
        original = vars(ForgetfulScene)['cleanup']

        def patched_by_the_test(scene):
            del scene

        monkeypatch.setattr(ForgetfulScene, 'cleanup', patched_by_the_test)
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        assert vars(ForgetfulScene)['cleanup'] is patched_by_the_test

        list(cleanup)

        assert vars(ForgetfulScene)['cleanup'] is patched_by_the_test
        monkeypatch.undo()
        assert vars(ForgetfulScene)['cleanup'] is original

    def test_held_widgets_are_named_for_a_failure_message(self, game_input):
        box = InputBox(x=1, y=1, width=50, height=20, name='the-box')
        box.activate()

        assert held_input_focus_names() == ["InputBox 'the-box'"]
        box.deactivate()


@pytest.mark.parametrize('stopped_by', [KeyboardInterrupt, SystemExit])
class TestCtrlCDuringTheCleanUp:
    """The fixture releases every hold and lets it through: replaced, pytest would go on."""

    def test_a_stopped_cleanup_stops_the_run_though_a_widget_is_held(self, game_input, stopped_by):
        """The report never replaces Ctrl-C, which would let the next test run."""
        scene = unmanaged_scene_with_a_box(scene_class=StoppedScene, name='held')
        scene.stopped_by = stopped_by
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(stopped_by):
            list(cleanup)

        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario

    def test_a_stopped_cleanup_stops_the_run_before_another_scenes_fails(
        self, game_input, stopped_by
    ):
        """No other cleanup runs after it, so none can raise over it."""
        stopped = unmanaged_scene_with_a_box(scene_class=StoppedScene, name='stopped')
        stopped.stopped_by = stopped_by
        failing = unmanaged_scene_with_a_box(scene_class=CleanupFailsOnceScene, name='failing')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(stopped_by):
            list(cleanup)

        assert failing.cleanups_run == 0
        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario

    def test_a_stopped_cleanup_stops_the_run_though_a_widget_fails_to_let_go(
        self, game_input, stopped_by
    ):
        scene = StoppedScene()
        scene.boxes = []
        scene.stopped_by = stopped_by
        widget = FailingWidget()
        widget.parent = scene
        gain_input_focus(holder=widget, delay=200, text_input=True)
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(stopped_by):
            list(cleanup)

        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario


class TestAWidgetOfASceneThatIsGone:
    """The fixture fails a widget holding the focus after the manager cleaned its scene up.

    In a game nothing cleans that scene up a second time, so the next scene would keep the
    widget's key repeat and text input.
    """

    @pytest.mark.parametrize(
        'leave',
        [switched_away_from, left_from_behind_a_pause_screen, ended_with_the_run],
    )
    def test_taking_the_focus_back_fails_naming_the_widget_and_the_scene(self, game_input, leave):
        scene = scene_with_a_box(scene_class=CarefulScene, name='late-box')
        scene.boxes[0].activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        leave(scene=scene)
        assert held_input_focus_names() == []
        scene.boxes[0].activate()

        with pytest.raises(
            InputFocusLeftHeldError,
            match=r"taken after its scene was cleaned up: InputBox 'late-box' of CarefulScene",
        ):
            list(cleanup)

        # Put back anyway, so the next test starts clean
        assert held_input_focus_names() == []
        assert scene.boxes[0].is_active is False
        assert game_input.current_scenario() == game_input.scenario
        next_test = widgets_let_go_of_the_focus()
        next(next_test)
        assert list(next_test) == []

    def test_a_cleanup_that_forgot_during_the_test_fails_as_one_at_its_end(self, game_input):
        """The box never let go, so the message says the cleanup forgot, not that it came back."""
        scene = scene_with_a_box(scene_class=ForgetfulScene, name='forgotten-box')
        scene.boxes[0].activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert str(raised.value) == (
            "the input focus was still held after its scene cleaned up: InputBox 'forgotten-box' "
            "of ForgetfulScene (the scene's cleanup() must deactivate it)"
        )
        assert game_input.current_scenario() == game_input.scenario

    def test_both_faults_in_one_test_are_both_told(self, game_input):
        late = scene_with_a_box(scene_class=CarefulScene, name='late-box')
        forgetful = scene_with_a_box(scene_class=ForgetfulScene, name='forgotten-box')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        late.boxes[0].activate()
        forgetful.boxes[0].activate()

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert "still held after its scene cleaned up: InputBox 'forgotten-box' of Forg" in str(
            raised.value
        )
        assert "InputBox 'late-box' of CarefulScene" in str(raised.value)
        assert game_input.current_scenario() == game_input.scenario

    def test_a_cleanup_that_drops_its_box_is_not_blamed_for_a_late_focus(self, game_input):
        """What a second cleanup would do says nothing: the box had let go at the first."""
        scene = scene_with_a_box(scene_class=BoxDroppingScene, name='dropped-box')
        box = scene.boxes[0]
        box.activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)
        assert held_input_focus_names() == []
        box.activate()

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert "taken after its scene was cleaned up: InputBox 'dropped-box' of BoxDropping" in str(
            raised.value
        )
        assert 'still held' not in str(raised.value)
        assert game_input.current_scenario() == game_input.scenario

    def test_a_box_made_after_its_scene_was_gone_took_the_focus_late(self, game_input):
        scene = SceneWithABoxParentsRect()
        scene.scene_manager.switch_to_scene(scene)
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)
        box = InputBox(x=1, y=1, width=50, height=20, name='made-late', parent=scene)
        box.activate()

        with pytest.raises(
            InputFocusLeftHeldError,
            match=r"taken after .*: InputBox 'made-late' of SceneWithABoxParentsRect",
        ):
            list(cleanup)

        assert game_input.current_scenario() == game_input.scenario

    def test_a_cleanup_that_failed_before_letting_go_is_the_one_to_blame(self, game_input):
        """The box held the focus throughout, though a second cleanup would let go of it."""
        scene = scene_with_a_box(scene_class=CleanupFailsOnceScene, name='never-let-go')
        scene.boxes[0].activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        scene.scene_manager.switch_to_scene(TakeoverScene())
        with pytest.raises(RuntimeError, match='planted: the first cleanup'):
            scene.scene_manager.switch_to_scene(Scene())

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert "still held after its scene cleaned up: InputBox 'never-let-go' of Clean" in str(
            raised.value
        )
        assert 'taken after' not in str(raised.value)
        assert game_input.current_scenario() == game_input.scenario

    def test_a_forgotten_box_that_gains_the_focus_again_was_still_forgotten(self, game_input):
        """It never let go in between, so nothing was taken."""
        scene = scene_with_a_box(scene_class=ForgetfulScene, name='held-throughout')
        scene.boxes[0].activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)
        scene.boxes[0].activate()

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert 'still held after its scene cleaned up' in str(raised.value)
        assert 'taken after' not in str(raised.value)

    def test_a_gone_scene_is_not_cleaned_up_a_second_time(self, game_input):
        """No game does it, and a cleanup that can run only once would raise over the report."""
        scene = scene_with_a_box(scene_class=CleanupFailsTwiceScene, name='late-box')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)
        scene.boxes[0].activate()

        with pytest.raises(InputFocusLeftHeldError, match=r"InputBox 'late-box' of Cleanup"):
            list(cleanup)

        assert scene.cleanups_run == 1
        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario

    def test_a_failing_cleanup_and_the_focus_it_left_are_both_shown(self, game_input):
        """One scene's cleanup raises as the test ends: the report still comes, over it."""
        late = scene_with_a_box(scene_class=CarefulScene, name='late-box')
        failing = scene_with_a_box(scene_class=CleanupAlwaysFailsScene, name='failing-box')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        late.boxes[0].activate()
        failing.boxes[0].activate()

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert "InputBox 'late-box' of CarefulScene" in str(raised.value)
        assert "InputBox 'failing-box' of CleanupAlwaysFailsScene" in str(raised.value)
        assert repr(raised.value.__context__) == "RuntimeError('planted: failing-box')"
        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario

    def test_every_failing_cleanup_is_shown(self, game_input):
        for name in ('first', 'second'):
            scene = CleanupAlwaysFailsScene()
            scene.boxes = [InputBox(x=1, y=1, width=50, height=20, name=name, parent=scene)]
            scene.boxes[0].activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        second = required(raised.value.__context__, what="the second scene's error")
        assert str(second) == 'planted: second'
        assert str(second.__context__) == 'planted: first'
        assert held_input_focus_names() == []

    def test_a_cleanup_that_fails_after_letting_go_fails_the_test_itself(self, game_input):
        scene = scene_with_a_box(scene_class=CarefulScene, name='let-go')
        scene.boxes[0].activate()

        def let_go_then_fail():
            scene.boxes[0].deactivate()
            message = 'planted: after letting go'
            raise RuntimeError(message)

        scene.cleanup = let_go_then_fail
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        with pytest.raises(RuntimeError, match='planted: after letting go'):
            list(cleanup)

        assert game_input.current_scenario() == game_input.scenario

    def test_a_cleanup_that_forgets_after_a_failed_switch_is_told_so(self, game_input):
        """The scene is still active, so it is cleaned up again: that cleanup forgot the box."""
        scene = scene_with_a_box(scene_class=ForgetfulScene, name='forgotten-box')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        failed_switch_from(scene=scene)
        scene.boxes[0].activate()

        with pytest.raises(InputFocusLeftHeldError) as raised:
            list(cleanup)

        assert "still held after its scene cleaned up: InputBox 'forgotten-box' of Forg" in str(
            raised.value
        )
        assert 'taken after' not in str(raised.value)

    def test_a_scene_still_active_after_a_failed_switch_may_hold_the_focus(self, game_input):
        """It was cleaned up, but it is still the active one: the next switch cleans it up again."""
        scene = scene_with_a_box(scene_class=CarefulScene, name='still-active')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        failed_switch_from(scene=scene)
        scene.boxes[0].activate()

        assert list(cleanup) == []

        assert game_input.current_scenario() == game_input.scenario
        # Why it may: what the game does next lets go of it
        scene.boxes[0].activate()
        scene.scene_manager.switch_to_scene(None)
        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario

    @pytest.mark.parametrize('ways_back', ['failed-switch', 'made-active-by-the-test'])
    def test_a_scene_paused_after_an_earlier_cleanup_may_hold_the_focus(
        self, game_input, ways_back
    ):
        """Waiting behind a takeover, it is cleaned up when it is left, whatever came before."""
        scene = scene_with_a_box(scene_class=CarefulScene, name='paused-later')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        if ways_back == 'failed-switch':
            failed_switch_from(scene=scene)
        else:
            switched_away_from(scene=scene)
            scene.scene_manager.active_scene = scene
        scene.boxes[0].activate()
        scene.scene_manager.switch_to_scene(TakeoverScene())
        assert scene.input_focus_holds_at_cleanup is None

        assert list(cleanup) == []

        assert game_input.current_scenario() == game_input.scenario

    def test_a_stand_in_scene_made_from_the_class_is_read_like_a_scene(self, game_input, mocker):
        """A spec mock knows no instance attribute, and answers any class one with a mock."""
        stand_in = mocker.Mock(spec=Scene)
        widget = Widget()
        widget.parent = stand_in
        gain_input_focus(holder=widget, delay=200)
        stand_in.cleanup.side_effect = lambda: release_input_focus(holder=widget)
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)

        assert list(cleanup) == []

        stand_in.cleanup.assert_called_once_with()
        assert game_input.current_scenario() == game_input.scenario

    def test_a_scene_set_up_again_may_hold_the_focus(self, game_input):
        """A dialog reopened, a scene returned to: its own cleanup lets go, as before."""
        scene = scene_with_a_box(scene_class=CarefulScene, name='reopened')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)
        scene.scene_manager.switch_to_scene(scene)
        scene.boxes[0].activate()

        assert list(cleanup) == []

        assert scene.cleanups_run == 2
        assert game_input.current_scenario() == game_input.scenario

    def test_a_scene_set_up_again_then_paused_may_hold_the_focus(self, game_input):
        """Its earlier cleanup no longer counts, although it is not the active scene now."""
        scene = scene_with_a_box(scene_class=CarefulScene, name='reopened-then-paused')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)
        scene.scene_manager.switch_to_scene(scene)
        scene.boxes[0].activate()
        scene.scene_manager.switch_to_scene(TakeoverScene())

        assert list(cleanup) == []

        assert game_input.current_scenario() == game_input.scenario

    def test_a_real_dialogs_box_taking_the_focus_back_after_the_hand_back_fails(self, game_input):
        """What the click on Cancel once did: its mouse-up focused the box of the dialog it left."""
        game = Scene()
        game.scene_manager.switch_to_scene(game)
        dialog_scene = InputConfirmationDialogScene(previous_scene=game)
        game.scene_manager.switch_to_scene(dialog_scene)
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        dialog_scene.dismiss()
        game.scene_manager.switch_to_scene(game)
        dialog_scene.dialog.input_box.activate()

        with pytest.raises(
            InputFocusLeftHeldError, match=r'taken after .*: InputBox .* of InputConfirmationDialog'
        ):
            list(cleanup)

        assert game_input.current_scenario() == game_input.scenario

    def test_a_scene_made_active_again_by_the_test_may_hold_the_focus(self, game_input):
        scene = scene_with_a_box(scene_class=CarefulScene, name='made-active')
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        switched_away_from(scene=scene)
        scene.scene_manager.active_scene = scene
        scene.boxes[0].activate()

        assert list(cleanup) == []

        assert game_input.current_scenario() == game_input.scenario

    def test_a_scene_waiting_behind_a_pause_screen_may_hold_the_focus(self, game_input):
        """It is not active, but it was never cleaned up and comes back with no setup."""
        scene = scene_with_a_box(scene_class=CarefulScene, name='waiting')
        scene.boxes[0].activate()
        cleanup = widgets_let_go_of_the_focus()
        next(cleanup)
        scene.scene_manager.switch_to_scene(TakeoverScene())

        assert list(cleanup) == []

        assert scene.cleanups_run == 1
        assert game_input.current_scenario() == game_input.scenario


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


STUB_MODULE_HANDLE = 0x7FF8_0000_0000


def kernel32_stub(*, loaded: dict[str, str], file_name_call_fails: bool = False):
    """Return kernel32 as its contract has it, for the Windows lookup (runs on every platform).

    ``GetModuleHandleW(name)`` returns the loaded module's handle, 0 (NULL) when no module of that
    name is loaded; ``GetModuleFileNameW(handle, buffer, size)`` writes the module's path into the
    wide-character buffer and returns the length copied, 0 on failure
    (Microsoft's libloaderapi.h documentation: GetModuleHandleW and GetModuleFileNameW).

    Returns:
        A namespace with the two calls, and ``names_asked`` (what ``GetModuleHandleW`` was given).
    """
    names_asked: list[str] = []

    def get_module_handle(name):
        names_asked.append(name)
        return STUB_MODULE_HANDLE if name in loaded else 0

    def get_module_file_name(handle, buffer, size):
        if file_name_call_fails or handle != STUB_MODULE_HANDLE or size < 1:
            return 0
        copied = next(iter(loaded.values()))[: size - 1]
        buffer.value = copied
        return len(copied)

    return types.SimpleNamespace(
        GetModuleHandleW=get_module_handle,
        GetModuleFileNameW=get_module_file_name,
        names_asked=names_asked,
    )


class TestTheWindowsLookup:
    """Windows ships ``pygame/SDL2.dll`` beside the extension modules (the cp315 win_amd64 wheel).

    The loaded one is asked of kernel32, as the Linux and macOS routes ask the loader.
    """

    def test_the_loaded_module_is_found_by_its_handle(self, tmp_path):
        dll = tmp_path / 'pygame' / 'SDL2.dll'
        dll.parent.mkdir()
        dll.write_bytes(b'')
        kernel32 = kernel32_stub(loaded={'SDL2.dll': str(dll)})

        assert windows_loaded_sdl_library(kernel32=kernel32) == dll
        assert kernel32.names_asked == ['SDL2.dll']

    def test_no_loaded_module_is_none(self):
        assert windows_loaded_sdl_library(kernel32=kernel32_stub(loaded={})) is None

    def test_a_failing_file_name_call_is_none(self, tmp_path):
        kernel32 = kernel32_stub(
            loaded={'SDL2.dll': str(tmp_path / 'SDL2.dll')}, file_name_call_fails=True
        )

        assert windows_loaded_sdl_library(kernel32=kernel32) is None

    def test_kernel32_is_asked_for_only_on_windows(self, mocker):
        mocker.patch.object(sdl_text_input_probe.sys, 'platform', 'linux')

        with pytest.raises(SdlProbeError, match='Windows only'):
            sdl_text_input_probe.windows_kernel32()

    def test_loaded_sdl_library_uses_it_on_windows(self, mocker, tmp_path):
        dll = tmp_path / 'SDL2.dll'
        dll.write_bytes(b'')
        mocker.patch.object(sdl_text_input_probe.sys, 'platform', 'win32')
        mocker.patch.object(
            sdl_text_input_probe,
            'windows_kernel32',
            return_value=kernel32_stub(loaded={'SDL2.dll': str(dll)}),
        )

        assert loaded_sdl_library() == dll


class TestTheProbeFindsSdl:
    """The probe finds the SDL pygame-ce loaded, on every platform's wheel layout."""

    def test_the_loaded_library_is_found_and_answers_a_known_start_and_stop(self):
        library = loaded_sdl_library()

        assert library is not None
        assert library.is_file()
        assert sdl_text_input_probe.SDL_LIBRARY_NAME.match(library.name)
        if probe_skip_reason() is None:
            pygame.key.stop_text_input()
            try:
                assert sdl_text_input_is_active() is False
            finally:
                pygame.key.start_text_input()
            assert sdl_text_input_is_active() is True

    @pytest.mark.parametrize(
        ('folder', 'name'),
        [
            ('pygame/.dylibs', 'libSDL2-2.0.0.dylib'),
            ('pygame.libs', 'libSDL2-2-1a2b3c4d.so.0.3200.10'),
            ('pygame_ce.libs', 'libSDL2-2-1a2b3c4d.so.0.3200.10'),
            ('pygame', 'SDL2.dll'),
        ],
        ids=['macos', 'linux-pygame-libs', 'linux-pygame-ce-libs', 'windows'],
    )
    def test_each_wheel_layout_is_searched(self, tmp_path, folder, name):
        package = tmp_path / 'pygame'
        package.mkdir(exist_ok=True)
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        for decoy in ('libSDL2_mixer-2.0.0.dylib', 'libSDL2_ttf-2-aa.so.0', 'SDL2_image.dll'):
            (tmp_path / folder / decoy).write_bytes(b'')
        (tmp_path / folder / name).write_bytes(b'')

        assert sdl_library_in_wheel_folders(package=package) == tmp_path / folder / name

    def test_not_found_fails_and_never_skips(self, mocker, monkeypatch):
        mocker.patch.object(sdl_text_input_probe, 'loaded_sdl_library', return_value=None)
        mocker.patch.object(sdl_text_input_probe, 'sdl_library_in_wheel_folders', return_value=None)
        monkeypatch.delenv(SKIP_ENVIRONMENT_VARIABLE, raising=False)
        sdl_text_input_probe.text_input_function_cache_clear()

        with pytest.raises(SdlProbeError, match='SDL library'):
            sdl_text_input_is_active()

    def test_the_library_is_looked_for_once_per_process(self, mocker):
        sdl_text_input_probe.text_input_function_cache_clear()
        looked = mocker.spy(sdl_text_input_probe, 'loaded_sdl_library')

        first = sdl_text_input_is_active()
        second = sdl_text_input_is_active()

        assert first is second is True
        assert looked.call_count == 1

    def test_the_explicit_flag_is_the_only_skip(self, mocker, monkeypatch):
        mocker.patch.object(sdl_text_input_probe, 'loaded_sdl_library', return_value=None)
        mocker.patch.object(sdl_text_input_probe, 'sdl_library_in_wheel_folders', return_value=None)
        monkeypatch.setenv(SKIP_ENVIRONMENT_VARIABLE, 'a platform with no wheel SDL')

        assert probe_skip_reason() == 'a platform with no wheel SDL'
        assert sdl_text_input_is_active() is None


class TestTheTrackingIsSdlsRealState:
    """The engine's tracked text input state equals ``SDL_IsTextInputActive`` (a ctypes probe).

    The probe reads the SDL library the process loaded (tests/sdl_text_input_probe.py). Not
    finding it fails; the only skip is the explicit environment flag, with its reason.
    """

    @pytest.fixture(autouse=True)
    def sdl_can_be_asked(self):
        """Skip only on the explicit flag; else present a frame, so the native driver runs these."""
        reason = probe_skip_reason()
        if reason is not None:
            pytest.skip(reason)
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
