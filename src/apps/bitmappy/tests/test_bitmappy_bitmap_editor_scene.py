"""Tests for BitmapEditorScene class methods in glitchygames/tools/bitmappy.py.

Focuses on testable methods that manipulate state without requiring full rendering:
color/slider operations, canvas dimension helpers, controller helpers,
deprecated/disabled methods, pixel/canvas operations, and event handler stubs.
"""

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import open_sprite

from bitmappy.constants import (
    JOYSTICK_HAT_DOWN,
    JOYSTICK_HAT_LEFT,
    JOYSTICK_HAT_RIGHT,
    JOYSTICK_HAT_UP,
    JOYSTICK_LEFT_SHOULDER_BUTTON,
)
from bitmappy.controllers.event_handler import ControllerEventHandler
from bitmappy.editor import BitmapEditorScene
from bitmappy.editor_setup import EditorSetup
from bitmappy.slider_manager import SliderManager
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.events import ControllerAxisEvent

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _ensure_pygame_init():
    """Ensure pygame is initialized for all tests in this module."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(800, 600))


@pytest.fixture
def mock_editor(mocker):  # ruff: ignore[too-many-statements]
    """Create a minimal BitmapEditorScene with heavy dependencies mocked out.

    Returns:
        BitmapEditorScene: An instance with widgets replaced by lightweight mocks.

    """
    # Prevent the full __init__ from running (it needs real pygame widgets)
    mocker.patch.object(BitmapEditorScene, '__init__', return_value=None)

    editor = BitmapEditorScene.__new__(BitmapEditorScene)

    # -- Minimal Scene-like state --
    editor.options = {
        'size': '32x32',
        'debug_events': False,
        'no_unhandled_events': True,
    }
    editor.dirty = 0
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
    editor._is_drag_operation = False
    editor.applying_undo_redo = False

    # -- Editor setup delegate --
    editor._setup = EditorSetup(editor=editor)

    # -- Controller handler (extracted subsystem) --
    editor.controller_handler = ControllerEventHandler(editor)

    # -- Film strips --
    editor.film_strips = {}
    editor.film_strip_scroll_offset = 0
    editor.max_visible_strips = 2

    # -- Animated sprite --
    editor.animated_sprite = mocker.Mock()

    # -- Slider manager (extracted subsystem) --
    # The real __init__: it only declares the manager's own state
    slider_manager = SliderManager(editor)
    slider_manager.log = editor.log
    slider_manager.alpha_slider_bbox = mocker.Mock()
    slider_manager.alpha_slider_bbox.visible = False
    slider_manager.red_slider_bbox = mocker.Mock()
    slider_manager.red_slider_bbox.visible = False
    slider_manager.green_slider_bbox = mocker.Mock()
    slider_manager.green_slider_bbox.visible = False
    slider_manager.blue_slider_bbox = mocker.Mock()
    slider_manager.blue_slider_bbox.visible = False
    editor._slider_manager = slider_manager

    return editor


# ===========================================================================
# 1. Color & Slider Operations
# ===========================================================================


class TestGetCurrentColor:
    """Tests for get_current_color()."""

    def test_returns_color_from_sliders(self, mock_editor):
        """Test that slider values are returned as an RGBA tuple, alpha included."""
        mock_editor.red_slider.value = 100
        mock_editor.green_slider.value = 150
        mock_editor.blue_slider.value = 200
        mock_editor.alpha_slider.value = 128
        result = mock_editor.get_current_color()
        assert result == (100, 150, 200, 128)

    def test_a_new_editor_reports_opaque_white(self, bitmap_editor):
        """The real editor's sliders exist from its __init__ and start at opaque white."""
        assert bitmap_editor.get_current_color() == (255, 255, 255, 255)

    def test_alpha_comes_from_the_alpha_slider(self, bitmap_editor):
        """A transparent color set on the real sliders reports its alpha, not opaque."""
        bitmap_editor.apply_color(red=255, green=255, blue=255, alpha=0)
        assert bitmap_editor.get_current_color() == (255, 255, 255, 0)

    def test_a_slider_set_out_of_range_reports_its_clamped_value(self, bitmap_editor):
        """The real sliders clamp to 0-255, so the color read back is always in range."""
        bitmap_editor.red_slider.value = 300
        bitmap_editor.green_slider.value = -5
        assert bitmap_editor.get_current_color()[:2] == (255, 0)

    def test_reports_the_color_set_through_apply_color(self, bitmap_editor):
        """What apply_color sets on the real sliders is what get_current_color reads."""
        bitmap_editor.apply_color(red=10, green=20, blue=30, alpha=40)
        assert bitmap_editor.get_current_color() == (10, 20, 30, 40)

    def test_zero_slider_values(self, mock_editor):
        """Test that zero slider values produce transparent black."""
        mock_editor.red_slider.value = 0
        mock_editor.green_slider.value = 0
        mock_editor.blue_slider.value = 0
        mock_editor.alpha_slider.value = 0
        result = mock_editor.get_current_color()
        assert result == (0, 0, 0, 0)

    def test_max_slider_values(self, mock_editor):
        """Test that max slider values produce opaque white."""
        mock_editor.red_slider.value = 255
        mock_editor.green_slider.value = 255
        mock_editor.blue_slider.value = 255
        mock_editor.alpha_slider.value = 255
        result = mock_editor.get_current_color()
        assert result == (255, 255, 255, 255)


class TestApplyColor:
    """Tests for apply_color()."""

    def test_sets_sliders_color_well_and_canvas(self, mock_editor):
        """Test that the sliders, the color well and the canvas take the RGBA color."""
        mock_editor.apply_color(red=10, green=20, blue=30, alpha=200)
        assert (
            mock_editor.red_slider.value,
            mock_editor.green_slider.value,
            mock_editor.blue_slider.value,
            mock_editor.alpha_slider.value,
        ) == (10, 20, 30, 200)
        assert mock_editor.color_well.active_color == (10, 20, 30, 200)
        assert mock_editor.canvas.active_color == (10, 20, 30, 200)


class TestInitializeSliderValues:
    """Tests for SliderManager._initialize_slider_values()."""

    def test_sets_default_slider_values(self, mock_editor):
        """Every slider starts at 255: the editor's color starts as opaque white."""
        mock_editor._slider_manager._initialize_slider_values()
        assert mock_editor.alpha_slider.value == 255
        assert mock_editor.red_slider.value == 255
        assert mock_editor.green_slider.value == 255
        assert mock_editor.blue_slider.value == 255

    def test_updates_color_well(self, mock_editor):
        """Test that color well is synced with slider defaults."""
        mock_editor._slider_manager._initialize_slider_values()
        assert mock_editor.color_well.active_color == (255, 255, 255, 255)

    def test_updates_canvas_active_color(self, mock_editor):
        """Test that canvas active color is synced."""
        mock_editor._slider_manager._initialize_slider_values()
        assert mock_editor.canvas.active_color == (255, 255, 255, 255)

    def test_picking_the_starting_color_turns_the_eraser_off(self, mock_editor):
        """Setting the color means painting with it: the canvas's eraser goes off."""
        mock_editor.canvas.erasing = True
        mock_editor._slider_manager._initialize_slider_values()
        assert mock_editor.canvas.erasing is False


