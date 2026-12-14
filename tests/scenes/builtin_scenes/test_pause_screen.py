"""Tests for the Pause Screen functionality.

Real scenes (a gameplay scene that pauses as PaddleSlap does, and the real PauseScene) run on
the real SceneManager and draw onto the real display. The gameplay scene is a stand-in, so the
engine's tests import no game; it runs on the real harness engine (GoldenTraceEngine), installed as
GameEngine.start() installs a game, so PauseScene reads the engine's own options and running game.
"""

import logging
import re
from typing import TYPE_CHECKING, Any, Self, override

import pygame
import pytest

from glitchygames import events
from glitchygames.checks import MissingValueError, required
from glitchygames.input import ActionMap
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
)
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sprites import Sprite
from glitchygames.testing.keys import qwerty_scancode
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK, install_stand_in_devices
from tests.world.test_frame_integration import step

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from glitchygames.events.base import (
        ControllerAxisEvent,
        ControllerButtonEvent,
        JoyAxisEvent,
        JoyButtonEvent,
        JoyHatEvent,
        KeyEvent,
    )

LOG = logging.getLogger(__name__)

# The stand-in game's background: not black, so the paused game's screenshot, the overlay and
# the display comparison show something the game drew
GAME_BACKGROUND_COLOR = (32, 96, 160)


