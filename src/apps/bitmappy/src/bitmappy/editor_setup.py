"""Editor setup delegate -- initialization helpers for BitmapEditorScene.

This module contains all setup methods and their helpers that are
exclusively called during ``__init__`` of ``BitmapEditorScene``.  Extracting
them into a composition delegate keeps the main editor module focused on
runtime behaviour (event handling, update/render loop, etc.).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pygame

from glitchygames.color import TRANSPARENCY_KEY_COLOR

# glitchygames.events.voice guards its own optional speech_recognition import,
# so this import always succeeds
from glitchygames.engine import ASSET_PATH
from glitchygames.events.voice import VoiceEventManager
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.ui import (
    MenuBar,
    MenuItem,
    MultiLineTextBox,
    TextSprite,
)

from .animated_canvas import AnimatedCanvasSprite
from .constants import (
    LOG,
    MIN_FILM_STRIPS_FOR_PANEL_POSITIONING,
    MIN_PIXEL_DISPLAY_SIZE,
)
from .history.operations import (
    CanvasOperationTracker,
    ControllerPositionOperationTracker,
    FilmStripOperationTracker,
)
from .history.undo_redo import UndoRedoManager

if TYPE_CHECKING:
    from collections.abc import Sequence

    from bitmappy.editor import BitmapEditorScene

# The AI panel: its text box's fixed height, the label above it, and its gap below the 2nd slot
AI_PANEL_HEIGHT = 186
AI_LABEL_HEIGHT = 20
AI_PANEL_GAP_BELOW_STRIPS = 30
# Without a colour well to start from, the panel is this wide at the screen's right edge
AI_PANEL_FALLBACK_WIDTH = 200


def ai_panel_rect(
    *,
    color_well_rect: pygame.Rect | pygame.FRect | None,
    strip_slot_rects: Sequence[pygame.Rect | pygame.FRect],
    screen_width: int,
    screen_height: int,
) -> pygame.Rect:
    """Where the AI panel's text box goes; its label sits AI_LABEL_HEIGHT above it.

    The one placement rule, for the editor's setup and for every later re-placement: from the
    colour well's right edge (+1) to the screen's right edge (the rightmost
    AI_PANEL_FALLBACK_WIDTH without a colour well), AI_PANEL_GAP_BELOW_STRIPS below the second
    film strip slot when two are in use, and never lower than the screen's bottom allows. The
    slots, not the strips in them: a strip moves between slots as the view scrolls.

    Returns:
        pygame.Rect: The text box's rect.

    """
    left = (
        int(color_well_rect.right) + 1
        if color_well_rect is not None
        else screen_width - AI_PANEL_FALLBACK_WIDTH
    )
    lowest_top = screen_height - AI_PANEL_HEIGHT
    if len(strip_slot_rects) >= MIN_FILM_STRIPS_FOR_PANEL_POSITIONING:
        top = min(int(strip_slot_rects[1].bottom) + AI_PANEL_GAP_BELOW_STRIPS, lowest_top)
    else:
        top = lowest_top
    return pygame.Rect(left, top, screen_width - left, AI_PANEL_HEIGHT)


def editor_ai_panel_rect(editor: BitmapEditorScene) -> pygame.Rect:
    """The editor's AI panel rect now: from its colour well, film strip slots and screen.

    Returns:
        pygame.Rect: The text box's rect.

    """
    # The slots, wherever the view is scrolled. A canvas resized during a load runs before the
    # new strips exist: the coordinator's on_sprite_loaded places the panel again once they are
    # built
    return ai_panel_rect(
        color_well_rect=editor.color_well.rect,
        strip_slot_rects=editor.film_strip_coordinator.film_strip_slot_rects(),
        screen_width=editor.screen_width,
        screen_height=editor.screen_height,
    )


class EditorSetup:
    """Delegate providing all setup helpers used during editor initialisation.

    These methods are called from ``BitmapEditorScene.__init__`` and should
    **not** be called at runtime.  The delegate receives a reference to the
    editor instance so it can set attributes on it directly.
    """

    def __init__(self, editor: BitmapEditorScene) -> None:
        """Initialize the editor setup delegate.

        Args:
            editor: The BitmapEditorScene instance to set up.

        """
        self.editor = editor

    # ------------------------------------------------------------------
    # Menu bar
    # ------------------------------------------------------------------

    def setup_menu_bar(self) -> None:
        """Set up the menu bar and menu items."""
        menu_bar_height = 24  # Taller menu bar

        # Different heights for icon vs text items
        icon_height = 16  # Smaller height for icon
        menu_item_height = menu_bar_height  # Full height for text items

        # Different vertical offsets for icon vs text
        icon_y = (menu_bar_height - icon_height) // 2 - 2  # Center the icon and move up 2px
        menu_item_y = 0  # Text items use full height

        # Create the menu bar using the UI library's MenuBar
        self.editor.menu_bar = MenuBar(
            name='Menu Bar',
            x=0,
            y=0,
            width=self.editor.screen_width,
            height=menu_bar_height,
            groups=self.editor.all_sprites,
        )

        # Add the raspberry icon with its specific height
        icon_path = ASSET_PATH / 'raspberry.toml'
        self.editor.menu_icon = MenuItem(
            name=None,
            x=4,  # Add 4px offset from left edge
            y=icon_y,
            width=16,
            height=icon_height,  # Use icon-specific height
            filename=str(icon_path),
            groups=self.editor.all_sprites,
        )
        self.editor.menu_bar.add_menu(self.editor.menu_icon)

        # Add all menus with full height
        menu_item_x = 0  # Start at left edge
        icon_width = 16  # Width of the raspberry icon
        menu_spacing = 2  # Reduced spacing between items
        menu_item_width = 48
        border_offset = self.editor.menu_bar.border_width  # Usually 2px

        # Start after icon, compensating for border
        menu_item_x = (icon_width + menu_spacing) - border_offset

        new_menu = MenuItem(
            name='New',
            x=menu_item_x,
            y=menu_item_y - border_offset,  # Compensate for y border too
            width=menu_item_width,
            height=menu_item_height,
            groups=self.editor.all_sprites,
        )
        self.editor.menu_bar.add_menu(new_menu)

        # Move to next position
        menu_item_x += menu_item_width + menu_spacing

        save_menu = MenuItem(
            name='Save',
            x=menu_item_x,
            y=menu_item_y - border_offset,
            width=menu_item_width,
            height=menu_item_height,
            groups=self.editor.all_sprites,
        )
        self.editor.menu_bar.add_menu(save_menu)

        # Move to next position
        menu_item_x += menu_item_width + menu_spacing

        load_menu = MenuItem(
            name='Load',
            x=menu_item_x,
            y=menu_item_y - border_offset,
            width=menu_item_width,
            height=menu_item_height,
            groups=self.editor.all_sprites,
        )
        self.editor.menu_bar.add_menu(load_menu)

    # ------------------------------------------------------------------
    # Canvas setup and helpers
    # ------------------------------------------------------------------

    def setup_canvas(self, options: dict[str, Any]) -> None:
        """Set up the canvas sprite."""
        # Calculate canvas dimensions and pixel size
        pixels_across, pixels_tall, pixel_size = self._calculate_canvas_dimensions(options)

        # Create animated sprite with single frame
        animated_sprite = self._create_animated_sprite(pixels_across, pixels_tall)

        # Store the animated sprite as the shared instance
        self.editor.animated_sprite = animated_sprite

        # Create the main canvas sprite
        self._create_canvas_sprite(animated_sprite, pixels_across, pixels_tall, pixel_size)

        # Finalize setup and start animation
        self._finalize_canvas_setup(animated_sprite)

    def _calculate_canvas_dimensions(
        self,
        options: dict[str, Any],
    ) -> tuple[int, int, int]:
        """Calculate canvas dimensions and pixel size.

        Args:
            options: Dictionary containing canvas configuration

        Returns:
            Tuple of (pixels_across, pixels_tall, pixel_size)

        """
        menu_bar_height = 24
        bottom_margin = 80  # Space needed for sliders and color well
        available_height = (
            self.editor.screen_height - bottom_margin - menu_bar_height
        )  # Use menu_bar_height instead of 32

        # Calculate pixel size to fit the canvas in the available space
        width, height = options['size'].split('x')
        pixels_across = int(width)
        pixels_tall = int(height)

        # ===== DEBUG: INITIAL CANVAS SIZING =====
        LOG.debug('===== DEBUG: INITIAL CANVAS SIZING =====')
        LOG.debug(
            f'Screen: {self.editor.screen_width}x{self.editor.screen_height}, Sprite:'
            f' {pixels_across}x{pixels_tall}',
        )
        LOG.debug(f'Available height: {available_height}')
        LOG.debug(f'Height constraint: {available_height // pixels_tall}')
        LOG.debug(f'Width constraint: {(self.editor.screen_width * 1 // 2) // pixels_across}')
        LOG.debug(f'350px width constraint: {350 // pixels_across}')
        LOG.debug(f'320x320 constraint: {320 // max(pixels_across, pixels_tall)}')

        # Calculate pixel size based on available space
        pixel_size = min(
            available_height // pixels_tall,  # Height-based size
            # Width-based size (use 1/2 of screen width)
            (self.editor.screen_width * 1 // 2) // pixels_across,
            # Maximum width constraint: 350px
            350 // pixels_across,
        )
        LOG.debug(f'Calculated pixel_size: {pixel_size}')

        # For very large sprites, ensure we get at least 2x2 pixel size
        if pixel_size < MIN_PIXEL_DISPLAY_SIZE:
            pixel_size = (
                MIN_PIXEL_DISPLAY_SIZE  # Force minimum 2x2 pixel size for very large sprites
            )
            LOG.debug('*** FORCING minimum 2x2 pixel size for large sprite ***')

        LOG.debug(f'Final pixel_size: {pixel_size}')
        LOG.debug(f'Canvas will be: {pixels_across * pixel_size}x{pixels_tall * pixel_size}')
        LOG.debug('===== END DEBUG =====\n')
        # Ensure minimum pixel size of 1x1
        pixel_size = max(pixel_size, 1)

        return pixels_across, pixels_tall, pixel_size

    @staticmethod
    def _create_animated_sprite(pixels_across: int, pixels_tall: int) -> AnimatedSprite:
        """Create animated sprite with single frame.

        Args:
            pixels_across: Number of pixels across the canvas
            pixels_tall: Number of pixels tall the canvas

        Returns:
            Configured AnimatedSprite instance

        """
        # Create single test frame with SRCALPHA for per-pixel alpha support
        surface1 = pygame.Surface((pixels_across, pixels_tall), pygame.SRCALPHA)
        surface1.fill(TRANSPARENCY_KEY_COLOR)  # Transparent, like the frame's pixels
        frame1 = SpriteFrame(surface1)
        frame1.pixels = [TRANSPARENCY_KEY_COLOR] * (pixels_across * pixels_tall)

        # DEBUG: Log the first frame's pixel data
        LOG.info(f'DEBUG: First frame initialized with {len(frame1.pixels)} pixels')
        LOG.info(f'DEBUG: First few pixels: {frame1.pixels[:5]}')
        LOG.info(f'DEBUG: All pixels same color: {len(set(frame1.pixels)) == 1}')

        # Create animated sprite using proper initialization - single frame
        animated_sprite = AnimatedSprite()
        # Use the proper method to set up animations with single frame
        animation_name = 'strip_1'  # Use a generic name for new sprites
        animated_sprite.animation_data = {animation_name: [frame1]}
        # Nobody chose it: until a rename, one frame of it is saved as a still picture
        animated_sprite.unchosen_animation_name = animation_name
        animated_sprite._is_looping = True  # type: ignore[reportPrivateUsage]  # Enable looping for the animation

        # Set up the frame manager properly
        animated_sprite.frame_manager.current_animation = animation_name
        animated_sprite.frame_manager.current_frame = 0

        # Initialize the sprite properly like a loaded sprite would be
        animated_sprite._update_surface_and_mark_dirty()  # type: ignore[reportPrivateUsage]

        # Start in a paused state initially
        animated_sprite.pause()

        return animated_sprite

    def _create_canvas_sprite(
        self,
        animated_sprite: AnimatedSprite,
        pixels_across: int,
        pixels_tall: int,
        pixel_size: int,
    ) -> None:
        """Create the main animated canvas sprite.

        Args:
            animated_sprite: The animated sprite to use
            pixels_across: Number of pixels across the canvas
            pixels_tall: Number of pixels tall the canvas
            pixel_size: Size of each pixel in screen coordinates

        """
        menu_bar_height = 24

        # Create the animated canvas with the calculated pixel dimensions
        self.editor.canvas = AnimatedCanvasSprite(
            animated_sprite=animated_sprite,
            name='Animated Bitmap Canvas',
            x=0,
            y=menu_bar_height,  # Position canvas right below menu bar
            pixels_across=pixels_across,
            pixels_tall=pixels_tall,
            pixel_width=pixel_size,
            pixel_height=pixel_size,
            groups=self.editor.all_sprites,
        )

        # Set parent scene reference for canvas
        self.editor.canvas.parent_scene = self.editor

        # Debug: Log canvas position and size
        self.editor.log.info(
            'AnimatedCanvasSprite created at position (%s, %s) with size %s',
            self.editor.canvas.rect.x,
            self.editor.canvas.rect.y,
            self.editor.canvas.rect.size,
        )
        self.editor.log.info('AnimatedCanvasSprite groups: %s', self.editor.canvas.groups)
        self.editor.log.info('AnimatedCanvasSprite dirty: %s', self.editor.canvas.dirty)

    @staticmethod
    def _finalize_canvas_setup(animated_sprite: AnimatedSprite) -> None:
        """Finalize canvas setup and start animation.

        The canvas's size lives on the canvas itself (pixels_across / pixels_tall); this no
        longer sets the class-wide AnimatedCanvasSprite.WIDTH / HEIGHT, which every canvas
        shared and nothing read (BUGS.md #110 item 2).

        Args:
            animated_sprite: The animated sprite to finalize

        """
        # Start the animation after everything is set up
        animated_sprite.play()

    # ------------------------------------------------------------------
    # Debug text box / AI label
    # ------------------------------------------------------------------

    def setup_debug_text_box(self) -> None:
        """Set up the debug text box and AI label, placed by ai_panel_rect."""
        panel = editor_ai_panel_rect(self.editor)
        debug_x, debug_y, debug_width, debug_height = panel.x, panel.y, panel.width, panel.height

        # Create the AI label
        self.editor.ai_label = TextSprite(
            x=debug_x,
            y=debug_y - AI_LABEL_HEIGHT,  # Position above the text box
            width=debug_width,
            height=AI_LABEL_HEIGHT,
            text='AI Sprite',
            text_color=(255, 255, 255),  # White text
            background_color=(0, 0, 0),  # Solid black background like color well
            groups=self.editor.all_sprites,
        )

        # Create the debug text box
        self.editor.debug_text = MultiLineTextBox(
            name='Debug Output',
            x=debug_x,
            y=debug_y,
            width=debug_width,
            height=debug_height,
            text='',  # Changed to empty string
            parent=self.editor,
            groups=self.editor.all_sprites,
            on_submit=self.editor.on_text_submit_event,
        )

    # ------------------------------------------------------------------
    # Voice recognition
    # ------------------------------------------------------------------

    def setup_voice_recognition(self) -> None:
        """Set up voice recognition for voice commands.

        **STATUS: DISABLED BY DEFAULT**

        This functionality is implemented but nothing calls it: BitmapEditorScene.__init__
        (src/apps/bitmappy/src/bitmappy/editor.py) leaves it out where its "Voice recognition is
        currently disabled" comment stands. Voice recognition requires:
        - A microphone to be connected and available
        - The glitchygames.events.voice module to be importable
        - Proper audio system configuration

        **Why Disabled:**
        - Voice recognition can be unreliable across different systems
        - Requires user permission for microphone access
        - May impact performance or cause issues on some platforms
        - Currently considered experimental/incomplete

        **Current Implementation:**
        When enabled, this method registers the following voice commands:
        - "clear the ai sprite box"
        - "clear ai sprite box"
        - "clear ai box"
        - "clear the ai sprite"
        - "clear ai sprite"
        - "clear the ai sprite window"
        - "clear ai sprite window"

        All commands trigger the clear_ai_sprite_box() callback.

        **To Enable:**
        1. Call setup_voice_recognition() from BitmapEditorScene.__init__, at its "Voice
           recognition is currently disabled" comment
        2. Ensure speech_recognition is installed (VoiceEventManager.is_available())
        3. Test microphone access and speech recognition accuracy
        4. Verify no performance issues or crashes

        **Future Plans:**
        - Expand voice command vocabulary for more sprite editing operations
        - Add voice feedback/confirmation for commands
        - Integrate with scene manager for better coordination
        - Add configuration options for voice recognition sensitivity

        **Cleanup:**
        Always call _cleanup_voice_recognition() during scene teardown to properly
        release microphone resources and stop background threads.

        """
        # Voice recognition is optional hardware: any failure to start it leaves it off
        try:
            self._start_voice_recognition()
        except ImportError, OSError, AttributeError, RuntimeError:
            # Optional hardware: a warning that it is off, without a traceback
            self.editor.log.warning('Voice recognition is off: it failed to start')
            self.editor.voice_manager = None

    def _start_voice_recognition(self) -> None:
        """Create the voice manager, register the voice commands and start listening.

        Sets the editor's ``voice_manager`` to None when no microphone is available.
        """
        self.editor.voice_manager = VoiceEventManager(logger=self.editor.log)

        if self.editor.voice_manager.is_available():
            # Register voice commands
            self.editor.voice_manager.register_command(
                'clear the ai sprite box',
                self.editor.clear_ai_sprite_box,
            )
            self.editor.voice_manager.register_command(
                'clear ai sprite box',
                self.editor.clear_ai_sprite_box,
            )
            self.editor.voice_manager.register_command(
                'clear ai box',
                self.editor.clear_ai_sprite_box,
            )
            # Add commands for what speech recognition actually hears
            self.editor.voice_manager.register_command(
                'clear the ai sprite',
                self.editor.clear_ai_sprite_box,
            )
            self.editor.voice_manager.register_command(
                'clear ai sprite',
                self.editor.clear_ai_sprite_box,
            )
            # Add command for "window" variation
            self.editor.voice_manager.register_command(
                'clear the ai sprite window',
                self.editor.clear_ai_sprite_box,
            )
            self.editor.voice_manager.register_command(
                'clear ai sprite window',
                self.editor.clear_ai_sprite_box,
            )

            # Start listening for voice commands
            self.editor.voice_manager.start_listening()
            self.editor.log.info('Voice recognition initialized and started')
        else:
            # No microphone is a supported setup: voice input is optional
            self.editor.log.info(
                'Voice recognition not available - microphone not found',
            )
            self.editor.voice_manager = None

    # ------------------------------------------------------------------
    # Undo / redo system
    # ------------------------------------------------------------------

    def init_undo_redo_system(self) -> None:
        """Initialize the undo/redo system with all operation trackers.

        Each tracker receives the editor so that Command objects
        can reach the canvas, film strips, and other subsystems directly.
        """
        self.editor.undo_redo_manager = UndoRedoManager(max_history=50)
        # A frame's own history stays with the frame, whatever the canvas's sprite is now
        self.editor.undo_redo_manager.follow_frames(frames=self.editor.frames_by_animation)
        # A step that fails halfway puts back what it changed (the owner, 2026-12-27)
        self.editor.undo_redo_manager.guard_steps_with(
            copy_state=self.editor.copy_state_a_step_can_change,
            put_state_back=self.editor.put_state_a_step_changed_back,
        )
        self.editor.canvas_operation_tracker = CanvasOperationTracker(
            self.editor.undo_redo_manager,
            editor=self.editor,
        )
        self.editor.film_strip_operation_tracker = FilmStripOperationTracker(
            self.editor.undo_redo_manager,
            editor=self.editor,
        )
        self.editor.controller_position_operation_tracker = ControllerPositionOperationTracker(
            self.editor.undo_redo_manager,
            editor=self.editor,
        )

        # The delegate initializes the editor's undo/redo state here because it is
        # logically part of the undo/redo system setup. The delegate is tightly coupled
        # to BitmapEditorScene by design.
        self.editor.applying_undo_redo = False
        self.editor.selection_recording_paused = False

        # Once per editor: its __init__ is the only caller. (An _initialized flag guarded this
        # line, from when the block also set up fonts; it was never set before this call.)
        self.editor.log.info('Game Options: %s', self.editor.options)
