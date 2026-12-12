"""What PaddleSlap tells the AI console: what no sprite shows."""

from __future__ import annotations

from src.games.paddleslap.tests.test_paddleslap import PADDLESLAP_TEST_OPTIONS

from paddleslap import Game


def test_it_says_the_score_and_the_balls_in_play() -> None:
    """Read straight from the game's own state: its rally count and its balls."""
    game = Game(options={**PADDLESLAP_TEST_OPTIONS, 'balls': 2})
    game.rally_count = 7

    assert game.describe_for_ai() == {'rally_count': 7, 'balls_in_play': 2}