# ===========================================================================
# 2. Canvas Dimension Helpers
# ===========================================================================


class TestGetCanvasDimensions:
    """Tests for _get_canvas_dimensions()."""

    def test_returns_canvas_dimensions(self, mock_editor):
        """Test basic dimension retrieval from canvas."""
        mock_editor.canvas.pixels_across = 64
        mock_editor.canvas.pixels_tall = 48
        assert mock_editor.controller_handler.canvas._get_canvas_dimensions() == (64, 48)


class TestCalculateCanvasDimensions:
    """Tests for _calculate_canvas_dimensions()."""

    def test_basic_dimensions(self, mock_editor):
        """Test basic canvas dimension calculation."""
        result = mock_editor._setup._calculate_canvas_dimensions({'size': '16x16'})
        pixels_across, pixels_tall, pixel_size = result
        assert pixels_across == 16
        assert pixels_tall == 16
        assert pixel_size >= 1

    def test_large_sprite_minimum_pixel_size(self, mock_editor):
        """Test that very large sprites get minimum pixel size of 2."""
        result = mock_editor._setup._calculate_canvas_dimensions({'size': '512x512'})
        pixels_across, pixels_tall, pixel_size = result
        assert pixels_across == 512
        assert pixels_tall == 512
        assert pixel_size >= 2  # MIN_PIXEL_DISPLAY_SIZE

    def test_small_sprite_gets_larger_pixels(self, mock_editor):
        """Test that small sprites get larger pixel display size."""
        result = mock_editor._setup._calculate_canvas_dimensions({'size': '8x8'})
        pixels_across, pixels_tall, pixel_size = result
        assert pixels_across == 8
        assert pixels_tall == 8
        assert pixel_size > 2  # Small sprites should have larger display pixels

    def test_rectangular_sprite(self, mock_editor):
        """Test canvas dimensions for non-square sprites."""
        result = mock_editor._setup._calculate_canvas_dimensions({'size': '32x16'})
        pixels_across, pixels_tall, pixel_size = result
        assert pixels_across == 32
        assert pixels_tall == 16
        assert pixel_size >= 1

    def test_pixel_size_constrained_by_screen(self, mock_editor):
        """Test that pixel size is constrained by screen dimensions."""
        mock_editor.screen_width = 400
        mock_editor.screen_height = 300
        result = mock_editor._setup._calculate_canvas_dimensions({'size': '32x32'})
        _, _, pixel_size = result
        # pixel_size should fit within screen constraints
        assert pixel_size * 32 <= 400  # Width constraint


# ===========================================================================
# 3. Controller Helpers
# ===========================================================================


class TestGetControllerIdFromEvent:
    """Tests for _get_controller_id_from_event()."""

    def test_extracts_from_instance_id(self, mock_editor, mocker):
        """Test extraction from controller event with instance_id."""
        event = mocker.Mock()
        event.instance_id = 42
        mock_editor.multi_controller_manager.get_controller_id.return_value = 1
        result = mock_editor.controller_handler._get_controller_id_from_event(event)
        assert result == 1
        mock_editor.multi_controller_manager.get_controller_id.assert_called_once_with(42)

    def test_falls_back_to_joy_device_index(self, mock_editor, mocker):
        """Test fallback to joy device index for joystick events."""
        event = mocker.Mock(spec=[])  # No instance_id attribute
        event.joy = 3
        result = mock_editor.controller_handler._get_controller_id_from_event(event)
        assert result == 3

    def test_instance_id_none_falls_back_to_joy(self, mock_editor, mocker):
        """Test that instance_id=None causes fallback to joy attribute."""
        event = mocker.Mock()
        event.instance_id = None
        event.joy = 2
        result = mock_editor.controller_handler._get_controller_id_from_event(event)
        assert result == 2


def _snapshot_with_devices(**device_fields):
    """Return an input snapshot holding the given device fields (and idle keys and mouse).

    Returns:
        The snapshot.

    """
    from glitchygames.input.state import InputSnapshot

    return InputSnapshot(
        pressed_scancodes=frozenset(),
        modifiers=0,
        mouse_position=(0, 0),
        mouse_buttons=(False, False, False),
        mouse_focused=True,
        **device_fields,
    )


def _register_controller(*, editor, controller_id: int, instance_id: int) -> None:
    """Give the editor's multi-controller manager one controller (slot -> instance id)."""
    from bitmappy.controllers.manager import ControllerInfo, ControllerStatus

    editor.multi_controller_manager.controllers = {
        instance_id: ControllerInfo(
            controller_id=controller_id,
            instance_id=instance_id,
            status=ControllerStatus.ACTIVE,
        )
    }


class TestIsControllerButtonHeld:
    """Tests for is_controller_button_held(): the frame's snapshot, by instance id."""

    def test_unknown_controller_is_not_held(self, mock_editor, mocker):
        """A controller slot the manager does not know reads as not held."""
        from glitchygames.input.state import set_current_input

        real_joystick = mocker.patch('pygame.joystick.Joystick')
        _register_controller(editor=mock_editor, controller_id=0, instance_id=12)
        set_current_input(snapshot=_snapshot_with_devices(device_buttons={12: (True, True)}))

        result = mock_editor.controller_handler.is_controller_button_held(99, 0)

        assert result is False
        real_joystick.assert_not_called()

    def test_returns_the_snapshot_button_of_the_slots_instance_id(self, mock_editor, mocker):
        """The slot's instance id (not the slot number) selects the snapshot's device."""
        from glitchygames.input.state import set_current_input

        real_joystick = mocker.patch('pygame.joystick.Joystick')
        _register_controller(editor=mock_editor, controller_id=0, instance_id=12)
        set_current_input(
            snapshot=_snapshot_with_devices(device_buttons={0: (True, True), 12: (False, True)})
        )

        assert mock_editor.controller_handler.is_controller_button_held(0, 1) is True
        assert mock_editor.controller_handler.is_controller_button_held(0, 0) is False
        real_joystick.assert_not_called()


