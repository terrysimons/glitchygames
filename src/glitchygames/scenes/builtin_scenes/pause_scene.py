#!/usr/bin/env python3
"""The pause screen every example game shows (the engine's built-in PauseScene)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Self, override

import pygame

from glitchygames.checks import required
from glitchygames.color import BLACK
from glitchygames.scenes.builtin_scene import BuiltInScene

if TYPE_CHECKING:
    from glitchygames.events.base import (
        ControllerButtonEvent,
        JoyButtonEvent,
        KeyEvent,
        WindowEvent,
    )
    from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scenes.gamepad_choice import GamepadChoice, GamepadChoiceButtons
from glitchygames.sprites import Sprite
from glitchygames.ui.message_screen import MessageScreen


class PauseOverlay(Sprite):
    """Semi-transparent overlay for pause screen."""

    def __init__(self: Self, game: Scene, screenshot: pygame.Surface) -> None:
        """Initialize the pause overlay.

        Args:
            game (Scene): The game instance
            screenshot (pygame.Surface): Screenshot of the game when paused

        """
        # Initialize the sprite with the screenshot dimensions
        super().__init__(x=0, y=0, width=screenshot.get_width(), height=screenshot.get_height())

        # The screenshot dimmed, with PAUSED centred on the game's screen: the shared
        # pause-style look (the replay's start screen draws the same way;
        # glitchygames/ui/message_screen.py)
        self.image = MessageScreen().render(
            backdrop=screenshot, area_size=(game.screen_width, game.screen_height)
        )

        self.rect = self.image.get_rect()
        self.dirty = 1


class PauseScene(BuiltInScene):
    """Pause scene that shows a semi-transparent overlay over the game."""

    # It presents the paused scene, so it cannot be rebuilt on its own (glitchygames/scene_start.py)
    CAPTURES_SCENE_START: ClassVar[bool] = False
    PAUSES_PREVIOUS_SCENE: ClassVar[bool] = True

    def __init__(self: Self, **kwargs: Any) -> None:
        """Initialize the pause scene.

        Args:
            **kwargs: Additional keyword arguments.

        """
        super().__init__(**kwargs)
        # Black under the overlay (named: a scene that sets no background shows the test
        # pattern), so the pause screen's own background is never the pattern wherever the
        # frozen screenshot does not cover it (a custom screenshot may be smaller)
        self.background_color = BLACK
        self.overlay = None
        self._space_pressed = False
        # A gamepad's Start or A resumes, B or Back quits, as SPACE and ESC do
        self._gamepad_buttons = GamepadChoiceButtons()
        # The gameplay scene this pause screen froze; the debug overlay inspects it instead
        self._paused_scene: Scene | None = None

    @override
    def setup(self: Self) -> None:
        """Set up the pause scene."""
        super().setup()

        # Create the pause overlay using the previous scene's screenshot
        previous_scene = self.scene_manager.previous_scene
        if isinstance(previous_scene, PauseScene):
            # Opened over another pause screen: the scene shown before is that screen, not the
            # game it froze (the scene manager still holds that game as the paused scene), so
            # resuming goes to the game, never back and forth between the two pause screens
            # Bug record: bugs/2026-12-16-a-pause-screen-over-a-pause-screen-never-resumes-the
            # -game.md
            previous_scene = previous_scene.paused_scene
        self._paused_scene = previous_scene
        if previous_scene:
            # Use the scene's screenshot property (which will use custom screenshot if set)
            screenshot = previous_scene.screenshot
        else:
            # This should not happen - scene manager should always have a previous_scene
            self.log.warning('No previous scene found - this should not happen!')
            # Fallback: create a black screenshot
            screenshot = pygame.Surface((self.screen_width, self.screen_height))
            screenshot.fill((0, 0, 0))

        game_engine = required(
            self.scene_manager.game_engine, what="the scene manager's game engine"
        )
        # The running game's scene (engine.game is its class: glitchygames/engine/running_game.py),
        # built before any frame runs, so before anything can pause it
        game = required(game_engine.running_game.instance, what="the running game's scene")
        self.overlay = PauseOverlay(game, screenshot)
        self.all_sprites.add(self.overlay)

        self.log.info('Pause scene setup complete')

    def _unpause_game(self: Self) -> None:
        """Unpause the paused scene, through its own ``unpause()``."""
        if self._paused_scene is None:
            self.log.warning('No paused scene found to unpause')
            return
        self._paused_scene.unpause()

    @property
    def paused_scene(self: Self) -> Scene | None:
        """The scene this pause screen froze (None before setup)."""
        return self._paused_scene

    @property
    @override
    def debug_subject(self: Self) -> Scene:
        """The paused gameplay scene, so the debug overlay keeps showing its hitboxes."""
        return self._paused_scene if self._paused_scene is not None else self

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Handle key down events for the pause scene.

        Args:
            event: The key down event

        """
        if event.key == pygame.K_SPACE:
            # Track that spacebar is pressed (but don't act on it yet)
            self._space_pressed = True
        elif event.key == pygame.K_ESCAPE:
            # Quit the game
            self.scene_manager.quit()
        else:
            super().on_key_down_event(event)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Handle key up events for the pause scene.

        Args:
            event: The key up event

        """
        if event.key == pygame.K_SPACE and self._space_pressed:
            # Spacebar was pressed and now released - resume the game
            self._space_pressed = False
            self.log.info('Resuming game...')
            self._unpause_game()
        elif event.key == pygame.K_ESCAPE:
            # ESC quit on its press: its release is this screen's, never a second quit
            self.consume_key_release(key=event.key)
        else:
            super().on_key_up_event(event)

    @override
    def on_controller_button_down_event(self: Self, event: ControllerButtonEvent) -> None:
        """A mapped gamepad's B or Back quits; Start or A arms resuming (gamepad_choice.py).

        Args:
            event: The controller button down event.

        """
        self._on_gamepad_button_down(event)
        super().on_controller_button_down_event(event)

    @override
    def on_controller_button_up_event(self: Self, event: ControllerButtonEvent) -> None:
        """A mapped gamepad's Start or A, released after its press here, resumes the game.

        Args:
            event: The controller button up event.

        """
        self._on_gamepad_button_up(event)
        super().on_controller_button_up_event(event)

    @override
    def on_joy_button_down_event(self: Self, event: JoyButtonEvent) -> None:
        """Any other gamepad's B or Back quits; Start or A arms resuming (gamepad_choice.py).

        Args:
            event: The joystick button down event.

        """
        self._on_gamepad_button_down(event)
        super().on_joy_button_down_event(event)

    @override
    def on_joy_button_up_event(self: Self, event: JoyButtonEvent) -> None:
        """Any other gamepad's Start or A, released after its press here, resumes the game.

        Args:
            event: The joystick button up event.

        """
        self._on_gamepad_button_up(event)
        super().on_joy_button_up_event(event)

    def _on_gamepad_button_down(self: Self, event: ControllerButtonEvent | JoyButtonEvent) -> None:
        """Quit for B or Back, as ESC does (BUGS.md #209 item 10: no gamepad could).

        Args:
            event: The button down event, from either layer.

        """
        if self._gamepad_buttons.button_pressed(event) is GamepadChoice.QUIT:
            self.scene_manager.quit()

    def _on_gamepad_button_up(self: Self, event: ControllerButtonEvent | JoyButtonEvent) -> None:
        """Resume the game for a Start or A pressed here, as SPACE does.

        Args:
            event: The button up event, from either layer.

        """
        if self._gamepad_buttons.button_released(event) is GamepadChoice.CONTINUE:
            self.log.info('Resuming game...')
            self._unpause_game()

    @override
    def on_window_focus_gained_event(self: Self, event: WindowEvent) -> None:
        """Auto-resume when the window regains focus.

        Waits a short time after setup to avoid the focus gained event
        that fires immediately when the pause scene is first displayed.

        Args:
            event: The focus gained event.

        """
        super().on_window_focus_gained_event(event)
        # Ignore focus events in the first 0.5s — the scene switch itself
        # triggers a focus lost/gained pair that we don't want to act on
        min_pause_duration = 0.5
        if self.dt_timer > min_pause_duration:
            self.log.info('Window focus regained — auto-resuming')
            self._unpause_game()
