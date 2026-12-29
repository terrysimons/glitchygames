"""Tests for the Pause Screen functionality.

Real scenes (a gameplay scene that pauses as PaddleSlap does, and the real PauseScene) run on
the real SceneManager and draw onto the real display. The gameplay scene is a stand-in, so the
engine's tests import no game; it runs on the real harness engine (GoldenTraceEngine), installed as
GameEngine.start() installs a game, so PauseScene reads the engine's own options and running game.
"""

import ast
import logging
import random
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, override

import pygame
import pytest
from pydantic import BaseModel, ConfigDict

import glitchygames
from glitchygames import events
from glitchygames.checks import MissingValueError, required
from glitchygames.input import ActionMap
from glitchygames.input.devices import DeviceDescriptor
from glitchygames.input.input_devices import InputMode
from glitchygames.replay.tools.golden_traces import (
    FRAME_SECONDS,
    RANDOM_SEED,
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    InputScript,
    command_line,
    golden_game,
    press,
    record_trace,
    release,
    replay_golden_recording,
)
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.builtin_scenes.game_over_scene import GameOverScene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sprites import Sprite
from glitchygames.testing import regressed_seeds
from glitchygames.testing.keys import qwerty_scancode
from glitchygames.transitions import FadeTransition
from glitchygames.ui import MultiLineTextBox
from glitchygames.ui.buttons import CheckboxSprite
from glitchygames.ui.dialogs import (
    ConfirmationChoice,
    ConfirmationDialogScene,
    DeleteAnimationDialogScene,
    DeleteFrameDialogScene,
    InputConfirmationDialogScene,
    LoadDialogScene,
    NewCanvasDialogScene,
    SaveDialogScene,
)
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK, install_stand_in_devices
from tests.running_game_support import RunningGame, pad_button, pad_button_handlers, running_game
from tests.world.test_frame_integration import step
from tests.world.test_transition_input import step_until_transition_ends

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.events.base import (
        ControllerAxisEvent,
        ControllerButtonEvent,
        JoyAxisEvent,
        JoyButtonEvent,
        JoyHatEvent,
        KeyEvent,
        MouseButtonEvent,
    )
    from glitchygames.input.input_devices import InputDevice
    from glitchygames.ui.inputs import ButtonSprite, InputDialog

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
        # This event's release only, as PaddleSlap checks it: the edge from the release that
        # paused stays set until the next dt_tick, and a release delivered at the resume
        # would pause again
        is_the_pause_key = self.pause_actions.get_action(event) == 'pause'
        if is_the_pause_key and self.pause_actions.just_released('pause'):
            self.pause()
        elif self.pause_actions.get_action(event) is None:
            super().on_key_up_event(event)


# The harness engine's command line: a small window, quiet logs
ENGINE_ARGUMENTS = ['--windowed', '--resolution', '64x48', '--log-level', 'warning']
# The held-input games' command line: a window the dialog scenes' boxes fit in
DIALOG_SIZED_ENGINE_ARGUMENTS = ['--windowed', '--resolution', '640x480', '--log-level', 'warning']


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
    scene_manager: SceneManager,
    *,
    game_class: type[Game] = Game,
    engine_arguments: Sequence[str] = ENGINE_ARGUMENTS,
    stand_in_devices: Sequence[DeviceDescriptor] | None = None,
) -> tuple[GoldenTraceEngine, Game]:
    """Start the game on the harness engine, as GameEngine.start() does: its scene is active.

    Args:
        scene_manager: The test's scene manager.
        game_class: The game's scene class (Game, or a subclass).
        engine_arguments: The engine's command line.
        stand_in_devices: Devices plugged in from the run's start (``GoldenTraceEngine``), or
            None for the machine's own.

    Returns:
        tuple[GoldenTraceEngine, Game]: The engine and its running game's scene.

    """
    with command_line(list(engine_arguments)):
        engine = GoldenTraceEngine(game=game_class, stand_in_devices=stand_in_devices)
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


# A gamepad's two event layers (glitchygames/input/input_devices.py, rule 1): in controller
# mode the stand-in pad's buttons arrive as controller events, in joystick mode as joystick
# events, by the same button numbers (tests/running_game_support.py, ``pad_button``)
GAMEPAD_INPUT_MODES = (InputMode.CONTROLLER, InputMode.JOYSTICK)


def _start_game_with_the_pad(
    scene_manager: SceneManager, *, input_mode: InputMode
) -> tuple[RunningGame, Game]:
    """Start the game in an input mode, the stand-in pad plugged in from the run's start.

    Returns:
        The running game, its input posted through the engine, and its scene.

    """
    _engine, game = _start_game(
        scene_manager,
        engine_arguments=[*ENGINE_ARGUMENTS, '--input-mode', input_mode.value],
        stand_in_devices=[STAND_IN_PAD],
    )
    return RunningGame(scene_manager), game


def _press_and_release(stage: RunningGame, *, key: int) -> None:
    """Press a key in one frame, and let it go in the next, through the engine.

    The press alone must leave the active scene as it was (SPACE acts on its release, on the
    game and on the pause screen alike): a press that switched it fails here.
    """
    scene = stage.manager.active_scene
    stage.key_down(key)
    if stage.manager.active_scene is not scene:
        pytest.fail(f'The press of {pygame.key.name(key)} left {scene}')
    stage.key_up(key)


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


def _paused_game(scene_manager: SceneManager) -> tuple[RunningGame, Game, PauseScene]:
    """Start the game and pause it with SPACE, posted through the engine.

    Returns:
        The running game, the paused game's scene and the active pause scene.

    """
    _engine, game = _start_game(scene_manager)
    stage = RunningGame(scene_manager)
    _press_and_release(stage, key=pygame.K_SPACE)
    pause_scene = scene_manager.active_scene
    assert isinstance(pause_scene, PauseScene), 'Expected SPACE to pause the game'
    return stage, game, pause_scene


class TestPauseScreen:
    """Test the Pause Screen functionality."""

    @pytest.mark.draws_frames
    def test_pause_screen_triggered_on_spacebar(self, isolated_scene_manager, mocker):
        """SPACE pressed and released during gameplay brings up the pause scene.

        The pause is asked for in the release's event, and the switch is made at the frame's end
        (after rendering), never mid-frame: the game still draws the release's frame, active.
        """
        _engine, game = _start_game(isolated_scene_manager)
        assert isolated_scene_manager.active_scene is game
        stage = RunningGame(isolated_scene_manager)
        stage.key_down(pygame.K_SPACE)
        assert isolated_scene_manager.active_scene is game
        # Who is active each time the game draws (the frame's render, after its events)
        active_while_the_game_draws: list[Scene | None] = []
        draw = game.update

        def note_the_active_scene_then_draw() -> None:
            active_while_the_game_draws.append(isolated_scene_manager.active_scene)
            draw()

        mocker.patch.object(game, 'update', side_effect=note_the_active_scene_then_draw)

        stage.key_up(pygame.K_SPACE)

        assert active_while_the_game_draws == [game]
        # The pause asked for in the release's frame is the active scene once that frame ends
        pause_scene = isolated_scene_manager.active_scene
        assert isinstance(pause_scene, PauseScene), 'Expected the pause scene to be up'
        assert isolated_scene_manager.previous_scene is game
        _draw_the_active_scene(isolated_scene_manager)
        LOG.info('Pause screen condition properly detected')

    @pytest.mark.draws_frames
    def test_pause_screen_resume_on_spacebar(self, isolated_scene_manager):
        """SPACE pressed and released on the pause screen switches back to the paused game."""
        stage, game, _pause_scene = _paused_game(isolated_scene_manager)
        assert isolated_scene_manager.previous_scene is game

        _press_and_release(stage, key=pygame.K_SPACE)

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
        stage, game, pause_scene = _paused_game(isolated_scene_manager)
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

        _press_and_release(stage, key=pygame.K_SPACE)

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
    def test_unpausing_with_nothing_paused_warns_and_stays(self, isolated_scene_manager, mocker):
        """SPACE on a pause scene with nothing paused warns and switches nowhere (#333).

        The run's first scene is the pause screen, so nothing was paused before it and it has no
        paused scene to hand the unpause to.
        """
        with command_line(ENGINE_ARGUMENTS):
            engine = GoldenTraceEngine(game=PauseScene)
        engine.install_game(scene_class=PauseScene)
        pause_scene = isolated_scene_manager.active_scene
        assert isinstance(pause_scene, PauseScene)
        released = mocker.spy(pause_scene, 'on_key_up_event')

        _press_and_release(RunningGame(isolated_scene_manager), key=pygame.K_SPACE)

        assert released.call_count == 1
        assert pause_scene._space_pressed is False
        assert isolated_scene_manager.active_scene is pause_scene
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
        _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)

        RunningGame(isolated_scene_manager).key_down(pygame.K_ESCAPE)

        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_a_held_escape_asks_to_quit_once(self, mocker):
        """ESC held on the pause screen, with key repeat on: one QUIT, not one per repeat.

        A press of a key already down is SDL's key repeat (``HeldPresses``): ESC's press, then two
        more with no release between, each posted through the engine in a frame of its own. Every
        QUIT posted reaches the scene manager a frame later, so one more frame runs before the
        count (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).
        """
        with running_game(scene_class=Game) as (game, _scene):
            game.press_key(pygame.K_SPACE)
            if not isinstance(game.manager.active_scene, PauseScene):
                pytest.fail('SPACE never paused the game')
            quit_events = mocker.spy(game.manager, 'on_quit_event')
            game.key_down(pygame.K_ESCAPE)
            # SDL's repeats of the held key: presses with no release between
            game.key_down(pygame.K_ESCAPE)
            game.key_down(pygame.K_ESCAPE)
            game.settle(frames=1)

            assert quit_events.call_count == 1

    @pytest.mark.draws_frames
    def test_one_escape_press_and_release_asks_to_quit_once(self, isolated_scene_manager, mocker):
        """A player's one Esc on the pause screen, pressed then let go, posts exactly one QUIT."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)
        released = mocker.spy(pause_scene, 'on_key_up_event')
        stage = RunningGame(isolated_scene_manager)

        stage.key_down(pygame.K_ESCAPE)
        quits = len(pygame.event.get(eventtype=pygame.QUIT))
        if quits != 1:
            pytest.fail(f"Esc's press posted {quits} QUIT events, not 1")
        stage.key_up(pygame.K_ESCAPE)
        if released.call_count != 1:
            pytest.fail("Esc's release never reached the pause screen")
        quits += len(pygame.event.get(eventtype=pygame.QUIT))

        assert quits == 1

    @pytest.mark.draws_frames
    def test_other_key_down_goes_to_the_base_scene(self, isolated_scene_manager, mocker):
        """A key other than SPACE or ESC (here Q) reaches the base scene: no quit on the press.

        The base scene quits on Q's release (BUGS.md #203: its press set a dead flag).
        """
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)
        pressed = mocker.spy(pause_scene, 'on_key_down_event')
        reached_the_base_scene = mocker.spy(Scene, 'on_key_down_event')
        stage = RunningGame(isolated_scene_manager)

        stage.key_down(pygame.K_q)

        assert pressed.call_count == 1
        assert reached_the_base_scene.call_count == 1
        assert pygame.event.get(eventtype=pygame.QUIT) == []
        assert pause_scene._space_pressed is False

        stage.key_up(pygame.K_q)

        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1
        assert isolated_scene_manager.active_scene is pause_scene
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_space_release_after_press_resumes_the_paused_scene(self, isolated_scene_manager):
        """SPACE down then up switches back to the scene that was paused."""
        _engine, paused_game = _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)

        _press_and_release(RunningGame(isolated_scene_manager), key=pygame.K_SPACE)

        assert isolated_scene_manager.active_scene is paused_game
        assert pause_scene._space_pressed is False

    @pytest.mark.draws_frames
    def test_space_release_without_a_press_does_not_resume(self, isolated_scene_manager, mocker):
        """A SPACE release whose press the pause scene never saw does not resume."""
        _start_game(isolated_scene_manager)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        released = mocker.spy(pause_scene, 'on_key_up_event')

        RunningGame(isolated_scene_manager).key_up(pygame.K_SPACE)

        assert released.call_count == 1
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
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    @pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_START, pygame.CONTROLLER_BUTTON_A])
    def test_start_or_a_released_after_its_press_resumes(
        self, isolated_scene_manager, input_mode, button
    ):
        """Start or A, pressed and released on the pause screen, resumes the paused game."""
        stage, paused_game = _start_game_with_the_pad(isolated_scene_manager, input_mode=input_mode)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)

        stage.run_frame(pad_button(input_mode=input_mode, button=button, pressed=True))
        assert isolated_scene_manager.active_scene is pause_scene
        stage.run_frame(pad_button(input_mode=input_mode, button=button, pressed=False))

        assert isolated_scene_manager.active_scene is paused_game

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    def test_a_release_whose_press_came_before_the_pause_does_not_resume(
        self, isolated_scene_manager, input_mode, mocker
    ):
        """The release of the Start press that paused the game must not resume it at once."""
        stage, _game = _start_game_with_the_pad(isolated_scene_manager, input_mode=input_mode)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        _press_handler, release_handler = pad_button_handlers(input_mode=input_mode)
        released = mocker.spy(pause_scene, release_handler)

        stage.run_frame(
            pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_START, pressed=False)
        )

        assert released.call_count == 1
        assert isolated_scene_manager.active_scene is pause_scene
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    @pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_B, pygame.CONTROLLER_BUTTON_BACK])
    def test_b_or_back_quits(self, isolated_scene_manager, input_mode, button, mocker):
        """B or Back quits on its press, as ESC does: one QUIT event, and none on its release."""
        stage, _game = _start_game_with_the_pad(isolated_scene_manager, input_mode=input_mode)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)
        _press_handler, release_handler = pad_button_handlers(input_mode=input_mode)
        released = mocker.spy(pause_scene, release_handler)

        stage.run_frame(pad_button(input_mode=input_mode, button=button, pressed=True))

        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1

        stage.run_frame(pad_button(input_mode=input_mode, button=button, pressed=False))

        assert released.call_count == 1
        assert pygame.event.get(eventtype=pygame.QUIT) == []
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    def test_another_button_does_nothing(self, isolated_scene_manager, input_mode, mocker):
        """Any other button neither resumes nor quits, on its press or on its release."""
        stage, _game = _start_game_with_the_pad(isolated_scene_manager, input_mode=input_mode)
        pause_scene = _switch_to_the_pause_scene(isolated_scene_manager)
        pygame.event.clear(eventtype=pygame.QUIT)
        press_handler, release_handler = pad_button_handlers(input_mode=input_mode)
        pressed = mocker.spy(pause_scene, press_handler)
        released = mocker.spy(pause_scene, release_handler)

        stage.run_frame(
            pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_X, pressed=True)
        )

        assert pressed.call_count == 1
        assert isolated_scene_manager.active_scene is pause_scene
        assert pygame.event.get(eventtype=pygame.QUIT) == []

        stage.run_frame(
            pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_X, pressed=False)
        )

        assert released.call_count == 1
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
    def test_every_pause_screen_in_a_stack_freezes_the_game_not_the_screen_below(
        self, isolated_scene_manager
    ):
        """Whatever the depth, a pause screen's paused scene is the game, and resuming ends there.

        bugs/2026-12-16-a-pause-screen-over-a-pause-screen-never-resumes-the-game.md
        """
        game = self._entered(isolated_scene_manager)
        self._pause(isolated_scene_manager, game)
        screens = []
        for _ in range(3):
            screen = PauseScene()
            isolated_scene_manager.switch_to_scene(screen)
            screens.append(screen)
            assert screen.paused_scene is game
            assert screen.debug_subject is game
        _press_and_release(RunningGame(isolated_scene_manager), key=pygame.K_SPACE)
        assert isolated_scene_manager.active_scene is game
        assert game.calls == ENTERED
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_a_key_that_repeats_on_the_pause_screen_is_not_held_after(self, isolated_scene_manager):
        """Held before the pause, it repeats and is let go on the pause screen.

        bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md
        """
        game = _held_game_paused_between(
            isolated_scene_manager,
            before=_key_right(pygame.KEYDOWN),
            during=[_key_right(pygame.KEYDOWN), _key_right(pygame.KEYUP)],
            is_pushed=lambda game: game.actions.is_held(WALK_ACTION),
        )

        assert not game.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    def test_a_pause_screen_over_a_pause_screen_resumes_the_game(self, isolated_scene_manager):
        game = _start_held_input_game(isolated_scene_manager)
        _open_the_pause_screen(isolated_scene_manager, game)
        first_screen = isolated_scene_manager.active_scene
        if not isinstance(first_screen, PauseScene):
            pytest.fail('The game is not paused')
        first_screen.pause()
        step(isolated_scene_manager)
        second_screen = isolated_scene_manager.active_scene
        if not isinstance(second_screen, PauseScene) or second_screen is first_screen:
            pytest.fail('The second pause screen is not up')
        _resume_from_the_pause_screen(isolated_scene_manager, second_screen)

        assert isolated_scene_manager.active_scene is game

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
        stage = RunningGame(isolated_scene_manager)
        # Q pressed in the game before the pause: its release would quit while recorded
        stage.key_down(pygame.K_q)
        if pygame.K_q not in game._keys_pressed_in_scene:
            pytest.fail("Q's press never reached the game")
        self._pause(isolated_scene_manager, game)
        game.dt = 0.5
        game.unpause()
        pygame.event.clear(eventtype=pygame.QUIT)

        assert game.dt == 0.0
        assert isolated_scene_manager.proxies == [isolated_scene_manager, game]

        # Forgotten at the hand-back: Q's release, the game's again, does not quit
        released = mocker.spy(game, 'on_key_up_event')
        stage.key_up(pygame.K_q)

        assert released.call_count == 1
        assert not pygame.event.peek(pygame.QUIT)
        _draw_the_active_scene(isolated_scene_manager)

    @pytest.mark.draws_frames
    def test_the_pause_screen_unpauses_through_the_games_own_unpause(
        self, isolated_scene_manager, mocker
    ):
        game = self._entered(isolated_scene_manager)
        self._pause(isolated_scene_manager, game)
        unpause = mocker.spy(game, 'unpause')
        _press_and_release(RunningGame(isolated_scene_manager), key=pygame.K_SPACE)
        unpause.assert_called_once_with()
        assert isolated_scene_manager.active_scene is game
        _draw_the_active_scene(isolated_scene_manager)


# The held-input game's actions, one per input kind (the key is not SPACE: SPACE pauses and
# resumes, and the joystick button is Y's number: A, B, Start and Back resume or quit the pause)
WALK_ACTION = 'walk'  # A key: RIGHT
FIRE_ACTION = 'fire'  # A joystick-layer button
BLOCK_ACTION = 'block'  # A controller-layer button
MOVE_ACTION = 'move_right'  # A stick's x axis, on either layer
ACCELERATE_ACTION = 'accelerate'  # A trigger, on the stand-in joystick's last axis
TRIGGER_AXIS = 2
TRIGGER_THRESHOLD = 0.5
HELD_JOYSTICK_BUTTON = pygame.CONTROLLER_BUTTON_Y
HELD_CONTROLLER_BUTTON = pygame.CONTROLLER_BUTTON_X
MOVE_THRESHOLD = 0.3
STICK_FULL_RIGHT = 1.0
STICK_AT_REST = 0.05  # Inside DEFAULT_DEADZONE (0.15)
CONTROLLER_STICK_FULL_RIGHT = 32767  # A raw SDL controller axis value
CONTROLLER_STICK_AT_REST = 0
HAT_PUSHED_RIGHT = (1, 0)
HAT_CENTERED = (0, 0)


class HeldInputGame(Game):
    """A game that keeps held input as games do: an ActionMap fed from its events.

    It pauses on SPACE as ``Game`` does, keeps its hat's position from its events (ActionMap binds
    no hat) and the devices it was told of (``device_ids``, from ``on_input_device_added`` and
    ``on_input_device_removed``), and lists every input event it receives (``received``: its
    type), so a test can tell which events reached it while the pause screen was up. It keeps
    each stick axis's and hat's latest value as the event gave it (``control_values``), and
    forgets a device's values when the device goes, as a game that frees a player's controls
    does; ``arrivals`` lists everything it was handed, device changes included, in order.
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
        self.actions.bind(
            ACCELERATE_ACTION, controller_axis=(TRIGGER_AXIS, TRIGGER_THRESHOLD), trigger=True
        )
        self.hat_position = HAT_CENTERED
        self.received: list[int] = []
        self.device_ids: set[int | None] = set()
        # Mouse buttons held, from the releases each button's own handler and the generic one get
        self.mouse_buttons_held: set[int] = set()
        self.mouse_releases_by_handler: list[tuple[str, int]] = []
        self.control_values: dict[tuple[int, int | None, int], object] = {}
        self.arrivals: list[tuple[str, object]] = []

    def _take(self: Self, event: Any) -> None:
        self.received.append(event.type)
        self.arrivals.append((
            pygame.event.event_name(event.type),
            event.dict.get('key', event.dict.get('button', event.dict.get('value'))),
        ))
        self.actions.handle_event(event)

    def _keep_value(self: Self, event: Any, *, number: int, value: object) -> None:
        self.control_values[event.type, event.dict.get('instance_id'), number] = value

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
        """Feed the stick's motion to the ActionMap, and keep its value."""
        self._take(event)
        self._keep_value(event, number=event.axis, value=event.value)

    @override
    def on_controller_axis_motion_event(self: Self, event: ControllerAxisEvent) -> None:
        """Feed the stick's motion to the ActionMap, and keep its value."""
        self._take(event)
        self._keep_value(event, number=event.axis, value=event.value)

    @override
    def on_joy_hat_motion_event(self: Self, event: JoyHatEvent) -> None:
        """Keep the hat's position."""
        self.received.append(event.type)
        self.arrivals.append((pygame.event.event_name(event.type), tuple(event.value)))
        self.hat_position = tuple(event.value)
        self._keep_value(event, number=event.hat, value=tuple(event.value))

    @override
    def on_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the button held."""
        self.received.append(event.type)
        self.arrivals.append((pygame.event.event_name(event.type), event.button))
        self.mouse_buttons_held.add(event.button)

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the button let go."""
        self.received.append(event.type)
        self.arrivals.append((pygame.event.event_name(event.type), event.button))
        self.mouse_buttons_held.discard(event.button)
        self.mouse_releases_by_handler.append(('generic', event.button))

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note which handler had the release."""
        self.mouse_releases_by_handler.append(('left', event.button))

    @override
    def on_middle_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note which handler had the release."""
        self.mouse_releases_by_handler.append(('middle', event.button))

    @override
    def on_right_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note which handler had the release."""
        self.mouse_releases_by_handler.append(('right', event.button))

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """The generic handler notes the press."""

    @override
    def on_middle_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """The generic handler notes the press."""

    @override
    def on_right_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """The generic handler notes the press."""

    @override
    def on_input_device_added(self: Self, *, device: InputDevice) -> None:
        """Note the device."""
        self.arrivals.append(('device added', device.instance_id))
        self.device_ids.add(device.instance_id)

    @override
    def on_input_device_removed(self: Self, *, device: InputDevice) -> None:
        """Forget the device, and the values of its sticks and hats."""
        self.arrivals.append(('device removed', device.instance_id))
        self.device_ids.discard(device.instance_id)
        self.control_values = {
            control: value
            for control, value in self.control_values.items()
            if control[1] != device.instance_id
        }


def _posted_key(*, event_type: int, key: int) -> pygame.event.Event:
    """Return a key press or release to post, as SDL posts it (with its US QWERTY scancode)."""
    return pygame.event.Event(
        event_type, key=key, scancode=qwerty_scancode(key=key), mod=pygame.KMOD_NONE, unicode=''
    )


def _space(event_type: int) -> pygame.event.Event:
    """Return a SPACE press or release to post."""
    return _posted_key(event_type=event_type, key=pygame.K_SPACE)


def _start_held_input_game(
    scene_manager: GoldenTraceSceneManager,
    *,
    game_class: type[HeldInputGame] = HeldInputGame,
    engine_arguments: Sequence[str] = DIALOG_SIZED_ENGINE_ARGUMENTS,
) -> HeldInputGame:
    """Start HeldInputGame on the harness engine with the stand-in stick and pad plugged in.

    Args:
        scene_manager: The test's scene manager.
        game_class: The game's scene class (HeldInputGame, or a subclass).
        engine_arguments: The engine's command line.

    Returns:
        The game, active, told of both devices.

    """
    _engine, game = _start_game(
        scene_manager, game_class=game_class, engine_arguments=engine_arguments
    )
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
    if game.device_ids != {STAND_IN_STICK.instance_id, STAND_IN_PAD.instance_id}:
        pytest.fail(f'The game was told of devices {game.device_ids}, not the stand-ins')
    return game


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
    game = _start_held_input_game(scene_manager)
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


def _joystick_trigger(value: float) -> pygame.event.Event:
    """Return a joystick-layer trigger motion: -1.0 at rest, 0.0 half way, 1.0 fully pressed."""
    return pygame.event.Event(
        pygame.JOYAXISMOTION, instance_id=STAND_IN_STICK.instance_id, axis=TRIGGER_AXIS, value=value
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

    The pause screen takes every event while it is active; the paused game, still set up behind it,
    gets what changed meanwhile as it is handed back, before its next frame: releases, the latest
    stick and hat values (bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md; these
    were strict xfails until the fix).
    """

    @pytest.mark.draws_frames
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
        """A press made on the pause screen never reaches the game, even still held at the resume.

        The owner's rule (2026-12-13): the resume key itself is pressed on the pause screen, and a
        game must never see it held (it would jump); presses during a transition or a playback
        scope never act either. Sticks and hats, which have no press, end in the device's state.
        """
        game = _held_game_paused_between(
            isolated_scene_manager,
            before=None,
            during=[pressed],
            is_pushed=lambda game: game.actions.is_held(action),
        )

        assert not game.actions.is_held(action)