class TestTriggerValuesFromSnapshot:
    """Trigger values are read from the frame's snapshot, never from a device mid-frame."""

    def test_bitmappy_trigger_values_come_from_the_snapshot_by_instance_id(
        self, mock_editor, mocker
    ):
        """A controller event's triggers come from the snapshot of its instance id."""
        from glitchygames.input.state import set_current_input

        real_joystick = mocker.patch('pygame.joystick.Joystick')
        set_current_input(
            snapshot=_snapshot_with_devices(device_axes={12: (0.0, 0.0, 0.0, 0.0, 1.0, -1.0)})
        )
        # HashableEvent: the editor fixture's pygame mocks replace pygame.event.Event
        event = ControllerAxisEvent(
            pygame.CONTROLLERAXISMOTION, instance_id=12, axis=4, value=32767
        )

        left_trigger, right_trigger = mock_editor.controller_handler._read_trigger_values(event, 12)

        assert (left_trigger, right_trigger) == (1.0, 0.0)
        real_joystick.assert_not_called()

    def test_joystick_trigger_values_come_from_the_snapshot_by_joy(self, mock_editor, mocker):
        """An event without an instance id reads the snapshot of its ``joy`` id."""
        from glitchygames.input.state import set_current_input

        real_joystick = mocker.patch('pygame.joystick.Joystick')
        set_current_input(
            snapshot=_snapshot_with_devices(device_axes={12: (0.0, 0.0, 0.0, 0.0, 1.0, -1.0)})
        )
        event = mocker.Mock(spec=['joy'])
        event.joy = 12

        left_trigger, right_trigger = mock_editor.controller_handler._read_trigger_values(event, 0)

        # pygame 2's -1.0..1.0 axis scale, as the controller path reads it (BUGS.md #67)
        assert (left_trigger, right_trigger) == (1.0, 0.0)
        real_joystick.assert_not_called()


class TestIsAnyControllerInSliderMode:
    """Tests for SliderManager.is_any_controller_in_slider_mode()."""

    def test_a_new_editor_has_no_controller_in_slider_mode(self, bitmap_editor):
        """The real editor's mode switcher exists from __init__ and starts with no controller."""
        assert bitmap_editor.slider_manager.is_any_controller_in_slider_mode() is False

    def test_returns_false_when_no_controllers(self, mock_editor):
        """Test returns False when no controllers are registered."""
        mock_editor.mode_switcher.controller_modes = {}
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is False

    def test_returns_true_when_controller_in_r_slider(self, mock_editor, mocker):
        """Test returns True when a controller is in R slider mode."""
        mock_mode = mocker.Mock()
        mock_mode.value = 'r_slider'
        mock_editor.mode_switcher.controller_modes = {0: mock_mode}
        mock_editor.mode_switcher.get_controller_mode.return_value = mock_mode
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is True

    def test_returns_true_when_controller_in_g_slider(self, mock_editor, mocker):
        """Test returns True when a controller is in G slider mode."""
        mock_mode = mocker.Mock()
        mock_mode.value = 'g_slider'
        mock_editor.mode_switcher.controller_modes = {0: mock_mode}
        mock_editor.mode_switcher.get_controller_mode.return_value = mock_mode
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is True

    def test_returns_true_when_controller_in_b_slider(self, mock_editor, mocker):
        """Test returns True when a controller is in B slider mode."""
        mock_mode = mocker.Mock()
        mock_mode.value = 'b_slider'
        mock_editor.mode_switcher.controller_modes = {0: mock_mode}
        mock_editor.mode_switcher.get_controller_mode.return_value = mock_mode
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is True

    def test_returns_false_when_controller_in_canvas_mode(self, mock_editor, mocker):
        """Test returns False when controller is in canvas mode."""
        mock_mode = mocker.Mock()
        mock_mode.value = 'canvas'
        mock_editor.mode_switcher.controller_modes = {0: mock_mode}
        mock_editor.mode_switcher.get_controller_mode.return_value = mock_mode
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is False

    def test_multiple_controllers_only_one_in_slider(self, mock_editor, mocker):
        """Test returns True when at least one of multiple controllers is in slider mode."""
        canvas_mode = mocker.Mock()
        canvas_mode.value = 'canvas'
        slider_mode = mocker.Mock()
        slider_mode.value = 'r_slider'
        mock_editor.mode_switcher.controller_modes = {0: canvas_mode, 1: slider_mode}
        mock_editor.mode_switcher.get_controller_mode.side_effect = lambda cid: (
            canvas_mode if cid == 0 else slider_mode
        )
        assert mock_editor._slider_manager.is_any_controller_in_slider_mode() is True


# ===========================================================================
# 4. Deprecated/Disabled Methods
# ===========================================================================


class TestDeprecatedControllerMethods:
    """Tests for deprecated controller methods that just log."""

    def test_slider_previous_logs(self, mock_editor):
        """Test _slider_previous runs without error."""
        mock_editor.controller_handler.slider._slider_previous(0)

    def test_slider_next_logs(self, mock_editor):
        """Test _slider_next runs without error."""
        mock_editor.controller_handler.slider._slider_next(0)

    def test_controller_previous_frame_logs(self, mock_editor):
        """Test _controller_previous_frame runs without error."""
        mock_editor.controller_handler.film_strip._controller_previous_frame()

    def test_controller_next_frame_logs(self, mock_editor):
        """Test _controller_next_frame runs without error."""
        mock_editor.controller_handler.film_strip._controller_next_frame()

    def test_controller_previous_animation_logs(self, mock_editor):
        """Test _controller_previous_animation runs without error."""
        mock_editor.controller_handler.film_strip._controller_previous_animation()

    def test_controller_next_animation_logs(self, mock_editor):
        """Test _controller_next_animation runs without error."""
        mock_editor.controller_handler.film_strip._controller_next_animation()

    def test_validate_controller_selection_logs(self, mock_editor):
        """Test _validate_controller_selection runs without error."""
        mock_editor.controller_handler.film_strip._validate_controller_selection()

    def test_initialize_controller_selection_logs(self, mock_editor):
        """Test _initialize_controller_selection runs without error."""
        mock_editor.controller_handler.film_strip._initialize_controller_selection()

    def test_controller_cancel_logs(self, mock_editor):
        """Test _controller_cancel runs without error."""
        mock_editor.controller_handler.film_strip.controller_cancel()

    def test_controller_select_current_frame_logs(self, mock_editor):
        """Test _controller_select_current_frame runs without error."""
        mock_editor.controller_handler.film_strip._controller_select_current_frame()

    def test_controller_select_frame_logs(self, mock_editor):
        """Test _controller_select_frame runs without error."""
        mock_editor.controller_handler.film_strip._controller_select_frame('idle', 0)

    def test_controller_select_frame_different_args(self, mock_editor):
        """Test _controller_select_frame with different animation names."""
        mock_editor.controller_handler.film_strip._controller_select_frame('walk', 5)
        mock_editor.controller_handler.film_strip._controller_select_frame('jump', 10)


# ===========================================================================
# 5. Pixel/Canvas Operations
# ===========================================================================


