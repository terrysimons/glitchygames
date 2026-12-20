"""Tests for the Game Over scene functionality."""

import contextlib
import sys
from typing import TYPE_CHECKING, Any, Self, override

import pygame
import pytest

from glitchygames.checks import required
from glitchygames.input.input_devices import InputMode
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.builtin_scenes.game_over_scene import GameOverScene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.testing.keys import qwerty_scancode
from glitchygames.transitions import FadeTransition
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import (
    RunningGame,
    pad_button,
    pad_button_handlers,
    running_game,
)
from tests.world.frame_harness import running_scene
from tests.world.test_frame_integration import step
from tests.world.test_transition_input import step_until_transition_ends

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from glitchygames.replay.tools.golden_traces import GoldenTraceSceneManager


def _take_quit_events() -> list[pygame.event.Event]:
    """Remove and return the QUIT events waiting in pygame's real event queue.

    Returns:
        list[pygame.event.Event]: The QUIT events.

    """
    return pygame.event.get(eventtype=pygame.QUIT)


# A gamepad's two event layers (glitchygames/input/input_devices.py, rule 1): in controller
# mode the stand-in pad's buttons arrive as controller events, in joystick mode as joystick
# events, by the same button numbers (tests/running_game_support.py, ``pad_button``)
GAMEPAD_INPUT_MODES = (InputMode.CONTROLLER, InputMode.JOYSTICK)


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


class RecordingDisplayScene(Scene):
    """A real scene that a GameOverScene can follow (and restart)."""

    NAME = 'RecordingDisplayScene'


@contextlib.contextmanager
def _game_over_screen_showing(
    *,
    make_screen: Callable[[], GameOverScene] = GameOverScene,
    input_mode: InputMode = InputMode.JOYSTICK,
) -> Generator[tuple[RunningGame, GameOverScene, Scene]]:
    """Run RestartableGame, the stand-in pad plugged in, then switch to a screen as a game does.

    The screen is made once the game runs, so it is the running game's scene manager's (a scene
    takes the scene manager of the run it is made in).

    Args:
        make_screen: Makes the game-over screen to show.
        input_mode: The run's ``--input-mode`` (joystick, the harness's default).

    Yields:
        The running game, its input posted through the engine; the screen, active; and the game
        the screen follows.

    """
    with running_game(
        scene_class=RestartableGame, input_mode=input_mode, stand_in_devices=[STAND_IN_PAD]
    ) as (game, ended_game):
        screen = make_screen()
        game.manager.switch_to_scene(screen)
        if game.manager.active_scene is not screen:
            pytest.fail('The game-over screen is not the active scene')
        yield game, screen, ended_game