class Game(Scene):
    """A stand-in gameplay scene that pauses on the release of SPACE, as PaddleSlap does.

    PaddleSlap binds its ``pause`` action to SPACE's scancode and calls the engine's
    ``Scene.pause`` when that action is just released
    (src/games/paddleslap/src/paddleslap/__init__.py:967-968, 1083-1084); other keys go to the
    base scene.
    """

    NAME = 'Pausing Game'
    VERSION = '1.0'

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Bind the pause action to SPACE and fill the background with a color."""
        super().__init__(options=options)
        self.background_color = GAME_BACKGROUND_COLOR
        self.pause_actions = ActionMap(input_mode='auto')
        self.pause_actions.bind('pause', scancode=pygame.KSCAN_SPACE)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Feed the press to the pause action map."""
        self.pause_actions.handle_event(event)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Feed the release to the pause action map, and pause when SPACE is released."""
        self.pause_actions.handle_event(event)
        if self.pause_actions.just_released('pause'):
            self.pause()
        elif self.pause_actions.get_action(event) is None:
            super().on_key_up_event(event)


# The harness engine's command line: a small window, quiet logs
ENGINE_ARGUMENTS = ['--windowed', '--resolution', '64x48', '--log-level', 'warning']


@pytest.fixture(autouse=True)
def isolated_scene_manager(mocker, tmp_path):
    """Give each test a fresh SceneManager and its own save directory.

    Any save store a scene opens goes to a temporary directory, never the user's.

    Yields:
        SceneManager: The fresh scene manager.

    """
    mocker.patch(
        'glitchygames.state.manager.get_save_directory',
        side_effect=lambda app_name: tmp_path / app_name,
    )
    yield GoldenTraceSceneManager.install()
    GoldenTraceSceneManager.uninstall()
    pygame.event.clear(eventtype=pygame.QUIT)


def _start_game(
    scene_manager: SceneManager, *, game_class: type[Game] = Game
) -> tuple[GoldenTraceEngine, Game]:
    """Start the game on the harness engine, as GameEngine.start() does: its scene is active.

    Args:
        scene_manager: The test's scene manager.
        game_class: The game's scene class (Game, or a subclass).

    Returns:
        tuple[GoldenTraceEngine, Game]: The engine and its running game's scene.

    """
    with command_line(ENGINE_ARGUMENTS):
        engine = GoldenTraceEngine(game=game_class)
    engine.install_game(scene_class=game_class)
    game = scene_manager.active_scene
    assert isinstance(game, Game)
    return engine, game


def _switch_to_the_pause_scene(scene_manager: SceneManager) -> PauseScene:
    """Switch from the active scene to a new pause scene, which then has it as the paused one.

    Returns:
        PauseScene: The active pause scene, set up.

    """
    scene_manager.switch_to_scene(PauseScene())
    pause_scene = scene_manager.active_scene
    assert isinstance(pause_scene, PauseScene)
    return pause_scene


def _key_event(*, event_type: int, key: int) -> events.KeyEvent:
    """Return a real key event for the key, with its US QWERTY scancode.

    Returns:
        events.HashableEvent: The KEYDOWN or KEYUP event.

    """
    return events.KeyEvent(
        event_type, key=key, scancode=qwerty_scancode(key=key), mod=pygame.KMOD_NONE
    )


# A gamepad's two event layers (glitchygames/input/input_devices.py, rule 1): a mapped pad's
# buttons arrive as controller events, any other device's (or every device's in joystick mode)
# as joystick events, by the same button numbers
GAMEPAD_LAYERS = ('controller', 'joystick')


def _gamepad_button(scene: Scene, *, layer: str, button: int, pressed: bool) -> None:
    """Give the scene a real button press or release from a gamepad on one event layer."""
    if layer == 'controller':
        event_type = pygame.CONTROLLERBUTTONDOWN if pressed else pygame.CONTROLLERBUTTONUP
        controller_event = events.ControllerButtonEvent(event_type, instance_id=0, button=button)
        if pressed:
            scene.on_controller_button_down_event(controller_event)
        else:
            scene.on_controller_button_up_event(controller_event)
        return
    event_type = pygame.JOYBUTTONDOWN if pressed else pygame.JOYBUTTONUP
    joystick_event = events.JoyButtonEvent(event_type, instance_id=0, joy=0, button=button)
    if pressed:
        scene.on_joy_button_down_event(joystick_event)
    else:
        scene.on_joy_button_up_event(joystick_event)


def _press_and_release(scene: Scene, key: int) -> None:
    """Send a key-down then a key-up of the key to the scene."""
    scene.on_key_down_event(_key_event(event_type=pygame.KEYDOWN, key=key))
    scene.on_key_up_event(_key_event(event_type=pygame.KEYUP, key=key))


def _draw_the_active_scene(scene_manager: SceneManager) -> None:
    """Draw the active scene's frame on the display, as the next frame of the loop would.

    The test display rule (tests/display_canvas.py): a switch leaves only the scene's (black)
    background on the display; drawing the frame makes the test end on what the scene shows.
    """
    scene = scene_manager.active_scene
    assert scene is not None
    display = pygame.display.get_surface()
    assert display is not None
    scene.update()
    scene.render(display)


def _paused_game(scene_manager: SceneManager) -> tuple[Game, PauseScene]:
    """Start the game, pause it with SPACE and switch to the pause scene, as the loop would.

    Returns:
        tuple[Game, PauseScene]: The paused game and the active pause scene.

    """
    _engine, game = _start_game(scene_manager)
    _press_and_release(game, pygame.K_SPACE)
    assert isinstance(game.next_scene, PauseScene), 'Expected the pause scene to be requested'
    scene_manager.switch_to_scene(game.next_scene)
    pause_scene = scene_manager.active_scene
    assert isinstance(pause_scene, PauseScene)
    return game, pause_scene


class TestPauseScreen:
    """Test the Pause Screen functionality."""

    @pytest.mark.draws_frames
    def test_pause_screen_triggered_on_spacebar(self, isolated_scene_manager):
        """SPACE pressed and released during gameplay requests the pause scene."""
        _engine, game = _start_game(isolated_scene_manager)
        assert isolated_scene_manager.active_scene is game

        _press_and_release(game, pygame.K_SPACE)

        # The pause is requested for the end of the frame (after rendering), not switched mid-frame
        assert isinstance(game.next_scene, PauseScene), 'Expected the pause scene to be requested'
        assert isolated_scene_manager.active_scene is game
        _draw_the_active_scene(isolated_scene_manager)
        LOG.info('Pause screen condition properly detected')

    @pytest.mark.draws_frames
    def test_pause_screen_resume_on_spacebar(self, isolated_scene_manager):
        """SPACE pressed and released on the pause screen switches back to the paused game."""
        game, pause_scene = _paused_game(isolated_scene_manager)
        assert isolated_scene_manager.previous_scene is game

        _press_and_release(pause_scene, pygame.K_SPACE)

        assert isolated_scene_manager.active_scene is game, 'Expected the game to resume'
        _draw_the_active_scene(isolated_scene_manager)
        LOG.info('Pause screen resume properly detected')

    @pytest.mark.draws_frames
    def test_pause_screen_reads_the_engine_through_its_scene_manager(self, isolated_scene_manager):
        """The pause scene finds the engine on its scene manager and shows the running game."""
        engine, game = _start_game(isolated_scene_manager)

        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)

        assert pause_scene.scene_manager.game_engine is engine
        assert engine.running_game.instance is game
        assert pause_scene.overlay is not None  # setup() ran and built the overlay
        _draw_the_active_scene(isolated_scene_manager)
        LOG.info('Pause screen gets game engine reference properly')


class TestPauseScreenIntegration:
    """Test Pause Screen integration with the main game."""

    @pytest.mark.draws_frames
    def test_pause_resume_cycle(self, isolated_scene_manager):
        """Pause, draw the pause screen on the display, then resume the same game."""
        game, pause_scene = _paused_game(isolated_scene_manager)
        display = required(pygame.display.get_surface(), what='the display')
        assert pause_scene.overlay is not None
        assert pause_scene.overlay.rect.size == display.get_size()

        pause_scene.update()
        pause_scene.render(display)

        # The display shows exactly the overlay (the dimmed game with PAUSED on it)
        assert pygame.image.tobytes(display, 'RGB') == pygame.image.tobytes(
            pause_scene.overlay.image, 'RGB'
        )
        # The paused game stays the scene the debug overlay inspects
        assert pause_scene.debug_subject is game

        _press_and_release(pause_scene, pygame.K_SPACE)

        assert isolated_scene_manager.active_scene is game, 'Expected resume to work'
        _draw_the_active_scene(isolated_scene_manager)
        LOG.info('Complete pause/resume cycle works properly')


class TestPauseSceneBehaviour:
    """The pause scene's own setup fallback, key handling and focus auto-resume."""

    @pytest.mark.expected_log(
        'WARNING', 'game.scenes', 'No previous scene found - this should not happen!'
    )
    @pytest.mark.draws_frames
    def test_setup_without_a_previous_scene_warns_and_uses_a_black_backdrop(
        self, isolated_scene_manager, caplog
    ):
        """With nothing paused, setup warns and still builds an overlay of the screen's size.

        A real pause always has the paused game as the previous scene; the game's own switch had
        none before it, so setting the pause scene up straight after the start reaches the fallback.
        """
        _start_game(isolated_scene_manager)
        pause_scene = PauseScene()
        with caplog.at_level(logging.WARNING):
            isolated_scene_manager._setup_new_scene(pause_scene)

        assert 'No previous scene found' in caplog.text
        assert pause_scene.overlay is not None
        assert pause_scene.overlay in pause_scene.all_sprites
        assert (
            pause_scene.overlay.rect.size
            == required(pygame.display.get_surface(), what='the display').get_size()
        )
        # Nothing was paused, so the debug overlay inspects the pause scene itself
        assert pause_scene.debug_subject is pause_scene
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'WARNING', 'game.scenes', 'No previous scene found - this should not happen!'
    )
    @pytest.mark.expected_log('WARNING', 'game.scenes', 'No paused scene found to unpause')
    def test_unpausing_with_nothing_paused_warns_and_stays(self, isolated_scene_manager):
        """SPACE on a pause scene with nothing paused warns and switches nowhere (#333).

        Set up straight after the game's start, as the fallback test above is, the pause scene
        has no paused scene to hand the unpause to.
        """
        _engine, game = _start_game(isolated_scene_manager)
        pause_scene = PauseScene()
        isolated_scene_manager._setup_new_scene(pause_scene)

        _press_and_release(pause_scene, pygame.K_SPACE)

        assert isolated_scene_manager.active_scene is game
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_setup_without_a_game_engine_stops(self, isolated_scene_manager):
        """The pause overlay shows the running game, which only a game engine knows.

        A pause screen runs only inside a running game, so a missing engine is a bug.
        """
        _start_game(isolated_scene_manager)
        isolated_scene_manager.game_engine = None

        with pytest.raises(
            MissingValueError, match=f'^{re.escape("the scene manager's game engine is missing")}$'
        ):
            isolated_scene_manager.switch_to_scene(PauseScene())

    @pytest.mark.draws_frames
    def test_escape_quits(self, isolated_scene_manager):
        """ESC on the pause screen quits: the scene manager posts QUIT to the real queue."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)

        pause_scene.on_key_down_event(_key_event(event_type=pygame.KEYDOWN, key=pygame.K_ESCAPE))

        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_other_key_down_goes_to_the_base_scene(self, isolated_scene_manager):
        """A key other than SPACE or ESC (here Q) reaches the base scene: no quit on the press.

        The base scene quits on Q's release (BUGS.md #203: its press set a dead flag).
        """
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)

        pause_scene.on_key_down_event(_key_event(event_type=pygame.KEYDOWN, key=pygame.K_q))

        assert pygame.event.get(eventtype=pygame.QUIT) == []
        assert pause_scene._space_pressed is False
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_space_release_after_press_resumes_the_paused_scene(self, isolated_scene_manager):
        """SPACE down then up switches back to the scene that was paused."""
        _engine, paused_game = _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)

        _press_and_release(pause_scene, pygame.K_SPACE)

        assert isolated_scene_manager.active_scene is paused_game
        assert pause_scene._space_pressed is False

    @pytest.mark.draws_frames
    def test_space_release_without_a_press_does_not_resume(self, isolated_scene_manager):
        """A SPACE release whose press the pause scene never saw does not resume."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)

        pause_scene.on_key_up_event(_key_event(event_type=pygame.KEYUP, key=pygame.K_SPACE))

        assert isolated_scene_manager.active_scene is pause_scene
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_focus_gained_right_after_pausing_does_not_resume(self, isolated_scene_manager):
        """The focus pair the scene switch itself causes (within 0.5 s) is ignored."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pause_scene.dt_timer = 0.5

        pause_scene.on_window_focus_gained_event(events.WindowEvent(pygame.WINDOWFOCUSGAINED))

        assert isolated_scene_manager.active_scene is pause_scene
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_focus_gained_later_resumes_the_paused_scene(self, isolated_scene_manager):
        """Regaining window focus more than 0.5 s after pausing resumes the game."""
        _engine, paused_game = _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pause_scene.dt_timer = 0.51

        pause_scene.on_window_focus_gained_event(events.WindowEvent(pygame.WINDOWFOCUSGAINED))

        assert isolated_scene_manager.active_scene is paused_game


class TestPauseSceneGamepad:
    """A gamepad resumes or quits from the pause screen (BUGS.md #209 item 10)."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('layer', GAMEPAD_LAYERS)
    @pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_START, pygame.CONTROLLER_BUTTON_A])
    def test_start_or_a_released_after_its_press_resumes(
        self, isolated_scene_manager, layer, button
    ):
        """Start or A, pressed and released on the pause screen, resumes the paused game."""
        _engine, paused_game = _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)

        _gamepad_button(pause_scene, layer=layer, button=button, pressed=True)
        assert isolated_scene_manager.active_scene is pause_scene
        _gamepad_button(pause_scene, layer=layer, button=button, pressed=False)

        assert isolated_scene_manager.active_scene is paused_game

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('layer', GAMEPAD_LAYERS)
    def test_a_release_whose_press_came_before_the_pause_does_not_resume(
        self, isolated_scene_manager, layer
    ):
        """The release of the Start press that paused the game must not resume it at once."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)

        _gamepad_button(
            pause_scene, layer=layer, button=pygame.CONTROLLER_BUTTON_START, pressed=False
        )

        assert isolated_scene_manager.active_scene is pause_scene
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('layer', GAMEPAD_LAYERS)
    @pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_B, pygame.CONTROLLER_BUTTON_BACK])
    def test_b_or_back_quits(self, isolated_scene_manager, layer, button):
        """B or Back quits on its press, as ESC does: one QUIT event."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)

        _gamepad_button(pause_scene, layer=layer, button=button, pressed=True)

        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('layer', GAMEPAD_LAYERS)
    def test_another_button_does_nothing(self, isolated_scene_manager, layer):
        """Any other button neither resumes nor quits."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)

        _gamepad_button(pause_scene, layer=layer, button=pygame.CONTROLLER_BUTTON_X, pressed=True)
        _gamepad_button(pause_scene, layer=layer, button=pygame.CONTROLLER_BUTTON_X, pressed=False)

        assert isolated_scene_manager.active_scene is pause_scene
        assert pygame.event.get(eventtype=pygame.QUIT) == []
        _draw_the_active_scene(isolated_scene_manager)


class LifecycleGame(Game):
    """A game that counts each time the engine sets it up, loads it and cleans it up."""

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Start with nothing counted."""
        super().__init__(options=options)
        self.calls: list[str] = []

    @override
    def setup(self: Self) -> None:
        """Count a setup, and add a sprite as a game does."""
        super().setup()
        self.calls.append('setup')
        Sprite(x=10, y=10, width=8, height=8, groups=self.all_sprites)

    @override
    def load_resources(self: Self) -> None:
        """Count a load."""
        self.calls.append('load_resources')

    @override
    def cleanup(self: Self) -> None:
        """Count a cleanup."""
        super().cleanup()
        self.calls.append('cleanup')