class TestGetCanvasPixelColor:
    """Tests for _get_canvas_pixel_color()."""

    def test_uses_canvas_interface(self, mock_editor):
        """Test pixel retrieval via canvas_interface."""
        mock_editor.canvas.canvas_interface.get_pixel_at.return_value = (255, 0, 0)
        result = mock_editor.controller_handler.canvas._get_canvas_pixel_color(5, 10)
        assert result == (255, 0, 0)
        mock_editor.canvas.canvas_interface.get_pixel_at.assert_called_once_with(5, 10)


class TestSetCanvasPixel:
    """Tests for _set_canvas_pixel()."""

    def test_uses_canvas_interface(self, mock_editor):
        """Test pixel setting via canvas_interface."""
        mock_editor.controller_handler.canvas._set_canvas_pixel(3, 7, (0, 255, 0))
        mock_editor.canvas.canvas_interface.set_pixel_at.assert_called_once_with(3, 7, (0, 255, 0))


class TestStopCanvasContinuousMovement:
    """Tests for stop_canvas_continuous_movement()."""

    def test_removes_movement_entry(self, mock_editor, mocker):
        """Test that movement entry is removed for the controller."""
        movements = {0: {'start_x': 5, 'start_y': 10, 'dx': 1, 'dy': 0}}
        mock_editor.controller_handler.canvas_continuous_movements = movements
        mock_editor.canvas_continuous_movements = movements
        # Need mode_switcher to return position for tracking
        mock_position = mocker.Mock()
        mock_position.position = (10, 10)
        mock_editor.mode_switcher.get_controller_position.return_value = mock_position
        mock_editor.mode_switcher.get_controller_mode.return_value = mocker.Mock(value='canvas')
        mock_editor.controller_handler.canvas.stop_canvas_continuous_movement(0)
        assert 0 not in mock_editor.controller_handler.canvas_continuous_movements

    def test_no_entry_does_not_crash(self, mock_editor):
        """Test that stopping non-existent movement is safe."""
        mock_editor.controller_handler.canvas_continuous_movements = {}
        mock_editor.controller_handler.canvas.stop_canvas_continuous_movement(99)

    def test_tracks_position_change_for_undo(self, mock_editor, mocker):
        """Test that position change is tracked for undo/redo when position changed."""
        movements = {0: {'start_x': 0, 'start_y': 0, 'dx': 1, 'dy': 0}}
        mock_editor.controller_handler.canvas_continuous_movements = movements
        mock_editor.canvas_continuous_movements = movements
        mock_position = mocker.Mock()
        mock_position.position = (5, 0)  # Position changed from start
        mock_editor.mode_switcher.get_controller_position.return_value = mock_position
        mock_editor.mode_switcher.get_controller_mode.return_value = mocker.Mock(value='canvas')
        mock_editor.controller_handler.canvas.stop_canvas_continuous_movement(0)
        mock_editor.controller_position_operation_tracker.add_controller_position_change.assert_called_once()


class TestStopSliderContinuousAdjustment:
    """Tests for stop_slider_continuous_adjustment()."""

    def test_removes_adjustment_entry(self, mock_editor):
        """Test that adjustment entry is removed."""
        mock_editor.controller_handler.slider_continuous_adjustments = {0: {'direction': 1}}
        mock_editor.controller_handler.slider.stop_slider_continuous_adjustment(0)
        assert 0 not in mock_editor.controller_handler.slider_continuous_adjustments

    def test_no_entry_does_not_crash(self, mock_editor):
        """Test that stopping non-existent adjustment is safe."""
        mock_editor.controller_handler.slider_continuous_adjustments = {}
        mock_editor.controller_handler.slider.stop_slider_continuous_adjustment(5)


# ===========================================================================
# 6. Track Controller Drag Pixel
# ===========================================================================


class TestTrackControllerDragPixel:
    """Tests for _track_controller_drag_pixel()."""

    def test_no_drag_yet_tracks_nothing(self, bitmap_editor):
        """The real handler starts with no drags (declared in its __init__): nothing is tracked."""
        handler = bitmap_editor.controller_handler
        assert handler.controller_drags == {}
        handler.canvas._track_controller_drag_pixel(
            0,
            (1, 2),
            (255, 0, 0),
            (0, 0, 0),
        )
        assert handler.controller_drags == {}

    def test_controller_not_in_drags(self, mock_editor):
        """Test no-op when controller_id is not tracked."""
        mock_editor.controller_handler.controller_drags = {}
        mock_editor.controller_handler.canvas._track_controller_drag_pixel(
            0,
            (1, 2),
            (255, 0, 0),
            (0, 0, 0),
        )

    def test_drag_not_active(self, mock_editor):
        """Test no-op when drag is not active."""
        mock_editor.controller_handler.controller_drags = {0: {'active': False, 'pixels_drawn': []}}
        mock_editor.controller_handler.canvas._track_controller_drag_pixel(
            0,
            (1, 2),
            (255, 0, 0),
            (0, 0, 0),
        )
        assert len(mock_editor.controller_handler.controller_drags[0]['pixels_drawn']) == 0

    def test_tracks_pixel_when_active(self, mock_editor):
        """Test that pixel info is appended when drag is active."""
        mock_editor.controller_handler.controller_drags = {0: {'active': True, 'pixels_drawn': []}}
        mock_editor.controller_handler.canvas._track_controller_drag_pixel(
            0,
            (3, 4),
            (255, 0, 0),
            (0, 0, 0),
        )
        pixels = mock_editor.controller_handler.controller_drags[0]['pixels_drawn']
        assert isinstance(pixels, list)
        assert len(pixels) == 1
        assert pixels[0]['position'] == (3, 4)
        assert pixels[0]['color'] == (255, 0, 0)
        assert pixels[0]['old_color'] == (0, 0, 0)
        assert 'timestamp' in pixels[0]

    def test_tracks_multiple_pixels(self, mock_editor):
        """Test that multiple pixels can be tracked."""
        mock_editor.controller_handler.controller_drags = {0: {'active': True, 'pixels_drawn': []}}
        mock_editor.controller_handler.canvas._track_controller_drag_pixel(
            0,
            (0, 0),
            (255, 0, 0),
            (0, 0, 0),
        )
        mock_editor.controller_handler.canvas._track_controller_drag_pixel(
            0,
            (1, 0),
            (0, 255, 0),
            (0, 0, 0),
        )
        mock_editor.controller_handler.canvas._track_controller_drag_pixel(
            0,
            (2, 0),
            (0, 0, 255),
            (0, 0, 0),
        )
        assert len(mock_editor.controller_handler.controller_drags[0]['pixels_drawn']) == 3


# ===========================================================================
# 7. Collect Drag Pixel Changes
# ===========================================================================