class TestGameOverScene:
    """Test the Game Over scene functionality."""

    def test_game_over_scene_initialization(self):
        """Test that Game Over scene initializes correctly."""
        scene = GameOverScene()
        assert scene.text_sprite is None
        assert hasattr(scene, 'all_sprites')

    def test_game_over_scene_setup(self):
        """Test that Game Over scene sets up correctly."""
        scene = GameOverScene()
        scene.screen_width = 800
        scene.screen_height = 600
        scene.setup()

        # Should have text sprites added
        assert len(scene.all_sprites) > 0

    @pytest.mark.draws_frames
    def test_game_over_scene_draws_its_title_on_the_display(self):
        """Drawing the set-up scene puts the red GAME OVER title on the real display."""
        display = required(pygame.display.get_surface(), what='the display')
        display.fill((0, 0, 0))
        scene = GameOverScene()
        scene.screen_width = 800
        scene.screen_height = 600
        scene.setup()
        assert scene.text_sprite is not None

        for sprite in scene.all_sprites:
            display.blit(sprite.image, sprite.rect)

        title_area = display.subsurface(scene.text_sprite.rect)
        red_title_pixels = pygame.transform.threshold(
            None,
            title_area,
            search_color=(255, 0, 0),
            threshold=(60, 60, 60, 255),
            set_behavior=0,
        )
        assert red_title_pixels > 0
        # The title is centred horizontally, a quarter of the way down
        assert scene.text_sprite.rect.centerx == pytest.approx(400, abs=1)
        assert scene.text_sprite.rect.centery == pytest.approx(150, abs=1)

    @pytest.mark.draws_frames
    def test_game_over_scene_key_handling(self):
        """SPACE arms the restart without quitting; ESC posts a real QUIT event."""
        with _game_over_screen_showing() as (game, scene, _ended_game):
            _take_quit_events()

            # Test SPACE key (restart)
            game.key_down(pygame.K_SPACE)

            # SPACE only arms the restart (it happens on release); it never quits
            assert scene._space_pressed is True
            assert _take_quit_events() == []
            assert game.manager.active_scene is scene

            # Test ESC key (quit): the scene manager posts QUIT to pygame's queue
            game.key_down(pygame.K_ESCAPE)

            assert len(_take_quit_events()) == 1

    @pytest.mark.draws_frames
    def test_one_escape_press_and_release_asks_to_quit_once(self, mocker):
        """A player's one Esc on the game-over screen, pressed then let go, posts one QUIT."""
        with _game_over_screen_showing() as (game, scene, _ended_game):
            _take_quit_events()
            released = mocker.spy(scene, 'on_key_up_event')

            game.key_down(pygame.K_ESCAPE)
            quits = len(_take_quit_events())
            if quits != 1:
                pytest.fail(f"Esc's press posted {quits} QUIT events, not 1")
            game.key_up(pygame.K_ESCAPE)
            if released.call_count != 1:
                pytest.fail("Esc's release never reached the game-over screen")
            quits += len(_take_quit_events())

            assert quits == 1

    @pytest.mark.draws_frames
    def test_a_held_escape_asks_to_quit_once(self, mocker):
        """ESC held on the game-over screen, with key repeat on: one QUIT, not one per repeat.

        Through the engine: the game ends, then ESC's press and two more with no release between
        (SDL's key repeat, ``HeldPresses``), each in a frame of its own. A QUIT posted reaches the
        scene manager a frame later, so one more frame runs before the count
        (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).
        """
        with running_game(scene_class=RestartableGame) as (game, scene):
            scene.game_over()
            game.settle(frames=1)
            if not isinstance(game.manager.active_scene, GameOverScene):
                pytest.fail('the game never showed its game-over screen')
            quit_events = mocker.spy(game.manager, 'on_quit_event')
            game.key_down(pygame.K_ESCAPE)
            game.key_down(pygame.K_ESCAPE)
            game.key_down(pygame.K_ESCAPE)
            game.settle(frames=1)

            assert quit_events.call_count == 1


class TestGameOverIntegration:
    """Test Game Over integration with the scene manager."""

    def test_game_over_scene_gets_game_engine_reference(self, mocker):
        """A Game Over scene reaches the game engine through its scene manager."""
        scene_manager = SceneManager()
        mocker.patch.object(
            sys, 'argv', ['test_game_over_scene', '--resolution', '320x240', '--target-fps', '0']
        )
        # A real engine, constructed (not started)
        game_engine = GoldenTraceEngine(game=RestartableGame)
        scene_manager.game_engine = game_engine
        game_over_scene = GameOverScene()

        # Every switch sets the new scene up through _setup_new_scene
        scene_manager._setup_new_scene(game_over_scene)

        assert game_over_scene.scene_manager.game_engine is game_engine
        assert 'game_engine' not in vars(game_over_scene)
        assert game_over_scene.text_sprite is not None  # setup() ran


class RestartableGame(Scene):
    """A real game scene: GameOverScene restarts by constructing the previous scene's class."""

    NAME = 'RestartableGame'


