"""Tests for BitmapEditorScene methods in glitchygames/tools/bitmappy.py.

Covers uncovered regions including:
- Film strip management methods
- Event handlers (slider, keyboard, menu, controller)
- Frame navigation and selection
- Undo/redo operations
- AI-related methods
- Canvas operations
- Multi-controller methods
"""

import argparse
import contextlib
import functools
import hashlib
import json
import logging
import random
import re
import time
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pygame
import pytest
from src.apps.bitmappy.tests.film_strip_support import make_real_animated_sprite
from src.apps.bitmappy.tests.real_editor_support import open_sprite
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    load_sprite_into_open_canvas,
    running_editor_manager,
    running_editor_with_devices,
    running_editor_with_posted_input,
)

from bitmappy import editor as bitmappy
from bitmappy import editor_setup as bitmappy_setup
from bitmappy.ai_manager import AIManager
from bitmappy.controllers.event_handler import ControllerEventHandler
from bitmappy.controllers.manager import ControllerStatus
from bitmappy.controllers.modes import ControllerMode
from bitmappy.editor import BitmapEditorScene
from bitmappy.file_io import FileIOManager
from bitmappy.film_strip_coordinator import FilmStripCoordinator
from bitmappy.frame_operations import FrameOperationManager
from bitmappy.history.undo_redo import OperationType
from bitmappy.models import AIRequestState, AIResponse
from bitmappy.scroll_arrow import ScrollArrowSprite
from bitmappy.slider_manager import SliderManager
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.engine_context import EngineContext
from glitchygames.render_target import set_render_target
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.testing import regressed_seeds
from glitchygames.ui import MenuItem
from glitchygames.ui.checkerboard import (
    CHECKERBOARD_DARK,
    CHECKERBOARD_LIGHT,
    TRANSPARENCY_MAGENTA,
)
from glitchygames.ui.dialogs import (
    ConfirmationDialogScene,
    DeleteAnimationDialogScene,
    DeleteFrameDialogScene,
    NewCanvasDialogScene,
)
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import IDLE_FRAMES

# The stand-in pad's instance id; the editor gives it slot 0 when it finds it
PAD = STAND_IN_PAD.instance_id


@pytest.fixture
def idle_editor():
    """The real editor running in the engine's frame harness, settled.

    Each event its tests send is posted as a player's input (``post_input_event``) and
    delivered by the engine's own frame (``process_events``).

    Yields:
        UndoingEditor: The editor.

    """
    with running_editor_with_posted_input(UndoingEditor) as editor:
        editor.settle()
        yield editor


@pytest.fixture
def pad_editor():
    """The real editor running with the stand-in pad plugged in (auto input mode), settled.

    Yields:
        DeviceDrivenEditor: The editor.

    """
    with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
        editor.settle()
        yield editor


def _pad_in_mode(editor, mode: ControllerMode) -> None:
    """Make the pad's slot (0) assigned and in a mode, as presses would leave it."""
    scene = editor.scene
    manager = scene.multi_controller_manager
    manager.controllers[PAD].status = ControllerStatus.ACTIVE
    manager.assigned_controllers[PAD] = 0
    scene.mode_switcher.unregister_controller(0)
    scene.mode_switcher.register_controller(0, mode)


def _make_event(**kwargs):
    """Create a simple namespace event that supports attribute access like HashableEvent.

    Returns:
        SimpleNamespace: Event-like object with the given attributes.

    """
    return SimpleNamespace(**kwargs)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _setup_sliders(editor, mocker):
    """Configure mock sliders and their bounding boxes on the editor."""
    slider_configs = [
        ('red_slider', 128, '128', (13, 550, 256, 9), 'red_slider_bbox', (10, 548, 260, 13)),
        ('green_slider', 64, '64', (13, 560, 256, 9), 'green_slider_bbox', (10, 558, 260, 13)),
        ('blue_slider', 32, '32', (13, 570, 256, 9), 'blue_slider_bbox', (10, 568, 260, 13)),
        ('alpha_slider', 255, '255', (13, 540, 256, 9), 'alpha_slider_bbox', (10, 538, 260, 13)),
    ]

    # The real __init__ (it only declares the manager's own state); setup is not run
    slider_manager = SliderManager(editor)
    slider_manager.log = mocker.Mock()

    for slider_name, value, text, text_rect, bbox_name, bbox_rect in slider_configs:
        slider = mocker.Mock()
        slider.value = value
        slider.text_sprite = mocker.Mock()
        slider.text_sprite.is_active = False
        slider.text_sprite.text = text
        slider.text_sprite.rect = pygame.Rect(*text_rect)
        setattr(editor, slider_name, slider)

        bbox = mocker.Mock()
        bbox.visible = False
        bbox.rect = pygame.Rect(*bbox_rect)
        # A real, fully transparent surface, as setup_sliders_and_color_well gives each box
        bbox.image = pygame.Surface(bbox.rect.size, flags=pygame.SRCALPHA, depth=32)
        bbox.image.fill((0, 0, 0, 0))
        # Bounding boxes are now owned by the SliderManager
        setattr(slider_manager, bbox_name, bbox)

    editor._slider_manager = slider_manager


def _setup_canvas(editor, mocker):
    """Configure mock canvas and animated sprite on the editor."""
    editor.canvas = mocker.Mock()
    editor.canvas.pixels_across = 32
    editor.canvas.pixels_tall = 32
    editor.canvas.active_color = (128, 64, 32, 255)
    editor.canvas.canvas_interface = mocker.Mock()
    editor.canvas.pixels = [(255, 0, 255)] * (32 * 32)
    editor.canvas.current_animation = 'default'
    editor.canvas.current_frame = 0
    # No pan gesture in progress and not erasing, as on a real canvas (a Mock attribute would
    # look like one, and is truthy)
    editor.canvas.pan_session = None
    editor.canvas.erasing = False
    editor.canvas.pixel_width = 10
    editor.canvas.pixel_height = 10
    editor.canvas.rect = pygame.Rect(0, 24, 320, 320)

    mock_frame_0 = mocker.Mock()
    mock_frame_0.get_pixel_data.return_value = [(255, 0, 255)] * (32 * 32)
    mock_frame_0.get_size.return_value = (32, 32)
    mock_frame_0.duration = 0.5

    mock_frame_1 = mocker.Mock()
    mock_frame_1.get_pixel_data.return_value = [(255, 0, 255)] * (32 * 32)
    mock_frame_1.get_size.return_value = (32, 32)
    mock_frame_1.duration = 0.5

    editor.canvas.animated_sprite = mocker.Mock()
    editor.canvas.animated_sprite.animation_data = {
        'default': [mock_frame_0, mock_frame_1],
    }
    editor.canvas.animated_sprite.frame_manager = mocker.Mock()
    editor.canvas.animated_sprite.frame_manager.current_animation = 'default'
    editor.canvas.animated_sprite.frame_manager.current_frame = 0


def _setup_editor_state(editor, mocker):
    """Configure controller, undo/redo, film strip, and miscellaneous state."""
    editor.multi_controller_manager = mocker.Mock()
    editor.controller_selections = {}
    editor.mode_switcher = mocker.Mock()
    editor.mode_switcher.controller_modes = {}
    editor.visual_collision_manager = mocker.Mock()

    editor.undo_redo_manager = mocker.Mock()
    editor.undo_redo_manager.undo_stack = []
    editor.canvas_operation_tracker = mocker.Mock()
    editor.film_strip_operation_tracker = mocker.Mock()
    editor.controller_position_operation_tracker = mocker.Mock()
    editor.current_pixel_changes_dict = {}
    editor.applying_undo_redo = False
    editor.selection_recording_paused = False

    editor.controller_handler = ControllerEventHandler(editor)
    # Controller handler code references self.editor.* for state
    editor.controller_drags = editor.controller_handler.controller_drags
    editor.canvas_continuous_movements = editor.controller_handler.canvas_continuous_movements
    editor.slider_continuous_adjustments = editor.controller_handler.slider_continuous_adjustments
    editor.film_strips = {}
    editor.film_strip_sprites = {}
    editor.film_strip_scroll_offset = 0
    # Set by the real __init__ (None until the strips and their arrow are made)
    editor.scroll_up_arrow = None
    editor.film_strip_widget = None
    editor.max_visible_strips = 2
    editor.is_dragging_film_strips = False
    editor.film_strip_drag_start_y = None
    editor.film_strip_drag_start_offset = None
    editor.animated_sprite = mocker.Mock()
    editor.selected_animation = 'default'
    editor.selected_frame = 0
    editor.selected_frame_visible = True
    editor.selected_strip = None

    # Frame operations manager (extracted subsystem)
    from bitmappy.frame_operations import FrameOperationManager

    editor._frame_operations = FrameOperationManager(editor)

    editor.screen = mocker.Mock()
    editor.all_sprites = mocker.Mock()
    editor.scene_manager = mocker.Mock()
    editor.game_engine = mocker.Mock()
    editor.game_engine.scene_manager = mocker.Mock()
    editor.next_scene = None
    editor.sprites_at_position = mocker.Mock(return_value=[])
    # Scene's pointer capture, as Scene.__init__ starts it: no press noted, no kept release
    editor.forget_mouse_presses()
    editor._kept_event_being_delivered = None

    editor._last_debug_controller_animation = ''
    editor._last_debug_controller_frame = -1
    editor._last_debug_keyboard_animation = ''
    editor._last_debug_keyboard_frame = -1
    _setup_late_state(editor)


def _setup_late_state(editor):
    """Declare what the real __init__ sets to its empty value (voice, debug state)."""
    editor.voice_manager = None
    editor._debug_animation_counter = 0
    editor._last_animation_log_time = None
    editor._last_animation_frame = None


def _setup_ai_state(editor, mocker):
    """Configure AI-related and debug text state on the editor."""
    editor.debug_text = mocker.Mock()
    editor.debug_text.text = ''
    editor.debug_text.rect = pygame.Rect(400, 400, 300, 186)

    editor.ai_label = mocker.Mock()
    editor.ai_label.rect = pygame.Rect(400, 380, 300, 20)

    # Set up AI integration manager (extracted subsystem)
    ai_integration = AIManager.__new__(AIManager)
    ai_integration.editor = editor
    ai_integration.log = mocker.Mock()
    ai_integration.pending_ai_requests = {}
    ai_integration.ai_request_queue = None
    ai_integration.ai_response_queue = None
    ai_integration.ai_process = None
    ai_integration.last_successful_sprite_content = None
    ai_integration.last_conversation_history = None
    ai_integration.glyph_for_color = {}
    editor._ai_integration = ai_integration

    editor.slider_input_format = '%d'


# Text a text box held before an action clears it (typed str: what the box can hold)
EARLIER_TEXT: str = 'previous text'


class _RecordedAction:
    """An undo step that does nothing: an action an editor records (UndoRedoCommand)."""

    operation_type = OperationType.CANVAS_PIXEL_CHANGE
    timestamp = 0.0
    description = 'the action'

    def execute(self) -> bool:
        """Do nothing, successfully.

        Returns:
            bool: True.

        """
        return True

    def undo(self) -> bool:
        """Undo nothing, successfully.

        Returns:
            bool: True.

        """
        return True


@pytest.fixture
def mock_editor(mocker):
    """Create a minimal BitmapEditorScene with heavy dependencies mocked out.

    Returns:
        BitmapEditorScene: A mock editor scene instance with all dependencies mocked.

    """
    mocker.patch.object(BitmapEditorScene, '__init__', return_value=None)

    # Mock the screenshot property from Scene base class so it can be set as an attribute
    from glitchygames.scenes.scene import Scene

    mocker.patch.object(
        Scene,
        'screenshot',
        new_callable=lambda: property(
            fget=lambda self: getattr(self, '_screenshot', mocker.Mock()),
            fset=lambda self, value: setattr(self, '_screenshot', value),
        ),
    )

    editor = BitmapEditorScene.__new__(BitmapEditorScene)
    editor._screenshot = mocker.Mock()

    editor.options = {'size': '32x32', 'debug_events': False, 'no_unhandled_events': True}
    editor.dirty = 0
    editor.screen_width = 800
    editor.screen_height = 600
    editor.dt = 0.016

    editor.color_well = mocker.Mock()
    editor.color_well.active_color = (128, 64, 32, 255)
    editor.color_well.dirty = 0
    editor.color_well.rect = pygame.Rect(300, 540, 40, 40)

    _setup_sliders(editor, mocker)
    _setup_canvas(editor, mocker)
    # Nothing unsaved (the canvas answers one fingerprint every time): a new canvas asks nothing
    editor._saved_content_fingerprint = editor.canvas.content_fingerprint()
    _setup_editor_state(editor, mocker)
    _setup_ai_state(editor, mocker)

    # -- Film strip coordinator (extracted subsystem) --
    from bitmappy.film_strip_coordinator import FilmStripCoordinator

    editor.film_strip_coordinator = FilmStripCoordinator(editor)

    return editor


def _open_in_editor(
    editor: BitmapEditorScene, tmp_path: Path, frame_counts: dict[str, int]
) -> FilmStripCoordinator:
    """Open a sprite with the given animations in the real editor, as File > Load does.

    The editor builds a real film strip per animation and selects frame 0 of the first.

    Returns:
        FilmStripCoordinator: The editor's own coordinator.

    """
    open_sprite(editor=editor, directory=tmp_path, frame_counts=frame_counts)
    return editor.film_strip_coordinator


def _visible_strip_names(editor: BitmapEditorScene) -> list[str]:
    """Return the animations whose film strip sprite is shown, in the sprite's order."""
    return [
        name
        for name in editor.canvas.animated_sprite.animation_data
        if editor.film_strip_sprites[name].visible
    ]


# ===========================================================================
# 1. Slider Event Handling (on_slider_event)
# ===========================================================================


class TestOnSliderEvent:
    """Tests for on_slider_event."""

    def test_slider_event_red(self, mock_editor):
        """Red slider event updates red slider value."""
        trigger = _make_event(name='R', value=200)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.red_slider.value == 200

    def test_slider_event_green(self, mock_editor):
        """Green slider event updates green slider value."""
        trigger = _make_event(name='G', value=100)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.green_slider.value == 100

    def test_slider_event_blue(self, mock_editor):
        """Blue slider event updates blue slider value."""
        trigger = _make_event(name='B', value=50)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.blue_slider.value == 50

    def test_slider_event_alpha(self, mock_editor):
        """Alpha slider event updates alpha slider value."""
        trigger = _make_event(name='A', value=128)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.alpha_slider.value == 128

    def test_slider_event_clamps_below_zero(self, mock_editor):
        """Slider value is clamped to minimum 0; the trigger event is left unchanged."""
        trigger = _make_event(name='R', value=-10)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.red_slider.value == 0
        assert trigger.value == -10

    def test_slider_event_clamps_above_255(self, mock_editor):
        """Slider value is clamped to maximum 255; the trigger event is left unchanged."""
        trigger = _make_event(name='G', value=300)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.green_slider.value == 255
        assert trigger.value == 300

    def test_slider_event_updates_color_well(self, mock_editor):
        """Slider event updates the color well active_color."""
        trigger = _make_event(name='R', value=200)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.color_well.active_color == (200, 64, 32, 255)

    def test_slider_event_updates_canvas_active_color(self, mock_editor):
        """Slider event updates the canvas active_color."""
        trigger = _make_event(name='B', value=100)
        mock_editor.on_slider_event(trigger=trigger)
        assert mock_editor.canvas.active_color == (128, 64, 100, 255)


# ===========================================================================
# 2. Clear AI Sprite Box
# ===========================================================================


class TestClearAiSpriteBox:
    """Tests for clear_ai_sprite_box."""

    def test_clears_debug_text(self, mock_editor):
        """Clears the debug text box content."""
        mock_editor.debug_text.text = EARLIER_TEXT
        mock_editor.clear_ai_sprite_box()
        assert not mock_editor.debug_text.text


# ===========================================================================
# 3. Film Strip Mouse Area Detection
# ===========================================================================


class TestIsMouseInFilmStripArea:
    """Tests for _is_mouse_in_film_strip_area."""

    def test_no_film_strip_sprites(self, mock_editor):
        """Returns False when no film strip sprites exist."""
        mock_editor.film_strip_sprites = {}
        result = mock_editor.film_strip_coordinator.is_mouse_in_film_strip_area((500, 100))
        assert result is False

    def test_mouse_inside_film_strip(self, mock_editor, mocker):
        """Returns True when mouse is inside a film strip sprite."""
        film_strip_sprite = mocker.Mock()
        # Use a real Rect that will contain the test point (500, 100)
        film_strip_sprite.rect = pygame.Rect(400, 24, 400, 180)
        mock_editor.film_strip_sprites = {'default': film_strip_sprite}
        result = mock_editor.film_strip_coordinator.is_mouse_in_film_strip_area((500, 100))
        assert result is True

    def test_mouse_outside_film_strip(self, mock_editor, mocker):
        """Returns False when mouse is outside all film strip sprites."""
        film_strip_sprite = mocker.Mock()
        film_strip_sprite.rect = pygame.Rect(400, 24, 400, 180)
        mock_editor.film_strip_sprites = {'default': film_strip_sprite}
        result = mock_editor.film_strip_coordinator.is_mouse_in_film_strip_area((100, 100))
        assert result is False


# ===========================================================================
# 4. Film Strip Drag Scroll
# ===========================================================================


class TestHandleFilmStripDragScroll:
    """Tests for _handle_film_strip_drag_scroll."""

    def test_not_dragging(self, mock_editor):
        """Does nothing when not dragging."""
        mock_editor.is_dragging_film_strips = False
        mock_editor.film_strip_coordinator.handle_film_strip_drag_scroll(200)
        # Should not raise and nothing changes

    def test_no_start_y(self, mock_editor):
        """Does nothing when drag_start_y is None."""
        mock_editor.is_dragging_film_strips = True
        mock_editor.film_strip_drag_start_y = None
        mock_editor.film_strip_coordinator.handle_film_strip_drag_scroll(200)

    def test_no_start_offset(self, mock_editor, mocker):
        """Does nothing when drag_start_offset is None."""
        mock_editor.is_dragging_film_strips = True
        mock_editor.film_strip_drag_start_y = 100
        mock_editor.film_strip_drag_start_offset = None
        mocker.patch.object(mock_editor, 'update_film_strip_visibility')
        mocker.patch.object(mock_editor, 'update_scroll_arrows')
        mock_editor.film_strip_coordinator.handle_film_strip_drag_scroll(200)
        # Should return early without updating

    def test_drag_scrolls_down(self, bitmap_editor, tmp_path):
        """Dragging downward increases scroll offset, and the later strips are shown."""
        coordinator = _open_in_editor(
            bitmap_editor, tmp_path, {'anim1': 1, 'anim2': 1, 'anim3': 1, 'anim4': 1}
        )
        bitmap_editor.is_dragging_film_strips = True
        bitmap_editor.film_strip_drag_start_y = 100
        bitmap_editor.film_strip_drag_start_offset = 0

        coordinator.handle_film_strip_drag_scroll(300)

        assert bitmap_editor.film_strip_scroll_offset == 2
        assert _visible_strip_names(bitmap_editor) == ['anim3', 'anim4']


# ===========================================================================
# 5. Select Initial Film Strip
# ===========================================================================


class TestSelectInitialFilmStrip:
    """Tests for _select_initial_film_strip."""

    def test_no_film_strips(self, mock_editor):
        """Does nothing when no film strips exist."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_coordinator._select_initial_film_strip()
        # Should not raise

    def test_selects_first_animation(self, bitmap_editor, tmp_path):
        """Selects the first animation and frame 0, and the canvas shows it."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'walk': 1, 'idle': 2})
        # Move the selection away from the first animation first
        bitmap_editor.canvas.show_frame('idle', 1)
        bitmap_editor.selected_animation = 'idle'
        bitmap_editor.selected_frame = 1

        coordinator._select_initial_film_strip()

        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_animation == 'walk'
        assert bitmap_editor.canvas.current_frame == 0

    def test_marks_strips_dirty(self, bitmap_editor, tmp_path):
        """Marks all film strip widgets as dirty after selection."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})
        for widget in bitmap_editor.film_strips.values():
            widget.force_redraw = False

        coordinator._select_initial_film_strip()

        assert all(widget.force_redraw for widget in bitmap_editor.film_strips.values())


# ===========================================================================
# 6. Update Film Strip Visibility
# ===========================================================================


class TestUpdateFilmStripVisibility:
    """Tests for update_film_strip_visibility."""

    def test_no_film_strips_does_nothing(self, mock_editor):
        """Does nothing when no film strips exist."""
        mock_editor.film_strips = {}
        mock_editor.update_film_strip_visibility()

    def test_hides_all_then_shows_visible(self, bitmap_editor, tmp_path):
        """Hides all strips then shows only visible range."""
        _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        # Every strip shown, so the call has to hide the one past the visible range
        for strip_sprite in bitmap_editor.film_strip_sprites.values():
            strip_sprite.visible = True

        bitmap_editor.update_film_strip_visibility()

        # With scroll_offset=0 and max_visible=2, only 'a' and 'b' should be visible
        assert _visible_strip_names(bitmap_editor) == ['a', 'b']


# ===========================================================================
# 7. Navigate Frame
# ===========================================================================


class TestNavigateFrame:
    """Tests for _navigate_frame."""

    def test_animation_with_no_frames_does_nothing(self, bitmap_editor, tmp_path):
        """An animation with no frames has nowhere to go."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'idle': 2})
        # A sprite file cannot hold an animation of no frames: give the sprite one directly
        bitmap_editor.canvas.animated_sprite.add_animation('empty', [])
        bitmap_editor.canvas.current_animation = 'empty'
        bitmap_editor.selected_frame = 0

        coordinator._navigate_frame(1)

        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_animation == 'empty'

    def test_no_current_animation(self, mock_editor):
        """Does nothing when no animation is selected."""
        mock_editor.canvas.current_animation = ''
        mock_editor.film_strip_coordinator._navigate_frame(1)
        mock_editor.canvas.show_frame.assert_not_called()

    def test_navigate_forward(self, mock_editor, mocker):
        """Navigates to next frame."""
        mock_strip = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mocker.Mock()}
        mock_editor.film_strip_coordinator._navigate_frame(1)
        assert mock_editor.selected_frame == 1
        mock_editor.canvas.show_frame.assert_called_with('default', 1)

    def test_navigate_backward_wraps(self, mock_editor, mocker):
        """Navigates backward with wrapping."""
        mock_strip = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mocker.Mock()}
        mock_editor.selected_frame = 0
        mock_editor.film_strip_coordinator._navigate_frame(-1)
        # 2 frames, (0 + -1) % 2 = 1
        assert mock_editor.selected_frame == 1

    def test_navigate_forward_wraps(self, mock_editor, mocker):
        """Navigates forward with wrapping past the last frame."""
        mock_strip = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mocker.Mock()}
        mock_editor.selected_frame = 1
        mock_editor.film_strip_coordinator._navigate_frame(1)
        # 2 frames, (1 + 1) % 2 = 0
        assert mock_editor.selected_frame == 0

    def test_animation_not_in_sprite(self, mock_editor):
        """Does nothing when animation name is not in animated sprite."""
        mock_editor.canvas.current_animation = 'nonexistent'
        mock_editor.film_strip_coordinator._navigate_frame(1)
        mock_editor.canvas.show_frame.assert_not_called()


# ===========================================================================
# 8. Scroll Film Strips
# ===========================================================================


class TestScrollFilmStrips:
    """Tests for scroll_film_strips_up and scroll_film_strips_down."""

    def test_scroll_up_decreases_offset(self, mock_editor, mocker):
        """Scrolling up decreases offset."""
        mock_editor.film_strip_scroll_offset = 1
        mocker.patch.object(mock_editor, 'update_film_strip_visibility')
        mock_editor.scroll_film_strips_up()
        assert mock_editor.film_strip_scroll_offset == 0

    def test_scroll_up_stops_at_zero(self, mock_editor, mocker):
        """Scrolling up does not go below zero."""
        mock_editor.film_strip_scroll_offset = 0
        mock_editor.scroll_film_strips_up()
        assert mock_editor.film_strip_scroll_offset == 0

    def test_scroll_down_increases_offset(self, bitmap_editor, tmp_path):
        """Scrolling down increases offset and shows the next strip."""
        _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1, 'd': 1})
        assert bitmap_editor.film_strip_scroll_offset == 0

        bitmap_editor.scroll_film_strips_down()

        assert bitmap_editor.film_strip_scroll_offset == 1
        assert _visible_strip_names(bitmap_editor) == ['b', 'c']

    def test_scroll_down_stops_at_max(self, bitmap_editor, tmp_path):
        """Scrolling down does not exceed max scroll."""
        _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.scroll_film_strips_down()
        # max_scroll = max(0, 3 - 2) = 1, already at 1
        assert bitmap_editor.film_strip_scroll_offset == 1

        bitmap_editor.scroll_film_strips_down()

        assert bitmap_editor.film_strip_scroll_offset == 1
        assert _visible_strip_names(bitmap_editor) == ['b', 'c']


# ===========================================================================
# 9. Select First/Last Visible Film Strip
# ===========================================================================


class TestSelectVisibleFilmStrips:
    """Tests for _select_first_visible_film_strip and _select_last_visible_film_strip."""

    def test_select_first_visible_no_strips(self, mock_editor):
        """Does nothing with no film strips."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_coordinator._select_first_visible_film_strip()

    def test_select_first_visible(self, bitmap_editor, tmp_path):
        """Selects the first visible strip based on scroll offset."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 2, 'c': 1})
        bitmap_editor.scroll_film_strips_down()
        assert bitmap_editor.film_strip_scroll_offset == 1

        coordinator._select_first_visible_film_strip()

        assert bitmap_editor.selected_animation == 'b'
        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_animation == 'b'
        assert bitmap_editor.canvas.current_frame == 0

    def test_select_last_visible_no_strips(self, mock_editor):
        """Does nothing with no film strips."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_coordinator._select_last_visible_film_strip()

    def test_select_last_visible(self, bitmap_editor, tmp_path):
        """Selects the last visible strip."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        assert bitmap_editor.film_strip_scroll_offset == 0

        coordinator._select_last_visible_film_strip()

        assert bitmap_editor.selected_animation == 'b'
        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_animation == 'b'


# ===========================================================================
# 11. Update Film Strip Selection State
# ===========================================================================


class TestUpdateFilmStripSelectionState:
    """Tests for update_film_strip_selection_state."""

    def test_no_film_strips(self, mock_editor):
        """Does nothing when no film strips exist."""
        mock_editor.film_strips = {}
        mock_editor.update_film_strip_selection_state()

    def test_marks_selected_strip(self, mock_editor, mocker):
        """Marks the selected strip and deselects others."""
        strip_default = mocker.Mock()
        strip_default.selected_frame = 0
        strip_other = mocker.Mock()
        strip_other.selected_frame = 0
        mock_editor.film_strips = {'default': strip_default, 'other': strip_other}
        mock_editor.film_strip_sprites = {
            'default': mocker.Mock(),
            'other': mocker.Mock(),
        }
        mock_editor.selected_animation = 'default'
        mock_editor.selected_frame = 1
        mock_editor.update_film_strip_selection_state()
        assert strip_default.is_selected is True
        assert strip_default.selected_frame == 1
        assert strip_other.is_selected is False


# ===========================================================================
# 12. Switch to Film Strip
# ===========================================================================


