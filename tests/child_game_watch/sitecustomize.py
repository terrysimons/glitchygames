"""Write down how each game of a test's child process runs: does it raise on an unhandled event?

``tests/child_games_raise.py`` puts this folder on ``PYTHONPATH`` and names a file in
``GLITCHYGAMES_TESTS_CHILD_GAMES_LOG``; Python imports ``sitecustomize`` at start-up, so every
Python process a test starts, and every one those start (a tool's replay of a game), loads it. When
such a process builds a game, one JSON line goes to the file: the game, its engine's
``no_unhandled_events`` option as the game runs with it, and the process's command line.

It only looks: a game's options, events and exit are what they are without it. It waits for the
engine to be imported (a process that runs no game gets one small import finder, gone once the
engine is loaded), then adds its line after ``GameEngine._initialize_event_managers``, which every
way to run a game calls once its scene is built (``start``, ``start_async``, a hosted start and the
golden-trace tools' ``GoldenTraceEngine.install_game``).

A pytest process that loaded the harness is left out: its own games are the harness's
(tests/unhandled_events_raise.py), and so are the children it starts, in a file of its own. Without
the variable it does nothing. The standard library only: it runs before any site is ready.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import sys
from importlib.abc import Loader, MetaPathFinder
from typing import TYPE_CHECKING, Any, override

if TYPE_CHECKING:
    from collections.abc import Sequence
    from importlib.machinery import ModuleSpec
    from types import ModuleType

CHILD_GAMES_LOG_VARIABLE = 'GLITCHYGAMES_TESTS_CHILD_GAMES_LOG'
ENGINE_MODULE = 'glitchygames.engine.game_engine'
HARNESS_MODULE = 'tests.harness'


def watch_the_engine(*, engine_class: Any, log_path: str) -> None:
    """Make every game this process builds add its line to the log.

    Args:
        engine_class: ``GameEngine``.
        log_path: The file to append to.

    """
    initialize_event_managers = engine_class._initialize_event_managers

    @functools.wraps(initialize_event_managers)
    def initialize_and_write_down(engine: Any) -> None:
        initialize_event_managers(engine)
        if HARNESS_MODULE in sys.modules:
            return
        scene_class = type(engine.running_game.instance)
        line = json.dumps({
            'game': f'{scene_class.__module__}:{scene_class.__qualname__}',
            'raises': bool(engine.options['no_unhandled_events']),
            'command': sys.orig_argv,
        })
        # One write to a file opened to append, so lines of several processes never mix
        descriptor = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(descriptor, f'{line}\n'.encode())
        finally:
            os.close(descriptor)

    engine_class._initialize_event_managers = initialize_and_write_down


class WatchingLoader(Loader):
    """The engine module's own loader, which then watches the engine's class."""

    def __init__(self, *, loader: Loader, log_path: str) -> None:
        """Keep the real loader and the log's path."""
        self.loader = loader
        self.log_path = log_path

    @override
    def create_module(self, spec: ModuleSpec) -> ModuleType | None:
        """Create the module as its own loader does.

        Returns:
            The loader's module, or None for an ordinary one.

        """
        return self.loader.create_module(spec)

    @override
    def exec_module(self, module: ModuleType) -> None:
        """Run the module with its own loader left in its place, then watch its engine class."""
        module.__loader__ = self.loader
        if module.__spec__ is not None:
            module.__spec__.loader = self.loader
        self.loader.exec_module(module)
        watch_the_engine(engine_class=module.GameEngine, log_path=self.log_path)


class EngineFinder(MetaPathFinder):
    """Finds the engine's module once, as Python would, and gives it the watching loader."""

    def __init__(self, *, log_path: str) -> None:
        """Keep the log's path."""
        self.log_path = log_path

    @override
    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        """Find the engine's module; nothing for any other.

        Returns:
            The module's own spec with the watching loader, or None.

        """
        if fullname != ENGINE_MODULE:
            return None
        sys.meta_path.remove(self)
        spec = importlib.util.find_spec(fullname)
        if spec is not None and spec.loader is not None:
            spec.loader = WatchingLoader(loader=spec.loader, log_path=self.log_path)
        return spec


# Imported by its full name it only names the variable (tests/child_games_raise.py)
if __name__ == 'sitecustomize' and os.environ.get(CHILD_GAMES_LOG_VARIABLE):
    sys.meta_path.insert(0, EngineFinder(log_path=os.environ[CHILD_GAMES_LOG_VARIABLE]))
