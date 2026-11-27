"""Tests for BitmapEditorScene event handler methods in glitchygames/tools/bitmappy.py.

Covers menu event dispatch, keyboard handlers, mouse handlers,
controller handlers, and setup/lifecycle helpers.
"""

from types import SimpleNamespace

import pygame
import pytest

from bitmappy import editor as bitmappy
from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.controllers.visual_indicators import VisualIndicators
from bitmappy.editor import BitmapEditorScene
from bitmappy.slider_manager import SliderManager
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT


def _make_event(**kwargs):
    """Create a simple namespace event that supports attribute access like HashableEvent.

    Returns:
        A SimpleNamespace with the given attributes.
    """
    return SimpleNamespace(**kwargs)


def _make_two_frame_canvas(*, first_frame_color, second_frame_color):
    """Build a real 2x2 AnimatedCanvasSprite (10x10 screen pixels each) with two frames.

    Returns:
        AnimatedCanvasSprite: The canvas, showing frame 0 of animation 'idle'.

    """
    animated_sprite = AnimatedSprite()
    frames = []
    for color in (first_frame_color, second_frame_color):
        frame = SpriteFrame(pygame.Surface((2, 2)))
        frame.set_pixel_data([color] * 4)
        frames.append(frame)
    animated_sprite.add_animation('idle', frames)
    return AnimatedCanvasSprite(
        animated_sprite=animated_sprite,
        name='Two Frame Canvas',
        x=0,
        y=0,
        pixels_across=2,
        pixels_tall=2,
        pixel_width=10,
        pixel_height=10,
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _ensure_pygame_init():
    """Ensure pygame is initialized for all tests in this module."""
    if not pygame.get_init():  # pragma: no branch
        pygame.init()
    # get_surface() returns None before set_mode() despite stubs saying Surface
    surface: pygame.Surface | None = pygame.display.get_surface()
    if surface is None:  # pragma: no branch
        set_display_mode(size=(800, 600))


@pytest.fixture
def mock_editor(mocker):  # ruff: ignore[too-many-statements]
    """Create a minimal BitmapEditorScene with heavy dependencies mocked out.

    Returns:
        A BitmapEditorScene instance with all dependencies mocked.
    """
    mocker.patch.object(BitmapEditorScene, '__init__', return_value=None)

    editor = BitmapEditorScene.__new__(BitmapEditorScene)

    # -- Minimal Scene-like state --
    editor.options = {
        'size': '32x32',
        'debug_events': False,
        'no_unhandled_events': True,
    }
    editor.dirty = 0
    editor.log = bitmappy.LOG
    editor.screen_width = 800
    editor.screen_height = 600

    # -- Sliders --
    editor.red_slider = mocker.Mock()
    editor.red_slider.value = 128
    editor.green_slider = mocker.Mock()
    editor.green_slider.value = 64
    editor.blue_slider = mocker.Mock()
    editor.blue_slider.value = 32
    editor.alpha_slider = mocker.Mock()
    editor.alpha_slider.value = 255

    # -- Color well --
    editor.color_well = mocker.Mock()
    editor.color_well.active_color = (128, 64, 32, 255)
    editor.color_well.dirty = 0

    # -- Canvas --
    editor.canvas = mocker.Mock()
    editor.canvas.pixels_across = 32
    editor.canvas.pixels_tall = 32
    editor.canvas.active_color = (128, 64, 32, 255)
    editor.canvas.canvas_interface = mocker.Mock()
    editor.canvas.pixels = [(255, 0, 255)] * (32 * 32)
    editor.canvas.current_animation = 'default'
    editor.canvas.current_frame = 0
    # No pan gesture in progress, as on a real canvas (a Mock attribute would look like one)
    editor.canvas.pan_session = None
    editor.canvas.pixel_width = 10
    editor.canvas.pixel_height = 10
    editor.canvas.rect = pygame.Rect(0, 24, 320, 320)

    # -- Animated sprite on canvas --
    editor.canvas.animated_sprite = mocker.Mock()
    editor.canvas.animated_sprite._animations = {
        'default': [mocker.Mock(), mocker.Mock()],
    }
    editor.canvas.animated_sprite.frame_manager = mocker.Mock()
    editor.canvas.animated_sprite.frame_manager.current_animation = 'default'
    editor.canvas.animated_sprite.frame_manager.current_frame = 0

    # -- Multi-controller system --
    editor.multi_controller_manager = mocker.Mock()
    editor.controller_selections = {}

    # -- Mode switcher --
    editor.mode_switcher = mocker.Mock()
    editor.mode_switcher.controller_modes = {}

    # -- Visual collision manager --
    editor.visual_collision_manager = mocker.Mock()

    # -- Undo/redo --
    editor.undo_redo_manager = mocker.Mock()
    editor.undo_redo_manager.undo_stack = []
    editor.canvas_operation_tracker = mocker.Mock()
    editor.controller_position_operation_tracker = mocker.Mock()
    editor.current_pixel_changes = []
    editor.current_pixel_changes_dict = {}
    editor._is_drag_operation = False
    editor.applying_undo_redo = False
    editor.selection_recording_paused = False

    # -- Controller handler (extracted subsystem) --
    from bitmappy.controllers.event_handler import ControllerEventHandler

    editor.controller_handler = ControllerEventHandler(editor)
    editor.mode_switcher.set_handler(editor.controller_handler)
    # Controller handler code references self.editor.* for state
    editor.controller_drags = editor.controller_handler.controller_drags
    editor.canvas_continuous_movements = editor.controller_handler.canvas_continuous_movements
    editor.slider_continuous_adjustments = editor.controller_handler.slider_continuous_adjustments

    # -- AI integration (extracted subsystem) --
    from bitmappy.ai_manager import AIManager

    ai_integration = AIManager.__new__(AIManager)
    ai_integration.editor = editor
    ai_integration.log = editor.log
    ai_integration.pending_ai_requests = {}
    ai_integration.ai_request_queue = None
    ai_integration.ai_response_queue = None
    ai_integration.ai_process = None
    ai_integration.last_successful_sprite_content = None
    ai_integration.last_conversation_history = None
    editor._ai_integration = ai_integration

    # -- Film strips --
    editor.film_strips = {}
    editor.film_strip_sprites = {}
    editor.film_strip_scroll_offset = 0
    editor.max_visible_strips = 2

    # -- Film strip drag state --
    editor.is_dragging_film_strips = False
    editor.film_strip_drag_start_y = None
    editor.film_strip_drag_start_offset = None

    # -- Animated sprite --
    editor.animated_sprite = mocker.Mock()

    # -- Selection state --
    editor.selected_animation = 'default'
    editor.selected_frame = 0
    editor.selected_frame_visible = True

    # -- Frame operations manager (extracted subsystem) --
    from bitmappy.frame_operations import FrameOperationManager

    editor._frame_operations = FrameOperationManager(editor)

    # -- Screen --
    editor.screen = pygame.display.get_surface()

    # -- All sprites --
    editor.all_sprites = []

    # -- Scene manager --
    editor.scene_manager = mocker.Mock()

    # -- Next scene --
    editor.next_scene = None

    # -- Slider manager (extracted subsystem) --
    slider_manager = SliderManager.__new__(SliderManager)
    slider_manager.editor = editor
    slider_manager.log = editor.log
    slider_manager.alpha_label = None
    slider_manager.red_label = None
    slider_manager.green_label = None
    slider_manager.blue_label = None
    slider_manager.alpha_slider_bbox = mocker.Mock()
    slider_manager.alpha_slider_bbox.visible = False
    slider_manager.red_slider_bbox = mocker.Mock()
    slider_manager.red_slider_bbox.visible = False
    slider_manager.green_slider_bbox = mocker.Mock()
    slider_manager.green_slider_bbox.visible = False
    slider_manager.blue_slider_bbox = mocker.Mock()
    slider_manager.blue_slider_bbox.visible = False
    editor._slider_manager = slider_manager

    # -- Film strip coordinator (extracted subsystem) --
    from bitmappy.film_strip_coordinator import FilmStripCoordinator

    editor.film_strip_coordinator = FilmStripCoordinator(editor)

    return editor


# ===========================================================================
# 1. Menu Event Dispatch (on_menu_item_event)
# ===========================================================================


class TestOnMenuItemEvent:
    """Tests for on_menu_item_event dispatch."""

    def test_system_menu_no_name(self, mock_editor, mocker):
        """Empty menu name triggers system menu log."""
        menu_mock = mocker.Mock()
        menu_mock.name = ''
        event = _make_event(menu=menu_mock)
        mock_editor.on_menu_item_event(event)
        assert mock_editor.dirty == 1

    def test_new_dispatches_to_dialog(self, mock_editor, mocker):
        """'New' menu item dispatches to on_new_canvas_dialog_event."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'New'
        event = _make_event(menu=menu_mock)
        mocker.patch.object(mock_editor, 'on_new_canvas_dialog_event')
        mock_editor.on_menu_item_event(event)
        mock_editor.on_new_canvas_dialog_event.assert_called_once()
        assert mock_editor.dirty == 1

    def test_save_dispatches_to_dialog(self, mock_editor, mocker):
        """'Save' menu item dispatches to on_save_dialog_event."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'Save'
        event = _make_event(menu=menu_mock)
        mocker.patch.object(mock_editor, 'on_save_dialog_event')
        mock_editor.on_menu_item_event(event)
        mock_editor.on_save_dialog_event.assert_called_once()

    def test_load_dispatches_to_dialog(self, mock_editor, mocker):
        """'Load' menu item dispatches to on_load_dialog_event."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'Load'
        event = _make_event(menu=menu_mock)
        mocker.patch.object(mock_editor, 'on_load_dialog_event')
        mock_editor.on_menu_item_event(event)
        mock_editor.on_load_dialog_event.assert_called_once()

    def test_quit_calls_scene_manager_quit(self, mock_editor, mocker):
        """'Quit' menu item calls scene_manager.quit()."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'Quit'
        event = _make_event(menu=menu_mock)
        mock_editor.on_menu_item_event(event)
        mock_editor.scene_manager.quit.assert_called_once()

    def test_unhandled_menu_item_logs(self, mock_editor, mocker):
        """Unknown menu items are logged but don't crash."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'UnknownItem'
        event = _make_event(menu=menu_mock)
        mock_editor.on_menu_item_event(event)
        assert mock_editor.dirty == 1


# ===========================================================================
# 2. Canvas reset / New file helpers
# ===========================================================================


class TestResetCanvasForNewFile:
    """Tests for _reset_canvas_for_new_file."""

    def test_resets_dimensions_and_pixels(self, mock_editor):
        """Dimensions and pixel arrays are reset correctly."""
        mock_editor._reset_canvas_for_new_file(16, 16, 20)
        assert mock_editor.canvas.pixels_across == 16
        assert mock_editor.canvas.pixels_tall == 16
        assert mock_editor.canvas.pixel_width == 20
        assert mock_editor.canvas.pixel_height == 20
        assert len(mock_editor.canvas.pixels) == 256
        assert all(p == TRANSPARENCY_KEY_COLOR for p in mock_editor.canvas.pixels)

    def test_ends_the_pan_in_progress(self, mock_editor):
        """Ends the old canvas's pan gesture."""
        mock_editor._reset_canvas_for_new_file(8, 8, 10)
        mock_editor.canvas.end_panning.assert_called_once()


class TestOnNewFileEvent:
    """Tests for on_new_file_event."""

    def test_creates_canvas_with_valid_dimensions(self, mock_editor, mocker):
        """Valid dimension string creates a new canvas."""
        mocker.patch.object(mock_editor, '_reset_canvas_for_new_file')
        mocker.patch.object(mock_editor, '_create_fresh_animated_sprite')
        mocker.patch.object(mock_editor.film_strip_coordinator, 'clear_film_strips_for_new_canvas')
        mocker.patch.object(mock_editor, 'clear_ai_sprite_box')
        mocker.patch.object(mock_editor, '_update_ai_sprite_position')
        mock_editor.on_new_file_event('16x16')
        mock_editor._reset_canvas_for_new_file.assert_called_once()
        assert mock_editor.dirty == 1

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy',
        "Invalid dimensions format 'invalid': expected WxH (e.g., '32x32')",
    )
    def test_invalid_dimensions_handled(self, mock_editor, mocker):
        """Invalid dimensions don't crash."""
        mocker.patch.object(mock_editor, '_reset_canvas_for_new_file')
        mock_editor.on_new_file_event('invalid')
        assert mock_editor.dirty == 1