# Every hand-back: a scene that takes over (``PAUSES_PREVIOUS_SCENE``: the pause screen and the
# dialog scenes) and hands the game back. Each opens over the game in a frame of its own and is
# active through the next frame, where the input changes; then it hands back.


def _open_the_pause_screen(scene_manager: GoldenTraceSceneManager, game: HeldInputGame) -> None:
    """SPACE pauses the game; the pause screen arrives at the end of the frame."""
    del game
    step(scene_manager, _space(pygame.KEYDOWN), _space(pygame.KEYUP))


def _resume_from_the_pause_screen(scene_manager: GoldenTraceSceneManager, takeover: Scene) -> None:
    """SPACE, pressed and let go on the pause screen, resumes the game (``Scene.unpause``)."""
    del takeover
    step(scene_manager, _space(pygame.KEYDOWN))
    step(scene_manager, _space(pygame.KEYUP))


def _transition_back_from_the_pause_screen(
    scene_manager: GoldenTraceSceneManager, takeover: Scene
) -> None:
    """Leave the pause screen for the paused game with a fade (``transition_to``, no unpause())."""
    paused_game = required(scene_manager.previous_scene, what='the paused game')
    takeover.transition_to(paused_game, FadeTransition(duration=0.25))
    step(scene_manager)
    step_until_transition_ends(scene_manager)


def _opening(
    dialog: Callable[[HeldInputGame], Scene],
) -> Callable[[GoldenTraceSceneManager, HeldInputGame], None]:
    """Return an opener asking for the dialog through the game's ``next_scene`` (as Bitmappy does).

    Returns:
        The opener: the dialog arrives at the end of its frame.

    """

    def open_dialog(scene_manager: GoldenTraceSceneManager, game: HeldInputGame) -> None:
        game.next_scene = dialog(game)
        step(scene_manager)

    return open_dialog


def _cancel_click() -> events.MouseButtonEvent:
    """Return the left click a dialog's Cancel button hands its callback."""
    return events.MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(0, 0), button=1)


def _dismiss(scene_manager: GoldenTraceSceneManager, takeover: Scene) -> None:
    """Dismiss an input dialog: it hands back at the end of the frame (``next_scene``)."""
    assert isinstance(takeover, InputConfirmationDialogScene)
    takeover.dismiss()
    step(scene_manager)


def _cancel_at_once(scene_manager: GoldenTraceSceneManager, takeover: Scene) -> None:
    """Cancel a delete dialog: it switches back at once (``switch_to_scene``), then a frame runs."""
    assert isinstance(takeover, DeleteAnimationDialogScene | DeleteFrameDialogScene)
    takeover.on_cancel_event(_cancel_click())
    step(scene_manager)


def _choose_the_only_choice(scene_manager: GoldenTraceSceneManager, takeover: Scene) -> None:
    """Choose the confirmation dialog's choice: back to the game, or on to the dialog it opens."""
    assert isinstance(takeover, ConfirmationDialogScene)
    takeover.choose(index=0)
    step(scene_manager)
    following = scene_manager.active_scene
    if isinstance(following, InputConfirmationDialogScene):
        _dismiss(scene_manager, following)


def _confirmation_dialog(game: HeldInputGame, *, then: Callable[[], Scene | None]) -> Scene:
    return ConfirmationDialogScene(
        game,
        title='Leave?',
        message='',
        choices=[ConfirmationChoice(label='Go on', on_choose=then)],
        cancel_choice=0,
        options=game.options,
    )


def _open_a_dialog_then_one_over_it(
    scene_manager: GoldenTraceSceneManager, game: HeldInputGame
) -> None:
    """Open a confirmation dialog over the game, then an input dialog over that dialog.

    The second dialog's ``previous_scene`` is the first, so dismissing it goes back to the first
    (review round 1, R1-1); the first's second choice goes back to the game.
    """
    first: list[Scene] = []

    def open_the_second() -> Scene:
        return InputConfirmationDialogScene(first[0], options=game.options)

    first.append(
        ConfirmationDialogScene(
            game,
            title='Leave?',
            message='',
            choices=[
                ConfirmationChoice(label='Save...', on_choose=open_the_second),
                ConfirmationChoice(label='Back', on_choose=lambda: None),
            ],
            cancel_choice=1,
            options=game.options,
        )
    )
    game.next_scene = first[0]
    step(scene_manager)
    first_dialog = scene_manager.active_scene
    if not isinstance(first_dialog, ConfirmationDialogScene):
        pytest.fail(f'The first dialog never came up: {first_dialog}')
    first_dialog.choose(index=0)
    step(scene_manager)


def _back_to_the_first_dialog_then_the_game(
    scene_manager: GoldenTraceSceneManager, takeover: Scene
) -> None:
    """Dismiss the dialog on top (back to the first dialog), then choose the first's Back."""
    _dismiss(scene_manager, takeover)
    first_dialog = scene_manager.active_scene
    if not isinstance(first_dialog, ConfirmationDialogScene):
        pytest.fail(f'The second dialog did not go back to the first: {first_dialog}')
    first_dialog.choose(index=1)
    step(scene_manager)


# Each hand-back path: how the takeover opens over the game, and how it hands the game back
HAND_BACKS = [
    pytest.param(_open_the_pause_screen, _resume_from_the_pause_screen, id='pause-screen'),
    pytest.param(
        _open_the_pause_screen,
        _transition_back_from_the_pause_screen,
        id='pause-screen-then-transition-back',
    ),
    pytest.param(
        _opening(lambda game: InputConfirmationDialogScene(game, options=game.options)),
        _dismiss,
        id='input-dialog',
    ),
    pytest.param(
        _opening(
            lambda game: DeleteAnimationDialogScene(
                game, 'walk', lambda: None, options=game.options
            )
        ),
        _cancel_at_once,
        id='delete-animation-dialog',
    ),
    pytest.param(
        _opening(
            lambda game: DeleteFrameDialogScene(game, 'walk', 0, lambda: None, options=game.options)
        ),
        _cancel_at_once,
        id='delete-frame-dialog',
    ),
    pytest.param(
        _opening(lambda game: _confirmation_dialog(game, then=lambda: None)),
        _choose_the_only_choice,
        id='confirmation-dialog',
    ),
    # A dialog that opens another over the same game (Bitmappy's quit prompt's Save...): what
    # the first kept is the game's, and the second hands the game back
    pytest.param(
        _opening(
            lambda game: _confirmation_dialog(
                game, then=lambda: InputConfirmationDialogScene(game, options=game.options)
            )
        ),
        _choose_the_only_choice,
        id='confirmation-dialog-then-input-dialog',
    ),
    # A dialog over a dialog that goes back to it, and the first back to the game (R1-1)
    pytest.param(
        _open_a_dialog_then_one_over_it,
        _back_to_the_first_dialog_then_the_game,
        id='confirmation-dialog-then-input-dialog-then-back',
    ),
]


def _key_right(event_type: int) -> pygame.event.Event:
    return _posted_key(event_type=event_type, key=pygame.K_RIGHT)


# Where the mouse button is pressed: the window's corner, on no dialog's button
MOUSE_CORNER = (2, 2)
# Over none of a game's sprites, and none of a dialog's buttons
AWAY_FROM_THE_CORNER = (40, 40)


def _mouse_button(event_type: int, *, button: int = 1) -> pygame.event.Event:
    return pygame.event.Event(event_type, pos=MOUSE_CORNER, button=button, touch=False)


def _left_mouse_button(event_type: int) -> pygame.event.Event:
    return _mouse_button(event_type)


def _removal_of(*, descriptor: DeviceDescriptor) -> list[pygame.event.Event]:
    """Return what SDL posts when the device is unplugged (a mapped pad: both layers)."""
    removals = [pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=descriptor.instance_id)]
    if descriptor is STAND_IN_PAD:
        removals.append(
            pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=descriptor.instance_id)
        )
    return removals


ALL_ACTIONS = (WALK_ACTION, FIRE_ACTION, BLOCK_ACTION, MOVE_ACTION, ACCELERATE_ACTION)


def _view(game: HeldInputGame) -> dict[str, object]:
    """Return the game's view of the devices: what it holds and every value it kept.

    Returns:
        Its held actions, its stick and trigger actions' values, each stick axis's and hat's
        value as the events gave it, its hat, its mouse buttons held and its devices.

    """
    return {
        'held': sorted(action for action in ALL_ACTIONS if game.actions.is_held(action)),
        'move_axis_value': game.actions.axis_value(MOVE_ACTION),
        'trigger_value': game.actions.axis_value(ACCELERATE_ACTION),
        'control_values': dict(game.control_values),
        'hat_position': game.hat_position,
        'mouse_buttons_held': sorted(game.mouse_buttons_held),
        'device_ids': sorted(game.device_ids, key=str),
    }


PRESS_TYPES = frozenset({
    pygame.KEYDOWN,
    pygame.MOUSEBUTTONDOWN,
    pygame.JOYBUTTONDOWN,
    pygame.CONTROLLERBUTTONDOWN,
})
RELEASE_TYPES = frozenset({
    pygame.KEYUP,
    pygame.MOUSEBUTTONUP,
    pygame.JOYBUTTONUP,
    pygame.CONTROLLERBUTTONUP,
})
# Each press type's release, so a press and its release name the same control
PRESS_OF_RELEASE = {
    pygame.KEYUP: pygame.KEYDOWN,
    pygame.MOUSEBUTTONUP: pygame.MOUSEBUTTONDOWN,
    pygame.JOYBUTTONUP: pygame.JOYBUTTONDOWN,
    pygame.CONTROLLERBUTTONUP: pygame.CONTROLLERBUTTONDOWN,
}


