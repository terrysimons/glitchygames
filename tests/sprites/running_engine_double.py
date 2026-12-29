"""A running engine, as far as the sprite cache can tell: its game and its options.

The sprite cache reads two things of the engine running in a context: the scene class it was given
(its top-level package is the cache folder) and its ``--sprite-cache`` option
(glitchygames/sprites/disk_cache.py). A test double of ``GameEngine`` that holds just those saves
building a real engine (a window, an audio engine, a scene) for tests of where sprites are kept.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

from glitchygames.engine.game_engine import CURRENT_ENGINE_SLOT, GameEngine

if TYPE_CHECKING:
    from pathlib import Path

    import pygame

    from glitchygames.engine_context import EngineContext
    from glitchygames.scenes import Scene


class RunningEngineDouble(GameEngine):
    """A game engine that holds only its game and its options (a test double)."""

    @override
    def __init__(
        self,
        game: type | Scene | None,
        icon: pygame.Surface | Path | str | None = None,
        *,
        options: dict[str, Any] | None = None,
    ) -> None:
        """Hold the game and the options; nothing else of an engine is made."""
        del icon
        self.game: Any = game
        self.options: dict[str, Any] = {} if options is None else options


def a_game_in_package(*, package: str) -> type:
    """Return a scene class whose top-level package is ``package``.

    Returns:
        The class.
    """
    return type('DoubleGame', (), {'__module__': f'{package}.game'})


def run_engine_double(*, context: EngineContext, package: str | None, **options: object) -> None:
    """Make an engine context run a double of an engine for a game in ``package``.

    Args:
        context: The context.
        package: The game's top-level package, or None for an engine with no game.
        options: The engine's options (``sprite_cache='ram'``).
    """
    game = None if package is None else a_game_in_package(package=package)
    # An engine given no game, as a tool would run one
    context.value(slot=CURRENT_ENGINE_SLOT).engine = RunningEngineDouble(
        game=game, options=dict(options)
    )