ENTERED = ['setup', 'load_resources']


class TestAPausedSceneStaysSetUp:
    """Pausing is not leaving: setup() and cleanup() run once in a scene's life."""

    @staticmethod
    def _entered(scene_manager: SceneManager) -> LifecycleGame:
        # The real harness engine, started as GameEngine.start() does: its scene is active
        with command_line(ENGINE_ARGUMENTS):
            engine = GoldenTraceEngine(game=LifecycleGame)
        engine.install_game(scene_class=LifecycleGame)
        game = scene_manager.active_scene
        assert isinstance(game, LifecycleGame)
        return game

    @staticmethod
    def _pause(scene_manager: SceneManager, game: Scene) -> PauseScene:
        game.pause()
        scene_manager._switch_to_requested_scene()
        pause_scene = scene_manager.active_scene
        assert isinstance(pause_scene, PauseScene)
        return pause_scene

    @pytest.mark.draws_frames
    def test_pausing_and_unpausing_twice_neither_cleans_up_nor_sets_up_again(
        self, isolated_scene_manager
    ):
        game = self._entered(isolated_scene_manager)
        sprites = game.all_sprites.sprites()
        for _ in range(2):
            self._pause(isolated_scene_manager, game)
            assert game.calls == ENTERED
            game.unpause()
            assert isolated_scene_manager.active_scene is game
            assert game.calls == ENTERED
        assert game.all_sprites.sprites() == sprites
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_quitting_while_paused_cleans_up_the_paused_scene_once(
        self, isolated_scene_manager, mocker
    ):
        game = self._entered(isolated_scene_manager)
        pause_scene = self._pause(isolated_scene_manager, game)
        pause_cleanup = mocker.spy(pause_scene, 'cleanup')
        _draw_the_active_scene(isolated_scene_manager)
        isolated_scene_manager.terminate()
        assert game.calls == [*ENTERED, 'cleanup']
        pause_cleanup.assert_called_once_with()

    @pytest.mark.draws_frames
    def test_a_paused_scene_is_cleaned_up_once_even_if_the_pause_screen_fails_to(
        self, isolated_scene_manager, mocker
    ):
        game = self._entered(isolated_scene_manager)
        pause_scene = self._pause(isolated_scene_manager, game)
        mocker.patch.object(pause_scene, 'cleanup', side_effect=RuntimeError('pause cleanup'))
        _draw_the_active_scene(isolated_scene_manager)
        with pytest.raises(RuntimeError, match='pause cleanup'):
            isolated_scene_manager.switch_to_scene(None)
        assert game.calls == [*ENTERED, 'cleanup']

    def test_leaving_the_pause_screen_for_another_scene_cleans_up_the_paused_one_once(
        self, isolated_scene_manager
    ):
        game = self._entered(isolated_scene_manager)
        self._pause(isolated_scene_manager, game)
        isolated_scene_manager.switch_to_scene(Scene())
        assert game.calls == [*ENTERED, 'cleanup']
        isolated_scene_manager.switch_to_scene(Scene())
        assert game.calls == [*ENTERED, 'cleanup']
        _draw_the_active_scene(isolated_scene_manager)

    def test_a_transition_from_the_pause_screen_cleans_up_the_paused_scene_once(
        self, isolated_scene_manager, mocker
    ):
        game = self._entered(isolated_scene_manager)
        self._pause(isolated_scene_manager, game)
        isolated_scene_manager._start_transition(Scene(), mocker.Mock())
        assert game.calls == [*ENTERED, 'cleanup']
        isolated_scene_manager._active_transition = None
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_a_transition_back_to_the_paused_scene_unpauses_it(
        self, isolated_scene_manager, mocker
    ):
        game = self._entered(isolated_scene_manager)
        self._pause(isolated_scene_manager, game)
        isolated_scene_manager._start_transition(game, mocker.Mock())
        isolated_scene_manager._active_transition = None
        assert isolated_scene_manager.active_scene is game
        assert game.calls == ENTERED
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_a_pause_screen_over_a_pause_screen_keeps_the_game_paused(self, isolated_scene_manager):
        game = self._entered(isolated_scene_manager)
        self._pause(isolated_scene_manager, game)
        isolated_scene_manager.switch_to_scene(PauseScene())
        assert game.calls == ENTERED
        game.unpause()
        assert isolated_scene_manager.active_scene is game
        assert game.calls == ENTERED
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_a_scene_left_without_a_pause_is_cleaned_up_and_set_up_again(
        self, isolated_scene_manager
    ):
        game = self._entered(isolated_scene_manager)
        isolated_scene_manager.switch_to_scene(Scene())
        isolated_scene_manager.switch_to_scene(game)
        assert game.calls == [*ENTERED, 'cleanup', *ENTERED]
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_unpausing_forgets_key_presses_and_starts_the_frame_time_again(
        self, isolated_scene_manager, mocker
    ):
        game = self._entered(isolated_scene_manager)
        self._pause(isolated_scene_manager, game)
        forget = mocker.spy(game, 'forget_key_presses')
        game.dt = 0.5
        game.unpause()
        forget.assert_called_once_with()
        assert game.dt == 0.0
        assert isolated_scene_manager.proxies == [isolated_scene_manager, game]
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_the_pause_screen_unpauses_through_the_games_own_unpause(
        self, isolated_scene_manager, mocker
    ):
        game = self._entered(isolated_scene_manager)
        pause_scene = self._pause(isolated_scene_manager, game)
        unpause = mocker.spy(game, 'unpause')
        _press_and_release(pause_scene, pygame.K_SPACE)
        unpause.assert_called_once_with()
        assert isolated_scene_manager.active_scene is game
        _draw_the_active_scene(isolated_scene_manager)