def _pressed_control(event: pygame.event.Event) -> tuple[int, object, object]:
    """Return which key or button a press or release is: the same answer for both."""
    number = event.dict.get('key', event.dict.get('button'))
    press_type = PRESS_OF_RELEASE.get(event.type, event.type)
    return press_type, event.dict.get('instance_id'), number


def _without_presses_made_during(
    *, before: Sequence[pygame.event.Event], during: Sequence[pygame.event.Event]
) -> list[pygame.event.Event]:
    """Return the input made during a takeover that a game that never paused is compared with.

    The owner's rule (2026-12-13): a press made during a takeover never reaches the game, nor
    its release; everything else does. A press of what the game already holds is a key's repeat
    (no device presses a button twice), so the release after it lets the game's own press go. The
    control may be down again at the end, by a press made during the takeover: the game is not told.

    Returns:
        The events, without those presses and their releases.

    """
    held_by_the_game = {_pressed_control(event) for event in before if event.type in PRESS_TYPES}
    pressed: set[tuple[int, object, object]] = set()
    kept: list[pygame.event.Event] = []
    for event in during:
        control = _pressed_control(event)
        if event.type in PRESS_TYPES:
            if control not in held_by_the_game:
                pressed.add(control)
            continue
        if event.type in RELEASE_TYPES:
            held_by_the_game.discard(control)
            if control in pressed:
                pressed.discard(control)
                continue
        kept.append(event)
    return kept


class InputKind(BaseModel):
    """One kind of input, as the devices give it: held before a takeover, changed during it.

    Attributes:
        before: What the game gets before the takeover (it holds the control).
        let_go_during: Several changes during it, ending let go (at rest).
        pushed_during: Several changes during it, ending pushed (a press made during, held).
        moved_before_unplugged: Changes during it before its device is unplugged.
        device: The device it is on (None: the keyboard or mouse, never unplugged).

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    before: tuple[pygame.event.Event, ...]
    let_go_during: tuple[pygame.event.Event, ...]
    pushed_during: tuple[pygame.event.Event, ...]
    moved_before_unplugged: tuple[pygame.event.Event, ...]
    device: DeviceDescriptor | None


def _button_kind(
    press_and_release: Callable[[int], pygame.event.Event],
    *,
    press_type: int,
    release_type: int,
    device: DeviceDescriptor | None,
) -> InputKind:
    """Return a key's or button's kind: let go, pressed again and let go; or pressed during.

    Returns:
        The kind.

    """
    press, release = press_and_release(press_type), press_and_release(release_type)
    return InputKind(
        before=(press,),
        let_go_during=(release, press, release),
        pushed_during=(press, release, press),
        moved_before_unplugged=(release, press),
        device=device,
    )


INPUT_KINDS = {
    'key': _button_kind(
        _key_right, press_type=pygame.KEYDOWN, release_type=pygame.KEYUP, device=None
    ),
    'mouse-button': _button_kind(
        _left_mouse_button,
        press_type=pygame.MOUSEBUTTONDOWN,
        release_type=pygame.MOUSEBUTTONUP,
        device=None,
    ),
    'joystick-button': _button_kind(
        _joystick_button,
        press_type=pygame.JOYBUTTONDOWN,
        release_type=pygame.JOYBUTTONUP,
        device=STAND_IN_STICK,
    ),
    'controller-button': _button_kind(
        _controller_button,
        press_type=pygame.CONTROLLERBUTTONDOWN,
        release_type=pygame.CONTROLLERBUTTONUP,
        device=STAND_IN_PAD,
    ),
    # Each stick and hat goes through several values; the last is never the first, and the
    # values held are not all over the action's threshold, so the game's values tell them apart
    'joystick-axis': InputKind(
        before=(_joystick_stick_x(STICK_FULL_RIGHT),),
        let_go_during=tuple(
            _joystick_stick_x(value) for value in (0.5, -0.75, 0.25, STICK_AT_REST)
        ),
        pushed_during=tuple(_joystick_stick_x(value) for value in (0.25, -0.5, 1.0, 0.75)),
        moved_before_unplugged=tuple(_joystick_stick_x(value) for value in (0.5, -0.25)),
        device=STAND_IN_STICK,
    ),
    'controller-axis': InputKind(
        before=(_controller_stick_x(CONTROLLER_STICK_FULL_RIGHT),),
        let_go_during=tuple(
            _controller_stick_x(value) for value in (16000, -24000, 8000, CONTROLLER_STICK_AT_REST)
        ),
        pushed_during=tuple(_controller_stick_x(value) for value in (8000, -16000, 32767, 24000)),
        moved_before_unplugged=tuple(_controller_stick_x(value) for value in (16000, -8000)),
        device=STAND_IN_PAD,
    ),
    # A trigger rests at -1.0 on this layer, and passes a stick's rest half way (BUGS.md #248)
    'joystick-trigger': InputKind(
        before=(_joystick_trigger(1.0),),
        let_go_during=tuple(_joystick_trigger(value) for value in (0.5, 0.0, -0.5, -1.0)),
        pushed_during=tuple(_joystick_trigger(value) for value in (-0.5, 0.0, 0.5, 0.75)),
        moved_before_unplugged=tuple(_joystick_trigger(value) for value in (0.5, 0.0, -0.4)),
        device=STAND_IN_STICK,
    ),
    'hat': InputKind(
        before=(_hat(HAT_PUSHED_RIGHT),),
        let_go_during=tuple(_hat(position) for position in ((0, 1), (-1, 1), HAT_CENTERED)),
        pushed_during=tuple(_hat(position) for position in ((0, 1), HAT_CENTERED, (-1, 0))),
        moved_before_unplugged=tuple(_hat(position) for position in ((0, -1), (1, 1))),
        device=STAND_IN_STICK,
    ),
}
LET_GO_DURING = 'let-go-during'
PUSHED_DURING = 'pushed-during'
UNPLUGGED_DURING = 'unplugged-during'
# Each input kind with each change made while the takeover is up (the keyboard and mouse are
# never unplugged)
INPUT_CHANGES = [
    pytest.param(kind_name, change, id=f'{kind_name}-{change}')
    for kind_name, kind in INPUT_KINDS.items()
    for change in (LET_GO_DURING, PUSHED_DURING, UNPLUGGED_DURING)
    if change != UNPLUGGED_DURING or kind.device is not None
]


def _changes_during(*, kind: InputKind, change: str) -> list[pygame.event.Event]:
    """Return the events a change makes while the takeover is up, in order.

    Returns:
        The events.

    """
    if change == LET_GO_DURING:
        return list(kind.let_go_during)
    if change == PUSHED_DURING:
        return list(kind.pushed_during)
    device = required(kind.device, what="the unplugged input kind's device")
    return [*kind.moved_before_unplugged, *_removal_of(descriptor=device)]


def _view_of_a_game_that_never_paused(
    scene_manager: GoldenTraceSceneManager,
    *,
    before: Sequence[pygame.event.Event],
    during: Sequence[pygame.event.Event],
) -> dict[str, object]:
    """Run a new game through the same input with no takeover, and return its view.

    Returns:
        The view (``_view``) of a game that got ``before``, then ``during`` without the presses
        made during the takeover and their releases.

    """
    game = _start_held_input_game(scene_manager)
    for event in [*before, *_without_presses_made_during(before=before, during=during)]:
        step(scene_manager, event)
    return _view(game)


class TestEveryHandBackEndsInTheDevicesRealState:
    """The class invariant: after any hand-back, the game's view is the devices' real state.

    For every scene that takes over and hands the game back (the pause screen; each dialog
    scene, which goes back through the same hand-back) and every input kind changed several
    times while it was up (let go, pushed, the device unplugged), the game's view after the
    hand-back (what it holds, each stick's and hat's value, its devices) is the view of a game
    that never paused and got the same input, but for the presses made during the takeover and
    their releases (the owner, 2026-12-13: the resume key is pressed there, and must never act
    in the game). Bug record: bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('open_takeover', 'hand_back'), HAND_BACKS)
    @pytest.mark.parametrize(('kind_name', 'change'), INPUT_CHANGES)
    def test_the_games_view_is_a_game_that_never_paused(
        self, isolated_scene_manager, open_takeover, hand_back, kind_name, change
    ):
        kind = INPUT_KINDS[kind_name]
        during = _changes_during(kind=kind, change=change)
        game = _start_held_input_game(isolated_scene_manager)
        view_at_the_start = _view(game)
        for event in kind.before:
            step(isolated_scene_manager, event)
        if _view(game) == view_at_the_start:
            pytest.fail(f'{kind_name} was never held before the takeover')
        open_takeover(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        if takeover is game or takeover is None or not takeover.PAUSES_PREVIOUS_SCENE:
            pytest.fail(f'No takeover came up over the game, but {takeover}')
        for event in during:
            step(isolated_scene_manager, event)
        hand_back(isolated_scene_manager, takeover)
        if isolated_scene_manager.active_scene is not game:
            pytest.fail(f'The takeover never handed the game back: {takeover}')
        view_after_the_hand_back = _view(game)
        assert game.device_ids == {device.instance_id for device in game.input_devices}

        expected = _view_of_a_game_that_never_paused(
            isolated_scene_manager, before=kind.before, during=during
        )
        _draw_the_active_scene(isolated_scene_manager)

        assert view_after_the_hand_back == expected

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('open_takeover', 'hand_back'), HAND_BACKS)
    def test_a_device_plugged_in_during_is_the_games_after(
        self, isolated_scene_manager, open_takeover, hand_back
    ):
        game = _start_held_input_game(isolated_scene_manager)
        step(isolated_scene_manager, *_removal_of(descriptor=STAND_IN_STICK))
        if STAND_IN_STICK.instance_id in game.device_ids:
            pytest.fail('The stand-in stick was never unplugged before the takeover')
        open_takeover(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        step(
            isolated_scene_manager,
            pygame.event.Event(
                pygame.JOYDEVICEADDED,
                device_index=STAND_IN_STICK.device_index,
                guid=STAND_IN_STICK.guid,
            ),
        )
        hand_back(isolated_scene_manager, takeover)
        if isolated_scene_manager.active_scene is not game:
            pytest.fail(f'The takeover never handed the game back: {takeover}')
        _draw_the_active_scene(isolated_scene_manager)

        assert STAND_IN_STICK.instance_id in game.device_ids
        assert game.device_ids == {device.instance_id for device in game.input_devices}


# Long enough for every change made during a ride, one a frame, before it ends
RIDE_SECONDS = 0.4


def _ride(
    scene_manager: GoldenTraceSceneManager,
    *,
    leaving: Scene,
    arriving: Scene,
    during: Sequence[pygame.event.Event] = (),
) -> None:
    """Fade from one scene to another, each event in a frame of its own while the fade plays."""
    leaving.transition_to(arriving, FadeTransition(duration=RIDE_SECONDS))
    step(scene_manager)
    for event in during:
        step(scene_manager, event)
    if scene_manager._active_transition is None:
        pytest.fail('The fade was over before its input was')
    step_until_transition_ends(scene_manager)


def _view_without_devices(view: dict[str, object]) -> dict[str, object]:
    """Return a view without its devices: a scene is not told of those there before it."""
    return {name: value for name, value in view.items() if name != 'device_ids'}


class TestEveryRideEndsInTheDevicesRealState:
    """The class invariant for transitions: the arriving game's view is the devices' real state.

    The sibling of ``TestEveryHandBackEndsInTheDevicesRealState``. Whatever moved during a ride
    (every kind of input, let go, pushed or unplugged), the arriving game's view as the ride ends,
    before its first frame, is the view of a game that never rode and got the same input, but for
    the presses made during the ride and their releases. A control still pushed is pushed there
    (the owner, 2026-12-15). Bug record:
    bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('ride_to', ['another-game', 'the-pause-screen', 'the-paused-game'])
    @pytest.mark.parametrize(('kind_name', 'change'), INPUT_CHANGES)
    def test_the_games_view_is_a_game_that_never_rode(
        self, isolated_scene_manager, ride_to, kind_name, change
    ):
        kind = INPUT_KINDS[kind_name]
        if change == PUSHED_DURING and kind.before[0].type in PRESS_TYPES:
            # A key or button pressed again with no release between is no real input: not held
            # before, so it is first pressed during the ride
            before: tuple[pygame.event.Event, ...] = ()
        else:
            before = kind.before
        during = _changes_during(kind=kind, change=change)
        game = _start_held_input_game(isolated_scene_manager)
        for event in before:
            step(isolated_scene_manager, event)

        if ride_to == 'another-game':
            arriving = HeldInputGame(options=game.options)
            # What a game keeps for all its scenes
            arriving.actions = game.actions
            arriving.control_values = game.control_values
            arriving.mouse_buttons_held = game.mouse_buttons_held
            arriving.hat_position = game.hat_position
            _ride(isolated_scene_manager, leaving=game, arriving=arriving, during=during)
        else:
            arriving = game
            is_riding_in = ride_to == 'the-pause-screen'
            screen = PauseScene(options=game.options)
            _ride(
                isolated_scene_manager,
                leaving=game,
                arriving=screen,
                during=during if is_riding_in else (),
            )
            _ride(
                isolated_scene_manager,
                leaving=screen,
                arriving=game,
                during=() if is_riding_in else during,
            )
        assert isolated_scene_manager.active_scene is arriving
        view_after_the_ride = _view(arriving)

        expected = _view_of_a_game_that_never_paused(
            isolated_scene_manager, before=before, during=during
        )

        assert _view_without_devices(view_after_the_ride) == _view_without_devices(expected)

    @pytest.mark.draws_frames
    def test_motion_around_a_ride_that_waited_for_a_pause_reaches_each_game_once(
        self, isolated_scene_manager
    ):
        """The game leaves in the frame it is paused; the stick moves in the pause and the ride.

        The waiting game gets the pause's latest value as it is handed back, then leaves; the next
        game gets the ride's latest as the ride ends
        (bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md).
        """
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        game.transition_to(arriving, FadeTransition(duration=RIDE_SECONDS))
        game.pause()
        step(isolated_scene_manager)
        assert isinstance(isolated_scene_manager.active_scene, PauseScene)
        game.arrivals.clear()
        step(isolated_scene_manager, _joystick_stick_x(0.25), _joystick_stick_x(0.5))
        assert game.arrivals == []

        step(isolated_scene_manager, press(pygame.K_SPACE), release(pygame.K_SPACE))
        assert isolated_scene_manager.active_scene is arriving
        assert game.arrivals == [('JoyAxisMotion', 0.5)]
        step(isolated_scene_manager, _joystick_stick_x(-0.25), _joystick_stick_x(0.75))
        assert isolated_scene_manager._active_transition is not None
        assert arriving.arrivals == []
        step_until_transition_ends(isolated_scene_manager)

        assert arriving.arrivals == [('JoyAxisMotion', 0.75)]
        assert game.arrivals == [('JoyAxisMotion', 0.5)]

    @pytest.mark.draws_frames
    def test_unplugging_one_device_leaves_anothers_motion_for_the_rides_end(
        self, isolated_scene_manager
    ):
        """The stick's motion arrives before its removal; the pad's waits for the ride's end."""
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        game.transition_to(arriving, FadeTransition(duration=RIDE_SECONDS))
        step(isolated_scene_manager)
        step(
            isolated_scene_manager,
            _controller_stick_x(CONTROLLER_STICK_FULL_RIGHT),
            _joystick_stick_x(0.5),
        )
        step(isolated_scene_manager, *_removal_of(descriptor=STAND_IN_STICK))
        assert isolated_scene_manager._active_transition is not None
        arrived_at_the_removal = [
            ('JoyAxisMotion', 0.5),
            ('device removed', STAND_IN_STICK.instance_id),
        ]
        assert arriving.arrivals == arrived_at_the_removal

        step_until_transition_ends(isolated_scene_manager)
        assert arriving.arrivals == [
            *arrived_at_the_removal,
            ('ControllerAxisMotion', CONTROLLER_STICK_FULL_RIGHT),
        ]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('is_controller_layer_first', [False, True])
    def test_a_mapped_pads_motion_arrives_before_its_removal_on_either_layer(
        self, isolated_scene_manager, is_controller_layer_first
    ):
        """A mapped pad is removed on both layers: the first removal brings its motion."""
        removals = _removal_of(descriptor=STAND_IN_PAD)
        if is_controller_layer_first:
            removals.reverse()
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[_controller_stick_x(CONTROLLER_STICK_FULL_RIGHT), *removals],
        )

        assert arriving.arrivals == [
            ('ControllerAxisMotion', CONTROLLER_STICK_FULL_RIGHT),
            ('device removed', STAND_IN_PAD.instance_id),
        ]


# Seeds of the random input test: any that fails is added, so a fix can't quietly regress
SAVED_RIDE_INPUT_SEEDS: tuple[int, ...] = (
    # Each failed when a button given to one pause screen and let go on the next one was still the
    # game's. The player repeats keys on the pause screen since, so a seed now plays other input;
    # with the two records HeldPresses replaced, nine of them still fail
    *(109377419, 251993504, 1493436341, 1204454639, 48828323, 1950102685, 1840237388),
    *(1808147908, 1938522755, 1086594654, 1714469651, 1415853298, 20961673, 586514818),
    *(1749736829, 1326947261, 1121610666, 1702339804, 1440354536),
)
RANDOM_INPUT_FRAMES = 400
# How likely a frame asks for a ride (the ride is 24 frames, so many are asked for in one)
RIDE_CHANCE = 0.05
# The buttons and keys of INPUT_KINDS: what has a press and a release
BUTTON_KINDS = ['key', 'mouse-button', 'joystick-button', 'controller-button']