class TestSwitchToFilmStrip:
    """Tests for _switch_to_film_strip."""

    def test_switch_to_existing_strip(self, mock_editor, mocker):
        """Switches to an existing film strip."""
        new_strip = mocker.Mock()
        mock_editor.film_strips = {'walk': new_strip}
        mock_editor.film_strip_sprites = {'walk': mocker.Mock()}
        mock_editor.film_strip_coordinator.switch_to_film_strip('walk', 2)
        assert mock_editor.selected_animation == 'walk'
        assert mock_editor.selected_frame == 2
        assert mock_editor.film_strip_coordinator.selected_strip == new_strip
        mock_editor.canvas.show_frame.assert_called_with('walk', 2)

    def test_switch_deselects_previous(self, mock_editor, mocker):
        """Deselects the previous strip before selecting new one."""
        old_strip = mocker.Mock()
        old_strip.animated_sprite = mocker.Mock()
        mock_editor.film_strip_coordinator.selected_strip = old_strip

        new_strip = mocker.Mock()
        old_sprite = mocker.Mock()
        old_sprite.film_strip_widget = old_strip
        mock_editor.film_strips = {'walk': new_strip}
        mock_editor.film_strip_sprites = {'walk': mocker.Mock(), 'idle': old_sprite}
        mock_editor.film_strip_coordinator.switch_to_film_strip('walk', 0)
        assert old_strip.is_selected is False

    def test_switch_to_nonexistent_strip(self, mock_editor):
        """Handles switch to nonexistent strip gracefully."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_coordinator.switch_to_film_strip('nonexistent', 0)
        # Should not raise, selected_animation unchanged if strip not found


# ===========================================================================
# 13. Scroll to Current Animation
# ===========================================================================


class TestScrollToCurrentAnimation:
    """Tests for _scroll_to_current_animation."""

    def test_animation_missing_from_the_sprite(self, bitmap_editor, tmp_path):
        """Does nothing when the canvas's animation is not one of the sprite's."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.scroll_film_strips_down()
        # The canvas names an animation the sprite does not have (as after a removal)
        bitmap_editor.canvas.current_animation = 'missing'

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 1
        assert _visible_strip_names(bitmap_editor) == ['b', 'c']

    def test_no_current_animation(self, mock_editor):
        """Does nothing when no animation is selected."""
        mock_editor.canvas.current_animation = ''
        mock_editor.film_strip_coordinator.scroll_to_current_animation()

    def test_scrolls_up_when_above_visible(self, bitmap_editor, tmp_path):
        """Scrolls up when animation is above visible area."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1, 'd': 1})
        bitmap_editor.scroll_film_strips_down()
        bitmap_editor.scroll_film_strips_down()
        assert bitmap_editor.film_strip_scroll_offset == 2
        assert bitmap_editor.canvas.current_animation == 'a'

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 0
        assert _visible_strip_names(bitmap_editor) == ['a', 'b']

    def test_scrolls_down_when_below_visible(self, bitmap_editor, tmp_path):
        """Scrolls down when animation is below visible area."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1, 'd': 1})
        bitmap_editor.canvas.show_frame('d', 0)
        assert bitmap_editor.film_strip_scroll_offset == 0

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 2
        assert _visible_strip_names(bitmap_editor) == ['c', 'd']

    def test_no_scroll_when_visible(self, bitmap_editor, tmp_path):
        """Does not scroll when animation is already visible."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        assert bitmap_editor.canvas.current_animation == 'a'

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 0
        assert _visible_strip_names(bitmap_editor) == ['a', 'b']


# ===========================================================================
# 14. On Frame Inserted/Removed
# ===========================================================================


class TestFrameInsertedRemoved:
    """Tests for _on_frame_inserted and _on_frame_removed."""

    def test_on_frame_inserted_updates_canvas(self, mock_editor, mocker):
        """Updates canvas to show inserted frame."""
        mock_strip = mocker.Mock()
        mock_strip.animated_sprite = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mocker.Mock()}
        mock_editor.film_strip_coordinator.on_frame_inserted('default', 1)
        mock_editor.canvas.show_frame.assert_called_with('default', 1)
        assert mock_editor.selected_frame == 1

    def test_on_frame_inserted_different_animation(self, mock_editor, mocker):
        """Does not update canvas if inserted in different animation."""
        mock_strip = mocker.Mock()
        mock_strip.animated_sprite = mocker.Mock()
        mock_editor.film_strips = {'other': mock_strip}
        mock_editor.film_strip_sprites = {'other': mocker.Mock()}
        mock_editor.selected_animation = 'default'
        mock_editor.film_strip_coordinator.on_frame_inserted('other', 0)
        mock_editor.canvas.show_frame.assert_not_called()

    def test_on_frame_removed_adjusts_selection(self, mock_editor, mocker):
        """Adjusts selected frame when a frame before it is removed."""
        mock_strip = mocker.Mock()
        mock_strip.animated_sprite = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mocker.Mock()}
        mock_editor.selected_frame = 1
        mock_editor.film_strip_coordinator.on_frame_removed('default', 0)
        assert mock_editor.selected_frame == 0

    def test_on_frame_removed_at_frame_zero(self, mock_editor, mocker):
        """Stays at frame 0 when frame 0 is removed."""
        mock_strip = mocker.Mock()
        mock_strip.animated_sprite = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mocker.Mock()}
        mock_editor.selected_frame = 0
        mock_editor.film_strip_coordinator.on_frame_removed('default', 0)
        assert mock_editor.selected_frame == 0


# ===========================================================================
# 15. Undo/Redo Operations
# ===========================================================================


class TestUndoRedo:
    """handle_undo and handle_redo take a step from the one timeline (or none)."""

    def test_handle_undo_takes_the_latest_step_and_redraws(self, mock_editor, mocker):
        """A undo taken from the one timeline synchronizes and redraws the canvas."""
        mock_editor.undo_redo_manager.undo_latest_step.return_value = True
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_undo()

        mock_editor.undo_redo_manager.undo_latest_step.assert_called_once_with()
        synchronize.assert_called_once_with()
        mock_editor.canvas.request_redraw.assert_called_once_with()

    def test_handle_undo_with_nothing_taken_changes_nothing(self, mock_editor, mocker):
        """Nothing to undo: no synchronizing, no redraw."""
        mock_editor.undo_redo_manager.undo_latest_step.return_value = False
        mock_editor.undo_redo_manager.dropped_step = None
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_undo()

        synchronize.assert_not_called()
        mock_editor.canvas.request_redraw.assert_not_called()

    def test_handle_redo_takes_the_latest_step_and_redraws(self, mock_editor, mocker):
        """A redo taken from the one timeline synchronizes and redraws the canvas."""
        mock_editor.undo_redo_manager.redo_latest_step.return_value = True
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_redo()

        mock_editor.undo_redo_manager.redo_latest_step.assert_called_once_with()
        synchronize.assert_called_once_with()
        mock_editor.canvas.request_redraw.assert_called_once_with()

    def test_handle_redo_with_nothing_taken_changes_nothing(self, mock_editor, mocker):
        """Nothing to redo: no synchronizing, no redraw."""
        mock_editor.undo_redo_manager.redo_latest_step.return_value = False
        mock_editor.undo_redo_manager.dropped_step = None
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_redo()

        synchronize.assert_not_called()
        mock_editor.canvas.request_redraw.assert_not_called()


# ===========================================================================
# 16. Synchronize Canvas State After Undo
# ===========================================================================


class TestSynchronizeCanvasState:
    """Tests for _synchronize_canvas_state_after_undo."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Current animation 'deleted_anim' no longer exists, switching to first",
    )
    def test_current_animation_missing_switches_to_first(self, bitmap_editor, tmp_path):
        """Switches to first animation when current one is missing."""
        _open_in_editor(bitmap_editor, tmp_path, {'walk': 1, 'deleted_anim': 2})
        bitmap_editor.canvas.show_frame('deleted_anim', 1)
        # The animation goes, as undoing its addition takes it away
        bitmap_editor.canvas.animated_sprite.remove_animation('deleted_anim')

        bitmap_editor._synchronize_canvas_state_after_undo()

        assert bitmap_editor.canvas.current_animation == 'walk'
        assert bitmap_editor.canvas.current_frame == 0

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Current frame 5 is invalid for animation 'default' with 2 frames",
    )
    def test_frame_index_out_of_bounds(self, bitmap_editor, tmp_path):
        """Adjusts frame index when it's out of bounds."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 6})
        bitmap_editor.canvas.show_frame('default', 5)
        # Frames 2 to 5 go, as undoing their additions takes them away
        for frame_index in (5, 4, 3, 2):
            bitmap_editor.canvas.animated_sprite.remove_frame('default', frame_index)

        bitmap_editor._synchronize_canvas_state_after_undo()

        assert bitmap_editor.canvas.current_animation == 'default'
        assert bitmap_editor.canvas.current_frame == 1

    @pytest.mark.draws_frames
    def test_valid_state_forces_redraw(self, idle_editor):
        """Forces redraw when canvas state is valid, and the film strip follows the frame."""
        _paint_pixel(idle_editor, x=3, y=4, color=(*PAINT_RGB, 255))
        idle_editor.scene.canvas.force_redraw()
        assert _drawn_rgb_at(idle_editor.scene, x=3, y=4) == PAINT_RGB
        animation = idle_editor.scene.canvas.current_animation
        widget = idle_editor.scene.film_strips[animation]
        widget.force_redraw = False
        # The undo alone puts the pixel back but leaves the old picture on the canvas
        assert idle_editor.scene.undo_redo_manager.undo_latest_step()
        assert _drawn_rgb_at(idle_editor.scene, x=3, y=4) == PAINT_RGB

        idle_editor.scene._synchronize_canvas_state_after_undo()

        assert _cell_rgb_colors(idle_editor.scene, x=3, y=4) == CHECKERBOARD_COLORS
        # BUGS.md #98: the refresh was guarded by a hasattr on the editor, always False
        assert widget.current_animation == animation
        assert widget.current_frame == 0
        assert widget.force_redraw is True


class _FramedEditor(UndoingEditor):
    """The running editor driven as a player's input, on frames whose clock advances.

    Every event goes through ``RunningEditor.run_frame``: posted with
    ``recording.post_input_event``, followed by the session's ``PostedPolledInput``, so the
    frame's snapshot (``current_input()``) shows the keys held, as a real keyboard's does (Ctrl
    held for a fill), and checked as delivered. The harness's frame clock stands still unless a
    test advances it, so each frame first adds one frame's dt, as ``SceneManager._finish_frame``
    does in a live run.
    """

    def post_frame(self, *frame_events: pygame.event.Event) -> None:
        """Close one frame's clock, then run the frame on the events as a player's input."""
        from glitchygames import sources

        sources.advance_frame_clock(seconds=1 / 60)
        self.run_frame(*frame_events)

    def still_frames(self, count: int) -> None:
        """Run frames with no input."""
        for _ in range(count):
            self.post_frame()

    def key_down(self, key: int, *, unicode: str | None = None) -> None:
        """Press a key (held until ``key_up``), then run a frame.

        Args:
            key: The key.
            unicode: The text the key types; None types nothing, as these strokes' keys do.
        """
        self.post_frame(_held_key_event(event_type=pygame.KEYDOWN, key=key, unicode=unicode or ''))

    def key_up(self, key: int, *, unicode: str | None = None) -> None:
        """Release a key, then run a frame.

        Args:
            key: The key.
            unicode: The text the key typed; None types nothing, as these strokes' keys do.
        """
        self.post_frame(_held_key_event(event_type=pygame.KEYUP, key=key, unicode=unicode or ''))

    def tap_key(self, key: int) -> None:
        """Press a key, then release it in the next frame."""
        self.key_down(key)
        self.key_up(key)

    def tap_with_control(self, key: int) -> None:
        """Hold Ctrl, tap a key (Ctrl+Z undoes, Ctrl+Y redoes), then let go of Ctrl."""
        self.key_down(pygame.K_LCTRL)
        self.post_frame(_held_key_event(event_type=pygame.KEYDOWN, key=key, control=True))
        self.post_frame(_held_key_event(event_type=pygame.KEYUP, key=key, control=True))
        self.key_up(pygame.K_LCTRL)

    def press_at(self, *, x: int, y: int) -> tuple[int, int]:
        """Press the left button on a canvas pixel.

        Returns:
            tuple[int, int]: The screen position pressed.

        """
        point = self.canvas_point(x=x, y=y)
        self.post_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=point, button=1))
        return point

    def move_to(self, *, x: int, y: int, start: tuple[int, int]) -> tuple[int, int]:
        """Move the mouse, left button held, from ``start`` to a canvas pixel.

        Returns:
            tuple[int, int]: The screen position moved to.

        """
        point = self.canvas_point(x=x, y=y)
        self.post_frame(
            pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=point,
                rel=(point[0] - start[0], point[1] - start[1]),
                buttons=(1, 0, 0),
            )
        )
        return point

    def release_at(self, point: tuple[int, int]) -> None:
        """Release the left button at a screen position."""
        self.post_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=point, button=1))

    def stroke(
        self,
        *,
        pixels: list[tuple[int, int]],
        still_frames_after_press: int,
        still_frames_before_release: int = 0,
    ) -> None:
        """Press on the first pixel, hold, move over the rest and release."""
        (start_x, start_y), *rest = pixels
        point = self.press_at(x=start_x, y=start_y)
        self.still_frames(still_frames_after_press)
        for x, y in rest:
            point = self.move_to(x=x, y=y, start=point)
        self.still_frames(still_frames_before_release)
        self.release_at(point)

    def add_frame(self) -> None:
        """Add a frame to the canvas's animation with its film strip's tab, then settle."""
        animation = self.scene.canvas.current_animation
        sprite = self.strip_sprite(animation)
        (tab,) = [
            tab
            for tab in sprite.film_strip_widget.film_tabs
            if type(tab).__name__ == 'FilmTabWidget'
        ][:1]
        position = (sprite.rect.x + tab.rect.centerx, sprite.rect.y + tab.rect.centery)
        for event_type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            self.post_frame(pygame.event.Event(event_type, pos=position, button=1))
        self.still_frames(IDLE_FRAMES)

    def show_first_frame(self) -> None:
        """Step the canvas to its animation's first frame with the left arrow."""
        canvas = self.scene.canvas
        for _ in range(len(canvas.animated_sprite.animation_data[canvas.current_animation])):
            if canvas.current_frame == 0:
                return
            self.tap_key(pygame.K_LEFT)
        assert canvas.current_frame == 0

    def undo_all_since(self, steps_before: int) -> None:
        """Undo every step taken since the history held ``steps_before`` steps."""
        for _ in range(self.undo_steps() - steps_before):
            self.press_with_control(pygame.K_z)

    def frame_pixel(self, *, frame: int, x: int, y: int) -> tuple[int, int, int]:
        """The RGB of a pixel of a frame of the canvas's animation.

        Returns:
            tuple[int, int, int]: The color.

        """
        canvas = self.scene.canvas
        frames = canvas.animated_sprite.animation_data[canvas.current_animation]
        red, green, blue, *_ = frames[frame].get_pixel_data()[y * canvas.pixels_across + x]
        return (red, green, blue)


def _held_key_event(
    *, event_type: int, key: int, control: bool = False, unicode: str = ''
) -> pygame.event.Event:
    """A key's press or release, as SDL reports it (Ctrl's, or one with Ctrl held, has its flag).

    Returns:
        pygame.event.Event: The event.

    """
    modifiers = pygame.KMOD_LCTRL if control or key == pygame.K_LCTRL else 0
    return pygame.event.Event(
        event_type, key=key, mod=modifiers, unicode=unicode, scancode=_KEY_SCANCODES[key]
    )


# The scancodes of the keys these strokes use (on a US layout), as SDL reports them
_KEY_SCANCODES = {
    pygame.K_LCTRL: pygame.KSCAN_LCTRL,
    pygame.K_LEFT: pygame.KSCAN_LEFT,
    pygame.K_RIGHT: pygame.KSCAN_RIGHT,
    pygame.K_y: pygame.KSCAN_Y,
    pygame.K_z: pygame.KSCAN_Z,
}


@contextlib.contextmanager
def _framed_editor():
    """The running editor, driven as a player's input on frames whose clock advances.

    Yields:
        _FramedEditor: The editor, settled.

    """
    with running_editor_with_posted_input(_FramedEditor) as editor:
        editor.settle()
        yield editor


class TestAStrokeIsOneUndoStepHoweverLongItLasts:
    """One left press to its release is one undo step, on real frames whose clock advances.

    bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md: the single
    click timer submitted the press's pixel 0.1 s after the press, with the button still down,
    so the rest of the stroke became a second step at the release.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('still_frames', [0, 3, 6, 7, 10])
    def test_a_press_held_still_then_dragged_is_one_undo_step(self, still_frames):
        """The owner's reproduction: press (2, 3), hold N frames, drag to (4, 3), release."""
        with _framed_editor() as editor:
            before, undo_steps_before = editor.state(), editor.undo_steps()
            editor.choose_color((10, 200, 30))

            editor.stroke(pixels=[(2, 3), (3, 3), (4, 3)], still_frames_after_press=still_frames)
            editor.settle()

            assert editor.undo_steps() == undo_steps_before + 1
            assert [editor.pixel_at(x=x, y=3) for x in (2, 3, 4)] == [(10, 200, 30)] * 3
            editor.press_with_control(pygame.K_z)
            assert editor.state() == before

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('pixels_crossed', [8, 12])
    def test_a_long_drag_with_no_pause_is_one_undo_step(self, pixels_crossed):
        """A drag that never stops but lasts over 0.1 s is one step too (the timer's own case)."""
        with _framed_editor() as editor:
            before, undo_steps_before = editor.state(), editor.undo_steps()
            editor.choose_color((200, 30, 10))

            editor.stroke(
                pixels=[(x, 5) for x in range(pixels_crossed)], still_frames_after_press=0
            )
            editor.settle()

            assert editor.undo_steps() == undo_steps_before + 1
            editor.press_with_control(pygame.K_z)
            assert editor.state() == before

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('still_frames', [0, 3, 10])
    def test_a_lone_click_held_any_time_is_its_own_undo_step(self, still_frames):
        """A press and release on one pixel is one step, however long it is held."""
        with _framed_editor() as editor:
            before, undo_steps_before = editor.state(), editor.undo_steps()
            editor.choose_color((30, 10, 200))

            editor.stroke(pixels=[(5, 5)], still_frames_after_press=still_frames)
            editor.settle()

            assert editor.undo_steps() == undo_steps_before + 1
            assert editor.pixel_at(x=5, y=5) == (30, 10, 200)
            editor.press_with_control(pygame.K_z)
            assert editor.state() == before

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('still_frames', [0, 10])
    def test_a_fill_and_the_drag_after_it_in_one_press_are_one_undo_step(self, still_frames):
        """Ctrl held at the press fills; the drag that follows in the same press joins its step."""
        with _framed_editor() as editor:
            before, undo_steps_before = editor.state(), editor.undo_steps()
            editor.choose_color((10, 200, 30))
            editor.key_down(pygame.K_LCTRL)

            point = editor.press_at(x=2, y=3)
            editor.key_up(pygame.K_LCTRL)
            editor.still_frames(still_frames)
            editor.choose_color((200, 30, 10))
            point = editor.move_to(x=3, y=3, start=point)
            point = editor.move_to(x=4, y=3, start=point)
            editor.release_at(point)
            editor.settle()

            # The fill reached the far corner; the drag painted its two pixels over it
            assert editor.pixel_at(x=0, y=0) == (10, 200, 30)
            assert [editor.pixel_at(x=x, y=3) for x in (3, 4)] == [(200, 30, 10)] * 2
            assert editor.undo_steps() == undo_steps_before + 1
            editor.press_with_control(pygame.K_z)
            assert editor.state() == before

    @pytest.mark.draws_frames
    def test_a_drag_over_pixels_already_its_color_is_no_undo_step(self):
        """A stroke that changes nothing adds no step (found by the random-strokes invariant)."""
        with _framed_editor() as editor:
            editor.choose_color((10, 200, 30))
            editor.stroke(pixels=[(x, 3) for x in range(2, 6)], still_frames_after_press=0)
            editor.settle()
            painted, undo_steps_after_painting = editor.state(), editor.undo_steps()

            editor.stroke(pixels=[(x, 3) for x in range(2, 6)], still_frames_after_press=0)
            editor.settle()

            assert editor.state() == painted
            assert editor.undo_steps() == undo_steps_after_painting


class TestAStrokeStaysOnTheFrameItPainted:
    """A stroke's step is on the frame it painted, whatever frame is shown at its release.

    Review of bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md: the
    pixels collected were submitted on the frame shown at the release, so a frame change
    (an arrow key) with the button held put the step on the other frame, and undo never took the
    paint back. A frame change now ends the stroke on its own frame first.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('still_frames', 'moves_before_the_change'),
        [(0, 0), (10, 0), (0, 2), (10, 2)],
        ids=['quick click', 'held click', 'quick drag', 'held drag'],
    )
    def test_undo_takes_back_what_was_painted_before_the_frame_changed(
        self, still_frames, moves_before_the_change
    ):
        """Press on frame 0, (drag,) Right arrow, (drag on frame 1,) release; undo it all."""
        with _framed_editor() as editor:
            editor.add_frame()
            editor.show_first_frame()
            before, undo_steps_before = editor.state(), editor.undo_steps()
            editor.choose_color((10, 200, 30))

            point = editor.press_at(x=2, y=3)
            editor.still_frames(still_frames)
            for x in range(3, 3 + moves_before_the_change):
                point = editor.move_to(x=x, y=3, start=point)
            editor.tap_key(pygame.K_RIGHT)
            assert editor.scene.canvas.current_frame == 1
            point = editor.move_to(x=2, y=5, start=point)
            editor.release_at(point)
            editor.settle()

            painted_on_frame_0 = [(x, 3) for x in range(2, 3 + moves_before_the_change)]
            for x, y in painted_on_frame_0:
                assert editor.frame_pixel(frame=0, x=x, y=y) == (10, 200, 30)
                assert editor.frame_pixel(frame=1, x=x, y=y) != (10, 200, 30)
            assert editor.frame_pixel(frame=1, x=2, y=5) == (10, 200, 30)
            assert editor.frame_pixel(frame=0, x=2, y=5) != (10, 200, 30)

            editor.undo_all_since(undo_steps_before)
            assert editor.state() == before


class TestAStrokeWhoseFrameMovedUnseenIsRecordedOnItsFrame:
    """A frame writer that does not end a held stroke first still costs the player nothing.

    Second review of bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md:
    the stroke holds its frame, and a stroke whose frame is no longer shown at its end is
    recorded on that frame, wherever it is now, with a warning. No input does this today; a
    frame inserted straight into the sprite stands in for a future writer that would.
    """

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', '[1], which the canvas no longer shows'
    )
    @pytest.mark.parametrize('moves', [0, 2], ids=['click', 'drag'])
    def test_undo_takes_back_the_stroke_on_the_frame_it_painted(self, moves):
        with _framed_editor() as editor:
            editor.add_frame()
            editor.show_first_frame()
            canvas = editor.scene.canvas
            frames = canvas.animated_sprite.animation_data[canvas.current_animation]
            painted_frame = frames[0]
            pixels_before = list(painted_frame.get_pixel_data())
            undo_steps_before = editor.undo_steps()
            editor.choose_color((10, 200, 30))
            point = editor.press_at(x=2, y=3)
            for x in range(3, 3 + moves):
                point = editor.move_to(x=x, y=3, start=point)
            inserted_frame = SpriteFrame(
                pygame.Surface((canvas.pixels_across, canvas.pixels_tall), pygame.SRCALPHA)
            )
            inserted_frame.set_pixel_data(list(frames[1].get_pixel_data()))
            canvas.animated_sprite.add_frame(canvas.current_animation, inserted_frame, 0)

            editor.release_at(point)
            editor.settle()

            assert frames[1] is painted_frame
            for x in range(2, 3 + moves):
                assert editor.frame_pixel(frame=1, x=x, y=3) == (10, 200, 30)
                assert editor.frame_pixel(frame=0, x=x, y=3) != (10, 200, 30)
            assert editor.undo_steps() == undo_steps_before + 1
            editor.undo_all_since(undo_steps_before)
            assert painted_frame.get_pixel_data() == pixels_before


class TestUndoAndRedoDuringAStrokeEndItFirst:
    """Ctrl+Z or Ctrl+Y pressed with the button held ends the stroke first, as its own step.

    Review of bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md: undo
    and redo did not end a held stroke. An undone frame selection ended it inside the undo, where
    nothing is recorded, so its paint was never undoable; an undone frame add removed the frame
    it painted, and its pixels went onto the frame left in that place, and the release's step
    wiped the redo. Undo and redo now end the stroke first, as they finish a pan gesture
    (BUGS.md #152), so Ctrl+Z takes back the stroke itself.
    """

    @staticmethod
    def _set_up(editor: _FramedEditor, *, latest_step: str) -> None:
        editor.add_frame()
        if latest_step == 'a frame selection':
            frame_before = editor.scene.canvas.current_frame
            editor.tap_key(pygame.K_RIGHT)
            assert editor.scene.canvas.current_frame != frame_before

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('moves', [0, 2], ids=['click', 'drag'])
    @pytest.mark.parametrize('latest_step', ['a frame selection', 'a frame added'])
    def test_undo_with_the_button_held_takes_back_the_stroke(self, latest_step, moves):
        with _framed_editor() as editor:
            self._set_up(editor, latest_step=latest_step)
            before = editor.state()
            painted_frame = editor.scene.canvas.current_frame
            editor.choose_color((10, 200, 30))
            point = editor.press_at(x=2, y=3)
            editor.still_frames(10)
            for x in range(3, 3 + moves):
                point = editor.move_to(x=x, y=3, start=point)

            editor.tap_with_control(pygame.K_z)
            editor.release_at(point)
            editor.settle()

            assert editor.state() == before
            editor.tap_with_control(pygame.K_y)
            editor.settle()
            for x in range(2, 3 + moves):
                assert editor.frame_pixel(frame=painted_frame, x=x, y=3) == (10, 200, 30)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('moves', [0, 2], ids=['click', 'drag'])
    def test_redo_with_the_button_held_leaves_the_stroke_undoable(self, moves):
        """The stroke is a new step, so it ends the redo; one Ctrl+Z then takes it back."""
        with _framed_editor() as editor:
            self._set_up(editor, latest_step='a frame selection')
            editor.tap_with_control(pygame.K_z)
            editor.settle()
            before = editor.state()
            editor.choose_color((10, 200, 30))
            point = editor.press_at(x=2, y=3)
            editor.still_frames(10)
            for x in range(3, 3 + moves):
                point = editor.move_to(x=x, y=3, start=point)

            editor.tap_with_control(pygame.K_y)
            editor.release_at(point)
            editor.settle()

            assert editor.pixel_at(x=2, y=3) == (10, 200, 30)
            editor.tap_with_control(pygame.K_z)
            editor.settle()
            assert editor.state() == before


class TestALostReleaseStillEndsTheStroke:
    """A stroke whose release never comes ends as the window loses the focus or the editor is left.

    Review of bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md: SDL
    sends no release for a button held as the window loses the focus, and a scene transition
    drops the releases of presses made before it (``HeldPresses``,
    glitchygames/scenes/scene.py). The click stayed pending, and the next click's release
    submitted both as one step.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('moves', [0, 2], ids=['click', 'drag'])
    def test_losing_the_focus_ends_the_stroke_as_its_own_step(self, moves):
        with _framed_editor() as editor:
            before, undo_steps_before = editor.state(), editor.undo_steps()
            editor.choose_color((10, 200, 30))
            point = editor.press_at(x=2, y=3)
            editor.still_frames(10)
            for x in range(3, 3 + moves):
                point = editor.move_to(x=x, y=3, start=point)

            editor.post_frame(pygame.event.Event(pygame.WINDOWFOCUSLOST, window=None))
            editor.settle()

            assert editor.undo_steps() == undo_steps_before + 1
            assert editor.scene.current_pixel_changes_dict == {}
            after_the_stroke = editor.state()

            # The next click is a step of its own, and one undo takes back only it
            editor.choose_color((200, 30, 10))
            editor.stroke(pixels=[(6, 6)], still_frames_after_press=0)
            editor.settle()
            assert editor.undo_steps() == undo_steps_before + 2
            editor.press_with_control(pygame.K_z)
            assert editor.state() == after_the_stroke
            editor.press_with_control(pygame.K_z)
            assert editor.state() == before

    @pytest.mark.draws_frames
    def test_leaving_the_editor_ends_the_stroke_as_its_own_step(self):
        from glitchygames.scenes import Scene

        with _framed_editor() as editor:
            scene = editor.scene
            undo_steps_before = editor.undo_steps()
            editor.choose_color((10, 200, 30))
            editor.press_at(x=2, y=3)
            editor.still_frames(10)

            # A transition away: the scene manager cleans the editor up
            editor.manager.switch_to_scene(Scene())
            editor.post_frame()

            assert editor.manager.active_scene is not scene
            assert editor.undo_steps() == undo_steps_before + 1
            assert scene.current_pixel_changes_dict == {}


STROKE_LENGTH_SAVED_SEEDS_FILE = (
    Path(__file__).parent / 'fixtures' / 'regressed_seeds' / 'strokes_of_any_length.json'
)
STROKE_LENGTH_FRESH_RUNS = 3
# Strokes in one random run, and the most still frames and moves in each part of one
STROKE_LENGTH_STROKES = 6
STROKE_LENGTH_MOST_STILL_FRAMES = 15
STROKE_LENGTH_MOST_MOVES = 10
# Few colors, so some strokes paint pixels already their color and change nothing
STROKE_LENGTH_COLORS = ((10, 200, 30), (200, 30, 10), (30, 10, 200))
# How often a stroke starts with Ctrl held (a fill), and changes the frame shown while held
STROKE_LENGTH_FILL_CHANCE = 0.25
STROKE_LENGTH_FRAME_CHANGE_CHANCE = 0.25


def _saved_stroke_length_seeds() -> list[int]:
    if not STROKE_LENGTH_SAVED_SEEDS_FILE.exists():
        return []
    return list(json.loads(STROKE_LENGTH_SAVED_SEEDS_FILE.read_text(encoding='utf-8')))


class _RandomStrokesRun:
    """Random left-button strokes of random length on frames whose clock advances.

    Each stroke presses (a fill when Ctrl is held), holds still, moves, holds still again and
    releases, in random amounts; some change the frame shown (an arrow key) while held. The
    invariant, one stroke = one undo step:

    - no step is added before the release, unless the frame shown changes (which ends the
      stroke on its own frame and is a step itself);
    - a stroke on one frame adds one step at its release when it changed the drawing, none when
      it did not;
    - undoing the steps a stroke added restores the drawing and selection from before its press
      (each paint was recorded on the frame it painted), and redoing them restores the stroke's.
    """

    def __init__(self, editor: _FramedEditor, *, chooser: random.Random) -> None:
        self.editor = editor
        self.chooser = chooser

    def a_canvas_pixel(self) -> tuple[int, int]:
        canvas = self.editor.scene.canvas
        return (
            self.chooser.randrange(canvas.pixels_across),
            self.chooser.randrange(canvas.pixels_tall),
        )

    def hold_still(self, *, steps_before: int) -> None:
        for _ in range(self.chooser.randint(0, STROKE_LENGTH_MOST_STILL_FRAMES)):
            self.editor.still_frames(1)
            assert self.editor.undo_steps() == steps_before, 'a step was added inside a stroke'

    def stroke(self) -> None:
        editor = self.editor
        editor.choose_color(self.chooser.choice(STROKE_LENGTH_COLORS))
        before, steps_before = editor.state(), editor.undo_steps()
        fills = self.chooser.random() < STROKE_LENGTH_FILL_CHANCE
        changes_frame = self.chooser.random() < STROKE_LENGTH_FRAME_CHANGE_CHANCE
        if fills:
            editor.key_down(pygame.K_LCTRL)
        start_x, start_y = self.a_canvas_pixel()
        point = editor.press_at(x=start_x, y=start_y)
        if fills:
            editor.key_up(pygame.K_LCTRL)
        assert editor.undo_steps() == steps_before, 'the press added a step'
        self.hold_still(steps_before=steps_before)
        moves = self.chooser.randint(0, STROKE_LENGTH_MOST_MOVES)
        change_after = self.chooser.randint(0, moves)
        for move in range(moves):
            if changes_frame and move == change_after:
                editor.tap_key(self.chooser.choice([pygame.K_LEFT, pygame.K_RIGHT]))
            x, y = self.a_canvas_pixel()
            point = editor.move_to(x=x, y=y, start=point)
            if not changes_frame:
                assert editor.undo_steps() == steps_before, 'a move added a step'
        if not changes_frame:
            self.hold_still(steps_before=steps_before)
        editor.release_at(point)
        editor.settle()

        after = editor.state()
        added = editor.undo_steps() - steps_before
        if not changes_frame:
            if after == before:
                assert added == 0, 'a stroke that changed nothing is a step'
                return
            assert added == 1, 'a stroke is not one step'
        editor.undo_all_since(steps_before)
        assert editor.state() == before, 'undo did not take back the whole stroke'
        for _ in range(added):
            editor.press_with_control(pygame.K_y)
        assert editor.state() == after, 'redo did not repeat the whole stroke'

    def run(self) -> None:
        self.editor.add_frame()
        for _ in range(STROKE_LENGTH_STROKES):
            self.stroke()


class TestRandomStrokesAreOneUndoStepEach:
    """The invariant "one stroke = one undo step", over strokes of random hold and length.

    A fresh seed each run, and every seed saved in fixtures/regressed_seeds/
    strokes_of_any_length.json (a missing file means none). A failure names its seed and where to
    save it (glitchygames/testing/regressed_seeds.py).
    """

    @staticmethod
    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'seed',
        [
            *[
                pytest.param(
                    regressed_seeds.FRESH_CASE, id=f'{regressed_seeds.FRESH_CASE} {number}'
                )
                for number in range(1, STROKE_LENGTH_FRESH_RUNS + 1)
            ],
            *_saved_stroke_length_seeds(),
        ],
    )
    def test_every_stroke_is_one_undo_step(seed, request):
        """No step inside a stroke; one at its release if it changed the drawing; undo takes it."""
        run_seed = regressed_seeds.resolve_seed(
            seed,
            node=request.node,
            saved_in=f'in {STROKE_LENGTH_SAVED_SEEDS_FILE.name} (a JSON list)',
            bits=32,
        )
        with _framed_editor() as editor:
            _RandomStrokesRun(editor, chooser=random.Random(run_seed)).run()


# ===========================================================================
# 18. Handle Copy/Paste Frame Operations
# ===========================================================================