class TestGameOverSceneScoreDisplay:
    """The texts the Game Over scene shows for a final score and a high-score table."""

    @staticmethod
    def _shown_texts(mocker, scene):
        """Set the scene up and return the texts of every CenteredLineSprite it made, top to bottom.

        Returns:
            list[str]: The texts in the order the scene laid them out.

        """
        from glitchygames.scenes.builtin_scenes import game_over_scene

        text_sprite_class = mocker.patch.object(
            game_over_scene, 'CenteredLineSprite', wraps=game_over_scene.CenteredLineSprite
        )
        scene.screen_width = 800
        scene.screen_height = 600
        scene.setup()
        return [call.args[0] for call in text_sprite_class.call_args_list]

    def test_no_score_shows_only_the_title_and_the_instructions(self, mocker):
        """Without a score or high scores the scene shows just GAME OVER and the key help."""
        texts = self._shown_texts(mocker, GameOverScene())

        assert texts == ['GAME OVER', 'Press SPACE or START to restart, ESC or BACK to quit']

    def test_final_score_is_shown_under_the_title(self, mocker):
        """A final score adds a 'Score: N' line between the title and the instructions."""
        texts = self._shown_texts(mocker, GameOverScene(final_score=0))

        assert texts == [
            'GAME OVER',
            'Score: 0',
            'Press SPACE or START to restart, ESC or BACK to quit',
        ]

    def test_high_scores_show_the_top_five_ranked(self, mocker):
        """Only the first five high scores are listed, ranked from 1; a missing score reads 0."""
        high_scores = [{'score': 900}, {'name': 'no score'}, {'score': 700}]
        high_scores += [{'score': value} for value in (600, 500, 400, 300)]

        texts = self._shown_texts(mocker, GameOverScene(final_score=42, high_scores=high_scores))

        assert texts == [
            'GAME OVER',
            'Score: 42',
            'HIGH SCORES',
            '1. 900',
            '2. 0',
            '3. 700',
            '4. 600',
            '5. 500',
            'Press SPACE or START to restart, ESC or BACK to quit',
        ]

    def test_each_line_is_laid_out_below_the_one_before(self, mocker):
        """The sprites stack downwards: each text is centred lower than the previous one."""
        scene = GameOverScene(final_score=10, high_scores=[{'score': 5}])
        self._shown_texts(mocker, scene)

        centres = [sprite.rect.centery for sprite in scene.all_sprites]
        assert centres == sorted(centres)
        assert len(set(centres)) == len(centres)