# ===========================================================================
# 3. Slider Events
# ===========================================================================


class TestOnSliderEvent:
    """Tests for on_slider_event."""

    def test_red_slider_updated(self, mock_editor, mocker):
        """Red slider value is updated by 'R' trigger."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'R'
        trigger.value = 200
        event = _make_event()
        mock_editor.on_slider_event(event, trigger)
        assert mock_editor.red_slider.value == 200

    def test_green_slider_updated(self, mock_editor, mocker):
        """Green slider value is updated by 'G' trigger."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'G'
        trigger.value = 150
        event = _make_event()
        mock_editor.on_slider_event(event, trigger)
        assert mock_editor.green_slider.value == 150

    def test_blue_slider_updated(self, mock_editor, mocker):
        """Blue slider value is updated by 'B' trigger."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'B'
        trigger.value = 100
        event = _make_event()
        mock_editor.on_slider_event(event, trigger)
        assert mock_editor.blue_slider.value == 100

    def test_alpha_slider_updated(self, mock_editor, mocker):
        """Alpha slider value is updated by 'A' trigger."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'A'
        trigger.value = 128
        event = _make_event()
        mock_editor.on_slider_event(event, trigger)
        assert mock_editor.alpha_slider.value == 128

    def test_clamps_below_min(self, mock_editor, mocker):
        """Values below 0 are clamped to MIN_COLOR_VALUE."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'R'
        trigger.value = -5
        event = _make_event()
        mock_editor.on_slider_event(event, trigger)
        assert mock_editor.red_slider.value == 0

    def test_clamps_above_max(self, mock_editor, mocker):
        """Values above 255 are clamped to MAX_COLOR_VALUE."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'R'
        trigger.value = 300
        event = _make_event()
        mock_editor.on_slider_event(event, trigger)
        assert mock_editor.red_slider.value == 255

    def test_updates_color_well_and_canvas(self, mock_editor, mocker):
        """Slider event updates color well and canvas active color."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'R'
        trigger.value = 200
        event = _make_event()
        mock_editor.on_slider_event(event, trigger)
        assert mock_editor.color_well.active_color == (200, 64, 32, 255)
        assert mock_editor.canvas.active_color == (200, 64, 32, 255)


# ===========================================================================
# 4. On Tab Change Event
# ===========================================================================


class TestOnTabChangeEvent:
    """Tests for on_tab_change_event."""

    def test_stores_format_and_updates_text(self, mock_editor, mocker):
        """Tab change stores the format and updates slider text."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        mock_editor.on_tab_change_event('%X')
        assert mock_editor.slider_input_format == '%X'
        mock_editor._slider_manager._update_slider_text_format.assert_called_once_with('%X')


# ===========================================================================
# 5. Mouse Handlers
# ===========================================================================


class TestOnLeftMouseButtonDownEvent:
    """Tests for on_left_mouse_button_down_event."""

    def test_deactivates_slider_text_boxes(self, mock_editor, mocker):
        """Clicking outside sliders deactivates slider text boxes."""
        mocker.patch.object(mock_editor, 'sprites_at_position', return_value=[])
        mocker.patch.object(mock_editor._slider_manager, 'detect_clicked_slider', return_value=None)
        mocker.patch.object(mock_editor._slider_manager, 'commit_slider_text_boxes')
        mocker.patch.object(
            mock_editor.film_strip_coordinator,
            'is_mouse_in_film_strip_area',
            return_value=False,
        )
        event = _make_event(pos=(400, 300))
        mock_editor.on_left_mouse_button_down_event(event)
        mock_editor._slider_manager.commit_slider_text_boxes.assert_called_once_with(
            event=event, clicked_slider=None
        )

    def test_starts_film_strip_drag(self, mock_editor, mocker):
        """Clicking in film strip area starts drag scrolling."""
        mocker.patch.object(mock_editor, 'sprites_at_position', return_value=[])
        mocker.patch.object(mock_editor._slider_manager, 'detect_clicked_slider', return_value=None)
        mocker.patch.object(mock_editor._slider_manager, 'commit_slider_text_boxes')
        mocker.patch.object(
            mock_editor.film_strip_coordinator,
            'is_mouse_in_film_strip_area',
            return_value=True,
        )
        event = _make_event(pos=(500, 200))
        mock_editor.on_left_mouse_button_down_event(event)
        assert mock_editor.is_dragging_film_strips is True
        assert mock_editor.film_strip_drag_start_y == 200

    def test_scroll_arrow_up_navigates(self, mock_editor, mocker):
        """Clicking visible up scroll arrow navigates to previous animation."""
        arrow = mocker.Mock()
        arrow.direction = 'up'
        arrow.visible = True
        mocker.patch.object(mock_editor, 'sprites_at_position', return_value=[arrow])
        mocker.patch.object(mock_editor.film_strip_coordinator, 'scroll_to_current_animation')
        mocker.patch.object(
            mock_editor.film_strip_coordinator,
            'update_film_strips_for_animated_sprite_update',
        )
        event = _make_event(pos=(500, 50))
        mock_editor.on_left_mouse_button_down_event(event)
        mock_editor.canvas.previous_animation.assert_called_once()


class TestOnLeftMouseButtonUpEvent:
    """Tests for on_left_mouse_button_up_event."""

    def test_stops_film_strip_drag(self, mock_editor, mocker):
        """Mouse up stops film strip drag scrolling."""
        mock_editor.is_dragging_film_strips = True
        mock_editor.film_strip_drag_start_y = 200
        mock_editor.film_strip_drag_start_offset = 0
        mocker.patch.object(mock_editor, 'sprites_at_position', return_value=[])
        event = _make_event(pos=(500, 250))
        mock_editor.on_left_mouse_button_up_event(event)
        assert mock_editor.is_dragging_film_strips is False
        assert mock_editor.film_strip_drag_start_y is None

    def test_delegates_to_sprites(self, mock_editor, mocker):
        """Mouse up event is forwarded to sprites at position."""
        sprite_mock = mocker.Mock()
        mocker.patch.object(mock_editor, 'sprites_at_position', return_value=[sprite_mock])
        event = _make_event(pos=(100, 100))
        mock_editor.on_left_mouse_button_up_event(event)
        sprite_mock.on_left_mouse_button_up_event.assert_called_once_with(event)


class TestOnLeftMouseDragEvent:
    """Tests for on_left_mouse_drag_event."""

    def test_film_strip_drag_scroll(self, mock_editor, mocker):
        """Drag during film strip scroll calls handler."""
        mock_editor.is_dragging_film_strips = True
        mocker.patch.object(mock_editor.film_strip_coordinator, 'handle_film_strip_drag_scroll')
        event = _make_event(pos=(500, 250))
        trigger = mocker.Mock()
        mock_editor.on_left_mouse_drag_event(event, trigger)
        mock_editor.film_strip_coordinator.handle_film_strip_drag_scroll.assert_called_once_with(
            250,
        )

    def test_canvas_drag_bypasses_sprite_iteration(self, mock_editor, mocker):
        """Drag on canvas skips expensive sprite iteration."""
        mock_editor.is_dragging_film_strips = False
        mock_editor.canvas.rect = pygame.Rect(0, 24, 320, 320)
        event = _make_event(pos=(100, 100))
        trigger = mocker.Mock()
        mock_editor.on_left_mouse_drag_event(event, trigger)
        mock_editor.canvas.on_left_mouse_drag_event.assert_called_once_with(event, trigger)


class TestOnMouseMotionEvent:
    """Tests for on_mouse_motion_event."""

    def test_updates_slider_hover_effects(self, mock_editor, mocker):
        """Mouse motion updates slider hover effects."""
        mocker.patch.object(mock_editor._slider_manager, 'update_slider_hover_effects')
        mock_editor.all_sprites = []
        event = _make_event(pos=(400, 300))
        mock_editor.on_mouse_motion_event(event)
        mock_editor._slider_manager.update_slider_hover_effects.assert_called_once_with((400, 300))


class TestOnMouseButtonUpEvent:
    """Tests for on_mouse_button_up_event."""

    def test_submits_pixel_changes(self, mock_editor, mocker):
        """Mouse button up submits pixel changes and resets drag flag."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.rect = pygame.Rect(0, 0, 10, 10)
        mock_editor.all_sprites = []
        mocker.patch.object(
            mock_editor._frame_operations,
            'submit_pixel_changes_if_ready',
        )
        event = _make_event(pos=(400, 300))
        mock_editor.on_mouse_button_up_event(event)
        mock_editor._frame_operations.submit_pixel_changes_if_ready.assert_called_once()
        assert mock_editor._is_drag_operation is False

    def test_releases_stuck_sliders(self, mock_editor, mocker):
        """Mouse button up releases sliders that are in dragging state."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.rect = pygame.Rect(0, 0, 10, 10)
        mock_editor.all_sprites = []
        mock_editor.red_slider.dragging = True
        mock_editor.green_slider.dragging = True
        mock_editor.blue_slider.dragging = True
        mocker.patch.object(
            mock_editor._frame_operations,
            'submit_pixel_changes_if_ready',
        )
        event = _make_event(pos=(400, 300))
        mock_editor.on_mouse_button_up_event(event)
        assert mock_editor.red_slider.dragging is False
        assert mock_editor.green_slider.dragging is False
        assert mock_editor.blue_slider.dragging is False


# ===========================================================================
# 6. Keyboard Handlers
# ===========================================================================