class TestHandleCopyPasteFrame:
    """Tests for FrameOperationManager.handle_copy_frame and handle_paste_frame."""

    def test_copy_frame_stores_clipboard(self, bitmap_editor, tmp_path):
        """Copies frame data to clipboard: the selected frame's pixels, size and duration."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        bitmap_editor.canvas.show_frame('default', 1)
        bitmap_editor.selected_animation = 'default'
        bitmap_editor.selected_frame = 1
        frame = bitmap_editor.canvas.animated_sprite.animation_data['default'][1]

        bitmap_editor._frame_operations.handle_copy_frame()

        clipboard = required(
            bitmap_editor._frame_operations._frame_clipboard, what='the frame clipboard'
        )
        assert clipboard['width'] == 4
        assert clipboard['height'] == 4
        assert clipboard['pixels'] == frame.get_pixel_data()
        assert clipboard['duration'] == frame.duration

    def test_paste_frame_no_clipboard(self, mock_editor):
        """Does nothing when clipboard is empty."""
        mock_editor._frame_operations._frame_clipboard = None
        mock_editor._frame_operations.handle_paste_frame()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.frame_operations',
        'Cannot paste frame: dimension mismatch (clipboard: 16x16, target',
    )
    def test_paste_frame_dimension_mismatch(self, bitmap_editor):
        """Does nothing when clipboard dimensions do not match target."""
        bitmap_editor._frame_operations._frame_clipboard = {
            'pixels': [(100, 50, 25)] * 256,
            'width': 16,
            'height': 16,
            'duration': 0.5,
            'animation': 'default',
            'frame': 0,
        }
        frame = bitmap_editor.canvas.animated_sprite.animation_data[
            bitmap_editor.selected_animation
        ][0]
        pixels_before = frame.get_pixel_data()
        undo_steps_before = len(bitmap_editor.undo_redo_manager.undo_stack)

        bitmap_editor._frame_operations.handle_paste_frame()

        # The 32x32 frame keeps its pixels, and no paste is recorded
        assert frame.get_pixel_data() == pixels_before
        assert len(bitmap_editor.undo_redo_manager.undo_stack) == undo_steps_before


# ===========================================================================
# 19. BrushStrokeCommand Undo/Redo
# ===========================================================================


class TestBrushStrokeCommandUndoRedo:
    """Tests for BrushStrokeCommand (replaces _apply_pixel_change_for_undo_redo)."""

    def test_execute_sets_pixel(self, mock_editor):
        """Execute sets pixel via canvas interface."""
        from bitmappy.history.commands import BrushStrokeCommand
        from bitmappy.history.undo_redo import OperationType

        command = BrushStrokeCommand(
            mock_editor,
            [(5, 10, (0, 0, 0), (255, 0, 0))],
            OperationType.CANVAS_PIXEL_CHANGE,
        )
        result = command.execute()
        assert result is True
        mock_editor.canvas.canvas_interface.set_pixel_at.assert_called_once_with(5, 10, (255, 0, 0))

    def test_execute_sets_and_resets_flag(self, mock_editor):
        """Sets applying_undo_redo during operation and resets after."""
        from bitmappy.history.commands import BrushStrokeCommand
        from bitmappy.history.undo_redo import OperationType

        assert mock_editor.applying_undo_redo is False
        command = BrushStrokeCommand(
            mock_editor,
            [(0, 0, (0, 0, 0), (255, 255, 255))],
            OperationType.CANVAS_PIXEL_CHANGE,
        )
        command.execute()
        assert mock_editor.applying_undo_redo is False


# ===========================================================================
# 20. FrameSelectionCommand Undo/Redo
# ===========================================================================


class TestSelectionNotRecorded:
    """An action that selects as part of itself is one undo step, its selections remembered."""

    def _push_during_the_action(self, editor, *, selection_after):
        from bitmappy.history.undo_redo import UndoRedoManager

        editor.undo_redo_manager = UndoRedoManager(max_history=10)
        action = _RecordedAction()
        with editor.selection_not_recorded():
            assert editor.selection_recording_paused is True
            editor.undo_redo_manager.undo_stack.append(action)
            editor.selected_animation, editor.selected_frame = selection_after
        assert editor.selection_recording_paused is False
        return action

    def test_the_actions_step_remembers_the_selections_around_it(self, mock_editor):
        """The step the action pushed is wrapped with the selection before and after it."""
        from bitmappy.history.commands import SelectionRestoringCommand

        mock_editor.selected_animation, mock_editor.selected_frame = ('idle', 0)

        action = self._push_during_the_action(mock_editor, selection_after=('walk', 2))

        (step,) = mock_editor.undo_redo_manager.undo_stack
        assert isinstance(step, SelectionRestoringCommand)
        assert (step.action, step.selection_before, step.selection_after) == (
            action,
            ('idle', 0),
            ('walk', 2),
        )

    def test_a_block_that_pushes_no_step_pauses_and_wraps_nothing(self, mock_editor):
        """A block that records no step has nothing to wrap; selections are still paused."""
        with mock_editor.selection_not_recorded():
            assert mock_editor.selection_recording_paused is True

        assert mock_editor.selection_recording_paused is False
        assert mock_editor.undo_redo_manager.undo_stack == []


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
# 21. Menu Item Event Handling
# ===========================================================================


class TestOnMenuItemEvent:
    """Tests for on_menu_item_event."""

    def test_new_menu(self, mock_editor, mocker):
        """'New' dispatches to dialog."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'New'
        mocker.patch.object(mock_editor, 'on_new_canvas_dialog_event')
        mock_editor.on_menu_item_event(_make_event(menu=menu_mock))
        mock_editor.on_new_canvas_dialog_event.assert_called_once()

    def test_save_menu(self, mock_editor, mocker):
        """'Save' dispatches to dialog."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'Save'
        mocker.patch.object(mock_editor, 'on_save_dialog_event')
        mock_editor.on_menu_item_event(_make_event(menu=menu_mock))
        mock_editor.on_save_dialog_event.assert_called_once()

    def test_load_menu(self, mock_editor, mocker):
        """'Load' dispatches to dialog."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'Load'
        mocker.patch.object(mock_editor, 'on_load_dialog_event')
        mock_editor.on_menu_item_event(_make_event(menu=menu_mock))
        mock_editor.on_load_dialog_event.assert_called_once()

    def test_quit_menu(self, mock_editor, mocker):
        """'Quit' calls scene_manager.quit()."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'Quit'
        mock_editor.on_menu_item_event(_make_event(menu=menu_mock))
        mock_editor.scene_manager.quit.assert_called_once()

    def test_unhandled_menu(self, mock_editor, mocker):
        """Unhandled menu name logs but does not crash."""
        menu_mock = mocker.Mock()
        menu_mock.name = 'CustomMenu'
        mock_editor.on_menu_item_event(_make_event(menu=menu_mock))
        assert mock_editor.dirty == 1

    def test_system_menu_no_name(self, mock_editor, mocker):
        """System menu with no name."""
        menu_mock = mocker.Mock()
        menu_mock.name = None
        mock_editor.on_menu_item_event(_make_event(menu=menu_mock))
        assert mock_editor.dirty == 1


# ===========================================================================
# 22. Dialog Events
# ===========================================================================


class TestDialogEvents:
    """Tests for on_new_canvas_dialog_event, on_load_dialog_event, on_save_dialog_event."""

    def test_on_new_canvas_dialog(self, mock_editor, mocker):
        """Creates new canvas dialog scene."""
        mocker.patch('bitmappy.editor.NewCanvasDialogScene')
        event = _make_event()
        mock_editor.on_new_canvas_dialog_event(event)
        assert mock_editor.next_scene is not None
        assert mock_editor.dirty == 1

    def test_on_load_dialog(self, mock_editor, mocker):
        """Creates load dialog scene."""
        mocker.patch('bitmappy.editor.LoadDialogScene')
        event = _make_event()
        mock_editor.on_load_dialog_event(event)
        assert mock_editor.next_scene is not None
        assert mock_editor.dirty == 1

    def test_on_save_dialog(self, mock_editor, mocker):
        """Creates save dialog scene."""
        mocker.patch('bitmappy.editor.SaveDialogScene')
        event = _make_event()
        mock_editor.on_save_dialog_event(event)
        assert mock_editor.next_scene is not None
        assert mock_editor.dirty == 1


# ===========================================================================
# 24. Update Film Strips Methods
# ===========================================================================


class TestUpdateFilmStrips:
    """Tests for various film strip update methods."""

    def test_update_for_frame(self, mock_editor, mocker):
        """Updates film strip for specific frame change."""
        mock_strip = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mocker.Mock()}
        mock_editor.film_strip_coordinator.update_film_strips_for_frame('default', 1)
        mock_strip.update_scroll_for_frame.assert_called_once_with(1)

    def test_update_for_pixel_update(self, mock_editor, mocker):
        """Marks visible film strips dirty on pixel update."""
        mock_sprite = mocker.Mock()
        mock_sprite.visible = True
        mock_strip = mocker.Mock()
        mock_editor.film_strip_sprites = {'default': mock_sprite}
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_coordinator.update_film_strips_for_pixel_update()
        mock_strip.mark_dirty.assert_called_once()

    def test_update_for_animated_sprite_update(self, mock_editor, mocker):
        """Updates layout and marks dirty on animated sprite update."""
        mock_strip = mocker.Mock()
        mock_sprite = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mock_sprite}
        mock_editor.film_strip_coordinator.update_film_strips_for_animated_sprite_update()
        mock_strip.update_layout.assert_called_once()

    def test_mark_all_film_strips_dirty(self, mock_editor, mocker):
        """Marks all film strips and sprites dirty."""
        mock_strip = mocker.Mock()
        mock_strip.animated_sprite = mocker.Mock()
        mock_sprite = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_sprites = {'default': mock_sprite}
        mock_editor.film_strip_coordinator._mark_all_film_strips_dirty()
        mock_strip.mark_dirty.assert_called_once()
        assert mock_sprite.dirty == 1

    def test_mark_all_no_film_strips(self, mock_editor):
        """Does nothing when no film strips exist."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_coordinator._mark_all_film_strips_dirty()


# ===========================================================================
# 25. Animation Rename Methods
# ===========================================================================


class TestAnimationRename:
    """Tests for on_animation_rename and helper methods."""

    def test_rename_animation(self, bitmap_editor, tmp_path):
        """Renames animation in sprite and film strips; the selection and canvas follow it."""
        _open_in_editor(bitmap_editor, tmp_path, {'old_name': 2, 'other': 1})
        bitmap_editor.canvas.show_frame('old_name', 1)
        bitmap_editor.selected_animation = 'old_name'
        frames = list(bitmap_editor.canvas.animated_sprite.animation_data['old_name'])
        widget = bitmap_editor.film_strips['old_name']

        bitmap_editor.on_animation_rename('old_name', 'new_name')

        animations = bitmap_editor.canvas.animated_sprite.animation_data
        assert list(animations) == ['new_name', 'other']
        # The same frames, in order: the rename moves them, it copies or drops none
        assert animations['new_name'] == frames
        assert set(bitmap_editor.film_strips) == {'new_name', 'other'}
        assert bitmap_editor.film_strips['new_name'] is widget
        assert set(bitmap_editor.film_strip_sprites) == {'new_name', 'other'}
        assert bitmap_editor.selected_animation == 'new_name'
        assert bitmap_editor.canvas.current_animation == 'new_name'
        assert bitmap_editor.canvas.current_frame == 1

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.film_strip_coordinator',
        "BitmapEditorScene: Animation 'nonexistent' not found for renaming",
    )
    def test_rename_nonexistent_animation(self, bitmap_editor, tmp_path):
        """Warns when trying to rename nonexistent animation, and changes nothing."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 1})
        undo_steps_before = len(bitmap_editor.undo_redo_manager.undo_stack)

        bitmap_editor.on_animation_rename('nonexistent', 'new_name')

        assert list(bitmap_editor.canvas.animated_sprite.animation_data) == ['default']
        assert list(bitmap_editor.film_strips) == ['default']
        assert len(bitmap_editor.undo_redo_manager.undo_stack) == undo_steps_before

    def test_rename_renames_the_canvas_sprite(self, bitmap_editor, tmp_path):
        """The rename goes to the canvas's own animated sprite, the canvas staying where it is."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'other': 1, 'old': 2})
        assert bitmap_editor.canvas.current_animation == 'other'

        coordinator.on_animation_rename('old', 'new')

        assert list(bitmap_editor.canvas.animated_sprite.animation_data) == ['other', 'new']
        assert len(bitmap_editor.canvas.animated_sprite.animation_data['new']) == 2
        assert bitmap_editor.canvas.current_animation == 'other'


# ===========================================================================
# 26. AI-Related Methods
# ===========================================================================


class TestAiMethods:
    """Tests for AI-related methods."""

    def test_handle_ai_unavailable(self, mock_editor):
        """Updates debug text when AI is unavailable."""
        mock_editor._ai_integration._handle_ai_unavailable('req-123')
        assert 'not available' in mock_editor.debug_text.text

    def test_handle_ai_error_message(self, mock_editor):
        """Handles AI error message by showing in debug text."""
        mock_editor.debug_text.text = ''
        mock_editor._ai_integration._handle_ai_error_message(
            'req-123',
            'Sorry I cannot generate sprites',
        )
        assert 'Sorry I cannot generate sprites' in mock_editor.debug_text.text

    def test_handle_ai_error_with_original_prompt(self, mock_editor, mocker):
        """Includes original prompt when handling AI error."""
        request_state = mocker.Mock()
        request_state.original_prompt = 'draw a cat'
        mock_editor._ai_integration.pending_ai_requests = {'req-123': request_state}
        mock_editor.debug_text.text = ''
        mock_editor._ai_integration._handle_ai_error_message('req-123', 'Error content')
        assert 'draw a cat' in mock_editor.debug_text.text

    def test_cleanup_ai_request(self, mock_editor, mocker):
        """Removes request from pending requests."""
        mock_editor._ai_integration.pending_ai_requests = {'req-123': mocker.Mock()}
        mock_editor._ai_integration._cleanup_ai_request('req-123')
        assert 'req-123' not in mock_editor._ai_integration.pending_ai_requests

    def test_cleanup_nonexistent_request(self, mock_editor):
        """Does nothing when request does not exist."""
        mock_editor._ai_integration.pending_ai_requests = {}
        mock_editor._ai_integration._cleanup_ai_request('req-123')

    def test_get_original_prompt(self, mock_editor, mocker):
        """Gets original prompt from pending request."""
        request_state = mocker.Mock()
        request_state.original_prompt = 'draw a dog'
        mock_editor._ai_integration.pending_ai_requests = {'req-456': request_state}
        result = mock_editor._ai_integration._get_original_prompt_for_request('req-456')
        assert result == 'draw a dog'

    def test_get_original_prompt_missing(self, mock_editor):
        """Returns empty string when request is not found."""
        mock_editor._ai_integration.pending_ai_requests = {}
        result = mock_editor._ai_integration._get_original_prompt_for_request('req-789')
        assert not result

    def test_log_ai_response_content(self, mock_editor):
        """Logs AI response content details."""
        content = '[sprite]\n[[animation]]\n[[animation.frame]]\n[[animation.frame]]'
        mock_editor._ai_integration._log_ai_response_content(content)
        # Should not raise

    def test_update_sprite_description(self, mock_editor):
        """Updates animated sprite description."""
        mock_editor._ai_integration._update_sprite_description('a beautiful cat sprite')
        assert mock_editor.canvas.animated_sprite.description == 'a beautiful cat sprite'

    def test_update_sprite_description_empty(self, mock_editor):
        """Does nothing with empty prompt."""
        mock_editor._ai_integration._update_sprite_description('')

    def test_update_sprite_description_no_canvas(self, mock_editor):
        """Does nothing when canvas is not available."""
        mock_editor.canvas = None
        mock_editor._ai_integration._update_sprite_description('test')

    def test_update_conversation_history(self, mock_editor, mocker):
        """Updates conversation history for AI refinement."""
        request_state = mocker.Mock()
        request_state.conversation_history = []
        mock_editor._ai_integration.pending_ai_requests = {'req-1': request_state}
        mock_editor._ai_integration._update_conversation_history(
            'req-1',
            'draw a cat',
            '[sprite]...',
        )
        assert mock_editor._ai_integration.last_conversation_history is not None
        assert len(mock_editor._ai_integration.last_conversation_history) == 2

    def test_update_conversation_history_with_prior(self, mock_editor, mocker):
        """Appends to existing conversation history."""
        request_state = mocker.Mock()
        request_state.conversation_history = [
            {'role': 'user', 'content': 'first request'},
            {'role': 'assistant', 'content': 'first response'},
        ]
        mock_editor._ai_integration.pending_ai_requests = {'req-1': request_state}
        mock_editor._ai_integration._update_conversation_history(
            'req-1',
            'refine it',
            '[sprite]...',
        )
        assert len(mock_editor._ai_integration.last_conversation_history) == 4

    def test_update_ui_after_ai_load(self, mock_editor, mocker):
        """Restores original prompt text after AI load."""
        request_state = mocker.Mock()
        request_state.original_prompt = 'original prompt text'
        mock_editor._ai_integration.pending_ai_requests = {'req-1': request_state}
        mock_editor._ai_integration._update_ui_after_ai_load('req-1')
        assert mock_editor.debug_text.text == 'original prompt text'

    def test_update_ui_after_ai_load_no_request(self, mock_editor):
        """Uses default text when request is not found."""
        mock_editor._ai_integration.pending_ai_requests = {}
        mock_editor._ai_integration._update_ui_after_ai_load('req-1')
        assert 'Enter a description' in mock_editor.debug_text.text

    def test_handle_ai_sprite_load_error(self, mock_editor, mocker):
        """Shows error in debug text."""
        error = ValueError('parse error')
        mock_editor._ai_integration._handle_ai_sprite_load_error(error, 'req-1', 'bad content')
        assert 'parse error' in mock_editor.debug_text.text

    def test_clean_ai_response_error_message(self, mock_editor, mocker):
        """Returns error message as-is."""
        result = mock_editor._ai_integration._clean_ai_response('AI features not available')
        assert result == 'AI features not available'


# ===========================================================================
# 27. Update AI Sprite Position
# ===========================================================================


class TestUpdateAiSpritePosition:
    """Tests for update_ai_sprite_position."""

    def test_updates_positions_with_color_well(self, mock_editor):
        """Updates AI sprite positions based on color well position."""
        mock_editor.update_ai_sprite_position()
        # Should update rect positions without raising

    def test_the_ai_panel_follows_a_resized_canvas(self, bitmap_editor):
        """After the canvas grows, the AI text box and its label move to the new panel."""
        from bitmappy import editor_setup

        bitmap_editor.canvas.rect.width += 64

        bitmap_editor.update_ai_sprite_position()

        assert bitmap_editor.debug_text.rect == editor_setup.editor_ai_panel_rect(bitmap_editor)
        assert bitmap_editor.ai_label.rect.bottom == bitmap_editor.debug_text.rect.top

    def test_positions_below_second_strip(self, mock_editor, mocker):
        """Positions AI sprite below second film strip."""
        strip1 = mocker.Mock()
        strip1.rect = pygame.Rect(400, 24, 400, 145)
        strip2 = mocker.Mock()
        strip2.rect = pygame.Rect(400, 150, 400, 145)
        mock_editor.film_strips = {'a': strip1, 'b': strip2}
        mock_editor.update_ai_sprite_position()
        # Should calculate position below second strip


# ===========================================================================
# 28. Voice Recognition Setup
# ===========================================================================


class TestVoiceRecognition:
    """Tests for EditorSetup.setup_voice_recognition."""

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'Voice recognition is off: it failed to start'
    )
    def test_voice_exception_handling(self, mock_editor, mocker):
        """Handles exceptions during voice setup."""
        mocker.patch.object(bitmappy_setup, 'VoiceEventManager', side_effect=ImportError)
        setup_delegate = bitmappy_setup.EditorSetup(editor=mock_editor)
        setup_delegate.setup_voice_recognition()
        assert mock_editor.voice_manager is None


# ===========================================================================
# 29. New File Event
# ===========================================================================


class TestOnNewFileEvent:
    """Tests for on_new_file_event."""

    def test_creates_new_canvas(self, mock_editor, mocker):
        """Creates new canvas with valid dimensions."""
        mocker.patch.object(mock_editor, '_reset_canvas_for_new_file')
        mocker.patch.object(mock_editor, '_create_fresh_animated_sprite')
        mocker.patch.object(mock_editor.film_strip_coordinator, 'clear_film_strips_for_new_canvas')
        mocker.patch.object(mock_editor, 'clear_ai_sprite_box')
        mocker.patch.object(mock_editor, 'update_ai_sprite_position')
        mock_editor.on_new_file_event('16x16')
        mock_editor._reset_canvas_for_new_file.assert_called_once()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Invalid dimensions format 'invalid': expected WxH (e.g., '32x32')",
    )
    def test_invalid_dimensions(self, mock_editor, mocker):
        """Handles invalid dimensions format."""
        mocker.patch.object(mock_editor, '_reset_canvas_for_new_file')
        mock_editor.on_new_file_event('invalid')
        assert mock_editor.dirty == 1

    def test_clears_ai_requests(self, mock_editor, mocker):
        """Clears pending AI requests on new file."""
        mock_editor._ai_integration.pending_ai_requests = {'req-1': mocker.Mock()}
        mocker.patch.object(mock_editor, '_reset_canvas_for_new_file')
        mocker.patch.object(mock_editor, '_create_fresh_animated_sprite')
        mocker.patch.object(mock_editor.film_strip_coordinator, 'clear_film_strips_for_new_canvas')
        mocker.patch.object(mock_editor, 'clear_ai_sprite_box')
        mocker.patch.object(mock_editor, 'update_ai_sprite_position')
        mock_editor.on_new_file_event('32x32')
        assert len(mock_editor._ai_integration.pending_ai_requests) == 0


# ===========================================================================
# 30. Apply Frame Paste for Undo/Redo
# ===========================================================================


class TestFramePasteCommandUndoRedo:
    """Tests for FramePasteCommand (replaces _apply_frame_paste_for_undo_redo)."""

    def test_execute_applies_paste(self, mock_editor, mocker):
        """Execute applies pixel data and duration to target frame."""
        from bitmappy.history.commands import FramePasteCommand

        mock_frame = mocker.Mock()
        mock_editor.canvas.animated_sprite.animation_data = {'default': [mock_frame]}
        new_pixels = [(100, 50, 25)] * 1024
        command = FramePasteCommand(
            editor=mock_editor,
            animation='default',
            frame=0,
            old_pixels=[(0, 0, 0)] * 1024,
            old_duration=0.1,
            new_pixels=new_pixels,
            new_duration=0.3,
        )
        result = command.execute()
        assert result is True
        mock_frame.set_pixel_data.assert_called_once_with(new_pixels)
        assert abs(mock_frame.duration - 0.3) < 1e-9

    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.commands', 'The pasted-into frame is no longer in the sprite'
    )
    def test_animation_not_found(self, mock_editor, mocker):
        """Returns False when the frame's animation was deleted since."""
        from bitmappy.history.commands import FramePasteCommand

        mock_editor.canvas.animated_sprite.animation_data = {'missing': [mocker.Mock()]}
        command = FramePasteCommand(
            editor=mock_editor,
            animation='missing',
            frame=0,
            old_pixels=[],
            old_duration=0.1,
            new_pixels=[],
            new_duration=0.5,
        )
        mock_editor.canvas.animated_sprite.animation_data = {}
        result = command.execute()
        assert result is False

    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.commands', 'The pasted-into frame is no longer in the sprite'
    )
    def test_frame_index_out_of_range(self, mock_editor, mocker):
        """Returns False when the frame was deleted since (its index is past the frames)."""
        from bitmappy.history.commands import FramePasteCommand

        mock_editor.canvas.animated_sprite.animation_data = {'default': [mocker.Mock()]}
        command = FramePasteCommand(
            editor=mock_editor,
            animation='default',
            frame=0,
            old_pixels=[],
            old_duration=0.1,
            new_pixels=[],
            new_duration=0.5,
        )
        mock_editor.canvas.animated_sprite.animation_data['default'].pop(0)
        result = command.execute()
        assert result is False

    def test_updates_canvas_pixels_if_current(self, mock_editor, mocker):
        """Updates canvas pixels when pasting to currently displayed frame."""
        from bitmappy.history.commands import FramePasteCommand

        mock_frame = mocker.Mock()
        mock_editor.canvas.animated_sprite.animation_data = {'default': [mock_frame]}
        mock_editor.selected_animation = 'default'
        mock_editor.selected_frame = 0
        new_pixels = [(100, 50, 25)] * 10
        mock_editor.canvas.pixels = [(0, 0, 0)] * 10
        command = FramePasteCommand(
            editor=mock_editor,
            animation='default',
            frame=0,
            old_pixels=[(0, 0, 0)] * 10,
            old_duration=0.1,
            new_pixels=new_pixels,
            new_duration=0.5,
        )
        result = command.execute()
        assert result is True
        assert mock_editor.canvas.pixels == new_pixels


# ===========================================================================
# 31. Slider Text Format Update
# ===========================================================================


class TestUpdateSliderTextFormat:
    """Tests for SliderManager._update_slider_text_format."""

    def test_decimal_format(self, mock_editor):
        """Updates slider text in decimal format."""
        mock_editor.slider_input_format = '%d'
        mock_editor._slider_manager._update_slider_text_format()
        assert mock_editor.red_slider.text_sprite.text == '128'
        assert mock_editor.green_slider.text_sprite.text == '64'
        assert mock_editor.blue_slider.text_sprite.text == '32'

    def test_hex_format(self, mock_editor):
        """Updates slider text in hex format."""
        mock_editor.slider_input_format = '%X'
        mock_editor._slider_manager._update_slider_text_format()
        assert mock_editor.red_slider.text_sprite.text == '80'
        assert mock_editor.green_slider.text_sprite.text == '40'
        assert mock_editor.blue_slider.text_sprite.text == '20'


# ===========================================================================
# 32. Left Mouse Button Up Event
# ===========================================================================


class TestOnLeftMouseButtonUpEvent:
    """Tests for on_left_mouse_button_up_event."""

    @pytest.mark.draws_frames
    def test_stops_film_strip_dragging(self, idle_editor):
        """Stops film strip drag scrolling."""
        scene = idle_editor.scene
        idle_editor.mouse_down(idle_editor.strip_position_off_frames_and_previews('strip_1'))
        assert scene.is_dragging_film_strips is True

        idle_editor.mouse_up((100, 100))

        assert scene.is_dragging_film_strips is False
        assert scene.film_strip_drag_start_y is None

    @pytest.mark.draws_frames
    def test_delegates_to_sprites(self, idle_editor, mocker):
        """Delegates event to the sprites the press was handed to (the film strip under it)."""
        strip = idle_editor.strip_sprite('strip_1')
        position = idle_editor.strip_position_off_frames_and_previews('strip_1')
        released = mocker.spy(strip, 'on_left_mouse_button_up_event')
        idle_editor.mouse_down(position)

        idle_editor.mouse_up(position)

        released.assert_called_once()
        assert released.call_args.args[0].pos == position


# ===========================================================================
# 33. Mouse Button Up Event
# ===========================================================================


class TestOnMouseButtonUpEvent:
    """Tests for on_mouse_button_up_event."""

    @pytest.mark.draws_frames
    def test_debug_text_handles_event(self, idle_editor, mocker):
        """Delegates to debug text when click is in its area."""
        debug_text = idle_editor.scene.debug_text
        position = (debug_text.rect.x + 100, debug_text.rect.y + 100)
        mouse_up = mocker.spy(debug_text, 'on_mouse_up_event')

        idle_editor.click(position)

        mouse_up.assert_called_once()
        # A click elsewhere takes the keyboard back from the AI box, as the player does
        idle_editor.click(idle_editor.empty_place())

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('button', [2, 3, 6, 8])
    def test_another_buttons_release_leaves_the_stroke_and_the_sliders_to_the_left_one(
        self, button, mocker
    ):
        """Inside a left stroke, another button's click submits nothing and lets go of nothing.

        The real editor, every event posted as a player's input (``post_input_event``) and
        delivered by the engine's own frame (``process_events``, through ``HeldPresses``). With a
        pixel pending and every slider dragging, the button's press and release leave the pixel
        pending and every slider dragging, and the sprite under the pointer still gets the
        release. The left release then ends the stroke as one undo step, and lets the sliders go.
        """

        def deliver(editor: UndoingEditor, event_type: int, *, position, pressed_button) -> None:
            editor.run_frame(pygame.event.Event(event_type, pos=position, button=pressed_button))

        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            scene = editor.scene
            sliders = (scene.red_slider, scene.green_slider, scene.blue_slider, scene.alpha_slider)
            before, undo_steps_before = editor.state(), editor.undo_steps()
            editor.choose_color((10, 200, 30))
            stroke_start = editor.canvas_point(x=2, y=3)
            deliver(editor, pygame.MOUSEBUTTONDOWN, position=stroke_start, pressed_button=1)
            pending = dict(scene.current_pixel_changes_dict)
            assert len(pending) == 1
            # Every slider dragging, as the release handler's "every slider" is about
            for slider in sliders:
                slider.dragging = True
            other_place = editor.canvas_point(x=6, y=6)
            releases_to_the_canvas = mocker.spy(scene.canvas, 'on_mouse_button_up_event')

            deliver(editor, pygame.MOUSEBUTTONDOWN, position=other_place, pressed_button=button)
            deliver(editor, pygame.MOUSEBUTTONUP, position=other_place, pressed_button=button)

            assert scene.current_pixel_changes_dict == pending
            assert editor.undo_steps() == undo_steps_before
            assert all(slider.dragging for slider in sliders)
            assert [call.args[0].button for call in releases_to_the_canvas.call_args_list] == [
                button
            ]

            deliver(editor, pygame.MOUSEBUTTONUP, position=stroke_start, pressed_button=1)
            editor.settle()

            assert scene.current_pixel_changes_dict == {}
            assert editor.undo_steps() == undo_steps_before + 1
            assert editor.state() != before
            assert not any(slider.dragging for slider in sliders)


# ===========================================================================
# 34. Left Mouse Drag Event
# ===========================================================================


class TestOnLeftMouseDragEvent:
    """Tests for on_left_mouse_drag_event."""

    @pytest.mark.draws_frames
    def test_film_strip_drag(self, idle_editor, mocker):
        """Handles film strip drag scrolling."""
        position = idle_editor.strip_position_off_frames_and_previews('strip_1')
        idle_editor.mouse_down(position)
        drag_scroll = mocker.spy(
            idle_editor.scene.film_strip_coordinator, 'handle_film_strip_drag_scroll'
        )

        idle_editor.move_mouse((position[0], 200), buttons=(1, 0, 0))

        drag_scroll.assert_called_once_with(
            200,
        )
        idle_editor.mouse_up((position[0], 200))

    @pytest.mark.draws_frames
    def test_canvas_drag_optimized(self, idle_editor, mocker):
        """Optimizes drag on canvas by skipping sprite iteration."""
        scene = idle_editor.scene
        idle_editor.mouse_down(idle_editor.canvas_point(x=1, y=1))
        canvas_drag = mocker.spy(scene.canvas, 'on_left_mouse_drag_event')
        sprite_lookup = mocker.spy(scene, 'sprites_at_position')

        idle_editor.move_mouse((100, 100), buttons=(1, 0, 0))  # Inside canvas rect

        canvas_drag.assert_called_once()
        assert canvas_drag.call_args.args[0].pos == (100, 100)
        sprite_lookup.assert_not_called()
        idle_editor.mouse_up((100, 100))


# ===========================================================================
# 35. Slider Hover Effects
# ===========================================================================