class TestGameOverSceneRestart:
    """Releasing SPACE restarts the game; other keys fall through to the base scene."""

    @pytest.mark.draws_frames
    def test_space_release_after_press_starts_a_new_game_of_the_previous_class(self):
        """SPACE down then up switches to a fresh instance of the previous scene's class."""
        with _game_over_screen_showing(make_screen=lambda: GameOverScene(options={'level': 3})) as (
            game,
            scene,
            previous_game,
        ):
            game.key_down(pygame.K_SPACE)
            assert game.manager.active_scene is scene
            game.key_up(pygame.K_SPACE)

            new_game = game.manager.active_scene
            assert isinstance(new_game, RestartableGame)
            assert new_game is not previous_game
            assert new_game.options is scene.options
            assert scene._space_pressed is False

    @pytest.mark.draws_frames
    def test_space_release_without_a_press_does_not_restart(self, mocker):
        """A SPACE release whose press this scene never saw is passed to the base scene."""
        with _game_over_screen_showing() as (game, scene, _ended_game):
            released = mocker.spy(scene, 'on_key_up_event')
            reached_the_base_scene = mocker.spy(Scene, 'on_key_up_event')

            game.key_up(pygame.K_SPACE)

            assert released.call_count == 1
            assert reached_the_base_scene.call_count == 1
            assert game.manager.active_scene is scene
            _draw_the_active_scene(game.manager)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    @pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_START, pygame.CONTROLLER_BUTTON_A])
    def test_start_or_a_released_after_its_press_restarts(self, input_mode, button):
        """Start or A, pressed and released, starts a new game (BUGS.md #209 item 10)."""
        with _game_over_screen_showing(input_mode=input_mode) as (game, scene, previous_game):
            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=True))
            assert game.manager.active_scene is scene
            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=False))

            new_game = game.manager.active_scene
            assert isinstance(new_game, RestartableGame)
            assert new_game is not previous_game

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    def test_a_release_whose_press_came_before_game_over_does_not_restart(self, input_mode, mocker):
        """A button held when the game ended (a jump) must not restart on its release."""
        with _game_over_screen_showing(input_mode=input_mode) as (game, scene, _ended_game):
            _press_handler, release_handler = pad_button_handlers(input_mode=input_mode)
            released = mocker.spy(scene, release_handler)

            game.run_frame(
                pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_A, pressed=False)
            )

            assert released.call_count == 1
            assert game.manager.active_scene is scene
            _draw_the_active_scene(game.manager)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    @pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_B, pygame.CONTROLLER_BUTTON_BACK])
    def test_b_or_back_quits(self, input_mode, button, mocker):
        """B or Back quits on its press, as ESC does: one QUIT event, and none on its release."""
        with _game_over_screen_showing(input_mode=input_mode) as (game, screen, _ended_game):
            _take_quit_events()
            _press_handler, release_handler = pad_button_handlers(input_mode=input_mode)
            released = mocker.spy(screen, release_handler)

            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=True))

            assert len(_take_quit_events()) == 1

            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=False))

            assert released.call_count == 1
            assert _take_quit_events() == []
            _draw_the_active_scene(game.manager)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', GAMEPAD_INPUT_MODES)
    def test_another_button_does_nothing(self, input_mode, mocker):
        """Any other button neither restarts nor quits, on its press or on its release."""
        with _game_over_screen_showing(input_mode=input_mode) as (game, scene, _ended_game):
            _take_quit_events()
            press_handler, release_handler = pad_button_handlers(input_mode=input_mode)
            pressed = mocker.spy(scene, press_handler)
            released = mocker.spy(scene, release_handler)

            game.run_frame(
                pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_X, pressed=True)
            )

            assert pressed.call_count == 1
            assert game.manager.active_scene is scene
            assert _take_quit_events() == []

            game.run_frame(
                pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_X, pressed=False)
            )

            assert released.call_count == 1
            assert game.manager.active_scene is scene
            assert _take_quit_events() == []
            _draw_the_active_scene(game.manager)

    @pytest.mark.expected_log('WARNING', 'game.scenes', 'No previous scene found to restart')
    @pytest.mark.draws_frames
    def test_restart_without_a_previous_scene_warns_and_stays(self, caplog):
        """With no previous scene to restart, play_again logs a warning and switches nowhere."""
        scene = GameOverScene()
        scene_manager = SceneManager()
        scene_manager.switch_to_scene(scene)
        assert scene_manager.previous_scene is None

        with caplog.at_level('WARNING'):
            scene.play_again()

        assert scene_manager.active_scene is scene
        assert 'No previous scene found to restart' in caplog.text
        _draw_the_active_scene(scene_manager)

    @pytest.mark.draws_frames
    def test_other_key_down_goes_to_the_base_scene(self, mocker):
        """A key other than SPACE or ESC (here Q) reaches the base scene: no quit on the press."""
        with _game_over_screen_showing() as (game, scene, _ended_game):
            _take_quit_events()
            pressed = mocker.spy(scene, 'on_key_down_event')
            reached_the_base_scene = mocker.spy(Scene, 'on_key_down_event')

            game.key_down(pygame.K_q)

            # Q quits on its release (BUGS.md #203: its press set a flag nothing read)
            assert pressed.call_count == 1
            assert reached_the_base_scene.call_count == 1
            assert _take_quit_events() == []
            assert scene._space_pressed is False

            game.key_up(pygame.K_q)

            assert len(_take_quit_events()) == 1
            assert game.manager.active_scene is scene


# A transition to the game-over screen, a few frames long
GAME_OVER_FADE_SECONDS = 0.1


def _press_and_release(manager: GoldenTraceSceneManager, *, key: int) -> None:
    """Press a key in one frame and let it go in the next, as a player does."""
    for event_type in (pygame.KEYDOWN, pygame.KEYUP):
        step(
            manager,
            pygame.event.Event(
                event_type,
                {
                    'key': key,
                    'scancode': qwerty_scancode(key=key),
                    'mod': pygame.KMOD_NONE,
                    'unicode': '',
                    'window': None,
                },
            ),
        )


def _pause(manager: GoldenTraceSceneManager, scene: Scene) -> Scene:
    """Open the pause screen over the game (or over the screen given), as its own key does.

    Returns:
        The pause screen.

    """
    scene.pause()
    step(manager)
    pause_screen = required(manager.active_scene, what='the pause screen')
    if not isinstance(pause_screen, PauseScene):
        pytest.fail(f'{pause_screen} is not the pause screen')
    return pause_screen