class TestAPressMadeAndLetGoDuringARide:
    """Nothing of a press made and let go during a ride acts in the scenes after it.

    bugs/2026-12-16-a-press-made-during-a-transition-arrives-as-a-lone-release.md
    """

    @pytest.mark.draws_frames
    def test_a_click_does_not_tick_the_arriving_scenes_checkbox(self, isolated_scene_manager):
        game = _start_held_input_game(isolated_scene_manager)
        arriving = Scene(options=game.options)
        checkbox = CheckboxSprite(x=0, y=0, width=10, height=10, groups=arriving.all_sprites)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[
                _left_mouse_button(pygame.MOUSEBUTTONDOWN),
                _left_mouse_button(pygame.MOUSEBUTTONUP),
            ],
        )

        assert not checkbox.checked

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('rides_to_the_pause_screen', [False, True])
    @pytest.mark.parametrize('kind_name', BUTTON_KINDS)
    def test_the_game_gets_nothing(
        self, isolated_scene_manager, kind_name, rides_to_the_pause_screen
    ):
        """Neither the game ridden to, nor the one behind the pause screen ridden to."""
        press, release, *_rest = INPUT_KINDS[kind_name].pushed_during
        game = _start_held_input_game(isolated_scene_manager)
        receiving = game if rides_to_the_pause_screen else HeldInputGame(options=game.options)
        screen = PauseScene(options=game.options)
        receiving.arrivals.clear()
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=screen if rides_to_the_pause_screen else receiving,
            during=[press, release],
        )
        if rides_to_the_pause_screen:
            _resume_from_the_pause_screen(isolated_scene_manager, screen)
        if isolated_scene_manager.active_scene is not receiving:
            pytest.fail('The game is not active after the ride')

        assert receiving.arrivals == []


def _finish_rides(scene_manager: GoldenTraceSceneManager) -> None:
    """Run frames until no ride plays and none is asked for."""
    frames_left = 4 * round(RIDE_SECONDS / FRAME_SECONDS)
    while (
        scene_manager._pending_transition is not None
        or scene_manager._active_transition is not None
    ):
        step(scene_manager)
        frames_left -= 1
        if not frames_left:
            pytest.fail('The rides never end')


class RandomButtonPlayer:
    """Presses, repeats and lets go random buttons, and works out what the games should get.

    Attributes:
        expected_arrivals: Each press and release a game should get, as ``HeldInputGame.arrivals``
            lists it.
        unseen_release_count: How many releases followed only presses a ride dropped.

    """

    def __init__(self: Self, *, chance: random.Random) -> None:
        """Start with no button held."""
        self._chance = chance
        self._buttons = [INPUT_KINDS[kind_name].pushed_during[:2] for kind_name in BUTTON_KINDS]
        self._buttons.append((
            _mouse_button(pygame.MOUSEBUTTONDOWN, button=3),
            _mouse_button(pygame.MOUSEBUTTONUP, button=3),
        ))
        # Per button held down: the scenes given a press of it
        self._held: dict[int, list[Scene]] = {}
        self.expected_arrivals: list[tuple[str, object]] = []
        self.unseen_release_count = 0

    def frame_input(
        self: Self, *, active_scene: Scene | None, is_riding: bool
    ) -> list[pygame.event.Event]:
        """Return a frame's input: up to three presses, key repeats and releases."""
        scene = required(active_scene, what='the active scene')
        is_paused = isinstance(scene, PauseScene)
        frame_events: list[pygame.event.Event] = []
        for _event in range(self._chance.randrange(4)):
            index = self._chance.randrange(len(self._buttons))
            press, release = self._buttons[index]
            can_repeat = press.type == pygame.KEYDOWN
            is_press = index not in self._held or (can_repeat and self._chance.random() < 0.5)
            event = press if is_press else release
            frame_events.append(event)
            if is_press:
                given_to = self._held.setdefault(index, [])
                if not is_riding:
                    given_to.append(scene)
                is_expected = not is_riding and not is_paused
            else:
                is_expected = self._let_go(index, scene=scene)
            if is_expected:
                number = event.dict.get('key', event.dict.get('button'))
                self.expected_arrivals.append((pygame.event.event_name(event.type), number))
        return frame_events

    def _let_go(self: Self, index: int, *, scene: Scene) -> bool:
        """Note the release.

        Returns:
            True if a game gets it: let go on a pause screen, as that hands back and only if a
            game was given the press; let go in a game, at once, if any scene was (one given to a
            pause screen counts: plans/future-work.md, "A press in one scene let go in the next").

        """
        given_to = self._held.pop(index)
        self.unseen_release_count += not given_to
        if isinstance(scene, PauseScene):
            return any(not isinstance(given_scene, PauseScene) for given_scene in given_to)
        return bool(given_to)


class OpensTheGame(HeldInputGame):
    """A takeover's class, as the run's first scene: nothing waits behind it."""

    PAUSES_PREVIOUS_SCENE = True


class TestAReleaseGoesWhereItsPressWent:
    """A ride drops the release of a press it dropped, and no other.

    bugs/2026-12-16-a-press-made-during-a-transition-arrives-as-a-lone-release.md
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('rides_to_the_pause_screen', [False, True])
    @pytest.mark.parametrize('kind_name', BUTTON_KINDS)
    def test_a_press_held_past_the_ride_is_let_go_unseen(
        self, isolated_scene_manager, kind_name, rides_to_the_pause_screen
    ):
        """However late: frames, and another ride, after the one it was pressed in."""
        press, release, *_rest = INPUT_KINDS[kind_name].pushed_during
        game = _start_held_input_game(isolated_scene_manager)
        screen = PauseScene(options=game.options)
        next_game = HeldInputGame(options=game.options)
        last_game = HeldInputGame(options=game.options)
        next_game.arrivals = last_game.arrivals = game.arrivals
        game.arrivals.clear()
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=screen if rides_to_the_pause_screen else next_game,
            during=[press],
        )
        step(isolated_scene_manager)
        if rides_to_the_pause_screen:
            _transition_back_from_the_pause_screen(isolated_scene_manager, screen)
        else:
            _ride(isolated_scene_manager, leaving=next_game, arriving=last_game)
        step(isolated_scene_manager, release)
        assert game.arrivals == []

        # Pressed anew, it is the scene's, and so is its release
        step(isolated_scene_manager, press)
        step(isolated_scene_manager, release)
        assert [name for name, _number in game.arrivals] == [
            pygame.event.event_name(press.type),
            pygame.event.event_name(release.type),
        ]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind_name', BUTTON_KINDS)
    def test_held_before_let_go_and_pressed_again_arrives_as_one_release(
        self, isolated_scene_manager, kind_name
    ):
        kind = INPUT_KINDS[kind_name]
        press, release, *_rest = kind.pushed_during
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        step(isolated_scene_manager, *kind.before)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[release, press, release, press],
        )
        step(isolated_scene_manager, release)

        assert [name for name, _number in arriving.arrivals] == [
            pygame.event.event_name(release.type)
        ]

    @pytest.mark.draws_frames
    def test_a_key_held_before_that_repeats_in_the_ride_is_still_let_go(
        self, isolated_scene_manager
    ):
        """Key repeat presses a held key again and again: those presses are not new ones."""
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        arriving.actions = game.actions
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN))
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[_key_right(pygame.KEYDOWN), _key_right(pygame.KEYDOWN)],
        )
        assert arriving.actions.is_held(WALK_ACTION)
        step(isolated_scene_manager, _key_right(pygame.KEYUP))

        assert arriving.arrivals == [('KeyUp', pygame.K_RIGHT)]
        assert not arriving.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    def test_a_key_pressed_in_the_ride_that_repeats_after_it_is_let_go(
        self, isolated_scene_manager
    ):
        """The repeat presses the key in the new scene, so the scene gets the release too.

        Its ActionMap holds the key from the repeat but never takes it as just pressed: its press
        was dropped in the ride, and a repeat is no press, as a button held through a ride acts
        on nothing (the owner, 2026-12-15; bugs/2026-12-19-a-held-key-repeats-its-action.md).
        """
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[_key_right(pygame.KEYDOWN)],
        )
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN))
        assert arriving.actions.is_held(WALK_ACTION)
        assert not arriving.actions.just_pressed(WALK_ACTION)
        step(isolated_scene_manager, _key_right(pygame.KEYUP))

        assert arriving.arrivals == [('KeyDown', pygame.K_RIGHT), ('KeyUp', pygame.K_RIGHT)]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('kind_name', 'press_type_elsewhere'),
        [
            pytest.param('joystick-button', pygame.JOYBUTTONDOWN, id='two-devices'),
            # A mapped pad's buttons come on both layers, with one instance id
            pytest.param('controller-button', pygame.JOYBUTTONDOWN, id='two-layers'),
        ],
    )
    def test_the_same_button_elsewhere_is_another_button(
        self, isolated_scene_manager, kind_name, press_type_elsewhere
    ):
        """A button held before the ride does not make the other's press in it a repeat."""
        press, release, *_rest = INPUT_KINDS[kind_name].pushed_during
        same_button_elsewhere = pygame.event.Event(
            press_type_elsewhere, {**press.dict, 'instance_id': STAND_IN_PAD.instance_id}
        )
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        step(isolated_scene_manager, same_button_elsewhere)
        _ride(isolated_scene_manager, leaving=game, arriving=arriving, during=[press, release])

        assert arriving.arrivals == []

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('wheel_button', [4, 5])
    def test_the_wheels_press_and_release_are_dropped(self, isolated_scene_manager, wheel_button):
        """Pygame also gives a wheel's turn as a press and release of button 4 or 5."""
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[
                _mouse_button(pygame.MOUSEBUTTONDOWN, button=wheel_button),
                _mouse_button(pygame.MOUSEBUTTONUP, button=wheel_button),
            ],
        )

        assert arriving.arrivals == []

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind_name', BUTTON_KINDS)
    @pytest.mark.parametrize('is_held_before', [False, True])
    def test_a_ride_that_follows_a_ride_lets_go_the_same(
        self, isolated_scene_manager, kind_name, is_held_before
    ):
        """The arriving scene asks for the next ride; the button is let go in that one."""
        press, release, *_rest = INPUT_KINDS[kind_name].pushed_during
        game = _start_held_input_game(isolated_scene_manager)
        next_game = HeldInputGame(options=game.options)
        last_game = HeldInputGame(options=game.options)
        if is_held_before:
            step(isolated_scene_manager, press)
        game.transition_to(next_game, FadeTransition(duration=RIDE_SECONDS))
        step(isolated_scene_manager)
        step(isolated_scene_manager, *([] if is_held_before else [press]))
        next_game.transition_to(last_game, FadeTransition(duration=RIDE_SECONDS))
        step_until_transition_ends(isolated_scene_manager)
        step(isolated_scene_manager)
        if isolated_scene_manager._active_transition is None:
            pytest.fail('The second ride does not play')
        step(isolated_scene_manager, release)
        step_until_transition_ends(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is last_game
        assert next_game.arrivals == []
        assert [name for name, _number in last_game.arrivals] == (
            [pygame.event.event_name(release.type)] if is_held_before else []
        )

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind_name', BUTTON_KINDS)
    def test_a_ride_replaced_before_it_starts_changes_nothing(
        self, isolated_scene_manager, kind_name
    ):
        """Asked for twice in one frame, the last ride plays, and drops what is pressed in it."""
        press, release, *_rest = INPUT_KINDS[kind_name].pushed_during
        game = _start_held_input_game(isolated_scene_manager)
        replaced_game = HeldInputGame(options=game.options)
        arriving = HeldInputGame(options=game.options)
        game.transition_to(replaced_game, FadeTransition(duration=RIDE_SECONDS))
        _ride(isolated_scene_manager, leaving=game, arriving=arriving, during=[press])
        step(isolated_scene_manager, release)

        assert isolated_scene_manager.active_scene is arriving
        assert replaced_game.arrivals == arriving.arrivals == []

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('is_held_before', [False, True])
    @pytest.mark.parametrize('kind_name', ['joystick-button', 'controller-button'])
    def test_a_device_unplugged_with_its_button_down(
        self, isolated_scene_manager, kind_name, is_held_before
    ):
        """SDL lets its buttons go as it goes: the release follows its press, as any other."""
        kind = INPUT_KINDS[kind_name]
        press, release, *_rest = kind.pushed_during
        device = required(kind.device, what="the button's device")
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        if is_held_before:
            step(isolated_scene_manager, press)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[*([] if is_held_before else [press]), release, *_removal_of(descriptor=device)],
        )

        expected = [pygame.event.event_name(release.type)] if is_held_before else []
        assert [name for name, _number in arriving.arrivals] == [*expected, 'device removed']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind_name', BUTTON_KINDS)
    def test_a_press_on_one_pause_screen_let_go_on_the_next_is_not_the_games(
        self, isolated_scene_manager, kind_name
    ):
        """The game never had the press, so it gets no release at either resume."""
        press, release, *_rest = INPUT_KINDS[kind_name].pushed_during
        game = _start_held_input_game(isolated_scene_manager)
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, press)
        _resume_from_the_pause_screen(isolated_scene_manager, game)
        if isolated_scene_manager.active_scene is not game:
            pytest.fail('The first pause screen never resumed the game')
        _open_the_pause_screen(isolated_scene_manager, game)
        if not isinstance(isolated_scene_manager.active_scene, PauseScene):
            pytest.fail('The second pause screen never came up')
        step(isolated_scene_manager, release)
        _resume_from_the_pause_screen(isolated_scene_manager, game)

        assert isolated_scene_manager.active_scene is game
        assert pygame.event.event_name(release.type) not in {
            name for name, number in game.arrivals if number != pygame.K_SPACE
        }

    @pytest.mark.draws_frames
    def test_a_key_that_repeats_in_the_game_after_the_pause_screen_is_the_games(
        self, isolated_scene_manager
    ):
        """Pressed on the pause screen, it repeats in the game: a later pause keeps its release."""
        game = _start_held_input_game(isolated_scene_manager)
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN))
        _resume_from_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN))
        if not game.actions.is_held(WALK_ACTION):
            pytest.fail('The repeat never reached the game')
        # Held, but never pressed in the game: its press was the pause screen's, and a repeat is
        # no press (bugs/2026-12-19-a-held-key-repeats-its-action.md)
        assert not game.actions.just_pressed(WALK_ACTION)
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN), _key_right(pygame.KEYUP))
        _resume_from_the_pause_screen(isolated_scene_manager, game)

        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    def test_a_new_run_knows_no_press_of_the_last_one(self, isolated_scene_manager):
        """A run that ended in mid-ride leaves no dropped press to the next."""
        game = _start_held_input_game(isolated_scene_manager)
        arriving = HeldInputGame(options=game.options)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[_key_right(pygame.KEYDOWN)],
        )
        isolated_scene_manager.begin_run()
        step(isolated_scene_manager, _key_right(pygame.KEYUP))

        assert arriving.arrivals == [('KeyUp', pygame.K_RIGHT)]

    @pytest.mark.draws_frames
    def test_a_key_held_since_before_the_run_let_go_on_the_pause_screen_is_the_games(
        self, isolated_scene_manager
    ):
        """Its press was never seen: the game may hold the key, so it gets the release."""
        game = _start_held_input_game(isolated_scene_manager)
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN))
        isolated_scene_manager.begin_run()
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _key_right(pygame.KEYUP))
        _resume_from_the_pause_screen(isolated_scene_manager, game)

        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    def test_a_press_on_a_takeover_with_nothing_behind_it_is_a_scenes(self, isolated_scene_manager):
        """A dialog a game opens with takes over from no scene: its press is as any scene's.

        So is the release, however much later: here on a pause screen over the next scene.
        """
        opening = _start_held_input_game(isolated_scene_manager, game_class=OpensTheGame)
        if opening.takes_over_input:
            pytest.fail('A scene waits behind the opening screen')
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN))
        game = HeldInputGame(options=opening.options)
        opening.next_scene = game
        step(isolated_scene_manager)
        _open_the_pause_screen(isolated_scene_manager, game)
        if not isinstance(isolated_scene_manager.active_scene, PauseScene):
            pytest.fail('The pause screen never came up')
        step(isolated_scene_manager, _key_right(pygame.KEYUP))
        _resume_from_the_pause_screen(isolated_scene_manager, game)

        assert isolated_scene_manager.active_scene is game
        assert ('KeyUp', pygame.K_RIGHT) in game.arrivals

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('ride_to', ['another-game', 'the-pause-screen'])
    @pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=SAVED_RIDE_INPUT_SEEDS))
    def test_random_input_around_rides_never_splits_a_press_from_its_release(
        self, isolated_scene_manager, seed_case, ride_to, request
    ):
        """The class invariant: each press and release arrives exactly where it should.

        Over random presses, key repeats and releases, a few a frame, with rides in between: the
        games get a press unless a ride (or the pause screen) took it, and a release just when
        its press was delivered, also one let go on the pause screen.
        """
        # A failure reports the seed (glitchygames/testing/regressed_seeds.py)
        seed = regressed_seeds.resolve_seed(
            seed_case,
            node=request.node,
            saved_in='in SAVED_RIDE_INPUT_SEEDS (test_pause_screen.py)',
        )
        self._play_random_input(isolated_scene_manager, seed=seed, ride_to=ride_to)

    @staticmethod
    def _play_random_input(
        scene_manager: GoldenTraceSceneManager, *, seed: int, ride_to: str
    ) -> None:
        chance = random.Random(seed)
        player = RandomButtonPlayer(chance=chance)
        game = _start_held_input_game(scene_manager)
        arrivals = game.arrivals
        arrivals.clear()

        for _frame in range(RANDOM_INPUT_FRAMES):
            is_riding = scene_manager._active_transition is not None
            active_scene = scene_manager.active_scene
            step(scene_manager, *player.frame_input(active_scene=active_scene, is_riding=is_riding))
            if chance.random() > RIDE_CHANCE:
                continue
            # Asked by the scene active now: in a ride that is the arriving one, whose ride then
            # follows this one, and a second request before that ride starts replaces the first
            asking_scene = required(scene_manager.active_scene, what='the active scene')
            destination: Scene = game
            if isinstance(asking_scene, HeldInputGame):
                if ride_to == 'the-pause-screen':
                    destination = PauseScene(options=game.options)
                else:
                    destination = game = HeldInputGame(options=game.options)
                    game.arrivals = arrivals
            asking_scene.transition_to(destination, FadeTransition(duration=RIDE_SECONDS))
        _finish_rides(scene_manager)
        # Back in the game, which the releases a pause screen kept then reach
        last_scene = scene_manager.active_scene
        if isinstance(last_scene, PauseScene):
            last_scene.transition_to(game, FadeTransition(duration=RIDE_SECONDS))
            _finish_rides(scene_manager)

        assert scene_manager.active_scene is game
        assert player.unseen_release_count, 'No ride dropped a press'
        assert Counter(arrivals) == Counter(player.expected_arrivals)


