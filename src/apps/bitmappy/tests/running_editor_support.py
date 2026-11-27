"""The real Bitmappy editor in the engine's frame harness, driven by posted pygame events.

Tests that need the whole editor (its scene, canvas, film strips and color well, drawn frame by
frame) subclass ``RunningEditor`` for their own steps and open it with ``running_editor_manager``::

    with running_editor_manager() as manager:
        editor = RunningEditor(manager)
        editor.press_key(pygame.K_m)
"""

from __future__ import annotations

import contextlib
import hashlib
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from collections.abc import Generator

# Idle frames that leave a running editor with nothing marked to redraw
IDLE_FRAMES = 5
# Hex digits of a screen digest: enough to tell two pictures apart in a test
SCREEN_DIGEST_LENGTH = 16


class RunningEditor:
    """The running editor: its frame manager and scene, and posting events to a frame."""

    def __init__(self, manager) -> None:
        """Hold the frame manager and its active scene, the editor."""
        self.manager = manager
        self.scene = manager.active_scene

    def run_frame(self, *frame_events: pygame.event.Event) -> None:
        """Post the events, then run one frame of the editor."""
        for event in frame_events:
            pygame.event.post(event)
        self.manager.run_frame()

    def key_down(self, key: int) -> None:
        """Press a key (held until ``key_up``), then run a frame."""
        self.run_frame(_key_event(event_type=pygame.KEYDOWN, key=key))

    def key_up(self, key: int) -> None:
        """Release a key, then run a frame."""
        self.run_frame(_key_event(event_type=pygame.KEYUP, key=key))

    def press_key(self, key: int) -> None:
        """Press and release a key in one frame."""
        self.run_frame(
            _key_event(event_type=pygame.KEYDOWN, key=key),
            _key_event(event_type=pygame.KEYUP, key=key),
        )

    def settle(self, frames: int = IDLE_FRAMES) -> None:
        """Run idle frames, so whatever was marked to redraw has drawn and been cleared."""
        for _ in range(frames):
            self.run_frame()

    def canvas_screen_rgb(self, *, x: int, y: int) -> tuple[int, int, int]:
        """The color on the screen at a point of the canvas (canvas coordinates).

        What the player sees, not the canvas's own image: a canvas repainted but never marked to
        redraw keeps its old picture on the screen, and only the screen shows that.
        """
        canvas = self.scene.canvas
        red, green, blue, _ = pygame.display.get_surface().get_at((
            canvas.rect.x + x,
            canvas.rect.y + y,
        ))
        return (red, green, blue)

    def canvas_screen_digest(self) -> str:
        """A short digest of the screen over the canvas, to compare without printing its bytes."""
        return hashlib.sha256(self.canvas_screen_bytes()).hexdigest()[:SCREEN_DIGEST_LENGTH]

    def canvas_screen_bytes(self) -> bytes:
        """The screen's RGB bytes over the canvas's rectangle (what the player sees of it)."""
        screen = pygame.display.get_surface()
        area = self.scene.canvas.rect.clip(screen.get_rect())
        return pygame.image.tobytes(screen.subsurface(area), 'RGB')


def _key_event(*, event_type: int, key: int) -> pygame.event.Event:
    """Return a key event for a key with no modifier held.

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(event_type, key=key, mod=0, unicode=pygame.key.name(key), scancode=0)


@contextlib.contextmanager
def running_editor_manager() -> Generator[object]:
    """Run the real editor in the engine's frame harness, and stop it afterwards.

    Lucid Circuit is off: the editor would otherwise start its AI worker process for nothing.

    Yields:
        The frame manager (its ``active_scene`` is the editor).

    """
    from bitmappy.editor import BitmapEditorScene
    from glitchygames.replay.tools.golden_traces import golden_game

    with golden_game(
        scene_class=BitmapEditorScene, random_seed=1, extra_arguments=['--no-lucid-circuit']
    ) as manager:
        yield manager
