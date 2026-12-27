#!usr/bin/env python3
"""Window."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

if TYPE_CHECKING:  # pragma: no cover
    import argparse  # pragma: no cover

    import pygame  # pragma: no cover

import pygame

from glitchygames.events import (
    WINDOW_EVENTS,
    ResourceManager,
    WindowDisplayChangedEvent,
    WindowEvent,
    WindowEvents,
    WindowGeometryEvent,
    set_event_types_allowed,
)

LOG = logging.getLogger('game.window')
LOG.addHandler(logging.NullHandler())


class WindowEventManager(ResourceManager):
    """Window manager event handler."""

    class WindowEventProxy(WindowEvents, ResourceManager):
        """Window manager event proxy."""

        # A proxy belongs to its manager: each construction is a new one (ResourceManager)
        SHARES_INSTANCE: ClassVar[bool] = False

        def __init__(self: Self, game: object = None) -> None:
            """Initialize the window manager proxy.

            Args:
                game (object): The game instance.

            """
            super().__init__(game)

            self.game: Any = game
            self.proxies = [self.game]

        @override
        def on_window_close_event(self: Self, event: WindowEvent) -> None:
            """Handle the window close event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_close_event(event)

        @override
        def on_window_enter_event(self: Self, event: WindowEvent) -> None:
            """Handle the window enter event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_enter_event(event)

        @override
        def on_window_exposed_event(self: Self, event: WindowEvent) -> None:
            """Handle the window exposed event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_exposed_event(event)

        @override
        def on_window_focus_gained_event(self: Self, event: WindowEvent) -> None:
            """Handle the window focus gained event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_focus_gained_event(event)

        @override
        def on_window_focus_lost_event(self: Self, event: WindowEvent) -> None:
            """Handle the window focus lost event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_focus_lost_event(event)

        @override
        def on_window_hidden_event(self: Self, event: WindowEvent) -> None:
            """Handle the window hidden event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_hidden_event(event)

        @override
        def on_window_hit_test_event(self: Self, event: WindowEvent) -> None:
            """Handle the window hit test event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_hit_test_event(event)

        @override
        def on_window_leave_event(self: Self, event: WindowEvent) -> None:
            """Handle the window leave event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_leave_event(event)

        @override
        def on_window_maximized_event(self: Self, event: WindowEvent) -> None:
            """Handle the window maximized event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_maximized_event(event)

        @override
        def on_window_minimized_event(self: Self, event: WindowEvent) -> None:
            """Handle the window minimized event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_minimized_event(event)

        @override
        def on_window_moved_event(self: Self, event: WindowGeometryEvent) -> None:
            """Handle the window moved event.

            Args:
                event (WindowGeometryEvent): The event to handle.

            """
            self.game.on_window_moved_event(event)

        @override
        def on_window_resized_event(self: Self, event: WindowGeometryEvent) -> None:
            """Handle the window resized event.

            Args:
                event (WindowGeometryEvent): The event to handle.

            """
            self.game.on_window_resized_event(event)

        @override
        def on_window_restored_event(self: Self, event: WindowEvent) -> None:
            """Handle the window restored event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_restored_event(event)

        @override
        def on_window_shown_event(self: Self, event: WindowEvent) -> None:
            """Handle the window shown event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_shown_event(event)

        @override
        def on_window_size_changed_event(self: Self, event: WindowGeometryEvent) -> None:
            """Handle the window size changed event.

            Args:
                event (WindowGeometryEvent): The event to handle.

            """
            self.game.on_window_size_changed_event(event)

        @override
        def on_window_take_focus_event(self: Self, event: WindowEvent) -> None:
            """Handle the window take focus event.

            Args:
                event (WindowEvent): The event to handle.

            """
            self.game.on_window_take_focus_event(event)

        @override
        def on_window_display_changed_event(self: Self, event: WindowDisplayChangedEvent) -> None:
            """Handle the window display changed event.

            Args:
                event (WindowDisplayChangedEvent): The event to handle.

            """
            self.game.on_window_display_changed_event(event)

    def __init__(self: Self, game: object = None) -> None:
        """Initialize the window event manager.

        Args:
            game (object): The game instance.

        """
        super().__init__(game=game)
        try:
            set_event_types_allowed(event_types=WINDOW_EVENTS, allowed=True)
        except pygame.error:
            LOG.debug('Failed to set allowed window events: pygame not fully initialized')
        self.proxies = [WindowEventManager.WindowEventProxy(game=game)]

    @classmethod
    def args(cls, parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
        """Add window-specific arguments to the global parser.

        Args:
            parser (argparse.ArgumentParser): The argument parser.

        Returns:
            argparse.ArgumentParser

        """
        _group = parser.add_argument_group('Window Options')

        return parser