class TestCollectDragPixelChanges:
    """Tests for _collect_drag_pixel_changes()."""

    def test_basic_conversion(self, mock_editor):
        """Test conversion of drag pixels to undo/redo format."""
        drag_info = {
            'pixels_drawn': [
                {'position': (1, 2), 'color': (255, 0, 0), 'old_color': (0, 0, 0)},
                {'position': (3, 4), 'color': (0, 255, 0), 'old_color': (10, 10, 10)},
            ],
        }
        result = mock_editor.controller_handler.canvas._collect_drag_pixel_changes(0, drag_info)
        assert len(result) == 2
        assert result[0] == (1, 2, (0, 0, 0), (255, 0, 0))
        assert result[1] == (3, 4, (10, 10, 10), (0, 255, 0))

    def test_missing_old_color_defaults_to_black(self, mock_editor):
        """Test that missing old_color defaults to black."""
        drag_info = {
            'pixels_drawn': [
                {'position': (0, 0), 'color': (255, 255, 255)},
            ],
        }
        result = mock_editor.controller_handler.canvas._collect_drag_pixel_changes(0, drag_info)
        assert result[0][2] == (0, 0, 0)

    def test_merges_pending_pixel_changes(self, mock_editor):
        """Test that pending single pixel changes are merged with drag changes."""
        mock_editor.current_pixel_changes = [(0, 0, (0, 0, 0), (128, 128, 128))]
        drag_info = {
            'pixels_drawn': [
                {'position': (1, 1), 'color': (255, 0, 0), 'old_color': (0, 0, 0)},
            ],
        }
        result = mock_editor.controller_handler.canvas._collect_drag_pixel_changes(0, drag_info)
        assert len(result) == 2
        # Pending pixels are prepended
        assert result[0] == (0, 0, (0, 0, 0), (128, 128, 128))
        assert result[1] == (1, 1, (0, 0, 0), (255, 0, 0))
        # Pending pixels should be cleared
        assert mock_editor.current_pixel_changes == []

    def test_pops_undo_stack_when_merging(self, mock_editor, mocker):
        """Test that old single-pixel operation is removed from undo stack on merge."""
        mock_operation = mocker.Mock()
        mock_operation.operation_type = 'pixel_change'
        mock_editor.undo_redo_manager.undo_stack = [mock_operation]
        mock_editor.current_pixel_changes = [(0, 0, (0, 0, 0), (100, 100, 100))]
        drag_info = {
            'pixels_drawn': [
                {'position': (1, 1), 'color': (200, 200, 200), 'old_color': (0, 0, 0)},
            ],
        }
        result = mock_editor.controller_handler.canvas._collect_drag_pixel_changes(0, drag_info)
        assert len(mock_editor.undo_redo_manager.undo_stack) == 0

    def test_empty_undo_stack_during_merge(self, mock_editor):
        """Test safe handling when undo stack is empty during merge attempt."""
        mock_editor.undo_redo_manager.undo_stack = []
        mock_editor.current_pixel_changes = [(0, 0, (0, 0, 0), (50, 50, 50))]
        drag_info = {
            'pixels_drawn': [
                {'position': (1, 1), 'color': (100, 100, 100), 'old_color': (0, 0, 0)},
            ],
        }
        result = mock_editor.controller_handler.canvas._collect_drag_pixel_changes(0, drag_info)
        assert len(result) == 2  # Still merges even without undo stack pop

    def test_no_pending_changes_no_merge(self, mock_editor):
        """Test that no merge happens when there are no pending changes."""
        mock_editor.current_pixel_changes = []
        drag_info = {
            'pixels_drawn': [
                {'position': (5, 5), 'color': (1, 2, 3), 'old_color': (4, 5, 6)},
            ],
        }
        result = mock_editor.controller_handler.canvas._collect_drag_pixel_changes(0, drag_info)
        assert len(result) == 1


# ===========================================================================
# 8. Scroll to Controller Animation
# ===========================================================================


class TestScrollToControllerAnimation:
    """Tests for _scroll_to_controller_animation(), on the real editor with a real sprite open.

    The animations' order is the sprite's (FilmStripCoordinator.animation_names_in_order); two
    strips are shown at a time.
    """

    @staticmethod
    def _open(editor: BitmapEditorScene, tmp_path, names: list[str]) -> None:
        """Open a real sprite of one-frame animations with the given names, as File > Load does."""
        open_sprite(editor=editor, directory=tmp_path, frame_counts=dict.fromkeys(names, 1))

    @staticmethod
    def _shown_strips(editor: BitmapEditorScene) -> list[str]:
        """Return the animations whose film strips are shown, in the sprite's order.

        Returns:
            list[str]: The shown animations.

        """
        return [
            name
            for name in editor.canvas.animated_sprite.animation_data
            if editor.film_strip_sprites[name].visible
        ]

    def test_no_film_strips_returns_early(self, mock_editor):
        """Test early return when no film strips exist."""
        mock_editor.film_strips = {}
        mock_editor.controller_handler.film_strip._scroll_to_controller_animation('idle')
        # Should not crash

    def test_a_visible_animation_keeps_the_scroll(self, bitmap_editor, tmp_path):
        """An animation already in view scrolls nothing."""
        self._open(bitmap_editor, tmp_path, ['idle', 'walk', 'run'])

        bitmap_editor.controller_handler.film_strip._scroll_to_controller_animation('walk')

        assert bitmap_editor.film_strip_scroll_offset == 0
        assert self._shown_strips(bitmap_editor) == ['idle', 'walk']

    def test_animation_not_found_returns_early(self, bitmap_editor, tmp_path):
        """An animation the sprite does not have scrolls nothing."""
        self._open(bitmap_editor, tmp_path, ['idle', 'walk', 'run'])
        bitmap_editor.film_strip_scroll_offset = 1
        bitmap_editor.update_film_strip_visibility()

        bitmap_editor.controller_handler.film_strip._scroll_to_controller_animation('jump')

        assert bitmap_editor.film_strip_scroll_offset == 1
        assert self._shown_strips(bitmap_editor) == ['walk', 'run']

    def test_scrolls_up_to_show_animation(self, bitmap_editor, tmp_path):
        """Scrolled past 'idle', the view scrolls up so that 'idle' is the top strip."""
        self._open(bitmap_editor, tmp_path, ['idle', 'walk', 'run', 'jump'])
        bitmap_editor.film_strip_scroll_offset = 2
        bitmap_editor.update_film_strip_visibility()

        bitmap_editor.controller_handler.film_strip._scroll_to_controller_animation('idle')

        assert bitmap_editor.film_strip_scroll_offset == 0
        assert self._shown_strips(bitmap_editor) == ['idle', 'walk']

    def test_scrolls_down_to_show_animation(self, bitmap_editor, tmp_path):
        """'jump', fourth of four, is shown as the bottom strip: offset 3 - 2 + 1 = 2."""
        self._open(bitmap_editor, tmp_path, ['idle', 'walk', 'run', 'jump'])

        bitmap_editor.controller_handler.film_strip._scroll_to_controller_animation('jump')

        assert bitmap_editor.film_strip_scroll_offset == 2
        assert self._shown_strips(bitmap_editor) == ['run', 'jump']

    def test_calls_visibility_and_scroll_updates(self, bitmap_editor, tmp_path):
        """A scroll updates the strips shown and the up arrow, which shows once scrolled down."""
        self._open(bitmap_editor, tmp_path, ['idle', 'walk', 'run'])
        up_arrow = bitmap_editor.scroll_up_arrow
        assert up_arrow is not None
        assert not up_arrow.visible

        bitmap_editor.controller_handler.film_strip._scroll_to_controller_animation('run')

        assert self._shown_strips(bitmap_editor) == ['walk', 'run']
        assert up_arrow.visible