class TestSliderBboxHover:
    """Tests for SliderManager._update_slider_bbox_hover."""

    def test_hover_shows_border(self, mock_editor, mocker):
        """Hovering draws a 2-pixel border in the colour and leaves the inside transparent."""
        mock_editor._slider_manager._update_slider_bbox_hover(
            mock_editor._slider_manager.red_slider_bbox,
            is_hovered=True,
            border_color=(255, 0, 0),
        )
        bbox = mock_editor._slider_manager.red_slider_bbox
        assert bbox.visible is True
        assert bbox.dirty == 1
        width, height = bbox.rect.size
        for border_pixel in ((0, 0), (1, 1), (width - 1, height - 1), (width // 2, 0)):
            assert tuple(bbox.image.get_at(border_pixel)) == (255, 0, 0, 255)
        # Alpha is the point here: the box must not cover the slider it surrounds
        assert bbox.image.get_at((width // 2, height // 2)).a == 0

    def test_unhover_hides_border(self, mock_editor, mocker):
        """Hides border on unhover."""
        mock_editor._slider_manager.red_slider_bbox.visible = True
        mock_editor._slider_manager._update_slider_bbox_hover(
            mock_editor._slider_manager.red_slider_bbox,
            is_hovered=False,
            border_color=(255, 0, 0),
        )
        assert mock_editor._slider_manager.red_slider_bbox.visible is False

    def test_already_visible_no_change(self, mock_editor, mocker):
        """No change when already hovered and still hovering: nothing is redrawn."""
        bbox = mock_editor._slider_manager.red_slider_bbox
        bbox.visible = True
        bbox.dirty = 0
        mock_editor._slider_manager._update_slider_bbox_hover(
            mock_editor._slider_manager.red_slider_bbox,
            is_hovered=True,
            border_color=(255, 0, 0),
        )
        assert bbox.visible is True
        assert bbox.dirty == 0
        assert bbox.image.get_at((0, 0)).a == 0

    def test_a_box_not_set_up_yet_is_skipped(self, mock_editor):
        """Before setup_sliders_and_color_well a box is None: hovering draws nothing."""
        mock_editor._slider_manager.red_slider_bbox = None
        mock_editor._slider_manager._update_slider_bbox_hover(
            mock_editor._slider_manager.red_slider_bbox,
            is_hovered=True,
            border_color=(255, 0, 0),
        )
        assert mock_editor._slider_manager.red_slider_bbox is None


# ===========================================================================
# 36. Slider Text Hover Border
# ===========================================================================


class TestSliderTextHoverBorder:
    """Tests for SliderManager._update_slider_text_hover_border."""

    def test_add_hover_border(self, mock_editor, mocker):
        """Adds white border on hover."""
        text_image = pygame.Surface((50, 10), flags=0, depth=32)
        text_image.fill((0, 0, 0))
        mock_editor.red_slider.text_sprite.image = text_image
        mock_editor.red_slider.text_sprite.rect = pygame.Rect(0, 0, 50, 10)
        mock_editor._slider_manager._update_slider_text_hover_border(
            mock_editor.red_slider,
            is_text_hovered=True,
        )
        assert (
            mock_editor.red_slider.text_sprite
            in mock_editor._slider_manager.text_boxes_with_hover_border
        )
        assert mock_editor.red_slider.text_sprite.dirty == 1
        # A white 2-pixel border around the text, the inside left as it was
        for border_pixel in ((0, 0), (1, 1), (49, 9), (25, 0), (0, 5)):
            assert tuple(text_image.get_at(border_pixel))[:3] == (255, 255, 255)
        assert tuple(text_image.get_at((25, 5)))[:3] == (0, 0, 0)

    def test_remove_hover_border(self, mock_editor, mocker):
        """Removes hover border when no longer hovering, redrawing the text."""
        text_sprite = mock_editor.red_slider.text_sprite
        mock_editor._slider_manager.text_boxes_with_hover_border.add(text_sprite)
        mock_editor._slider_manager._update_slider_text_hover_border(
            mock_editor.red_slider,
            is_text_hovered=False,
        )
        assert text_sprite not in mock_editor._slider_manager.text_boxes_with_hover_border
        text_sprite.update_text.assert_called_once_with(text_sprite.text)

    def test_leaving_a_text_box_without_a_border_redraws_nothing(self, mock_editor):
        """A text box that never had the border is left alone when not hovered."""
        mock_editor._slider_manager._update_slider_text_hover_border(
            mock_editor.red_slider,
            is_text_hovered=False,
        )
        mock_editor.red_slider.text_sprite.update_text.assert_not_called()


# ===========================================================================
# 37. Has Single Animation Canvas
# ===========================================================================


class TestHasSingleAnimationCanvas:
    """Tests for _has_single_animation_canvas."""

    def test_single_animation(self, mock_editor, mocker):
        """Returns True for single animation."""
        mock_editor.canvas.animated_sprite.animations = {'only': [mocker.Mock()]}
        assert mock_editor._ai_integration._has_single_animation_canvas() is True

    def test_multiple_animations(self, mock_editor, mocker):
        """Returns False for multiple animations."""
        mock_editor.canvas.animated_sprite.animations = {
            'a': [mocker.Mock()],
            'b': [mocker.Mock()],
        }
        assert mock_editor._ai_integration._has_single_animation_canvas() is False

    def test_no_canvas(self, mock_editor):
        """Returns False when canvas is not available."""
        mock_editor.canvas = None
        assert mock_editor._ai_integration._has_single_animation_canvas() is False

    def test_no_animated_sprite(self, mock_editor):
        """Returns False when animated sprite is not available."""
        mock_editor.canvas.animated_sprite = None
        assert mock_editor._ai_integration._has_single_animation_canvas() is False


# ===========================================================================
# 38. On Debug Text Change
# ===========================================================================


class TestOnDebugTextChange:
    """Tests for _on_debug_text_change."""

    def test_calls_update_sprite_description(self, mock_editor, mocker):
        """Delegates to _update_sprite_description."""
        mocker.patch.object(mock_editor._ai_integration, '_update_sprite_description')
        mock_editor._ai_integration._on_debug_text_change('new description')
        mock_editor._ai_integration._update_sprite_description.assert_called_once_with(
            'new description',
        )


# ===========================================================================
# 39. Check Current Frame Has Content
# ===========================================================================


class TestCheckCurrentFrameHasContent:
    """Tests for _check_current_frame_has_content."""

    def test_all_key_returns_false(self, mock_editor):
        """Returns False when every pixel is the transparency key (alpha 0)."""
        mock_editor.canvas.pixels = [TRANSPARENCY_KEY_COLOR] * 100
        result = mock_editor._ai_integration._check_current_frame_has_content()
        assert result is False

    def test_all_opaque_magenta_returns_true(self, mock_editor):
        """Returns True for a frame of opaque magenta: a visible color since format version 2."""
        mock_editor.canvas.pixels = [(255, 0, 255, 255)] * 100
        result = mock_editor._ai_integration._check_current_frame_has_content()
        assert result is True

    def test_has_a_visible_pixel_returns_true(self, mock_editor):
        """Returns True when any pixel is visible."""
        mock_editor.canvas.pixels = [TRANSPARENCY_KEY_COLOR] * 99 + [(100, 50, 25)]
        result = mock_editor._ai_integration._check_current_frame_has_content()
        assert result is True

    def test_no_canvas(self, mock_editor):
        """Returns False while the editor has no canvas (AIEditorContext's canvas is None)."""
        mock_editor.canvas = None
        result = mock_editor._ai_integration._check_current_frame_has_content()
        assert result is False

    def test_empty_pixels(self, mock_editor, mocker):
        """Returns False when pixels list is empty."""
        mock_editor.canvas.pixels = []
        result = mock_editor._ai_integration._check_current_frame_has_content()
        assert result is False


# ===========================================================================
# 40. Refresh All Film Strip Widgets
# ===========================================================================


class TestRefreshAllFilmStripWidgets:
    """Tests for _refresh_all_film_strip_widgets."""

    def test_no_film_strip_sprites(self, mock_editor):
        """Does nothing when no film strip sprites exist."""
        mock_editor.film_strip_sprites = {}
        mock_editor.film_strip_coordinator.refresh_all_film_strip_widgets()

    def test_refreshes_all_sprites(self, mock_editor, mocker):
        """Refreshes all film strip sprite widgets."""
        mock_widget = mocker.Mock()
        mock_sprite = mocker.Mock()
        mock_sprite.film_strip_widget = mock_widget
        mock_editor.film_strip_sprites = {'default': mock_sprite}
        mock_editor.film_strip_coordinator.refresh_all_film_strip_widgets()
        mock_widget._initialize_preview_animations.assert_called_once()
        mock_widget.update_layout.assert_called_once()

    def test_refreshes_with_animation_name(self, mock_editor, mocker):
        """Updates frame selection when animation_name is provided."""
        mock_widget = mocker.Mock()
        mock_sprite = mocker.Mock()
        mock_sprite.film_strip_widget = mock_widget
        mock_editor.film_strip_sprites = {'default': mock_sprite}
        mock_editor.canvas.current_animation = 'default'
        mock_editor.canvas.current_frame = 1
        mock_editor.film_strip_coordinator.refresh_all_film_strip_widgets(animation_name='default')
        mock_widget.set_frame_index.assert_called_once_with(1)


# ===========================================================================
# 41. Canvas Operation Methods
# ===========================================================================


class TestResetCanvasForNewFile:
    """Tests for _reset_canvas_for_new_file."""

    def test_resets_dimensions(self, mock_editor, mocker):
        """Resets canvas dimensions and pixels."""
        mock_editor._reset_canvas_for_new_file(16, 16, 20)
        assert mock_editor.canvas.pixels_across == 16
        assert mock_editor.canvas.pixels_tall == 16
        assert mock_editor.canvas.pixel_width == 20
        assert len(mock_editor.canvas.pixels) == 256

    def test_ends_the_pan_in_progress(self, mock_editor):
        """Ends the old canvas's pan gesture."""
        mock_editor._reset_canvas_for_new_file(32, 32, 10)
        mock_editor.canvas.end_panning.assert_called_once()


# ===========================================================================
# 42. Clear Film Strips for New Canvas
# ===========================================================================


class TestClearFilmStripsForNewCanvas:
    """Tests for _clear_film_strips_for_new_canvas."""

    def test_clears_existing_strips(self, mock_editor, mocker):
        """Clears and recreates film strips."""
        mock_sprite = mocker.Mock()
        mock_group = mocker.Mock()
        mock_sprite.groups.return_value = [mock_group]
        mock_editor.film_strips = {'default': mocker.Mock()}
        mock_editor.film_strip_sprites = {'default': mock_sprite}
        mocker.patch.object(mock_editor.film_strip_coordinator, '_create_film_strips')
        mock_editor.film_strip_coordinator.clear_film_strips_for_new_canvas()
        assert len(mock_editor.film_strips) == 0
        assert len(mock_editor.film_strip_sprites) == 0

    def test_no_existing_strips(self, mock_editor, mocker):
        """Creates film strips even when none exist."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_sprites = {}
        mocker.patch.object(mock_editor.film_strip_coordinator, '_create_film_strips')
        mock_editor.film_strip_coordinator.clear_film_strips_for_new_canvas()
        mock_editor.film_strip_coordinator._create_film_strips.assert_called_once()


# ===========================================================================
# 43. Continuous Movement/Adjustment Methods
# ===========================================================================


class TestContinuousMovement:
    """Tests for continuous canvas movement and slider adjustment methods."""

    def test_start_canvas_continuous_movement(self, mock_editor, mocker):
        """Starts continuous canvas movement."""
        mock_editor.mode_switcher.get_controller_position.return_value = mocker.Mock(
            position=(5, 10),
        )
        mocker.patch.object(mock_editor.controller_handler.canvas, '_canvas_move_cursor')
        mock_editor.controller_handler.canvas.start_canvas_continuous_movement(0, 1, 0)
        assert 0 in mock_editor.controller_handler.canvas_continuous_movements
        mock_editor.controller_handler.canvas._canvas_move_cursor.assert_called_once_with(0, 1, 0)

    def test_stop_canvas_continuous_movement(self, mock_editor, mocker):
        """Stops continuous canvas movement."""
        movements = {
            0: {
                'dx': 1,
                'dy': 0,
                'start_time': time.time(),
                'last_movement': time.time(),
                'acceleration_level': 0,
                'start_x': 5,
                'start_y': 10,
            },
        }
        mock_editor.controller_handler.canvas_continuous_movements = movements
        mock_editor.canvas_continuous_movements = movements
        mock_editor.mode_switcher.get_controller_position.return_value = mocker.Mock(
            position=(6, 10),
        )
        mock_editor.mode_switcher.get_controller_mode.return_value = mocker.Mock(value='canvas')
        mock_editor.controller_handler.canvas.stop_canvas_continuous_movement(0)
        assert 0 not in mock_editor.controller_handler.canvas_continuous_movements

    def test_stop_nonexistent_movement(self, mock_editor):
        """Does nothing when stopping nonexistent movement."""
        mock_editor.controller_handler.canvas_continuous_movements = {}
        mock_editor.controller_handler.canvas.stop_canvas_continuous_movement(0)

    def test_update_canvas_no_movements(self, mock_editor):
        """Does nothing when no continuous movements exist."""
        mock_editor.controller_handler.canvas_continuous_movements = {}
        mock_editor.controller_handler.canvas.update_canvas_continuous_movements()


# ===========================================================================
# 44. Detect Clicked Slider
# ===========================================================================


class TestDetectClickedSlider:
    """Tests for SliderManager.detect_clicked_slider."""

    def test_detects_red_slider(self, mock_editor):
        """Detects click on red slider text sprite."""
        mock_editor.red_slider.text_sprite.rect = pygame.Rect(270, 550, 50, 10)
        result = mock_editor._slider_manager.detect_clicked_slider((280, 555))
        assert result is mock_editor.red_slider

    def test_detects_green_slider(self, mock_editor):
        """Detects click on green slider text sprite."""
        mock_editor.green_slider.text_sprite.rect = pygame.Rect(270, 560, 50, 10)
        result = mock_editor._slider_manager.detect_clicked_slider((280, 565))
        assert result is mock_editor.green_slider

    def test_detects_blue_slider(self, mock_editor):
        """Detects click on blue slider text sprite."""
        mock_editor.blue_slider.text_sprite.rect = pygame.Rect(270, 570, 50, 10)
        result = mock_editor._slider_manager.detect_clicked_slider((280, 575))
        assert result is mock_editor.blue_slider

    def test_no_slider_clicked(self, mock_editor):
        """Returns None when no slider is clicked."""
        result = mock_editor._slider_manager.detect_clicked_slider((0, 0))
        assert result is None


# ===========================================================================
# 45. Rename Film Strip Dict Methods
# ===========================================================================


class TestRenameFilmStripDict:
    """Tests for _rename_in_film_strips_dict."""

    def test_renames_entry(self, bitmap_editor, tmp_path):
        """Renames film strip dict entry: the same widget and sprite under the new name."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'old': 1})
        widget = bitmap_editor.film_strips['old']
        strip_sprite = bitmap_editor.film_strip_sprites['old']

        coordinator._rename_in_film_strips_dict('old', 'new')

        assert list(bitmap_editor.film_strips) == ['new']
        assert bitmap_editor.film_strips['new'] is widget
        assert bitmap_editor.film_strip_sprites == {'new': strip_sprite}
        assert widget.current_animation == 'new'

    def test_rename_nonexistent(self, mock_editor):
        """Does nothing when old name does not exist."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_coordinator._rename_in_film_strips_dict('old', 'new')


# ===========================================================================
# 46. Film Strip Animation Timing
# ===========================================================================


class TestUpdateFilmStripAnimationTiming:
    """Tests for _update_film_strip_animation_timing."""

    def test_updates_animations(self, mock_editor, mocker):
        """Updates animations on all film strips."""
        mock_strip = mocker.Mock()
        mock_editor.film_strips = {'default': mock_strip}
        mock_editor.film_strip_coordinator.update_film_strip_animation_timing()
        mock_strip.update_animations.assert_called_once()

    def test_no_film_strips(self, mock_editor, mocker):
        """Does nothing with no film strips."""
        mock_editor.film_strips = {}
        mock_editor.film_strip_sprites = {}
        mock_editor.film_strip_coordinator.update_film_strip_animation_timing()


# ===========================================================================
# 47. Is AI Error Message
# ===========================================================================


class TestIsAiErrorMessage:
    """Tests for _is_ai_error_message."""

    def test_valid_sprite_content(self, mock_editor, mocker):
        """Returns False for valid sprite content."""
        mocker.patch(
            'bitmappy.ai_manager.validate_ai_response',
            return_value=(True, None),
        )
        result = mock_editor._ai_integration._is_ai_error_message('[sprite]\nname = "test"')
        assert result is False

    def test_error_content(self, mock_editor, mocker):
        """Returns True for error/apology content."""
        mocker.patch(
            'bitmappy.ai_manager.validate_ai_response',
            return_value=(False, 'Missing sprite section'),
        )
        result = mock_editor._ai_integration._is_ai_error_message(
            'I apologize, I cannot generate that',
        )
        assert result is True


class TestProcessAiResponseErrors:
    """Tests for _process_ai_response when the worker reports an error."""

    def test_worker_error_is_shown_to_user(self, mock_editor):
        """Shows the worker's error text instead of a generic 'empty' message."""
        mock_editor._ai_integration.pending_ai_requests['req_1'] = AIRequestState(
            original_prompt='draw a cat',
        )
        response = AIResponse(
            content=None,
            error='BadRequestError: Your credit balance is too low to access the Anthropic API.',
        )

        mock_editor._ai_integration._process_ai_response('req_1', response)

        assert 'credit balance is too low' in mock_editor.debug_text.text
        assert 'req_1' not in mock_editor._ai_integration.pending_ai_requests

    def test_empty_response_without_error_keeps_generic_message(self, mock_editor):
        """Falls back to the generic message when no error detail is available."""
        response = AIResponse(content=None)

        mock_editor._ai_integration._process_ai_response('req_2', response)

        assert mock_editor.debug_text.text == 'AI response was empty'


# ===========================================================================
# 48. Ensure Default Animation Exists
# ===========================================================================


class TestEnsureDefaultAnimationExists:
    """Tests for _ensure_default_animation_exists."""

    def test_already_has_animations(self, mock_editor, mocker):
        """Does nothing when animations already exist."""
        animated_sprite = AnimatedSprite()
        walk_frames = [SpriteFrame(pygame.Surface((1, 1)))]
        animated_sprite.animation_data = {'walk': walk_frames}
        mock_editor.film_strip_coordinator._ensure_default_animation_exists(animated_sprite)
        assert animated_sprite.animation_data == {'walk': walk_frames}
        assert 'default' not in animated_sprite.animation_data

    def test_creates_default_animation(self, mock_editor, mocker):
        """Creates default animation when none exist."""
        animated_sprite = AnimatedSprite()
        mock_editor.canvas.pixels_across = 16
        mock_editor.canvas.pixels_tall = 16
        mock_editor.film_strip_coordinator._ensure_default_animation_exists(animated_sprite)
        assert list(animated_sprite.animation_data) == ['default']
        assert len(animated_sprite.animation_data['default']) == 1


# ===========================================================================
# 49. Calculate Film Strip Dimensions
# ===========================================================================


class TestCalculateFilmStripDimensions:
    """Tests for _calculate_film_strip_dimensions."""

    def test_with_color_well(self, mock_editor):
        """Calculates dimensions using color well position."""
        film_strip_x, _film_strip_width = (
            mock_editor.film_strip_coordinator._calculate_film_strip_dimensions()
        )
        # Color well right is 340 (300 + 40), so film_strip_x = 341
        assert film_strip_x == 341

    def test_width_is_at_least_three_hundred(self, mock_editor):
        """A color well near the screen's right edge still leaves a 300-pixel strip."""
        mock_editor.color_well.rect = pygame.Rect(700, 540, 40, 40)
        film_strip_x, film_strip_width = (
            mock_editor.film_strip_coordinator._calculate_film_strip_dimensions()
        )
        assert film_strip_x == 741
        assert film_strip_width == 300

    def test_inside_another_game_the_strip_runs_to_its_own_screen(self, mock_editor):
        """In an Arcade tile the strip ends at the tile's render target, not the host's window.

        Bitmappy once read pygame.display.get_surface(), the host's window inside a tile, and its
        tile diverged at frame 0 (bugs/2026-11-20-bitmappy-tile-read-the-hosts-window.md).
        """
        inner = EngineContext(name='tile')
        with inner.active():
            set_render_target(surface=pygame.Surface((700, 480)))
            _film_strip_x, film_strip_width = (
                mock_editor.film_strip_coordinator._calculate_film_strip_dimensions()
            )

        # Color well right is 340, so the strip starts at 341 and runs to the target's 700
        assert required(pygame.display.get_surface(), what='the display').get_width() != 700
        assert film_strip_width == 700 - 341

    def test_with_no_screen_it_says_so(self, mock_editor, mocker):
        """No display and no render target: an error naming it, not an assert stripped by -O."""
        mocker.patch('bitmappy.film_strip_coordinator.display_surface', return_value=None)

        with pytest.raises(RuntimeError, match='Bitmappy has no screen'):
            mock_editor.film_strip_coordinator._calculate_film_strip_dimensions()


# ===========================================================================
# 50. Finalize Canvas Setup
# ===========================================================================


class TestFinalizeCanvasSetup:
    """Tests for EditorSetup._finalize_canvas_setup (static method)."""

    def test_starts_animation(self, mocker):
        """Starts animation and leaves no class-wide canvas size (BUGS.md #110 item 2)."""
        animated_sprite = mocker.Mock()
        bitmappy_setup.EditorSetup._finalize_canvas_setup(animated_sprite)
        animated_sprite.play.assert_called_once()
        assert 'WIDTH' not in vars(bitmappy_setup.AnimatedCanvasSprite)
        assert 'HEIGHT' not in vars(bitmappy_setup.AnimatedCanvasSprite)


# ===========================================================================
# 51. Adjust Selected Frame After Removal
# ===========================================================================


class TestAdjustSelectedFrameAfterRemoval:
    """Tests for _adjust_selected_frame_after_removal."""

    def test_decrements_frame_index(self, bitmap_editor, tmp_path):
        """Decrements selected frame when frame before it is removed; the canvas follows."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'default': 4})
        frames = bitmap_editor.canvas.animated_sprite.animation_data['default']
        selected = frames[2]
        bitmap_editor.canvas.show_frame('default', 2)
        bitmap_editor.selected_frame = 2
        bitmap_editor.canvas.animated_sprite.remove_frame('default', 1)

        coordinator._adjust_selected_frame_after_removal('default', 1)

        assert bitmap_editor.selected_frame == 1
        assert bitmap_editor.canvas.current_frame == 1
        # Still the frame the user had selected, now one place earlier
        assert frames[bitmap_editor.selected_frame] is selected

    def test_stays_at_zero(self, bitmap_editor, tmp_path):
        """Stays at frame 0 when frame 0 is removed."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        bitmap_editor.selected_frame = 0
        bitmap_editor.canvas.animated_sprite.remove_frame('default', 0)

        coordinator._adjust_selected_frame_after_removal('default', 0)

        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_frame == 0

    def test_clamps_to_max_frame(self, bitmap_editor, tmp_path):
        """Clamps to max frame when out of bounds."""
        coordinator = _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        # A selection past the frames left (as one kept while frames were removed)
        bitmap_editor.selected_frame = 5
        bitmap_editor.canvas.animated_sprite.remove_frame('default', 0)

        coordinator._adjust_selected_frame_after_removal('default', 0)

        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_frame == 0


# ===========================================================================
# 52. Get Glyph for Color
# ===========================================================================


class TestGetGlyphForColor:
    """Tests for _get_glyph_for_color."""

    def test_returns_single_char(self, mock_editor):
        """Returns a single character glyph."""
        result = mock_editor._ai_integration._get_glyph_for_color((255, 0, 0))
        assert len(result) == 1

    def test_consistent_mapping(self, mock_editor):
        """Same color always returns same glyph."""
        result1 = mock_editor._ai_integration._get_glyph_for_color((100, 200, 50))
        result2 = mock_editor._ai_integration._get_glyph_for_color((100, 200, 50))
        assert result1 == result2

    def test_different_colors_get_different_glyphs(self, mock_editor):
        """Two colors never share a glyph."""
        result1 = mock_editor._ai_integration._get_glyph_for_color((0, 0, 0))
        result2 = mock_editor._ai_integration._get_glyph_for_color((255, 255, 255))
        assert result1 != result2


# ===========================================================================
# 53. AI Sprite Position With Film Strips In Transition
# ===========================================================================


class TestUpdateAiSpritePositionDuringTransition:
    """The AI panel is placed on the film strips once they are built: after a load or an add.

    A load may resize the canvas, which places the panel, before the new strips exist; the
    coordinator places it again on the new strips (FilmStripCoordinator.on_sprite_loaded), and
    an added strip places it too (a second strip moves the panel up below it).
    """

    @staticmethod
    def _expected_panel_top(editor: BitmapEditorScene) -> int:
        """The rule: the gap below the second slot, where the second strip is at the top.

        Each test here calls it with the view at the top.

        Returns:
            int: The panel's top.

        """
        assert editor.film_strip_scroll_offset == 0
        second_animation = list(editor.canvas.animated_sprite.animation_data)[1]
        second_strip = editor.film_strips[second_animation]
        return int(second_strip.rect.bottom) + bitmappy_setup.AI_PANEL_GAP_BELOW_STRIPS

    def test_box_below_second_strip_spans_from_color_well_to_screen_edge(
        self, bitmap_editor, tmp_path
    ):
        """After a load of two animations the box sits below the second strip, right of the well.

        The load keeps the canvas size, so nothing resizes: before the fix the panel stayed at
        the bottom, where the editor's one blank strip had put it.
        """
        _open_in_editor(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        panel = bitmap_editor.debug_text.rect
        assert panel.x == bitmap_editor.color_well.rect.right + 1
        assert panel.width == bitmap_editor.screen_width - (bitmap_editor.color_well.rect.right + 1)
        assert panel.y == self._expected_panel_top(bitmap_editor)
        assert bitmap_editor.ai_label.rect.bottom == panel.y

    def test_a_load_that_resizes_the_canvas_places_the_box_below_the_new_strips(
        self, bitmap_editor, tmp_path
    ):
        """A load of another size resizes the canvas before the strips exist: placed after."""
        (tmp_path / 'small').mkdir()
        _open_in_editor(bitmap_editor, tmp_path / 'small', {'idle': 1, 'walk': 1, 'run': 1})
        bigger = make_real_animated_sprite(frame_counts={'stroll': 1, 'leap': 1}, frame_size=(8, 6))
        bigger.name = 'stroll'
        bigger_file = tmp_path / 'bigger.toml'
        bigger.save(str(bigger_file))

        bitmap_editor.load_opened_file(bigger_file)

        assert (bitmap_editor.canvas.pixels_across, bitmap_editor.canvas.pixels_tall) == (8, 6)
        assert bitmap_editor.debug_text.rect.y == self._expected_panel_top(bitmap_editor)

    @pytest.mark.parametrize('scroll_offset', [0, 1, 2])
    @pytest.mark.parametrize('action', ['add', 'delete', 'load'])
    def test_the_box_stays_below_the_second_slot_whatever_the_scroll(
        self, bitmap_editor, tmp_path, action, scroll_offset
    ):
        """Add, delete or load with the strips scrolled: the box stays where it is at the top.

        The panel's place comes from the strip slots, not from the second animation's strip,
        which is in the second slot only with the view at the top: placed by that strip, the
        box landed over the strips shown (y 178 or 17, where 304 is right) and took their clicks
        (bugs/2026-12-08-the-ai-panel-was-placed-over-scrolled-film-strips.md).
        """
        (tmp_path / 'first').mkdir()
        _open_in_editor(bitmap_editor, tmp_path / 'first', {'a': 1, 'b': 1, 'c': 1, 'd': 1})
        panel_with_the_view_at_the_top = bitmap_editor.debug_text.rect.copy()
        bitmap_editor.film_strip_scroll_offset = scroll_offset
        bitmap_editor.update_film_strip_visibility()

        if action == 'add':
            bitmap_editor.film_strip_coordinator.add_new_animation()
        elif action == 'delete':
            bitmap_editor.film_strip_coordinator.delete_animation('a', confirmed=True)
        else:
            (tmp_path / 'second').mkdir()
            _open_in_editor(bitmap_editor, tmp_path / 'second', {'p': 1, 'q': 1, 'r': 1})

        panel = bitmap_editor.debug_text.rect
        assert panel == panel_with_the_view_at_the_top
        shown_strips = [
            sprite.rect for sprite in bitmap_editor.film_strip_sprites.values() if sprite.visible
        ]
        assert shown_strips
        assert not any(panel.colliderect(strip) for strip in shown_strips)

    def test_adding_a_second_animation_moves_the_box_below_it(self, bitmap_editor):
        """The editor's one blank strip leaves the box at the bottom; a second moves it up."""
        bottom_before = bitmap_editor.debug_text.rect.y

        bitmap_editor.film_strip_coordinator.add_new_animation()

        assert bitmap_editor.debug_text.rect.y == self._expected_panel_top(bitmap_editor)
        assert bitmap_editor.debug_text.rect.y < bottom_before


# ===========================================================================
# 54. New Canvas Creation
# ===========================================================================


class TestNewCanvasCreation:
    """Tests for _reset_canvas_for_new_file, _create_fresh_animated_sprite and on_new_file_event."""

    def test_fresh_animated_sprite_is_one_magenta_frame(self, bitmap_editor):
        """The fresh sprite has a single magenta 'default' frame and a matching canvas image."""
        bitmap_editor.canvas.pixels_across = 3
        bitmap_editor.canvas.pixels_tall = 2

        bitmap_editor._create_fresh_animated_sprite(3, 2, 10)

        fresh_sprite = bitmap_editor.canvas.animated_sprite
        assert fresh_sprite.name == 'new_canvas'
        assert list(fresh_sprite.animation_data) == ['default']
        frames = fresh_sprite.animation_data['default']
        assert len(frames) == 1
        assert frames[0].get_pixel_data() == [TRANSPARENCY_KEY_COLOR] * 6
        assert fresh_sprite.frame_manager.current_animation == 'default'
        assert bitmap_editor.canvas.image.get_size() == (30, 20)
        assert bitmap_editor.canvas.rect.topleft == (0, 24)
        # The redraw it asks for shows every pixel as transparent (the checkerboard)
        assert _cell_rgb_colors(bitmap_editor, x=2, y=1) <= CHECKERBOARD_COLORS

    def test_new_file_forgets_the_pending_ai_requests(self, bitmap_editor):
        """A new file resets the canvas and forgets the AI requests of the old one."""
        bitmap_editor._ai_integration.pending_ai_requests['earlier'] = AIRequestState(
            original_prompt='earlier'
        )
        bitmap_editor.debug_text.text = EARLIER_TEXT
        bitmap_editor.dirty = 0

        bitmap_editor.on_new_file_event('8x4')

        assert bitmap_editor.canvas.pixels_across == 8
        assert bitmap_editor.canvas.pixels_tall == 4
        assert len(bitmap_editor.canvas.animated_sprite.animation_data['default']) == 1
        assert not bitmap_editor.debug_text.text
        assert bitmap_editor.dirty == 1
        assert bitmap_editor._ai_integration.pending_ai_requests == {}


# ===========================================================================
# 55. Right Mouse Button Colour Sampling
# ===========================================================================


def _held_keys(*keys):
    """Build a polled-input stand-in with the given keys held.

    Args:
        *keys: The pygame key codes that are held.

    Returns:
        SimpleNamespace: An object answering key_pressed(key).

    """
    return SimpleNamespace(key_pressed=lambda key: key in keys)


def _slider_values(editor):
    """Read the four slider values.

    Args:
        editor: The editor scene.

    Returns:
        tuple: (red, green, blue, alpha).

    """
    return (
        editor.red_slider.value,
        editor.green_slider.value,
        editor.blue_slider.value,
        editor.alpha_slider.value,
    )


class TestRightMouseButtonSampling:
    """Tests for on_right_mouse_button_up_event and _sample_canvas_pixel."""

    @pytest.fixture(autouse=True)
    def _no_held_keys(self, mocker):
        """Answer polled input with no keys held."""
        mocker.patch.object(bitmappy, 'current_input', return_value=_held_keys())

    def test_canvas_rect_beyond_pixel_grid_is_not_sampled(self, mock_editor):
        """A point in the canvas rect but past the pixel grid is not a canvas pixel."""
        mock_editor.canvas.pixels_across = 2

        assert (
            mock_editor._sample_canvas_pixel(_make_event(pos=(100, 30)), is_shift_click=False)
            is False
        )

    def test_pixel_index_beyond_pixel_data_is_not_sampled(self, mock_editor):
        """A grid position with no pixel data behind it is not sampled."""
        mock_editor.canvas.pixels = [(1, 2, 3)]

        assert (
            mock_editor._sample_canvas_pixel(_make_event(pos=(15, 25)), is_shift_click=False)
            is False
        )


@pytest.mark.draws_frames
class TestRightClickSamplingInTheRunningEditor:
    """Right clicks sample a color: the real editor, each click posted as the player's input.

    The click (a press and a release of button 3) is posted through ``post_input_event`` and
    delivered by the engine's own frame; ``TestRightMouseButtonSampling``'s stand-in editor and
    polled input are not used.
    """

    def test_sprite_that_handles_the_click_stops_sampling(self, idle_editor, mocker):
        """A sprite that handles the right click keeps the sliders unchanged.

        The film strip, off its frames, takes the right click (it answers True).
        """
        scene = idle_editor.scene
        before = _slider_values(scene)
        strip_release = mocker.spy(
            idle_editor.strip_sprite('strip_1'), 'on_right_mouse_button_up_event'
        )

        idle_editor.press_button(
            idle_editor.strip_position_off_frames_and_previews('strip_1'), button=3
        )

        assert strip_release.spy_return is True
        assert _slider_values(scene) == before

    def test_a_sprite_that_does_not_handle_the_right_click_lets_the_canvas_sample(
        self, idle_editor, mocker
    ):
        """A sprite under the cursor with RootSprite's silent handler lets the canvas sample.

        The canvas itself is the sprite under the cursor.
        """
        scene = idle_editor.scene
        scene.canvas.pixels[0] = (11, 22, 33, 44)
        canvas_release = mocker.spy(scene.canvas, 'on_right_mouse_button_up_event')

        idle_editor.press_button(idle_editor.canvas_point(x=0, y=0), button=3)

        assert not canvas_release.spy_return
        assert _slider_values(scene) == (11, 22, 33, 44)

    def test_canvas_rgba_pixel_sets_all_four_sliders(self, idle_editor):
        """A right click on the canvas samples the RGBA pixel under the cursor."""
        scene = idle_editor.scene
        # Pixel (2, 1) on the 32-wide canvas
        scene.canvas.pixels[1 * 32 + 2] = (10, 20, 30, 40)

        idle_editor.press_button(idle_editor.canvas_point(x=2, y=1), button=3)

        assert _slider_values(scene) == (10, 20, 30, 40)

    def test_canvas_rgb_pixel_samples_as_opaque(self, idle_editor):
        """An RGB canvas pixel is sampled with alpha 255."""
        scene = idle_editor.scene
        scene.alpha_slider.value = 7
        scene.canvas.pixels[0] = (1, 2, 3)

        idle_editor.press_button(idle_editor.canvas_point(x=0, y=0), button=3)

        assert _slider_values(scene) == (1, 2, 3, 255)

    def test_shift_right_click_on_canvas_samples_the_screen(self, idle_editor, mocker):
        """Shift held while right clicking the canvas samples the screen instead."""
        scene = idle_editor.scene
        before = _slider_values(scene)
        sample_from_screen = mocker.patch.object(scene._slider_manager, 'sample_color_from_screen')
        position = idle_editor.canvas_point(x=0, y=0)
        idle_editor.key_down(pygame.K_RSHIFT)

        idle_editor.press_button(position, button=3)
        idle_editor.key_up(pygame.K_RSHIFT)

        sample_from_screen.assert_called_once_with(position)
        assert _slider_values(scene) == before

    def test_click_off_canvas_samples_the_screen_as_opaque(self, idle_editor):
        """Outside the canvas, the screen pixel is sampled and alpha set to 255."""
        scene = idle_editor.scene
        place = idle_editor.empty_place()
        scene.alpha_slider.value = 3
        idle_editor.settle()
        shown = tuple(scene.screen.get_at(place))[:3]

        idle_editor.press_button(place, button=3)

        assert _slider_values(scene) == (*shown, 255)

    def test_click_off_screen_changes_nothing(self, idle_editor):
        """A position outside the screen surface is ignored."""
        scene = idle_editor.scene
        before = _slider_values(scene)

        idle_editor.press_button((900, 900), button=3)

        assert _slider_values(scene) == before


# ===========================================================================
# 56. Left Mouse Button Down
# ===========================================================================


class TestOnLeftMouseButtonDownEvent:
    """Tests for on_left_mouse_button_down_event and _handle_scroll_arrow_click."""

    @pytest.mark.draws_frames
    def test_visible_up_arrow_goes_to_previous_animation(self, idle_editor, mocker):
        """Clicking the visible up arrow moves the canvas to the previous animation.

        Four animations, the last one shown, so the up arrow shows over the strips.
        """
        scene = idle_editor.scene
        scene.film_strip_coordinator.on_sprite_loaded(
            make_real_animated_sprite(frame_counts={'idle': 2, 'walk': 2, 'jump': 2, 'attack': 2})
        )
        idle_editor.settle()
        for _ in range(3):
            idle_editor.press_key(pygame.K_DOWN)
        idle_editor.settle()
        (up_arrow,) = [
            sprite
            for sprite in scene.all_sprites
            if isinstance(sprite, ScrollArrowSprite) and sprite.direction == 'up' and sprite.visible
        ]
        previous_animation = mocker.spy(scene.canvas, 'previous_animation')
        position = up_arrow.rect.clip(scene.screen.get_rect()).center

        idle_editor.mouse_down(position)

        previous_animation.assert_called_once()
        assert scene.is_dragging_film_strips is False
        idle_editor.mouse_up(position)

    def test_a_hidden_up_arrow_or_a_visible_down_arrow_is_not_consumed(self, mock_editor):
        """Only a visible up arrow takes the click: a hidden one or a down arrow does not."""
        hidden_up_arrow = ScrollArrowSprite(direction='up')
        down_arrow = ScrollArrowSprite(direction='down')
        down_arrow.visible = True

        assert mock_editor._handle_scroll_arrow_click([hidden_up_arrow, down_arrow]) is False
        mock_editor.canvas.previous_animation.assert_not_called()

    def test_hidden_and_other_arrows_are_not_consumed(self, mock_editor):
        """Hidden arrows and arrows of other directions do not consume the click."""
        hidden_up_arrow = SimpleNamespace(direction='up', visible=False)
        down_arrow = SimpleNamespace(direction='down', visible=True)

        assert mock_editor._handle_scroll_arrow_click([hidden_up_arrow, down_arrow]) is False

    def test_clicked_slider_gets_the_click_and_drag_scroll_starts(self, mock_editor, mocker):
        """A click on a slider's text box reaches that slider, and film strip dragging starts.

        It calls the handler itself, the strip area patched to hold a slider: no place on the
        screen is both, so no posted click can arrange it (plans/future-work.md).
        """
        mocker.patch.object(
            mock_editor._slider_manager,
            'detect_clicked_slider',
            return_value=mock_editor.green_slider,
        )
        mocker.patch.object(
            mock_editor.film_strip_coordinator,
            'is_mouse_in_film_strip_area',
            return_value=True,
        )
        other_sprite = mocker.Mock(spec=['on_left_mouse_button_down_event'])
        mock_editor.sprites_at_position = mocker.Mock(return_value=[other_sprite])
        # The press asks whether each sprite is still in the scene: a real group, not a mock
        mock_editor.all_sprites = pygame.sprite.LayeredDirty()
        mock_editor.film_strip_scroll_offset = 3
        event = _make_event(pos=(15, 562), button=1)

        mock_editor.on_left_mouse_button_down_event(event)

        mock_editor.green_slider.on_left_mouse_button_down_event.assert_called_once_with(event)
        other_sprite.on_left_mouse_button_down_event.assert_called_once_with(event)
        assert mock_editor.is_dragging_film_strips is True
        assert mock_editor.film_strip_drag_start_y == 562
        assert mock_editor.film_strip_drag_start_offset == 3

    @pytest.mark.draws_frames
    def test_only_the_editing_text_boxes_are_committed(self):
        """A press commits the alpha text box being edited, and no other."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            scene = editor.scene
            sliders = (scene.red_slider, scene.green_slider, scene.blue_slider, scene.alpha_slider)
            changes: list[str] = []
            for slider in sliders:
                slider.on_change = lambda changed: changes.append(changed.name)
            editor.click(scene.alpha_slider.text_sprite.rect.center)
            for key in (pygame.K_6, pygame.K_4):
                editor.press_key(key)

            editor.click(editor.canvas_point(x=5, y=5))

            assert changes == ['A']
            assert [slider.value for slider in sliders] == [255, 255, 255, 64]
            assert scene.is_dragging_film_strips is False


# ===========================================================================
# 57. Drag, Mouse Up and Motion Routing
# ===========================================================================


class TestMouseRouting:
    """Tests for drag, mouse-up and motion routing to sprites and sliders."""

    @pytest.mark.draws_frames
    def test_drag_off_canvas_reaches_canvas_and_sprites(self, idle_editor, mocker):
        """A drag outside the canvas still reaches the canvas and the sprites under it.

        The drag goes over the AI box, off the canvas and the film strips.
        """
        scene = idle_editor.scene
        idle_editor.mouse_down(idle_editor.empty_place())
        place = (scene.debug_text.rect.x + 100, scene.debug_text.rect.y + 100)
        canvas_drag = mocker.spy(scene.canvas, 'on_left_mouse_drag_event')
        box_drag = mocker.spy(scene.debug_text, 'on_left_mouse_drag_event')

        idle_editor.move_mouse(place, buttons=(1, 0, 0))

        canvas_drag.assert_called_once()
        assert canvas_drag.call_args.args[0].pos == place
        assert box_drag.call_count >= 1
        assert all(call.args[0].pos == place for call in box_drag.call_args_list)
        idle_editor.mouse_up(place)
        # A click elsewhere takes the keyboard back from the AI box, as the player does
        idle_editor.click(idle_editor.empty_place())

    @pytest.mark.draws_frames
    def test_mouse_up_releases_dragging_sliders(self, idle_editor):
        """Every slider that is being dragged is released at the left button's release."""
        scene = idle_editor.scene
        position = idle_editor.empty_place()
        idle_editor.mouse_down(position)
        for slider_name in ('red_slider', 'green_slider', 'blue_slider', 'alpha_slider'):
            getattr(scene, slider_name).dragging = True

        idle_editor.mouse_up(position)

        for slider_name in ('red_slider', 'green_slider', 'blue_slider', 'alpha_slider'):
            assert getattr(scene, slider_name).dragging is False

    @pytest.mark.draws_frames
    def test_mouse_up_reaches_only_visible_sprites_under_the_cursor(self, idle_editor, mocker):
        """Mouse up goes to visible sprites under the cursor, not hidden or distant ones.

        Under the cursor: the menu bar (visible) and the hidden up arrow over the strips; the
        canvas is distant. The press is elsewhere, so only the release comes here.
        """
        scene = idle_editor.scene
        (hidden,) = [
            sprite
            for sprite in scene.all_sprites
            if isinstance(sprite, ScrollArrowSprite) and not sprite.visible
        ][:1]
        position = hidden.rect.clip(scene.screen.get_rect()).center
        (under_cursor,) = [
            sprite
            for sprite in scene.all_sprites
            if sprite.visible and sprite.rect.collidepoint(position)
        ]
        distant = scene.canvas
        assert not distant.rect.collidepoint(position)
        idle_editor.mouse_down(idle_editor.empty_place())
        spies = {
            name: mocker.spy(sprite, 'on_mouse_button_up_event')
            for name, sprite in (
                ('under cursor', under_cursor),
                ('hidden', hidden),
                ('distant', distant),
            )
        }

        idle_editor.mouse_up(position)

        spies['under cursor'].assert_called_once()
        assert spies['under cursor'].call_args.args[0].pos == position
        spies['hidden'].assert_not_called()
        spies['distant'].assert_not_called()

    @pytest.mark.draws_frames
    def test_mouse_drag_reaches_visible_sprites(self, idle_editor, mocker):
        """Mouse drags go to visible sprites only (the canvas is drawn; the up arrow is hidden)."""
        scene = idle_editor.scene
        hidden_sprite = next(
            sprite
            for sprite in scene.all_sprites
            if isinstance(sprite, ScrollArrowSprite) and not sprite.visible
        )
        start = idle_editor.empty_place()
        idle_editor.mouse_down(start)
        visible_drag = mocker.spy(scene.canvas, 'on_mouse_drag_event')
        hidden_drag = mocker.spy(hidden_sprite, 'on_mouse_drag_event')

        idle_editor.move_mouse((start[0] + 2, start[1]), buttons=(1, 0, 0))

        visible_drag.assert_called_once()
        hidden_drag.assert_not_called()
        idle_editor.mouse_up((start[0] + 2, start[1]))

    @pytest.mark.draws_frames
    def test_mouse_motion_reaches_visible_sprites_and_hovers_sliders(self, idle_editor, mocker):
        """Mouse motion updates slider hover and reaches visible sprites only."""
        scene = idle_editor.scene
        hidden_sprite = next(
            sprite
            for sprite in scene.all_sprites
            if isinstance(sprite, ScrollArrowSprite) and not sprite.visible
        )
        place = idle_editor.empty_place()
        hover = mocker.spy(scene._slider_manager, 'update_slider_hover_effects')
        visible_motion = mocker.spy(scene.canvas, 'on_mouse_motion_event')
        hidden_motion = mocker.spy(hidden_sprite, 'on_mouse_motion_event')

        idle_editor.move_mouse(place)

        hover.assert_called_once_with(place)
        visible_motion.assert_called_once()
        hidden_motion.assert_not_called()


# ===========================================================================
# 58. Scene Lifecycle and Frame Update
# ===========================================================================


class TestSceneLifecycleAndUpdate:
    """Tests for setup, text submit, update, _update_animated_canvas and cleanup."""

    def test_text_submit_goes_to_ai_integration(self, mock_editor, mocker):
        """Submitted text is handed to the AI integration."""
        submit = mocker.patch.object(mock_editor._ai_integration, 'on_text_submit_event')

        mock_editor.on_text_submit_event('draw a cat')

        submit.assert_called_once_with('draw a cat')

    def test_setup_sets_up_ai_integration(self, mock_editor, mocker):
        """Scene setup sets up the AI integration."""
        ai_setup = mocker.patch.object(mock_editor._ai_integration, 'setup')

        mock_editor.setup()

        ai_setup.assert_called_once()

    def test_animated_canvas_update_tracks_frames_and_log_time(self, mock_editor, mocker):
        """Each update counts, advances the canvas animation and remembers the shown frame."""
        clock = mocker.patch(
            'glitchygames.clock.frame_clock_seconds', side_effect=[10.0, 10.0, 11.5]
        )
        mocker.patch.object(
            mock_editor.film_strip_coordinator, 'update_film_strip_animation_timing'
        )
        mocker.patch.object(mock_editor.controller_handler, 'render_visual_indicators')
        mock_editor.canvas.animated_sprite.current_frame = 1

        mock_editor._update_animated_canvas()
        mock_editor.canvas.animated_sprite.current_frame = 0
        mock_editor._update_animated_canvas()

        assert clock.call_count == 3
        assert mock_editor._debug_animation_counter == 2
        assert mock_editor._last_animation_log_time == pytest.approx(11.5)
        assert mock_editor._last_animation_frame == 0
        assert mock_editor.canvas.update_animation.call_count == 2
        mock_editor.canvas.update_animation.assert_called_with(mock_editor.dt)

    def test_update_runs_every_per_frame_service(self, mock_editor, mocker):
        """A scene update animates the canvas and runs the controller and AI checks."""
        from glitchygames.scenes.scene import Scene

        mocker.patch.object(Scene, 'update')
        update_canvas = mocker.patch.object(mock_editor, '_update_animated_canvas')
        adjustments = mocker.patch.object(
            mock_editor.controller_handler, 'update_continuous_adjustments'
        )
        movements = mocker.patch.object(
            mock_editor.controller_handler, 'update_continuous_movements'
        )
        ai_responses = mocker.patch.object(mock_editor._ai_integration, 'check_responses')

        mock_editor.update()

        update_canvas.assert_called_once()
        adjustments.assert_called_once()
        movements.assert_called_once()
        ai_responses.assert_called_once()

    def test_update_animates_the_canvas_once_a_frame(self, mock_editor, mocker):
        """Each update animates the canvas once (the canvas always has a sprite)."""
        from glitchygames.scenes.scene import Scene

        mocker.patch.object(Scene, 'update')
        update_canvas = mocker.patch.object(mock_editor, '_update_animated_canvas')
        mocker.patch.object(mock_editor._ai_integration, 'check_responses')

        mock_editor.update()

        update_canvas.assert_called_once_with()

    def test_animated_canvas_update_on_the_same_frame_keeps_the_last_frame(
        self,
        mock_editor,
        mocker,
    ):
        """Two updates on the same frame leave the remembered frame unchanged."""
        mocker.patch.object(
            mock_editor.film_strip_coordinator, 'update_film_strip_animation_timing'
        )
        mocker.patch.object(mock_editor.controller_handler, 'render_visual_indicators')
        mock_editor.canvas.animated_sprite.current_frame = 2

        mock_editor._update_animated_canvas()
        mock_editor._update_animated_canvas()

        assert mock_editor._last_animation_frame == 2
        assert mock_editor.canvas.update_animation.call_count == 2

    def test_voice_cleanup_stops_and_drops_the_voice_manager(self, mock_editor):
        """A running voice manager is stopped and forgotten."""
        stopped = []
        mock_editor.voice_manager = SimpleNamespace(stop_listening=lambda: stopped.append(True))

        mock_editor._cleanup_voice_recognition()

        assert stopped == [True]
        assert mock_editor.voice_manager is None

    def test_voice_cleanup_without_a_voice_manager_does_nothing(self, mock_editor, mocker):
        """With no voice manager, cleanup logs nothing and leaves it None."""
        mock_editor.voice_manager = None
        log_info = mocker.patch.object(mock_editor.log, 'info')

        mock_editor._cleanup_voice_recognition()

        assert mock_editor.voice_manager is None
        log_info.assert_not_called()

    def test_voice_cleanup_failure_is_logged_and_kept(self, mock_editor, mocker):
        """A voice manager that fails to stop is kept and the failure logged."""
        voice_manager = mocker.Mock()
        voice_manager.stop_listening.side_effect = OSError('microphone busy')
        mock_editor.voice_manager = voice_manager
        log_exception = mocker.patch.object(mock_editor.log, 'exception')

        mock_editor._cleanup_voice_recognition()

        assert mock_editor.voice_manager is voice_manager
        log_exception.assert_called_once()


# ===========================================================================
# 59. Keyboard Handling
# ===========================================================================


class TestKeyboardHandling:
    """Tests for key-down routing: panning, arrows, slider mode, canvas and parent fallback."""

    @pytest.fixture(autouse=True)
    def _no_text_input(self, mock_editor, mocker):
        """Make sure no text box or slider text field takes the key."""
        mock_editor.debug_text.is_active = False
        mocker.patch.object(
            mock_editor._slider_manager, 'handle_slider_text_input', return_value=False
        )

    def test_shift_with_non_arrow_key_is_not_a_ctrl_shortcut(self, mock_editor, mocker):
        """Ctrl+Shift with a key that is neither an arrow nor a shortcut is not handled."""
        panning = mocker.patch.object(mock_editor._frame_operations, 'handle_canvas_panning')
        event = _make_event(key=pygame.K_q)

        handled = mock_editor._handle_ctrl_key_shortcuts(
            event, pygame.KMOD_CTRL | pygame.KMOD_SHIFT
        )

        assert handled is False
        panning.assert_not_called()

    def test_ctrl_shift_arrow_pans_the_canvas(self, mock_editor, mocker):
        """Ctrl+Shift+Left pans the canvas one step left."""
        panning = mocker.patch.object(mock_editor._frame_operations, 'handle_canvas_panning')
        event = _make_event(key=pygame.K_LEFT)

        handled = mock_editor._handle_ctrl_key_shortcuts(
            event, pygame.KMOD_CTRL | pygame.KMOD_SHIFT
        )

        assert handled is True
        panning.assert_called_once_with(delta_x=-1, delta_y=0)

    def test_arrow_navigation_is_consumed_and_moves_the_canvas(self, mock_editor):
        """UP and DOWN are consumed and move the canvas; another key is not consumed."""
        assert mock_editor._handle_arrow_key_navigation(_make_event(key=pygame.K_UP)) is True
        assert mock_editor._handle_arrow_key_navigation(_make_event(key=pygame.K_DOWN)) is True
        assert mock_editor._handle_arrow_key_navigation(_make_event(key=pygame.K_a)) is False
        mock_editor.canvas.previous_animation.assert_called_once_with()
        mock_editor.canvas.next_animation.assert_called_once_with()

    def test_slider_mode_entered_during_handling_skips_canvas(self, mock_editor, mocker):
        """When slider mode starts while the key is being handled, the canvas is skipped."""
        mocker.patch.object(
            mock_editor._slider_manager,
            'is_any_controller_in_slider_mode',
            side_effect=[False, True],
        )

        mock_editor._handle_key_down_actions(_make_event(key=pygame.K_a, mod=0))

        mock_editor.canvas.handle_keyboard_event.assert_not_called()

    def test_onion_toggle_toggles_and_asks_the_canvas_to_redraw(self, mock_editor):
        """O toggles onion skinning and asks the canvas for a repaint."""
        from bitmappy.onion_skinning import get_onion_skinning_manager

        onion_manager = get_onion_skinning_manager()
        state_before = onion_manager.global_onion_skinning_enabled
        mock_editor.canvas.animated_sprite.animations = {'default': [object()]}
        try:
            mock_editor._handle_key_down_actions(_make_event(key=pygame.K_o, mod=0))
            assert onion_manager.global_onion_skinning_enabled is not state_before
            mock_editor.canvas.request_redraw.assert_called_once_with()
        finally:
            onion_manager.global_onion_skinning_enabled = state_before

    def test_a_key_goes_to_the_canvas_not_the_parent_scene(self, mock_editor, mocker):
        """A key goes to the canvas's keyboard handler (the canvas always has one)."""
        from glitchygames.scenes.scene import Scene

        parent_handler = mocker.patch.object(Scene, 'on_key_down_event')
        event = _make_event(key=pygame.K_a, mod=0)

        mock_editor._route_to_canvas_or_parent(event)

        mock_editor.canvas.handle_keyboard_event.assert_called_once_with(pygame.K_a)
        parent_handler.assert_not_called()

    def test_key_with_editing_film_strip_is_not_routed(self, mock_editor):
        """While a film strip name is being edited, keys do not reach the canvas."""
        mock_editor.film_strips = {
            'idle': SimpleNamespace(editing_animation=None),
            'walk': SimpleNamespace(editing_animation='walk'),
        }

        mock_editor._route_to_canvas_or_parent(_make_event(key=pygame.K_a, mod=0))

        mock_editor.canvas.handle_keyboard_event.assert_not_called()

    def test_key_with_idle_film_strips_reaches_the_canvas(self, mock_editor):
        """With no film strip being edited, the key reaches the canvas."""
        mock_editor.film_strips = {'idle': SimpleNamespace(editing_animation=None)}

        mock_editor._route_to_canvas_or_parent(_make_event(key=pygame.K_a, mod=0))

        mock_editor.canvas.handle_keyboard_event.assert_called_once_with(pygame.K_a)

    def test_scene_key_events_use_the_editor_handler(self, mock_editor, mocker):
        """Scene-level key events are handled by the editor's own key handler."""
        handler = mocker.patch.object(mock_editor, 'on_key_down_event')
        event = _make_event(key=pygame.K_a)

        mock_editor._handle_scene_key_events(event)

        handler.assert_called_once_with(event)


@pytest.mark.draws_frames
class TestKeyboardHandlingInTheRunningEditor:
    """Key-down routing on the real editor: each key posted as the player's input.

    The keys are posted through ``post_input_event`` and delivered by the engine's own frame;
    slider mode is a stand-in pad's slot put in a slider mode.
    """

    def test_down_arrow_moves_to_next_animation(self, idle_editor, mocker):
        """DOWN moves the canvas to the next animation and scrolls the film strips to it."""
        scene = idle_editor.scene
        next_animation = mocker.spy(scene.canvas, 'next_animation')
        scroll = mocker.spy(scene.film_strip_coordinator, 'scroll_to_current_animation')

        idle_editor.press_key(pygame.K_DOWN)

        next_animation.assert_called_once()
        scroll.assert_called_once()

    @pytest.mark.black_frame_expected(reason='the slider mode tests inspect calls, not the screen')
    @pytest.mark.parametrize(
        ('key', 'direction'),
        [(pygame.K_UP, 'up'), (pygame.K_DOWN, 'down')],
    )
    def test_slider_mode_arrows_navigate_slider_modes(self, pad_editor, mocker, key, direction):
        """In slider mode UP and DOWN move between slider modes, not animations."""
        scene = pad_editor.scene
        _pad_in_mode(pad_editor, ControllerMode.R_SLIDER)
        navigation = mocker.spy(scene.controller_handler, 'handle_slider_mode_navigation')
        previous_animation = mocker.spy(scene.canvas, 'previous_animation')
        next_animation = mocker.spy(scene.canvas, 'next_animation')

        pad_editor.press_key(key)

        navigation.assert_called_once_with(direction)
        previous_animation.assert_not_called()
        next_animation.assert_not_called()

    @pytest.mark.black_frame_expected(reason='the slider mode tests inspect calls, not the screen')
    def test_slider_mode_other_keys_do_not_reach_the_canvas(self, pad_editor, mocker):
        """In slider mode other keys are swallowed rather than routed to the canvas."""
        scene = pad_editor.scene
        _pad_in_mode(pad_editor, ControllerMode.R_SLIDER)
        navigation = mocker.spy(scene.controller_handler, 'handle_slider_mode_navigation')
        canvas_keys = mocker.spy(scene.canvas, 'handle_keyboard_event')

        pad_editor.press_key(pygame.K_a)

        navigation.assert_not_called()
        canvas_keys.assert_not_called()


# ===========================================================================
# 60. Undo/Redo Fallback Paths
# ===========================================================================


class TestUndoRedoFallbacks:
    """A failed undo or redo leaves the canvas alone; a sprite with no animations shows nothing."""

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'No animations available - this should not happen'
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Current animation 'default' no longer exists, switching to first",
    )
    def test_synchronize_with_no_animations_shows_nothing(self, bitmap_editor, tmp_path):
        """A sprite left with no animations is not switched to any frame."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        bitmap_editor.canvas.show_frame('default', 1)
        bitmap_editor.canvas.force_redraw()
        # Drawn and clean: a repaint asked for now would mark it again (request_redraw)
        bitmap_editor.canvas.dirty = 0
        bitmap_editor.canvas.animated_sprite.remove_animation('default')

        bitmap_editor._synchronize_canvas_state_after_undo()

        # The canvas keeps the name and frame it had, and no repaint is asked for
        assert bitmap_editor.canvas.current_animation == 'default'
        assert bitmap_editor.canvas.current_frame == 1
        assert bitmap_editor.canvas.dirty == 0


# ===========================================================================
# 61. Event Handling and Drop Files
# ===========================================================================


class TestEventHandlingAndDropFiles:
    """Tests for file drops."""

    @pytest.mark.draws_frames
    def test_drop_file_goes_to_file_io(self, idle_editor, mocker, tmp_path):
        """A dropped file is handed to the file I/O manager."""
        file_io_drop = mocker.spy(idle_editor.scene._file_io, 'on_drop_file_event')
        path = tmp_path / 'sprite.toml'
        path.write_text('# dropped off the canvas: not read\n', encoding='utf-8')

        idle_editor.drop_file_at(path, position=idle_editor.empty_place())

        file_io_drop.assert_called_once()
        (event,) = file_io_drop.call_args.args
        assert event.file == str(path)


# ===========================================================================
# 62. Film Strip and Frame Operation Delegation
# ===========================================================================


class TestDelegation:
    """Tests for the editor methods that hand work to its subsystems."""

    def test_update_scroll_arrows(self, mock_editor, mocker):
        """update_scroll_arrows is handled by the film strip coordinator."""
        delegate = mocker.patch.object(mock_editor.film_strip_coordinator, 'update_scroll_arrows')

        mock_editor.update_scroll_arrows()

        delegate.assert_called_once()

    def test_submit_pixel_changes_if_ready(self, mock_editor, mocker):
        """submit_pixel_changes_if_ready is handled by the frame operations manager."""
        delegate = mocker.patch.object(
            mock_editor._frame_operations, 'submit_pixel_changes_if_ready'
        )

        mock_editor.submit_pixel_changes_if_ready()

        delegate.assert_called_once()


class TestEditorConstructionAndArguments:
    """Tests for BitmapEditorScene construction defaults and command line arguments."""

    def test_options_without_a_size_default_to_a_32_by_32_canvas(self, mocker):
        """Constructing the editor with options that give no size gives the default 32x32."""
        from bitmappy.controllers.manager import MultiControllerManager

        mocker.patch.object(MultiControllerManager, '_instance', None)

        scene = BitmapEditorScene(options={})

        assert scene.options['size'] == '32x32'
        assert (scene.canvas.pixels_across, scene.canvas.pixels_tall) == (32, 32)

    def test_arguments_add_version_and_size(self):
        """The editor adds --version and --size (default 32x32) to the parser."""
        parser = argparse.ArgumentParser()

        BitmapEditorScene.args(parser)

        assert parser.parse_args([]).size == '32x32'
        assert parser.parse_args(['--size', '16x8']).size == '16x8'

    @pytest.mark.parametrize('version_flag', ['-v', '--version'])
    def test_version_flag_prints_the_version_and_exits(self, capsys, version_flag):
        """-v/--version prints the editor's name and version and exits (BUGS.md #178 item 25)."""
        parser = argparse.ArgumentParser()
        BitmapEditorScene.args(parser)

        with pytest.raises(SystemExit) as exit_info:
            parser.parse_args([version_flag])

        assert exit_info.value.code == 0
        assert capsys.readouterr().out == 'Bitmappy 1.0\n'


# ===========================================================================
# Drawing in the real editor: undo, redo and a new canvas redraw the canvas image
# ===========================================================================

MAGENTA_RGB = (255, 0, 255)
# What a transparent (alpha 0) pixel's cell shows on the canvas
CHECKERBOARD_COLORS = {CHECKERBOARD_LIGHT, CHECKERBOARD_DARK}
PAINT_RGB = (200, 10, 10)


def _paint_pixel(editor: UndoingEditor, *, x, y, color):
    """Paint one canvas pixel with a mouse press and release, posted as the player's input."""
    editor.scene.canvas.active_color = color
    _click_pixel(editor, x=x, y=y)


def _click_pixel(editor: UndoingEditor, *, x, y):
    """Click one canvas pixel (press and release, posted as input), with the brush as it is."""
    canvas = editor.scene.canvas
    position = (
        canvas.rect.x + x * canvas.pixel_width + 1,
        canvas.rect.y + y * canvas.pixel_height + 1,
    )
    editor.mouse_down(position)
    editor.mouse_up(position)


def _drawn_rgb_at(editor, *, x, y):
    """Return the RGB colour the canvas image shows at the centre of a pixel's square.

    Returns:
        tuple[int, int, int]: The drawn colour.

    """
    canvas = editor.canvas
    # A change asks for a repaint; the frame's last step does it (as the running editor does)
    canvas.repaint_if_requested()
    center = (
        x * canvas.pixel_width + canvas.pixel_width // 2,
        y * canvas.pixel_height + canvas.pixel_height // 2,
    )
    return tuple(canvas.image.get_at(center))[:3]


class TestTransparencySavesAsTheKey:
    """What the editor shows as transparent saves with the key's glyph (sprite clean-up Task 5b)."""

    @staticmethod
    def _saved_rows(editor, path):
        """Save the canvas and return its pixel rows, as the file has them.

        Returns:
            list[str]: The rows.

        """
        editor.canvas.on_save_file_event(str(path))
        document = tomllib.loads(path.read_text(encoding='utf-8'))
        return document['sprite']['pixels'].strip('\n').split('\n')

    def test_a_new_canvas_saves_and_reloads_as_all_key(self, bitmap_editor, tmp_path):
        """A new 3x2 canvas saves as every pixel the key glyph, and loads back all key."""
        bitmap_editor.on_new_file_event('3x2')
        path = tmp_path / 'blank.toml'

        rows = self._saved_rows(bitmap_editor, path)

        assert rows == ['\u2588' * 3] * 2
        reloaded = AnimatedSprite(str(path))
        (frames,) = reloaded.frames.values()
        assert frames[0].get_pixel_data() == [TRANSPARENCY_KEY_COLOR] * 6

    @pytest.mark.draws_frames
    def test_erasing_a_pixel_saves_the_key_glyph(self, idle_editor, tmp_path):
        """Painting the key (magenta at alpha 0) over a painted pixel erases it."""
        idle_editor.scene.on_new_file_event('3x2')
        _paint_pixel(idle_editor, x=1, y=0, color=(*PAINT_RGB, 255))
        _paint_pixel(idle_editor, x=2, y=0, color=(*PAINT_RGB, 255))
        _paint_pixel(idle_editor, x=1, y=0, color=TRANSPARENCY_KEY_COLOR)

        rows = self._saved_rows(idle_editor.scene, tmp_path / 'erased.toml')

        assert rows[0][1] == '\u2588'
        assert rows[0][2] != '\u2588'

    @pytest.mark.draws_frames
    def test_painted_opaque_magenta_saves_as_a_visible_color(self, idle_editor, tmp_path):
        """Since version 2 opaque magenta is a color: its own glyph, written with alpha = 255."""
        idle_editor.scene.on_new_file_event('3x2')
        _paint_pixel(idle_editor, x=1, y=0, color=(*MAGENTA_RGB, 255))
        path = tmp_path / 'magenta.toml'

        rows = self._saved_rows(idle_editor.scene, path)

        glyph = rows[0][1]
        assert glyph != '\u2588'
        colors = tomllib.loads(path.read_text(encoding='utf-8'))['colors']
        assert colors[glyph] == {'red': 255, 'green': 0, 'blue': 255, 'alpha': 255}
        reloaded = AnimatedSprite(str(path))
        (frames,) = reloaded.frames.values()
        assert frames[0].get_pixel_data()[1][:3] == MAGENTA_RGB


def _cell_rgb_colors(editor, *, x, y):
    """Return every RGB color the canvas image shows inside a pixel's cell, its outline excluded.

    Returns:
        set[tuple[int, int, int]]: The colors.

    """
    canvas = editor.canvas
    # A change asks for a repaint; the frame's last step does it (as the running editor does)
    canvas.repaint_if_requested()
    left, top = x * canvas.pixel_width, y * canvas.pixel_height
    inset = canvas.border_thickness
    return {
        tuple(canvas.image.get_at((cell_x, cell_y)))[:3]
        for cell_x in range(left + inset, left + canvas.pixel_width - inset)
        for cell_y in range(top + inset, top + canvas.pixel_height - inset)
    }


def _cell_rgba_colors(editor, *, x, y):
    """Return every RGBA color the canvas image holds inside a pixel's cell, its outline excluded.

    Returns:
        set[tuple[int, int, int, int]]: The colors.

    """
    canvas = editor.canvas
    # A change asks for a repaint; the frame's last step does it (as the running editor does)
    canvas.repaint_if_requested()
    left, top = x * canvas.pixel_width, y * canvas.pixel_height
    inset = canvas.border_thickness
    return {
        tuple(canvas.image.get_at((cell_x, cell_y)))
        for cell_x in range(left + inset, left + canvas.pixel_width - inset)
        for cell_y in range(top + inset, top + canvas.pixel_height - inset)
    }


def assert_blended_over_the_checks(*, drawn, color):
    """Assert the drawn RGB colors are the color over each check at its alpha, within rounding.

    SDL's blend rounds each channel its own way, so a channel may be one level off the exact
    blend, color * alpha / 255 + check * (255 - alpha) / 255.
    """
    alpha = color[3]
    expected = {
        tuple(
            round((channel * alpha + check_channel * (255 - alpha)) / 255)
            for channel, check_channel in zip(color[:3], check, strict=True)
        )
        for check in CHECKERBOARD_COLORS
    }
    assert len(drawn) == len(expected)
    for drawn_color in drawn:
        assert any(
            all(abs(a - b) <= 1 for a, b in zip(drawn_color, blended, strict=True))
            for blended in expected
        ), (drawn_color, expected)


def _press_key(editor: UndoingEditor, key):
    """Press one key, with no modifier, in the editor (posted as input, in one frame)."""
    editor.key_down(key)


class TestErasing:
    """The eraser paints the transparency key; opaque magenta stays a color (format version 2)."""

    @pytest.mark.draws_frames
    def test_the_e_key_turns_the_eraser_on_and_off(self, idle_editor):
        """E toggles the eraser."""
        assert idle_editor.scene.canvas.erasing is False

        _press_key(idle_editor, pygame.K_e)
        assert idle_editor.scene.canvas.erasing is True

        _press_key(idle_editor, pygame.K_e)
        assert idle_editor.scene.canvas.erasing is False

    @pytest.mark.draws_frames
    def test_a_mouse_click_while_erasing_paints_the_key(self, idle_editor, tmp_path):
        """With the eraser on, a click leaves the key whatever the sliders' color, and saves it."""
        idle_editor.scene.on_new_file_event('3x2')
        idle_editor.scene.apply_color(red=200, green=10, blue=10, alpha=255)
        _paint_pixel(idle_editor, x=1, y=0, color=(*PAINT_RGB, 255))
        _press_key(idle_editor, pygame.K_e)
        # Preconditions: the paint and the E key had their effect
        assert idle_editor.scene.canvas.pixels[1] == (*PAINT_RGB, 255)
        assert idle_editor.scene.canvas.erasing is True

        _click_pixel(idle_editor, x=1, y=0)

        assert idle_editor.scene.canvas.pixels[1] == TRANSPARENCY_KEY_COLOR
        rows = TestTransparencySavesAsTheKey._saved_rows(
            idle_editor.scene, tmp_path / 'erased.toml'
        )
        assert rows[0][1] == '\u2588'

    @pytest.mark.draws_frames
    def test_undo_brings_an_erased_pixel_back(self, idle_editor):
        """An erase is one undo step, like any paint."""
        idle_editor.scene.on_new_file_event('3x2')
        _paint_pixel(idle_editor, x=1, y=0, color=(*PAINT_RGB, 255))
        _press_key(idle_editor, pygame.K_e)
        _click_pixel(idle_editor, x=1, y=0)

        idle_editor.scene.handle_undo()

        assert idle_editor.scene.canvas.pixels[1] == (*PAINT_RGB, 255)

    @pytest.mark.draws_frames
    def test_picking_a_color_turns_the_eraser_off(self, idle_editor):
        """Choosing a color (sliders, eyedropper) means painting with it: the eraser goes off."""
        _press_key(idle_editor, pygame.K_e)
        assert idle_editor.scene.canvas.erasing is True, 'precondition: E turned the eraser on'

        idle_editor.scene.apply_color(red=255, green=0, blue=255, alpha=255)

        assert idle_editor.scene.canvas.erasing is False
        assert idle_editor.scene.canvas.brush_color == (255, 0, 255, 255)

    @pytest.mark.draws_frames
    def test_opaque_magenta_from_the_sliders_paints_magenta(self, idle_editor):
        """With the eraser off, the sliders' opaque magenta is painted as itself."""
        idle_editor.scene.on_new_file_event('3x2')
        idle_editor.scene.apply_color(red=255, green=0, blue=255, alpha=255)

        _click_pixel(idle_editor, x=2, y=1)

        assert idle_editor.scene.canvas.pixels[5] == (255, 0, 255, 255)

    @pytest.mark.draws_frames
    def test_a_controller_paints_the_key_while_erasing(self, idle_editor):
        """Controller painting uses the eraser too (it painted opaque black before)."""
        from bitmappy.controllers.modes import ControllerMode

        idle_editor.scene.on_new_file_event('3x2')
        _paint_pixel(idle_editor, x=0, y=1, color=(*PAINT_RGB, 255))
        idle_editor.scene.mode_switcher.register_controller(0, ControllerMode.CANVAS)
        idle_editor.scene.mode_switcher.save_controller_position(0, (0, 1))
        _press_key(idle_editor, pygame.K_e)

        idle_editor.scene.controller_handler.canvas.canvas_paint_at_controller_position(
            0, force=True
        )

        assert idle_editor.scene.canvas.pixels[3] == TRANSPARENCY_KEY_COLOR

    def test_the_right_stick_click_toggles_the_eraser_in_canvas_mode(self, bitmap_editor):
        """A controller in canvas mode turns the eraser on and off with the right stick click."""
        from bitmappy.controllers.modes import ControllerMode
        from bitmappy.controllers.strategies import CanvasModeStrategy

        bitmap_editor.mode_switcher.register_controller(0, ControllerMode.CANVAS)
        strategy = CanvasModeStrategy(bitmap_editor.controller_handler)

        strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_RIGHTSTICK)
        assert bitmap_editor.canvas.erasing is True

        strategy.handle_button_down(0, pygame.CONTROLLER_BUTTON_RIGHTSTICK)
        assert bitmap_editor.canvas.erasing is False


class TestTransparentPixelsShowACheckerboard:
    """The canvas shows alpha-0 pixels as a checkerboard and opaque magenta as magenta."""

    def test_a_key_pixel_shows_the_checkerboard(self, bitmap_editor):
        """A transparent pixel's cell shows both checkerboard colors and no magenta."""
        bitmap_editor.on_new_file_event('3x2')
        bitmap_editor.canvas.force_redraw()

        assert _cell_rgb_colors(bitmap_editor, x=1, y=1) == CHECKERBOARD_COLORS

    @pytest.mark.draws_frames
    def test_an_opaque_magenta_pixel_shows_magenta(self, idle_editor):
        """Opaque magenta is a color: its cell is all magenta."""
        idle_editor.scene.on_new_file_event('3x2')
        _paint_pixel(idle_editor, x=1, y=1, color=(*MAGENTA_RGB, 255))
        idle_editor.scene.canvas.force_redraw()

        assert _cell_rgb_colors(idle_editor.scene, x=1, y=1) == {MAGENTA_RGB}

    @pytest.mark.draws_frames
    def test_any_alpha_zero_pixel_shows_the_checkerboard(self, idle_editor):
        """A color other than the key's at alpha 0 hides too (only alpha 0 hides)."""
        idle_editor.scene.on_new_file_event('3x2')
        _paint_pixel(idle_editor, x=0, y=0, color=(10, 200, 10, 0))
        assert idle_editor.scene.canvas.pixels[0] == (10, 200, 10, 0), 'precondition: painted'
        idle_editor.scene.canvas.force_redraw()

        assert _cell_rgb_colors(idle_editor.scene, x=0, y=0) == CHECKERBOARD_COLORS

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('alpha', [0, 1, 128, 254, 255])
    def test_a_pixel_draws_its_color_over_the_checkerboard_at_its_alpha(self, idle_editor, alpha):
        """Every cell pixel is the color blended over its check, opaque: nothing behind shows."""
        color = (10, 200, 10, alpha)
        idle_editor.scene.on_new_file_event('3x2')
        _paint_pixel(idle_editor, x=1, y=1, color=color)
        # Precondition: the click painted pixel (1, 1), the fifth of a 3-wide canvas
        assert idle_editor.scene.canvas.pixels[4] == color
        idle_editor.scene.canvas.force_redraw()

        drawn = _cell_rgba_colors(idle_editor.scene, x=1, y=1)
        assert {rgba[3] for rgba in drawn} == {255}
        assert_blended_over_the_checks(drawn={rgba[:3] for rgba in drawn}, color=color)


class TestCanvasRedrawInTheRealEditor:
    """Undo, redo and a new canvas change what the real canvas image shows."""

    @pytest.mark.draws_frames
    def test_undo_and_redo_redraw_the_painted_pixel(self, idle_editor):
        """Undo draws the pixel's old colour again and redo draws the paint again."""
        _paint_pixel(idle_editor, x=3, y=4, color=(*PAINT_RGB, 255))
        idle_editor.scene.canvas.force_redraw()
        assert _drawn_rgb_at(idle_editor.scene, x=3, y=4) == PAINT_RGB

        idle_editor.scene.handle_undo()
        assert _cell_rgb_colors(idle_editor.scene, x=3, y=4) == CHECKERBOARD_COLORS

        idle_editor.scene.handle_redo()
        assert _drawn_rgb_at(idle_editor.scene, x=3, y=4) == PAINT_RGB

    @pytest.mark.draws_frames
    def test_new_file_draws_a_blank_canvas(self, idle_editor):
        """A new 3x2 file draws every pixel of the new canvas transparent, the old paint gone."""
        _paint_pixel(idle_editor, x=0, y=0, color=(*PAINT_RGB, 255))
        assert _drawn_rgb_at(idle_editor.scene, x=0, y=0) == PAINT_RGB

        idle_editor.scene.on_new_file_event('3x2')
        idle_editor.discard_changes_if_asked()

        canvas = idle_editor.scene.canvas
        assert (canvas.pixels_across, canvas.pixels_tall) == (3, 2)
        assert canvas.image.get_size() == (3 * canvas.pixel_width, 2 * canvas.pixel_height)
        assert all(
            _cell_rgb_colors(idle_editor.scene, x=x, y=y) == CHECKERBOARD_COLORS
            for x in range(3)
            for y in range(2)
        )

    @pytest.mark.draws_frames
    def test_a_drag_released_outside_the_canvas_is_finished(self, idle_editor):
        """A stroke begun on the canvas and released off it is finished.

        The press on the canvas gives it pointer capture, so the canvas gets the release
        wherever it is let go (the route of BUGS.md #120 is not reached here: the next test
        reaches it).
        """
        scene = idle_editor.scene
        canvas = scene.canvas
        idle_editor.choose_color(PAINT_RGB)

        def pixel_position(x):
            return (canvas.rect.x + x * canvas.pixel_width + 1, canvas.rect.y + 1)

        idle_editor.mouse_down(pixel_position(0))
        for pixel_x in (1, 2):
            idle_editor.move_mouse(pixel_position(pixel_x), buttons=(1, 0, 0))
        assert canvas._drag_active is True
        outside_the_canvas = (canvas.rect.right + 5, canvas.rect.y + 1)
        assert not canvas.rect.collidepoint(outside_the_canvas)
        # The hand drags off the canvas, then lets go there
        idle_editor.move_mouse(outside_the_canvas, buttons=(1, 0, 0))

        idle_editor.mouse_up(outside_the_canvas)

        assert canvas._drag_active is False
        frame = canvas.animated_sprite.animation_data[canvas.current_animation][
            canvas.current_frame
        ]
        frame_pixels = frame.get_pixel_data()
        assert [tuple(color)[:3] for color in frame_pixels[:3]] == [PAINT_RGB] * 3
        # The whole stroke undoes in one step
        idle_editor.press_with_control(pygame.K_z)
        assert all(_cell_rgb_colors(scene, x=x, y=0) == CHECKERBOARD_COLORS for x in range(3))

    @pytest.mark.draws_frames
    def test_a_stroke_begun_off_the_canvas_and_released_outside_it_is_finished(self, idle_editor):
        """A drag pressed off the canvas, across it and released off it still ends (BUGS.md #120).

        No press on the canvas gave it pointer capture, so only the editor's release route hands
        it the release: without it the stroke is never written to the frame or submitted to undo
        and the canvas stays in its drag.
        """
        scene = idle_editor.scene
        canvas = scene.canvas
        idle_editor.choose_color(PAINT_RGB)
        start_off_the_canvas = idle_editor.empty_place()
        assert not canvas.rect.collidepoint(start_off_the_canvas)
        assert canvas not in scene.sprites_at_position(pos=start_off_the_canvas)

        def pixel_position(x):
            return (canvas.rect.x + x * canvas.pixel_width + 1, canvas.rect.y + 1)

        idle_editor.mouse_down(start_off_the_canvas)
        for pixel_x in (0, 1, 2):
            idle_editor.move_mouse(pixel_position(pixel_x), buttons=(1, 0, 0))
        assert canvas._drag_active is True
        outside_the_canvas = (canvas.rect.right + 5, canvas.rect.y + 1)
        assert not canvas.rect.collidepoint(outside_the_canvas)
        idle_editor.move_mouse(outside_the_canvas, buttons=(1, 0, 0))

        idle_editor.mouse_up(outside_the_canvas)

        assert canvas._drag_active is False
        frame = canvas.animated_sprite.animation_data[canvas.current_animation][
            canvas.current_frame
        ]
        frame_pixels = frame.get_pixel_data()
        assert [tuple(color)[:3] for color in frame_pixels[:3]] == [PAINT_RGB] * 3
        # The whole stroke undoes in one step
        idle_editor.press_with_control(pygame.K_z)
        assert all(_cell_rgb_colors(scene, x=x, y=0) == CHECKERBOARD_COLORS for x in range(3))

    @pytest.mark.draws_frames
    def test_a_release_over_the_canvas_reaches_it_once(self, idle_editor, mocker):
        """A release over the canvas goes to it as a sprite under the mouse, and only then.

        The outside-the-canvas route (BUGS.md #120) must not hand it the same release twice.
        """
        canvas = idle_editor.scene.canvas
        on_canvas = (canvas.rect.x + 1, canvas.rect.y + 1)
        idle_editor.mouse_down(on_canvas)
        canvas_release = mocker.spy(canvas, 'on_left_mouse_button_up_event')

        idle_editor.mouse_up(on_canvas)

        assert canvas_release.call_count == 1

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'Invalid dimensions format')
    @pytest.mark.parametrize('dimensions', ['0x16', '16x0', '-4x4'])
    def test_non_positive_dimensions_keep_the_canvas(self, idle_editor, caplog, dimensions):
        """A zero or negative size is refused as invalid; the painted canvas stays as it was.

        A zero width or height used to raise ZeroDivisionError sizing the pixels, and a
        negative one a pygame error making the surface, crashing the editor.
        """
        _paint_pixel(idle_editor, x=0, y=0, color=(*PAINT_RGB, 255))

        idle_editor.scene.on_new_file_event(dimensions)

        canvas = idle_editor.scene.canvas
        assert (canvas.pixels_across, canvas.pixels_tall) == (32, 32)
        assert _drawn_rgb_at(idle_editor.scene, x=0, y=0) == PAINT_RGB
        assert f"Invalid dimensions format '{dimensions}'" in caplog.text

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'too large to fit the canvas area')
    @pytest.mark.parametrize('dimensions', ['351x16', '16x10000'])
    def test_dimensions_too_large_for_a_pixel_keep_the_canvas(
        self, idle_editor, caplog, dimensions
    ):
        """A size whose pixels would be 0 screen pixels wide is refused (BUGS.md #176).

        It used to build a zero-size canvas that could not be seen or drawn on.
        """
        _paint_pixel(idle_editor, x=0, y=0, color=(*PAINT_RGB, 255))

        idle_editor.scene.on_new_file_event(dimensions)

        canvas = idle_editor.scene.canvas
        assert (canvas.pixels_across, canvas.pixels_tall) == (32, 32)
        assert _drawn_rgb_at(idle_editor.scene, x=0, y=0) == PAINT_RGB
        assert f"Invalid dimensions '{dimensions}': too large" in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Invalid dimensions format 'banana': expected WxH (e.g., '32x32')",
    )
    def test_invalid_format_logs_one_warning_without_a_traceback(self, bitmap_editor, caplog):
        """A bad format is the user's typo: one warning, no traceback (BUGS.md #176 had two)."""
        bitmap_editor.on_new_file_event('banana')

        (record,) = [record for record in caplog.records if record.levelno >= logging.WARNING]
        assert record.levelname == 'WARNING'
        assert record.exc_info is None
        assert "expected WxH (e.g., '32x32')" in record.getMessage()

    def test_a_failure_building_the_canvas_is_not_reported_as_bad_dimensions(
        self,
        bitmap_editor,
        mocker,
        caplog,
    ):
        """Only parsing the dimensions is guarded: a ValueError building the canvas propagates.

        It used to be logged as an invalid dimensions format, hiding the real error.
        """
        caplog.set_level('WARNING', logger='game.tools.bitmappy')
        mocker.patch.object(
            bitmap_editor,
            '_create_fresh_animated_sprite',
            side_effect=ValueError('canvas build failed'),
        )

        with pytest.raises(ValueError, match='canvas build failed'):
            bitmap_editor.on_new_file_event('16x16')

        assert 'Invalid dimensions format' not in caplog.text