class TestOnKeyDownEvent:
    """Tests for on_key_down_event."""

    def test_debug_text_active_handles_input(self, mock_editor, mocker):
        """When debug text is active, key events route to it."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.is_active = True
        event = mocker.Mock()
        event.key = pygame.K_a
        result = mock_editor.on_key_down_event(event)
        mock_editor.debug_text.on_key_down_event.assert_called_once_with(event)
        assert result is None

    def test_slider_text_input_handled(self, mock_editor, mocker):
        """When slider text is active, key events route to slider."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.is_active = False
        mocker.patch.object(
            mock_editor._slider_manager,
            'handle_slider_text_input',
            return_value=None,
        )
        event = mocker.Mock()
        event.key = pygame.K_a
        result = mock_editor.on_key_down_event(event)
        assert result is None

    def test_film_strip_text_input_handled(self, mock_editor, mocker):
        """When film strip text is active, key events route to film strip."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.is_active = False
        mocker.patch.object(
            mock_editor._slider_manager,
            'handle_slider_text_input',
            return_value=False,
        )
        mocker.patch.object(mock_editor, '_handle_film_strip_text_input', return_value=None)
        event = mocker.Mock()
        event.key = pygame.K_a
        result = mock_editor.on_key_down_event(event)
        assert result is None

    def test_onion_skinning_toggle(self, mock_editor, mocker):
        """O key toggles onion skinning; the canvas's next update redraws it without the layer.

        O only asks for the repaint (marks the canvas): its update() makes it, once a frame.
        """
        from bitmappy import onion_skinning

        # The test's own manager (fresh: the conftest resets it), so the toggle does not leak
        onion_manager = onion_skinning.get_onion_skinning_manager()
        canvas = _make_two_frame_canvas(
            first_frame_color=TRANSPARENCY_KEY_COLOR,
            second_frame_color=(255, 255, 255, 255),
        )
        onion_manager.toggle_frame_onion_skinning('idle', 1)
        # Onion skinning starts off: on here, as a first O leaves it, so this O turns it off
        onion_manager.toggle_global_onion_skinning()
        canvas.force_redraw()
        checkerboard_colors = {CHECKERBOARD_LIGHT, CHECKERBOARD_DARK}
        # Frame 0 is transparent (the key), so frame 1 shows through as an onion layer
        onion_rgb = tuple(canvas.image.get_at((5, 5)))[:3]
        assert onion_rgb not in checkerboard_colors
        mock_editor.canvas = canvas
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.is_active = False
        mocker.patch.object(
            mock_editor._slider_manager,
            'handle_slider_text_input',
            return_value=False,
        )
        mocker.patch.object(mock_editor, '_handle_film_strip_text_input', return_value=False)
        event = mocker.Mock()
        event.key = pygame.K_o
        # Drawn already: nothing is marked until O asks for the repaint
        canvas.dirty = 0

        result = mock_editor.on_key_down_event(event)

        assert result is None
        assert onion_manager.is_global_onion_skinning_enabled() is False
        assert canvas.dirty == 1
        canvas.update()
        # Redrawn without the onion layer: only the checkerboard remains
        assert tuple(canvas.image.get_at((5, 5)))[:3] in checkerboard_colors

    def test_ctrl_z_calls_undo(self, mock_editor, mocker):
        """Ctrl+Z triggers undo."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.is_active = False
        mocker.patch.object(
            mock_editor._slider_manager,
            'handle_slider_text_input',
            return_value=False,
        )
        mocker.patch.object(mock_editor, '_handle_film_strip_text_input', return_value=False)
        mocker.patch.object(mock_editor, '_handle_ctrl_key_shortcuts', return_value=True)
        event = mocker.Mock()
        event.key = pygame.K_z
        event.mod = pygame.KMOD_CTRL
        result = mock_editor.on_key_down_event(event)
        assert result is None

    def test_up_arrow_navigates_animation(self, mock_editor, mocker):
        """UP arrow navigates to previous animation."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.is_active = False
        mocker.patch.object(
            mock_editor._slider_manager,
            'handle_slider_text_input',
            return_value=False,
        )
        mocker.patch.object(mock_editor, '_handle_film_strip_text_input', return_value=False)
        mocker.patch.object(
            mock_editor._slider_manager,
            'is_any_controller_in_slider_mode',
            return_value=False,
        )
        mocker.patch.object(mock_editor, '_handle_arrow_key_navigation', return_value=True)
        event = mocker.Mock()
        event.key = pygame.K_UP
        event.mod = 0
        result = mock_editor.on_key_down_event(event)
        assert result is None

    def test_routes_to_canvas_when_no_special_handling(self, mock_editor, mocker):
        """Non-special keys route to canvas."""
        mock_editor.debug_text = mocker.Mock()
        mock_editor.debug_text.is_active = False
        mocker.patch.object(
            mock_editor._slider_manager,
            'handle_slider_text_input',
            return_value=False,
        )
        mocker.patch.object(mock_editor, '_handle_film_strip_text_input', return_value=False)
        mocker.patch.object(
            mock_editor._slider_manager,
            'is_any_controller_in_slider_mode',
            return_value=False,
        )
        mocker.patch.object(mock_editor, '_handle_arrow_key_navigation', return_value=False)
        mocker.patch.object(mock_editor, '_route_to_canvas_or_parent')
        event = mocker.Mock()
        event.key = pygame.K_x
        event.mod = 0
        mock_editor.on_key_down_event(event)
        mock_editor._route_to_canvas_or_parent.assert_called_once()


class TestOnKeyUpEvent:
    """Tests for on_key_up_event."""

    def test_non_ctrl_shift_arrow_passes_to_parent(self, mock_editor, mocker):
        """Non-Ctrl+Shift key releases pass to parent."""
        mocker.patch.object(BitmapEditorScene.__bases__[0], 'on_key_up_event', create=True)
        event = mocker.Mock()
        event.key = pygame.K_a
        event.mod = 0
        # Should not raise
        mock_editor.on_key_up_event(event)


# ===========================================================================
# 7. Ctrl Key Shortcuts
# ===========================================================================


class TestHandleCtrlKeyShortcuts:
    """Tests for _handle_ctrl_key_shortcuts."""

    def test_ctrl_z_calls_undo(self, mock_editor, mocker):
        """Ctrl+Z triggers undo."""
        mocker.patch.object(mock_editor, 'handle_undo')
        event = mocker.Mock()
        event.key = pygame.K_z
        result = mock_editor._handle_ctrl_key_shortcuts(event, pygame.KMOD_CTRL)
        assert result is True
        mock_editor.handle_undo.assert_called_once()

    def test_ctrl_shift_z_calls_redo(self, mock_editor, mocker):
        """Ctrl+Shift+Z triggers redo."""
        mocker.patch.object(mock_editor, 'handle_redo')
        event = mocker.Mock()
        event.key = pygame.K_z
        result = mock_editor._handle_ctrl_key_shortcuts(event, pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
        assert result is True
        mock_editor.handle_redo.assert_called_once()

    def test_ctrl_y_calls_redo(self, mock_editor, mocker):
        """Ctrl+Y triggers redo."""
        mocker.patch.object(mock_editor, 'handle_redo')
        event = mocker.Mock()
        event.key = pygame.K_y
        result = mock_editor._handle_ctrl_key_shortcuts(event, pygame.KMOD_CTRL)
        assert result is True
        mock_editor.handle_redo.assert_called_once()

    def test_ctrl_c_calls_copy_frame(self, mock_editor, mocker):
        """Ctrl+C triggers copy frame."""
        mocker.patch.object(
            mock_editor._frame_operations,
            'handle_copy_frame',
        )
        event = mocker.Mock()
        event.key = pygame.K_c
        result = mock_editor._handle_ctrl_key_shortcuts(event, pygame.KMOD_CTRL)
        assert result is True
        mock_editor._frame_operations.handle_copy_frame.assert_called_once()

    def test_ctrl_v_calls_paste_frame(self, mock_editor, mocker):
        """Ctrl+V triggers paste frame."""
        mocker.patch.object(
            mock_editor._frame_operations,
            'handle_paste_frame',
        )
        event = mocker.Mock()
        event.key = pygame.K_v
        result = mock_editor._handle_ctrl_key_shortcuts(event, pygame.KMOD_CTRL)
        assert result is True
        mock_editor._frame_operations.handle_paste_frame.assert_called_once()

    def test_ctrl_shift_arrow_handles_panning(self, mock_editor, mocker):
        """Ctrl+Shift+Arrow keys trigger canvas panning."""
        mocker.patch.object(
            mock_editor._frame_operations,
            'handle_canvas_panning',
        )
        event = mocker.Mock()
        event.key = pygame.K_LEFT
        result = mock_editor._handle_ctrl_key_shortcuts(
            event,
            pygame.KMOD_CTRL | pygame.KMOD_SHIFT,
        )
        assert result is True
        mock_editor._frame_operations.handle_canvas_panning.assert_called_once_with(
            delta_x=-1,
            delta_y=0,
        )

    def test_no_ctrl_returns_false(self, mock_editor, mocker):
        """Without Ctrl modifier, returns False."""
        event = mocker.Mock()
        event.key = pygame.K_z
        result = mock_editor._handle_ctrl_key_shortcuts(event, 0)
        assert result is False

    def test_unhandled_ctrl_key_returns_false(self, mock_editor, mocker):
        """Ctrl + unhandled key returns False."""
        event = mocker.Mock()
        event.key = pygame.K_q
        result = mock_editor._handle_ctrl_key_shortcuts(event, pygame.KMOD_CTRL)
        assert result is False


# ===========================================================================
# 8. Arrow Key Navigation
# ===========================================================================


class TestHandleArrowKeyNavigation:
    """Tests for _handle_arrow_key_navigation."""

    def test_up_arrow_previous_animation(self, mock_editor, mocker):
        """UP arrow navigates to previous animation."""
        mocker.patch.object(mock_editor.film_strip_coordinator, 'scroll_to_current_animation')
        event = mocker.Mock()
        event.key = pygame.K_UP
        result = mock_editor._handle_arrow_key_navigation(event)
        assert result is True
        mock_editor.canvas.previous_animation.assert_called_once()

    def test_down_arrow_next_animation(self, mock_editor, mocker):
        """DOWN arrow navigates to next animation."""
        mocker.patch.object(mock_editor.film_strip_coordinator, 'scroll_to_current_animation')
        event = mocker.Mock()
        event.key = pygame.K_DOWN
        result = mock_editor._handle_arrow_key_navigation(event)
        assert result is True
        mock_editor.canvas.next_animation.assert_called_once()

    def test_other_key_returns_false(self, mock_editor, mocker):
        """Non-arrow keys return False."""
        event = mocker.Mock()
        event.key = pygame.K_a
        result = mock_editor._handle_arrow_key_navigation(event)
        assert result is False

    def test_no_canvas_skips(self, mock_editor, mocker):
        """UP arrow with no canvas doesn't crash."""
        mock_editor.canvas = None
        event = mocker.Mock()
        event.key = pygame.K_UP
        result = mock_editor._handle_arrow_key_navigation(event)
        assert result is True


# ===========================================================================
# 9. Route to Canvas or Parent
# ===========================================================================


class TestRouteToCanvasOrParent:
    """Tests for _route_to_canvas_or_parent."""

    def test_routes_to_canvas_keyboard_handler(self, mock_editor, mocker):
        """Routes to canvas handle_keyboard_event."""
        mock_editor.canvas.handle_keyboard_event = mocker.Mock()
        event = mocker.Mock()
        event.key = pygame.K_a
        mock_editor._route_to_canvas_or_parent(event)
        mock_editor.canvas.handle_keyboard_event.assert_called_once_with(pygame.K_a)

    def test_editing_film_strip_returns_early(self, mock_editor, mocker):
        """Film strip in editing mode blocks canvas routing."""
        strip = mocker.Mock()
        strip.editing_animation = True
        mock_editor.film_strips = {'default': strip}
        event = mocker.Mock()
        event.key = pygame.K_a
        mock_editor._route_to_canvas_or_parent(event)
        assert not mock_editor.canvas.handle_keyboard_event.called


# ===========================================================================
# 10. Undo / Redo Handlers
# ===========================================================================


