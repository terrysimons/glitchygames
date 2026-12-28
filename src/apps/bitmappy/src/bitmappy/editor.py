#!/usr/bin/env python3
"""Glitchy Games Bitmap Editor."""

from __future__ import annotations

import contextlib
import multiprocessing
import signal
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

import pygame

from glitchygames import clock
from glitchygames.checks import required
from glitchygames.color import (
    BLACK,
    RGBA_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.engine import ExitCode, GameEngine
from glitchygames.engine.game_engine import exit_on_signal
from glitchygames.events.mouse import MOUSE_BUTTON_LEFT
from glitchygames.input.state import current_input
from glitchygames.scenes import Scene
from glitchygames.sprite_calls import call_sprite_handler, sprite_method
from glitchygames.ui.checkerboard import show_transparency_as_magenta
from glitchygames.ui.dialogs import (
    ConfirmationChoice,
    ConfirmationDialogScene,
    LoadDialogScene,
    NewCanvasDialogScene,
    SaveDialogScene,
)
from glitchygames.user_files import installed_user_files

from .ai_manager import AIManager, shut_down_running_ai_workers
from .animated_canvas import AnimatedCanvasSprite  # ruff: ignore[typing-only-first-party-import] - re-exported for test imports
from .canvas_fit import pixel_size_that_fits, too_large_message
from .constants import (
    LOG,
    SPRITE_FILE_EXTENSIONS,
)
from .controllers.event_handler import ControllerEventHandler
from .controllers.manager import MultiControllerManager
from .editor_setup import AI_LABEL_HEIGHT, EditorSetup, editor_ai_panel_rect
from .file_io import FileIOManager
from .film_strip_coordinator import FilmStripCoordinator
from .frame_operations import FrameOperationManager
from .history.commands import SelectionRestoringCommand
from .history.editor_state_copy import EditorStateCopy
from .indicators.collision import VisualCollisionManager
from .masterhub import installed_masterhub
from .onion_skinning import get_onion_skinning_manager
from .panning import PAN_GESTURE_KEYS
from .scroll_arrow import ScrollArrowSprite
from .slider_manager import SliderManager
from .sprite_inspection import load_ai_training_data

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Generator, Mapping, Sequence

    from glitchygames import events
    from glitchygames.events.voice import VoiceEventManager
    from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
    from glitchygames.ui import (
        ColorWellSprite,
        MenuBar,
        MenuItem,
        MultiLineTextBox,
        SliderSprite,
        TabControlSprite,
        TextSprite,
    )

    from .controllers.selection import ControllerSelection
    from .film_strip import FilmStripWidget
    from .film_strip_sprite import FilmStripSprite
    from .history.operations import (
        CanvasOperationTracker,
        ControllerPositionOperationTracker,
        FilmStripOperationTracker,
    )
    from .history.undo_redo import DroppedStep, UndoRedoManager
    from .masterhub_push import MasterHubPush


class _WaitingReplacement:
    """A replacement of the sprite waiting for the player's answer about unsaved changes."""

    def __init__(
        self,
        *,
        what: str,
        proceed: Callable[[], object],
        declined: Callable[[], object] | None,
        replaces_ai_result: bool,
    ) -> None:
        """Hold the replacement: what it is, how to do it and what to do when it is kept off."""
        self.what = what
        self.proceed = proceed
        self.declined = declined
        self.replaces_ai_result = replaces_ai_result

    def give_up(self) -> None:
        """The sprite is kept: tell whoever asked."""
        if self.declined is not None:
            self.declined()


class BitmapEditorScene(Scene):  # ruff: ignore[too-many-public-methods]
    """Bitmap Editor Scene.

    The scene expects a 'size' option in the format "WIDTHxHEIGHT" (e.g., "800x600")
    when initialized. This corresponds to the -s command line parameter.
    """

    log = LOG

    # A load, new canvas, drop or AI sprite waiting for the player's answer about unsaved changes
    # (replace_content_after_asking); None when nothing waits
    _waiting_replacement: _WaitingReplacement | None = None
    # The one whose prompt is up: until the player answers, later answers wait their turn
    _replacement_being_asked: _WaitingReplacement | None = None
    # The one whose Save dialog is open: it proceeds once the save worked, else it is declined
    _replacement_awaiting_save: _WaitingReplacement | None = None
    # Above 0 only inside the guard's ``proceed`` (content_replacement_is_open)
    _content_replacement_depth: int = 0
    # The content fingerprint right after the last AI sprite loaded (None before one): an AI
    # answer replaces that sprite without asking while it is untouched
    _last_ai_result_fingerprint: str | None = None

    # Slider/color well attributes (created by SliderManager.setup_sliders_and_color_well)
    red_slider: SliderSprite
    green_slider: SliderSprite
    blue_slider: SliderSprite
    alpha_slider: SliderSprite
    color_well: ColorWellSprite
    tab_control: TabControlSprite
    slider_input_format: str

    # Attributes set by EditorSetup delegate during __init__
    menu_bar: MenuBar
    menu_icon: MenuItem
    animated_sprite: AnimatedSprite
    canvas: AnimatedCanvasSprite
    ai_label: TextSprite
    debug_text: MultiLineTextBox
    voice_manager: VoiceEventManager | None
    undo_redo_manager: UndoRedoManager
    canvas_operation_tracker: CanvasOperationTracker
    film_strip_operation_tracker: FilmStripOperationTracker
    controller_position_operation_tracker: ControllerPositionOperationTracker
    applying_undo_redo: bool
    # See selection_not_recorded
    selection_recording_paused: bool

    # The MasterHUB display mirror (browser only): wired lazily on the first frame, then fed the
    # canvas each frame. None/False off the browser (there is no sibling hub to push to).
    _masterhub_push: MasterHubPush | None = None
    _masterhub_configured: bool = False

    # Set your game name/version here.
    NAME = 'Bitmappy'
    VERSION = '1.0'
    # A turn of the wheel is no click: it ended a stroke and committed a name being typed
    # (bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md)
    WHEEL_NOTCHES_ARE_CLICKS: ClassVar[bool] = False

    def update_ai_sprite_position(self) -> None:
        """Update AI sprite positioning when canvas changes (a load or a new canvas)."""
        # The one placement rule (editor_setup.ai_panel_rect), as at setup
        panel = editor_ai_panel_rect(self)
        self.ai_label.rect.update(panel.x, panel.y - AI_LABEL_HEIGHT, panel.width, AI_LABEL_HEIGHT)
        self.debug_text.rect.update(panel)

    @property
    def slider_manager(self) -> SliderManager:
        """The color sliders' manager, for the editor's other parts (read-only)."""
        return self._slider_manager

    def clear_ai_sprite_box(self) -> None:
        """Clear the AI sprite text box."""
        self.debug_text.text = ''
        self.log.info('AI sprite box cleared via voice command')

    def __init__(
        self,
        options: dict[str, Any],
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
    ) -> None:
        """Initialize the Bitmap Editor Scene.

        Args:
            options: Dictionary of configuration options for the scene.
            groups: Optional pygame sprite groups for sprite management.

        """
        # Set default size if not provided
        if 'size' not in options:
            options['size'] = '32x32'  # Default canvas size

        super().__init__(options=options, groups=groups)  # type: ignore[arg-type]
        # Black between the panels (named: a scene that sets no background shows the test pattern)
        self.background_color = BLACK

        # Initialize film strip scrolling attributes
        self.film_strip_scroll_offset = 0
        self.max_visible_strips = 2

        # Legacy film_strip_widget reference for backward compatibility
        # Used by _refresh_all_film_strip_widgets and undo/redo methods
        self.film_strip_widget: FilmStripWidget | None = None

        # The pixel changes not yet submitted to the history, deduplicated by pixel:
        # (x, y) -> (x, y, old_color, new_color), as canvas_interfaces and the canvas's drag fill it
        self.current_pixel_changes_dict: dict[
            tuple[int, int],
            tuple[int, int, tuple[int, ...], tuple[int, ...]],
        ] = {}

        # Initialize scroll arrows
        self.scroll_up_arrow = None

        # Initialize mouse drag scrolling state
        self.film_strip_drag_start_y = None
        self.film_strip_drag_start_offset = None
        self.is_dragging_film_strips = False

        # Initialize film strip state (populated by FilmStripCoordinator.setup_film_strips)
        self.film_strips: dict[str, FilmStripWidget] = {}
        self.film_strip_sprites: dict[str, FilmStripSprite] = {}
        self.scroll_up_arrow: ScrollArrowSprite | None = None

        # Initialize selection state for multi-selection system
        self.selected_animation: str = ''
        self.selected_frame: int = 0

        # OLD SYSTEM REMOVED - Using new multi-controller system instead

        # Debug state tracking to prevent redundant logging
        self._last_debug_controller_animation = ''
        self._last_debug_controller_frame = -1
        self._last_debug_keyboard_animation = ''
        self._last_debug_keyboard_frame = -1

        # Initialize multi-controller system
        self.multi_controller_manager = MultiControllerManager()
        self.controller_selections: dict[int, ControllerSelection] = {}

        # Initialize mode switching system
        from bitmappy.controllers.modes import ModeSwitcher

        # Create setup delegate and initialize undo/redo system
        self._setup = EditorSetup(editor=self)
        self._setup.init_undo_redo_system()

        self.mode_switcher = ModeSwitcher()
        self.visual_collision_manager = VisualCollisionManager()

        # Selected frame visibility toggle for canvas comparison
        self.selected_frame_visible = True

        # Voice recognition is off (see EditorSetup.setup_voice_recognition, which sets it)
        self.voice_manager = None

        # The animation update's debug state (_update_animated_canvas): frames counted, when
        # it last logged, and the frame it last saw (None before the first update)
        self._debug_animation_counter = 0
        self._last_animation_log_time: float | None = None
        self._last_animation_frame: int | None = None

        # Initialize extracted subsystem managers
        self._file_io = FileIOManager(self)
        self._ai_integration = AIManager(self)
        self._slider_manager = SliderManager(self)
        self._frame_operations = FrameOperationManager(self)
        self.controller_handler = ControllerEventHandler(self)
        self.mode_switcher.set_handler(self.controller_handler)
        self.film_strip_coordinator = FilmStripCoordinator(self)

        # Set up all components via the setup delegate
        self._setup.setup_menu_bar()
        self._setup.setup_canvas(options)
        self._slider_manager.setup_sliders_and_color_well()
        self._setup.setup_debug_text_box()

        # Set up film strips after canvas is ready
        self.film_strip_coordinator.setup_film_strips()

        # Set up callback for when sprites are loaded (setup_canvas always made the canvas)
        self.canvas.on_sprite_loaded = self.film_strip_coordinator.on_sprite_loaded
        self.log.debug('Set up on_sprite_loaded callback for canvas')

        # The quit prompt (agrees_to_quit): what Save would write when the sprite was last saved,
        # loaded or made new (the canvas's content_fingerprint)
        self._saved_content_fingerprint = self.canvas.content_fingerprint()

        # Controller selection will be initialized when START button is pressed

        # Voice recognition is currently disabled.
        # See EditorSetup.setup_voice_recognition() for details about enabling it.

        self.all_sprites.clear(self.screen, self.background)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]

    @override
    def on_menu_item_event(self: Self, event: events.HashableEvent) -> None:
        """Handle the menu item event.

        Args:
            event (pygame.event.Event): The pygame event.

        """
        self.log.info('Scene got menu item event: %s', event)
        if not event.menu.name:
            # This is for the system menu.
            self.log.info('System Menu Clicked')
        elif event.menu.name == 'New':
            self.on_new_canvas_dialog_event(event=event)
        elif event.menu.name == 'Save':
            self.on_save_dialog_event(event=event)
        elif event.menu.name == 'Load':
            self.on_load_dialog_event(event=event)
        elif event.menu.name == 'Quit':
            self.log.info('User quit from menu item.')
            self.scene_manager.quit()
        else:
            self.log.info('Unhandled Menu Item: %s', event.menu.name)
        self.dirty = 1

    # NB: Keepings this around causes GG-7 not to manifest... curious.
    # This function is extraneous now that on_new_canvas_dialog_event exists.
    #
    # There is also some dialog drawing goofiness when keeping this which
    # goes away when we remove it.
    #
    # Keeping as a workaround for GG-7 for now.
    def _reset_canvas_for_new_file(self, width: int, height: int, pixel_size: int) -> None:
        """Reset canvas state for a new file with the given dimensions.

        Args:
            width: Canvas width in pixels.
            height: Canvas height in pixels.
            pixel_size: Display pixel size.

        """
        self.canvas.pixels_across = width
        self.canvas.pixels_tall = height
        self.canvas.pixel_width = pixel_size
        self.canvas.pixel_height = pixel_size

        self.canvas.pixels = [TRANSPARENCY_KEY_COLOR] * (width * height)

        # A pan gesture of the old canvas must not carry over to the new one
        self.canvas.end_panning()

    def _create_fresh_animated_sprite(self, width: int, height: int, pixel_size: int) -> None:
        """Create a fresh animated sprite and update the canvas.

        Args:
            width: Sprite width in pixels.
            height: Sprite height in pixels.
            pixel_size: Display pixel size.

        """
        from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

        fresh_sprite = AnimatedSprite()
        fresh_sprite.name = 'new_canvas'
        fresh_sprite.description = 'New canvas sprite'

        # Per-pixel alpha, so the frame's image keeps the key transparent (an opaque surface
        # would draw it as magenta, a visible color since sprite format version 2)
        fresh_frame = SpriteFrame(surface=pygame.Surface((width, height), pygame.SRCALPHA))
        fresh_frame.set_pixel_data([TRANSPARENCY_KEY_COLOR] * (width * height))

        fresh_sprite.animation_data['default'] = [fresh_frame]
        # Nobody chose it: until a rename, one frame of it is saved as a still picture
        fresh_sprite.unchosen_animation_name = 'default'
        fresh_sprite.frame_manager.current_animation = 'default'
        fresh_sprite.frame_manager.current_frame = 0

        self.canvas.animated_sprite = fresh_sprite
        # The new sprite's onion skinning, never the previous sprite's marks
        self.canvas.reset_onion_skinning()
        self.canvas.image = pygame.Surface((width * pixel_size, height * pixel_size))
        self.canvas.rect = self.canvas.image.get_rect(x=0, y=24)
        self.canvas._update_border_thickness()  # type: ignore[reportPrivateUsage]
        self.canvas.request_redraw()

    def _show_new_canvas_message(self: Self, message: str) -> None:
        """Tell the user why the New dialog's size was refused, in the debug text box.

        It is where a load reports too (``AnimatedCanvasSprite._show_load_message``).

        Args:
            message: The message to show.

        """
        self.debug_text.text = message

    def on_new_file_event(self: Self, dimensions: str) -> None:
        """Handle the new file event.

        Args:
            dimensions (str): The canvas dimensions in WxH format.

        """
        self.log.info('Creating new canvas with dimensions: %s', dimensions)

        try:
            width, height = self._parse_canvas_dimensions(dimensions)
        except ValueError:
            # A typo in the New dialog is the user's input, not a failure: a warning without a
            # traceback, and the user is told the format the dialog wants
            self.log.warning(
                "Invalid dimensions format '%s': expected WxH (e.g., '32x32')", dimensions
            )
            self._show_new_canvas_message(
                f"Can't make a canvas of '{dimensions}': type width x height, e.g. 32x32"
            )
        else:
            self.log.info('Parsed dimensions: %sx%s', width, height)

            new_pixel_size = pixel_size_that_fits(
                sprite_width=width,
                sprite_height=height,
                screen_width=self.screen_width,
                screen_height=self.screen_height,
            )
            self.log.info('Calculated new pixel size: %s', new_pixel_size)

            # A size too large for the canvas area leaves each pixel 0 screen pixels wide: a
            # canvas that can't be seen or drawn on, so it is refused and the canvas kept
            # (BUGS.md #176)
            if new_pixel_size < 1:
                self.log.warning(
                    "Invalid dimensions '%s': too large to fit the canvas area", dimensions
                )
                self._show_new_canvas_message(too_large_message(size=dimensions))
                self.dirty = 1
                return

            # Unsaved changes are asked about first: the canvas is replaced only once the player
            # says so (replace_content_after_asking)
            self.replace_content_after_asking(
                what=f'A new {width}x{height} canvas',
                proceed=lambda: self._replace_with_new_canvas(
                    width=width, height=height, pixel_size=new_pixel_size
                ),
            )

        self.dirty = 1

    def _replace_with_new_canvas(self, *, width: int, height: int, pixel_size: int) -> None:
        """Replace the sprite with a blank one of this size (the player has agreed to it).

        Args:
            width: Canvas width in pixels.
            height: Canvas height in pixels.
            pixel_size: Display pixel size.

        Raises:
            RuntimeError: Not inside the guard's ``proceed`` (``replace_content_after_asking``).

        """
        if not self.content_replacement_is_open:
            message = 'A new canvas replaces the sprite only through replace_content_after_asking'
            raise RuntimeError(message)
        # A stroke of the previous sprite is dropped before the new one is shown, as a load
        # drops it (AnimatedCanvasSprite._load_file_into_canvas)
        self.canvas.forget_stroke()
        self._reset_canvas_for_new_file(width, height, pixel_size)
        self._create_fresh_animated_sprite(width, height, pixel_size)
        self.film_strip_coordinator.clear_film_strips_for_new_canvas()
        self.clear_ai_sprite_box()

        self._ai_integration.pending_ai_requests.clear()
        self.log.info('Cleared AI request cache for new canvas')

        self.update_ai_sprite_position()
        self.canvas.update()
        self.canvas.dirty = 1
        # The previous sprite's undo steps must not apply to the new canvas (BUGS.md #150)
        self.start_new_undo_history()
        # A new, blank sprite: nothing to save yet
        self.remember_content_as_saved()
        self.log.info(
            'Canvas resized to %sx%s with pixel size %s',
            width,
            height,
            pixel_size,
        )
        self.dirty = 1

    @staticmethod
    def _parse_canvas_dimensions(dimensions: str) -> tuple[int, int]:
        """Parse canvas dimensions typed as WxH (e.g. '32x32').

        Args:
            dimensions: The dimensions text from the new canvas dialog.

        Returns:
            The canvas width and height in pixels.

        Raises:
            ValueError: If the text is not two whole numbers joined by 'x', or either is not
                positive (a zero width or height would divide by zero sizing the pixels).

        """
        width, height = map(int, dimensions.lower().split('x'))
        if width <= 0 or height <= 0:
            msg = f'Canvas dimensions must be positive, got {width}x{height}'
            raise ValueError(msg)
        return width, height

    def on_new_canvas_dialog_event(self: Self, event: events.HashableEvent) -> None:  # ruff: ignore[unused-method-argument]
        """Handle the new canvas dialog event."""
        # Create a fresh dialog scene each time
        new_canvas_dialog_scene = NewCanvasDialogScene(
            options=self.options, previous_scene=self, on_new_canvas=self.on_new_file_event
        )
        # Set the dialog's background to the screenshot
        new_canvas_dialog_scene.background = self.screenshot
        self.next_scene = new_canvas_dialog_scene
        self.dirty = 1

    def on_load_dialog_event(self: Self, event: events.HashableEvent) -> None:  # ruff: ignore[unused-method-argument]
        """Handle the load dialog event.

        Where the game's files are not the player's (a browser: glitchygames/user_files.py),
        the player picks one of their own files instead of typing a name.
        """
        user_files = installed_user_files()
        if user_files is not None:
            user_files.open_file(
                accepted_extensions=SPRITE_FILE_EXTENSIONS,
                on_opened=self.load_opened_file,
                on_failed=self.show_open_failure,
            )
            return
        # Create a fresh dialog scene each time
        load_dialog_scene = LoadDialogScene(
            options=self.options, previous_scene=self, on_load=self.load_named_file
        )
        # Set the dialog's background to the screenshot
        load_dialog_scene.background = self.screenshot
        self.next_scene = load_dialog_scene
        self.dirty = 1

    def load_named_file(self: Self, file_name: str) -> None:
        """Load the file named in the Load dialog into the canvas.

        Args:
            file_name: The file's path.

        """
        self._load_file_after_asking(file_name=file_name, what=f'Loading {file_name}')

    def _load_file_after_asking(self, *, file_name: str, what: str) -> None:
        """Read a file first, then ask about unsaved changes, then load what was read.

        A file the canvas refuses (unreadable, an unknown version, nothing to draw, too large, a
        picture that cannot be converted) shows only its error, never the replace prompt. A good
        one over unsaved work asks, and the load takes the sprite already read: no second parse.

        Args:
            file_name: The file's path.
            what: What would replace the sprite, as the prompt says it.

        """
        read_sprite = self.canvas.read_file_for_loading(file_name)
        if read_sprite is None:
            return
        self.replace_content_after_asking(
            what=what,
            proceed=lambda: self.canvas.on_load_file_event(file_name, read_sprite=read_sprite),
        )

    def save_to_named_file(self: Self, file_name: str) -> None:
        """Save the canvas to the file named in the Save dialog, which reports what it raises.

        Args:
            file_name: The file's path.

        """
        self.canvas.on_save_file_event(file_name)

    def show_save_error(self: Self, message: str) -> None:
        """Show why a save failed in the debug text box, where a load error shows too.

        Args:
            message: The message.

        """
        self.debug_text.text = message

    def load_opened_file(self: Self, path: Path) -> None:
        """Load a file the player opened through the installed user files into the canvas.

        Args:
            path: The file's copy in the game's file system.

        """
        self._load_file_after_asking(file_name=str(path), what=f'Opening {Path(path).name}')

    def show_open_failure(self: Self, file_name: str, error: Exception) -> None:
        """Tell the player the file they chose could not be opened; the drawing is kept.

        Through the canvas's ``report_load_failure``, the reporter a desktop load that cannot read
        its file uses too, so the player reads the same message in one place on both.

        Args:
            file_name: The chosen file's name.
            error: Why it could not be copied in (the installed user files logged it).

        """
        self.canvas.report_load_failure(file_name=file_name, error=error)

    def on_save_dialog_event(self: Self, event: events.HashableEvent) -> None:  # ruff: ignore[unused-method-argument]
        """Handle the save dialog event."""
        # Create a fresh dialog scene each time. The drawing counts as saved only once the dialog
        # says the whole save worked: written and, in a browser, handed to the player
        save_dialog_scene = SaveDialogScene(
            options=self.options,
            previous_scene=self,
            on_save=self.save_to_named_file,
            on_saved=self.remember_content_as_saved,
            on_error=self.show_save_error,
        )
        # Set the dialog's background to the screenshot
        save_dialog_scene.background = self.screenshot
        self.next_scene = save_dialog_scene
        self.dirty = 1

    def on_slider_event(self: Self, trigger: events.HashableEvent | SliderSprite) -> None:
        """Handle the slider event by delegating to SliderManager."""
        self._slider_manager.on_slider_event(trigger)

    @override
    def on_right_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle the right mouse button up event.

        Args:
            event (MouseButtonEvent): The pygame event.

        """
        # Check for shift-right-click (screen sampling)
        held_keys = current_input()
        is_shift_click = held_keys.key_pressed(pygame.K_LSHIFT) or held_keys.key_pressed(
            pygame.K_RSHIFT
        )

        # First, check if any sprites have handled the event
        collided_sprites = self.sprites_at_position(pos=event.pos)
        # A sprite under the pointer may lack the handler (one with only other mouse handlers),
        # so each is asked first; a film strip's returns True when it took the release
        for sprite in self.sprites_not_removed(collided_sprites):
            release_handler = sprite_method(sprite, 'on_right_mouse_button_up_event')
            if release_handler is not None and release_handler(event):
                return

        # If no sprite handled the event, proceed with scene-level handling
        # Check if the click is on the canvas to sample canvas pixel data
        if self._sample_canvas_pixel(event, is_shift_click=is_shift_click):
            return

        # Fallback to screen sampling (RGB only)
        try:
            screen = required(self.screen, what='the editor screen')
            # Surface.get_at always returns an RGBA Color; ignore the screen's alpha
            red, green, blue, _ = tuple(screen.get_at(event.pos))
            alpha = 255  # Screen has no alpha, default to opaque
            self.log.info(
                'Screen pixel sampled - Red: %s, Green: %s, Blue: %s, Alpha: %s (default)',
                red,
                green,
                blue,
                alpha,
            )

            # Update sliders with RGB values and default alpha
            self._slider_manager.apply_color(red=red, green=green, blue=blue, alpha=alpha)
        except IndexError:
            pass

    def _sample_canvas_pixel(
        self,
        event: events.HashableEvent,
        *,
        is_shift_click: bool,
    ) -> bool:
        """Sample a pixel from the canvas and update sliders.

        Args:
            event: The mouse event with position.
            is_shift_click: Whether shift was held during the click.

        Returns:
            True if a canvas pixel was sampled, False otherwise.

        """
        if not (
            self.canvas.rect is not None  # pyright: ignore[reportUnnecessaryComparison]
            and self.canvas.rect.collidepoint(event.pos)
        ):
            return False

        if is_shift_click:
            # Shift-right-click: sample screen directly (RGB only)
            self.log.info('Shift-right-click detected on canvas - sampling screen directly')
            self._slider_manager.sample_color_from_screen(event.pos)
            return True

        # Regular right-click: sample from canvas pixel data (RGBA)
        canvas_x = (event.pos[0] - self.canvas.rect.x) // self.canvas.pixel_width
        canvas_y = (event.pos[1] - self.canvas.rect.y) // self.canvas.pixel_height

        if not (
            0 <= canvas_x < self.canvas.pixels_across and 0 <= canvas_y < self.canvas.pixels_tall
        ):
            return False

        pixel_num = canvas_y * self.canvas.pixels_across + canvas_x
        if pixel_num >= len(self.canvas.pixels):
            return False

        color: tuple[int, ...] = self.canvas.pixels[pixel_num]  # type: ignore[assignment]

        # Handle both RGB and RGBA pixel formats
        if len(color) == RGBA_COMPONENT_COUNT:  # type: ignore[reportUnknownArgumentType]
            red, green, blue, alpha = (
                int(color[0]),  # pyright: ignore[reportUnknownArgumentType]
                int(color[1]),  # pyright: ignore[reportUnknownArgumentType]
                int(color[2]),  # pyright: ignore[reportUnknownArgumentType]
                int(color[3]),  # pyright: ignore[reportUnknownArgumentType]
            )
        else:
            red, green, blue = int(color[0]), int(color[1]), int(color[2])  # type: ignore[reportUnknownArgumentType]
            alpha = 255  # Default to opaque for RGB pixels

        self.log.info(
            'Canvas pixel sampled - Red: %s, Green: %s, Blue: %s, Alpha: %s',
            red,
            green,
            blue,
            alpha,
        )

        # Update all sliders with the sampled RGBA values
        self._slider_manager.apply_color(red=red, green=green, blue=blue, alpha=alpha)
        return True

    @override
    def on_left_mouse_button_down_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle the left mouse button down event.

        Args:
            event (MouseButtonEvent): The pygame event.

        """
        sprites = self.sprites_at_position(pos=event.pos)

        # Check for clicks on scroll arrows first (only if visible)
        if self._handle_scroll_arrow_click(sprites):
            return

        # A slider text box being edited elsewhere has already committed: the press took its focus
        # (Scene.on_mouse_button_down_event, which the mouse manager calls first)
        clicked_slider = self._slider_manager.detect_clicked_slider(event.pos)

        # If a slider text box was clicked, also trigger the slider's normal behavior
        if clicked_slider is not None:
            clicked_slider.on_left_mouse_button_down_event(event)

        # Handle other sprite clicks: their release follows them (pointer capture)
        self.hand_press_to_sprites(
            event=event,
            sprites=sprites,
            press_handler='on_left_mouse_button_down_event',
            release_handler='on_left_mouse_button_up_event',
        )

        # Check if click is in film strip area for drag scrolling (only if no sprite handled it)
        if self.film_strip_coordinator.is_mouse_in_film_strip_area(event.pos):
            self.is_dragging_film_strips = True
            self.film_strip_drag_start_y = event.pos[1]
            self.film_strip_drag_start_offset = self.film_strip_scroll_offset
            self.log.debug(
                'Started film strip drag at Y=%s, offset=%s',
                event.pos[1],
                self.film_strip_scroll_offset,
            )

    def _handle_scroll_arrow_click(self, sprites: list[Any]) -> bool:
        """Handle clicks on scroll arrow sprites.

        Args:
            sprites: List of sprites at the click position.

        Returns:
            True if a scroll arrow was clicked and handled.

        """
        for sprite in sprites:
            if isinstance(sprite, ScrollArrowSprite) and sprite.visible:
                LOG.debug(
                    f'Scroll arrow clicked: direction={sprite.direction}, visible={sprite.visible}',
                )
                if sprite.direction == 'up':
                    LOG.debug('Navigating to previous animation')
                    self.canvas.previous_animation()
                    self.film_strip_coordinator.scroll_to_current_animation()
                    self.film_strip_coordinator.update_film_strips_for_animated_sprite_update()
                    return True
        return False

    def on_tab_change_event(self, tab_format: str) -> None:
        """Handle tab control format change by delegating to SliderManager."""
        self._slider_manager.on_tab_change_event(tab_format)

    @override
    def on_left_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle the left mouse button up event.

        Args:
            event (MouseButtonEvent): The pygame event.

        """
        # Stop film strip drag scrolling if active
        if self.is_dragging_film_strips:
            self.is_dragging_film_strips = False
            self.film_strip_drag_start_y = None
            self.film_strip_drag_start_offset = None
            self.log.debug('Stopped film strip drag scrolling')

        # The sprites the press was handed to get its release, wherever it is let go of: the prompt
        # box's scrollbar stops dragging, a menu item lets go of the keyboard
        # (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
        sprites = self.hand_release_to_pressed_sprites(
            event=event, release_handler='on_left_mouse_button_up_event'
        )

        # A canvas drag released outside the canvas must still finish: flush the stroke, submit
        # it to undo and clear _drag_active (BUGS.md #120). The canvas ignores a release when no
        # drag is active.
        if self.canvas not in sprites:
            self.canvas.on_left_mouse_button_up_event(event)

    @override
    def on_left_mouse_drag_event(
        self: Self, event: events.MouseMotionEvent, trigger: object
    ) -> None:
        """Handle the left mouse drag event.

        Args:
            event (MouseMotionEvent): The pygame event.
            trigger (object): The trigger object.

        """
        # Handle film strip drag scrolling
        if self.is_dragging_film_strips:
            self.log.debug('Handling film strip drag at Y=%s', event.pos[1])
            self.film_strip_coordinator.handle_film_strip_drag_scroll(event.pos[1])
            return  # Don't process other drag events when dragging film strips

        # Optimized: If dragging on canvas, skip expensive sprite collision detection
        # The canvas already handles its own drag events efficiently
        if (
            self.canvas.rect is not None  # pyright: ignore[reportUnnecessaryComparison]
            and self.canvas.rect.collidepoint(event.pos)
        ):
            # Directly call canvas drag handler - skip sprite iteration
            self.canvas.on_left_mouse_drag_event(event, trigger)
            return

        # Only do expensive sprite iteration if not dragging on canvas
        self.canvas.on_left_mouse_drag_event(event, trigger)

        # Each sprite there is asked for the handler first, as the press, release and motion do
        for sprite in self.sprites_not_removed(self.sprites_at_position(pos=event.pos)):
            call_sprite_handler(sprite, 'on_left_mouse_drag_event', event, trigger)

    @override
    def on_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle any button's release: the left one's also ends the stroke and the slider drags.

        A release ends only what its own button started. Strokes and slider drags are the left
        button's, so the middle, right or a side button's release, inside either, ends neither
        (bugs/2026-12-16-another-mouse-button-ends-a-stroke-in-bitmappy.md: it made a stroke two
        undo steps and let go of the slider being dragged). The left release ends them wherever it
        lands, the AI box included.
        """
        if event.button == MOUSE_BUTTON_LEFT:
            # Submit collected pixel changes for undo/redo tracking (the canvas's release has
            # ended its stroke already, AnimatedCanvasSprite.end_stroke: this submits anything
            # else left pending)
            self._frame_operations.submit_pixel_changes_if_ready()

            # Release every slider at the left release, wherever it is, so none sticks
            for slider in (
                self.red_slider,
                self.green_slider,
                self.blue_slider,
                self.alpha_slider,
            ):
                if slider.dragging:
                    slider.dragging = False
                    slider.on_left_mouse_button_up_event(event)

        # The AI box takes a release over it, and nothing under it does. After the left button's
        # ending above: a slider let go over the box went on dragging
        if (
            self.debug_text.rect is not None  # pyright: ignore[reportUnnecessaryComparison]
            and self.debug_text.rect.collidepoint(event.pos)
        ):
            self.debug_text.on_mouse_up_event(event)
            return

        # Pass to other visible sprites there, each asked for the handler first
        for sprite in self.sprites_not_removed(self.all_sprites):
            if sprite.visible and sprite.rect.collidepoint(event.pos):
                call_sprite_handler(sprite, 'on_mouse_button_up_event', event)

    @override
    def on_mouse_wheel_event(self: Self, event: events.MouseWheelEvent) -> None:
        """Ignore a turn of the wheel: the film strips scroll with their arrows and a drag.

        The press and release pygame sends with it never come (WHEEL_NOTCHES_ARE_CLICKS).
        """

    @override
    def on_mouse_drag_event(self: Self, event: events.MouseMotionEvent, trigger: object) -> None:
        """Handle mouse drag events.

        Args:
            event (MouseMotionEvent): The event to handle
            trigger (object): The trigger object

        """
        for sprite in self.sprites_not_removed(self.all_sprites):
            if sprite.visible:
                call_sprite_handler(sprite, 'on_mouse_drag_event', event, trigger)

    @override
    def on_mouse_motion_event(self: Self, event: events.MouseMotionEvent) -> None:
        """Handle mouse motion events.

        Args:
            event (MouseMotionEvent): The event to handle

        """
        # Handle slider hover effects
        self._slider_manager.update_slider_hover_effects(event.pos)

        for sprite in self.sprites_not_removed(self.all_sprites):
            if sprite.visible:
                call_sprite_handler(sprite, 'on_mouse_motion_event', event)

    # ──────────────────────────────────────────────────────────────────────
    # AI integration delegation (methods extracted to ai_integration.py)
    # ──────────────────────────────────────────────────────────────────────

    def on_text_submit_event(self, text: str) -> None:
        """Handle text submission by delegating to AIManager."""
        self._ai_integration.on_text_submit_event(text)

    @override
    def setup(self) -> None:
        """Set up the bitmap editor scene."""
        super().setup()
        self._ai_integration.setup()
        # --file: open the file as Load does (the same call, so a bad path is reported in the
        # editor rather than stopping it)
        file_to_open = self.options.get('file')
        if file_to_open:
            # Nothing is open yet, so nothing to lose: the one load outside the guard's prompt
            with self.replacing_content():
                self.canvas.on_load_file_event(file_to_open)

    def _update_animated_canvas(self) -> None:
        """Update the animated canvas with delta time, film strips, and frame transitions."""
        # Debug animation state
        self._debug_animation_counter += 1

        # Log animation state approximately once per second, regardless of fps
        if self._last_animation_log_time is None:
            self._last_animation_log_time = clock.frame_clock_seconds()
        current_time = clock.frame_clock_seconds()
        if current_time - self._last_animation_log_time >= 1.0:
            self._last_animation_log_time = current_time

        # Pass delta time to the canvas for animation updates
        self.canvas.update_animation(self.dt)

        self.film_strip_coordinator.update_film_strip_animation_timing()

        # Render visual indicators for multi-controller system
        self.controller_handler.render_visual_indicators()

        # Check for frame transitions
        frame_index = self.canvas.animated_sprite.current_frame

        if self._last_animation_frame != frame_index:
            self._last_animation_frame = frame_index

            # Don't update the canvas frame - it should stay on the frame being edited
            # Only the live preview should animate

            # Note: Live preview functionality is now integrated into the film strip

    def set_masterhub_push(self, push: MasterHubPush) -> None:
        """Attach the display mirror's push (idempotent; the browser bridge calls this)."""
        if self._masterhub_push is None:
            self._masterhub_push = push

    def _mirror_canvas_to_masterhub(self) -> None:
        """In the browser, post the canvas to a MasterHUB web hub when it changes (else a no-op).

        Wires the browser bridge once (lazily, on the first frame), then feeds it the canvas each
        frame. Off the browser the bridge is absent, so nothing is wired and nothing is pushed.
        """
        if not self._masterhub_configured:
            self._masterhub_configured = True
            self._install_masterhub_mirror()
        if self._masterhub_push is not None:
            self._masterhub_push.push_if_changed()

    def _install_masterhub_mirror(self) -> None:
        """Wire the installed MasterHUB bridge to this scene; a no-op where none is installed.

        The browser page registers the bridge installer (browser/boot.py, via bitmappy.masterhub);
        off the browser nothing is registered, so this does nothing. Only "nothing registered" is
        the silent case -- an error raised by the installer itself propagates, never swallowed.
        """
        installer = installed_masterhub()
        if installer is not None:
            installer(self)

    @override
    def update(self) -> None:
        """Update scene state."""
        # Advance film strip animations BEFORE Scene.update() so that
        # mark_dirty() sets dirty=1 before the dirty-sprite loop runs.
        # A frame a drag painted is rebuilt once, before anything draws it this frame
        self.canvas.rebuild_frame_painted_by_drag()
        self._update_animated_canvas()
        self._mirror_canvas_to_masterhub()  # browser only: push the canvas to the hub

        super().update()  # Call the base Scene.update() method

        # Update continuous slider adjustments
        self.controller_handler.update_continuous_adjustments()

        # Update continuous canvas movements
        self.controller_handler.update_continuous_movements()

        # A Save dialog opened by the replace prompt has closed: a save that worked has already
        # replaced the sprite; any other end keeps it
        self._decline_a_replacement_whose_save_did_not_work()
        # A replacement that waited for the editor to be free (a Load dialog closing) asks now
        self._show_the_waiting_replacement_prompt()

        # Check for AI responses
        self._ai_integration.check_responses()
        self._show_the_waiting_replacement_prompt()

        # A canvas change asked for after the canvas updated (the steps above) is repainted
        # now, before the frame is drawn, so it shows in its own frame
        self.canvas.repaint_if_requested()

    def _cleanup_voice_recognition(self) -> None:
        """Clean up voice recognition resources.

        **STATUS: Part of disabled voice recognition feature**

        This method is called during scene teardown to properly release microphone
        resources and stop any background threads used by voice recognition.

        **Important:** Always call this even if voice recognition was never enabled,
        as it safely handles the case where voice_manager is None.

        This method:
        - Stops the voice recognition listening thread (if active)
        - Releases microphone resources
        - Clears the voice_manager reference
        - Logs success or error status

        See EditorSetup.setup_voice_recognition() documentation for more information about
        the voice recognition feature status.
        """
        if self.voice_manager is not None:
            try:
                self.log.info('Stopping voice recognition...')
                self.voice_manager.stop_listening()
                self.voice_manager = None
                self.log.info('Voice recognition stopped successfully')
            except OSError, AttributeError, RuntimeError:
                self.log.exception('Error stopping voice recognition')

    @override
    def on_takeover_begins(self) -> None:
        """A dialog or the pause screen opens over the editor: show the mouse cursor again.

        The canvas hides it while the mouse is over it, and its motion events stop reaching it
        now (bugs/2026-12-13-input-box-leaves-key-repeat-on.md).
        """
        self.canvas.end_hover()

    @override
    def cleanup(self) -> None:
        """Clean up resources."""
        self.log.info('Starting cleanup...')
        self.canvas.end_hover()
        # Left with a stroke held: the transition drops its release, so it ends here
        self.canvas.end_stroke()
        # A focused debug text box holds SDL's key repeat and text input
        self.debug_text.deactivate()

        self._ai_integration.cleanup()

        # Clean up voice recognition
        self._cleanup_voice_recognition()

        super().cleanup()

    @override
    def on_key_up_event(self, event: events.KeyEvent) -> None:
        """Handle key release events.

        Releasing any key of Ctrl+Shift+Arrow (in any order) ends the pan gesture in
        progress and records it as one undoable step.
        """
        if event.key in PAN_GESTURE_KEYS and self.canvas.pan_session is not None:
            self.log.debug('Pan key released - finishing the pan')
            self._frame_operations.finish_canvas_panning()

        if event.key == pygame.K_m:
            self.show_transparency_as_magenta(magenta=False)

        # Call parent class handler
        super().on_key_up_event(event)

    @override
    def on_window_focus_lost_event(self, event: events.WindowEvent) -> None:
        """End the stroke, and show transparency as the checkerboard again.

        The stroke in progress ends here, as its own undo step, whether or not its button's
        release comes, and M's magenta view goes back. (SDL 2.32, pygame-ce 2.5.8, sends every
        held key's release before the focus-lost event, so M's release has usually come already;
        this covers an event stream without it.)
        """
        self.canvas.end_stroke()
        self.show_transparency_as_magenta(magenta=False)
        super().on_window_focus_lost_event(event)

    def _handle_film_strip_text_input(self, event: events.KeyEvent) -> bool | None:
        """Handle text input for film strips in text editing mode.

        Args:
            event: The key down event.

        Returns:
            True if escape was pressed (consume event), None if handled but not escape,
            or False if no film strip was in editing mode.

        """
        for film_strip in self.film_strips.values():
            if film_strip.editing_animation and film_strip.handle_keyboard_input(event):
                # If escape was pressed, consume the event to prevent game quit
                if event.key == pygame.K_ESCAPE:
                    return True
                return None
        return False

    def _handle_ctrl_key_shortcuts(self, event: events.KeyEvent, mod: int) -> bool:  # ruff: ignore[too-many-return-statements]
        """Handle Ctrl-based keyboard shortcuts (undo, redo, copy, paste, panning).

        Args:
            event: The key down event.
            mod: The modifier key bitmask.

        Returns:
            True if the event was handled, False otherwise.

        """
        if not (mod & pygame.KMOD_CTRL):
            return False

        if event.key == pygame.K_z:
            if mod & pygame.KMOD_SHIFT:
                self.log.debug('Ctrl+Shift+Z pressed - redo')
                self.handle_redo()
            else:
                self.log.debug('Ctrl+Z pressed - undo')
                self.handle_undo()
            return True

        if event.key == pygame.K_y:
            self.log.debug('Ctrl+Y pressed - redo')
            self.handle_redo()
            return True

        if event.key == pygame.K_c:
            self.log.debug('Ctrl+C pressed - copying frame')
            self._frame_operations.handle_copy_frame()
            return True

        if event.key == pygame.K_v:
            self.log.debug('Ctrl+V pressed - pasting frame')
            self._frame_operations.handle_paste_frame()
            return True

        # Handle panning with Ctrl+Shift+Arrow keys
        if mod & pygame.KMOD_SHIFT:
            panning_map = {
                pygame.K_LEFT: (-1, 0, 'LEFT'),
                pygame.K_RIGHT: (1, 0, 'RIGHT'),
                pygame.K_UP: (0, -1, 'UP'),
                pygame.K_DOWN: (0, 1, 'DOWN'),
            }
            if event.key in panning_map:
                delta_x, delta_y, direction = panning_map[event.key]
                self.log.debug(
                    'Ctrl+Shift+%s arrow pressed - panning %s',
                    direction,
                    direction.lower(),
                )
                self._frame_operations.handle_canvas_panning(delta_x=delta_x, delta_y=delta_y)
                return True

        return False

    def _handle_arrow_key_navigation(self, event: events.KeyEvent) -> bool:
        """Handle UP/DOWN arrow keys for animation navigation.

        Args:
            event: The key down event.

        Returns:
            True if the event was handled, False otherwise.

        """
        if event.key == pygame.K_UP:
            self.log.debug('UP arrow pressed - navigating to previous animation')
            self.canvas.previous_animation()
            self.film_strip_coordinator.scroll_to_current_animation()
            return True

        if event.key == pygame.K_DOWN:
            self.log.debug('DOWN arrow pressed - navigating to next animation')
            self.canvas.next_animation()
            self.film_strip_coordinator.scroll_to_current_animation()
            return True

        return False

    def _route_to_canvas_or_parent(self, event: events.KeyEvent) -> None:
        """Route a keyboard event to the canvas, unless a film strip is renaming an animation.

        Args:
            event: The key down event.

        """
        # Check if any film strip is in text editing mode before routing to canvas
        for film_strip in self.film_strips.values():
            if film_strip.editing_animation:
                return

        self.log.debug('Routing keyboard event to canvas')
        self.canvas.handle_keyboard_event(event.key)

    @override
    def on_key_down_event(self, event: events.KeyEvent) -> None:
        """Handle keyboard events for frame navigation and text input."""
        self.log.debug('Key down event received: key=%s', event.key)

        # Check if debug text box is active and handle text input
        if self.debug_text.is_active:
            self.debug_text.on_key_down_event(event)
            return

        # Check if any slider text box is active and handle text input
        slider_result = self._slider_manager.handle_slider_text_input(event)
        if slider_result is not False:
            return

        # Check if any film strip is in text editing mode and handle text input
        film_strip_result = self._handle_film_strip_text_input(event)
        if film_strip_result is not False:
            return

        # Handle onion skinning toggle, ctrl shortcuts, slider navigation,
        # arrow keys, or route to canvas
        self._handle_key_down_actions(event)

    def _handle_key_down_actions(self, event: events.KeyEvent) -> None:
        """Handle remaining key-down actions after text input checks.

        Args:
            event: The key down event.

        """
        # Handle onion skinning keyboard shortcuts
        if event.key == pygame.K_o:
            self._toggle_onion_skinning_from_keyboard()
            return

        # Handle undo/redo and Ctrl-based keyboard shortcuts
        mod = event.mod
        if self._handle_ctrl_key_shortcuts(event, mod):
            return

        if self._handle_eraser_and_backdrop_keys(event):
            return

        # Handle slider mode navigation with arrow keys
        if self._slider_manager.is_any_controller_in_slider_mode():
            if event.key == pygame.K_UP:
                self.log.debug('UP arrow pressed - navigating to previous slider mode')
                self.controller_handler.handle_slider_mode_navigation('up')
            elif event.key == pygame.K_DOWN:
                self.log.debug('DOWN arrow pressed - navigating to next slider mode')
                self.controller_handler.handle_slider_mode_navigation('down')
            return

        # Handle animation navigation and film strip scrolling (UP/DOWN arrows)
        if self._handle_arrow_key_navigation(event):
            return

        # Route to canvas or parent (only if not in slider mode)
        if not self._slider_manager.is_any_controller_in_slider_mode():
            self._route_to_canvas_or_parent(event)

    def _toggle_onion_skinning_from_keyboard(self) -> None:
        """Turn onion skinning on or off (the O key) and redraw the canvas and the film strips.

        Turning it on with no frame of the current animation marked marks three frames around
        the current one. The film strips draw again too: their thumbnails show the onion
        indicator on marked frames only while onion skinning is on.
        """
        self.log.debug('O key pressed - toggling global onion skinning')
        from .onion_skinning import get_onion_skinning_manager

        onion_manager = get_onion_skinning_manager()
        canvas = self.canvas
        new_state = onion_manager.toggle_global_onion_skinning_at_frame(
            animation=canvas.current_animation,
            current_frame=canvas.current_frame,
            frame_count=len(canvas.animated_sprite.animations.get(canvas.current_animation, [])),
        )
        self.log.debug('Onion skinning %s', 'enabled' if new_state else 'disabled')
        # Repainted once this frame, before the canvas is drawn, to show or hide the layers
        canvas.request_redraw()
        self._redraw_film_strips()

    def _handle_eraser_and_backdrop_keys(self, event: events.KeyEvent) -> bool:
        """Toggle the eraser (E), or show transparency as magenta while M is held.

        Args:
            event: The key down event.

        Returns:
            bool: True when the key was one of them.

        """
        if event.key == pygame.K_e:
            self.log.debug('E key pressed - toggling the eraser')
            self.toggle_eraser()
            return True
        if event.key == pygame.K_m:
            # Held: transparency shows as magenta until M's key-up (a repeat changes nothing)
            self.show_transparency_as_magenta(magenta=True)
            return True
        return False

    def remember_content_as_saved(self) -> None:
        """Note the sprite as it is now as saved: quitting with it unchanged asks nothing.

        The Save dialog calls it (its ``on_saved``) once the whole save worked: the file written
        and, in a browser, handed to the player; the canvas calls it after a load, and a new
        canvas calls it too. A failed save or a refused hand-over never does, so its changes stay
        unsaved (bugs/2026-12-13-browser-failed-file-open-is-silent.md, review N-1).
        """
        self._saved_content_fingerprint = self.canvas.content_fingerprint()

    def remember_content_as_ai_result(self) -> None:
        """Note the sprite as it is now as the AI's latest result, for the next answer.

        The AI manager calls it once an answer has loaded and been described. While the canvas
        still has exactly this content (``content_fingerprint``, the one path), a refinement
        replaces it without asking: nothing of the player's is in it.
        """
        self._last_ai_result_fingerprint = self.canvas.content_fingerprint()

    def has_unsaved_changes(self) -> bool:
        """Say whether Save would write something other than what was last saved or loaded.

        Undoing back to the saved picture counts as no change.

        Returns:
            bool: True when quitting now would lose work.

        """
        return self.canvas.content_fingerprint() != self._saved_content_fingerprint

    @override
    def agrees_to_quit(self, event: events.HashableEvent) -> bool:
        """Quit at once with nothing to lose; with unsaved changes, ask instead.

        Every quit comes here (``SceneManager.on_quit_event``): Esc's or Q's release, the
        window's close button, Cmd+Q, a controller's Back. With unsaved changes the editor shows
        the quit prompt and says no. While a dialog is over the editor (the prompt itself, or a
        Save dialog), the dialog passes the request here: the answer is no and the dialog stays.

        Returns:
            bool: True to end the run now.

        """
        if not self.has_unsaved_changes():
            return True
        if self.scene_manager.active_scene is self and self.next_scene is None:
            self.log.info('Unsaved changes: asking before quitting (%s)', event)
            self.next_scene = self._quit_prompt()
        return False

    def _quit_prompt(self) -> ConfirmationDialogScene:
        """Build the quit prompt: Save... (focused), Quit without saving, Cancel (Esc, B).

        Returns:
            ConfirmationDialogScene: The prompt, shown over the editor.

        """
        prompt = ConfirmationDialogScene(
            previous_scene=self,
            title='Quit Bitmappy?',
            message='This sprite has changes that are not saved.',
            choices=[
                ConfirmationChoice(label='Save...', on_choose=self._save_then_quit_dialog),
                ConfirmationChoice(
                    label='Quit without saving', on_choose=self._quit_without_saving
                ),
                ConfirmationChoice(label='Cancel', on_choose=lambda: None),
            ],
            default_choice=0,
            cancel_choice=2,
            options=self.options,
        )
        prompt.background = self.screenshot
        return prompt

    def _save_then_quit_dialog(self) -> SaveDialogScene:
        """Return the Save dialog for the prompt's Save...: once the save worked, quit.

        A cancelled or failed save goes back to the editor, the changes kept.

        Returns:
            SaveDialogScene: The dialog.

        """
        save_dialog_scene = SaveDialogScene(
            options=self.options,
            previous_scene=self,
            on_save=self.save_to_named_file,
            on_saved=self._remember_saved_then_quit,
            on_error=self.show_save_error,
        )
        save_dialog_scene.background = self.screenshot
        return save_dialog_scene

    def _remember_saved_then_quit(self) -> None:
        """The prompt's save worked: note the drawing as saved, then quit."""
        self.remember_content_as_saved()
        self.scene_manager.quit()

    def _quit_without_saving(self) -> None:
        """The prompt's Quit without saving: give the changes up, then post QUIT again.

        With the changes given up there is nothing left to ask about, so the QUIT goes through.
        """
        self.log.info('Quitting without saving')
        self.remember_content_as_saved()
        self.scene_manager.quit()

    @property
    def content_replacement_is_open(self) -> bool:
        """Whether code may replace the sprite now: only inside the guard's ``proceed``.

        The canvas's load and the new-canvas step check it and refuse with a ``RuntimeError``
        otherwise, so a path that goes around ``replace_content_after_asking`` (an alias, a
        ``getattr``, a direct call of a private step) fails when it runs, not only in the
        source scan of ``test_bitmappy_replace_prompt.py``.
        """
        return self._content_replacement_depth > 0

    @contextlib.contextmanager
    def replacing_content(self) -> Generator[None]:
        """Open the replacement of the sprite for the length of a ``with`` block.

        The guard wraps every ``proceed`` in it, and so does start-up's ``--file`` (nothing is
        open yet, so nothing to lose). Blocks nest.

        Yields:
            None: Inside the block, the canvas's load and the new-canvas step are allowed.

        """
        self._content_replacement_depth += 1
        try:
            yield
        finally:
            self._content_replacement_depth -= 1

    def _nothing_to_lose(self, *, replaces_ai_result: bool) -> bool:
        """Whether replacing the sprite now loses nothing of the player's.

        Nothing unsaved, or (for the AI's next answer) a canvas that is exactly the AI's last
        result: that includes one an undo took back to exactly that result.

        Returns:
            bool: True when no prompt is needed.

        """
        if (
            replaces_ai_result
            and self._last_ai_result_fingerprint is not None
            and self.canvas.content_fingerprint() == self._last_ai_result_fingerprint
        ):
            return True
        return not self.has_unsaved_changes()

    def replace_content_after_asking(
        self,
        *,
        what: str,
        proceed: Callable[[], object],
        declined: Callable[[], object] | None = None,
        replaces_ai_result: bool = False,
    ) -> None:
        """Run ``proceed``, which replaces the sprite, once unsaved changes are dealt with.

        The one guard on every path that replaces the canvas's content: Load, the browser's file
        picker, New, a file dropped on the canvas and an AI sprite. With nothing unsaved,
        ``proceed`` runs at once. With unsaved changes the editor shows the replace prompt (the
        quit prompt's kind: Save... focused, Discard changes, Cancel), and ``proceed`` waits:

        - Save...: the Save dialog; ``proceed`` runs once the save worked. A cancelled or failed
          save goes back to the editor, nothing replaced, and ``declined`` runs.
        - Discard changes: ``proceed`` runs, the changes given up.
        - Cancel (Esc, B): nothing runs, and everything stays as it was; ``declined`` runs.

        Every end of a request that is not ``proceed`` runs ``declined``, so whoever asked is
        never left holding it. ``proceed`` runs inside ``replacing_content``, the only time the
        canvas's load and the new-canvas step are open.

        The prompt shows once the editor is the active scene with nothing else queued (a Load
        dialog closes first: its dismissal would clear a prompt queued by its own callback);
        what is unsaved is checked again then. A newer request replaces a waiting one: the
        player is told in the text box, and the older one counts as declined. A window close
        while the prompt is up is the quit prompt's convention: the editor says no, and the
        prompt stays until it is answered.

        Args:
            what: What would replace the sprite, as the prompt says it ("Loading face.toml").
            proceed: Replaces the sprite.
            declined: Runs when the sprite is kept (Cancel, a cancelled or failed save, or
                replaced by a newer request).
            replaces_ai_result: True for the AI's next answer: while the canvas still equals the
                AI's last result (``remember_content_as_ai_result``), asking is skipped, as
                nothing of the player's is in it. Any edit makes it ask.

        """

        def proceed_inside_the_guard() -> None:
            with self.replacing_content():
                proceed()

        if self._nothing_to_lose(replaces_ai_result=replaces_ai_result):
            proceed_inside_the_guard()
            return
        if self._waiting_replacement is not None:
            older = self._waiting_replacement
            self.debug_text.text = f'{older.what} was dropped: a newer request replaced it.'
            older.give_up()
        self._waiting_replacement = _WaitingReplacement(
            what=what,
            proceed=proceed_inside_the_guard,
            declined=declined,
            replaces_ai_result=replaces_ai_result,
        )
        self._show_the_waiting_replacement_prompt()

    @property
    def replacement_is_waiting(self) -> bool:
        """Whether a replacement of the sprite waits for the player's answer to unsaved changes."""
        return (
            self._waiting_replacement is not None
            or self._replacement_being_asked is not None
            or self._replacement_awaiting_save is not None
        )

    def _show_the_waiting_replacement_prompt(self) -> None:
        """Show the replace prompt for the waiting request, when the editor is free to show it."""
        waiting = self._waiting_replacement
        if waiting is None:
            return
        if self.scene_manager.active_scene is not self or self.next_scene is not None:
            return
        self._waiting_replacement = None
        # Changes may have been saved, or undone, while it waited: nothing to lose now
        if self._nothing_to_lose(replaces_ai_result=waiting.replaces_ai_result):
            waiting.proceed()
            return
        self._replacement_being_asked = waiting
        self.log.info('Unsaved changes: asking before %s', waiting.what)
        prompt = ConfirmationDialogScene(
            previous_scene=self,
            title='Replace this sprite?',
            message=f'{waiting.what} replaces it, and it has changes that are not saved.',
            choices=[
                ConfirmationChoice(
                    label='Save...', on_choose=lambda: self._save_then_replace_dialog(waiting)
                ),
                ConfirmationChoice(
                    label='Discard changes', on_choose=lambda: self._discard_then_replace(waiting)
                ),
                ConfirmationChoice(
                    label='Cancel', on_choose=lambda: self._keep_the_sprite(waiting)
                ),
            ],
            default_choice=0,
            cancel_choice=2,
            options=self.options,
        )
        prompt.background = self.screenshot
        self.next_scene = prompt
        self.dirty = 1

    def _save_then_replace_dialog(self, waiting: _WaitingReplacement) -> SaveDialogScene:
        """Return the Save dialog for the prompt's Save...: once the save worked, replace.

        A cancelled or failed save goes back to the editor, the sprite kept: the editor's next
        update sees the request still awaiting its save and declines it
        (``_decline_a_replacement_whose_save_did_not_work``).

        Returns:
            SaveDialogScene: The dialog.

        """
        self._replacement_being_asked = None
        self._replacement_awaiting_save = waiting

        def remember_saved_then_replace() -> None:
            self._replacement_awaiting_save = None
            self.remember_content_as_saved()
            waiting.proceed()

        save_dialog_scene = SaveDialogScene(
            options=self.options,
            previous_scene=self,
            on_save=self.save_to_named_file,
            on_saved=remember_saved_then_replace,
            on_error=self.show_save_error,
        )
        save_dialog_scene.background = self.screenshot
        return save_dialog_scene

    def _decline_a_replacement_whose_save_did_not_work(self) -> None:
        """The Save dialog closed without a save that worked: the sprite is kept, say so."""
        waiting = self._replacement_awaiting_save
        if waiting is None:
            return
        self._replacement_awaiting_save = None
        self.log.info('The save did not work: %s was not done', waiting.what)
        waiting.give_up()

    def _discard_then_replace(self, waiting: _WaitingReplacement) -> None:
        """The prompt's Discard changes: replace the sprite."""
        self._replacement_being_asked = None
        self.log.info('Discarding unsaved changes: %s', waiting.what)
        waiting.proceed()

    def _keep_the_sprite(self, waiting: _WaitingReplacement) -> None:
        """The prompt's Cancel: nothing is replaced, and whoever asked is told."""
        self._replacement_being_asked = None
        waiting.give_up()

    def start_new_undo_history(self) -> None:
        """Forget the undo/redo history and any paint not yet recorded in it.

        Called when the canvas gets another sprite (a load, a new canvas): the history's steps,
        and paint collected but not yet submitted, belong to the sprite that was there, and
        applying them to the new one would write the old sprite's pixels and animations into it
        (BUGS.md #150).
        """
        self.undo_redo_manager.clear_history()
        self.current_pixel_changes_dict.clear()
        self.log.debug('Started a new undo history')

    def _finish_pan_gesture_in_progress(self) -> None:
        """Record a pan gesture still in progress (an arrow still held) before undo or redo.

        Undo or redo applied inside the gesture left the redo stack in place until the keys
        were released (BUGS.md #152). Finishing first makes the pan an undoable step of its
        own, which clears the redo stack as any new edit does; holding the arrow afterwards
        starts a new gesture.
        """
        if self.canvas.pan_session is not None:
            self._frame_operations.finish_canvas_panning()

    @contextlib.contextmanager
    def selection_not_recorded(self) -> Generator[None]:
        """Pause recording frame selections as undo steps for the length of a ``with`` block.

        An action that selects a frame as part of itself (adding or deleting an animation, adding
        a frame, the first selection at start-up) is one undo step, not that step plus a
        selection: one Ctrl+Z takes the editor back to where it was before the action
        (bugs/2026-11-26-adding-an-animation-took-two-undos.md). The canvas reads
        ``selection_recording_paused`` before recording a selection. Blocks nest.

        Yields:
            None: Inside the block, selections are not recorded.

        """
        paused_before = self.selection_recording_paused
        steps_before = len(self.undo_redo_manager.undo_stack)
        selection_before = self._selection()
        self.selection_recording_paused = True
        try:
            yield
        finally:
            self.selection_recording_paused = paused_before
        # The outermost block is the action: its step remembers the selections around it
        if not paused_before and not self.applying_undo_redo:
            self._remember_the_selections_around_the_action(
                steps_before=steps_before, selection_before=selection_before
            )

    def frames_by_animation(self) -> Mapping[str, Sequence[SpriteFrame]]:
        """The edited sprite's frames by animation, as they are now (the live lists).

        What follows a frame wherever it moves reads this: a frame's own undo history and each
        controller's selection.

        Returns:
            Mapping[str, Sequence[SpriteFrame]]: Each animation's frames, in order.

        """
        return self.canvas.animated_sprite.animation_data

    def _selection(self) -> tuple[str, int]:
        """The editor's selected (animation, frame).

        Returns:
            tuple[str, int]: The selected animation and frame.

        """
        return (self.selected_animation, self.selected_frame)

    def _remember_the_selections_around_the_action(
        self, *, steps_before: int, selection_before: tuple[str, int]
    ) -> None:
        """Wrap the step an action pushed so undo and redo also restore the selection.

        Only when the action pushed exactly one step to the global stack.
        """
        undo_stack = self.undo_redo_manager.undo_stack
        selection_after = self._selection()
        if len(undo_stack) != steps_before + 1:
            return
        undo_stack[-1] = SelectionRestoringCommand(
            action=undo_stack[-1],
            editor=self,
            selection_before=selection_before,
            selection_after=selection_after,
        )

    def handle_undo(self) -> None:
        """Handle undo: the latest step, whichever frame or editor stack holds it.

        One timeline (bugs/2026-11-29-undo-jumped-back-past-later-steps-on-another-frame.md):
        a frame's own steps (its paints, pans and pastes) and the editor's (film strip actions,
        selections) are undone in the order they were done, never the canvas frame's own first.
        """
        self._finish_pan_gesture_in_progress()
        # A stroke still held ends first too, as its own step: ended inside the undo, its paint
        # was never recorded or went onto the frame left in its place
        # (bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md).
        self.canvas.end_stroke()

        frames_before = self._frames_of_the_canvas_animation()
        if self.undo_redo_manager.undo_latest_step():
            self.log.info('Undo successful')
            self._after_a_history_step(frames_before=frames_before)
        elif self.undo_redo_manager.dropped_step is not None:
            self._tell_a_step_was_dropped(self.undo_redo_manager.dropped_step)
            self._after_a_history_step(frames_before=frames_before)
        else:
            self.log.debug('Nothing to undo')

    def _tell_a_step_was_dropped(self, dropped: DroppedStep) -> None:
        """Tell the player a step failed and left the history, in the debug text box.

        The notice names the step and every step dropped with it, and says whether what the step
        changed before failing was put back (it is, when the manager guards its steps).

        Args:
            dropped: The step the undo or redo dropped.

        """
        if dropped.action == 'undo':
            message = (
                f"Couldn't undo '{dropped.description}': it is dropped from the history."
                ' Ctrl+Z now undoes the step before it.'
            )
        else:
            after_it = ''.join(f", '{description}'" for description in dropped.redo_steps_dropped)
            message = (
                f"Couldn't redo '{dropped.description}': it is dropped from the history"
                + (f', with the steps undone after it{after_it}' if after_it else '')
                + '.'
            )
        if dropped.rolled_back:
            message += ' Nothing it changed stays.'
        elif dropped.not_rolled_back:
            message += (
                f' Could not put back {", ".join(dropped.not_rolled_back)}:'
                ' what it changed there stays.'
            )
        else:
            message += ' What it changed before failing stays.'
        self.log.info('A %s step failed and left the history: %s', dropped.action, message)
        self._show_history_message(message)

    def copy_state_a_step_can_change(self) -> Callable[[], tuple[str, ...]]:
        """Copy what an undo or redo step can change, and say how to put it back.

        Returns:
            Callable[[], tuple[str, ...]]: Puts the copy back; it returns the parts it could
            not put back (``UndoRedoManager.guard_steps_with``).

        """
        sprite = self.canvas.animated_sprite
        state = EditorStateCopy(
            sprite=sprite,
            sprite_state=sprite.copy_animation_state(),
            canvas_animation=self.canvas.current_animation,
            canvas_frame=self.canvas.current_frame,
            selected_animation=self.selected_animation,
            selected_frame=self.selected_frame,
            controller_modes=self.mode_switcher.copy_controller_states(),
            controller_selections={
                controller_id: (selection, selection.copy_state())
                for controller_id, selection in self.controller_selections.items()
            },
            put_onion_marks_back=get_onion_skinning_manager().capture_state(),
        )
        return lambda: self.put_state_a_step_changed_back(state)

    def put_state_a_step_changed_back(self, state: EditorStateCopy) -> tuple[str, ...]:
        """Put a copy ``copy_state_a_step_can_change`` took back: a failed step changes nothing.

        Each part is put back on its own, so one that cannot be (it raises, logged) does not stop
        the others. The film strips are rebuilt from the restored sprite, which resets the
        selection, so the canvas and the selection are put back after.

        Args:
            state: The copy.

        Returns:
            tuple[str, ...]: The parts that could not be put back (none when all were).

        """
        modes = ("the controllers' modes", lambda: self._put_controller_modes_back(state))
        selections = (
            "the controllers' selections",
            lambda: self._put_controller_selections_back(state),
        )
        parts: tuple[tuple[str, Callable[[], None]], ...] = (
            ('the sprite', lambda: state.sprite.put_animation_state_back(state.sprite_state)),
            modes,
            # Before the rebuild, which keeps the active controllers' selections on their frames
            selections,
            ('the onion skin marks', state.put_onion_marks_back),
            ('the film strips', lambda: self._rebuild_film_strips_from(state.sprite)),
            # Again after it: the rebuild places the controllers' selections as a load does
            modes,
            selections,
            ('the canvas and the selected frame', lambda: self._show_frame_of(state)),
        )
        not_put_back: list[str] = []
        for part, put_back in parts:
            try:
                put_back()
            except Exception:
                self.log.exception('Could not put back %s after a failed step', part)
                if part not in not_put_back:
                    not_put_back.append(part)
        return tuple(not_put_back)

    def _put_controller_modes_back(self, state: EditorStateCopy) -> None:
        self.mode_switcher.put_controller_states_back(state.controller_modes)

    @staticmethod
    def _put_controller_selections_back(state: EditorStateCopy) -> None:
        for selection, saved in state.controller_selections.values():
            selection.put_state_back(saved)

    def _rebuild_film_strips_from(self, sprite: AnimatedSprite) -> None:
        """Make every film strip again from the sprite, as a load does (none is left over)."""
        self.canvas.animated_sprite = sprite
        self.film_strip_coordinator.on_sprite_loaded(sprite)

    def _show_frame_of(self, state: EditorStateCopy) -> None:
        """Show the frame the canvas showed and select the frame the editor had selected."""
        frames = state.sprite.animation_data.get(state.canvas_animation)
        if frames is not None and 0 <= state.canvas_frame < len(frames):
            self.canvas.show_frame(state.canvas_animation, state.canvas_frame)
        self.selected_animation = state.selected_animation
        self.selected_frame = state.selected_frame

    def _show_history_message(self, message: str) -> None:
        """Tell the user about the history, in the debug text box (where a refusal is told too).

        Args:
            message: The message to show.

        """
        self.debug_text.text = message

    def _frames_of_the_canvas_animation(self) -> list[SpriteFrame] | None:
        """The frame list of the animation on the canvas: the animation itself, whatever its name.

        A rename gives the same list a new name (``AnimatedSprite.rename_animation``), and the
        frame editors the history replays (``add_frame``, ``remove_frame``, the frame delete's
        and reorder's commands) edit it in place; an animation added or brought back by a step
        has a list of its own. ``TestAPaintUndoKeepsTheView`` pins it.

        Returns:
            The list, or None when the canvas's animation is not one of the sprite's.

        """
        return self.canvas.animated_sprite.animation_data.get(self.canvas.current_animation)

    def _after_a_history_step(self, *, frames_before: list[SpriteFrame] | None) -> None:
        """Make the canvas and the film strips agree with the step an undo or redo just took.

        A film strip step may have removed the frame or animation the canvas showed, and the
        animation a step selects may be scrolled out of view: the view scrolls to it
        (bugs/2026-12-08-undo-and-redo-left-the-selected-animation-scrolled-out-of-view.md).
        Only when the animation on the canvas changes (the owner, 2026-12-08): a paint stroke's
        step, or a rename's, which changes only the name, leaves the view as the player, or a
        controller, scrolled it.

        Args:
            frames_before: The frame list of the animation on the canvas before the step.

        """
        self._synchronize_canvas_state_after_undo()
        if self._frames_of_the_canvas_animation() is not frames_before:
            self.film_strip_coordinator.scroll_to_current_animation()
        self.canvas.request_redraw()

    def _synchronize_canvas_state_after_undo(self) -> None:
        """Synchronize canvas state after undo operations to prevent invalid states.

        This method ensures that:
        1. The canvas is pointing to a valid animation
        2. The canvas is pointing to a valid frame index
        3. The canvas state is consistent with the current animation structure
        """
        animations = self.canvas.animated_sprite.animation_data
        current_animation = self.canvas.current_animation
        current_frame = self.canvas.current_frame

        self.log.debug(
            'Canvas state before sync: animation=%s, frame=%s',
            current_animation,
            current_frame,
        )
        self.log.debug('Available animations: %s', list(animations.keys()))

        # Check if current animation still exists
        if current_animation not in animations:
            self.log.warning(
                "Current animation '%s' no longer exists, switching to first available",
                current_animation,
            )
            if animations:
                # Switch to the first available animation
                first_animation = next(iter(animations.keys()))
                self.canvas.show_frame(first_animation, 0)
                self.log.info("Switched to animation '%s', frame 0", first_animation)
                return
            self.log.error('No animations available - this should not happen')
            return

        # Check if current frame index is valid
        frames = animations[current_animation]
        if current_frame < 0 or current_frame >= len(frames):
            self.log.warning(
                "Current frame %s is invalid for animation '%s' with %s frames",
                current_frame,
                current_animation,
                len(frames),
            )
            # Switch to the last valid frame
            valid_frame = max(0, len(frames) - 1)
            self.canvas.show_frame(current_animation, valid_frame)
            self.log.info("Switched to frame %s of animation '%s'", valid_frame, current_animation)
            return

        # If we get here, the canvas state is valid
        self.log.debug(
            "Canvas state is valid: animation='%s', frame=%s",
            current_animation,
            current_frame,
        )

        # Force a complete canvas refresh to ensure everything is in sync
        self.canvas.request_redraw()

        # Update film strips to reflect the current state. Only the coordinator has this
        # method; the old guard probing self for it was always False (BUGS.md #98)
        self.film_strip_coordinator.update_film_strips_for_frame(
            current_animation,
            current_frame,
        )

    def handle_redo(self) -> None:
        """Handle redo: the step undone last, whichever frame or editor stack holds it.

        One timeline (bugs/2026-11-29-undo-jumped-back-past-later-steps-on-another-frame.md):
        a frame's own steps (its paints, pans and pastes) and the editor's (film strip actions,
        selections) are redone in the order they were done, never the canvas frame's own first.
        """
        self._finish_pan_gesture_in_progress()
        # A stroke still held ends first too, as its own step: ended inside the redo, its paint
        # was never recorded or went onto the frame left in its place
        # (bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md).
        self.canvas.end_stroke()

        frames_before = self._frames_of_the_canvas_animation()
        if self.undo_redo_manager.redo_latest_step():
            self.log.info('Redo successful')
            self._after_a_history_step(frames_before=frames_before)
        elif self.undo_redo_manager.dropped_step is not None:
            self._tell_a_step_was_dropped(self.undo_redo_manager.dropped_step)
            self._after_a_history_step(frames_before=frames_before)
        else:
            self.log.debug('Nothing to redo')

    @classmethod
    def args(cls, parser: argparse.ArgumentParser) -> None:
        """Add command line arguments.

        Args:
            parser (argparse.ArgumentParser): The argument parser.

        """
        # argparse's version action prints and exits; store_true did nothing (BUGS.md #178 item 25)
        parser.add_argument(
            '-v',
            '--version',
            action='version',
            version=f'{cls.NAME} {cls.VERSION}',
            help='print the game version and exit',
        )
        parser.add_argument(
            '-s',
            '--size',
            default='32x32',
            help='the canvas size in pixels, WIDTHxHEIGHT (default: 32x32)',
        )
        parser.add_argument(
            '--file',
            default=None,
            help=(
                'a sprite file (our sprite format or a PNG) to open when the editor starts, as '
                'Load opens it (default: a new, blank sprite)'
            ),
        )

    @override
    def _handle_scene_key_events(self, event: events.KeyEvent) -> None:
        """Handle scene-level key events."""
        self.log.debug('Scene-level key event: %s', event.key)

        # Call our custom keyboard handler
        self.on_key_down_event(event)

    @override
    def on_drop_file_event(self, event: events.DropFileEvent) -> None:
        """Handle drop file event by delegating to FileIOManager."""
        self._file_io.on_drop_file_event(event)

    def converted_picture(self, file_path: str) -> str:
        """Convert a picture to a sprite file's text in memory, through the file I/O delegate.

        Args:
            file_path: The picture to convert.

        Returns:
            str: The sprite file's text (``FileIOManager.converted_picture``, which raises
            ValueError when the picture could not be converted).

        """
        return self._file_io.converted_picture(file_path)

    # ──────────────────────────────────────────────────────────────────────
    # Film strip delegation (methods extracted to film_strip_coordinator.py)
    # These satisfy the EditorContext protocol so other subsystems can call them.
    # ──────────────────────────────────────────────────────────────────────

    def update_film_strip_visibility(self) -> None:
        """Delegate to FilmStripCoordinator."""
        self.film_strip_coordinator.update_film_strip_visibility()

    def update_scroll_arrows(self) -> None:
        """Delegate to FilmStripCoordinator."""
        self.film_strip_coordinator.update_scroll_arrows()

    def on_film_strip_frame_selected(
        self,
        film_strip_widget: FilmStripWidget,
        animation: str,
        frame: int,
    ) -> None:
        """Delegate to FilmStripCoordinator."""
        self.film_strip_coordinator.on_film_strip_frame_selected(
            film_strip_widget,
            animation,
            frame,
        )

    def update_film_strip_selection_state(self) -> None:
        """Delegate to FilmStripCoordinator."""
        self.film_strip_coordinator.update_film_strip_selection_state()

    def on_animation_rename(self, old_name: str, new_name: str) -> None:
        """Delegate to FilmStripCoordinator."""
        self.film_strip_coordinator.on_animation_rename(old_name, new_name)

    def scroll_film_strips_up(self) -> None:
        """Delegate to FilmStripCoordinator."""
        self.film_strip_coordinator.scroll_film_strips_up()

    def scroll_film_strips_down(self) -> None:
        """Delegate to FilmStripCoordinator."""
        self.film_strip_coordinator.scroll_film_strips_down()

    # ──────────────────────────────────────────────────────────────────────
    # Frame operation delegation (methods extracted to frame_operations.py)
    # animated_canvas.py calls submit_pixel_changes_if_ready via parent_scene.
    # ──────────────────────────────────────────────────────────────────────

    def submit_pixel_changes_if_ready(self) -> None:
        """Delegate to FrameOperationManager."""
        self._frame_operations.submit_pixel_changes_if_ready()

    def submit_pixel_changes_for_frame(self, *, animation: str, frame: int) -> None:
        """Delegate to FrameOperationManager."""
        self._frame_operations.submit_pixel_changes_for_frame(animation=animation, frame=frame)

    # ──────────────────────────────────────────────────────────────────────
    # Color state methods (used by both keyboard and controller handlers)
    # ──────────────────────────────────────────────────────────────────────

    def get_current_color(self) -> tuple[int, int, int, int]:
        """Get the current color by delegating to SliderManager.

        Returns:
            tuple: The current (red, green, blue, alpha) color from the sliders.

        """
        return self._slider_manager.get_current_color()

    def apply_color(self, *, red: int, green: int, blue: int, alpha: int) -> None:
        """Set the editor's color (sliders, color well and canvas) via SliderManager."""
        self._slider_manager.apply_color(red=red, green=green, blue=blue, alpha=alpha)

    def toggle_eraser(self) -> None:
        """Turn the eraser on or off (the E key, a controller's right stick click).

        While it is on, the mouse and every controller paint the transparency key (alpha 0)
        and the color well shows the checkerboard; picking a color turns it off.
        """
        self._slider_manager.set_erasing(erasing=not self.canvas.erasing)

    def show_transparency_as_magenta(self, *, magenta: bool) -> None:
        """Show transparency as magenta (while M is held) or as the checkerboard, and redraw.

        Display only: no pixel changes. When what shows changes, everything that shows
        transparency draws again over the new backdrop: the canvas, the color well and the film
        strips (their thumbnails and animation preview).

        Args:
            magenta: Whether transparency shows as magenta.

        """
        if not show_transparency_as_magenta(magenta=magenta):
            return
        self.log.debug('Transparency shows as %s', 'magenta' if magenta else 'the checkerboard')
        self.canvas.request_redraw()
        mark_dirty_for_redraw(self.color_well)
        self._redraw_film_strips()

    def _redraw_film_strips(self) -> None:
        """Mark each animation's film strip to draw again (a strip being removed has none)."""
        widgets = (sprite.film_strip_widget for sprite in self.film_strip_sprites.values())
        for widget in filter(None, widgets):
            widget.mark_dirty()

    def set_onion_skin_transparency(self, transparency: float) -> None:
        """Set the global onion-skin translucency (0.0 transparent .. 1.0 opaque) and redraw.

        A MasterHUB fader drives this. It asks for the canvas to be repainted, so the new
        translucency shows in this frame, the way the 'O' toggle does (once, however many moves).

        Args:
            transparency: The onion-skin translucency, 0.0 (transparent) to 1.0 (opaque).

        """
        from .onion_skinning import get_onion_skinning_manager

        get_onion_skinning_manager().set_transparency(transparency)
        self.canvas.request_redraw()

    # ──────────────────────────────────────────────────────────────────────
    # Controller event delegation (methods extracted to controllers/event_handler.py)
    # ──────────────────────────────────────────────────────────────────────

    @override
    def on_controller_button_down_event(self, event: events.ControllerButtonEvent) -> None:
        """Back asks to quit, as Esc does; every other button goes to ControllerEventHandler."""
        if event.button == pygame.CONTROLLER_BUTTON_BACK:
            self.log.info('Controller %s: Back pressed - quit requested', event.instance_id)
            self.scene_manager.quit()
            return
        self.controller_handler.on_controller_button_down_event(event)

    @override
    def on_controller_button_up_event(self, event: events.ControllerButtonEvent) -> None:
        """Handle controller button up events by delegating to ControllerEventHandler."""
        self.controller_handler.on_controller_button_up_event(event)

    @override
    def on_joy_button_down_event(self, event: events.JoyButtonEvent) -> None:
        """Handle joystick button down events by delegating to ControllerEventHandler."""
        self.controller_handler.on_joy_button_down_event(event)

    @override
    def on_joy_button_up_event(self, event: events.JoyButtonEvent) -> None:
        """Handle joystick button up events by delegating to ControllerEventHandler."""
        self.controller_handler.on_joy_button_up_event(event)

    @override
    def on_joy_hat_motion_event(self, event: events.JoyHatEvent) -> None:
        """Handle joystick hat motion events by delegating to ControllerEventHandler."""
        self.controller_handler.on_joy_hat_motion_event(event)

    @override
    def on_joy_axis_motion_event(self, event: events.JoyAxisEvent) -> None:
        """Handle joystick axis motion events by delegating to ControllerEventHandler."""
        self.controller_handler.on_joy_axis_motion_event(event)

    @override
    def on_joy_ball_motion_event(self, event: events.JoyBallEvent) -> None:
        """Handle joystick ball motion events by delegating to ControllerEventHandler."""
        self.controller_handler.on_joy_ball_motion_event(event)

    @override
    def on_controller_axis_motion_event(self, event: events.ControllerAxisEvent) -> None:
        """Handle controller axis motion events by delegating to ControllerEventHandler."""
        self.controller_handler.on_controller_axis_motion_event(event)


