"""Protocols for the Bitmappy editor subsystem interfaces.

Defines the EditorContext protocol that captures what extracted subsystem managers
(ControllerEventHandler, FileIOManager, FilmStripCoordinator, etc.)
need from the editor. This makes cross-class dependencies explicit and type-safe.

A manager that needs only a few of the editor's members declares a narrower protocol of just
those (``AIEditorContext`` for AIManager, ``FileIOEditorContext`` for FileIOManager): the editor
satisfies it structurally, and a test's
stand-in can too, without standing in for the whole editor
(plans/2026-11-26-ty-checks-the-tests.md, step 2). Members a manager only reads are properties,
so a class that keeps them as attributes, or as narrower types, still satisfies the protocol.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from contextlib import AbstractContextManager

    import pygame

    from bitmappy.animated_canvas import AnimatedCanvasSprite
    from bitmappy.controllers.manager import MultiControllerManager
    from bitmappy.controllers.modes import ModeSwitcher
    from bitmappy.controllers.selection import ControllerSelection
    from bitmappy.drop_answer import DropAnswer
    from bitmappy.film_strip import FilmStripWidget
    from bitmappy.film_strip_coordinator import FilmStripCoordinator
    from bitmappy.film_strip_sprite import FilmStripSprite
    from bitmappy.history.operations import (
        CanvasOperationTracker,
        ControllerPositionOperationTracker,
        FilmStripOperationTracker,
    )
    from bitmappy.history.undo_redo import UndoRedoManager
    from bitmappy.indicators.collision import VisualCollisionManager
    from bitmappy.scroll_arrow import ScrollArrowSprite
    from bitmappy.slider_manager import SliderManager
    from glitchygames.events import DropFileEvent, HashableEvent
    from glitchygames.input.input_devices import InputDevices
    from glitchygames.sprites import AnimatedSprite
    from glitchygames.sprites.frame import SpriteFrame
    from glitchygames.ui import ColorWellSprite, SliderSprite, TabControlSprite


class CanvasEditorServices(Protocol):
    """What the canvas asks of its editor when it loads a sprite or records a stroke.

    Part of EditorContext (which the canvas holds its editor as), kept apart by subject.
    """

    def start_new_undo_history(self) -> None:
        """Forget the undo/redo history (the canvas got another sprite)."""
        ...

    def remember_content_as_saved(self) -> None:
        """Note the sprite as it is now as saved (after a save, a load or a new canvas)."""
        ...

    @property
    def content_replacement_is_open(self) -> bool:
        """Whether the sprite may be replaced now (only inside the editor's replace guard)."""
        ...

    def replacing_content(self) -> AbstractContextManager[None]:
        """Open the replacement of the sprite for a ``with`` block (the guard's ``proceed``)."""
        ...

    def converted_picture(self, file_path: str) -> str:
        """Convert a picture to a sprite file's text in memory; ValueError on failure."""
        ...

    def submit_pixel_changes_if_ready(self) -> None:
        """Submit the pending pixel changes as one undo step, if any are pending."""
        ...

    def submit_pixel_changes_for_frame(self, *, animation: str, frame: int) -> None:
        """Submit the pending pixel changes as one undo step on the frame at that place."""
        ...

    def update_ai_sprite_position(self) -> None:
        """Place the AI panel again after the canvas changed size."""
        ...


class EditorContext(CanvasEditorServices, Protocol):
    """Protocol defining what extracted subsystem managers need from the editor.

    This protocol captures the public API surface that ControllerEventHandler,
    AIManager, FileIOManager, FilmStripCoordinator, and other extracted classes
    depend on. BitmapEditorScene satisfies this protocol structurally.
    """

    # ── Manager objects ──────────────────────────────────────────────────

    multi_controller_manager: MultiControllerManager
    mode_switcher: ModeSwitcher
    visual_collision_manager: VisualCollisionManager
    canvas_operation_tracker: CanvasOperationTracker
    controller_position_operation_tracker: ControllerPositionOperationTracker
    film_strip_operation_tracker: FilmStripOperationTracker
    undo_redo_manager: UndoRedoManager

    # ── Subsystem managers ───────────────────────────────────────────────

    controller_handler: Any  # ControllerEventHandler (avoids circular import)
    film_strip_coordinator: FilmStripCoordinator

    @property
    def slider_manager(self) -> SliderManager:
        """The color sliders' manager (the film strip sprite samples a color through it)."""
        ...

    @property
    def input_devices(self) -> InputDevices:
        """The devices the game sees (``Scene.input_devices``): the controllers come from these."""
        ...

    # ── State collections ────────────────────────────────────────────────

    controller_selections: dict[int, ControllerSelection]
    film_strips: dict[str, FilmStripWidget]
    film_strip_sprites: dict[str, FilmStripSprite]
    current_pixel_changes_dict: dict[Any, Any]

    # ── Canvas & sprites ─────────────────────────────────────────────────

    canvas: AnimatedCanvasSprite

    @property
    def all_sprites(self) -> pygame.sprite.LayeredDirty[Any]:
        """The scene's sprite group (a Scene property: its setter pins dirty-rect drawing)."""
        ...

    # ── UI components ────────────────────────────────────────────────────

    red_slider: SliderSprite
    green_slider: SliderSprite
    blue_slider: SliderSprite
    alpha_slider: SliderSprite
    color_well: ColorWellSprite
    tab_control: TabControlSprite
    slider_input_format: str
    debug_text: Any  # MultiLineTextBox at runtime
    scroll_up_arrow: ScrollArrowSprite | None
    film_strip_widget: FilmStripWidget | None  # Legacy reference

    # ── Pixel change tracking ────────────────────────────────────────────

    # True while an undo or redo applies its change, so the change is not tracked as a new one
    applying_undo_redo: bool
    # True while an action (adding or deleting an animation, adding a frame, start-up) selects a
    # frame as part of itself: that selection is not an undo step of its own
    selection_recording_paused: bool

    # ── Selection state ──────────────────────────────────────────────────

    selected_animation: str
    selected_frame: int
    selected_frame_visible: bool
    film_strip_scroll_offset: int
    max_visible_strips: int
    dirty: int

    # ── Screen / display ─────────────────────────────────────────────────

    screen: pygame.Surface | None
    screen_width: int
    screen_height: int
    background: pygame.Surface
    dt: float  # Delta time from scene update

    # ── Film strip drag state ────────────────────────────────────────────

    is_dragging_film_strips: bool
    film_strip_drag_start_y: int | None
    film_strip_drag_start_offset: int | None

    # ── Scene support ────────────────────────────────────────────────────

    options: dict[str, Any]
    name: Any  # Class attribute NAME on Scene, type varies
    next_scene: Any  # Scene to switch to at the end of the frame (Scene | None)

    @property
    def log(self) -> logging.Logger:
        """The editor's logger.

        Declared as a read-only property because Scene defines ``log`` as a
        ``ClassVar[logging.Logger]``; a plain (mutable) protocol attribute would
        require instance writes, which a ClassVar does not accept.
        """
        ...

    @property
    def screenshot(self) -> pygame.Surface:
        """A screenshot of the scene (Scene defines this as a read-only property)."""
        ...

    # ── Cross-class API methods ──────────────────────────────────────────

    def handle_undo(self) -> None:
        """Perform an undo operation."""
        ...

    def handle_redo(self) -> None:
        """Perform a redo operation."""
        ...

    def get_current_color(self) -> tuple[int, int, int, int]:
        """Get the current RGBA drawing color from the sliders."""
        ...

    def apply_color(self, *, red: int, green: int, blue: int, alpha: int) -> None:
        """Set the drawing color: the sliders, the color well and the canvas color."""
        ...

    def toggle_eraser(self) -> None:
        """Turn the eraser on or off: painting leaves the transparency key while it is on."""
        ...

    def update_film_strip_visibility(self) -> None:
        """Update which film strips are visible based on scroll offset."""
        ...

    def update_scroll_arrows(self) -> None:
        """Update scroll arrow visibility based on scroll position."""
        ...

    def frames_by_animation(self) -> Mapping[str, Sequence[SpriteFrame]]:
        """The edited sprite's frames by animation, as they are now (the live lists)."""
        ...

    def selection_not_recorded(self) -> AbstractContextManager[None]:
        """Pause recording frame selections as undo steps for the length of a ``with`` block."""
        ...

    def on_film_strip_frame_selected(
        self,
        film_strip_widget: FilmStripWidget,
        animation: str,
        frame: int,
    ) -> None:
        """Handle a frame selection event from a film strip widget."""
        ...

    def on_animation_rename(self, old_name: str, new_name: str) -> None:
        """Rename an animation, as a film strip's rename editing asks."""
        ...

    def update_film_strip_selection_state(self) -> None:
        """Synchronize film strip selection highlights with current state."""
        ...

    def on_slider_event(self, trigger: HashableEvent | SliderSprite) -> None:
        """Handle a slider value change event."""
        ...

    def on_tab_change_event(self, tab_format: str) -> None:
        """Handle a change of the sliders' text box format."""
        ...

    def _reset_canvas_for_new_file(self, width: int, height: int, pixel_size: int) -> None:
        """Reset the canvas for a new file."""
        ...

    def on_new_file_event(self, dimensions: str) -> None:
        """Handle new file creation."""
        ...

    # Note: undo/redo system initialization is handled by EditorSetup delegate


class TextBox(Protocol):
    """A text box whose text a manager reads and replaces (the editor's MultiLineTextBox)."""

    @property
    def text(self) -> str:
        """The box's text."""
        ...

    @text.setter
    def text(self, value: str) -> None: ...


class AICanvas(Protocol):
    """What AIManager reads from the editor's canvas (AnimatedCanvasSprite satisfies it)."""

    @property
    def animated_sprite(self) -> AnimatedSprite | None:
        """The sprite the canvas edits."""
        ...

    @property
    def pixels(self) -> Sequence[tuple[int, ...]]:
        """The canvas's pixels, row by row."""
        ...

    @property
    def pixels_across(self) -> int:
        """The canvas's width in pixels."""
        ...

    @property
    def pixels_tall(self) -> int:
        """The canvas's height in pixels."""
        ...

    @property
    def current_animation(self) -> str:
        """The animation the canvas shows ('' when none)."""
        ...

    def on_load_file_event(
        self, event: HashableEvent | str, *, counts_as_saved: bool = True
    ) -> bool:
        """Load a sprite file (an event whose text is the file, or the file) into the canvas.

        ``counts_as_saved`` is False for a sprite that is no file of the user's (an AI answer).
        True when it loaded; False when it failed, and the canvas has shown why.
        """
        ...

    def request_redraw(self) -> None:
        """Ask for the canvas to be repainted in this frame."""
        ...


class ReplacesContentAfterAsking(Protocol):
    """The editor's one guard on replacing the sprite (``replace_content_after_asking``)."""

    @property
    def replacement_is_waiting(self) -> bool:
        """Whether a replacement of the sprite waits for the player's answer."""
        ...

    def replace_content_after_asking(
        self,
        *,
        what: str,
        proceed: Callable[[], object],
        declined: Callable[[], object] | None = None,
        replaces_ai_result: bool = False,
    ) -> None:
        """Run ``proceed`` (which replaces the sprite) once unsaved changes are dealt with."""
        ...

    def remember_content_as_ai_result(self) -> None:
        """Note the sprite as it is now as the AI's latest result (an untouched one is replaced)."""
        ...


class AIEditorContext(ReplacesContentAfterAsking, Protocol):
    """What AIManager needs from the editor: its canvas, its debug text box and its sprites.

    The canvas and the text box may be absent while the editor is being built.
    """

    @property
    def canvas(self) -> AICanvas | None:
        """The canvas, or None before it exists."""
        ...

    @property
    def debug_text(self) -> TextBox | None:
        """The AI's text box, or None before it exists."""
        ...

    @property
    def all_sprites(self) -> Iterable[pygame.sprite.DirtySprite]:
        """The scene's sprites, all dirty sprites (marked to redraw after a sprite loads)."""
        ...


class WorkerQueue[ItemT](Protocol):
    """A queue between the editor and the AI worker (multiprocessing.Queue satisfies it)."""

    def put(self, obj: ItemT, *, block: bool = True, timeout: float | None = None) -> None:
        """Put an item on the queue."""
        ...

    def close(self) -> None:
        """Close the queue: nothing more is put on it from this process."""
        ...

    def cancel_join_thread(self) -> None:
        """Let this process exit without waiting until everything put on the queue is written."""
        ...


class FrameCanvas(Protocol):
    """What a film strip sprite needs of its canvas: its size, and showing a frame.

    AnimatedCanvasSprite satisfies it.
    """

    @property
    def pixels_across(self) -> int:
        """The canvas's width in pixels."""
        ...

    @property
    def pixels_tall(self) -> int:
        """The canvas's height in pixels."""
        ...

    def show_frame(self, animation: str, frame: int, /) -> None:
        """Show a frame of an animation on the canvas."""
        ...


class QueueReader[ItemT](Protocol):
    """Where the AI worker takes its requests from: a queue's blocking get.

    ``multiprocessing.Queue`` (the editor's) and ``queue.Queue`` satisfy it.
    """

    def get(self) -> ItemT:
        """Take the next item, waiting for one."""
        ...


class TimedQueueReader[ItemT](Protocol):
    """Where the editor's response reader takes the worker's responses from.

    ``multiprocessing.Queue`` satisfies it.
    """

    def get(self, *, timeout: float | None = None) -> ItemT:
        """Take the next item, waiting at most ``timeout`` seconds (``queue.Empty`` after)."""
        ...


class WorkerResponseQueue[ItemT](WorkerQueue[ItemT], TimedQueueReader[ItemT], Protocol):
    """The queue the AI worker's responses come on (``ai_response_reader.ResponseQueue``)."""

    def close_editors_write_end(self) -> None:
        """Close the editor's copy of the pipe's write end, once the worker has started."""
        ...


class ArrivedResponses[ItemT](Protocol):
    """The responses that have arrived, which the frame loop polls (a ``queue.Queue``)."""

    def get_nowait(self) -> ItemT:
        """Take the oldest item without waiting (``queue.Empty`` when there is none)."""
        ...


class QueueWriter[ItemT](Protocol):
    """Where the AI worker sends its responses: a queue's put."""

    def put(self, item: ItemT, /) -> None:
        """Put an item on the queue."""
        ...


class WorkerProcess(Protocol):
    """The AI worker process (multiprocessing.Process satisfies it)."""

    @property
    def pid(self) -> int | None:
        """The process id, once started."""
        ...

    def start(self) -> None:
        """Start the process."""
        ...

    def is_alive(self) -> bool:
        """Whether the process is running."""
        ...

    def join(self, timeout: float | None = None) -> None:
        """Wait for the process to end, at most ``timeout`` seconds."""
        ...

    def terminate(self) -> None:
        """Ask the process to stop (SIGTERM)."""
        ...

    def kill(self) -> None:
        """Stop the process (SIGKILL)."""
        ...


class DropTarget(Protocol):
    """A film strip that may take a dropped file (FilmStripSprite satisfies it)."""

    def on_drop_file_event(self, event: DropFileEvent) -> DropAnswer:
        """Take or refuse the dropped file if it was dropped on this strip.

        Returns:
            DropAnswer: Taken, refused with its reason, or not mine (the drop is elsewhere).

        """
        ...


class DropCanvas(Protocol):
    """What FileIOManager reads from the editor's canvas: where it is and its size in pixels."""

    @property
    def rect(self) -> pygame.Rect | pygame.FRect | None:
        """Where the canvas is on the screen (a drop over it loads the file)."""
        ...

    @property
    def pixels_across(self) -> int:
        """The canvas's width in pixels (a dropped PNG is scaled to it)."""
        ...

    @property
    def pixels_tall(self) -> int:
        """The canvas's height in pixels."""
        ...


class LoadingCanvas(Protocol):
    """The sprite FileIOManager loads a dropped file into (AnimatedCanvasSprite satisfies it).

    Only what the manager calls: the canvas's load sets its own pixels and sprite up.
    """

    def on_load_file_event(
        self, event: HashableEvent | str, *, read_sprite: AnimatedSprite | None = None
    ) -> bool:
        """Load a sprite file (an event whose text is the file, or the file) into the canvas.

        ``read_sprite`` is what ``read_file_for_loading`` answered for the file: taken, not read
        again.
        True when it loaded; False when it failed, and the canvas has shown why.
        """
        ...

    def read_file_for_loading(self, event: HashableEvent | str) -> AnimatedSprite | None:
        """Read and check a sprite file or picture, touching nothing.

        The sprite it holds; None when it was refused, and the canvas has shown why.
        """
        ...

    def report_load_failure(self, *, file_name: str, error: Exception) -> None:
        """Show the player a file that could not be loaded (the caller has logged it)."""
        ...

    def report_refused_drop(self, *, file_name: str, reason: str) -> None:
        """Show the player why a dropped file was not taken."""
        ...

    def _update_border_thickness(self) -> None:
        """Fit the canvas's border to its new size."""
        ...

    def request_redraw(self) -> None:
        """Ask for the canvas to be repainted in this frame."""
        ...


class FileIOCanvas(DropCanvas, LoadingCanvas, Protocol):
    """The editor's canvas as FileIOManager uses it: a drop target and what loads the file."""


class FileIOEditorContext(ReplacesContentAfterAsking, Protocol):
    """What FileIOManager needs from the editor: its canvas and its film strips.

    The canvas may be absent while the editor is being built.
    """

    @property
    def canvas(self) -> FileIOCanvas | None:
        """The canvas, or None before it exists."""
        ...

    @property
    def film_strip_sprites(self) -> Mapping[str, DropTarget]:
        """The film strips, by animation name (each may take a dropped file)."""
        ...