class TestARideAroundAPause:
    """A ride and a takeover each hand input on: each value arrives once, the latest last."""

    @pytest.mark.draws_frames
    def test_motion_in_a_ride_to_the_pause_screen_reaches_the_game_once_at_the_resume(
        self, isolated_scene_manager
    ):
        game = _start_held_input_game(isolated_scene_manager)
        screen = PauseScene(options=game.options)
        game.arrivals.clear()
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=screen,
            during=[_joystick_stick_x(0.5), _joystick_stick_x(1.0)],
        )
        assert game.arrivals == []

        _resume_from_the_pause_screen(isolated_scene_manager, screen)
        step(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game
        assert game.arrivals == [('JoyAxisMotion', 1.0)]

    @pytest.mark.draws_frames
    def test_motion_on_the_pause_screen_arrives_before_the_motion_of_the_ride_back(
        self, isolated_scene_manager
    ):
        game = _start_held_input_game(isolated_scene_manager)
        _open_the_pause_screen(isolated_scene_manager, game)
        screen = required(isolated_scene_manager.active_scene, what='the pause screen')
        game.arrivals.clear()
        step(isolated_scene_manager, _joystick_stick_x(0.5), _hat(HAT_PUSHED_RIGHT))

        _ride(
            isolated_scene_manager,
            leaving=screen,
            arriving=game,
            during=[_joystick_stick_x(0.25), _joystick_stick_x(1.0)],
        )
        step(isolated_scene_manager)

        assert game.arrivals == [
            ('JoyAxisMotion', 0.5),
            ('JoyHatMotion', HAT_PUSHED_RIGHT),
            ('JoyAxisMotion', 1.0),
        ]

    @pytest.mark.draws_frames
    def test_a_takeover_that_hands_back_on_the_rides_motion_gives_each_value_once(
        self, isolated_scene_manager
    ):
        """The ride's stick motion resumes the game; the hat, held after it, goes to the game."""

        class StickResumedPauseScreen(PauseScene):
            """A pause screen any stick motion resumes."""

            @override
            def on_joy_axis_motion_event(self: Self, event: JoyAxisEvent) -> None:
                """Resume the game."""
                del event
                game.unpause()

        game = _start_held_input_game(isolated_scene_manager)
        screen = StickResumedPauseScreen(options=game.options)
        game.arrivals.clear()
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=screen,
            during=[_joystick_stick_x(1.0), _hat(HAT_PUSHED_RIGHT)],
        )
        step(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game
        assert game.arrivals == [('JoyAxisMotion', 1.0), ('JoyHatMotion', HAT_PUSHED_RIGHT)]

    @pytest.mark.draws_frames
    def test_a_hand_back_asked_for_in_the_ride_gives_each_value_once(self, isolated_scene_manager):
        """A dialog that asked to hand back while its ride ran does so as the ride's input ends."""
        game = _start_held_input_game(isolated_scene_manager)
        dialog = InputConfirmationDialogScene(game, options=game.options)
        game.arrivals.clear()
        game.transition_to(dialog, FadeTransition(duration=RIDE_SECONDS))
        step(isolated_scene_manager)
        dialog.next_scene = game
        step(isolated_scene_manager, _joystick_stick_x(0.5), _hat(HAT_PUSHED_RIGHT))
        step(isolated_scene_manager, _joystick_stick_x(1.0))
        assert isolated_scene_manager.active_scene is dialog

        step_until_transition_ends(isolated_scene_manager)
        # The ride is over before its motion is delivered, so the first one hands back
        assert isolated_scene_manager.active_scene is game
        step(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game
        assert game.arrivals == [('JoyHatMotion', HAT_PUSHED_RIGHT), ('JoyAxisMotion', 1.0)]

    @pytest.mark.draws_frames
    def test_a_game_that_pauses_on_the_rides_motion_is_not_given_it_again(
        self, isolated_scene_manager
    ):
        """The arriving game pauses as the ride's motion reaches it, and resumes."""

        class StickPausedGame(HeldInputGame):
            """A game any stick motion pauses."""

            @override
            def on_joy_axis_motion_event(self: Self, event: JoyAxisEvent) -> None:
                """Take the motion, then pause."""
                super().on_joy_axis_motion_event(event)
                self.pause()

        game = _start_held_input_game(isolated_scene_manager)
        arriving = StickPausedGame(options=game.options)
        _ride(
            isolated_scene_manager,
            leaving=game,
            arriving=arriving,
            during=[_joystick_stick_x(1.0), _hat(HAT_PUSHED_RIGHT)],
        )
        step(isolated_scene_manager)
        screen = isolated_scene_manager.active_scene
        assert isinstance(screen, PauseScene)
        step(isolated_scene_manager, _hat(HAT_CENTERED))
        _resume_from_the_pause_screen(isolated_scene_manager, screen)

        assert isolated_scene_manager.active_scene is arriving
        assert arriving.arrivals == [
            ('JoyAxisMotion', 1.0),
            ('JoyHatMotion', HAT_PUSHED_RIGHT),
            ('JoyHatMotion', HAT_CENTERED),
        ]


def _wheel_button(event_type: int, *, button: int) -> pygame.event.Event:
    """Return half a notch of the wheel, as pygame posts it: a press or release of 4 or 5."""
    return pygame.event.Event(event_type, pos=(5, 5), button=button)


class WheelGame(HeldInputGame):
    """A game that takes notches as clicks, and asks for a dialog on one (``open_dialog``)."""

    open_dialog: Callable[[WheelGame], None] | None = None

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Start with no drop seen."""
        super().__init__(options=options)
        self.drops: list[int] = []

    @override
    def on_mouse_scroll_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Open the dialog, if there is one to open."""
        self._open_the_dialog()

    @override
    def on_mouse_scroll_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Open the dialog, if there is one to open."""
        self._open_the_dialog()

    def _open_the_dialog(self: Self) -> None:
        """Open the dialog, if there is one to open: either notch does."""
        if self.open_dialog is not None:
            self.open_dialog(self)

    @override
    def on_mouse_motion_event(self: Self, event: events.MouseMotionEvent) -> None:
        """Nothing follows the pointer."""

    @override
    def on_mouse_drop_event(self: Self, event: MouseButtonEvent, trigger: object) -> None:
        """Note which button's drop it is."""
        self.drops.append(event.button)


class NotchlessGame(HeldInputGame):
    """A game that takes no notch as a click."""

    WHEEL_NOTCHES_ARE_CLICKS = False


def _leave_dialog() -> Scene | None:
    """Choose to go back to the scene the dialog was shown over."""


@pytest.mark.draws_frames
@pytest.mark.parametrize('button', [pygame.BUTTON_WHEELUP, pygame.BUTTON_WHEELDOWN])
class TestANotchIsLetGoWhereItWasPressed:
    """A notch's release goes where its press went, whether or not the scenes take notches.

    bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md. The dialogs take none
    (``Scene.WHEEL_NOTCHES_ARE_CLICKS``), the pause screen does.
    """

    @pytest.mark.parametrize('switches_at_once', [True, False])
    def test_a_notch_that_opens_a_dialog_is_let_go_in_the_game(
        self, isolated_scene_manager, button, switches_at_once
    ):
        """The release comes to the dialog, which must not hide it from the game behind."""

        def open_dialog(game: WheelGame) -> None:
            dialog = _confirmation_dialog(game, then=_leave_dialog)
            if switches_at_once:
                isolated_scene_manager.switch_to_scene(dialog)
            else:
                game.next_scene = dialog

        game = _start_held_input_game(isolated_scene_manager, game_class=WheelGame)
        assert isinstance(game, WheelGame)
        game.open_dialog = open_dialog
        game.arrivals.clear()
        step(
            isolated_scene_manager,
            _wheel_button(pygame.MOUSEBUTTONDOWN, button=button),
            _wheel_button(pygame.MOUSEBUTTONUP, button=button),
        )
        dialog = isolated_scene_manager.active_scene
        assert isinstance(dialog, ConfirmationDialogScene)
        _choose_the_only_choice(isolated_scene_manager, dialog)

        assert isolated_scene_manager.active_scene is game
        assert game.arrivals == [('MouseButtonDown', button), ('MouseButtonUp', button)]
        assert game.mouse_buttons_held == set()

    def test_a_game_that_takes_none_gets_no_lone_release(self, isolated_scene_manager, button):
        """The press was withheld from the game; the pause screen must not keep its release."""
        game = _start_held_input_game(isolated_scene_manager, game_class=NotchlessGame)
        game.arrivals.clear()
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONDOWN, button=button))
        _open_the_pause_screen(isolated_scene_manager, game)
        screen = isolated_scene_manager.active_scene
        assert isinstance(screen, PauseScene)
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONUP, button=button))
        _resume_from_the_pause_screen(isolated_scene_manager, screen)

        assert isolated_scene_manager.active_scene is game
        assert 'MouseButtonUp' not in [name for name, _number in game.arrivals]

    def test_a_press_an_earlier_game_had_is_not_let_go_in_one_that_takes_none(
        self, isolated_scene_manager, button
    ):
        """A scene had the press, but not this one, which takes no notch: nothing is kept."""
        first_game = _start_held_input_game(isolated_scene_manager, game_class=WheelGame)
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONDOWN, button=button))
        game = NotchlessGame(options=first_game.options)
        isolated_scene_manager.switch_to_scene(game)
        _open_the_pause_screen(isolated_scene_manager, game)
        screen = isolated_scene_manager.active_scene
        assert isinstance(screen, PauseScene)
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONUP, button=button))
        _resume_from_the_pause_screen(isolated_scene_manager, screen)

        assert isolated_scene_manager.active_scene is game
        assert 'MouseButtonUp' not in [name for name, _number in game.arrivals]

    def test_a_press_only_the_pause_screen_had_is_kept_for_nobody(
        self, isolated_scene_manager, button
    ):
        """It is let go on a dialog opened over the pause screen: the game saw no press."""
        game = _start_held_input_game(isolated_scene_manager)
        _open_the_pause_screen(isolated_scene_manager, game)
        screen = required(isolated_scene_manager.active_scene, what='the pause screen')
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONDOWN, button=button))
        screen.next_scene = _confirmation_dialog(game, then=_leave_dialog)
        step(isolated_scene_manager)
        dialog = required(isolated_scene_manager.active_scene, what='the dialog')
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONUP, button=button))
        _choose_the_only_choice(isolated_scene_manager, dialog)

        assert isolated_scene_manager.active_scene is game
        assert 'MouseButtonUp' not in [name for name, _number in game.arrivals]

    def test_a_press_a_dialog_withheld_is_not_let_go_in_the_game(
        self, isolated_scene_manager, button
    ):
        """The dialog closes between the two halves of the notch."""
        game = _start_held_input_game(isolated_scene_manager)
        _opening(lambda game: _confirmation_dialog(game, then=_leave_dialog))(
            isolated_scene_manager, game
        )
        dialog = required(isolated_scene_manager.active_scene, what='the dialog')
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONDOWN, button=button))
        _choose_the_only_choice(isolated_scene_manager, dialog)
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONUP, button=button))

        assert isolated_scene_manager.active_scene is game
        assert 'MouseButtonUp' not in [name for name, _number in game.arrivals]

    def test_a_notch_let_go_on_a_dialog_leaves_no_drag(self, isolated_scene_manager, button):
        """Pressed and moved in the game: the next plain click there is no drop."""
        game = _start_held_input_game(isolated_scene_manager, game_class=WheelGame)
        assert isinstance(game, WheelGame)
        step(
            isolated_scene_manager,
            _wheel_button(pygame.MOUSEBUTTONDOWN, button=button),
            pygame.event.Event(pygame.MOUSEMOTION, pos=(6, 6), rel=(1, 1), buttons=(0, 0, 0)),
        )
        _opening(lambda game: _confirmation_dialog(game, then=_leave_dialog))(
            isolated_scene_manager, game
        )
        dialog = required(isolated_scene_manager.active_scene, what='the dialog')
        step(isolated_scene_manager, _wheel_button(pygame.MOUSEBUTTONUP, button=button))
        _choose_the_only_choice(isolated_scene_manager, dialog)
        step(
            isolated_scene_manager,
            _wheel_button(pygame.MOUSEBUTTONDOWN, button=pygame.BUTTON_RIGHT),
            _wheel_button(pygame.MOUSEBUTTONUP, button=pygame.BUTTON_RIGHT),
        )

        assert isolated_scene_manager.active_scene is game
        assert game.drops == []


class NotchTakingDialog(ConfirmationDialogScene):
    """A confirmation dialog that takes notches as clicks, as a game's own dialog may."""

    WHEEL_NOTCHES_ARE_CLICKS = True


# A box that scrolls, at the top left of the screen, and where the pointer is over it and off it
LINES_THAT_SCROLL = '\n'.join(f'line {number}' for number in range(40))
OVER_THE_BOX = (5, 5)
OFF_THE_BOX = (300, 300)


def _box_that_scrolls(*, scene: Scene) -> MultiLineTextBox:
    return MultiLineTextBox(
        x=0,
        y=0,
        width=60,
        height=60,
        text=LINES_THAT_SCROLL,
        parent=scene,
        groups=scene.all_sprites,
    )


def _notch_half(event_type: int, *, button: int, position: tuple[int, int]) -> pygame.event.Event:
    return pygame.event.Event(event_type, pos=position, button=button)


@pytest.mark.draws_frames
@pytest.mark.parametrize('button', [pygame.BUTTON_WHEELUP, pygame.BUTTON_WHEELDOWN])
class TestANotchIsWhollyTheBoxsOrWhollyTheScenes:
    """A scene gets both halves of a notch or neither, and is left holding nothing.

    Who gets a notch is decided at its press, by the box under the pointer then; its release goes
    the same way.

    bugs/2026-12-16-multi-line-text-box-ignores-the-wheel-and-a-new-width.md
    """

    @pytest.mark.parametrize('dialog_takes_notches', [True, False])
    def test_a_notch_that_opens_a_dialog_with_a_box_is_let_go_in_the_game(
        self, isolated_scene_manager, mocker, button, dialog_takes_notches
    ):
        """The game had the press; the release lands over a box in the dialog it opened."""
        mocker.patch('pygame.mouse.get_pos', return_value=OVER_THE_BOX)
        dialog_class = NotchTakingDialog if dialog_takes_notches else ConfirmationDialogScene
        boxes: list[MultiLineTextBox] = []

        def open_dialog(game: WheelGame) -> None:
            dialog = dialog_class(
                game,
                title='Leave?',
                message='',
                choices=[ConfirmationChoice(label='Go on', on_choose=_leave_dialog)],
                cancel_choice=0,
                options=game.options,
            )
            boxes.append(_box_that_scrolls(scene=dialog))
            isolated_scene_manager.switch_to_scene(dialog)

        game = _start_held_input_game(isolated_scene_manager, game_class=WheelGame)
        assert isinstance(game, WheelGame)
        game.open_dialog = open_dialog
        game.arrivals.clear()
        step(
            isolated_scene_manager,
            _notch_half(pygame.MOUSEBUTTONDOWN, button=button, position=OVER_THE_BOX),
            _notch_half(pygame.MOUSEBUTTONUP, button=button, position=OVER_THE_BOX),
        )
        dialog = required(isolated_scene_manager.active_scene, what='the dialog')
        assert isinstance(dialog, ConfirmationDialogScene)
        boxes[0].deactivate()
        dialog.all_sprites.remove(boxes[0])
        _choose_the_only_choice(isolated_scene_manager, dialog)

        assert isolated_scene_manager.active_scene is game
        assert game.arrivals == [('MouseButtonDown', button), ('MouseButtonUp', button)]
        assert game.mouse_buttons_held == set()

    @pytest.mark.parametrize(
        'pressed_over_the_box', [True, False], ids=['pressed over the box', 'let go over the box']
    )
    def test_a_notch_split_across_frames_is_whole(
        self, isolated_scene_manager, mocker, button, pressed_over_the_box
    ):
        """Posted halves may come in different frames, the pointer crossing the box's edge."""
        pressed_at, released_at = (
            (OVER_THE_BOX, OFF_THE_BOX) if pressed_over_the_box else (OFF_THE_BOX, OVER_THE_BOX)
        )
        pointer = mocker.patch('pygame.mouse.get_pos', return_value=pressed_at)
        game = _start_held_input_game(isolated_scene_manager, game_class=WheelGame)
        box = _box_that_scrolls(scene=game)
        game.arrivals.clear()

        step(
            isolated_scene_manager,
            _notch_half(pygame.MOUSEBUTTONDOWN, button=button, position=pressed_at),
        )
        pointer.return_value = released_at
        step(
            isolated_scene_manager,
            _notch_half(pygame.MOUSEBUTTONUP, button=button, position=released_at),
        )

        both_halves = [('MouseButtonDown', button), ('MouseButtonUp', button)]
        assert game.arrivals == ([] if pressed_over_the_box else both_halves)
        assert game.mouse_buttons_held == set()
        box.deactivate()