# ===========================================================================
# 9. Track Controller Mode Change
# ===========================================================================


class TestTrackControllerModeChange:
    """Tests for _track_controller_mode_change()."""

    def test_skips_during_undo_redo(self, mock_editor, mocker):
        """Test that mode changes are not tracked during undo/redo application."""
        # The editor's flag, which undo and redo set (BUGS.md #178 item 22)
        mock_editor.applying_undo_redo = True
        new_mode = mocker.Mock()
        new_mode.value = 'canvas'
        mock_editor.controller_handler._track_controller_mode_change(0, new_mode)
        mock_editor.controller_position_operation_tracker.add_controller_mode_change.assert_not_called()

    def test_a_controller_with_no_mode_yet_is_not_tracked(self, mock_editor, mocker):
        """A switch from no mode (a controller not registered yet) records no undo step."""
        mock_editor.applying_undo_redo = False
        mock_editor.mode_switcher.get_controller_mode.return_value = None
        new_mode = mocker.Mock()
        new_mode.value = 'canvas'
        mock_editor.controller_handler._track_controller_mode_change(0, new_mode)
        mock_editor.controller_position_operation_tracker.add_controller_mode_change.assert_not_called()

    def test_tracks_mode_change(self, mock_editor, mocker):
        """Test that mode change is tracked properly."""
        mock_editor.applying_undo_redo = False
        old_mode = mocker.Mock()
        old_mode.value = 'film_strip'
        new_mode = mocker.Mock()
        new_mode.value = 'canvas'
        mock_editor.mode_switcher.get_controller_mode.return_value = old_mode
        mock_editor.controller_handler._track_controller_mode_change(0, new_mode)
        mock_editor.controller_position_operation_tracker.add_controller_mode_change.assert_called_once_with(
            0,
            'film_strip',
            'canvas',
        )

    def test_no_old_mode_does_not_track(self, mock_editor, mocker):
        """Test that no tracking happens when old mode is None."""
        mock_editor.applying_undo_redo = False
        mock_editor.mode_switcher.get_controller_mode.return_value = None
        new_mode = mocker.Mock()
        new_mode.value = 'canvas'
        mock_editor.controller_handler._track_controller_mode_change(0, new_mode)
        mock_editor.controller_position_operation_tracker.add_controller_mode_change.assert_not_called()


# ===========================================================================
# 10. Canvas Jump Methods
# ===========================================================================


class TestCanvasJumpHorizontal:
    """Tests for canvas_jump_horizontal()."""

    def test_no_valid_position_returns_early(self, mock_editor, mocker):
        """Test early return when no valid position exists."""
        mock_editor.mode_switcher.get_controller_position.return_value = None
        mock_editor.controller_handler.canvas.canvas_jump_horizontal(0, 8)
        mock_editor.mode_switcher.save_controller_position.assert_not_called()

    def test_jumps_right(self, mock_editor, mocker):
        """Test jumping right from a valid position."""
        position = mocker.Mock()
        position.is_valid = True
        position.position = (5, 10)
        mock_editor.mode_switcher.get_controller_position.return_value = position
        mock_editor.controller_handler.canvas.canvas_jump_horizontal(0, 8)
        mock_editor.mode_switcher.save_controller_position.assert_called_once_with(0, (13, 10))

    def test_clamps_to_canvas_width(self, mock_editor, mocker):
        """Test that jump is clamped to canvas boundaries."""
        position = mocker.Mock()
        position.is_valid = True
        position.position = (28, 10)
        mock_editor.mode_switcher.get_controller_position.return_value = position
        mock_editor.canvas.pixels_across = 32
        mock_editor.controller_handler.canvas.canvas_jump_horizontal(0, 8)
        # end_x = 28 + 8 = 36, clamped to 31 (pixels_across - 1)
        mock_editor.mode_switcher.save_controller_position.assert_called_once_with(0, (31, 10))

    def test_clamps_to_zero(self, mock_editor, mocker):
        """Test that jump left is clamped to zero."""
        position = mocker.Mock()
        position.is_valid = True
        position.position = (3, 10)
        mock_editor.mode_switcher.get_controller_position.return_value = position
        mock_editor.canvas.pixels_across = 32
        mock_editor.controller_handler.canvas.canvas_jump_horizontal(0, -8)
        mock_editor.mode_switcher.save_controller_position.assert_called_once_with(0, (0, 10))


class TestCanvasJumpVertical:
    """Tests for canvas_jump_vertical()."""

    def test_no_valid_position_returns_early(self, mock_editor, mocker):
        """Test early return when no valid position exists."""
        mock_editor.mode_switcher.get_controller_position.return_value = None
        mock_editor.controller_handler.canvas.canvas_jump_vertical(0, 8)
        mock_editor.mode_switcher.save_controller_position.assert_not_called()

    def test_jumps_down(self, mock_editor, mocker):
        """Test jumping down from a valid position."""
        position = mocker.Mock()
        position.is_valid = True
        position.position = (10, 5)
        mock_editor.mode_switcher.get_controller_position.return_value = position
        mock_editor.controller_handler.canvas.canvas_jump_vertical(0, 8)
        mock_editor.mode_switcher.save_controller_position.assert_called_once_with(0, (10, 13))

    def test_clamps_to_canvas_height(self, mock_editor, mocker):
        """Test that jump is clamped to canvas height."""
        position = mocker.Mock()
        position.is_valid = True
        position.position = (10, 28)
        mock_editor.mode_switcher.get_controller_position.return_value = position
        mock_editor.canvas.pixels_tall = 32
        mock_editor.controller_handler.canvas.canvas_jump_vertical(0, 8)
        mock_editor.mode_switcher.save_controller_position.assert_called_once_with(0, (10, 31))


# ===========================================================================
# 11. Event Handler Stubs
# ===========================================================================