class TestHandleUndo:
    """Tests for handle_undo."""

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'manager not initialized')
    def test_no_manager_warns(self, mock_editor):
        """Warns when no undo_redo_manager exists."""
        del mock_editor.undo_redo_manager
        # Should not raise
        mock_editor.handle_undo()

    def test_frame_specific_undo(self, mock_editor):
        """Frame-specific undo is attempted first."""
        mock_editor.undo_redo_manager.can_undo_frame.return_value = True
        mock_editor.undo_redo_manager.undo_frame.return_value = True
        mock_editor.handle_undo()
        mock_editor.undo_redo_manager.undo_frame.assert_called_once_with('default', 0)

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'No frame-specific undo operations available'
    )
    def test_falls_back_to_global_undo(self, mock_editor, mocker):
        """Falls back to global undo when frame-specific is unavailable."""
        mock_editor.undo_redo_manager.can_undo_frame.return_value = False
        mock_editor.undo_redo_manager.can_undo.return_value = True
        mock_editor.undo_redo_manager.undo.return_value = True
        mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')
        mock_editor.handle_undo()
        mock_editor.undo_redo_manager.undo.assert_called_once()
        mock_editor._synchronize_canvas_state_after_undo.assert_called_once()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'No frame-specific undo operations available'
    )
    def test_no_operations_to_undo(self, mock_editor):
        """No undo when nothing is available."""
        mock_editor.undo_redo_manager.can_undo_frame.return_value = False
        mock_editor.undo_redo_manager.can_undo.return_value = False
        mock_editor.handle_undo()
        mock_editor.undo_redo_manager.undo.assert_not_called()


class TestHandleRedo:
    """Tests for handle_redo."""

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'manager not initialized')
    def test_no_manager_warns(self, mock_editor):
        """Warns when no undo_redo_manager exists."""
        del mock_editor.undo_redo_manager
        mock_editor.handle_redo()

    def test_frame_specific_redo(self, mock_editor):
        """Frame-specific redo is attempted first."""
        mock_editor.undo_redo_manager.can_redo_frame.return_value = True
        mock_editor.undo_redo_manager.redo_frame.return_value = True
        mock_editor.handle_redo()
        mock_editor.undo_redo_manager.redo_frame.assert_called_once_with('default', 0)

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'No frame-specific redo operations available'
    )
    def test_falls_back_to_global_redo(self, mock_editor, mocker):
        """Falls back to global redo when frame-specific is unavailable."""
        mock_editor.undo_redo_manager.can_redo_frame.return_value = False
        mock_editor.undo_redo_manager.can_redo.return_value = True
        mock_editor.undo_redo_manager.redo.return_value = True
        mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')
        mock_editor.handle_redo()
        mock_editor.undo_redo_manager.redo.assert_called_once()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'No frame-specific redo operations available'
    )
    def test_no_operations_to_redo(self, mock_editor):
        """No redo when nothing is available."""
        mock_editor.undo_redo_manager.can_redo_frame.return_value = False
        mock_editor.undo_redo_manager.can_redo.return_value = False
        mock_editor.handle_redo()
        mock_editor.undo_redo_manager.redo.assert_not_called()


# ===========================================================================
# 12. Copy / Paste Frame
# ===========================================================================


class TestHandleCopyFrame:
    """Tests for FrameOperationManager.handle_copy_frame."""

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.frame_operations', 'No canvas available for frame copying'
    )
    def test_no_canvas_warns(self, mock_editor):
        """No canvas doesn't crash."""
        mock_editor.canvas = None
        mock_editor._frame_operations.handle_copy_frame()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.frame_operations', 'No frame selected for copying'
    )
    def test_no_selected_animation_warns(self, mock_editor):
        """No selected animation warns."""
        del mock_editor.selected_animation
        mock_editor._frame_operations.handle_copy_frame()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.frame_operations',
        'No animation or frame selected for copying',
    )
    def test_none_animation_warns(self, mock_editor):
        """None animation warns."""
        mock_editor.selected_animation = None
        mock_editor._frame_operations.handle_copy_frame()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.frame_operations',
        "Animation 'nonexistent' not found for copying",
    )
    def test_animation_not_found_warns(self, mock_editor):
        """Animation not in sprite warns."""
        mock_editor.selected_animation = 'nonexistent'
        mock_editor._frame_operations.handle_copy_frame()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.frame_operations',
        "Frame 99 not found in animation 'default",
    )
    def test_frame_out_of_range_warns(self, mock_editor):
        """Frame index out of range warns."""
        mock_editor.selected_frame = 99
        mock_editor._frame_operations.handle_copy_frame()

    def test_successful_copy(self, mock_editor, mocker):
        """Successful copy stores frame data in clipboard."""
        frame_obj = mocker.Mock()
        frame_obj.get_pixel_data.return_value = [(255, 0, 0)] * 16
        frame_obj.get_size.return_value = (4, 4)
        frame_obj.duration = 1.0
        mock_editor.canvas.animated_sprite._animations = {
            'default': [frame_obj, mocker.Mock()],
        }
        mock_editor.selected_frame = 0
        mock_editor._frame_operations.handle_copy_frame()
        assert mock_editor._frame_operations._frame_clipboard is not None
        assert mock_editor._frame_operations._frame_clipboard['width'] == 4
        assert mock_editor._frame_operations._frame_clipboard['height'] == 4


class TestHandlePasteFrame:
    """Tests for FrameOperationManager.handle_paste_frame."""

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.frame_operations', 'No canvas available for frame pasting'
    )
    def test_no_canvas_warns(self, mock_editor):
        """No canvas doesn't crash."""
        mock_editor.canvas = None
        mock_editor._frame_operations.handle_paste_frame()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.frame_operations', 'No frame data in clipboard to paste'
    )
    def test_no_clipboard_warns(self, mock_editor):
        """Empty clipboard warns."""
        mock_editor._frame_operations._frame_clipboard = None
        mock_editor._frame_operations.handle_paste_frame()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.frame_operations',
        'Cannot paste frame: dimension mismatch (clipboard: 4x4, target: 8x8)',
    )
    def test_dimension_mismatch_warns(self, mock_editor, mocker):
        """Mismatched dimensions prevent paste."""
        mock_editor._frame_operations._frame_clipboard = {
            'pixels': [(255, 0, 0)] * 16,
            'width': 4,
            'height': 4,
            'duration': 1.0,
            'animation': 'default',
            'frame': 0,
        }
        frame_obj = mocker.Mock()
        frame_obj.get_size.return_value = (8, 8)  # Different size
        frame_obj.get_pixel_data.return_value = [(0, 0, 0)] * 64
        mock_editor.canvas.animated_sprite._animations = {
            'default': [frame_obj],
        }
        mock_editor._frame_operations.handle_paste_frame()
        # Should not crash, paste not applied due to mismatch


# ===========================================================================
# 13. Slider Text Input
# ===========================================================================


class TestHandleSliderTextInput:
    """Tests for SliderManager.handle_slider_text_input."""

    def test_active_slider_handles_event(self, mock_editor, mocker):
        """Active slider text box handles key event."""
        mock_editor.red_slider.text_sprite = mocker.Mock()
        mock_editor.red_slider.text_sprite.is_active = True
        event = mocker.Mock()
        event.key = pygame.K_a
        result = mock_editor._slider_manager.handle_slider_text_input(event)
        assert result is None
        mock_editor.red_slider.text_sprite.on_key_down_event.assert_called_once()

    def test_escape_in_slider_returns_true(self, mock_editor, mocker):
        """Escape key in active slider returns True."""
        mock_editor.red_slider.text_sprite = mocker.Mock()
        mock_editor.red_slider.text_sprite.is_active = True
        event = mocker.Mock()
        event.key = pygame.K_ESCAPE
        result = mock_editor._slider_manager.handle_slider_text_input(event)
        assert result is True

    def test_no_active_slider_returns_false(self, mock_editor, mocker):
        """No active slider text box returns False."""
        for slider in mock_editor._slider_manager.channel_sliders():
            slider.text_sprite.is_active = False
        result = mock_editor._slider_manager.handle_slider_text_input(mocker.Mock())
        assert result is False


# ===========================================================================
# 14. Film Strip Text Input
# ===========================================================================


class TestHandleFilmStripTextInput:
    """Tests for _handle_film_strip_text_input."""

    def test_no_film_strips_returns_false(self, mock_editor, mocker):
        """No film_strips attribute returns False."""
        del mock_editor.film_strips
        result = mock_editor._handle_film_strip_text_input(mocker.Mock())
        assert result is False

    def test_editing_strip_handles_event(self, mock_editor, mocker):
        """Film strip in editing mode handles keyboard input."""
        strip = mocker.Mock()
        strip.editing_animation = True
        strip.handle_keyboard_input.return_value = True
        mock_editor.film_strips = {'default': strip}
        event = mocker.Mock()
        event.key = pygame.K_a
        result = mock_editor._handle_film_strip_text_input(event)
        assert result is None

    def test_escape_in_film_strip_returns_true(self, mock_editor, mocker):
        """Escape key in editing film strip returns True."""
        strip = mocker.Mock()
        strip.editing_animation = True
        strip.handle_keyboard_input.return_value = True
        mock_editor.film_strips = {'default': strip}
        event = mocker.Mock()
        event.key = pygame.K_ESCAPE
        result = mock_editor._handle_film_strip_text_input(event)
        assert result is True


# ===========================================================================
# 15. Controller Handlers
# ===========================================================================


class TestOnControllerButtonDownEvent:
    """Tests for on_controller_button_down_event."""

    def test_no_controller_info_returns(self, mock_editor, mocker):
        """No controller info for instance_id returns early."""
        mock_editor.multi_controller_manager.get_controller_info.return_value = None
        event = mocker.Mock()
        event.instance_id = 42
        mock_editor.on_controller_button_down_event(event)
        # Should not crash

    def test_connected_controller_assigned(self, mock_editor, mocker):
        """Connected controller gets assigned on first press."""
        controller_info = mocker.Mock()
        controller_info.status.value = 'connected'
        mock_editor.multi_controller_manager.get_controller_info.return_value = controller_info
        mock_editor.multi_controller_manager.assign_controller.return_value = 0
        mock_editor.multi_controller_manager.get_controller_id.return_value = 0
        mock_strategy = mocker.Mock()
        mock_editor.mode_switcher.get_strategy.return_value = mock_strategy
        event = mocker.Mock()
        event.instance_id = 42
        event.button = pygame.CONTROLLER_BUTTON_A
        mock_editor.on_controller_button_down_event(event)
        assert 0 in mock_editor.controller_selections

    def test_canvas_mode_dispatches_to_strategy(self, mock_editor, mocker):
        """Canvas mode dispatches to strategy's handle_button_down."""
        controller_info = mocker.Mock()
        controller_info.status.value = 'active'
        mock_editor.multi_controller_manager.get_controller_info.return_value = controller_info
        mock_editor.multi_controller_manager.get_controller_id.return_value = 0
        mock_strategy = mocker.Mock()
        mock_editor.mode_switcher.get_strategy.return_value = mock_strategy
        event = mocker.Mock()
        event.instance_id = 42
        event.button = pygame.CONTROLLER_BUTTON_A
        mock_editor.on_controller_button_down_event(event)
        mock_strategy.handle_button_down.assert_called_once_with(
            0,
            pygame.CONTROLLER_BUTTON_A,
        )

    def test_slider_mode_dispatches_to_strategy(self, mock_editor, mocker):
        """Slider mode dispatches to strategy's handle_button_down."""
        controller_info = mocker.Mock()
        controller_info.status.value = 'active'
        mock_editor.multi_controller_manager.get_controller_info.return_value = controller_info
        mock_editor.multi_controller_manager.get_controller_id.return_value = 0
        mock_strategy = mocker.Mock()
        mock_editor.mode_switcher.get_strategy.return_value = mock_strategy
        event = mocker.Mock()
        event.instance_id = 42
        event.button = pygame.CONTROLLER_BUTTON_DPAD_LEFT
        mock_editor.on_controller_button_down_event(event)
        mock_strategy.handle_button_down.assert_called_once_with(
            0,
            pygame.CONTROLLER_BUTTON_DPAD_LEFT,
        )


