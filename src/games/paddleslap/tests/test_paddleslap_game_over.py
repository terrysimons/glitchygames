"""PaddleSlap's Game Over: a frame whose balls are all dead ends the game.

Moved from the engine's tests (tests/game_objects/test_game_over_scene.py and
tests/scenes/builtin_scenes/test_game_over.py): they cover PaddleSlap's ``dt_tick``,
``PaddleSlapGameOverScene`` and its high-score save, not the engine's ``GameOverScene``.
"""

import logging

import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import golden_game, press, release
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from paddleslap import Game, PaddleSlapGameOverScene
from tests.running_game_support import running_game
from tests.state.recording_saves import saves_holding

LOG = logging.getLogger(__name__)
FRAME_SECONDS = 1 / 60


class TestGameOverIntegration:
    """Test Game Over integration with the main game."""

    @pytest.fixture
    def save_directory(self, mocker, tmp_path):
        """Send PaddleSlap's high-score saves to a temporary directory, not the user's.

        Returns:
            Path: The directory the saves go to.

        """
        mocker.patch(
            'glitchygames.state.manager.get_save_directory',
            side_effect=lambda app_name: tmp_path / app_name,
        )
        return tmp_path

    def test_game_over_triggered_when_all_balls_dead(self, save_directory):
        """A frame whose balls are all dead switches PaddleSlap to its Game Over scene."""
        game = Game(options={})
        assert game.balls, 'PaddleSlap serves balls when it is built'
        for ball in game.balls:
            ball.kill()

        # Run a frame's logic (dt_tick resolves collisions and checks for Game Over)
        game.dt_tick(0.0)

        assert game.balls == []
        assert isinstance(game.next_scene, PaddleSlapGameOverScene)
        assert game.next_scene.final_score == game.rally_count
        assert game.next_scene.high_scores == [{'score': game.rally_count}]
        assert game.previous_scene == game
        # The high score was saved in the temporary save directory
        assert any((save_directory / 'paddleslap').iterdir())


@pytest.mark.draws_frames
def test_pausing_as_the_last_ball_dies_saves_the_score_once():
    """SPACE let go in the frame the game ends: PAUSED, then the game over, with one new score.

    The resumed game ran another frame, found no balls and saved the rally again
    (bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md).
    """

    def run_frame_with(*posted: pygame.event.Event) -> None:
        for event in posted:
            post_input_event(event)
        manager.dt = FRAME_SECONDS
        manager.run_frame()

    with golden_game(scene_class=Game, random_seed=1) as manager:
        game = manager.active_scene
        assert isinstance(game, Game)
        run_frame_with(press(pygame.K_SPACE))
        for ball in game.balls:
            ball.kill()

        run_frame_with(release(pygame.K_SPACE))

        assert isinstance(manager.active_scene, PauseScene)
        run_frame_with(press(pygame.K_SPACE))
        run_frame_with(release(pygame.K_SPACE))
        game_over = manager.active_scene
        assert isinstance(game_over, PaddleSlapGameOverScene)
        assert game_over.high_scores == [{'score': game.rally_count}]
        assert game.saves.load('high_scores')['scores'] == game_over.high_scores
        # Draw it: the switch left the screen black
        run_frame_with()


def test_game_over_condition():
    """Test that Game Over is triggered when all balls are dead."""
    # Initialize pygame (minimal setup)
    pygame.init()
    screen = set_display_mode(size=(800, 600))

    # Create a game instance
    game = Game(options={})
    game.setup()

    # Check initial state
    initial_ball_count = len(game.balls)
    LOG.debug('Initial ball count: %s', initial_ball_count)

    # Simulate all balls being killed
    for ball in game.balls:
        ball.kill()

    # Check that balls are marked as dead
    dead_balls = [ball for ball in game.balls if not ball.alive()]
    LOG.debug('Dead balls: %s', len(dead_balls))

    # Run a frame's logic, which removes dead balls and should trigger Game Over
    game.dt_tick(0.0)

    # Check if Game Over was triggered (balls list should be empty after cleanup)
    final_ball_count = len(game.balls)
    LOG.debug('Final ball count after update: %s', final_ball_count)

    # Verify that all balls were removed
    assert final_ball_count == 0, f'Expected 0 balls, got {final_ball_count}'
    LOG.info('✅ Game Over condition properly detected!')

    pygame.quit()


# A saved table the game cannot read (game code plan, sub-plan 2): refused by default
REFUSED_TABLE = {'scores': [{'score': 50}, {'floor': 3}]}


@pytest.mark.expected_log(
    'ERROR',
    'glitchygames.state.high_scores',
    'High score not saved, the saved table was left as it is: The high_scores save holds an inv',
)
def test_a_refused_high_score_table_still_shows_this_rally_and_saves_nothing(caplog):
    """The default policy leaves the file as it is, logs once, and the screen gets the rally."""
    saves = saves_holding(REFUSED_TABLE)
    game = object.__new__(Game)
    game.saves, game.rally_count, game.options = saves, 40, {}

    with caplog.at_level(logging.ERROR, logger='glitchygames.state.high_scores'):
        shown = game._save_high_score()

    assert shown == [{'score': 40}]
    assert [call[0] for call in saves.calls] == ['load']
    assert len([record for record in caplog.records if record.levelno == logging.ERROR]) == 1


@pytest.mark.expected_log(
    'WARNING',
    'glitchygames.state.high_scores',
    "Dropping an invalid high score from high_scores: {'floor': 3}",
)
def test_dropping_invalid_high_scores_saves_the_rally_among_the_valid_ones():
    """--invalid-high-scores drop: the unreadable entry goes, the rest and the rally stay."""
    saves = saves_holding(REFUSED_TABLE)
    game = object.__new__(Game)
    game.saves, game.rally_count, game.options = saves, 40, {'invalid_high_scores': 'drop'}

    assert game._save_high_score() == [{'score': 50}, {'score': 40}]
    assert saves.calls[-1] == ('save', 'high_scores', {'scores': [{'score': 50}, {'score': 40}]})


@pytest.mark.draws_frames
def test_one_escape_asks_to_quit_once():
    """One Esc, pressed then let go, asks to quit once: on its press, as GameOverScene does.

    The screen inherits GameOverScene's keys: the press quits, and the release is the screen's,
    never a second quit
    (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with running_game(scene_class=PaddleSlapGameOverScene) as (game, _screen):
        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (1, 0)