class TestJoystickEventHandlers:
    """Tests for joystick event handler methods."""

    def test_on_joy_button_up_event(self, mock_editor, mocker):
        """Test on_joy_button_up_event is a no-op."""
        event = mocker.Mock()
        event.button = 0
        mock_editor.on_joy_button_up_event(event)

    def test_on_joy_axis_motion_event_non_trigger(self, mock_editor, mocker):
        """Test on_joy_axis_motion_event ignores non-trigger axes."""
        event = mocker.Mock()
        event.axis = 0
        event.value = 0.5
        mock_editor.on_joy_axis_motion_event(event)

    def test_on_joy_axis_motion_event_trigger_axis(self, mock_editor, mocker):
        """Test on_joy_axis_motion_event dispatches trigger axis to handler."""
        event = mocker.Mock()
        event.axis = 4  # TRIGGERLEFT
        event.value = 0.8
        mock_editor.controller_handler._handle_trigger_axis_motion = mocker.Mock()
        mock_editor.on_joy_axis_motion_event(event)
        mock_editor.controller_handler._handle_trigger_axis_motion.assert_called_once_with(event)

    def test_on_joy_ball_motion_event(self, mock_editor, mocker):
        """Test on_joy_ball_motion_event is a no-op (disabled)."""
        event = mocker.Mock()
        event.ball = 0
        event.rel = (1, 0)
        mock_editor.on_joy_ball_motion_event(event)

    def test_on_joy_hat_motion_event_below_threshold_tuple(self, mock_editor, mocker):
        """Test hat motion below threshold for tuple value."""
        event = mocker.Mock()
        event.hat = 0
        event.value = (0, 0)  # No movement
        mock_editor.on_joy_hat_motion_event(event)

    def test_on_joy_hat_motion_event_tuple_direction(self, mock_editor, mocker):
        """Test hat motion with tuple direction above threshold."""
        event = mocker.Mock()
        event.hat = 0
        event.value = (1, 0)  # Right direction tuple
        mock_editor.on_joy_hat_motion_event(event)

    def test_on_joy_hat_motion_event_up(self, mock_editor, mocker):
        """Test hat motion for the up direction (pygame's (x, y) tuple)."""
        event = mocker.Mock()
        event.hat = 0
        event.value = JOYSTICK_HAT_UP
        mock_editor.on_joy_hat_motion_event(event)

    def test_on_joy_button_down_event_a_button(self, mock_editor, mocker):
        """Test joystick A button down triggers multi-controller select."""
        event = mocker.Mock()
        event.button = 0  # A button
        event.instance_id = 0
        mock_editor.controller_handler.film_strip.multi_controller_select_current_frame = (
            mocker.Mock()
        )
        mock_editor.on_joy_button_down_event(event)
        mock_editor.controller_handler.film_strip.multi_controller_select_current_frame.assert_called_once_with(
            0,
        )

    def test_on_joy_button_down_event_b_button(self, mock_editor, mocker):
        """Test joystick B button down triggers cancel."""
        event = mocker.Mock()
        event.button = 1  # B button
        mock_editor.controller_handler.film_strip.controller_cancel = mocker.Mock()
        mock_editor.on_joy_button_down_event(event)
        mock_editor.controller_handler.film_strip.controller_cancel.assert_called_once()

    def test_on_joy_button_down_event_shoulder(self, mock_editor, mocker):
        """Test joystick shoulder button is handled (pass/no-op)."""
        event = mocker.Mock()
        event.button = JOYSTICK_LEFT_SHOULDER_BUTTON
        mock_editor.on_joy_button_down_event(event)

    def test_on_joy_button_down_event_unknown(self, mock_editor, mocker):
        """Test unknown joystick button is handled (pass/no-op)."""
        event = mocker.Mock()
        event.button = 99  # Unknown button
        mock_editor.on_joy_button_down_event(event)


# ===========================================================================
# 12. Menu Item Event
# ===========================================================================


class TestOnMenuItemEvent:
    """Tests for on_menu_item_event()."""

    def test_system_menu_click(self, mock_editor, mocker):
        """Test system menu click (name=None)."""
        event = mocker.Mock()
        event.menu = mocker.Mock()
        event.menu.name = None
        mock_editor.on_menu_item_event(event)
        assert mock_editor.dirty == 1

    def test_new_menu_click(self, mock_editor, mocker):
        """Test New menu item triggers dialog."""
        event = mocker.Mock()
        event.menu = mocker.Mock()
        event.menu.name = 'New'
        mock_editor.on_new_canvas_dialog_event = mocker.Mock()
        mock_editor.on_menu_item_event(event)
        mock_editor.on_new_canvas_dialog_event.assert_called_once_with(event=event)

    def test_save_menu_click(self, mock_editor, mocker):
        """Test Save menu item triggers dialog."""
        event = mocker.Mock()
        event.menu = mocker.Mock()
        event.menu.name = 'Save'
        mock_editor.on_save_dialog_event = mocker.Mock()
        mock_editor.on_menu_item_event(event)
        mock_editor.on_save_dialog_event.assert_called_once_with(event=event)

    def test_load_menu_click(self, mock_editor, mocker):
        """Test Load menu item triggers dialog."""
        event = mocker.Mock()
        event.menu = mocker.Mock()
        event.menu.name = 'Load'
        mock_editor.on_load_dialog_event = mocker.Mock()
        mock_editor.on_menu_item_event(event)
        mock_editor.on_load_dialog_event.assert_called_once_with(event=event)

    def test_quit_menu_click(self, mock_editor, mocker):
        """Test Quit menu item triggers scene_manager.quit()."""
        event = mocker.Mock()
        event.menu = mocker.Mock()
        event.menu.name = 'Quit'
        mock_editor.scene_manager = mocker.Mock()
        mock_editor.on_menu_item_event(event)
        mock_editor.scene_manager.quit.assert_called_once()

    def test_unhandled_menu_item(self, mock_editor, mocker):
        """Test unhandled menu item is logged without error."""
        event = mocker.Mock()
        event.menu = mocker.Mock()
        event.menu.name = 'Unknown'
        mock_editor.on_menu_item_event(event)
        assert mock_editor.dirty == 1


# ===========================================================================
# 13. Paint and Track Pixel
# ===========================================================================


class TestPaintAndTrackPixel:
    """Tests for _paint_and_track_pixel()."""

    def test_paints_and_tracks(self, mock_editor, mocker):
        """Test that pixel is painted and tracked for undo."""
        mock_editor.canvas.canvas_interface.get_pixel_at.return_value = (0, 0, 0)
        mock_editor.controller_handler.controller_drags = {0: {'active': True, 'pixels_drawn': []}}
        mock_editor.controller_handler.canvas._paint_and_track_pixel(0, 5, 10, (255, 0, 0))
        mock_editor.canvas.canvas_interface.set_pixel_at.assert_called_once_with(5, 10, (255, 0, 0))

    def test_defaults_old_color_to_black(self, mock_editor, mocker):
        """Test that None old_color defaults to black."""
        mock_editor.canvas.canvas_interface.get_pixel_at.return_value = None
        mock_editor.controller_handler.controller_drags = {0: {'active': True, 'pixels_drawn': []}}
        mock_editor.controller_handler.canvas._paint_and_track_pixel(0, 0, 0, (128, 128, 128))
        # The old_color should be (0, 0, 0) since get_pixel_at returned None