class PausesOnRightRelease(HeldInputGame):
    """A game that asks for the pause screen when RIGHT is let go (a takeover on a release)."""

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Pause on RIGHT's release, after keeping it."""
        super().on_key_up_event(event)
        if event.key == pygame.K_RIGHT:
            self.pause()


class TouchableSprite(Sprite):
    """A sprite that lists the mouse releases the scene's hit test hands it."""

    def __init__(self: Self, **kwargs: Any) -> None:
        """Make the sprite, with no release handed to it."""
        super().__init__(**kwargs)
        self.releases: list[int] = []

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release."""
        self.releases.append(event.button)


class ClickableGame(HeldInputGame):
    """A game whose left-button release goes on to the base scene's sprite hit test."""

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Put a touchable sprite under the mouse's corner."""
        super().__init__(options=options)
        self.touchable = TouchableSprite(x=0, y=0, width=8, height=8, groups=self.all_sprites)

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release, then hit-test it against the sprites as the base scene does."""
        super().on_left_mouse_button_up_event(event)
        Scene.on_left_mouse_button_up_event(self, event)


class CapturingClickableGame(ClickableGame):
    """The clickable game, handing the left press to its sprites as the base scene does."""

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the press, then hand it to the sprites under it as the base scene does."""
        super().on_left_mouse_button_down_event(event)
        Scene.on_left_mouse_button_down_event(self, event)


class KeyNotingSprite(Sprite):
    """A focused sprite that notes the key presses and releases the scene hands it."""

    def __init__(self: Self, **kwargs: Any) -> None:
        """Make the sprite, focused, with no key handed to it."""
        super().__init__(**kwargs)
        self.is_active = True
        self.keys_pressed: list[int] = []
        self.keys_released: list[int] = []

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Note the press."""
        self.keys_pressed.append(event.key)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Note the release."""
        self.keys_released.append(event.key)


class FocusedSpriteGame(HeldInputGame):
    """A game with a focused sprite, handed every key press but SPACE (the pause key).

    The game feeds each press to its own maps, then hands every one but SPACE to the base scene,
    as a game with widgets does: the base scene's focus dispatch gives it to the sprite and notes
    the key capture. Its release goes through ``Scene.on_key_up_event`` as in any game.
    """

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Put a focused sprite in the game."""
        super().__init__(options=options)
        self.focused = KeyNotingSprite(x=0, y=0, width=8, height=8, groups=self.all_sprites)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Feed the press to the game's maps; hand any key but SPACE to the base scene."""
        super().on_key_down_event(event)
        # Game feeds only its pause map (as PaddleSlap does), so the base scene is called by
        # name, as a game that skips a parent's handler does
        if event.key != pygame.K_SPACE:
            Scene.on_key_down_event(self, event)


class EveryReleaseTouchableSprite(Sprite):
    """A sprite that lists each release handed to it, by the handler it came through."""

    def __init__(self: Self, **kwargs: Any) -> None:
        """Make the sprite, with no release handed to it."""
        super().__init__(**kwargs)
        self.releases: list[tuple[str, int]] = []

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release."""
        self.releases.append(('left', event.button))

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release."""
        self.releases.append(('generic', event.button))


class EveryReleaseCapturingGame(HeldInputGame):
    """A game handing the left button's presses and releases to its sprites as the base scene does.

    Both halves of each, the left button's own handler and the generic one, go on to the base
    scene, which hands them to the sprite under the mouse's corner, and reports a release it
    should have handed out but could not.
    """

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Put a touchable sprite under the mouse's corner."""
        super().__init__(options=options)
        self.touchable = EveryReleaseTouchableSprite(
            x=0, y=0, width=8, height=8, groups=self.all_sprites
        )

    @override
    def on_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the press, then hand it to the base scene."""
        super().on_mouse_button_down_event(event)
        Scene.on_mouse_button_down_event(self, event)

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the press, then hand it to the base scene."""
        super().on_left_mouse_button_down_event(event)
        Scene.on_left_mouse_button_down_event(self, event)

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release, then hand it to the base scene."""
        super().on_mouse_button_up_event(event)
        Scene.on_mouse_button_up_event(self, event)

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release, then hand it to the base scene."""
        super().on_left_mouse_button_up_event(event)
        Scene.on_left_mouse_button_up_event(self, event)


def _held_through_a_switch(scene_manager: GoldenTraceSceneManager) -> EveryReleaseCapturingGame:
    """Press in the game, then switch to another; the other gets the release.

    Returns:
        The scene the release goes to.

    """
    game = _start_held_input_game(scene_manager, game_class=EveryReleaseCapturingGame)
    step(scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN))
    next_game = EveryReleaseCapturingGame(options=game.options)
    scene_manager.switch_to_scene(next_game)
    step(scene_manager)
    return next_game


def _held_through_a_fade(scene_manager: GoldenTraceSceneManager) -> EveryReleaseCapturingGame:
    """Press in the game, then fade to another; the other gets the release.

    Returns:
        The scene the release goes to.

    """
    game = _start_held_input_game(scene_manager, game_class=EveryReleaseCapturingGame)
    step(scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN))
    next_game = EveryReleaseCapturingGame(options=game.options)
    game.transition_to(next_game, FadeTransition(duration=0.25))
    step(scene_manager)
    step_until_transition_ends(scene_manager)
    return next_game


def _held_through_a_pause_and_resume(
    scene_manager: GoldenTraceSceneManager,
) -> EveryReleaseCapturingGame:
    """Press on the pause screen, then resume; the game gets the release.

    Returns:
        The scene the release goes to.

    """
    game = _start_held_input_game(scene_manager, game_class=EveryReleaseCapturingGame)
    _open_the_pause_screen(scene_manager, game)
    step(scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN))
    _resume_from_the_pause_screen(scene_manager, required(scene_manager.active_scene, what='pause'))
    step(scene_manager)
    if not isinstance(game, EveryReleaseCapturingGame):
        pytest.fail(f'The game is a {type(game)}')
    return game


# Each way a button can be held into a scene that never saw its press
HELD_INTO_A_SCENE = [
    pytest.param(_held_through_a_switch, id='switch'),
    pytest.param(_held_through_a_fade, id='fade'),
    pytest.param(_held_through_a_pause_and_resume, id='pause-and-resume'),
]


class AnyReleaseTouchableSprite(Sprite):
    """A sprite that lists the releases it gets through the handler every button shares."""

    def __init__(self: Self, **kwargs: Any) -> None:
        """Make the sprite, with no release handed to it."""
        super().__init__(**kwargs)
        self.releases: list[int] = []

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release."""
        self.releases.append(event.button)


class AnyButtonClickableGame(HeldInputGame):
    """A game whose releases go on to the base scene's handler for any button.

    The left button's own handler keeps the release (HeldInputGame's), so the base scene's generic
    one hit-tests it itself.
    """

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Put a touchable sprite under the mouse's corner."""
        super().__init__(options=options)
        self.touchable = AnyReleaseTouchableSprite(
            x=0, y=0, width=8, height=8, groups=self.all_sprites
        )

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the release, then hand it to the base scene."""
        super().on_mouse_button_up_event(event)
        Scene.on_mouse_button_up_event(self, event)


# Each way a takeover can start other than next_scene: a direct switch, and a transition
def _switch_to_pause_screen(scene_manager: GoldenTraceSceneManager, game: HeldInputGame) -> None:
    scene_manager.switch_to_scene(PauseScene(options=game.options))
    step(scene_manager)


def _transition_to_pause_screen(
    scene_manager: GoldenTraceSceneManager, game: HeldInputGame
) -> None:
    game.transition_to(PauseScene(options=game.options), FadeTransition(duration=0.25))
    step(scene_manager)
    step_until_transition_ends(scene_manager)


DIRECT_TAKEOVERS = [
    pytest.param(_switch_to_pause_screen, id='switch-to-scene'),
    pytest.param(_transition_to_pause_screen, id='transition-to'),
]


class TakeoverCountingGame(HeldInputGame):
    """A held-input game that counts how often it is told a takeover began over it."""

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Start with no takeover told."""
        super().__init__(options=options)
        self.takeovers_begun = 0

    @override
    def on_takeover_begins(self: Self) -> None:
        """Count the call."""
        self.takeovers_begun += 1


class TestOnTakeoverBegins:
    """``Scene.on_takeover_begins()``: once as a scene starts to wait behind a takeover.

    Whichever way the takeover begins (the ``next_scene`` setter, ``switch_to_scene``,
    ``transition_to``), once for it, never for an ordinary switch, and not again at the hand-back
    or when a dialog goes back to the dialog under it. Record:
    bugs/2026-12-13-input-box-leaves-key-repeat-on.md.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('open_takeover', 'hand_back'), HAND_BACKS)
    def test_a_takeover_begun_by_next_scene_or_a_pause_fires_once_and_not_at_the_hand_back(
        self, isolated_scene_manager, open_takeover, hand_back
    ):
        game = _start_held_input_game(isolated_scene_manager, game_class=TakeoverCountingGame)
        assert isinstance(game, TakeoverCountingGame)
        assert game.takeovers_begun == 0

        open_takeover(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        assert game.takeovers_begun == 1

        hand_back(isolated_scene_manager, takeover)
        step(isolated_scene_manager)

        assert game.takeovers_begun == 1

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('open_takeover', DIRECT_TAKEOVERS)
    def test_a_takeover_begun_by_switch_to_scene_or_transition_to_fires_once(
        self, isolated_scene_manager, open_takeover
    ):
        game = _start_held_input_game(isolated_scene_manager, game_class=TakeoverCountingGame)
        assert isinstance(game, TakeoverCountingGame)

        open_takeover(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        step(isolated_scene_manager, _key_right(pygame.KEYUP))
        _resume_from_the_pause_screen(isolated_scene_manager, takeover)
        step(isolated_scene_manager)

        assert game.takeovers_begun == 1

    @pytest.mark.draws_frames
    def test_registering_the_same_takeover_again_does_not_fire_again(self, isolated_scene_manager):
        game = _start_held_input_game(isolated_scene_manager, game_class=TakeoverCountingGame)
        assert isinstance(game, TakeoverCountingGame)
        _switch_to_pause_screen(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        assert isinstance(takeover, PauseScene)

        game.wait_behind_takeover(takeover=takeover)

        assert game.takeovers_begun == 1

    @pytest.mark.draws_frames
    def test_an_ordinary_switch_never_fires(self, isolated_scene_manager):
        game = _start_held_input_game(isolated_scene_manager, game_class=TakeoverCountingGame)
        assert isinstance(game, TakeoverCountingGame)
        assert Scene.PAUSES_PREVIOUS_SCENE is False

        game.next_scene = Scene(options=game.options)
        step(isolated_scene_manager)
        isolated_scene_manager.switch_to_scene(game)
        step(isolated_scene_manager)
        isolated_scene_manager.switch_to_scene(Scene(options=game.options))
        step(isolated_scene_manager)

        assert game.takeovers_begun == 0

    def test_the_default_does_nothing(self):
        assert Scene().on_takeover_begins() is None


class TestTheHandBackDelivery:
    """How what was kept reaches the game: once, in arrival order, however the takeover began.

    bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md (the review's round).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('open_takeover', 'hand_back'), HAND_BACKS)
    def test_each_hand_back_delivers_once(self, isolated_scene_manager, open_takeover, hand_back):
        game = _start_held_input_game(isolated_scene_manager)
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN), _controller_stick_x(32767))
        open_takeover(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        arrivals_before_the_takeover = len(game.arrivals)
        step(isolated_scene_manager, _key_right(pygame.KEYUP), _controller_stick_x(16000))
        hand_back(isolated_scene_manager, takeover)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        delivered = game.arrivals[arrivals_before_the_takeover:]
        assert delivered.count((pygame.event.event_name(pygame.KEYUP), pygame.K_RIGHT)) == 1
        assert delivered.count((pygame.event.event_name(pygame.CONTROLLERAXISMOTION), 16000)) == 1

    @pytest.mark.draws_frames
    def test_a_takeover_asked_for_during_the_delivery_keeps_its_own_input(
        self, isolated_scene_manager
    ):
        """A delivered release that pauses again: the second pause keeps for the game too.

        The review's probe: RIGHT's release, delivered at the resume, pauses the game again;
        the joystick button let go on the second pause screen must not stay held after it.
        """
        game = _start_held_input_game(isolated_scene_manager, game_class=PausesOnRightRelease)
        step(
            isolated_scene_manager,
            _key_right(pygame.KEYDOWN),
            _joystick_button(pygame.JOYBUTTONDOWN),
        )
        if not game.actions.is_held(FIRE_ACTION):
            pytest.fail('The joystick button was never held before the pause')
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _key_right(pygame.KEYUP))
        _resume_from_the_pause_screen(isolated_scene_manager, isolated_scene_manager.active_scene)
        step(isolated_scene_manager)
        second_pause = isolated_scene_manager.active_scene
        if not isinstance(second_pause, PauseScene):
            pytest.fail(f'The delivered release did not pause again: {second_pause}')

        assert second_pause.takes_over_input
        step(isolated_scene_manager, _joystick_button(pygame.JOYBUTTONUP))
        _resume_from_the_pause_screen(isolated_scene_manager, second_pause)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(FIRE_ACTION)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('open_takeover', 'hand_back'), HAND_BACKS)
    def test_device_changes_arrive_in_their_place_among_the_input(
        self, isolated_scene_manager, open_takeover, hand_back
    ):
        """A stick pushed, then its pad unplugged: the motion first, nothing of the pad after."""
        game = _start_held_input_game(isolated_scene_manager)
        open_takeover(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        arrivals_before_the_takeover = len(game.arrivals)
        step(isolated_scene_manager, _controller_stick_x(16000))
        step(isolated_scene_manager, *_removal_of(descriptor=STAND_IN_PAD))
        hand_back(isolated_scene_manager, takeover)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        delivered = game.arrivals[arrivals_before_the_takeover:]
        motion = (pygame.event.event_name(pygame.CONTROLLERAXISMOTION), 16000)
        removal = ('device removed', STAND_IN_PAD.instance_id)
        assert motion in delivered
        assert removal in delivered
        assert delivered.index(motion) < delivered.index(removal)
        assert STAND_IN_PAD.instance_id not in {
            instance_id for _type, instance_id, _number in game.control_values
        }

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('open_takeover', DIRECT_TAKEOVERS)
    def test_a_takeover_started_without_next_scene_keeps_input_too(
        self, isolated_scene_manager, open_takeover
    ):
        game = _start_held_input_game(isolated_scene_manager)
        step(isolated_scene_manager, _key_right(pygame.KEYDOWN))
        open_takeover(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        if not isinstance(takeover, PauseScene):
            pytest.fail(f'The pause screen never came up over the game, but {takeover}')

        assert takeover.takes_over_input
        step(isolated_scene_manager, _key_right(pygame.KEYUP))
        _resume_from_the_pause_screen(isolated_scene_manager, takeover)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'debug_key',
        [
            # F3 shows the overlay for a frame: its performance panel draws measured frame times
            pytest.param(
                pygame.K_F3,
                marks=pytest.mark.frames_vary(reason='the debug overlay draws measured times'),
                id='F3',
            ),
            pytest.param(pygame.K_F4, id='F4'),
        ],
    )
    def test_a_debug_key_pressed_on_the_pause_screen_is_never_the_games(
        self, isolated_scene_manager, debug_key
    ):
        """F3 and F4 pressed and let go on the pause screen: no release of theirs is delivered."""
        game = _start_held_input_game(isolated_scene_manager)
        _open_the_pause_screen(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        arrivals_before_the_takeover = len(game.arrivals)
        for _ in range(2):  # Twice: the overlay ends as it began
            step(isolated_scene_manager, _posted_key(event_type=pygame.KEYDOWN, key=debug_key))
            step(isolated_scene_manager, _posted_key(event_type=pygame.KEYUP, key=debug_key))
        _resume_from_the_pause_screen(isolated_scene_manager, takeover)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        delivered = game.arrivals[arrivals_before_the_takeover:]
        assert (pygame.event.event_name(pygame.KEYUP), debug_key) not in delivered

    @pytest.mark.draws_frames
    def test_a_kept_mouse_release_is_not_hit_tested_against_the_games_sprites(
        self, isolated_scene_manager
    ):
        """The owner's ruling (2026-12-13): the pointer's position was the takeover's."""
        game = _start_held_input_game(isolated_scene_manager, game_class=ClickableGame)
        assert isinstance(game, ClickableGame)
        # Live, a release over the sprite reaches it: the hit test can be seen
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN))
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP))
        if game.touchable.releases != [1]:
            pytest.fail(f'A live release never reached the sprite: {game.touchable.releases}')
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN))
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP))
        _resume_from_the_pause_screen(isolated_scene_manager, isolated_scene_manager.active_scene)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        assert 1 not in game.mouse_buttons_held
        assert game.mouse_releases_by_handler[-2:] == [('left', 1), ('generic', 1)]
        assert game.touchable.releases == [1]

    @pytest.mark.draws_frames
    def test_a_kept_mouse_release_ends_the_capture_of_its_press(self, isolated_scene_manager):
        """The sprite under the press gets none of it, and no later release, after the resume.

        bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md: a later release
        whose press the game never got is not the sprite's (its press was given to it once).
        """
        game = _start_held_input_game(isolated_scene_manager, game_class=CapturingClickableGame)
        assert isinstance(game, CapturingClickableGame)
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN))
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP))
        _resume_from_the_pause_screen(isolated_scene_manager, isolated_scene_manager.active_scene)
        step(isolated_scene_manager)

        step(
            isolated_scene_manager,
            pygame.event.Event(
                pygame.MOUSEBUTTONUP, pos=AWAY_FROM_THE_CORNER, button=1, touch=False
            ),
        )
        _draw_the_active_scene(isolated_scene_manager)

        assert game.mouse_releases_by_handler[-2:] == [('left', 1), ('generic', 1)]
        assert game.touchable.releases == []

    @pytest.mark.draws_frames
    def test_a_kept_key_release_goes_to_the_sprite_that_took_its_press(
        self, isolated_scene_manager
    ):
        """Tab pressed in a text box, let go of on the pause screen: the box gets the release.

        Key capture survives a takeover (``Scene.forget_key_captures`` runs only when the scene
        is left for good), so the kept release reaches the sprite its press went to. Unlike a
        kept mouse release, a key has no position the takeover's screen owned.
        """
        game = _start_held_input_game(isolated_scene_manager, game_class=FocusedSpriteGame)
        assert isinstance(game, FocusedSpriteGame)
        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_TAB))
        assert game.focused.keys_pressed == [pygame.K_TAB]
        _open_the_pause_screen(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        assert takeover is not game
        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYUP, key=pygame.K_TAB))
        assert game.focused.keys_released == []
        _resume_from_the_pause_screen(isolated_scene_manager, takeover)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        assert game.focused.keys_released == [pygame.K_TAB]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('hold_into_a_scene', HELD_INTO_A_SCENE)
    def test_a_release_whose_press_the_scene_never_saw_goes_nowhere_quietly(
        self, isolated_scene_manager, hold_into_a_scene
    ):
        """A button held into a scene, let go of over its sprite: no sprite gets it, nothing raises.

        The scene never saw the press, so it goes nowhere, quietly even under
        --no-unhandled-events, as a key-up whose press never reached the scene does (the owner,
        2026-12-17; bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md). The
        game's own handlers still hear of it, and nothing stays held: the next click is the
        sprite's.
        """
        scene = hold_into_a_scene(isolated_scene_manager)
        if isolated_scene_manager.active_scene is not scene:
            pytest.fail(f'The release would go to {isolated_scene_manager.active_scene}')
        if scene.options.get('no_unhandled_events') is not True:
            pytest.fail('The scene runs without --no-unhandled-events: nothing here could raise')

        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP))
        let_go_of_held = list(scene.touchable.releases)
        step(
            isolated_scene_manager,
            _mouse_button(pygame.MOUSEBUTTONDOWN),
            _mouse_button(pygame.MOUSEBUTTONUP),
        )
        _draw_the_active_scene(isolated_scene_manager)

        assert scene.mouse_releases_by_handler[:2] == [('left', 1), ('generic', 1)]
        assert let_go_of_held == []
        assert scene.touchable.releases == [('left', 1), ('generic', 1)]

    @pytest.mark.draws_frames
    def test_a_press_the_game_had_before_the_pause_is_let_go_of_to_its_sprite_after_the_resume(
        self, isolated_scene_manager
    ):
        """Pressed on the game's sprite, paused, resumed, then let go of: the sprite gets it.

        Not a lone release: the press was the game's, and a scene waiting behind a takeover keeps
        its presses (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md).
        Nothing raises under --no-unhandled-events, and the next click is the sprite's too.
        """
        game = _start_held_input_game(isolated_scene_manager, game_class=EveryReleaseCapturingGame)
        if not isinstance(game, EveryReleaseCapturingGame):
            pytest.fail(f'The game is a {type(game)}')
        if game.options.get('no_unhandled_events') is not True:
            pytest.fail('The game runs without --no-unhandled-events: nothing here could raise')
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN))
        _open_the_pause_screen(isolated_scene_manager, game)
        _resume_from_the_pause_screen(
            isolated_scene_manager, required(isolated_scene_manager.active_scene, what='pause')
        )
        step(isolated_scene_manager)
        if isolated_scene_manager.active_scene is not game:
            pytest.fail(f'The game was not resumed: {isolated_scene_manager.active_scene}')

        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP))
        let_go_of_held = list(game.touchable.releases)
        step(
            isolated_scene_manager,
            _mouse_button(pygame.MOUSEBUTTONDOWN),
            _mouse_button(pygame.MOUSEBUTTONUP),
        )
        _draw_the_active_scene(isolated_scene_manager)

        assert let_go_of_held == [('left', 1), ('generic', 1)]
        assert game.touchable.releases == [('left', 1), ('generic', 1)] * 2

    @pytest.mark.draws_frames
    @pytest.mark.unhandled_events_allowed(
        reason='with the flag a kept release raises, as no sprite gets it; this is who gets it'
    )
    @pytest.mark.parametrize('button', [1, 6], ids=['left', 'extra-button'])
    def test_the_generic_handler_does_not_hit_test_a_kept_release_either(
        self, isolated_scene_manager, button
    ):
        """The same ruling for ``Scene.on_mouse_button_up_event``: no sprite gets the release."""
        game = _start_held_input_game(isolated_scene_manager, game_class=AnyButtonClickableGame)
        assert isinstance(game, AnyButtonClickableGame)
        # Live, a release over the sprite reaches it: the hit test can be seen
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN, button=button))
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP, button=button))
        if game.touchable.releases != [button]:
            pytest.fail(f'A live release never reached the sprite: {game.touchable.releases}')
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN, button=button))
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP, button=button))
        _resume_from_the_pause_screen(isolated_scene_manager, isolated_scene_manager.active_scene)
        step(isolated_scene_manager)
        _draw_the_active_scene(isolated_scene_manager)

        releases_told = [told for told in game.mouse_releases_by_handler if told[0] == 'generic']
        assert releases_told == [('generic', button)] * 2
        assert game.touchable.releases == [button]


