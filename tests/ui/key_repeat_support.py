"""What a game had set before a widget or dialog took the focus, and whether it is put back.

SDL's key repeat and text input are one setting per process: a widget that takes the focus
changes them, and a game that set its own (``pygame.key.set_repeat(350)``, text input on) wants
exactly that back when the widget loses the focus or a dialog hands back
(bugs/2026-12-13-input-box-leaves-key-repeat-on.md). The invariant does not depend on how a fix is
designed: after the hand-back, both settings equal what the game had before.

pygame-ce 2.5.8 has no getter for text input (the engine tracks it:
glitchygames/ui/input_settings.py, which a game's setup goes through; tests/sdl_text_input_probe.py
reads SDL's own). The calls to ``start_text_input`` and ``stop_text_input`` are recorded here
independently (the real calls still run) and the state is the last one made.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Self

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.ui.input_settings import (
    release_every_input_focus,
    set_key_repeat,
    set_text_input,
    text_input_is_on,
)
from tests.sdl_text_input_probe import sdl_text_input_is_active

if TYPE_CHECKING:
    from collections.abc import Generator

    from pytest_mock import MockerFixture

START = 'start_text_input'
STOP = 'stop_text_input'


class GameInputScenario(BaseModel):
    """What a game had set before a widget took the focus."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    repeat: tuple[int, int]
    text_input_on: bool


# A game that never touched either setting: key repeat off, text input ON (SDL2's start, measured
# with SDL_IsTextInputActive: tests/sdl_text_input_probe.py)
QUIET_GAME = GameInputScenario(repeat=(0, 0), text_input_on=True)
# A game with its own settings, like src/demos/text-input-demo (set_repeat(350)), whose interval
# (100) differs from the 200 a widget sets, so a widget's setting cannot match by chance; it
# turned text input off, so a widget's start is undone by the restore
BUSY_GAME = GameInputScenario(repeat=(350, 100), text_input_on=False)


class GameInputWatch:
    """The game's input settings before a widget took the focus, and the settings now."""

    def __init__(self, *, scenario: GameInputScenario) -> None:
        """Remember the scenario; ``begin`` puts the process in it."""
        self.scenario = scenario
        self._text_input_calls: list[str] = []
        self._real_start = pygame.key.start_text_input
        self._real_stop = pygame.key.stop_text_input

    def begin(self, *, mocker: MockerFixture) -> Self:
        """Record text input calls, then put the process in the scenario's state.

        Returns:
            GameInputWatch: This watch.

        """
        mocker.patch.object(pygame.key, START, side_effect=self._record_start)
        mocker.patch.object(pygame.key, STOP, side_effect=self._record_stop)
        # As a game does: through the engine's calls, which keep the text input state
        set_key_repeat(delay=self.scenario.repeat[0], interval=self.scenario.repeat[1])
        set_text_input(active=self.scenario.text_input_on)
        self._text_input_calls.clear()
        return self

    def end(self) -> None:
        """Put the process back to SDL's start: repeat off, text input on."""
        pygame.key.set_repeat()
        set_text_input(active=True)

    def _record_start(self, *arguments: object) -> None:
        self._text_input_calls.append(START)
        self._real_start(*arguments)

    def _record_stop(self, *arguments: object) -> None:
        self._text_input_calls.append(STOP)
        self._real_stop(*arguments)

    @property
    def text_input_on(self) -> bool:
        """Whether text input is on now: the last call made, else the scenario's.

        Returns:
            bool: True when text input is on.

        """
        if self._text_input_calls:
            return self._text_input_calls[-1] == START
        return self.scenario.text_input_on

    def current_scenario(self) -> GameInputScenario:
        """The settings the process holds now.

        Returns:
            GameInputScenario: Key repeat and text input as they are.

        """
        sdl_says = sdl_text_input_is_active()
        if sdl_says is not None:
            # The engine's tracking is SDL's real state, not only this watch's record of calls
            assert text_input_is_on() == sdl_says
        return GameInputScenario(repeat=pygame.key.get_repeat(), text_input_on=self.text_input_on)


def watch_game_input(
    *, mocker: MockerFixture, scenario: GameInputScenario
) -> Generator[GameInputWatch]:
    """Fixture body: put the process in the scenario, yield the watch, put SDL's start back.

    Yields:
        GameInputWatch: The watch.

    """
    watch = GameInputWatch(scenario=scenario).begin(mocker=mocker)
    yield watch
    # A test that ends with a stand-in widget focused stands for a scene that ends without cleanup
    release_every_input_focus()
    watch.end()