def main() -> None:
    """Run the main function.

    Raises:
        SystemExit: When the engine's run ends with one (a signal's ``ExitCode`` included).

    """
    # No logger level here: --log-level (default info) is the level, which shows the signal
    # lines below (BUGS.md #236)

    # SIGINT and SIGTERM end the editor through SystemExit with the signal's exit code
    # (INTERRUPTED, TERMINATED), the engine's own handler: it ignores a repeated signal while the
    # run tears down, and does nothing else (logging there could fail with "reentrant call
    # inside BufferedWriter" while the interrupted code writes to stderr, and a queue put could
    # block on a lock it holds). SystemExit unwinds the engine (releasing whatever the main
    # thread held); the finally below then logs and shuts the AI worker down. Installed before
    # the engine, which then leaves them alone (it claims only signals still at their default)
    signal.signal(signal.SIGINT, exit_on_signal)
    signal.signal(signal.SIGTERM, exit_on_signal)
    # The signal that ended the run, logged once the engine has stopped
    received_signals: list[int] = []

    # Set multiprocessing start method to avoid macOS issues
    with contextlib.suppress(RuntimeError):
        multiprocessing.set_start_method('spawn', force=True)

    icon_path = Path(__file__).parent / 'resources' / 'bitmappy.png'

    # Initialize the game engine first to set up display
    engine = GameEngine(game=BitmapEditorScene, icon=icon_path)

    # Load AI training data after engine initialization
    load_ai_training_data()

    # Start the engine
    try:
        engine.start()
    except SystemExit as exit_request:
        received_signals.extend(
            signal_number
            for signal_number in (signal.SIGINT, signal.SIGTERM)
            if exit_request.code == ExitCode.for_signal(signal_number)
        )
        raise
    finally:
        for received_signal in received_signals:
            LOG.info(f'Received signal {received_signal}, shutting down gracefully...')
        # A signal ends the engine with SystemExit, which skips the scenes' cleanup, so shut
        # the AI worker down here the way a normal quit does: send its shutdown message, join
        # with a timeout, terminate only if it does not exit (a no-op after a normal quit)
        shut_down_running_ai_workers()


if __name__ == '__main__':
    main()