class TestHandleFilmStripButtonPress:
    """Tests for FilmStripModeStrategy.handle_button_down."""

    @pytest.fixture
    def film_strip_strategy(self, mock_editor):
        """Create a FilmStripModeStrategy bound to the mock controller handler."""
        from bitmappy.controllers.strategies import FilmStripModeStrategy

        return FilmStripModeStrategy(mock_editor.controller_handler)

    def test_a_button_selects_frame(self, mock_editor, mocker, film_strip_strategy):
        """A button calls multi_controller_select_current_frame."""
        mocker.patch.object(
            mock_editor.controller_handler.film_strip, 'multi_controller_select_current_frame'
        )
        film_strip_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_A)
        mock_editor.controller_handler.film_strip.multi_controller_select_current_frame.assert_called_once_with(
            0,
        )

    def test_b_button_calls_undo(self, mock_editor, mocker, film_strip_strategy):
        """B button calls handle_undo."""
        mocker.patch.object(mock_editor, 'handle_undo')
        film_strip_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_B)
        mock_editor.handle_undo.assert_called_once()

    def test_x_button_redo_when_visible(self, mock_editor, mocker, film_strip_strategy):
        """X button calls redo when selected frame is visible."""
        mocker.patch.object(mock_editor, 'handle_redo')
        mock_editor.selected_frame_visible = True
        film_strip_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_X)
        mock_editor.handle_redo.assert_called_once()

    def test_x_button_disabled_when_hidden(self, mock_editor, mocker, film_strip_strategy):
        """X button is disabled when selected frame is hidden."""
        mocker.patch.object(mock_editor, 'handle_redo')
        mock_editor.selected_frame_visible = False
        film_strip_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_X)
        mock_editor.handle_redo.assert_not_called()

    def test_dpad_left_previous_frame(self, mock_editor, mocker, film_strip_strategy):
        """D-pad left calls previous frame."""
        mocker.patch.object(
            mock_editor.controller_handler.film_strip, 'multi_controller_previous_frame'
        )
        film_strip_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_LEFT)
        mock_editor.controller_handler.film_strip.multi_controller_previous_frame.assert_called_once_with(
            0
        )

    def test_dpad_right_next_frame(self, mock_editor, mocker, film_strip_strategy):
        """D-pad right calls next frame."""
        mocker.patch.object(
            mock_editor.controller_handler.film_strip, 'multi_controller_next_frame'
        )
        film_strip_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_RIGHT)
        mock_editor.controller_handler.film_strip.multi_controller_next_frame.assert_called_once_with(
            0
        )

    def test_unhandled_button_no_crash(self, film_strip_strategy):
        """Unhandled button doesn't crash."""
        film_strip_strategy.handle_button_down(0, 999)


class TestHandleCanvasButtonPress:
    """Tests for CanvasModeStrategy.handle_button_down."""

    @pytest.fixture
    def canvas_strategy(self, mock_editor):
        """Create a CanvasModeStrategy bound to the mock controller handler."""
        from bitmappy.controllers.strategies import CanvasModeStrategy

        return CanvasModeStrategy(mock_editor.controller_handler)

    def test_a_button_calls_handler(self, mock_editor, mocker, canvas_strategy):
        """A button dispatches to canvas A handler."""
        mocker.patch.object(canvas_strategy, '_handle_a_button')
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_A)
        canvas_strategy._handle_a_button.assert_called_once_with(0)

    def test_b_button_calls_undo(self, mock_editor, mocker, canvas_strategy):
        """B button calls undo."""
        mocker.patch.object(mock_editor, 'handle_undo')
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_B)
        mock_editor.handle_undo.assert_called_once()

    def test_y_button_calls_handler(self, mock_editor, mocker, canvas_strategy):
        """Y button dispatches to canvas Y handler."""
        mocker.patch.object(canvas_strategy, '_handle_y_button')
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_Y)
        canvas_strategy._handle_y_button.assert_called_once_with(0)

    def test_x_button_calls_handler(self, mock_editor, mocker, canvas_strategy):
        """X button dispatches to canvas X handler."""
        mocker.patch.object(canvas_strategy, '_handle_x_button')
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_X)
        canvas_strategy._handle_x_button.assert_called_once_with(0)

    def test_dpad_starts_continuous_movement(self, mock_editor, mocker, canvas_strategy):
        """D-pad buttons start continuous movement."""
        mocker.patch.object(
            mock_editor.controller_handler.canvas, 'start_canvas_continuous_movement'
        )
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_LEFT)
        mock_editor.controller_handler.canvas.start_canvas_continuous_movement.assert_called_once_with(
            0,
            -1,
            0,
        )

    def test_dpad_right_starts_movement(self, mock_editor, mocker, canvas_strategy):
        """D-pad right starts rightward movement."""
        mocker.patch.object(
            mock_editor.controller_handler.canvas, 'start_canvas_continuous_movement'
        )
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_RIGHT)
        mock_editor.controller_handler.canvas.start_canvas_continuous_movement.assert_called_once_with(
            0,
            1,
            0,
        )

    def test_dpad_up_starts_movement(self, mock_editor, mocker, canvas_strategy):
        """D-pad up starts upward movement."""
        mocker.patch.object(
            mock_editor.controller_handler.canvas, 'start_canvas_continuous_movement'
        )
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_UP)
        mock_editor.controller_handler.canvas.start_canvas_continuous_movement.assert_called_once_with(
            0,
            0,
            -1,
        )

    def test_dpad_down_starts_movement(self, mock_editor, mocker, canvas_strategy):
        """D-pad down starts downward movement."""
        mocker.patch.object(
            mock_editor.controller_handler.canvas, 'start_canvas_continuous_movement'
        )
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_DOWN)
        mock_editor.controller_handler.canvas.start_canvas_continuous_movement.assert_called_once_with(
            0,
            0,
            1,
        )

    def test_left_shoulder_calls_handler(self, mock_editor, mocker, canvas_strategy):
        """Left shoulder button dispatches to shoulder handler."""
        mocker.patch.object(canvas_strategy, '_handle_shoulder_button')
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_LEFTSHOULDER)
        canvas_strategy._handle_shoulder_button.assert_called_once_with(0, is_left=True)

    def test_right_shoulder_calls_handler(self, mock_editor, mocker, canvas_strategy):
        """Right shoulder button dispatches to shoulder handler."""
        mocker.patch.object(canvas_strategy, '_handle_shoulder_button')
        canvas_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER)
        canvas_strategy._handle_shoulder_button.assert_called_once_with(0, is_left=False)


class TestHandleCanvasAButton:
    """Tests for CanvasModeStrategy._handle_a_button."""

    @pytest.fixture
    def canvas_strategy(self, mock_editor):
        """Create a CanvasModeStrategy bound to the mock controller handler."""
        from bitmappy.controllers.strategies import CanvasModeStrategy

        return CanvasModeStrategy(mock_editor.controller_handler)

    def test_disabled_when_frame_hidden(self, mock_editor, canvas_strategy):
        """A button disabled when selected frame not visible."""
        mock_editor.selected_frame_visible = False
        canvas_strategy._handle_a_button(0)
        # Should not crash, no painting occurred

    def test_starts_drag_and_paints(self, mock_editor, mocker, canvas_strategy):
        """A button starts drag and paints at position."""
        mock_editor.selected_frame_visible = True
        mock_editor.mode_switcher.get_controller_position.return_value = mocker.Mock(
            is_valid=True,
            position=(5, 5),
        )
        mocker.patch.object(mock_editor.controller_handler, 'canvas_paint_at_controller_position')
        canvas_strategy._handle_a_button(0)
        assert 0 in mock_editor.controller_handler.controller_drags
        assert mock_editor.controller_handler.controller_drags[0]['active'] is True
        mock_editor.controller_handler.canvas_paint_at_controller_position.assert_called_once_with(
            0
        )


class TestHandleCanvasXButton:
    """Tests for CanvasModeStrategy._handle_x_button."""

    @pytest.fixture
    def canvas_strategy(self, mock_editor):
        """Create a CanvasModeStrategy bound to the mock controller handler."""
        from bitmappy.controllers.strategies import CanvasModeStrategy

        return CanvasModeStrategy(mock_editor.controller_handler)

    def test_redo_when_visible(self, mock_editor, mocker, canvas_strategy):
        """X button triggers redo when frame visible."""
        mocker.patch.object(mock_editor, 'handle_redo')
        mock_editor.selected_frame_visible = True
        canvas_strategy._handle_x_button(0)
        mock_editor.handle_redo.assert_called_once()

    def test_disabled_when_hidden(self, mock_editor, mocker, canvas_strategy):
        """X button disabled when frame hidden."""
        mocker.patch.object(mock_editor, 'handle_redo')
        mock_editor.selected_frame_visible = False
        canvas_strategy._handle_x_button(0)
        mock_editor.handle_redo.assert_not_called()


class TestHandleCanvasYButton:
    """Tests for CanvasModeStrategy._handle_y_button."""

    @pytest.fixture
    def canvas_strategy(self, mock_editor):
        """Create a CanvasModeStrategy bound to the mock controller handler."""
        from bitmappy.controllers.strategies import CanvasModeStrategy

        return CanvasModeStrategy(mock_editor.controller_handler)

    def test_toggles_visibility(self, mock_editor, mocker, canvas_strategy):
        """Y button toggles selected frame visibility."""
        mocker.patch.object(
            mock_editor.controller_handler.film_strip,
            'multi_controller_toggle_selected_frame_visibility',
        )
        canvas_strategy._handle_y_button(0)
        mock_editor.controller_handler.film_strip.multi_controller_toggle_selected_frame_visibility.assert_called_once_with(
            0,
        )


