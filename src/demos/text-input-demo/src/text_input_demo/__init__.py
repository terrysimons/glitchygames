"""Text Input Demo: one InputBox on a yellow background.

Run it with the ``text-input-demo`` console script or ``python -m text_input_demo``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Self, override

if TYPE_CHECKING:
    from glitchygames.events.base import KeyEvent, MouseButtonEvent

import pygame

from glitchygames.checks import required
from glitchygames.engine import GameEngine
from glitchygames.scenes import Scene
from glitchygames.sprite_calls import RemovalNotingGroup
from glitchygames.ui import InputBox
from glitchygames.ui.input_settings import set_key_repeat

# Its level is the engine's (--log-level): set here, at import, it reached every game.* logger in
# any process that imported the demo (the whole serial test suite logged at DEBUG; BUGS.md #235)
LOG = logging.getLogger('game')


class Game(Scene):
    """The main game class."""

    log = LOG

    # Set your game name/version here.
    NAME = 'Input Demo'
    VERSION = '1.0'

    def __init__(
        self: Self,
        options: dict[str, object],
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the Game.

        Args:
            options (dict[str, object]): The options passed to the game.
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = RemovalNotingGroup()

        super().__init__(options=options, groups=groups)
        self.input_box = InputBox(
            x=320,
            y=240,
            width=200,
            height=20,
            text='Test',
            parent=self,
            groups=groups,
            on_submit=self.on_input_box_submit_event,
        )

        self.background_color = (255, 255, 0)

        # The box is in the scene's own group (all_sprites), which draws it: a second group of
        # its own, and a blit in update(), drew it twice (BUGS.md #178 item 31)
        self.all_sprites.clear(required(self.screen, what='the scene screen'), self.background)

    @override
    def setup(self: Self) -> None:
        """Set up the game."""
        # Through the engine's call, which does nothing in an Arcade tile (SDL's key repeat is the
        # outer game's: glitchygames/ui/input_settings.py)
        set_key_repeat(delay=350)

    @override
    def cleanup(self: Self) -> None:
        """Clean up the game: the box gives up the focus, so key repeat is the game's again."""
        self.input_box.deactivate()
        super().cleanup()

    @override
    def update(self: Self) -> None:
        """Update the game: the box redraws every frame, for its blinking cursor."""
        self.input_box.dirty = 1
        super().update()

    def on_input_box_submit_event(self: Self, control: InputBox) -> None:
        """Handle input box submit events.

        Args:
            control: The control that submitted the event.

        """
        self.log.info('%s Got text input from: %s: %s', self.name, control.name, control.text)

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.input_box.activate()

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Handle key up events.

        Args:
            event (KeyEvent): The event to handle.

        """
        if self.input_box.is_active:
            self.input_box.on_key_up_event(event)
        elif event.key == pygame.K_TAB:
            self.input_box.activate()
        else:
            super().on_key_up_event(event)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Handle key down events.

        Args:
            event (KeyEvent): The event to handle.

        """
        if self.input_box.is_active:
            # Return submits the text: the box's key handling only confirms, so the scene submits
            # the box, which calls the scene's handler (its on_submit)
            if event.key == pygame.K_RETURN:
                self.input_box.on_input_box_submit_event(event)
            self.input_box.on_key_down_event(event)
        else:
            # Key down, not key up: a quit key quits on its release, not its press
            super().on_key_down_event(event)


def main() -> None:
    """Run the main entry point for the game."""
    GameEngine(game=Game).start()