# The held-input game's actions, one per input kind (the key is not SPACE: SPACE pauses and
# resumes, and the joystick button is Y's number: A, B, Start and Back resume or quit the pause)
WALK_ACTION = 'walk'  # A key: RIGHT
FIRE_ACTION = 'fire'  # A joystick-layer button
BLOCK_ACTION = 'block'  # A controller-layer button
MOVE_ACTION = 'move_right'  # A stick's x axis, on either layer
HELD_JOYSTICK_BUTTON = pygame.CONTROLLER_BUTTON_Y
HELD_CONTROLLER_BUTTON = pygame.CONTROLLER_BUTTON_X
MOVE_THRESHOLD = 0.3
STICK_FULL_RIGHT = 1.0
STICK_AT_REST = 0.05  # Inside DEFAULT_DEADZONE (0.15)
CONTROLLER_STICK_FULL_RIGHT = 32767  # A raw SDL controller axis value
CONTROLLER_STICK_AT_REST = 0
HAT_PUSHED_RIGHT = (1, 0)
HAT_CENTERED = (0, 0)
PAUSED_HELD_INPUT_REASON = (
    'The paused scene gets no events while the pause screen is active, and nothing tells it '
    'what changed meanwhile: bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md'
)


class HeldInputGame(Game):
    """A game that keeps held input as games do: an ActionMap fed from its events.

    It pauses on SPACE as ``Game`` does, keeps its hat's position from its events (ActionMap binds
    no hat), and lists every input event it receives (``received``: its type), so a test can
    tell which events reached it while the pause screen was up.
    """

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Bind one action per input kind, with nothing held."""
        super().__init__(options=options)
        self.actions = ActionMap(input_mode='auto')
        self.actions.bind(WALK_ACTION, keyboard=pygame.K_RIGHT)
        self.actions.bind(FIRE_ACTION, joystick_button=HELD_JOYSTICK_BUTTON)
        self.actions.bind(BLOCK_ACTION, controller_layer_button=HELD_CONTROLLER_BUTTON)
        self.actions.bind(
            MOVE_ACTION, controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, MOVE_THRESHOLD)
        )
        self.hat_position = HAT_CENTERED
        self.received: list[int] = []

    def _take(self: Self, event: Any) -> None:
        self.received.append(event.type)
        self.actions.handle_event(event)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Feed the press to both action maps."""
        self._take(event)
        super().on_key_down_event(event)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Feed the release to both action maps (SPACE's pauses)."""
        self._take(event)
        super().on_key_up_event(event)

    @override
    def on_joy_button_down_event(self: Self, event: JoyButtonEvent) -> None:
        """Feed the press to the ActionMap."""
        self._take(event)

    @override
    def on_joy_button_up_event(self: Self, event: JoyButtonEvent) -> None:
        """Feed the release to the ActionMap."""
        self._take(event)

    @override
    def on_controller_button_down_event(self: Self, event: ControllerButtonEvent) -> None:
        """Feed the press to the ActionMap."""
        self._take(event)

    @override
    def on_controller_button_up_event(self: Self, event: ControllerButtonEvent) -> None:
        """Feed the release to the ActionMap."""
        self._take(event)

    @override
    def on_joy_axis_motion_event(self: Self, event: JoyAxisEvent) -> None:
        """Feed the stick's motion to the ActionMap."""
        self._take(event)

    @override
    def on_controller_axis_motion_event(self: Self, event: ControllerAxisEvent) -> None:
        """Feed the stick's motion to the ActionMap."""
        self._take(event)

    @override
    def on_joy_hat_motion_event(self: Self, event: JoyHatEvent) -> None:
        """Keep the hat's position."""
        self.received.append(event.type)
        self.hat_position = tuple(event.value)


def _posted_key(*, event_type: int, key: int) -> pygame.event.Event:
    """Return a key press or release to post, as SDL posts it (with its US QWERTY scancode)."""
    return pygame.event.Event(
        event_type, key=key, scancode=qwerty_scancode(key=key), mod=pygame.KMOD_NONE, unicode=''
    )


def _space(event_type: int) -> pygame.event.Event:
    """Return a SPACE press or release to post."""
    return _posted_key(event_type=event_type, key=pygame.K_SPACE)


def _held_game_paused_between(
    scene_manager: GoldenTraceSceneManager,
    *,
    before: pygame.event.Event | None,
    during: Sequence[pygame.event.Event],
    is_pushed: Callable[[HeldInputGame], bool],
) -> HeldInputGame:
    """Run HeldInputGame through the real frame loop: ``before``, a pause with ``during``, resume.

    Every step is a real frame with real posted events: SPACE pauses (the pause screen arrives
    at the end of that frame), ``during`` arrives while the pause screen is active, SPACE
    resumes, and one more frame runs in the game.

    Args:
        scene_manager: The test's scene manager.
        before: The event before the pause (a press, a pushed stick or hat), or None.
        during: The events while the pause screen is up.
        is_pushed: Whether the game holds the input; checked after ``before`` (True after an
            event, False after None), so a broken set-up is told apart from the result.

    Returns:
        The game, resumed, after one frame of its own.

    """
    _engine, game = _start_game(scene_manager, game_class=HeldInputGame)
    assert isinstance(game, HeldInputGame)
    # Plugged in once the game runs: SDL announces each, as it does a hot plug
    install_stand_in_devices(descriptors=[STAND_IN_STICK, STAND_IN_PAD])
    step(
        scene_manager,
        pygame.event.Event(
            pygame.JOYDEVICEADDED,
            device_index=STAND_IN_STICK.device_index,
            guid=STAND_IN_STICK.guid,
        ),
        pygame.event.Event(
            pygame.CONTROLLERDEVICEADDED,
            device_index=STAND_IN_PAD.device_index,
            guid=STAND_IN_PAD.guid,
        ),
    )
    step(scene_manager, *([] if before is None else [before]))
    if is_pushed(game) is (before is None):
        pytest.fail(f'After {before} the game holds the wrong input')
    step(scene_manager, _space(pygame.KEYDOWN), _space(pygame.KEYUP))
    pause_scene = scene_manager.active_scene
    if not isinstance(pause_scene, PauseScene):
        pytest.fail('SPACE never paused the game')
    received_before_the_pause = list(game.received)
    step(scene_manager, *during)
    step(scene_manager, _space(pygame.KEYDOWN))
    step(scene_manager, _space(pygame.KEYUP))
    if scene_manager.active_scene is not game:
        pytest.fail('SPACE never resumed the game')
    # Evidence of where the events went: none of ``during`` reached the paused game
    LOG.info(
        'Events the game received while paused: %s',
        game.received[len(received_before_the_pause) :],
    )
    step(scene_manager)
    _draw_the_active_scene(scene_manager)
    return game


def _joystick_button(event_type: int) -> pygame.event.Event:
    return pygame.event.Event(
        event_type, instance_id=STAND_IN_STICK.instance_id, button=HELD_JOYSTICK_BUTTON
    )


def _controller_button(event_type: int) -> pygame.event.Event:
    return pygame.event.Event(
        event_type, instance_id=STAND_IN_PAD.instance_id, button=HELD_CONTROLLER_BUTTON
    )


def _joystick_stick_x(value: float) -> pygame.event.Event:
    return pygame.event.Event(
        pygame.JOYAXISMOTION,
        instance_id=STAND_IN_STICK.instance_id,
        axis=pygame.CONTROLLER_AXIS_LEFTX,
        value=value,
    )


def _controller_stick_x(value: int) -> pygame.event.Event:
    return pygame.event.Event(
        pygame.CONTROLLERAXISMOTION,
        instance_id=STAND_IN_PAD.instance_id,
        axis=pygame.CONTROLLER_AXIS_LEFTX,
        value=value,
    )


def _hat(position: tuple[int, int]) -> pygame.event.Event:
    return pygame.event.Event(
        pygame.JOYHATMOTION, instance_id=STAND_IN_STICK.instance_id, hat=0, value=position
    )


# Each input kind: its action, its press (or push), its release (or return to rest)
HELD_INPUT_KINDS = [
    pytest.param(
        WALK_ACTION,
        _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT),
        _posted_key(event_type=pygame.KEYUP, key=pygame.K_RIGHT),
        id='key',
    ),
    pytest.param(
        FIRE_ACTION,
        _joystick_button(pygame.JOYBUTTONDOWN),
        _joystick_button(pygame.JOYBUTTONUP),
        id='joystick-button',
    ),
    pytest.param(
        BLOCK_ACTION,
        _controller_button(pygame.CONTROLLERBUTTONDOWN),
        _controller_button(pygame.CONTROLLERBUTTONUP),
        id='controller-button',
    ),
    pytest.param(
        MOVE_ACTION,
        _joystick_stick_x(STICK_FULL_RIGHT),
        _joystick_stick_x(STICK_AT_REST),
        id='joystick-stick',
    ),
    pytest.param(
        MOVE_ACTION,
        _controller_stick_x(CONTROLLER_STICK_FULL_RIGHT),
        _controller_stick_x(CONTROLLER_STICK_AT_REST),
        id='controller-stick',
    ),
]