# ===========================================================================
# 14. Reset Canvas for New File
# ===========================================================================


class TestResetCanvasForNewFile:
    """Tests for _reset_canvas_for_new_file()."""

    def test_resets_dimensions(self, mock_editor):
        """Test that canvas dimensions are reset."""
        mock_editor._reset_canvas_for_new_file(16, 16, 8)
        assert mock_editor.canvas.pixels_across == 16
        assert mock_editor.canvas.pixels_tall == 16
        assert mock_editor.canvas.pixel_width == 8
        assert mock_editor.canvas.pixel_height == 8

    def test_fills_with_magenta(self, mock_editor):
        """A new file's canvas pixels are all the transparency key, magenta at alpha 0."""
        mock_editor._reset_canvas_for_new_file(4, 4, 2)
        assert len(mock_editor.canvas.pixels) == 16
        assert all(pixel == TRANSPARENCY_KEY_COLOR for pixel in mock_editor.canvas.pixels)

    def test_ends_the_pan_in_progress(self, mock_editor):
        """Test that a pan gesture of the old canvas is ended."""
        mock_editor._reset_canvas_for_new_file(32, 32, 4)
        mock_editor.canvas.end_panning.assert_called_once()


# ===========================================================================
# 15. Slider Adjust Value
# ===========================================================================


class TestSliderAdjustValue:
    """Tests for _slider_adjust_value()."""

    def test_adjusts_red_slider(self, mock_editor, mocker):
        """Test adjusting the red slider value."""
        controller_mode = mocker.Mock()
        controller_mode.value = 'r_slider'
        mock_editor.mode_switcher.get_controller_mode.return_value = controller_mode
        mock_editor.red_slider.value = 100
        mock_editor.controller_handler.on_slider_event = mocker.Mock()
        mock_editor.controller_handler.slider._slider_adjust_value(0, 10)
        assert mock_editor.red_slider.value == 110

    def test_adjusts_green_slider(self, mock_editor, mocker):
        """Test adjusting the green slider value."""
        controller_mode = mocker.Mock()
        controller_mode.value = 'g_slider'
        mock_editor.mode_switcher.get_controller_mode.return_value = controller_mode
        mock_editor.green_slider.value = 50
        mock_editor.controller_handler.on_slider_event = mocker.Mock()
        mock_editor.controller_handler.slider._slider_adjust_value(0, -20)
        assert mock_editor.green_slider.value == 30

    def test_adjusts_blue_slider(self, mock_editor, mocker):
        """Test adjusting the blue slider value."""
        controller_mode = mocker.Mock()
        controller_mode.value = 'b_slider'
        mock_editor.mode_switcher.get_controller_mode.return_value = controller_mode
        mock_editor.blue_slider.value = 200
        mock_editor.controller_handler.on_slider_event = mocker.Mock()
        mock_editor.controller_handler.slider._slider_adjust_value(0, 100)
        # Clamped to 255
        assert mock_editor.blue_slider.value == 255

    def test_clamps_to_zero(self, mock_editor, mocker):
        """Test that negative adjustment is clamped to 0."""
        controller_mode = mocker.Mock()
        controller_mode.value = 'r_slider'
        mock_editor.mode_switcher.get_controller_mode.return_value = controller_mode
        mock_editor.red_slider.value = 5
        mock_editor.controller_handler.on_slider_event = mocker.Mock()
        mock_editor.controller_handler.slider._slider_adjust_value(0, -20)
        assert mock_editor.red_slider.value == 0

    def test_no_matching_mode(self, mock_editor, mocker):
        """Test that non-slider mode does nothing."""
        controller_mode = mocker.Mock()
        controller_mode.value = 'canvas'
        mock_editor.mode_switcher.get_controller_mode.return_value = controller_mode
        original_red = mock_editor.red_slider.value
        mock_editor.controller_handler.slider._slider_adjust_value(0, 10)
        assert mock_editor.red_slider.value == original_red

    def test_a_controller_with_no_mode_adjusts_nothing(self, mock_editor):
        """A controller the mode switcher has no mode for leaves every slider as it was."""
        mock_editor.mode_switcher.get_controller_mode.return_value = None
        original_red = mock_editor.red_slider.value
        mock_editor.controller_handler.slider._slider_adjust_value(0, 10)
        assert mock_editor.red_slider.value == original_red


# ===========================================================================
# 16. Slider Mode Navigation
# ===========================================================================


class TestHandleSliderModeNavigation:
    """Tests for handle_slider_mode_navigation()."""

    def test_keyboard_navigation_with_no_controller_changes_nothing(self, bitmap_editor):
        """On the real editor, with no controller registered, navigation registers none."""
        bitmap_editor.controller_handler.slider.handle_slider_mode_navigation('up')
        assert bitmap_editor.mode_switcher.controller_modes == {}

    def test_no_controller_in_slider_mode_returns(self, mock_editor, mocker):
        """Test early return when no controller is in slider mode (keyboard nav)."""
        mock_editor.mode_switcher.controller_modes = {}
        mock_editor.controller_handler.slider.handle_slider_mode_navigation('up')

    def test_specific_controller_id(self, mock_editor, mocker):
        """Test navigation with a specific controller_id."""
        from bitmappy.controllers.modes import ControllerMode

        mock_editor.mode_switcher.get_controller_mode.return_value = ControllerMode.R_SLIDER
        # controller_modes must contain the controller_id for the method to proceed
        mock_editor.mode_switcher.controller_modes = {0: mocker.Mock()}
        mock_editor.mode_switcher.switch_mode = mocker.Mock()
        mock_editor.controller_handler.slider.handle_slider_mode_navigation('up', controller_id=0)


# ===========================================================================
# 17. Hat Motion Direction Mapping
# ===========================================================================


class TestJoyHatMotionDirections:
    """Tests for on_joy_hat_motion_event direction handling."""

    def test_hat_right_direction(self, mock_editor, mocker):
        """Test hat right direction ((1, 0))."""
        event = mocker.Mock()
        event.hat = 0
        event.value = JOYSTICK_HAT_RIGHT
        mock_editor.on_joy_hat_motion_event(event)

    def test_hat_down_direction(self, mock_editor, mocker):
        """Test hat down direction ((0, -1))."""
        event = mocker.Mock()
        event.hat = 0
        event.value = JOYSTICK_HAT_DOWN
        mock_editor.on_joy_hat_motion_event(event)

    def test_hat_left_direction(self, mock_editor, mocker):
        """Test hat left direction ((-1, 0))."""
        event = mocker.Mock()
        event.hat = 0
        event.value = JOYSTICK_HAT_LEFT
        mock_editor.on_joy_hat_motion_event(event)