def _end_the_game(_manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.game_over()


def _ask_for_the_next_scene(_manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.next_scene = GameOverScene(options=game.options)


def _switch_at_once(manager: GoldenTraceSceneManager, game: Scene) -> None:
    manager.switch_to_scene(GameOverScene(options=game.options))


def _fade_to_game_over(manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.transition_to(
        GameOverScene(options=game.options), FadeTransition(duration=GAME_OVER_FADE_SECONDS)
    )
    step(manager)  # the transition starts at this frame's end
    step_until_transition_ends(manager)


def _give_up_after_resuming(manager: GoldenTraceSceneManager, game: Scene) -> None:
    _pause(manager, game)
    game.unpause()
    game.game_over()


def _give_up_without_resuming(manager: GoldenTraceSceneManager, game: Scene) -> None:
    _pause(manager, game)
    game.game_over()


def _give_up_by_the_pause_screens_own(manager: GoldenTraceSceneManager, game: Scene) -> None:
    _pause(manager, game).game_over()


def _open_from_the_pause_screen(manager: GoldenTraceSceneManager, game: Scene) -> None:
    _pause(manager, game).next_scene = GameOverScene(options=game.options)


def _open_from_a_second_pause_screen(manager: GoldenTraceSceneManager, game: Scene) -> None:
    second_pause_screen = PauseScene(options=game.options)
    _pause(manager, game).next_scene = second_pause_screen
    step(manager)
    second_pause_screen.next_scene = GameOverScene(options=game.options)


def _pause_the_game_over_screen(manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.game_over()
    step(manager)
    _pause(manager, required(manager.active_scene, what='the game-over screen'))
    _press_and_release(manager, key=pygame.K_SPACE)


class PlainPauseMenu(Scene):
    """A game's own pause menu that is an ordinary scene: nothing says a game is behind it."""

    NAME = 'PlainPauseMenu'


class LonePauseScreen(Scene):
    """A pause screen with nothing of its own (PauseScene itself wants a picture to show)."""

    NAME = 'LonePauseScreen'
    PAUSES_PREVIOUS_SCENE = True


class GameOverSceneWithItsOwnLayout(GameOverScene):
    """A game's screen whose setup() replaces the engine's, never calling it."""

    @override
    def setup(self: Self) -> None:
        """Lay out nothing."""


def _give_up_from_a_plain_pause_menu(manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.next_scene = PlainPauseMenu(options=game.options)
    step(manager)
    game.game_over()


def _end_the_game_twice(_manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.game_over()
    game.game_over()


def _switch_to_two_screens_at_once(manager: GoldenTraceSceneManager, game: Scene) -> None:
    manager.switch_to_scene(GameOverScene(options=game.options))
    manager.switch_to_scene(GameOverScene(options=game.options))


def _open_a_second_screen_from_the_first(manager: GoldenTraceSceneManager, game: Scene) -> None:
    first_screen = GameOverScene(options=game.options)
    manager.switch_to_scene(first_screen)
    step(manager)
    first_screen.next_scene = GameOverScene(options=game.options)


def _end_the_game_over_screen(manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.game_over()
    step(manager)
    required(manager.active_scene, what='the game-over screen').game_over()


def _give_up_while_the_screen_is_paused(manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.game_over()
    step(manager)
    _pause(manager, required(manager.active_scene, what='the game-over screen')).game_over()


def _ask_for_a_screen_with_its_own_layout(_manager: GoldenTraceSceneManager, game: Scene) -> None:
    game.next_scene = GameOverSceneWithItsOwnLayout(options=game.options)


# Each way a game reaches its game-over screen, from the running game
ROUTES_TO_GAME_OVER = [
    pytest.param(route, id=route.__name__.removeprefix('_').replace('_', ' '))
    for route in (
        _end_the_game,
        _ask_for_the_next_scene,
        _switch_at_once,
        _fade_to_game_over,
        _give_up_after_resuming,
        _give_up_without_resuming,
        _give_up_by_the_pause_screens_own,
        _open_from_the_pause_screen,
        _open_from_a_second_pause_screen,
        _pause_the_game_over_screen,
        _give_up_from_a_plain_pause_menu,
        _end_the_game_twice,
        _switch_to_two_screens_at_once,
        _open_a_second_screen_from_the_first,
        _end_the_game_over_screen,
        _give_up_while_the_screen_is_paused,
        _ask_for_a_screen_with_its_own_layout,
    )
]


class TestRestartOpensTheGameThatEnded:
    """However the game-over screen was reached, a restart there opens the game again."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('reach_game_over', ROUTES_TO_GAME_OVER)
    def test_space_starts_a_new_game(
        self, reach_game_over: Callable[[GoldenTraceSceneManager, Scene], None]
    ):
        """A fresh instance of the game's class, never a pause screen.

        bugs/2026-12-15-game-over-screen-restarts-the-pause-screen.md
        """
        with running_scene(RestartableGame) as manager:
            game = required(manager.active_scene, what='the game')
            step(manager)
            reach_game_over(manager, game)
            step(manager)
            assert isinstance(manager.active_scene, GameOverScene)

            _press_and_release(manager, key=pygame.K_SPACE)
            step(manager)

            new_game = manager.active_scene
            assert type(new_game) is RestartableGame
            assert new_game is not game

    def test_a_class_the_game_names_is_the_one_restarted(self):
        """``ended_game_class`` set before the screen is shown stands, whatever came before it."""

        class OtherGame(Scene):
            NAME = 'OtherGame'

        scene = GameOverScene(options={})
        scene.ended_game_class = OtherGame
        scene_manager = SceneManager()
        scene_manager.switch_to_scene(RestartableGame(options={}))
        scene_manager.switch_to_scene(scene)

        scene.play_again()

        assert type(scene_manager.active_scene) is OtherGame

    def test_a_class_a_screens_own_class_names_is_the_one_restarted(self):
        """``ended_game_class = SecondLevel`` in a subclass's body, the natural way to set it."""

        class SecondLevel(Scene):
            NAME = 'SecondLevel'

        class ScreenBeforeTheSecondLevel(GameOverScene):
            ended_game_class = SecondLevel

        scene = ScreenBeforeTheSecondLevel(options={})
        scene_manager = SceneManager()
        scene_manager.switch_to_scene(RestartableGame(options={}))
        scene_manager.switch_to_scene(scene)

        scene.play_again()

        assert type(scene_manager.active_scene) is SecondLevel

    def test_one_screen_shown_twice_restarts_the_latest_game(self):
        """The game before it is worked out each time it is shown."""

        class SecondLevel(Scene):
            NAME = 'SecondLevel'

        scene = GameOverScene(options={})
        scene_manager = SceneManager()
        scene_manager.switch_to_scene(RestartableGame(options={}))
        scene_manager.switch_to_scene(scene)
        scene_manager.switch_to_scene(SecondLevel(options={}))
        scene_manager.switch_to_scene(scene)

        scene.play_again()

        assert type(scene_manager.active_scene) is SecondLevel

    @pytest.mark.parametrize('kind', ['attribute', 'method'])
    def test_a_game_may_use_the_name_played_scene(self, kind):
        """The engine asks its own private method, so a game's own name breaks nothing."""

        class GameWithAnAttribute(Scene):
            NAME = 'GameWithAnAttribute'

            def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
                super().__init__(options=options)
                self.played_scene = 'the school play, scene two'

        class GameWithAMethod(Scene):
            NAME = 'GameWithAMethod'

            def played_scene(self: Self) -> str:
                return 'the school play, scene two'

        game_class = GameWithAnAttribute if kind == 'attribute' else GameWithAMethod
        scene_manager = SceneManager()
        game = game_class(options={})
        scene_manager.switch_to_scene(game)
        game.game_over()
        screen = scene_manager.active_scene
        assert isinstance(screen, GameOverScene)

        screen.play_again()

        assert type(scene_manager.active_scene) is game_class

    def test_a_pause_screen_over_no_scene_is_restarted_itself(self):
        """The run's first scene is a pause screen: there is no game behind it to find."""
        with running_scene(LonePauseScreen) as manager:
            pause_screen = required(manager.active_scene, what='the pause screen')
            pause_screen.game_over()
            screen = manager.active_scene
            assert isinstance(screen, GameOverScene)

            screen.play_again()

            new_scene = manager.active_scene
            assert type(new_scene) is LonePauseScreen
            assert new_scene is not pause_screen