# ===========================================================================
# Loading another sprite or starting a new canvas starts a new undo history (BUGS.md #150)
# ===========================================================================

DARK_RGB = (0, 0, 0)
GREEN_RGB = (0, 200, 0)


def _write_two_animation_sprite(path, *, dark_color):
    """Write a 2x2 sprite with animations 'idle' and 'strip_2', a dark pixel at the top left.

    Args:
        path: Where to write it.
        dark_color: The (red, green, blue) colour of each frame's top-left pixel.

    Returns:
        The path, as a string.

    """
    red, green, blue = dark_color
    animation_tables = ''.join(
        f'[[animation]]\nnamespace = "{animation_name}"\n\n'
        f'[[animation.frame]]\nnamespace = "{animation_name}"\nframe_index = 0\n'
        'pixels = """\n#.\n..\n"""\n\n'
        for animation_name in ('idle', 'strip_2')
    )
    path.write_text(
        '[sprite]\nname = "two_by_two"\n\n'
        f'{animation_tables}'
        f'[colors."#"]\nred = {red}\ngreen = {green}\nblue = {blue}\n\n'
        '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n',
        encoding='utf-8',
    )
    return str(path)


def _frame_pixel_data(editor):
    """Return every frame's pixel data, by animation name and frame index.

    Returns:
        dict[str, list[list[tuple[int, ...]]]]: The pixel data.

    """
    return {
        animation_name: [frame.get_pixel_data() for frame in frames]
        for animation_name, frames in editor.canvas.animated_sprite.animations.items()
    }