class TestInputChangedWhileThePauseScreenIsUp:
    """After the pause screen the game's held input is the devices' real state.

    The pause screen takes every event while it is active; the paused game, still set up
    behind it, is handed back as it was. Strict xfails until the bug is fixed
    (bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.xfail(strict=True, raises=AssertionError, reason=PAUSED_HELD_INPUT_REASON)
    @pytest.mark.parametrize(('action', 'pressed', 'released'), HELD_INPUT_KINDS)
    def test_an_action_held_before_and_let_go_during_is_not_held_after(
        self, isolated_scene_manager, action, pressed, released
    ):
        game = _held_game_paused_between(
            isolated_scene_manager,
            before=pressed,
            during=[released],
            is_pushed=lambda game: game.actions.is_held(action),
        )

        assert not game.actions.is_held(action)

    @pytest.mark.draws_frames
    @pytest.mark.xfail(strict=True, raises=AssertionError, reason=PAUSED_HELD_INPUT_REASON)
    def test_a_hat_pushed_before_and_centered_during_is_centered_after(
        self, isolated_scene_manager
    ):
        game = _held_game_paused_between(
            isolated_scene_manager,
            before=_hat(HAT_PUSHED_RIGHT),
            during=[_hat(HAT_CENTERED)],
            is_pushed=lambda game: game.hat_position == HAT_PUSHED_RIGHT,
        )

        assert game.hat_position == HAT_CENTERED

    @pytest.mark.draws_frames
    @pytest.mark.xfail(strict=True, raises=AssertionError, reason=PAUSED_HELD_INPUT_REASON)
    @pytest.mark.parametrize(
        'pushed',
        [
            pytest.param(_joystick_stick_x(STICK_FULL_RIGHT), id='joystick-stick'),
            pytest.param(_controller_stick_x(CONTROLLER_STICK_FULL_RIGHT), id='controller-stick'),
        ],
    )
    def test_a_stick_pushed_during_is_pushed_after(self, isolated_scene_manager, pushed):
        """The playback scope's rule: a stick ends where the player left it."""
        game = _held_game_paused_between(
            isolated_scene_manager,
            before=None,
            during=[pushed],
            is_pushed=lambda game: game.actions.is_held(MOVE_ACTION),
        )

        assert game.actions.is_held(MOVE_ACTION)

    @pytest.mark.draws_frames
    @pytest.mark.xfail(strict=True, raises=AssertionError, reason=PAUSED_HELD_INPUT_REASON)
    def test_a_hat_pushed_during_is_pushed_after(self, isolated_scene_manager):
        """The playback scope's rule: a hat ends where the player left it."""
        game = _held_game_paused_between(
            isolated_scene_manager,
            before=None,
            during=[_hat(HAT_PUSHED_RIGHT)],
            is_pushed=lambda game: game.hat_position == HAT_PUSHED_RIGHT,
        )

        assert game.hat_position == HAT_PUSHED_RIGHT

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('action', 'pressed', '_released'), HELD_INPUT_KINDS[:3])
    def test_a_key_or_button_pressed_during_is_not_held_after(
        self, isolated_scene_manager, action, pressed, _released
    ):
        """Observed, not ruled on: a press made on the pause screen does not reach the game.

        Transitions and playback scopes drop presses on purpose (nothing pressed meanwhile acts
        after), so this pins today's behavior; whether a key still held at resume should count
        as held is the owner's call (the bug record's open question).
        """
        game = _held_game_paused_between(
            isolated_scene_manager,
            before=None,
            during=[pressed],
            is_pushed=lambda game: game.actions.is_held(action),
        )

        assert not game.actions.is_held(action)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