# Each mouse button's own release handler, as the mouse manager calls it (none: only the generic)
MOUSE_RELEASE_HANDLERS = [
    pytest.param(1, [('left', 1), ('generic', 1)], id='left'),
    pytest.param(2, [('middle', 2), ('generic', 2)], id='middle'),
    pytest.param(3, [('right', 3), ('generic', 3)], id='right'),
    pytest.param(6, [('generic', 6)], id='extra-button'),
]


class TestAMouseReleaseHandedBack:
    """A mouse button let go during a takeover reaches the game as the mouse manager gives one."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('button', 'handlers'), MOUSE_RELEASE_HANDLERS)
    def test_the_buttons_own_handler_then_the_generic_one(
        self, isolated_scene_manager, button, handlers
    ):
        game = _start_held_input_game(isolated_scene_manager)
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN, button=button))
        if button not in game.mouse_buttons_held:
            pytest.fail(f'Mouse button {button} was never held before the pause')
        _open_the_pause_screen(isolated_scene_manager, game)
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP, button=button))
        _resume_from_the_pause_screen(isolated_scene_manager, game)
        _draw_the_active_scene(isolated_scene_manager)

        assert game.mouse_releases_by_handler == handlers
        assert button not in game.mouse_buttons_held


# The marker game's walking speed: pixels per frame while WALK is held
MARKER_PIXELS_PER_FRAME = 1


class WalkingMarkerGame(HeldInputGame):
    """HeldInputGame with a marker that walks right a pixel each frame WALK is held.

    The marker is a sprite, so a recording compares where it is: a release delivered in one run
    and not the other moves it differently.
    """

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Put the marker at the left edge."""
        super().__init__(options=options)
        self.marker = Sprite(x=0, y=0, width=4, height=4, groups=self.all_sprites)
        self.marker.image.fill((250, 220, 40))
        self.marker.dirty = 1

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Walk while WALK is held."""
        super().dt_tick(dt)
        if self.actions.is_held(WALK_ACTION):
            self.marker.rect.x += MARKER_PIXELS_PER_FRAME
            self.marker.dirty = 1


# The recorded session's frames: RIGHT held, SPACE pauses, RIGHT let go on the pause screen,
# SPACE resumes, then the game runs on
RIGHT_PRESSED_FRAME = 1
PAUSED_FRAME = 3
RIGHT_RELEASED_FRAME = 5
RESUME_PRESSED_FRAME = 7
RESUME_RELEASED_FRAME = 8
RECORDED_SESSION_FRAMES = 14


def _pause_release_resume_script() -> InputScript:
    script = InputScript()
    script.at(RIGHT_PRESSED_FRAME, _key_right(pygame.KEYDOWN))
    script.at(PAUSED_FRAME, _space(pygame.KEYDOWN), _space(pygame.KEYUP))
    script.at(RIGHT_RELEASED_FRAME, _key_right(pygame.KEYUP))
    script.at(RESUME_PRESSED_FRAME, _space(pygame.KEYDOWN))
    script.at(RESUME_RELEASED_FRAME, _space(pygame.KEYUP))
    return script


class TestAHandBackReplays:
    """What a hand-back delivers is recorded and replays identically."""

    @pytest.mark.draws_frames
    def test_a_pause_release_and_resume_replays_without_divergence(self, tmp_path):
        """RIGHT let go on the pause screen stops the marker at the resume, live and replayed.

        The delivered release comes from the recorded events (the pause screen's batch), so the
        replay, pausing and resuming at the same frames, delivers it at the same frame.
        """
        recording_path = tmp_path / 'pause-release-resume.jsonl.gz'
        trace = record_trace(
            scene_class=WalkingMarkerGame,
            script=_pause_release_resume_script(),
            frame_count=RECORDED_SESSION_FRAMES,
            recording_path=recording_path,
            random_seed=RANDOM_SEED,
        )
        marker_positions = [
            sprite['rect'][0]
            for frame in trace['frames']
            for sprite in frame['sprites']
            if frame['scene'] == WalkingMarkerGame.__name__ and sprite['id'].startswith('Sprite')
        ]
        # Walked before the pause, and stood still once resumed
        assert marker_positions[0] < marker_positions[-1]
        assert (
            len(set(marker_positions[-(RECORDED_SESSION_FRAMES - RESUME_RELEASED_FRAME - 1) :]))
            == 1
        )

        result = replay_golden_recording(
            scene_class=WalkingMarkerGame,
            script=_pause_release_resume_script(),
            path=recording_path,
        )

        assert result.divergence is None
        assert result.frames_replayed == RECORDED_SESSION_FRAMES


# The ridden session's frames: the ride is asked for on the third tick, and the stick pushed in it
RIDE_ASKED_FOR_TICK = 3
STICK_PUSHED_FRAMES = {8: 0.5, 9: 1.0}
RIDDEN_SESSION_FRAMES = 40


class StickWalkingGame(WalkingMarkerGame):
    """Its marker walks while the stick is pushed."""

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Walk while the stick is pushed (and while WALK is held)."""
        super().dt_tick(dt)
        if self.actions.is_held(MOVE_ACTION):
            self.marker.rect.x += MARKER_PIXELS_PER_FRAME
            self.marker.dirty = 1


class RidingGame(StickWalkingGame):
    """Fades to a StickWalkingGame on its third tick."""

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Start with no tick counted."""
        super().__init__(options=options)
        self.ticks = 0

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Ask for the ride once."""
        super().dt_tick(dt)
        self.ticks += 1
        if self.ticks == RIDE_ASKED_FOR_TICK:
            self.transition_to(
                StickWalkingGame(options=self.options), FadeTransition(duration=0.25)
            )


class TestARideReplays:
    """What a ride delivers comes from the recorded events, so it replays at the same frame."""

    @pytest.mark.draws_frames
    def test_a_press_let_go_after_the_ride_replays_without_divergence(self, tmp_path):
        """The press is dropped, live and replayed, and so is its release long after the ride."""
        recording_path = tmp_path / 'press-in-a-ride.jsonl.gz'
        key_events = {
            min(STICK_PUSHED_FRAMES): _key_right(pygame.KEYDOWN),
            RIDDEN_SESSION_FRAMES - 5: _key_right(pygame.KEYUP),
        }
        with golden_game(scene_class=RidingGame, random_seed=RANDOM_SEED) as scene_manager:
            engine = required(scene_manager.game_engine, what='the engine')
            engine.start_trace_recording(path=recording_path)
            for frame in range(RIDDEN_SESSION_FRAMES):
                event = key_events.get(frame)
                if event is not None:
                    is_riding = scene_manager._active_transition is not None
                    assert is_riding is (event.type == pygame.KEYDOWN)
                step(scene_manager, *([] if event is None else [event]))
            arrived_game = scene_manager.active_scene
            assert type(arrived_game) is StickWalkingGame
            assert arrived_game.arrivals == []

        result = replay_golden_recording(
            scene_class=RidingGame, script=InputScript(), path=recording_path
        )

        assert result.divergence is None, result.report()
        assert result.frames_replayed == RIDDEN_SESSION_FRAMES

    @pytest.mark.draws_frames
    def test_a_stick_pushed_in_a_ride_replays_without_divergence(self, tmp_path):
        recording_path = tmp_path / 'ride.jsonl.gz'
        with golden_game(
            scene_class=RidingGame,
            random_seed=RANDOM_SEED,
            input_mode=InputMode.AUTO,
            stand_in_devices=[STAND_IN_STICK],
        ) as scene_manager:
            engine = required(scene_manager.game_engine, what='the engine')
            engine.start_trace_recording(path=recording_path)
            for frame in range(RIDDEN_SESSION_FRAMES):
                value = STICK_PUSHED_FRAMES.get(frame)
                if value is not None and scene_manager._active_transition is None:
                    pytest.fail('The stick is not pushed during the ride')
                step(scene_manager, *([] if value is None else [_joystick_stick_x(value)]))
            arrived_game = scene_manager.active_scene
            assert type(arrived_game) is StickWalkingGame
            # Pushed as the ride ended, and never moved since: the marker walks
            assert arrived_game.marker.rect.x > 0

        result = replay_golden_recording(
            scene_class=RidingGame, script=InputScript(), path=recording_path
        )

        assert result.divergence is None, result.report()
        assert result.frames_replayed == RIDDEN_SESSION_FRAMES


# Engine wishlist #10 (plans/2026-11-14-zombies-aint-my-neighbors.md): the pause screen left raw
# device events, pad motion and key chords unhandled, so under --no-unhandled-events a pad
# plugged, unplugged or remapped while a game was paused raised, and so did the resume key
# (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md). These ask
# for the flag by name, though the harness gives it to every test's games
# (tests/unhandled_events_raise.py): they are about it
UNHANDLED_EVENTS_RAISE_ARGUMENTS = [*DIALOG_SIZED_ENGINE_ARGUMENTS, '--no-unhandled-events']


class DeviceTolerantGame(HeldInputGame):
    """HeldInputGame handling every pad and key event it gets, so only the pause screen can raise.

    The raw device events need nothing here: ``Scene`` handles them (the game learns of devices
    through ``on_input_device_added`` and ``on_input_device_removed``). A trackball, a touchpad
    and a sensor are deliberately ignored, and each key chord is noted (``chords``), so a test
    can tell which chords reached the game, with --no-unhandled-events on.
    """

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Start with no chord received."""
        super().__init__(options=options)
        self.chords: list[tuple[str, int]] = []

    @override
    def on_key_chord_down_event(self: Self, event: KeyEvent, keys: Sequence[KeyEvent] = ()) -> None:
        """Note the chord's key."""
        self.chords.append(('down', event.key))

    @override
    def on_key_chord_up_event(self: Self, event: KeyEvent, keys: Sequence[KeyEvent] = ()) -> None:
        """Note the chord's key."""
        self.chords.append(('up', event.key))

    @override
    def on_joy_ball_motion_event(self: Self, event: events.JoyBallEvent) -> None:
        """Ignore it: the game uses no trackball."""

    @override
    def on_controller_touchpad_down_event(
        self: Self, event: events.ControllerTouchpadEvent
    ) -> None:
        """Ignore it: the game uses no touchpad."""

    @override
    def on_controller_touchpad_motion_event(
        self: Self, event: events.ControllerTouchpadEvent
    ) -> None:
        """Ignore it: the game uses no touchpad."""

    @override
    def on_controller_touchpad_up_event(self: Self, event: events.ControllerTouchpadEvent) -> None:
        """Ignore it: the game uses no touchpad."""

    @override
    def on_controller_sensor_update_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore it: the game uses no sensor."""


def _added(*, descriptor: DeviceDescriptor, event_type: int) -> pygame.event.Event:
    """Return what SDL posts on one layer when the device is plugged in."""
    return pygame.event.Event(
        event_type, device_index=descriptor.device_index, guid=descriptor.guid
    )


def _pad_event(event_type: int, **fields: object) -> pygame.event.Event:
    """Return an event of the stand-in pad (a mapped pad: the controller layer)."""
    return pygame.event.Event(event_type, instance_id=STAND_IN_PAD.instance_id, **fields)


def _stick_event(event_type: int, **fields: object) -> pygame.event.Event:
    """Return an event of the stand-in stick (no mapping: the joystick layer)."""
    return pygame.event.Event(event_type, instance_id=STAND_IN_STICK.instance_id, **fields)


def _audio_device(event_type: int) -> pygame.event.Event:
    """Return an audio output device plugged in or unplugged (SDL's which and iscapture)."""
    return pygame.event.Event(event_type, which=1, iscapture=0)


# Each device event the engine knows, while the pause screen is up: (before the pause, during it)
DEVICE_EVENTS_WHILE_PAUSED = [
    pytest.param(
        [],
        [_stick_event(pygame.JOYDEVICEREMOVED)],
        id='joy-device-removed',
    ),
    pytest.param(
        _removal_of(descriptor=STAND_IN_STICK),
        [_added(descriptor=STAND_IN_STICK, event_type=pygame.JOYDEVICEADDED)],
        id='joy-device-added',
    ),
    pytest.param(
        [],
        [_pad_event(pygame.CONTROLLERDEVICEREMOVED)],
        id='controller-device-removed',
    ),
    pytest.param(
        _removal_of(descriptor=STAND_IN_PAD),
        [_added(descriptor=STAND_IN_PAD, event_type=pygame.CONTROLLERDEVICEADDED)],
        id='controller-device-added',
    ),
    pytest.param(
        [],
        [_pad_event(pygame.CONTROLLERDEVICEREMAPPED)],
        id='controller-device-remapped',
    ),
    # The brief's example, as SDL posts it: a mapped pad unplugged sends both layers' removals
    pytest.param(
        [],
        _removal_of(descriptor=STAND_IN_PAD),
        id='mapped-pad-unplugged',
    ),
    pytest.param(
        _removal_of(descriptor=STAND_IN_PAD),
        [
            _added(descriptor=STAND_IN_PAD, event_type=pygame.JOYDEVICEADDED),
            _added(descriptor=STAND_IN_PAD, event_type=pygame.CONTROLLERDEVICEADDED),
        ],
        id='mapped-pad-plugged-in',
    ),
    # Handled already: Scene logs an audio device's arrival and departure, and the engine
    # consumes a battery update itself (GameEngine.process_joystick_event)
    pytest.param([], [_audio_device(pygame.AUDIODEVICEADDED)], id='audio-device-added'),
    pytest.param([], [_audio_device(pygame.AUDIODEVICEREMOVED)], id='audio-device-removed'),
    pytest.param([], [_stick_event(events.JOYBATTERYUPDATED)], id='joy-battery-updated'),
]

# The same defect class's other pad events: motion on a control the pause screen does not use
PAD_MOTION_WHILE_PAUSED = [
    pytest.param(_stick_event(pygame.JOYAXISMOTION, axis=0, value=0.5), id='joy-axis-motion'),
    pytest.param(_stick_event(pygame.JOYHATMOTION, hat=0, value=(1, 0)), id='joy-hat-motion'),
    pytest.param(_stick_event(pygame.JOYBALLMOTION, ball=0, rel=(1, 0)), id='joy-ball-motion'),
    pytest.param(
        _pad_event(pygame.CONTROLLERAXISMOTION, axis=0, value=16000), id='controller-axis-motion'
    ),
    *(
        pytest.param(
            _pad_event(event_type, touchpad=0, finger=0, x=0.5, y=0.5, pressure=1.0),
            id=pygame.event.event_name(event_type).lower(),
        )
        for event_type in (
            pygame.CONTROLLERTOUCHPADDOWN,
            pygame.CONTROLLERTOUCHPADMOTION,
            pygame.CONTROLLERTOUCHPADUP,
        )
    ),
    pytest.param(
        _pad_event(pygame.CONTROLLERSENSORUPDATE, sensor=0, data=(0.0, 0.0, 0.0)),
        id='controller-sensor-update',
    ),
]


def _paused_tolerant_game(
    scene_manager: GoldenTraceSceneManager, *, before: Sequence[pygame.event.Event]
) -> DeviceTolerantGame:
    """Start DeviceTolerantGame with unhandled events raising, run ``before``, then pause it.

    The game pauses through ``Scene.pause()``, so the only events the pause screen gets are the
    test's own (``test_the_resume_key_raises_nothing`` covers the keys).

    Returns:
        The game, paused behind the active pause screen.

    """
    game = _start_held_input_game(
        scene_manager,
        game_class=DeviceTolerantGame,
        engine_arguments=UNHANDLED_EVENTS_RAISE_ARGUMENTS,
    )
    assert isinstance(game, DeviceTolerantGame)
    if game.options.get('no_unhandled_events') is not True:
        pytest.fail('The game runs without --no-unhandled-events: nothing here could raise')
    step(scene_manager, *before)
    game.pause()
    step(scene_manager)
    pause_scene = scene_manager.active_scene
    if not isinstance(pause_scene, PauseScene):
        pytest.fail(f'pause() never brought up the pause screen: {pause_scene}')
    if pause_scene.options.get('no_unhandled_events') is not True:
        pytest.fail('The pause screen runs without --no-unhandled-events')
    return game


def _resume_without_a_key(scene_manager: GoldenTraceSceneManager, game: DeviceTolerantGame) -> None:
    """Resume as the pause screen does (``Scene.unpause``), then run a frame in the game."""
    game.unpause()
    step(scene_manager)
    if scene_manager.active_scene is not game:
        pytest.fail(f'unpause() never handed the game back: {scene_manager.active_scene}')


class TestThePauseScreenHandlesDeviceEvents:
    """Under --no-unhandled-events, a device event while a game is paused raises nothing.

    A pad plugged in, unplugged or remapped (or an audio device) while the pause screen is up
    reaches the engine's device registry (``input_devices``), and the paused game learns of it
    at the hand-back (``on_input_device_added`` / ``_removed``), as #383 made it. Engine wishlist
    #10 (plans/2026-11-14-zombies-aint-my-neighbors.md;
    bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('before', 'during'), DEVICE_EVENTS_WHILE_PAUSED)
    def test_a_device_event_while_paused_raises_nothing_and_reaches_the_game(
        self, isolated_scene_manager, before, during
    ):
        game = _paused_tolerant_game(isolated_scene_manager, before=before)

        step(isolated_scene_manager, *during)
        _resume_without_a_key(isolated_scene_manager, game)
        _draw_the_active_scene(isolated_scene_manager)

        assert game.device_ids == {device.instance_id for device in game.input_devices}

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('during', PAD_MOTION_WHILE_PAUSED)
    def test_pad_motion_while_paused_raises_nothing(self, isolated_scene_manager, during):
        game = _paused_tolerant_game(isolated_scene_manager, before=[])

        step(isolated_scene_manager, during)
        _resume_without_a_key(isolated_scene_manager, game)
        _draw_the_active_scene(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game

    @pytest.mark.draws_frames
    def test_the_resume_key_raises_nothing(self, isolated_scene_manager):
        """SPACE, pressed and let go on the pause screen, resumes the game and raises nothing."""
        game = _paused_tolerant_game(isolated_scene_manager, before=[])

        _resume_from_the_pause_screen(
            isolated_scene_manager,
            required(isolated_scene_manager.active_scene, what='the pause screen'),
        )
        _draw_the_active_scene(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game

    @pytest.mark.draws_frames
    def test_a_remap_while_paused_changes_nothing_the_game_sees(self, isolated_scene_manager):
        """A remapped pad keeps its instance id and its layers: the game is handed back nothing.

        The registry follows only arrivals and departures (a late mapping arrives as
        CONTROLLERDEVICEADDED, which is kept), and the controller layer reads the
        ``CONTROLLER_*`` ids through whatever mapping SDL holds, so there is nothing to deliver.
        """
        game = _paused_tolerant_game(isolated_scene_manager, before=[])
        devices_before = {
            device.instance_id: device.controller is not None for device in game.input_devices
        }
        arrivals_before = len(game.arrivals)

        step(isolated_scene_manager, _pad_event(pygame.CONTROLLERDEVICEREMAPPED))
        _resume_without_a_key(isolated_scene_manager, game)
        _draw_the_active_scene(isolated_scene_manager)

        assert game.arrivals[arrivals_before:] == []
        assert {
            device.instance_id: device.controller is not None for device in game.input_devices
        } == devices_before

    @pytest.mark.draws_frames
    def test_the_resume_keys_release_never_reaches_the_games_chords(self, isolated_scene_manager):
        """SPACE pressed and let go on the pause screen is that screen's alone (#383's rule)."""
        game = _paused_tolerant_game(isolated_scene_manager, before=[])
        chords_before = len(game.chords)

        _resume_from_the_pause_screen(
            isolated_scene_manager,
            required(isolated_scene_manager.active_scene, what='the pause screen'),
        )
        _draw_the_active_scene(isolated_scene_manager)

        assert game.chords[chords_before:] == []


def _cancel_button(dialog: InputDialog) -> ButtonSprite:
    return dialog.cancel_button


def _confirm_button(dialog: InputDialog) -> ButtonSprite:
    return dialog.confirm_button


def _delete_animation_dialog(game: HeldInputGame) -> Scene:
    return DeleteAnimationDialogScene(game, 'walk', lambda: None, options=game.options)


def _delete_frame_dialog(game: HeldInputGame) -> Scene:
    return DeleteFrameDialogScene(game, 'walk', 0, lambda: None, options=game.options)


class TestABuiltInSceneSwitchingAwayMidEvent:
    """A built-in scene that switches away inside an event's first handler keeps the rest of it.

    The scenes change once the event is over (``SceneManager.deliver_event``); before, the rest of
    the event's handlers ran on the scene switched to
    (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
    tests/scenes/test_one_event_one_scene.py holds every event type to it.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'button',
        [
            pytest.param(_cancel_button, id='cancel_button'),
            pytest.param(_confirm_button, id='confirm_button'),
        ],
    )
    @pytest.mark.parametrize(
        ('dialog', 'confirming_text'),
        [
            pytest.param(_delete_animation_dialog, 'walk', id='delete-animation-dialog'),
            pytest.param(_delete_frame_dialog, 'YES', id='delete-frame-dialog'),
        ],
    )
    def test_a_delete_dialogs_button_click_never_reaches_the_game(
        self, isolated_scene_manager, dialog, confirming_text, button
    ):
        """A click pressed and let go on the dialog's button is the dialog's alone (#383's rule)."""
        game = _start_held_input_game(isolated_scene_manager)
        _opening(dialog)(isolated_scene_manager, game)
        takeover = isolated_scene_manager.active_scene
        if not isinstance(takeover, DeleteAnimationDialogScene | DeleteFrameDialogScene):
            pytest.fail(f'The delete dialog never came up: {takeover}')
        takeover.dialog.input_box.text = confirming_text
        center = button(takeover.dialog).rect.center
        releases_before = len(game.mouse_releases_by_handler)

        step(
            isolated_scene_manager,
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=center),
        )
        step(isolated_scene_manager)

        if isolated_scene_manager.active_scene is not game:
            pytest.fail(f'The click did not hand the game back: {takeover}')
        assert game.mouse_releases_by_handler[releases_before:] == []

    @pytest.mark.draws_frames
    def test_the_restart_keys_release_never_reaches_the_new_games_chords(
        self, isolated_scene_manager
    ):
        """SPACE pressed and let go on the game-over screen is that screen's alone."""
        game = _start_held_input_game(isolated_scene_manager, game_class=DeviceTolerantGame)
        isolated_scene_manager.switch_to_scene(GameOverScene(options=game.options))
        step(isolated_scene_manager)

        step(isolated_scene_manager, _space(pygame.KEYDOWN))
        step(isolated_scene_manager, _space(pygame.KEYUP))

        new_game = isolated_scene_manager.active_scene
        if not isinstance(new_game, DeviceTolerantGame) or new_game is game:
            pytest.fail(f'SPACE did not start a new game: {new_game}')
        assert new_game.chords == []