class TestUndoHistoryStartsOverInTheRealEditor:
    """A loaded sprite or a new canvas never receives the previous sprite's undo or redo."""

    @pytest.mark.draws_frames
    def test_undo_after_loading_another_sprite_leaves_it_unchanged(self, idle_editor, tmp_path):
        """Paint on A, load B with the same animation names, Ctrl+Z: B keeps its pixels.

        The stroke covers the dark pixel, so undoing it onto B would write A's dark colour over
        B's green one.
        """
        first_sprite = _write_two_animation_sprite(tmp_path / 'first.toml', dark_color=DARK_RGB)
        second_sprite = _write_two_animation_sprite(
            tmp_path / 'second.toml',
            dark_color=GREEN_RGB,
        )
        load_sprite_into_open_canvas(idle_editor.scene.canvas, first_sprite)
        _paint_pixel(idle_editor, x=0, y=0, color=(*PAINT_RGB, 255))
        assert idle_editor.undo_steps() > 0, 'precondition: the paint is undoable'

        load_sprite_into_open_canvas(idle_editor.scene.canvas, second_sprite)
        loaded_pixels = _frame_pixel_data(idle_editor.scene)
        idle_editor.scene.handle_undo()

        assert _frame_pixel_data(idle_editor.scene) == loaded_pixels
        assert not idle_editor.scene.undo_redo_manager.frame_undo_stacks
        assert not idle_editor.scene.undo_redo_manager.can_undo()

    @pytest.mark.draws_frames
    def test_redo_after_loading_another_sprite_leaves_it_unchanged(self, idle_editor, tmp_path):
        """Paint on A and undo it, load B, Ctrl+Shift+Z: A's stroke is not redone onto B."""
        first_sprite = _write_two_animation_sprite(tmp_path / 'first.toml', dark_color=DARK_RGB)
        second_sprite = _write_two_animation_sprite(
            tmp_path / 'second.toml',
            dark_color=GREEN_RGB,
        )
        load_sprite_into_open_canvas(idle_editor.scene.canvas, first_sprite)
        _paint_pixel(idle_editor, x=1, y=1, color=(*PAINT_RGB, 255))
        idle_editor.scene.handle_undo()
        assert any(idle_editor.scene.undo_redo_manager.frame_redo_stacks.values()), (
            'precondition: the paint is redoable'
        )

        load_sprite_into_open_canvas(idle_editor.scene.canvas, second_sprite)
        loaded_pixels = _frame_pixel_data(idle_editor.scene)
        idle_editor.scene.handle_redo()

        assert _frame_pixel_data(idle_editor.scene) == loaded_pixels
        assert not idle_editor.scene.undo_redo_manager.frame_redo_stacks
        assert not idle_editor.scene.undo_redo_manager.can_redo()

    def test_undoing_a_film_strip_change_of_the_old_sprite_is_not_applied(
        self,
        bitmap_editor,
        tmp_path,
    ):
        """An animation added to A is not deleted from B by Ctrl+Z after B is loaded.

        A has 'idle' and 'strip_2', so the added strip is 'strip_3'; B's own 'strip_3' would
        be the one the old 'animation added' step deleted. Adding also recorded selecting the
        new strip (and each load records selecting its first frame), so Ctrl+Z is pressed
        until every step A recorded would have been undone.
        """
        first_sprite = _write_two_animation_sprite(tmp_path / 'first.toml', dark_color=DARK_RGB)
        load_sprite_into_open_canvas(bitmap_editor.canvas, first_sprite)
        bitmap_editor.film_strip_coordinator.add_new_animation()
        assert 'strip_3' in bitmap_editor.canvas.animated_sprite.animations
        second_sprite = tmp_path / 'second.toml'
        second_sprite.write_text(
            Path(first_sprite).read_text(encoding='utf-8').replace('strip_2', 'strip_3'),
            encoding='utf-8',
        )

        steps_recorded_for_the_first_sprite = len(bitmap_editor.undo_redo_manager.undo_stack)

        load_sprite_into_open_canvas(bitmap_editor.canvas, str(second_sprite))
        for _ in range(steps_recorded_for_the_first_sprite):
            bitmap_editor.handle_undo()

        assert list(bitmap_editor.canvas.animated_sprite.animations) == ['idle', 'strip_3']

    def test_undoing_the_first_selection_after_a_load_returns_to_the_loaded_frame(
        self,
        bitmap_editor,
        tmp_path,
    ):
        """The new history still knows the frame the load showed, so a selection undoes to it."""
        load_sprite_into_open_canvas(
            bitmap_editor.canvas,
            _write_two_animation_sprite(tmp_path / 'loaded.toml', dark_color=GREEN_RGB),
        )

        bitmap_editor.canvas.show_frame('strip_2', 0)
        bitmap_editor.handle_undo()

        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'idle',
            0,
        )
        assert not bitmap_editor.undo_redo_manager.can_undo()

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy', 'File not found')
    def test_a_load_that_fails_keeps_the_history(self, idle_editor, tmp_path):
        """A file that cannot be loaded leaves the sprite, so its undo history stays too."""
        _paint_pixel(idle_editor, x=1, y=1, color=(*PAINT_RGB, 255))
        assert idle_editor.undo_steps() > 0, 'precondition: the paint is undoable'

        load_sprite_into_open_canvas(idle_editor.scene.canvas, str(tmp_path / 'missing.toml'))
        idle_editor.scene.handle_undo()

        idle_editor.scene.canvas.force_redraw()
        assert _cell_rgb_colors(idle_editor.scene, x=1, y=1) == CHECKERBOARD_COLORS

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    def test_a_load_that_fails_after_replacing_the_sprite_still_clears_the_history(
        self,
        idle_editor,
        tmp_path,
        mocker,
    ):
        """Once the sprite is replaced, the old history goes even if a later load step fails."""
        _paint_pixel(idle_editor, x=1, y=1, color=(*PAINT_RGB, 255))
        assert idle_editor.undo_steps() > 0, 'precondition: the paint is undoable'
        mocker.patch.object(
            idle_editor.scene.canvas,
            '_finalize_sprite_loading',
            side_effect=ValueError('finalizing failed'),
        )

        second_sprite = tmp_path / 'second.toml'
        load_sprite_into_open_canvas(
            idle_editor.scene.canvas,
            _write_two_animation_sprite(second_sprite, dark_color=GREEN_RGB),
        )

        # The text box wraps long lines: compare the words
        assert ' '.join(idle_editor.scene.debug_text.text.split()) == (
            f'Error loading sprite: finalizing failed ({second_sprite})'
        )
        assert not idle_editor.scene.undo_redo_manager.frame_undo_stacks
        assert not idle_editor.scene.undo_redo_manager.can_undo()

    @pytest.mark.draws_frames
    def test_a_stroke_unfinished_at_the_load_is_not_recorded_for_the_loaded_sprite(
        self,
        idle_editor,
        tmp_path,
    ):
        """A press on A whose release comes after B is loaded records nothing for B."""
        second_sprite = _write_two_animation_sprite(
            tmp_path / 'second.toml',
            dark_color=GREEN_RGB,
        )
        scene = idle_editor.scene
        canvas = scene.canvas
        idle_editor.choose_color(PAINT_RGB)
        idle_editor.mouse_down((canvas.rect.x + 1, canvas.rect.y + 1))

        load_sprite_into_open_canvas(scene.canvas, str(second_sprite))
        idle_editor.mouse_up((0, 0))

        assert not scene.undo_redo_manager.frame_undo_stacks
        assert not scene.undo_redo_manager.can_undo()

    @pytest.mark.draws_frames
    def test_undo_after_a_new_canvas_leaves_it_blank(self, idle_editor):
        """Paint, start a new canvas of the same size, Ctrl+Z: the new canvas stays blank."""
        _paint_pixel(idle_editor, x=1, y=1, color=(*PAINT_RGB, 255))
        assert idle_editor.undo_steps() > 0, 'precondition: the paint is undoable'

        idle_editor.scene.on_new_file_event('32x32')
        idle_editor.discard_changes_if_asked()
        new_canvas_pixels = _frame_pixel_data(idle_editor.scene)
        idle_editor.scene.handle_undo()

        assert _frame_pixel_data(idle_editor.scene) == new_canvas_pixels
        assert not idle_editor.scene.undo_redo_manager.frame_undo_stacks
        assert not idle_editor.scene.undo_redo_manager.can_undo()


@pytest.mark.parametrize(
    'delegate_class',
    [
        AIManager,
        ControllerEventHandler,
        FileIOManager,
        FilmStripCoordinator,
        FrameOperationManager,
        SliderManager,
    ],
)
def test_making_an_editor_delegate_adds_no_handler_to_its_shared_logger(delegate_class):
    """Each editor makes its delegates anew: a handler added per delegate is never removed.

    The logger is the process's, by name, so a handler added in ``__init__`` piled up: 3,545
    NullHandlers over Bitmappy's tests (2026-11-23).
    """
    first = delegate_class(SimpleNamespace())
    handlers_after_the_first = list(first.log.handlers)

    for _ in range(3):
        delegate_class(SimpleNamespace())

    assert first.log.handlers == handlers_after_the_first


# The held-M sprite: a 4x1 frame of the key, a half-transparent green, an opaque magenta and an
# opaque red, so each kind of pixel shows in its own canvas cell
HELD_M_PIXELS = (
    TRANSPARENCY_KEY_COLOR,
    (10, 200, 10, 128),
    (255, 0, 255, 255),
    (200, 30, 40, 255),
)
KEY_CELL, TRANSLUCENT_CELL, OPAQUE_MAGENTA_CELL, OPAQUE_RED_CELL = range(4)
# A change made from an event repaints the canvas once in its frame: the handler only asks for a
# repaint, and the canvas's update() repaints what is marked, before it is drawn
REPAINTS_PER_CANVAS_CHANGE = 1


class _HeldMEditor(RunningEditor):
    """The real editor with the held-M sprite open."""

    def __init__(self, manager, sprite_file: Path) -> None:
        super().__init__(manager)
        self.scene.load_opened_file(sprite_file)
        # Idle frames first: the canvas starts with nothing marked to redraw, so a change shows
        # on the screen only if it marks the canvas itself
        self.settle()
        self.canvas = self.scene.canvas

    def cell_rgb(self, cell: int) -> tuple[int, int, int]:
        """The color on the screen inside a canvas cell's top-left check (clear of the grid)."""
        canvas = self.canvas
        return self.canvas_screen_rgb(
            x=int(cell * canvas.pixel_width + canvas.pixel_width // 4),
            y=int(canvas.pixel_height // 4),
        )

    def color_well_interior_rgb(self) -> tuple[int, int, int]:
        """The color shown on the screen at the top-left of the color well's interior."""
        well = self.scene.color_well.rect
        red, green, blue, _ = required(pygame.display.get_surface(), what='the display').get_at((
            well.x + 1,
            well.y + 1,
        ))
        return (red, green, blue)


def _blended(color: tuple[int, int, int, int], background: tuple[int, int, int]):
    """Return a color drawn over an opaque background by the canvas's rule."""
    from glitchygames.ui.checkerboard import color_over

    return color_over(color=color, background=background)


@pytest.fixture
def held_m_editor(tmp_path):
    """The real editor, the held-M sprite opened through File > Load.

    Yields:
        The running editor.

    """
    from glitchygames.sprites.sprite_text import sprite_text_from_frames

    frame = pygame.Surface((len(HELD_M_PIXELS), 1), pygame.SRCALPHA)
    for column, pixel in enumerate(HELD_M_PIXELS):
        frame.set_at((column, 0), pixel)
    sprite_file = tmp_path / 'held_m.toml'
    sprite_file.write_text(
        sprite_text_from_frames(frames=[frame], frame_intervals=[0.5], name='held_m'),
        encoding='utf-8',
    )
    with running_editor_manager() as manager:
        yield _HeldMEditor(manager, sprite_file)


@pytest.mark.draws_frames
class TestHoldingMShowsTransparencyAsMagenta:
    """While M is held, transparency shows as magenta instead of the checkerboard (display only)."""

    def test_holding_m_shows_transparent_and_translucent_pixels_over_magenta(self, held_m_editor):
        """Held: the key's cell is magenta and the translucent one blends over magenta."""
        editor = held_m_editor
        assert editor.cell_rgb(KEY_CELL) == CHECKERBOARD_LIGHT

        editor.key_down(pygame.K_m)

        assert editor.cell_rgb(KEY_CELL) == TRANSPARENCY_MAGENTA
        assert editor.cell_rgb(TRANSLUCENT_CELL) == _blended(
            HELD_M_PIXELS[TRANSLUCENT_CELL], TRANSPARENCY_MAGENTA
        )
        assert editor.cell_rgb(OPAQUE_MAGENTA_CELL) == TRANSPARENCY_MAGENTA
        assert editor.cell_rgb(OPAQUE_RED_CELL) == HELD_M_PIXELS[OPAQUE_RED_CELL][:3]

    def test_releasing_m_brings_the_checkerboard_back(self, held_m_editor):
        """Released: the key's cell shows its check and the translucent one blends over it."""
        editor = held_m_editor
        editor.key_down(pygame.K_m)
        editor.settle()
        assert editor.cell_rgb(KEY_CELL) == TRANSPARENCY_MAGENTA

        editor.key_up(pygame.K_m)

        assert editor.cell_rgb(KEY_CELL) == CHECKERBOARD_LIGHT
        assert editor.cell_rgb(TRANSLUCENT_CELL) == _blended(
            HELD_M_PIXELS[TRANSLUCENT_CELL], CHECKERBOARD_LIGHT
        )

    def test_losing_the_window_focus_while_m_is_held_brings_the_checkerboard_back(
        self, held_m_editor
    ):
        """A key-up the window never gets (focus lost while held) still ends the magenta."""
        editor = held_m_editor
        editor.key_down(pygame.K_m)
        editor.settle()
        assert editor.cell_rgb(KEY_CELL) == TRANSPARENCY_MAGENTA

        editor.run_frame(pygame.event.Event(pygame.WINDOWFOCUSLOST, window=None))

        assert editor.cell_rgb(KEY_CELL) == CHECKERBOARD_LIGHT

    def test_the_color_well_shows_magenta_under_a_transparent_color_while_m_is_held(
        self, held_m_editor
    ):
        """With the eraser on, the color well's interior is magenta while M is held."""
        editor = held_m_editor
        editor.press_key(pygame.K_e)
        assert editor.color_well_interior_rgb() == CHECKERBOARD_LIGHT

        editor.key_down(pygame.K_m)

        assert editor.color_well_interior_rgb() == TRANSPARENCY_MAGENTA

    def test_the_film_strip_thumbnails_are_drawn_over_magenta_while_m_is_held(
        self, held_m_editor, mocker
    ):
        """In M's frame every film strip is told to redraw and draws its thumbnails over magenta."""
        from bitmappy import film_strip_rendering
        from bitmappy.film_strip import FilmStripWidget

        backdrops: list[tuple[int, int, int]] = []
        real_checkerboard_surface = film_strip_rendering.checkerboard_surface

        def recording_checkerboard_surface(**arguments):
            backdrop = real_checkerboard_surface(**arguments)
            red, green, blue, _ = backdrop.get_at((0, 0))
            backdrops.append((red, green, blue))
            return backdrop

        mocker.patch.object(
            film_strip_rendering, 'checkerboard_surface', recording_checkerboard_surface
        )

        marked = mocker.spy(FilmStripWidget, 'mark_dirty')
        scene = held_m_editor.scene
        widgets = {
            id(sprite.film_strip_widget)
            for sprite in scene.film_strip_sprites.values()
            if sprite.film_strip_widget
        }

        held_m_editor.key_down(pygame.K_m)

        assert widgets
        assert widgets <= {id(call.args[0]) for call in marked.call_args_list}
        assert backdrops
        assert set(backdrops) == {TRANSPARENCY_MAGENTA}

    def test_each_change_redraws_the_canvas_alike_and_a_repeated_key_not_at_all(
        self, held_m_editor, mocker
    ):
        """M down and M up each repaint the canvas once in their frame; a key repeat adds nothing.

        M's handler only asks for the repaint (it marks the canvas); the canvas's own update()
        repaints it once before it is drawn.
        """
        editor = held_m_editor
        # The frame after a load redraws the canvas once of its own: settle it first
        editor.run_frame()
        redraws = mocker.spy(type(editor.canvas.canvas_renderer), 'force_redraw')

        editor.key_down(pygame.K_m)
        after_down = redraws.call_count
        editor.key_down(pygame.K_m)
        after_repeat = redraws.call_count
        editor.key_up(pygame.K_m)

        assert after_down == REPAINTS_PER_CANVAS_CHANGE
        assert after_repeat == after_down
        assert redraws.call_count == 2 * REPAINTS_PER_CANVAS_CHANGE

    def test_m_and_o_in_one_frame_repaint_the_canvas_once(self, held_m_editor, mocker):
        """Two changes asked for in one frame are one repaint, and both reach the screen."""
        editor = held_m_editor
        editor.run_frame()
        key_cell_before = editor.cell_rgb(KEY_CELL)
        redraws = mocker.spy(type(editor.canvas.canvas_renderer), 'force_redraw')

        editor.run_frame(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m, mod=0, unicode='m', scancode=0),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_o, mod=0, unicode='o', scancode=0),
        )

        assert redraws.call_count == 1
        assert key_cell_before != TRANSPARENCY_MAGENTA
        assert editor.cell_rgb(KEY_CELL) == TRANSPARENCY_MAGENTA

    def test_holding_m_changes_no_pixel(self, held_m_editor):
        """The canvas's pixels and the frame's are the same while M is held and after."""
        editor = held_m_editor
        canvas_pixels = list(editor.canvas.pixels)
        frame = editor.canvas.animated_sprite.frames[editor.canvas.current_animation][0]
        frame_pixels = list(frame.read_only_pixels)

        editor.key_down(pygame.K_m)
        held = (list(editor.canvas.pixels), list(frame.read_only_pixels))
        editor.key_up(pygame.K_m)

        assert held == (canvas_pixels, frame_pixels)
        assert (list(editor.canvas.pixels), list(frame.read_only_pixels)) == held