class TestHandleSliderButtonPress:
    """Tests for SliderModeStrategy.handle_button_down."""

    @pytest.fixture
    def slider_strategy(self, mock_editor):
        """Create a SliderModeStrategy bound to the mock controller handler."""
        from bitmappy.controllers.strategies import SliderModeStrategy

        return SliderModeStrategy(mock_editor.controller_handler)

    def test_dpad_left_starts_decrease(self, mock_editor, mocker, slider_strategy):
        """D-pad left starts continuous decrease."""
        mocker.patch.object(
            mock_editor.controller_handler.slider, 'start_slider_continuous_adjustment'
        )
        slider_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_LEFT)
        mock_editor.controller_handler.slider.start_slider_continuous_adjustment.assert_called_once_with(
            0,
            -1,
        )

    def test_dpad_right_starts_increase(self, mock_editor, mocker, slider_strategy):
        """D-pad right starts continuous increase."""
        mocker.patch.object(
            mock_editor.controller_handler.slider, 'start_slider_continuous_adjustment'
        )
        slider_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_RIGHT)
        mock_editor.controller_handler.slider.start_slider_continuous_adjustment.assert_called_once_with(
            0,
            1,
        )

    def test_dpad_up_navigates_slider(self, mock_editor, mocker, slider_strategy):
        """D-pad up navigates to previous slider mode."""
        mocker.patch.object(mock_editor.controller_handler.slider, 'handle_slider_mode_navigation')
        slider_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_UP)
        mock_editor.controller_handler.slider.handle_slider_mode_navigation.assert_called_once_with(
            'up',
            0,
        )

    def test_dpad_down_navigates_slider(self, mock_editor, mocker, slider_strategy):
        """D-pad down navigates to next slider mode."""
        mocker.patch.object(mock_editor.controller_handler.slider, 'handle_slider_mode_navigation')
        slider_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_DPAD_DOWN)
        mock_editor.controller_handler.slider.handle_slider_mode_navigation.assert_called_once_with(
            'down',
            0,
        )

    def test_left_shoulder_starts_fast_decrease(self, mock_editor, mocker, slider_strategy):
        """Left shoulder starts continuous decrease by 8."""
        mocker.patch.object(
            mock_editor.controller_handler.slider, 'start_slider_continuous_adjustment'
        )
        slider_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_LEFTSHOULDER)
        mock_editor.controller_handler.slider.start_slider_continuous_adjustment.assert_called_once_with(
            0,
            -8,
        )

    def test_right_shoulder_starts_fast_increase(self, mock_editor, mocker, slider_strategy):
        """Right shoulder starts continuous increase by 8."""
        mocker.patch.object(
            mock_editor.controller_handler.slider, 'start_slider_continuous_adjustment'
        )
        slider_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER)
        mock_editor.controller_handler.slider.start_slider_continuous_adjustment.assert_called_once_with(
            0,
            8,
        )

    def test_a_button_no_action(self, slider_strategy):
        """A button has no action in slider mode."""
        # Should not crash
        slider_strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_A)

    def test_unhandled_button(self, slider_strategy):
        """Unhandled button in slider mode doesn't crash."""
        slider_strategy.handle_button_down(0, 999)


class TestOnControllerButtonUpEvent:
    """Tests for on_controller_button_up_event."""

    def test_no_controller_id_returns(self, mock_editor, mocker):
        """Unknown instance_id returns early."""
        mock_editor.multi_controller_manager.get_controller_id.return_value = None
        event = mocker.Mock()
        event.instance_id = 42
        event.button = pygame.CONTROLLER_BUTTON_A
        mock_editor.on_controller_button_up_event(event)

    def test_dispatches_to_strategy(self, mock_editor, mocker):
        """Button release dispatches to strategy's handle_button_up."""
        mock_editor.multi_controller_manager.get_controller_id.return_value = 0
        mock_strategy = mocker.Mock()
        mock_editor.mode_switcher.get_strategy.return_value = mock_strategy
        event = mocker.Mock()
        event.instance_id = 42
        event.button = pygame.CONTROLLER_BUTTON_DPAD_LEFT
        mock_editor.on_controller_button_up_event(event)
        mock_strategy.handle_button_up.assert_called_once_with(
            0,
            pygame.CONTROLLER_BUTTON_DPAD_LEFT,
        )

    def test_a_button_release_dispatches_to_strategy(self, mock_editor, mocker):
        """A button release dispatches to strategy's handle_button_up."""
        mock_editor.multi_controller_manager.get_controller_id.return_value = 0
        mock_strategy = mocker.Mock()
        mock_editor.mode_switcher.get_strategy.return_value = mock_strategy
        event = mocker.Mock()
        event.instance_id = 42
        event.button = pygame.CONTROLLER_BUTTON_A
        mock_editor.on_controller_button_up_event(event)
        mock_strategy.handle_button_up.assert_called_once_with(0, pygame.CONTROLLER_BUTTON_A)

    def test_no_strategy_no_crash(self, mock_editor, mocker):
        """No strategy for controller doesn't crash."""
        mock_editor.multi_controller_manager.get_controller_id.return_value = 0
        mock_editor.mode_switcher.get_strategy.return_value = None
        event = mocker.Mock()
        event.instance_id = 42
        event.button = pygame.CONTROLLER_BUTTON_A
        mock_editor.on_controller_button_up_event(event)


# ===========================================================================
# 16. Controller Drag End
# ===========================================================================


class TestHandleControllerDragEnd:
    """Tests for handle_controller_drag_end."""

    def test_no_drags_returns(self, mock_editor):
        """No controller drags returns early."""
        mock_editor.controller_handler.controller_drags = {}
        mock_editor.controller_handler.canvas.handle_controller_drag_end(0)

    def test_inactive_drag_returns(self, mock_editor):
        """Inactive drag returns early."""
        mock_editor.controller_handler.controller_drags = {0: {'active': False}}
        mock_editor.controller_handler.canvas.handle_controller_drag_end(0)

    def test_no_pixels_drawn_returns(self, mock_editor):
        """Drag with no pixels drawn doesn't submit."""
        mock_editor.mode_switcher.get_controller_position.return_value = (5, 5)
        mock_editor.controller_handler.controller_drags = {
            0: {'active': True, 'pixels_drawn': [], 'start_position': (0, 0)},
        }
        mock_editor.controller_handler.canvas.handle_controller_drag_end(0)
        assert mock_editor.controller_handler.controller_drags[0]['active'] is False

    def test_pixels_drawn_submits(self, mock_editor, mocker):
        """Drag with pixels drawn submits changes."""
        mock_editor.mode_switcher.get_controller_position.return_value = (5, 5)
        mock_editor.controller_handler.controller_drags = {
            0: {
                'active': True,
                'pixels_drawn': [
                    {'position': (1, 1), 'color': (255, 0, 0), 'old_color': (0, 0, 0)},
                ],
                'start_position': (0, 0),
            },
        }
        mocker.patch.object(
            mock_editor.controller_handler.canvas,
            '_collect_drag_pixel_changes',
            return_value=[(1, 1, (0, 0, 0), (255, 0, 0))],
        )
        mocker.patch.object(mock_editor.controller_handler.canvas, '_submit_drag_pixel_changes')
        mock_editor.controller_handler.canvas.handle_controller_drag_end(0)
        mock_editor.controller_handler.canvas._submit_drag_pixel_changes.assert_called_once()


# ===========================================================================
# 17. Controller Axis Motion
# ===========================================================================


class TestOnControllerAxisMotionEvent:
    """Tests for on_controller_axis_motion_event."""

    def test_trigger_axis_dispatches(self, mock_editor, mocker):
        """Trigger axis events dispatch to trigger handler."""
        mocker.patch.object(mock_editor.controller_handler, '_handle_trigger_axis_motion')
        event = mocker.Mock()
        event.axis = pygame.CONTROLLER_AXIS_TRIGGERLEFT
        mock_editor.on_controller_axis_motion_event(event)
        mock_editor.controller_handler._handle_trigger_axis_motion.assert_called_once_with(event)

    def test_stick_axis_returns_early(self, mock_editor, mocker):
        """Stick axis events are currently disabled and return early."""
        event = mocker.Mock()
        event.axis = pygame.CONTROLLER_AXIS_LEFTX
        # Should not raise
        mock_editor.on_controller_axis_motion_event(event)


# ===========================================================================
# 18. Film Strip Helpers
# ===========================================================================


class TestIsMouseInFilmStripArea:
    """Tests for _is_mouse_in_film_strip_area."""

    def test_no_film_strip_sprites_returns_false(self, mock_editor):
        """No film strip sprites returns False."""
        mock_editor.film_strip_sprites = {}
        assert mock_editor.film_strip_coordinator.is_mouse_in_film_strip_area((500, 200)) is False

    def test_mouse_in_sprite_returns_true(self, mock_editor, mocker):
        """Mouse inside film strip sprite returns True."""
        sprite = mocker.Mock()
        sprite.rect = pygame.Rect(400, 100, 200, 200)
        mock_editor.film_strip_sprites = {'default': sprite}
        assert mock_editor.film_strip_coordinator.is_mouse_in_film_strip_area((500, 200)) is True

    def test_mouse_outside_returns_false(self, mock_editor, mocker):
        """Mouse outside film strip sprite returns False."""
        sprite = mocker.Mock()
        sprite.rect = pygame.Rect(400, 100, 200, 200)
        mock_editor.film_strip_sprites = {'default': sprite}
        assert mock_editor.film_strip_coordinator.is_mouse_in_film_strip_area((50, 50)) is False


class TestFilmStripDragScroll:
    """Tests for _handle_film_strip_drag_scroll."""

    def test_not_dragging_returns(self, mock_editor):
        """Not dragging returns early."""
        mock_editor.is_dragging_film_strips = False
        mock_editor.film_strip_coordinator.handle_film_strip_drag_scroll(200)

    def test_no_start_y_returns(self, mock_editor):
        """No start Y returns early."""
        mock_editor.is_dragging_film_strips = True
        mock_editor.film_strip_drag_start_y = None
        mock_editor.film_strip_coordinator.handle_film_strip_drag_scroll(200)


class TestNavigateFrame:
    """Tests for _navigate_frame."""

    def test_no_canvas_returns(self, mock_editor):
        """No canvas returns early."""
        mock_editor.canvas = None
        mock_editor.film_strip_coordinator._navigate_frame(1)

    def test_no_current_animation_returns(self, mock_editor):
        """No current animation returns early."""
        mock_editor.canvas.current_animation = ''
        mock_editor.film_strip_coordinator._navigate_frame(1)

    def test_navigate_forward_wraps(self, mock_editor, mocker):
        """Navigating past last frame wraps to first."""
        mock_editor.canvas.current_animation = 'default'
        mock_editor.canvas.animated_sprite._animations = {
            'default': [mocker.Mock(), mocker.Mock()],
        }
        mock_editor.selected_frame = 1
        film_strip = mocker.Mock()
        mock_editor.film_strips = {'default': film_strip}
        mock_editor.film_strip_coordinator._navigate_frame(1)
        assert mock_editor.selected_frame == 0

    def test_navigate_backward_wraps(self, mock_editor, mocker):
        """Navigating before first frame wraps to last."""
        mock_editor.canvas.current_animation = 'default'
        mock_editor.canvas.animated_sprite._animations = {
            'default': [mocker.Mock(), mocker.Mock()],
        }
        mock_editor.selected_frame = 0
        film_strip = mocker.Mock()
        mock_editor.film_strips = {'default': film_strip}
        mock_editor.film_strip_coordinator._navigate_frame(-1)
        assert mock_editor.selected_frame == 1


class TestScrollFilmStrips:
    """Tests for scroll_film_strips_up and scroll_film_strips_down."""

    def test_scroll_up_decrements_offset(self, mock_editor, mocker):
        """Scrolling up decrements offset."""
        mock_editor.film_strip_scroll_offset = 1
        mocker.patch.object(mock_editor, 'update_film_strip_visibility')
        mock_editor.scroll_film_strips_up()
        assert mock_editor.film_strip_scroll_offset == 0

    def test_scroll_up_at_zero_stays(self, mock_editor):
        """Scrolling up at offset 0 stays at 0."""
        mock_editor.film_strip_scroll_offset = 0
        mock_editor.scroll_film_strips_up()
        assert mock_editor.film_strip_scroll_offset == 0

    def test_scroll_down_increments_offset(self, mock_editor, mocker):
        """Scrolling down increments offset when animations exceed visible."""
        mock_editor.canvas.animated_sprite._animations = {
            'anim1': [mocker.Mock()],
            'anim2': [mocker.Mock()],
            'anim3': [mocker.Mock()],
        }
        mock_editor.film_strip_scroll_offset = 0
        mock_editor.max_visible_strips = 2
        mocker.patch.object(mock_editor, 'update_film_strip_visibility')
        mock_editor.scroll_film_strips_down()
        assert mock_editor.film_strip_scroll_offset == 1


