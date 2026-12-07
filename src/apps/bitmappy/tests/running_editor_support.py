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
import itertools
from typing import TYPE_CHECKING

import pygame

from glitchygames import events
from glitchygames.checks import required
from glitchygames.input.state import InputSnapshot, set_current_input

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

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

    def strip_sprite(self, animation: str):
        """The film strip sprite showing an animation.

        Returns:
            The film strip sprite.

        Raises:
            LookupError: No film strip shows the animation.

        """
        for sprite in self.scene.film_strip_sprites.values():
            if sprite.film_strip_widget.current_animation == animation:
                return sprite
        raise LookupError(animation)

    def frame_position(self, *, animation: str, frame: int) -> tuple[int, int]:
        """The screen position of a frame's thumbnail in its film strip.

        Returns:
            tuple[int, int]: The thumbnail's center.

        """
        sprite = self.strip_sprite(animation)
        frame_rect = sprite.film_strip_widget.frame_layouts[animation, frame]
        return (sprite.rect.x + frame_rect.centerx, sprite.rect.y + frame_rect.centery)

    def strip_position_off_the_frames(self, animation: str) -> tuple[int, int]:
        """A screen position on a film strip that is on none of its frames.

        Returns:
            tuple[int, int]: The position.

        Raises:
            LookupError: Every position of the strip is on a frame.

        """
        sprite = self.strip_sprite(animation)
        widget = sprite.film_strip_widget
        for strip_y in range(sprite.rect.height // 2, sprite.rect.height):
            for strip_x in range(sprite.rect.width - 1, 0, -1):
                if widget.get_frame_at_position((strip_x, strip_y)) is None:
                    return (sprite.rect.x + strip_x, sprite.rect.y + strip_y)
        raise LookupError(animation)

    def write_picture(self, path: Path, *, color: tuple[int, int, int]) -> Path:
        """Write a PNG the canvas's size, all one color.

        Returns:
            Path: The PNG.

        """
        canvas = self.scene.canvas
        picture = pygame.Surface((canvas.pixels_across, canvas.pixels_tall))
        picture.fill(color)
        pygame.image.save(picture, str(path))
        return path

    def drop_file_at(self, path: Path, *, position: tuple[int, int]) -> None:
        """Drop a file at a screen position, as from the desktop, then settle.

        A drop carries no position: the handler reads the frame's polled mouse position (on a
        real driver a posted motion does not move the pointer), so the position is installed and
        the scene's drop handler called, as the desktop's drop reaches it.
        """
        set_current_input(
            snapshot=InputSnapshot(
                pressed_scancodes=frozenset(),
                modifiers=0,
                mouse_position=position,
                mouse_buttons=(False, False, False),
                mouse_focused=True,
            )
        )
        self.scene.on_drop_file_event(events.DropFileEvent(pygame.DROPFILE, file=str(path)))
        self.settle()

    def canvas_screen_rgb(self, *, x: int, y: int) -> tuple[int, int, int]:
        """The color on the screen at a point of the canvas (canvas coordinates).

        What the player sees, not the canvas's own image: a canvas repainted but never marked to
        redraw keeps its old picture on the screen, and only the screen shows that.
        """
        canvas = self.scene.canvas
        red, green, blue, _ = required(
            pygame.display.get_surface(), what='the display surface'
        ).get_at((
            canvas.rect.x + x,
            canvas.rect.y + y,
        ))
        return (red, green, blue)

    def canvas_screen_digest(self) -> str:
        """A short digest of the screen over the canvas, to compare without printing its bytes."""
        return hashlib.sha256(self.canvas_screen_bytes()).hexdigest()[:SCREEN_DIGEST_LENGTH]

    def canvas_screen_bytes(self) -> bytes:
        """The screen's RGB bytes over the canvas's rectangle (what the player sees of it)."""
        screen = required(pygame.display.get_surface(), what='the display surface')
        area = self.scene.canvas.rect.clip(screen.get_rect())
        return pygame.image.tobytes(screen.subsurface(area), 'RGB')


class UndoingEditor(RunningEditor):
    """The running editor with mouse clicks, film strip clicks and the undo and redo keys.

    It also says what one undo must restore: every frame's pixels and the selection.
    """

    def click(self, position: tuple[int, int]) -> None:
        """Click the left mouse button at a screen position, then let the editor settle."""
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1))
        self.settle()

    def press_with_control(self, key: int) -> None:
        """Press a key with Control held (Ctrl+Z undoes, Ctrl+Y redoes), then settle."""
        held = {
            'key': key,
            'mod': pygame.KMOD_LCTRL,
            'unicode': pygame.key.name(key),
            'scancode': 0,
        }
        self.run_frame(
            pygame.event.Event(pygame.KEYDOWN, **held), pygame.event.Event(pygame.KEYUP, **held)
        )
        self.settle()

    def click_tab(self, *, animation: str, tab_class_name: str) -> None:
        """Click a film strip's tab: FilmStripTab adds an animation, FilmTabWidget a frame."""
        sprite = self.strip_sprite(animation)
        (tab,) = [
            tab
            for tab in sprite.film_strip_widget.film_tabs
            if type(tab).__name__ == tab_class_name
        ][:1]
        self.click((sprite.rect.x + tab.rect.centerx, sprite.rect.y + tab.rect.centery))

    def click_frame(self, *, animation: str, frame: int) -> None:
        """Click a frame's thumbnail in its film strip."""
        self.click(self.frame_position(animation=animation, frame=frame))

    def canvas_point(self, *, x: int, y: int) -> tuple[int, int]:
        """The screen position of the center of a canvas pixel.

        Returns:
            tuple[int, int]: The position.

        """
        canvas = self.scene.canvas
        return (
            canvas.rect.x + x * canvas.pixel_width + canvas.pixel_width // 2,
            canvas.rect.y + y * canvas.pixel_height + canvas.pixel_height // 2,
        )

    def choose_color(self, color: tuple[int, int, int]) -> None:
        """Make ``color`` (opaque) the color the canvas paints with."""
        red, green, blue = color
        self.scene.apply_color(red=red, green=green, blue=blue, alpha=255)

    def paint(self, *, x: int, y: int, color: tuple[int, int, int]) -> None:
        """Paint one canvas pixel in ``color`` with a click, then settle."""
        self.choose_color(color)
        self.click(self.canvas_point(x=x, y=y))

    def drag(self, pixels: list[tuple[int, int]], *, color: tuple[int, int, int]) -> None:
        """Paint a stroke over canvas pixels in ``color`` with one mouse drag, then settle."""
        self.choose_color(color)
        points = [self.canvas_point(x=x, y=y) for x, y in pixels]
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=points[0], button=1))
        for previous, point in itertools.pairwise(points):
            self.run_frame(
                pygame.event.Event(
                    pygame.MOUSEMOTION,
                    pos=point,
                    rel=(point[0] - previous[0], point[1] - previous[1]),
                    buttons=(1, 0, 0),
                )
            )
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=points[-1], button=1))
        self.settle()

    def pixel_at(self, *, x: int, y: int) -> tuple[int, int, int]:
        """The RGB of a pixel of the frame on the canvas.

        Returns:
            tuple[int, int, int]: The color.

        """
        red, green, blue, *_ = self.scene.canvas.canvas_interface.get_pixel_at(x, y)
        return (red, green, blue)

    def undo_steps(self) -> int:
        """Every step undo can take: the global stack and every frame's own stack.

        Returns:
            int: The count.

        """
        undo_redo = self.scene.undo_redo_manager
        return len(undo_redo.undo_stack) + sum(
            len(stack) for stack in undo_redo.frame_undo_stacks.values()
        )

    def state(self) -> tuple[dict[str, tuple[str, ...]], tuple[str, int]]:
        """What one undo must restore: every frame's pixels, by animation, and the selection.

        Returns:
            tuple: Each animation's frames, in order, as digests of their pixels, and the
            editor's selected (animation, frame).

        """
        frames_by_animation = {
            name: tuple(
                hashlib.sha256(repr(frame.get_pixel_data()).encode()).hexdigest()
                for frame in frames
            )
            for name, frames in self.scene.canvas.animated_sprite.animation_data.items()
        }
        return frames_by_animation, (self.scene.selected_animation, self.scene.selected_frame)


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