# Brush alphas the split color well is checked at: barely visible, the owner's nearly invisible
# white (121), nearly opaque and opaque
SPLIT_WELL_ALPHAS = (1, 121, 254, 255)
# The owner's brush: white at alpha 121 was nearly invisible over the light checks
OWNERS_WHITE = (255, 255, 255)


def _well_halves(scene) -> tuple[pygame.Rect, pygame.Rect]:
    """The color well's left and right interior halves, in screen coordinates.

    Returns:
        tuple[pygame.Rect, pygame.Rect]: The left half and the right half.

    """
    well = scene.color_well.rect
    interior = pygame.Rect(well.x + 1, well.y + 1, well.width - 2, well.height - 2)
    left = pygame.Rect(interior.x, interior.y, interior.width // 2, interior.height)
    right = pygame.Rect(left.right, interior.y, interior.width - left.width, interior.height)
    return left, right


def _screen_rgb(position: tuple[int, int]) -> tuple[int, int, int]:
    """The color on the screen at a point.

    Returns:
        tuple[int, int, int]: The color.

    """
    red, green, blue, _ = required(pygame.display.get_surface(), what='the display').get_at(
        position
    )
    return (red, green, blue)


def _right_half_checks(scene) -> tuple[tuple[int, int], tuple[int, int]]:
    """A point on the right half's first (light) check and one on the check below it (dark).

    Returns:
        tuple[tuple[int, int], tuple[int, int]]: The light point and the dark point.

    """
    _, right = _well_halves(scene)
    check = max(1, right.height // 2)
    return (right.x + 1, right.y + 1), (right.x + 1, right.y + check + 1)


# A paint color no cell of the held-M sprite has
PAINT_GREEN = (20, 220, 60)


@pytest.mark.draws_frames
class TestEveryCanvasChangeRepaintsOnce:
    """Every change to the canvas asks for a repaint; the canvas repaints once in that frame.

    A change made before the canvas updates (an event: a click, undo, redo, a load) is repainted
    by the canvas's own update(); one asked for after it (the editor's late steps: controller
    moves and AI responses) by the editor's last step of the frame. Either way the
    change reaches the screen in its own frame, with one repaint. Read on the screen.
    """

    def _paint_key_cell(self, editor) -> None:
        """Click the key cell with an opaque green brush: one frame, a press and a release."""
        canvas = editor.canvas
        editor.scene.apply_color(
            red=PAINT_GREEN[0], green=PAINT_GREEN[1], blue=PAINT_GREEN[2], alpha=255
        )
        editor.settle()
        position = (
            int(canvas.rect.x + KEY_CELL * canvas.pixel_width + canvas.pixel_width // 4),
            int(canvas.rect.y + canvas.pixel_height // 4),
        )
        editor.run_frame(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1),
            pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1),
        )

    def test_a_click_paints_the_screen_with_one_repaint(self, held_m_editor, mocker):
        """A click's pixel is on the screen in its frame, repainted once."""
        editor = held_m_editor
        redraws = mocker.spy(type(editor.canvas), 'force_redraw')

        self._paint_key_cell(editor)

        assert editor.cell_rgb(KEY_CELL) == PAINT_GREEN
        assert redraws.call_count == REPAINTS_PER_CANVAS_CHANGE

    def test_undo_and_redo_each_repaint_once(self, held_m_editor, mocker):
        """Undo takes the pixel back and redo restores it, each in one frame with one repaint."""
        editor = held_m_editor
        before = editor.cell_rgb(KEY_CELL)
        self._paint_key_cell(editor)
        editor.settle()
        redraws = mocker.spy(type(editor.canvas), 'force_redraw')

        editor.scene.handle_undo()
        editor.run_frame()
        undone, after_undo = editor.cell_rgb(KEY_CELL), redraws.call_count
        editor.scene.handle_redo()
        editor.run_frame()

        assert undone == before
        assert after_undo == REPAINTS_PER_CANVAS_CHANGE
        assert editor.cell_rgb(KEY_CELL) == PAINT_GREEN
        assert redraws.call_count == 2 * REPAINTS_PER_CANVAS_CHANGE

    def test_a_change_asked_for_after_the_canvas_updates_reaches_the_screen(
        self, held_m_editor, mocker
    ):
        """A late step (here the AI responses' check) changes a pixel: it shows in that frame."""
        editor = held_m_editor
        canvas = editor.canvas
        editor.settle()

        def paint_late() -> None:
            canvas.canvas_interface.set_pixel_at(KEY_CELL, 0, (*PAINT_GREEN, 255))
            canvas.request_redraw()

        mocker.patch.object(editor.scene._ai_integration, 'check_responses', side_effect=paint_late)

        editor.run_frame()

        assert editor.cell_rgb(KEY_CELL) == PAINT_GREEN

    def test_opening_a_sprite_repaints_once(self, held_m_editor, mocker, tmp_path):
        """File > Load of a sprite repaints the canvas once in its frame."""
        from glitchygames.sprites.sprite_text import sprite_text_from_frames

        editor = held_m_editor
        frame = pygame.Surface((2, 1), pygame.SRCALPHA)
        frame.fill((*PAINT_GREEN, 255))
        sprite_file = tmp_path / 'green.toml'
        sprite_file.write_text(
            sprite_text_from_frames(frames=[frame], frame_intervals=[0.5], name='green'),
            encoding='utf-8',
        )
        redraws = mocker.spy(type(editor.canvas), 'force_redraw')

        editor.scene.load_opened_file(sprite_file)
        editor.run_frame()

        assert editor.cell_rgb(0) == PAINT_GREEN
        assert redraws.call_count == REPAINTS_PER_CANVAS_CHANGE


class _NotchedEditor(UndoingEditor):
    """The running editor, whose player turns the wheel after every step of what they do.

    ``button`` None turns nothing but runs the same frames, so a run with the wheel and one
    without it can be compared, step by step.
    """

    def __init__(self, manager, *, button: int | None, reports_unhandled: bool = True) -> None:
        """Let the editor settle, and watch nothing yet.

        ``reports_unhandled`` is --no-unhandled-events: the harness sets it, a player does not.
        """
        super().__init__(manager)
        self.scene.options['no_unhandled_events'] = reports_unhandled
        self.button = button
        self.seen: list[dict[str, object]] = []
        self.settle()

    def step(self, *frame_events: pygame.event.Event) -> None:
        """Do one step of an activity, then a notch over each place, and note what is seen."""
        self.run_frame(*frame_events)
        self.seen.append(self.observe())
        for position in self.notch_places():
            # pygame posts a notch's press, release and turn together; a frame between the press and
            # the release shows what the press alone does
            halves: list[list[pygame.event.Event]] = [[], []]
            if self.button is not None:
                turn, press, release = _wheel_turn_events(position=position, button=self.button)
                halves = [[press], [release, turn]]
            for half in halves:
                self.run_frame(*half)
                self.seen.append(self.observe())

    def notch_places(self) -> list[tuple[int, int]]:
        """The canvas, the prompt box, a slider, a film strip, and a place with nothing."""
        scene = self.scene
        return [
            self.canvas_point(x=1, y=1),
            scene.debug_text.rect.center,
            scene.green_slider.rect.center,
            self.frame_position(animation='strip_1', frame=0),
            (scene.screen_width - 2, scene.screen_height - 2),
        ]

    def observe(self) -> dict[str, object]:
        """Everything a notch must leave alone, and the whole screen."""
        active_scene = self.manager.active_scene
        screen = required(pygame.display.get_surface(), what='the display surface')
        sliders = [self.scene.red_slider, self.scene.green_slider, self.scene.blue_slider]
        return {
            'scene': type(active_scene).__name__,
            'drawing': self.state(),
            'undo steps': self.undo_steps(),
            'focused': [
                type(sprite).__name__
                for sprite in active_scene.all_sprites
                if getattr(sprite, 'is_active', False)
            ],
            'key repeat': pygame.key.get_repeat(),
            'prompt': self.scene.debug_text.text,
            'sliders': [(slider.value, slider.dragging) for slider in sliders],
            'slider texts': [slider.text_sprite.text for slider in sliders],
            'renaming': [
                (strip.editing_animation, strip.editing_text)
                for strip in self.scene.film_strips.values()
            ],
            'screen': hashlib.sha256(pygame.image.tobytes(screen, 'RGB')).hexdigest(),
        }

    def press(self, position: tuple[int, int]) -> None:
        """Press the left button, as a step."""
        self.step(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))

    def move(self, position: tuple[int, int]) -> None:
        """Move the mouse with the left button held, as a step."""
        self.step(
            pygame.event.Event(pygame.MOUSEMOTION, pos=position, rel=(1, 0), buttons=(1, 0, 0))
        )

    def release(self, position: tuple[int, int]) -> None:
        """Let the left button go, as a step."""
        self.step(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1))

    def type_key(self, key: int, *, character: str = '') -> None:
        """Press and release a key, as a step."""
        self.step(
            *(
                pygame.event.Event(event_type, key=key, mod=0, unicode=character, scancode=0)
                for event_type in (pygame.KEYDOWN, pygame.KEYUP)
            )
        )

    def type_text(self, text: str) -> None:
        """Type each character, as a step each."""
        for character in text:
            self.type_key(ord(character), character=character)

    def click_place(self, position: tuple[int, int]) -> None:
        """Press and release the left button at a position, as two steps."""
        self.press(position)
        self.release(position)


def _draw_a_stroke(editor: _NotchedEditor) -> None:
    """Draw three pixels with one drag."""
    editor.choose_color((10, 200, 30))
    editor.press(editor.canvas_point(x=2, y=3))
    editor.move(editor.canvas_point(x=3, y=3))
    editor.move(editor.canvas_point(x=4, y=3))
    editor.release(editor.canvas_point(x=4, y=3))


def _drag_a_slider(editor: _NotchedEditor) -> None:
    """Drag the red slider along."""
    bar = editor.scene.red_slider.rect
    editor.press((bar.x + 40, bar.centery))
    editor.move((bar.x + 90, bar.centery))
    editor.move((bar.x + 120, bar.centery))
    editor.release((bar.x + 120, bar.centery))


def _type_in_a_slider_box(editor: _NotchedEditor) -> None:
    """Type a value in the red slider's box, and commit it."""
    editor.click_place(editor.scene.red_slider.text_sprite.rect.center)
    editor.type_text('77')
    editor.type_key(pygame.K_RETURN)


def _type_a_name(editor: _NotchedEditor) -> None:
    """Rename the animation."""
    strip = editor.strip_sprite('strip_1')
    label = strip.film_strip_widget.animation_layouts['strip_1']
    editor.click_place((strip.rect.x + label.centerx, strip.rect.y + label.centery))
    editor.type_text('run')
    # Typed, and not committed: the film strip's name changes with Enter
    assert editor.seen[-1]['renaming'] == [('strip_1', 'run')]
    editor.press_and_settle(pygame.K_RETURN)
    assert list(editor.scene.canvas.animated_sprite.animation_data) == ['run']


def _type_a_prompt(editor: _NotchedEditor) -> None:
    """Type in the prompt box, then click the canvas, which leaves it."""
    editor.click_place(editor.scene.debug_text.rect.center)
    editor.type_text('a cat')
    editor.click_place(editor.canvas_point(x=6, y=6))


def _answer_a_dialog(open_dialog: str, editor: _NotchedEditor) -> None:
    """Open one of the menu's dialogs, type in it, and cancel it."""
    {
        'New': editor.scene.on_new_canvas_dialog_event,
        'Save': editor.scene.on_save_dialog_event,
        'Load': editor.scene.on_load_dialog_event,
    }[open_dialog](pygame.event.Event(pygame.USEREVENT))
    editor.step()
    assert editor.manager.active_scene is not editor.scene
    editor.type_text('8x8')
    editor.press_and_settle(pygame.K_ESCAPE)
    assert editor.manager.active_scene is editor.scene


def _answer_the_delete_animation_dialog(editor: _NotchedEditor) -> None:
    """Ask to delete an animation, type its name in the dialog, and cancel it."""
    editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')
    editor.scene.film_strip_coordinator.delete_animation('strip_1')
    editor.step()
    assert isinstance(editor.manager.active_scene, DeleteAnimationDialogScene)
    editor.type_text('strip')
    assert editor.manager.active_scene.dialog.input_box.text == 'strip'
    editor.press_and_settle(pygame.K_ESCAPE)


def _answer_the_delete_frame_dialog(editor: _NotchedEditor) -> None:
    """Ask to delete a frame, and cancel."""
    editor.scene.film_strip_coordinator.show_delete_frame_confirmation('strip_1', 0)
    editor.step()
    assert isinstance(editor.manager.active_scene, DeleteFrameDialogScene)
    editor.press_and_settle(pygame.K_ESCAPE)
    assert editor.manager.active_scene is editor.scene


def _answer_the_quit_prompt(editor: _NotchedEditor) -> None:
    """Ask to quit with a change unsaved, move along the choices, and cancel."""
    editor.paint(x=1, y=1, color=(10, 200, 30))
    editor.step(pygame.event.Event(pygame.QUIT))
    assert isinstance(editor.manager.active_scene, ConfirmationDialogScene)
    editor.type_key(pygame.K_RIGHT)
    editor.press_and_settle(pygame.K_ESCAPE)
    assert editor.manager.active_scene is editor.scene


# What the player is in the middle of when the wheel turns
ACTIVITIES = {
    'a stroke': _draw_a_stroke,
    'a slider drag': _drag_a_slider,
    'typing a slider value': _type_in_a_slider_box,
    'typing a name': _type_a_name,
    'typing a prompt': _type_a_prompt,
    'the New dialog': functools.partial(_answer_a_dialog, 'New'),
    'the Save dialog': functools.partial(_answer_a_dialog, 'Save'),
    'the Load dialog': functools.partial(_answer_a_dialog, 'Load'),
    'the Delete Animation dialog': _answer_the_delete_animation_dialog,
    'the Delete Frame dialog': _answer_the_delete_frame_dialog,
    'the quit prompt': _answer_the_quit_prompt,
}


def _seen_during(
    activity: str, *, button: int | None, reports_unhandled: bool
) -> list[dict[str, object]]:
    """Run an activity in a new editor, turning the wheel (or not) after each of its steps.

    Returns:
        list[dict[str, object]]: What was seen after every step and every half of a notch.

    """
    with running_editor_manager() as manager:
        editor = _NotchedEditor(manager, button=button, reports_unhandled=reports_unhandled)
        try:
            ACTIVITIES[activity](editor)
            editor.settle()
            editor.seen.append(editor.observe())
        finally:
            editor.scene.debug_text.deactivate()
        return editor.seen


@pytest.mark.draws_frames
class TestANotchOfTheWheelIsNotAClick:
    """A wheel notch, which pygame also sends as a press and release of button 4 or 5, is no click.

    bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md. The editor and the dialogs say
    so with ``Scene.WHEEL_NOTCHES_ARE_CLICKS``.
    """

    @pytest.mark.parametrize('reports_unhandled', [True, False], ids=['strict', 'as played'])
    @pytest.mark.parametrize('activity', ACTIVITIES)
    def test_a_notch_during_anything_changes_nothing(self, activity, reports_unhandled):
        """With a notch after every step, over five places, each frame is as without any."""
        without_notches = _seen_during(activity, button=None, reports_unhandled=reports_unhandled)

        for button in (pygame.BUTTON_WHEELUP, pygame.BUTTON_WHEELDOWN):
            with_notches = _seen_during(
                activity, button=button, reports_unhandled=reports_unhandled
            )
            assert len(with_notches) == len(without_notches)
            for moment, (seen, expected) in enumerate(
                zip(with_notches, without_notches, strict=True)
            ):
                assert seen == expected, f'button {button}, moment {moment}'

    @pytest.mark.parametrize('button', [pygame.BUTTON_WHEELUP, pygame.BUTTON_WHEELDOWN])
    def test_a_stroke_with_a_notch_in_it_is_one_undo_step(self, button):
        """The one undo takes the whole stroke back."""
        with running_editor_manager() as manager:
            editor = _NotchedEditor(manager, button=button)
            before, undo_steps_before = editor.state(), editor.undo_steps()

            _draw_a_stroke(editor)
            editor.settle()

            assert editor.state() != before
            assert editor.undo_steps() == undo_steps_before + 1
            editor.press_with_control(pygame.K_z)
            assert editor.state() == before


@pytest.mark.draws_frames
class TestTheColorWellIsSplit:
    """The color well shows the brush color opaque on its left and as painted on its right.

    The owner's screenshot: white at alpha 121 over the light checks was nearly invisible. The
    left half shows the color itself whatever its alpha; the right half shows it blended over the
    checkerboard (over magenta while M is held), as painting it would look. Read on the screen.
    """

    @pytest.mark.parametrize('alpha', SPLIT_WELL_ALPHAS)
    def test_the_left_half_shows_the_color_opaque(self, held_m_editor, alpha):
        """Left: the brush's red, green and blue, opaque, at every alpha."""
        editor = held_m_editor
        editor.scene.apply_color(red=255, green=255, blue=255, alpha=alpha)
        editor.run_frame()
        left, _ = _well_halves(editor.scene)

        assert _screen_rgb((left.x + 1, left.y + 1)) == OWNERS_WHITE
        assert _screen_rgb((left.right - 1, left.bottom - 1)) == OWNERS_WHITE

    @pytest.mark.parametrize('alpha', SPLIT_WELL_ALPHAS)
    def test_the_right_half_shows_the_color_blended_over_each_check(self, held_m_editor, alpha):
        """Right: the brush blended over the light check and over the dark one below it."""
        editor = held_m_editor
        color = (*OWNERS_WHITE, alpha)
        editor.scene.apply_color(red=255, green=255, blue=255, alpha=alpha)
        editor.run_frame()
        light_point, dark_point = _right_half_checks(editor.scene)

        assert _screen_rgb(light_point) == _blended(color, CHECKERBOARD_LIGHT)
        assert _screen_rgb(dark_point) == _blended(color, CHECKERBOARD_DARK)

    def test_holding_m_blends_the_right_half_over_magenta_and_leaves_the_left(self, held_m_editor):
        """Held M: the right half blends over magenta; the left half is still the color."""
        editor = held_m_editor
        color = (*OWNERS_WHITE, 121)
        editor.scene.apply_color(red=255, green=255, blue=255, alpha=121)
        editor.run_frame()
        left, _ = _well_halves(editor.scene)
        light_point, dark_point = _right_half_checks(editor.scene)

        editor.key_down(pygame.K_m)

        assert _screen_rgb((left.x + 1, left.y + 1)) == OWNERS_WHITE
        assert _screen_rgb(light_point) == _blended(color, TRANSPARENCY_MAGENTA)
        assert _screen_rgb(dark_point) == _blended(color, TRANSPARENCY_MAGENTA)

    def test_the_eraser_shows_the_backdrop_on_both_halves(self, held_m_editor):
        """The eraser paints nothing visible, so neither half shows the key's magenta."""
        editor = held_m_editor
        editor.press_key(pygame.K_e)
        left, _ = _well_halves(editor.scene)
        light_point, _ = _right_half_checks(editor.scene)

        assert _screen_rgb((left.x + 1, left.y + 1)) == CHECKERBOARD_LIGHT
        assert _screen_rgb(light_point) in CHECKERBOARD_COLORS

        editor.key_down(pygame.K_m)

        assert _screen_rgb((left.x + 1, left.y + 1)) == TRANSPARENCY_MAGENTA
        assert _screen_rgb(light_point) == TRANSPARENCY_MAGENTA

    def test_the_well_reaches_the_screen_in_the_frame_its_color_changes(self, held_m_editor):
        """After idle frames, a new color shows on the screen in the very next frame."""
        editor = held_m_editor
        editor.scene.apply_color(red=10, green=20, blue=30, alpha=255)
        editor.settle()
        left, _ = _well_halves(editor.scene)

        editor.scene.apply_color(red=200, green=100, blue=50, alpha=90)
        editor.run_frame()

        assert _screen_rgb((left.x + 1, left.y + 1)) == (200, 100, 50)


def _debug_box_screen_digest(editor: RunningEditor) -> str:
    """A digest of what the screen shows of the debug text box, where the editor tells the user."""
    import hashlib

    screen = required(pygame.display.get_surface(), what='the display')
    area = editor.scene.debug_text.rect.clip(screen.get_rect())
    return hashlib.sha256(pygame.image.tobytes(screen.subsurface(area), 'RGB')).hexdigest()


@pytest.mark.draws_frames
class TestTheNewDialogSaysWhyASizeIsRefused:
    """A refused New size tells the user why and the format it wants, on the screen."""

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', "Invalid dimensions format 'banana'"
    )
    def test_a_size_that_is_not_width_x_height_shows_the_format(self):
        """'banana' is refused: the debug box shows the size and an example of the format."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            before = _debug_box_screen_digest(editor)

            editor.scene.on_new_file_event('banana')
            editor.run_frame()

            # The box wraps its text: compare the words
            message = ' '.join(editor.scene.debug_text.text.split())
            assert "'banana'" in message
            assert 'e.g. 32x32' in message
            assert _debug_box_screen_digest(editor) != before

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'too large to fit the canvas area')
    def test_a_size_too_large_for_the_canvas_says_so(self):
        """'351x16' is refused: the debug box says it is too large and suggests a size."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            before = _debug_box_screen_digest(editor)

            editor.scene.on_new_file_event('351x16')
            editor.run_frame()

            # The box wraps its text: compare the words
            message = ' '.join(editor.scene.debug_text.text.split())
            assert "'351x16'" in message
            assert 'too large' in message
            assert 'e.g. 32x32' in message
            assert _debug_box_screen_digest(editor) != before


class TestTheNewDialogMakesTheCanvas:
    """File > New, opened and confirmed as the user does it, reaches the canvas."""

    @pytest.mark.draws_frames
    def test_a_confirmed_size_is_the_canvass_size(self):
        """A size typed in the dialog and its Create clicked: the canvas has that size."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            size_before = (editor.scene.canvas.pixels_across, editor.scene.canvas.pixels_tall)
            editor.scene.on_new_canvas_dialog_event(pygame.event.Event(pygame.USEREVENT))
            editor.settle()
            new_canvas_dialog = editor.manager.active_scene
            assert isinstance(new_canvas_dialog, NewCanvasDialogScene)
            new_canvas_dialog.dialog.input_box.text = '8x12'

            editor.click(new_canvas_dialog.dialog.confirm_button.rect.center)
            editor.settle()

            assert size_before != (8, 12)
            assert editor.manager.active_scene is editor.scene
            canvas = editor.scene.canvas
            assert (canvas.pixels_across, canvas.pixels_tall) == (8, 12)


def _wheel_turn_events(*, position: tuple[int, int], button: int) -> list[pygame.event.Event]:
    """What pygame posts for one notch of the wheel: a turn, and a press and release of 4 or 5.

    Returns:
        list[pygame.event.Event]: The events, in order.

    """
    return [
        pygame.event.Event(
            pygame.MOUSEWHEEL,
            x=0,
            y=1 if button == pygame.BUTTON_WHEELUP else -1,
            flipped=False,
            which=0,
            precise_x=0.0,
            precise_y=0.0,
            touch=False,
        ),
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=button),
        pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=button),
    ]


@pytest.mark.draws_frames
class TestTheEditorIgnoresTheWheel:
    """The editor says it has no use for the wheel, so --no-unhandled-events never raises on it.

    The harness turns the flag on for every running editor (tests/unhandled_events_raise.py).
    """

    @pytest.mark.parametrize(
        'button', [pygame.BUTTON_WHEELUP, pygame.BUTTON_WHEELDOWN], ids=['up', 'down']
    )
    @pytest.mark.parametrize('event_index', [0, 1, 2], ids=['turn', 'press', 'release'])
    def test_each_event_of_a_notch_over_the_canvas_changes_nothing(self, button, event_index):
        """Each event alone: nothing raises, and the drawing and the undo history are as before."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            assert editor.scene.options['no_unhandled_events'] is True
            position = editor.canvas_point(x=1, y=1)
            before = editor.state()
            undo_steps_before = editor.undo_steps()

            editor.run_frame(_wheel_turn_events(position=position, button=button)[event_index])
            editor.settle()

            assert editor.manager.active_scene is editor.scene
            assert editor.state() == before
            assert editor.undo_steps() == undo_steps_before


# The buttons that are not the left one: the middle (2), the right (3), the wheel's (4 and 5, which
# Bitmappy never hears as buttons) and the side buttons (6 and 7, pygame's X1 and X2; 8 on some
# mice). bugs/2026-12-16-another-mouse-button-ends-a-stroke-in-bitmappy.md
OTHER_BUTTONS = (
    pygame.BUTTON_MIDDLE,
    pygame.BUTTON_RIGHT,
    pygame.BUTTON_WHEELUP,
    pygame.BUTTON_WHEELDOWN,
    pygame.BUTTON_X1,
    pygame.BUTTON_X2,
    8,
)
# The buttons a press and release of beside a dialog's text box is tried with: all but the
# wheel's, which the dialogs never hear as buttons
CLICKING_BUTTONS = (pygame.BUTTON_LEFT, 2, 3, 6, 7, 8)
OTHER_BUTTONS_SAVED_SEEDS_FILE = (
    Path(__file__).parent / 'fixtures' / 'regressed_seeds' / 'other_buttons_during_drags.json'
)
OTHER_BUTTONS_FRESH_RUNS = 3
# Drags (strokes and slider drags) in one random run, and the most steps inside each
OTHER_BUTTONS_DRAGS = 6
OTHER_BUTTONS_STEPS_PER_DRAG = 8


def _saved_other_buttons_seeds() -> list[int]:
    if not OTHER_BUTTONS_SAVED_SEEDS_FILE.exists():
        return []
    return list(json.loads(OTHER_BUTTONS_SAVED_SEEDS_FILE.read_text(encoding='utf-8')))


def _mouse_event(event_type: int, *, position: tuple[int, int], button: int) -> pygame.event.Event:
    """A press or release of a mouse button at a screen position.

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(event_type, pos=position, button=button)


def _left_held_motion(position: tuple[int, int]) -> pygame.event.Event:
    """A move of the mouse with the left button held.

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(pygame.MOUSEMOTION, pos=position, rel=(1, 0), buttons=(1, 0, 0))


def _other_button_places(editor: UndoingEditor) -> dict[str, tuple[int, int]]:
    """Where another button is pressed: on the canvas, on a slider, and over nothing.

    Returns:
        dict[str, tuple[int, int]]: Each place, by name.

    """
    return {
        'canvas': editor.canvas_point(x=1, y=1),
        'slider': editor.scene.green_slider.rect.center,
        'nothing': editor.empty_place(),
    }