# ===========================================================================
# 19. Color Well and Slider Helpers
# ===========================================================================


class TestApplyColor:
    """Tests for apply_color."""

    def test_sets_sliders_color_well_and_canvas(self, mock_editor):
        """The sliders, the color well and the canvas all take the color."""
        mock_editor.apply_color(red=100, green=150, blue=200, alpha=128)
        assert mock_editor.red_slider.value == 100
        assert mock_editor.alpha_slider.value == 128
        assert mock_editor.color_well.active_color == (100, 150, 200, 128)
        assert mock_editor.canvas.active_color == (100, 150, 200, 128)


class TestIsAnyControllerInSliderMode:
    """Tests for SliderManager.is_any_controller_in_slider_mode."""

    def test_no_mode_switcher_returns_false(self, mock_editor):
        """No mode_switcher returns False."""
        del mock_editor.mode_switcher
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is False

    def test_no_slider_modes_returns_false(self, mock_editor, mocker):
        """No controllers in slider mode returns False."""
        mock_editor.mode_switcher.controller_modes = {0: mocker.Mock()}
        mock_editor.mode_switcher.get_controller_mode.return_value = mocker.Mock(value='canvas')
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is False

    def test_slider_mode_returns_true(self, mock_editor, mocker):
        """Controller in slider mode returns True."""
        mock_editor.mode_switcher.controller_modes = {0: mocker.Mock()}
        mock_editor.mode_switcher.get_controller_mode.return_value = mocker.Mock(value='r_slider')
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is True


# ===========================================================================
# 20. Pixel Change Helpers
# ===========================================================================


class TestGetCanvasPixelColor:
    """Tests for _get_canvas_pixel_color."""

    def test_returns_color_from_interface(self, mock_editor):
        """Returns color from canvas interface."""
        mock_editor.canvas.canvas_interface.get_pixel_at.return_value = (255, 0, 0)
        result = mock_editor.controller_handler.canvas._get_canvas_pixel_color(5, 5)
        assert result == (255, 0, 0)

    def test_returns_none_no_canvas(self, mock_editor):
        """Returns None when no canvas."""
        mock_editor.canvas = None
        result = mock_editor.controller_handler.canvas._get_canvas_pixel_color(5, 5)
        assert result is None

    def test_returns_default_on_error(self, mock_editor):
        """Returns (0,0,0) on error from canvas interface."""
        mock_editor.canvas.canvas_interface.get_pixel_at.side_effect = IndexError('out of bounds')
        result = mock_editor.controller_handler.canvas._get_canvas_pixel_color(999, 999)
        assert result == (0, 0, 0)


class TestSetCanvasPixel:
    """Tests for _set_canvas_pixel."""

    def test_sets_via_interface(self, mock_editor):
        """Sets pixel via canvas interface."""
        mock_editor.controller_handler.canvas._set_canvas_pixel(5, 5, (255, 0, 0))
        mock_editor.canvas.canvas_interface.set_pixel_at.assert_called_once_with(5, 5, (255, 0, 0))

    def test_no_canvas_no_crash(self, mock_editor):
        """No canvas doesn't crash."""
        mock_editor.canvas = None
        mock_editor.controller_handler.canvas._set_canvas_pixel(5, 5, (255, 0, 0))

    def test_fallback_sets_directly(self, mock_editor):
        """Without canvas_interface, sets pixels directly."""
        del mock_editor.canvas.canvas_interface
        mock_editor.controller_handler.canvas._set_canvas_pixel(1, 1, (255, 0, 0))
        expected_idx = 1 * 32 + 1
        assert mock_editor.canvas.pixels[expected_idx] == (255, 0, 0)
        assert mock_editor.canvas.dirty == 1


class TestBrushStrokeCommandUndoRedo:
    """Tests for BrushStrokeCommand (replaces _apply_pixel_change_for_undo_redo)."""

    def test_execute_applies_pixel(self, mock_editor):
        """Execute sets pixel via canvas interface."""
        from bitmappy.history.commands import BrushStrokeCommand
        from bitmappy.history.undo_redo import OperationType

        command = BrushStrokeCommand(
            mock_editor,
            [(5, 5, (0, 0, 0), (255, 0, 0))],
            OperationType.CANVAS_PIXEL_CHANGE,
        )
        result = command.execute()
        assert result is True
        mock_editor.canvas.canvas_interface.set_pixel_at.assert_called_once_with(5, 5, (255, 0, 0))
        assert mock_editor.applying_undo_redo is False

    def test_undo_restores_pixel(self, mock_editor):
        """Undo restores pixel to old color."""
        from bitmappy.history.commands import BrushStrokeCommand
        from bitmappy.history.undo_redo import OperationType

        command = BrushStrokeCommand(
            mock_editor,
            [(5, 5, (0, 0, 0), (255, 0, 0))],
            OperationType.CANVAS_PIXEL_CHANGE,
        )
        result = command.undo()
        assert result is True
        mock_editor.canvas.canvas_interface.set_pixel_at.assert_called_once_with(5, 5, (0, 0, 0))
        assert mock_editor.applying_undo_redo is False

    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.commands', 'Canvas not available for pixel change'
    )
    def test_no_canvas_returns_false(self, mock_editor):
        """No canvas returns False."""
        from bitmappy.history.commands import BrushStrokeCommand
        from bitmappy.history.undo_redo import OperationType

        mock_editor.canvas = None
        command = BrushStrokeCommand(
            mock_editor,
            [(5, 5, (0, 0, 0), (255, 0, 0))],
            OperationType.CANVAS_PIXEL_CHANGE,
        )
        result = command.execute()
        assert result is False


class TestFrameSelectionCommandUndoRedo:
    """Tests for FrameSelectionCommand: it selects through the film strip coordinator."""

    def test_execute_and_undo_select_through_the_coordinator(self, mock_editor, mocker):
        """Execute selects the new frame, undo the old one, while applying_undo_redo is set."""
        from bitmappy.history.commands import FrameSelectionCommand

        applying_while_selecting = []
        select = mocker.patch.object(
            mock_editor.film_strip_coordinator,
            'select_frame_without_an_undo_step',
            side_effect=lambda _animation, _frame: (
                applying_while_selecting.append(mock_editor.applying_undo_redo) or True
            ),
        )
        command = FrameSelectionCommand(mock_editor, 'default', 0, 'default', 1)

        assert command.execute() is True
        assert command.undo() is True
        assert select.call_args_list == [mocker.call('default', 1), mocker.call('default', 0)]
        assert applying_while_selecting == [True, True]
        assert mock_editor.applying_undo_redo is False

    def test_a_selection_the_coordinator_cannot_make_fails(self, mock_editor, mocker):
        """A frame that does not exist is not selected, and the command reports failure."""
        from bitmappy.history.commands import FrameSelectionCommand

        mocker.patch.object(
            mock_editor.film_strip_coordinator,
            'select_frame_without_an_undo_step',
            return_value=False,
        )
        command = FrameSelectionCommand(mock_editor, 'default', 0, 'default', 99)

        assert command.execute() is False


# ===========================================================================
# 21. Film Strip Selection and Update Helpers
# ===========================================================================


class TestUpdateFilmStripSelectionState:
    """Tests for update_film_strip_selection_state."""

    def test_no_film_strips_returns(self, mock_editor):
        """No film strips returns early."""
        mock_editor.film_strips = {}
        mock_editor.update_film_strip_selection_state()

    def test_marks_selected_and_deselects_others(self, mock_editor, mocker):
        """Correctly marks selected and deselects other strips."""
        strip1 = mocker.Mock()
        strip1.selected_frame = 0
        strip2 = mocker.Mock()
        strip2.selected_frame = 0
        mock_editor.film_strips = {'default': strip1, 'walk': strip2}
        mock_editor.selected_animation = 'default'
        mock_editor.selected_frame = 1
        mock_editor.update_film_strip_selection_state()
        assert strip1.is_selected is True
        assert strip1.selected_frame == 1
        assert strip2.is_selected is False