class EscapeCase(BaseModel):
    """A scene one Esc reaches, and the QUITs its press and its release ask for.

    Attributes:
        scene_class: The scene's class (the stand-in game's, for no built-in scene).
        make_scene: Makes it over the running game, or None for the game itself.
        quits: The QUITs the press's frame asks for, then the release's.
        then_active: Whose the active scene is after the release: 'scene' or 'game'.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    scene_class: type[Scene]
    make_scene: Callable[[HeldInputGame], Scene] | None
    quits: tuple[int, int]
    then_active: str


def _confirmation_dialog_cancelled_by_escape(game: HeldInputGame) -> Scene:
    return _confirmation_dialog(game, then=lambda: None)


# Every built-in scene, and a game's own scene, with what one Esc does there: the pause and
# game-over screens quit on the press, and the release never quits again
# (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md); a game's scene
# quits on the release (Scene.on_key_up_event); every dialog cancels on the press, back to the game,
# and asks for no quit
ESCAPE_CASES = [
    pytest.param(
        EscapeCase(scene_class=HeldInputGame, make_scene=None, quits=(0, 1), then_active='game'),
        id='a-games-scene',
    ),
    pytest.param(
        EscapeCase(
            scene_class=PauseScene,
            make_scene=lambda game: PauseScene(options=game.options),
            quits=(1, 0),
            then_active='scene',
        ),
        id='pause-screen',
    ),
    pytest.param(
        EscapeCase(
            scene_class=GameOverScene,
            make_scene=lambda game: GameOverScene(options=game.options),
            quits=(1, 0),
            then_active='scene',
        ),
        id='game-over-screen',
    ),
    pytest.param(
        EscapeCase(
            scene_class=ConfirmationDialogScene,
            make_scene=_confirmation_dialog_cancelled_by_escape,
            quits=(0, 0),
            then_active='game',
        ),
        id='confirmation-dialog',
    ),
    *(
        pytest.param(
            EscapeCase(
                scene_class=dialog_class,
                make_scene=lambda game, dialog_class=dialog_class: dialog_class(
                    game, options=game.options
                ),
                quits=(0, 0),
                then_active='game',
            ),
            id=dialog_class.__name__,
        )
        for dialog_class in (
            InputConfirmationDialogScene,
            NewCanvasDialogScene,
            LoadDialogScene,
            SaveDialogScene,
        )
    ),
    pytest.param(
        EscapeCase(
            scene_class=DeleteAnimationDialogScene,
            make_scene=_delete_animation_dialog,
            quits=(0, 0),
            then_active='game',
        ),
        id='delete-animation-dialog',
    ),
    pytest.param(
        EscapeCase(
            scene_class=DeleteFrameDialogScene,
            make_scene=_delete_frame_dialog,
            quits=(0, 0),
            then_active='game',
        ),
        id='delete-frame-dialog',
    ),
]


def _engine_built_in_scene_names() -> set[str]:
    """Name every class the engine's source derives from BuiltInScene, at any depth.

    Read from the installed engine's source, not from the classes imported so far, so a built-in
    scene in a module nothing here imports is found too.

    Returns:
        The class names.

    """
    engine_root = Path(required(glitchygames.__file__, what="the engine's source")).parent
    bases_by_class: dict[str, set[str]] = {}
    for source in engine_root.rglob('*.py'):
        for node in ast.walk(ast.parse(source.read_text(encoding='utf-8'))):
            if isinstance(node, ast.ClassDef):
                bases_by_class[node.name] = {
                    base.id if isinstance(base, ast.Name) else ast.unparse(base).rsplit('.')[-1]
                    for base in node.bases
                }
    found: set[str] = set()
    derived_from = {'BuiltInScene'}
    while True:
        more = {name for name, bases in bases_by_class.items() if bases & derived_from} - found
        if not more:
            return found
        found |= more
        derived_from |= more


class TestOneEscapeAsksToQuitAtMostOnce:
    """One Esc, pressed then let go through the engine, asks to quit at most once, anywhere.

    The engine's half of the sweep: every built-in scene, and a game's own scene. Each game that
    handles Esc itself checks its own scenes with the same ``RunningGame.quits_asked_for_by``
    (tests/test_every_escape_handling_scene_is_checked.py holds the list).
    """

    def test_every_built_in_scene_is_a_case(self):
        """A new built-in scene joins ESCAPE_CASES, so one Esc is counted there too."""
        cases = {
            case.scene_class.__name__
            for parameter in ESCAPE_CASES
            for case in parameter.values
            if isinstance(case, EscapeCase)
        }
        built_in_scenes = _engine_built_in_scene_names()

        assert 'PauseScene' in built_in_scenes  # the scan finds them
        assert built_in_scenes <= cases

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('case', ESCAPE_CASES)
    def test_one_escape_asks_to_quit_as_its_scene_says(self, isolated_scene_manager, case):
        """The QUITs the press and the release ask for: never more than one in all."""
        game = _start_held_input_game(isolated_scene_manager)
        stage = RunningGame(isolated_scene_manager)
        scene: Scene = game
        if case.make_scene is not None:
            scene = case.make_scene(game)
            game.next_scene = scene
            stage.run_frame()
        if type(isolated_scene_manager.active_scene) is not case.scene_class:
            pytest.fail(f'{isolated_scene_manager.active_scene} is up, not a {case.scene_class}')

        quits = stage.quits_asked_for_by(pygame.K_ESCAPE)

        assert quits == case.quits
        assert sum(quits) <= 1
        expected_active = scene if case.then_active == 'scene' else game
        assert isolated_scene_manager.active_scene is expected_active
        _draw_the_active_scene(isolated_scene_manager)