@pytest.mark.draws_frames
class TestOnlyTheLeftButtonEndsWhatItStarted:
    """Another button's press and release inside a left-button stroke or slider drag ends neither.

    bugs/2026-12-16-another-mouse-button-ends-a-stroke-in-bitmappy.md: the editor's release handler
    did not look at the button, so a middle, right or side button's release submitted the stroke
    so far as an undo step, and let go of the slider being dragged.
    """

    @pytest.mark.parametrize('place', ['canvas', 'slider', 'nothing'])
    @pytest.mark.parametrize('button', OTHER_BUTTONS)
    def test_a_stroke_with_another_buttons_click_in_it_is_one_undo_step(self, button, place):
        """The stroke is one undo step, and the one undo takes the whole stroke back."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            before, undo_steps_before = editor.state(), editor.undo_steps()
            other_place = _other_button_places(editor)[place]

            editor.choose_color((10, 200, 30))
            editor.run_frame(
                _mouse_event(
                    pygame.MOUSEBUTTONDOWN, position=editor.canvas_point(x=2, y=3), button=1
                )
            )
            editor.run_frame(_left_held_motion(editor.canvas_point(x=3, y=3)))
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONDOWN, position=other_place, button=button)
            )
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONUP, position=other_place, button=button)
            )
            assert editor.undo_steps() == undo_steps_before
            editor.run_frame(_left_held_motion(editor.canvas_point(x=4, y=3)))
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONUP, position=editor.canvas_point(x=4, y=3), button=1)
            )
            editor.settle()

            assert editor.state() != before
            assert editor.undo_steps() == undo_steps_before + 1
            editor.press_with_control(pygame.K_z)
            assert editor.state() == before

    @pytest.mark.parametrize('place', ['canvas', 'slider', 'nothing'])
    @pytest.mark.parametrize('button', OTHER_BUTTONS)
    def test_a_slider_drag_goes_on_through_another_buttons_click(self, button, place):
        """The slider follows the pointer after the click, and lets go at the left release."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            slider = editor.scene.red_slider
            bar = slider.rect
            other_place = _other_button_places(editor)[place]

            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONDOWN, position=(bar.x + 40, bar.centery), button=1)
            )
            editor.run_frame(_left_held_motion((bar.x + 90, bar.centery)))
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONDOWN, position=other_place, button=button)
            )
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONUP, position=other_place, button=button)
            )
            assert slider.dragging
            editor.run_frame(_left_held_motion((bar.x + 120, bar.centery)))
            dragged_to = slider.value
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONUP, position=(bar.x + 120, bar.centery), button=1)
            )
            editor.settle()

            assert not slider.dragging
            # Where the pointer let go: the value a plain press there sets
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONDOWN, position=(bar.x + 120, bar.centery), button=1)
            )
            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONUP, position=(bar.x + 120, bar.centery), button=1)
            )
            assert slider.value == dragged_to

    def test_a_left_release_off_the_slider_lets_it_go(self):
        """Dragged off the slider and let go over nothing: the slider stops following."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            slider = editor.scene.red_slider
            bar = slider.rect
            elsewhere = editor.empty_place()

            editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONDOWN, position=(bar.x + 40, bar.centery), button=1)
            )
            editor.run_frame(_left_held_motion(elsewhere))
            assert slider.dragging
            editor.run_frame(_mouse_event(pygame.MOUSEBUTTONUP, position=elsewhere, button=1))

            assert not slider.dragging

    @pytest.mark.parametrize('release_over', ['the AI box', 'nothing'])
    def test_a_left_release_anywhere_ends_a_stroke_and_a_slider_drag(self, release_over):
        """Let go over the AI box too: the slider lets go, and the stroke is one undo step.

        The AI box's release went first and returned before the left button's ending: a slider
        released over it went on dragging.
        """
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            place = {
                'the AI box': editor.scene.debug_text.rect.center,
                'nothing': editor.empty_place(),
            }[release_over]
            slider = editor.scene.red_slider
            bar = slider.rect

            try:
                editor.run_frame(
                    _mouse_event(
                        pygame.MOUSEBUTTONDOWN, position=(bar.x + 40, bar.centery), button=1
                    )
                )
                editor.run_frame(_left_held_motion(place))
                editor.run_frame(_mouse_event(pygame.MOUSEBUTTONUP, position=place, button=1))
                editor.settle()
                assert not slider.dragging

                before, undo_steps_before = editor.state(), editor.undo_steps()
                editor.choose_color((10, 200, 30))
                editor.run_frame(
                    _mouse_event(
                        pygame.MOUSEBUTTONDOWN, position=editor.canvas_point(x=2, y=3), button=1
                    )
                )
                editor.run_frame(_left_held_motion(editor.canvas_point(x=3, y=3)))
                editor.run_frame(_left_held_motion(place))
                editor.run_frame(_mouse_event(pygame.MOUSEBUTTONUP, position=place, button=1))
                editor.settle()

                assert editor.state() != before
                assert editor.undo_steps() == undo_steps_before + 1
                assert editor.scene.current_pixel_changes_dict == {}
                # The release over the AI box gave it the keys: Ctrl+Z would type in it
                editor.scene.debug_text.deactivate()
                editor.press_with_control(pygame.K_z)
                assert editor.state() == before
            finally:
                # A release over the AI box gives it the keys; give them up before the end
                editor.scene.debug_text.deactivate()


class _RandomButtonsRun:
    """Drags with the left button, with buttons 2 to 8 pressed and released at random inside them.

    After every frame it holds the editor to the rule: a release ends only what its own button
    started. A stroke is one undo step at its left release, and none before; a slider dragged with
    the left button drags until the left button is let go.
    """

    def __init__(self, editor: UndoingEditor, *, chooser: random.Random) -> None:
        self.editor = editor
        self.chooser = chooser
        self.held: set[int] = set()

    def random_place(self) -> tuple[int, int]:
        """A canvas pixel, a place on a slider, or a place with nothing under it.

        Returns:
            tuple[int, int]: The place.

        """
        editor = self.editor
        return self.chooser.choice([
            editor.canvas_point(x=self.chooser.randrange(1, 12), y=self.chooser.randrange(1, 12)),
            editor.scene.green_slider.rect.center,
            editor.scene.red_slider.rect.midleft,
            editor.empty_place(),
        ])

    def another_button_step(self) -> pygame.event.Event:
        """Press a button not held, or let go of one held, at a random place.

        Returns:
            pygame.event.Event: The event.

        """
        not_held = [button for button in OTHER_BUTTONS if button not in self.held]
        if self.held and (not not_held or self.chooser.random() < 0.5):
            button = self.chooser.choice(sorted(self.held))
            self.held.discard(button)
            return _mouse_event(pygame.MOUSEBUTTONUP, position=self.random_place(), button=button)
        button = self.chooser.choice(not_held)
        self.held.add(button)
        return _mouse_event(pygame.MOUSEBUTTONDOWN, position=self.random_place(), button=button)

    def let_go_of_the_others(self) -> None:
        """Let go of every other button still held."""
        for button in sorted(self.held):
            self.editor.run_frame(
                _mouse_event(pygame.MOUSEBUTTONUP, position=self.random_place(), button=button)
            )
        self.held.clear()

    def stroke(self) -> None:
        """A stroke: one undo step at its left release when it changed the drawing, none before."""
        editor = self.editor
        editor.choose_color((
            self.chooser.randrange(256),
            self.chooser.randrange(256),
            self.chooser.randrange(256),
        ))
        before, undo_steps_before = editor.state(), editor.undo_steps()
        start = editor.canvas_point(
            x=self.chooser.randrange(2, 12), y=self.chooser.randrange(2, 12)
        )
        editor.run_frame(_mouse_event(pygame.MOUSEBUTTONDOWN, position=start, button=1))
        for _ in range(self.chooser.randrange(OTHER_BUTTONS_STEPS_PER_DRAG)):
            if self.chooser.random() < 0.5:
                point = editor.canvas_point(
                    x=self.chooser.randrange(2, 12), y=self.chooser.randrange(2, 12)
                )
                editor.run_frame(_left_held_motion(point))
            else:
                editor.run_frame(self.another_button_step())
            assert editor.undo_steps() == undo_steps_before, 'an undo step inside the stroke'
        editor.run_frame(_mouse_event(pygame.MOUSEBUTTONUP, position=start, button=1))
        changed = editor.state() != before
        assert editor.undo_steps() == undo_steps_before + changed, 'the stroke is not one step'
        self.let_go_of_the_others()
        assert editor.undo_steps() == undo_steps_before + changed, 'a step after the stroke'

    def slider_drag(self) -> None:
        """A slider drag: dragging from the left press until the left release, never less."""
        editor = self.editor
        slider = editor.scene.red_slider
        bar = slider.rect
        editor.run_frame(
            _mouse_event(pygame.MOUSEBUTTONDOWN, position=(bar.x + 40, bar.centery), button=1)
        )
        for _ in range(self.chooser.randrange(OTHER_BUTTONS_STEPS_PER_DRAG)):
            if self.chooser.random() < 0.5:
                editor.run_frame(
                    _left_held_motion((bar.x + self.chooser.randrange(bar.width), bar.centery))
                )
            else:
                editor.run_frame(self.another_button_step())
            assert slider.dragging, 'the slider let go with the left button held'
        editor.run_frame(
            _mouse_event(pygame.MOUSEBUTTONUP, position=(bar.x + 40, bar.centery), button=1)
        )
        assert not slider.dragging, 'the slider still drags after the left release'
        self.let_go_of_the_others()

    def run(self) -> None:
        """Strokes and slider drags, chosen at random."""
        for _ in range(OTHER_BUTTONS_DRAGS):
            self.chooser.choice([self.stroke, self.slider_drag])()
            self.editor.settle()


class TestRandomButtonsDuringDrags:
    """Buttons 2 to 8 pressed and released at random inside left-button strokes and slider drags.

    A fresh seed each run, and every seed saved in fixtures/regressed_seeds/
    other_buttons_during_drags.json (a missing file means none). A failure names its seed and
    where to save it (glitchygames/testing/regressed_seeds.py, which gives every run of a driver
    comparison the same fresh seed).
    """

    @staticmethod
    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'seed',
        [
            *[
                pytest.param(
                    regressed_seeds.FRESH_CASE, id=f'{regressed_seeds.FRESH_CASE} {number}'
                )
                for number in range(1, OTHER_BUTTONS_FRESH_RUNS + 1)
            ],
            *_saved_other_buttons_seeds(),
        ],
    )
    def test_a_release_ends_only_what_its_own_button_started(seed, request):
        """One undo step per stroke, at its left release; a slider drags until the left release."""
        run_seed = regressed_seeds.resolve_seed(
            seed,
            node=request.node,
            saved_in=f'in {OTHER_BUTTONS_SAVED_SEEDS_FILE.name} (a JSON list)',
            bits=32,
        )
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            _RandomButtonsRun(editor, chooser=random.Random(run_seed)).run()


def _a_place_beside_the_text_box(dialog_scene) -> tuple[int, int]:
    """A place on the dialog, off its text box and its buttons.

    Returns:
        tuple[int, int]: The place.

    """
    panel = dialog_scene.dialog.rect
    return (panel.x + 5, panel.y + 5)


def _open_each_text_dialog(editor: UndoingEditor, which: str) -> None:
    """Open one of the five dialogs with a text box, and let it settle."""
    scene = editor.scene
    if which == 'Delete Animation':
        scene.film_strip_coordinator.delete_animation('strip_1')
    elif which == 'Delete Frame':
        scene.film_strip_coordinator.show_delete_frame_confirmation('strip_1', 0)
    else:
        {
            'New': scene.on_new_canvas_dialog_event,
            'Save': scene.on_save_dialog_event,
            'Load': scene.on_load_dialog_event,
        }[which](pygame.event.Event(pygame.USEREVENT))
    editor.settle()


TEXT_DIALOGS = ('New', 'Save', 'Load', 'Delete Animation', 'Delete Frame')


@pytest.mark.draws_frames
class TestAClickBesideADialogsTextBoxGivesItBack:
    """A press and release of any button beside a dialog's text box leave the keys with the box.

    New, Save and Load gave the box the focus back at the release; Delete Animation and Delete
    Frame did not, so typing went nowhere and Escape did not close Delete Frame.
    bugs/2026-12-16-another-mouse-button-ends-a-stroke-in-bitmappy.md
    """

    @pytest.mark.parametrize('button', CLICKING_BUTTONS)
    @pytest.mark.parametrize('which', TEXT_DIALOGS)
    def test_typing_after_the_click_goes_in_the_box(self, which, button):
        """The keys typed after the click are in the box."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            if which == 'Delete Animation':
                editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')
            _open_each_text_dialog(editor, which)
            dialog_scene = editor.manager.active_scene
            assert dialog_scene is not editor.scene
            dialog_scene.dialog.input_box.text = ''
            place = _a_place_beside_the_text_box(dialog_scene)

            editor.run_frame(_mouse_event(pygame.MOUSEBUTTONDOWN, position=place, button=button))
            editor.run_frame(_mouse_event(pygame.MOUSEBUTTONUP, position=place, button=button))
            for character in 'abc':
                editor.press_key(ord(character))

            assert dialog_scene.dialog.input_box.text == 'abc'
            editor.press_and_settle(pygame.K_ESCAPE)

            assert editor.manager.active_scene is editor.scene


# The Bitmappy modules not yet free of getattr (the probe with a default, which hid a misspelled
# attribute in the hasattr sweep's batch 1). Their getattr calls read no Bitmappy state: debug
# logs of engine sprites' animation state (film_strip, film_strip_animation) and a third-party
# error's optional status_code (ai_worker). Every other module, and every new one, is held free of
# getattr; plans/future-work.md tracks these three.
MODULES_NOT_YET_SWEPT_OF_NAMED_LOOKUPS = frozenset({
    'ai_worker.py',
    'film_strip.py',
    'film_strip_animation.py',
})
ATTRIBUTE_PROBE = re.compile(r'\bhasattr\(')
NAMED_LOOKUP = re.compile(r'\bgetattr\(')


def _package_modules(package: Path) -> tuple[str, ...]:
    """Every Python module of the package, as a path relative to it, in order.

    Returns:
        tuple[str, ...]: The modules.

    """
    return tuple(sorted(source.relative_to(package).as_posix() for source in package.rglob('*.py')))


def _attribute_probes(
    *, package: Path, modules: tuple[str, ...], probe: re.Pattern[str] = ATTRIBUTE_PROBE
) -> list[str]:
    """Each call ``probe`` matches (hasattr by default) in the given modules, as 'module:line'.

    Returns:
        list[str]: The places, in module and line order.

    """
    return [
        f'{module}:{number}'
        for module in modules
        for number, line in enumerate(
            (package / module).read_text(encoding='utf-8').splitlines(), start=1
        )
        if probe.search(line)
    ]


class TestSweptModulesProbeNoAttributes:
    """Bitmappy's source is free of hasattr, package-wide (the hasattr sweep is finished).

    The class of bug: code probing for an attribute of its own app that should simply exist,
    so a renamed or misspelled attribute reads as absent and the branch silently never runs
    (state looked for on the editor that lived on the controller handler made a controller drag
    two undo steps: BUGS.md #178 item 22). Its attributes are declared (None or empty until
    set) and read plainly instead. This replaces the guard on attributes looked up on the
    editor and the controller handler by name, which the sweep made redundant.
    """

    def test_no_bitmappy_module_has_hasattr(self):
        package = Path(bitmappy.__file__).parent
        modules = _package_modules(package)

        assert 'controllers/event_handler.py' in modules
        assert _attribute_probes(package=package, modules=modules) == []

    def test_a_planted_hasattr_is_found(self, tmp_path):
        """The scan finds a probe (a pattern that matched nothing would pass anything)."""
        (tmp_path / 'planted.py').write_text(
            "if hasattr(self.editor, 'canvas'):\n    pass\n", encoding='utf-8'
        )

        assert _attribute_probes(package=tmp_path, modules=_package_modules(tmp_path)) == [
            'planted.py:1'
        ]

    def test_bitmappy_modules_have_no_getattr_but_the_three_not_yet_swept(self):
        package = Path(bitmappy.__file__).parent
        modules = _package_modules(package)

        assert set(modules) >= MODULES_NOT_YET_SWEPT_OF_NAMED_LOOKUPS
        assert (
            _attribute_probes(
                package=package,
                modules=tuple(
                    module
                    for module in modules
                    if module not in MODULES_NOT_YET_SWEPT_OF_NAMED_LOOKUPS
                ),
                probe=NAMED_LOOKUP,
            )
            == []
        )

    def test_a_planted_getattr_is_found(self, tmp_path):
        """The getattr scan finds a lookup with a default (a pattern matching nothing passes)."""
        (tmp_path / 'planted.py').write_text(
            "pixels = getattr(frame, 'pixels', None)\n", encoding='utf-8'
        )

        assert _attribute_probes(package=tmp_path, modules=('planted.py',), probe=NAMED_LOOKUP) == [
            'planted.py:1'
        ]


# The color the prompt box fills its selection with: the color of its focused border
PROMPT_BOX_SELECTION_COLOR = (64, 64, 255)
# What the prompt box holds in the selection tests, and where a word of it starts
PROMPT_TEXT = 'hello brave world'


class _PromptBoxEditor(RunningEditor):
    """The real editor, driven through its AI prompt box (the debug text box) like a user."""

    @property
    def box(self):
        """The prompt box."""
        return self.scene.debug_text

    def click_text(self, *, line: int, x_offset: int) -> None:
        """Click the box, ``x_offset`` pixels from its left edge, on its ``line``-th shown line.

        The line is counted from the top of the box as it is shown, scrolled or not.
        """
        line_height = self.box._get_line_height()
        position = (
            self.box.rect.x + x_offset,
            self.box.rect.y + 5 + line * line_height + line_height // 2,
        )
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1))
        self.settle()

    def click_before_the_text(self, *, line: int = 0) -> None:
        """Click left of the first character of a shown line."""
        self.click_text(line=line, x_offset=2)

    def click_after_the_text(self, *, line: int = 0) -> None:
        """Click right of the last character of a shown line (left of the scrollbar)."""
        self.click_text(line=line, x_offset=self.box.width - 14)

    def press(self, key: int, *, modifiers: int = 0, character: str = '') -> None:
        """Press a key with modifiers held, then settle."""
        pygame.key.set_mods(modifiers)
        try:
            self.run_frame(
                pygame.event.Event(
                    pygame.KEYDOWN, key=key, mod=modifiers, unicode=character, scancode=0
                ),
                pygame.event.Event(
                    pygame.KEYUP, key=key, mod=modifiers, unicode=character, scancode=0
                ),
            )
        finally:
            pygame.key.set_mods(0)
        self.settle()

    def type_text(self, text: str) -> None:
        """Type each character, a new line for each newline."""
        for character in text:
            if character == '\n':
                self.press(pygame.K_RETURN, character='\r')
            else:
                self.press(ord(character), character=character)

    def shift_right(self, count: int) -> None:
        """Press Shift+Right ``count`` times."""
        for _ in range(count):
            self.press(pygame.K_RIGHT, modifiers=pygame.KMOD_SHIFT)

    def press_with_control(self, key: int) -> None:
        """Press Ctrl and a key."""
        self.press(key, modifiers=pygame.KMOD_CTRL)

    def screen_color_at(self, *, x: int, y: int) -> tuple[int, int, int]:
        """The color the screen shows at a position relative to the box."""
        screen = required(pygame.display.get_surface(), what='the display surface')
        red, green, blue, _ = screen.get_at((self.box.rect.x + x, self.box.rect.y + y))
        return (red, green, blue)

    def box_screen_digest(self) -> str:
        """A digest of what the screen shows of the box."""
        screen = required(pygame.display.get_surface(), what='the display surface')
        shown = screen.subsurface(self.box.rect.clip(screen.get_rect()))
        return hashlib.sha256(pygame.image.tobytes(shown, 'RGB')).hexdigest()

    def highlighted_spans(self, *, line: int = 0) -> list[tuple[int, int]]:
        """Where the screen shows the selection's color along the top row of a shown line.

        Returns:
            list[tuple[int, int]]: Each run of highlighted pixels as (first x, one past its last),
            relative to the box, inside its border.

        """
        row = 5 + line * self.box._get_line_height()
        spans: list[tuple[int, int]] = []
        start: int | None = None
        for x in range(1, self.box.width - 1):
            highlighted = self.screen_color_at(x=x, y=row) == PROMPT_BOX_SELECTION_COLOR
            if highlighted and start is None:
                start = x
            elif not highlighted and start is not None:
                spans.append((start, x))
                start = None
        if start is not None:
            spans.append((start, self.box.width - 1))
        return spans

    def show_prompt(self, text: str) -> None:
        """Put text in the prompt box, as the editor does for a prompt, and activate it by click."""
        self.box.text = text
        self.settle()
        self.click_after_the_text()


@pytest.fixture
def prompt_editor(in_process_clipboard):
    """The real editor with its prompt box holding ``PROMPT_TEXT``, the cursor at its start.

    Yields:
        _PromptBoxEditor: The editor.

    """
    with running_editor_manager() as manager:
        editor = _PromptBoxEditor(manager)
        editor.settle()
        editor.show_prompt(PROMPT_TEXT)
        editor.click_before_the_text()
        try:
            yield editor
        finally:
            # As the editor's cleanup() lets go of the focus the box holds
            editor.box.deactivate()


@pytest.mark.draws_frames
class TestThePromptBoxSelection:
    """The prompt box's selection is drawn, and ends or is replaced as in any text editor.

    Each row of bugs/2026-12-15-multi-line-text-box-keeps-a-stale-selection-it-never-draws.md.
    """

    def test_a_click_after_the_selection_ends_it_so_delete_removes_nothing(self, prompt_editor):
        editor = prompt_editor
        editor.shift_right(5)

        editor.click_after_the_text()
        editor.press(pygame.K_DELETE)

        assert editor.box.text == PROMPT_TEXT

    def test_typing_over_a_select_all_replaces_the_text(self, prompt_editor):
        editor = prompt_editor

        editor.press_with_control(pygame.K_a)
        editor.press(ord('z'), character='z')

        assert editor.box.text == 'z'

    def test_a_click_before_the_selection_ends_it_so_cut_takes_the_whole_text(
        self, prompt_editor, in_process_clipboard
    ):
        editor = prompt_editor
        editor.shift_right(5)

        editor.click_before_the_text()
        editor.type_text('abc')
        editor.press_with_control(pygame.K_x)

        assert in_process_clipboard.text == 'abc' + PROMPT_TEXT
        assert not editor.box.text

    def test_backspace_removes_the_selection(self, prompt_editor):
        editor = prompt_editor
        editor.shift_right(5)

        editor.press(pygame.K_BACKSPACE)

        assert editor.box.text == ' brave world'
        assert editor.box.cursor_pos == 0

    def test_the_selected_text_is_drawn_highlighted(self, prompt_editor):
        editor = prompt_editor
        assert editor.highlighted_spans() == []

        editor.shift_right(5)
        # The cursor, drawn over the highlight's last column, is off (the clock never advances)
        editor.box.cursor_visible = False
        editor.run_frame()

        # Over the five letters of 'hello' and no further, from where the text starts
        expected_width = sum(editor.box._character_advances('hello'))
        ((first, after_last),) = editor.highlighted_spans()
        assert (first, after_last - first) == (
            5 - editor.box._left_bearing(PROMPT_TEXT),
            expected_width,
        )

    def test_cutting_a_selection_of_nothing_leaves_the_text_and_the_clipboard(
        self, prompt_editor, in_process_clipboard
    ):
        """Shift+Right then Shift+Left selects nothing, so Ctrl+X takes nothing (not everything)."""
        editor = prompt_editor
        in_process_clipboard.text = 'before'
        editor.shift_right(1)
        editor.press(pygame.K_LEFT, modifiers=pygame.KMOD_SHIFT)

        editor.press_with_control(pygame.K_x)

        assert editor.box.text == PROMPT_TEXT
        assert in_process_clipboard.text == 'before'

    def test_escape_ends_the_selection_and_its_highlight(self, prompt_editor):
        editor = prompt_editor
        editor.shift_right(5)
        assert editor.highlighted_spans() != []

        editor.press(pygame.K_ESCAPE)

        assert editor.box.is_active is False
        assert editor.highlighted_spans() == []

    def test_a_click_removes_the_highlight(self, prompt_editor):
        editor = prompt_editor
        editor.shift_right(5)
        assert editor.highlighted_spans() != []

        editor.click_after_the_text()

        assert editor.highlighted_spans() == []


@pytest.mark.draws_frames
class TestTheWheelOverThePromptBox:
    """bugs/2026-12-16-multi-line-text-box-ignores-the-wheel-and-a-new-width.md."""

    def test_it_scrolls_the_prompt_and_typing_goes_back_to_the_cursor(self, prompt_editor, mocker):
        editor = prompt_editor
        editor.box.text = '\n'.join(f'line {number}' for number in range(20))
        editor.settle()
        assert editor.box.scroll_offset == 10
        screen_before = editor.box_screen_digest()
        # The pointer is hardware: on a real display it is wherever the player left it
        mocker.patch('pygame.mouse.get_pos', return_value=editor.box.rect.center)

        editor.run_frame(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1, flipped=False))
        editor.settle()

        assert editor.box.scroll_offset == 7
        assert editor.box.cursor_pos == len(editor.box.text)
        assert editor.box_screen_digest() != screen_before

        editor.type_text('x')

        assert editor.box.text.endswith('line 19x')
        assert editor.box.scroll_offset == 10

    def test_the_prompt_wraps_again_when_the_editor_changes_the_boxs_rectangle(self, prompt_editor):
        """As ``update_ai_sprite_position`` does, which tells the box nothing."""
        editor = prompt_editor
        editor.box.text = 'a small red cat with a very long tail ' * 5
        editor.settle()
        panel = editor.box.rect.copy()
        rows_before = editor.box.wrapped_text.count('\n')

        editor.box.rect.update(panel.x + panel.width // 2, panel.y, panel.width // 2, panel.height)
        editor.settle()

        assert editor.box.wrapped_text.count('\n') > rows_before
        assert editor.box.image.get_size() == editor.box.rect.size


@pytest.mark.draws_frames
class TestAClickInAScrolledPromptBox:
    """A click goes to the line that was clicked (bugs/2026-12-15-a-click-in-a-scrolled-...)."""

    def test_the_cursor_goes_to_the_clicked_line_and_typing_changes_that_line(self, prompt_editor):
        editor = prompt_editor
        editor.box.text = ''
        editor.settle()
        editor.click_after_the_text()
        editor.type_text('\n'.join(f'line {number}' for number in range(20)))
        assert editor.box.scroll_offset == 10

        # The top line shown is 'line 10': click between its 'l' and 'i'
        advance = editor.box._character_advances('l')[0]
        editor.click_text(line=0, x_offset=5 + advance)
        editor.type_text('x')

        lines = editor.box.text.split('\n')
        assert lines[10] == 'lxine 10'
        assert lines[0] == 'line 0'
        assert editor.box.scroll_offset == 10

    def test_a_click_below_the_last_line_goes_to_the_end_of_the_last_line(self, prompt_editor):
        editor = prompt_editor
        editor.box.text = 'one\ntwo'
        editor.settle()

        editor.click_text(line=5, x_offset=editor.box.width - 14)

        assert editor.box.cursor_pos == len('one\ntwo')


# Presses and releases in each run of the menu invariant
MENU_INVARIANT_STEPS = 30


def _mouse(event_type: int, position: tuple[int, int], *, button: int = 1) -> pygame.event.Event:
    """Return a real mouse press, release or motion (no button held) at a position.

    Returns:
        pygame.event.Event: The event.

    """
    if event_type == pygame.MOUSEMOTION:
        return pygame.event.Event(event_type, pos=position, rel=(0, 0), buttons=(0, 0, 0))
    return pygame.event.Event(event_type, pos=position, button=button)


@pytest.mark.draws_frames
class TestAWidgetPressedInTheEditorAndLetGoOfElsewhere:
    """The widget that got a press gets its release wherever it is let go of (pointer capture).

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md.
    """

    def test_the_prompt_boxs_scrollbar_stops_dragging(self, prompt_editor):
        """Let go of over the color well, the thumb no longer follows a move over the box."""
        editor = prompt_editor
        box = editor.box
        box.text = '\n'.join(f'line {number}' for number in range(40))
        editor.settle()
        thumb = box.scrollbar.get_thumb_rect()
        thumb_center = (box.rect.x + thumb.centerx, box.rect.y + thumb.centery)
        editor.run_frame(_mouse(pygame.MOUSEBUTTONDOWN, thumb_center))
        assert box.scrollbar.is_dragging
        offset = box.scroll_offset

        editor.run_frame(_mouse(pygame.MOUSEBUTTONUP, editor.scene.color_well.rect.center))
        editor.run_frame(_mouse(pygame.MOUSEMOTION, (thumb_center[0], box.rect.top + 2)))

        assert (box.scrollbar.is_dragging, box.scroll_offset) == (False, offset)

    def test_a_menu_item_lets_go_of_the_keyboard(self):
        """Pressed and let go of over the color well: the item is up, and nothing has the focus."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            new_item = next(
                sprite
                for sprite in editor.scene.all_sprites
                if isinstance(sprite, MenuItem) and sprite.name == 'New'
            )
            editor.run_frame(_mouse(pygame.MOUSEBUTTONDOWN, new_item.rect.center))
            assert new_item.is_active

            editor.run_frame(_mouse(pygame.MOUSEBUTTONUP, editor.scene.color_well.rect.center))
            editor.settle()

            assert new_item.is_active is False
            assert editor.scene.has_keyboard_focus() is False
            assert editor.scene.next_scene is None

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('widgets_let_go_of_the_focus')
    @pytest.mark.parametrize(
        ('pressed', 'let_go_over', 'scene_opened'),
        [
            ('Load', 'New', 'NewCanvasDialogScene'),
            ('Save', 'Load', 'LoadDialogScene'),
            ('New', None, 'BitmapEditorScene'),
            (None, 'Load', 'LoadDialogScene'),
            ('New', 'New', 'NewCanvasDialogScene'),
            ('Save', 'the canvas', 'BitmapEditorScene'),
        ],
    )
    def test_the_menu_chooses_the_item_let_go_of_over(self, pressed, let_go_over, scene_opened):
        """As a desktop menu does: the item under the release, none off the menu, none left held.

        ``None`` is the raspberry icon (its item has no name), whose choice opens nothing.
        """
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            items = {
                sprite.name: sprite
                for sprite in editor.scene.all_sprites
                if isinstance(sprite, MenuItem)
            }
            release_place = (
                editor.scene.canvas.rect.center
                if let_go_over == 'the canvas'
                else items[let_go_over].rect.center
            )
            editor.run_frame(_mouse(pygame.MOUSEBUTTONDOWN, items[pressed].rect.center))
            editor.run_frame(_mouse(pygame.MOUSEBUTTONUP, release_place))
            editor.settle(3)

            assert type(editor.manager.active_scene).__name__ == scene_opened
            assert [name for name, item in items.items() if item.is_active] == []

    @pytest.mark.parametrize('seed', range(8))
    def test_clicks_over_the_menus_choose_as_a_menu_does(self, seed, mocker):
        """Random presses and releases of buttons 1 to 3 over the menu, color well and canvas.

        The invariant: a choice is made exactly for a left press on the menu bar let go of over an
        item, and it is that item; once every button is up, no item is held and nothing has the
        keyboard. What a choice opens is left out (its dialog would take the later input): the
        editor's dialog openers are replaced, so the editor stays.
        """
        generator = random.Random(seed)
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            scene = editor.scene
            for opener in (
                'on_new_canvas_dialog_event',
                'on_save_dialog_event',
                'on_load_dialog_event',
            ):
                mocker.patch.object(scene, opener)
            chosen = mocker.spy(scene, 'on_menu_item_event')
            items = [sprite for sprite in scene.all_sprites if isinstance(sprite, MenuItem)]
            places = [
                *(item.rect.center for item in items),
                scene.menu_bar.rect.midright,
                scene.color_well.rect.center,
                scene.canvas.rect.center,
            ]
            expected_choices = []
            held: dict[int, tuple[int, int]] = {}
            for _ in range(MENU_INVARIANT_STEPS):
                place = generator.choice(places)
                button = generator.choice([1, 2, 3])
                if button in held:
                    pressed_at = held.pop(button)
                    if button == 1 and scene.menu_bar.rect.collidepoint(pressed_at):
                        expected_choices.extend(
                            item.name for item in items if item.rect.collidepoint(place)
                        )
                    editor.run_frame(_mouse(pygame.MOUSEBUTTONUP, place, button=button))
                else:
                    held[button] = place
                    editor.run_frame(_mouse(pygame.MOUSEBUTTONDOWN, place, button=button))
            for button in sorted(held):
                editor.run_frame(
                    _mouse(pygame.MOUSEBUTTONUP, scene.canvas.rect.center, button=button)
                )
            editor.settle(3)

            assert [
                call.kwargs['event'].menu.name for call in chosen.call_args_list
            ] == expected_choices
            assert [item.name for item in items if item.is_active] == []
            assert scene.has_keyboard_focus() is False


class _EditorEventWatcher(pygame.sprite.DirtySprite):
    """A pygame sprite taking the editor's motion, drag and release, noting what it was handed.

    ``removes`` is the sprite it takes out of the scene while handling the event named by
    ``removing_in``.
    """

    def __init__(self, *, rect: pygame.Rect, layer: int) -> None:
        super().__init__()
        self.image = pygame.Surface(rect.size)
        self.rect = rect
        self._layer = layer
        self.removes: _EditorEventWatcher | None = None
        self.removing_in: str | None = None
        self.handed: list[str] = []

    def _take(self, handler_name: str) -> None:
        self.handed.append(handler_name)
        if self.removing_in == handler_name and self.removes is not None:
            self.removes.kill()

    def on_mouse_motion_event(self, event: object) -> None:
        """Note the motion."""
        self._take('on_mouse_motion_event')

    def on_mouse_drag_event(self, event: object, trigger: object) -> None:
        """Note the drag."""
        self._take('on_mouse_drag_event')

    def on_mouse_button_up_event(self, event: object) -> None:
        """Note the release."""
        self._take('on_mouse_button_up_event')


@pytest.mark.draws_frames
@pytest.mark.parametrize(
    'handler_name', ['on_mouse_motion_event', 'on_mouse_drag_event', 'on_mouse_button_up_event']
)
def test_a_sprite_the_editor_removed_during_an_event_gets_no_more_of_it(handler_name):
    """Removed means skipped (the owner, 2026-12-28): the editor's own sprite loops follow it.

    The first watcher removes the second while it handles the event, so the second, already out
    of the scene, is not handed the rest of that same event.
    """
    with running_editor_with_posted_input(UndoingEditor) as editor:
        place = editor.empty_place()
        rect = pygame.Rect(place[0] - 3, place[1] - 3, 6, 6)
        remover = _EditorEventWatcher(rect=rect, layer=50)
        victim = _EditorEventWatcher(rect=rect.copy(), layer=51)
        remover.removes = victim
        remover.removing_in = handler_name
        editor.scene.all_sprites.add(remover, victim)
        editor.run_frame()

        editor.mouse_down(place)
        editor.move_mouse(place, buttons=(1, 0, 0))
        editor.mouse_up(place)

        assert handler_name in remover.handed
        assert not victim.alive()
        assert handler_name not in victim.handed


class _RightReleaseWatcher(pygame.sprite.DirtySprite):
    """A pygame sprite taking only the right release, which it does not take (returns False)."""

    def __init__(self, *, rect: pygame.Rect, layer: int) -> None:
        super().__init__()
        self.image = pygame.Surface(rect.size)
        self.rect = rect
        self._layer = layer
        self.removes: _RightReleaseWatcher | None = None
        self.released = 0

    def on_right_mouse_button_up_event(self, event: object) -> bool:
        """Note the release, remove the other sprite, and leave the release to the next."""
        self.released += 1
        if self.removes is not None:
            self.removes.kill()
        return False


@pytest.mark.draws_frames
def test_a_sprite_removed_by_an_earlier_right_release_handler_is_not_asked():
    """The editor asks each sprite under a right release in turn; a removed one is skipped."""
    with running_editor_with_posted_input(UndoingEditor) as editor:
        place = editor.empty_place()
        rect = pygame.Rect(place[0] - 3, place[1] - 3, 6, 6)
        remover = _RightReleaseWatcher(rect=rect, layer=50)
        victim = _RightReleaseWatcher(rect=rect.copy(), layer=51)
        remover.removes = victim
        editor.scene.all_sprites.add(remover, victim)
        editor.run_frame()

        editor.press_button(place, button=3)

        assert remover.released >= 1
        assert not victim.alive()
        assert victim.released == 0