class TestMarkAllFilmStripsDirty:
    """Tests for _mark_all_film_strips_dirty."""

    def test_no_film_strips_returns(self, mock_editor):
        """No film strips returns early."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_coordinator._mark_all_film_strips_dirty()

    def test_marks_strips_dirty(self, mock_editor, mocker):
        """All strips and sprites are marked dirty."""
        strip = mocker.Mock()
        strip.animated_sprite = mocker.Mock()
        mock_editor.film_strips = {'default': strip}
        sprite = mocker.Mock()
        mock_editor.film_strip_sprites = {'default': sprite}
        mock_editor.film_strip_coordinator._mark_all_film_strips_dirty()
        strip.mark_dirty.assert_called_once()
        assert sprite.dirty == 1
        assert strip.animated_sprite.dirty == 1


# ===========================================================================
# 22. Synchronize Canvas State After Undo
# ===========================================================================


class TestSynchronizeCanvasStateAfterUndo:
    """Tests for _synchronize_canvas_state_after_undo."""

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'No canvas available for state synchronization'
    )
    def test_no_canvas_warns(self, mock_editor):
        """No canvas warns."""
        mock_editor.canvas = None
        mock_editor._synchronize_canvas_state_after_undo()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Current animation 'deleted' no longer exists, switching to first",
    )
    def test_current_animation_not_found_switches(self, mock_editor, mocker):
        """Switches to first animation when current is deleted."""
        mock_editor.canvas.animated_sprite._animations = {
            'walk': [mocker.Mock()],
        }
        mock_editor.canvas.current_animation = 'deleted'
        mock_editor._synchronize_canvas_state_after_undo()
        mock_editor.canvas.show_frame.assert_called_once_with('walk', 0)

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Current frame 5 is invalid for animation 'default' with 1 frames",
    )
    def test_invalid_frame_adjusts(self, mock_editor, mocker):
        """Invalid frame index is adjusted to last valid frame."""
        mock_editor.canvas.animated_sprite._animations = {
            'default': [mocker.Mock()],
        }
        mock_editor.canvas.current_animation = 'default'
        mock_editor.canvas.current_frame = 5  # Out of range
        mock_editor._synchronize_canvas_state_after_undo()
        mock_editor.canvas.show_frame.assert_called_once_with('default', 0)

    def test_valid_state_forces_redraw(self, mock_editor, mocker):
        """Valid state redraws the canvas from the (undone) frame and updates film strips."""
        canvas = _make_two_frame_canvas(
            first_frame_color=(255, 255, 255, 255),
            second_frame_color=(0, 0, 255, 255),
        )
        # An undo changed frame 0 behind the canvas's back
        canvas.animated_sprite._animations['idle'][0].set_pixel_data([(255, 0, 0, 255)] * 4)
        assert tuple(canvas.image.get_at((5, 5)))[:3] == (255, 255, 255)
        mock_editor.canvas = canvas
        update_film_strips = mocker.patch.object(
            mock_editor.film_strip_coordinator,
            'update_film_strips_for_frame',
        )

        mock_editor._synchronize_canvas_state_after_undo()
        # The undo asks for a repaint; the canvas's update in that frame makes it
        canvas.update()

        assert tuple(canvas.image.get_at((5, 5)))[:3] == (255, 0, 0)
        update_film_strips.assert_called()


# ===========================================================================
# 23. Has Single Animation Canvas
# ===========================================================================


class TestHasSingleAnimationCanvas:
    """Tests for _has_single_animation_canvas."""

    def test_single_animation_returns_true(self, mock_editor, mocker):
        """Single animation returns True."""
        mock_editor.canvas.animated_sprite.animations = {'default': [mocker.Mock()]}
        assert mock_editor._ai_integration._has_single_animation_canvas() is True

    def test_multiple_animations_returns_false(self, mock_editor, mocker):
        """Multiple animations returns False."""
        mock_editor.canvas.animated_sprite.animations = {
            'default': [mocker.Mock()],
            'walk': [mocker.Mock()],
        }
        assert mock_editor._ai_integration._has_single_animation_canvas() is False

    def test_no_canvas_returns_false(self, mock_editor):
        """No canvas returns False."""
        mock_editor.canvas = None
        assert mock_editor._ai_integration._has_single_animation_canvas() is False


# ===========================================================================
# 24. Detect Clicked Slider
# ===========================================================================


class TestDetectClickedSlider:
    """Tests for SliderManager.detect_clicked_slider."""

    def test_red_slider_clicked(self, mock_editor, mocker):
        """Detects click on red slider text box."""
        mock_editor.red_slider.text_sprite = mocker.Mock()
        mock_editor.red_slider.text_sprite.rect = pygame.Rect(100, 100, 50, 20)
        result = mock_editor._slider_manager.detect_clicked_slider((110, 110))
        assert result is mock_editor.red_slider

    def test_no_slider_clicked(self, mock_editor):
        """Returns None when no slider clicked."""
        # Ensure mock sliders' text_sprite.rect.collidepoint returns False
        # so no slider is detected as clicked
        mock_editor.red_slider.text_sprite.rect.collidepoint.return_value = False
        mock_editor.green_slider.text_sprite.rect.collidepoint.return_value = False
        mock_editor.blue_slider.text_sprite.rect.collidepoint.return_value = False
        mock_editor.alpha_slider.text_sprite.rect.collidepoint.return_value = False
        result = mock_editor._slider_manager.detect_clicked_slider((0, 0))
        assert result is None


# ===========================================================================
# 25. Slider Hover Helpers
# ===========================================================================


class TestIsSliderHovered:
    """Tests for SliderManager._is_slider_hovered."""

    def test_hovered_returns_true(self, mock_editor):
        """Returns True when mouse is over slider."""
        mock_editor.alpha_slider.rect = pygame.Rect(100, 100, 200, 30)
        assert mock_editor._slider_manager._is_slider_hovered('alpha_slider', (150, 115)) is True

    def test_not_hovered_returns_false(self, mock_editor):
        """Returns False when mouse is not over slider."""
        mock_editor.alpha_slider.rect = pygame.Rect(100, 100, 200, 30)
        assert mock_editor._slider_manager._is_slider_hovered('alpha_slider', (0, 0)) is False

    def test_missing_slider_returns_false(self, mock_editor):
        """Returns False for nonexistent slider."""
        assert (
            mock_editor._slider_manager._is_slider_hovered('nonexistent_slider', (100, 100))
            is False
        )


class TestIsSliderTextHovered:
    """Tests for SliderManager._is_slider_text_hovered."""

    def test_text_hovered(self, mock_editor, mocker):
        """Returns True when hovering over slider text sprite."""
        mock_editor.red_slider.text_sprite = mocker.Mock()
        mock_editor.red_slider.text_sprite.rect = pygame.Rect(100, 100, 50, 20)
        assert mock_editor._slider_manager._is_slider_text_hovered('red_slider', (110, 110)) is True

    def test_missing_slider_returns_false(self, mock_editor):
        """Returns False for nonexistent slider."""
        assert (
            mock_editor._slider_manager._is_slider_text_hovered('nonexistent', (100, 100)) is False
        )


# ===========================================================================
# 26. Start / Stop Continuous Adjustments
# ===========================================================================


class TestStartSliderContinuousAdjustment:
    """Tests for start_slider_continuous_adjustment."""

    def test_creates_adjustment_entry(self, mock_editor, mocker):
        """Creates continuous adjustment entry for controller."""
        mocker.patch.object(mock_editor.controller_handler.slider, '_slider_adjust_value')
        mock_editor.controller_handler.slider.start_slider_continuous_adjustment(0, -1)
        assert 0 in mock_editor.controller_handler.slider_continuous_adjustments
        assert mock_editor.controller_handler.slider_continuous_adjustments[0]['direction'] == -1
        mock_editor.controller_handler.slider._slider_adjust_value.assert_called_once_with(0, -1)


class TestStopSliderContinuousAdjustment:
    """Tests for stop_slider_continuous_adjustment."""

    def test_removes_adjustment_entry(self, mock_editor):
        """Removes continuous adjustment entry for controller."""
        mock_editor.controller_handler.slider_continuous_adjustments = {0: {'direction': -1}}
        mock_editor.controller_handler.slider.stop_slider_continuous_adjustment(0)
        assert 0 not in mock_editor.controller_handler.slider_continuous_adjustments

    def test_no_entry_no_crash(self, mock_editor):
        """Missing entry doesn't crash."""
        mock_editor.controller_handler.slider.stop_slider_continuous_adjustment(99)


# ===========================================================================
# 27. Cleanup
# ===========================================================================


class TestCleanup:
    """Tests for cleanup method."""

    def test_calls_shutdown_methods(self, mock_editor, mocker):
        """Cleanup calls AI cleanup and voice recognition cleanup."""
        mocker.patch.object(mock_editor._ai_integration, 'cleanup')
        mocker.patch.object(mock_editor, '_cleanup_voice_recognition')
        mocker.patch.object(BitmapEditorScene.__bases__[0], 'cleanup', create=True)
        mock_editor.cleanup()
        mock_editor._ai_integration.cleanup.assert_called_once()
        mock_editor._cleanup_voice_recognition.assert_called_once()


# ===========================================================================
# 28. Submit Pixel Changes
# ===========================================================================


class TestSubmitPixelChangesIfReady:
    """Tests for FrameOperationManager.submit_pixel_changes_if_ready."""

    def test_dict_path_submits(self, mock_editor):
        """Dict-based pixel changes are submitted."""
        mock_editor.current_pixel_changes_dict = {
            (1, 1): (1, 1, (0, 0, 0), (255, 0, 0)),
        }
        mock_editor._frame_operations.submit_pixel_changes_if_ready()
        mock_editor.canvas_operation_tracker.add_frame_pixel_changes.assert_called_once()

    def test_list_fallback_submits(self, mock_editor):
        """List-based pixel changes are submitted as fallback."""
        mock_editor.current_pixel_changes = [(1, 1, (0, 0, 0), (255, 0, 0))]
        mock_editor._frame_operations.submit_pixel_changes_if_ready()
        mock_editor.canvas_operation_tracker.add_frame_pixel_changes.assert_called_once()

    def test_empty_no_submission(self, mock_editor):
        """Empty pixel changes don't trigger submission."""
        mock_editor.current_pixel_changes = []
        mock_editor._frame_operations.submit_pixel_changes_if_ready()
        mock_editor.canvas_operation_tracker.add_frame_pixel_changes.assert_not_called()
        mock_editor.canvas_operation_tracker.add_pixel_changes.assert_not_called()


# ===========================================================================
# 30. Controller ID from Event
# ===========================================================================


class TestGetControllerIdFromEvent:
    """Tests for _get_controller_id_from_event."""

    def test_instance_id_path(self, mock_editor, mocker):
        """Gets controller ID from instance_id."""
        mock_editor.multi_controller_manager.get_controller_id.return_value = 2
        event = mocker.Mock()
        event.instance_id = 42
        result = mock_editor.controller_handler._get_controller_id_from_event(event)
        assert result == 2

    def test_joystick_fallback(self, mock_editor, mocker):
        """Falls back to joy device index."""
        event = mocker.Mock(spec=[])
        event.joy = 3
        # No instance_id attribute
        result = mock_editor.controller_handler._get_controller_id_from_event(event)
        assert result == 3


class TestUpdateCanvasIndicators:
    """_update_canvas_indicators redraws the canvas while a controller is in canvas mode.

    The canvas draws controller "+" markers from live controller state on each redraw
    (CanvasRenderer._draw_controller_indicators_only), so the only job here is to
    trigger that redraw.
    """

    @staticmethod
    def _make_indicators(*, active=True, mode='canvas', position_valid=True, has_canvas=True):
        """Build VisualIndicators over a stand-in editor with one controller and a real canvas.

        The canvas is a real AnimatedCanvasSprite (8x8 pixels of 10x10 screen pixels, all
        white) whose parent scene is the stand-in editor, so its renderer draws the
        controller's marker from the same controller state.

        Returns:
            tuple: (VisualIndicators, the canvas, or None without one).

        """
        controller_selection = SimpleNamespace(is_active=lambda: active)
        controller_info = SimpleNamespace(controller_id=0, color=(255, 0, 0))
        editor = SimpleNamespace(
            controller_selections={0: controller_selection},
            mode_switcher=SimpleNamespace(
                get_controller_mode=lambda controller_id: SimpleNamespace(value=mode),
                get_controller_position=lambda controller_id: SimpleNamespace(
                    is_valid=position_valid,
                    position=(3, 4),
                ),
            ),
        )
        handler = SimpleNamespace(
            editor=editor,
            find_controller_info=lambda controller_id: controller_info,
        )
        editor.controller_handler = handler
        canvas = None
        if has_canvas:
            animated_sprite = AnimatedSprite()
            frame = SpriteFrame(pygame.Surface((8, 8)))
            frame.set_pixel_data([(255, 255, 255, 255)] * 64)
            animated_sprite.add_animation('idle', [frame])
            canvas = AnimatedCanvasSprite(
                animated_sprite=animated_sprite,
                name='Indicator Canvas',
                x=0,
                y=0,
                pixels_across=8,
                pixels_tall=8,
                pixel_width=10,
                pixel_height=10,
            )
            canvas.parent_scene = editor
            editor.canvas = canvas
        return VisualIndicators(handler), canvas

    def test_controller_in_canvas_mode_forces_redraw(self):
        """An active controller at a valid canvas position redraws the canvas with its marker."""
        indicators, canvas = self._make_indicators()
        image_before = canvas.image

        indicators._update_canvas_indicators()
        # The controller step runs after the canvas updated: the frame's last step repaints
        canvas.repaint_if_requested()

        assert canvas.image is not image_before
        # The marker sits in cell (3, 4) (screen x 30..39, y 40..49): a red ring, then
        # the inverse of the white pixel (black)
        assert tuple(canvas.image.get_at((31, 41)))[:3] == (255, 0, 0)
        assert tuple(canvas.image.get_at((33, 43)))[:3] == (0, 0, 0)
        # Other cells are just white
        assert tuple(canvas.image.get_at((5, 5)))[:3] == (255, 255, 255)

    @pytest.mark.parametrize(
        'controller_state',
        [
            {'active': False},
            {'mode': 'film_strip'},
            {'position_valid': False},
        ],
        ids=['inactive', 'other_mode', 'invalid_position'],
    )
    def test_no_canvas_controller_means_no_redraw(self, controller_state):
        """No controller in canvas mode at a valid position: the canvas image is left alone."""
        indicators, canvas = self._make_indicators(**controller_state)
        image_before = canvas.image

        indicators._update_canvas_indicators()

        assert canvas.image is image_before

    def test_editor_without_canvas_is_ignored(self):
        """Before the canvas exists the update is a no-op instead of an error."""
        indicators, _ = self._make_indicators(has_canvas=False)
        indicators._update_canvas_indicators()
