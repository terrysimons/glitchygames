"""Tests for BitmapEditorScene event handler methods in glitchygames/tools/bitmappy.py.

Covers menu event dispatch, keyboard handlers, mouse handlers,
controller handlers, and setup/lifecycle helpers.
"""

from types import SimpleNamespace

import pygame
import pytest
from src.apps.bitmappy.tests.film_strip_support import make_real_animated_sprite
from src.apps.bitmappy.tests.real_editor_support import open_sprite
from src.apps.bitmappy.tests.running_editor_support import (
    PAD_EDITOR_INPUT_MODE,
    UndoingEditor,
    running_editor_manager,
    running_editor_with_devices,
    running_editor_with_posted_input,
)

from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.controllers.manager import ControllerInfo, ControllerStatus
from bitmappy.controllers.modes import ControllerMode
from bitmappy.controllers.selection import ControllerSelection
from bitmappy.controllers.visual_indicators import VisualIndicators
from bitmappy.editor import BitmapEditorScene
from bitmappy.scroll_arrow import ScrollArrowSprite
from bitmappy.slider_manager import SliderManager
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import pad_button

# A stand-in controller's instance id (the manager is told about it; no real device)
INDICATOR_INSTANCE = 12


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


def _open_in_editor(editor: BitmapEditorScene, tmp_path, frame_counts: dict[str, int]) -> None:
    """Open a sprite with the given animations in the real editor, as File > Load does."""
    open_sprite(editor=editor, directory=tmp_path, frame_counts=frame_counts)


def _on_screen_part_of(rect: pygame.Rect) -> tuple[int, int]:
    """Return the center of the part of a rect on the screen (a scroll arrow sits half above it).

    Returns:
        tuple[int, int]: The position.

    """
    on_screen = rect.clip(pygame.Rect(0, 0, 800, 480))
    return on_screen.center


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# The stand-in pad's instance id; the editor gives it slot 0 when it finds it
PAD = STAND_IN_PAD.instance_id
# What a test running the real editor on the stand-in pad needs: it draws, and reads no screen
ON_STAND_INS = pytest.mark.black_frame_expected(
    reason='the controller tests inspect controller state, not the screen'
)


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


def _assigned_in_mode(editor, mode: ControllerMode):
    """Make the pad's slot (0) assigned and in a mode, as presses would leave it.

    Returns:
        The mode's strategy, the one the pad's presses reach.

    """
    scene = editor.scene
    manager = scene.multi_controller_manager
    manager.controllers[PAD].status = ControllerStatus.ACTIVE
    manager.assigned_controllers[PAD] = 0
    scene.mode_switcher.unregister_controller(0)
    scene.mode_switcher.register_controller(0, mode)
    return scene.mode_switcher.get_strategy(0)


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
    # Nothing unsaved (the canvas answers one fingerprint every time): a new canvas asks nothing
    editor._saved_content_fingerprint = editor.canvas.content_fingerprint()

    # -- Animated sprite on canvas --
    editor.canvas.animated_sprite = mocker.Mock()
    editor.canvas.animated_sprite.animation_data = {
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
    editor.current_pixel_changes_dict = {}
    editor.applying_undo_redo = False
    editor.selection_recording_paused = False

    # -- Controller handler (extracted subsystem) --
    from bitmappy.controllers.event_handler import ControllerEventHandler

    editor.controller_handler = ControllerEventHandler(editor)
    editor.mode_switcher.set_handler(editor.controller_handler)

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
    editor.all_sprites = pygame.sprite.LayeredDirty()
    # Scene's pointer capture, as Scene.__init__ starts it: no press noted, no kept release
    editor.forget_mouse_presses()
    editor._kept_event_being_delivered = None

    # -- Scene manager --
    editor.scene_manager = mocker.Mock()

    # -- Next scene --
    editor.next_scene = None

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
        mocker.patch.object(mock_editor, 'update_ai_sprite_position')
        mock_editor.on_new_file_event('16x16')
        mock_editor._reset_canvas_for_new_file.assert_called_once()
        assert mock_editor.dirty == 1

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Invalid dimensions format 'invalid': expected WxH (e.g., '32x32')",
    )
    def test_invalid_dimensions_handled(self, mock_editor, mocker):
        """Invalid dimensions don't crash, and the debug text box says the format."""
        mocker.patch.object(mock_editor, '_reset_canvas_for_new_file')
        mock_editor.debug_text = mocker.Mock(text='')
        mock_editor.on_new_file_event('invalid')
        assert mock_editor.dirty == 1
        assert 'e.g. 32x32' in mock_editor.debug_text.text
        mock_editor._reset_canvas_for_new_file.assert_not_called()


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
        mock_editor.on_slider_event(trigger)
        assert mock_editor.red_slider.value == 200

    def test_green_slider_updated(self, mock_editor, mocker):
        """Green slider value is updated by 'G' trigger."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'G'
        trigger.value = 150
        mock_editor.on_slider_event(trigger)
        assert mock_editor.green_slider.value == 150

    def test_blue_slider_updated(self, mock_editor, mocker):
        """Blue slider value is updated by 'B' trigger."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'B'
        trigger.value = 100
        mock_editor.on_slider_event(trigger)
        assert mock_editor.blue_slider.value == 100

    def test_alpha_slider_updated(self, mock_editor, mocker):
        """Alpha slider value is updated by 'A' trigger."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'A'
        trigger.value = 128
        mock_editor.on_slider_event(trigger)
        assert mock_editor.alpha_slider.value == 128

    def test_clamps_below_min(self, mock_editor, mocker):
        """Values below 0 are clamped to MIN_COLOR_VALUE."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'R'
        trigger.value = -5
        mock_editor.on_slider_event(trigger)
        assert mock_editor.red_slider.value == 0

    def test_clamps_above_max(self, mock_editor, mocker):
        """Values above 255 are clamped to MAX_COLOR_VALUE."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'R'
        trigger.value = 300
        mock_editor.on_slider_event(trigger)
        assert mock_editor.red_slider.value == 255

    def test_updates_color_well_and_canvas(self, mock_editor, mocker):
        """Slider event updates color well and canvas active color."""
        mocker.patch.object(mock_editor._slider_manager, '_update_slider_text_format')
        trigger = mocker.Mock()
        trigger.name = 'R'
        trigger.value = 200
        mock_editor.on_slider_event(trigger)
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

    @pytest.mark.draws_frames
    def test_deactivates_slider_text_boxes(self):
        """A press on the canvas ends the editing in a slider's text box."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            box = editor.scene.red_slider.text_sprite
            editor.click(box.rect.center)
            assert box.is_active is True

            editor.click(editor.canvas_point(x=5, y=5))

            assert box.is_active is False
            assert box.text == '255'

    @pytest.mark.draws_frames
    def test_starts_film_strip_drag(self, idle_editor):
        """Clicking in film strip area starts drag scrolling."""
        position = idle_editor.strip_position_off_frames_and_previews('strip_1')
        assert idle_editor.scene.film_strip_coordinator.is_mouse_in_film_strip_area(position)

        idle_editor.mouse_down(position)

        assert idle_editor.scene.is_dragging_film_strips is True
        assert idle_editor.scene.film_strip_drag_start_y == position[1]
        idle_editor.mouse_up(position)

    @pytest.mark.draws_frames
    def test_scroll_arrow_up_navigates(self, idle_editor, mocker):
        """Clicking visible up scroll arrow navigates to previous animation.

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
        (arrow,) = [
            sprite
            for sprite in scene.all_sprites
            if isinstance(sprite, ScrollArrowSprite) and sprite.direction == 'up' and sprite.visible
        ]
        previous_animation = mocker.spy(scene.canvas, 'previous_animation')

        idle_editor.click(_on_screen_part_of(arrow.rect))

        previous_animation.assert_called_once()


class TestOnLeftMouseButtonUpEvent:
    """Tests for on_left_mouse_button_up_event."""

    @pytest.mark.draws_frames
    def test_stops_film_strip_drag(self, idle_editor):
        """Mouse up stops film strip drag scrolling."""
        position = idle_editor.strip_position_off_frames_and_previews('strip_1')
        idle_editor.mouse_down(position)
        assert idle_editor.scene.is_dragging_film_strips is True

        idle_editor.mouse_up(position)

        assert idle_editor.scene.is_dragging_film_strips is False
        assert idle_editor.scene.film_strip_drag_start_y is None

    @pytest.mark.draws_frames
    def test_delegates_to_sprites(self, idle_editor, mocker):
        """Mouse up event is forwarded to the sprites the press was handed to.

        The film strip under the press gets it (``hand_press_to_sprites``), so it gets the
        release too.
        """
        strip = idle_editor.strip_sprite('strip_1')
        position = idle_editor.strip_position_off_frames_and_previews('strip_1')
        released = mocker.spy(strip, 'on_left_mouse_button_up_event')
        idle_editor.mouse_down(position)

        idle_editor.mouse_up(position)

        released.assert_called_once()
        assert released.call_args.args[0].pos == position


class TestOnLeftMouseDragEvent:
    """Tests for on_left_mouse_drag_event."""

    @pytest.mark.draws_frames
    def test_film_strip_drag_scroll(self, idle_editor, mocker):
        """Drag during film strip scroll calls handler."""
        scene = idle_editor.scene
        position = idle_editor.strip_position_off_frames_and_previews('strip_1')
        idle_editor.mouse_down(position)
        drag_scroll = mocker.spy(scene.film_strip_coordinator, 'handle_film_strip_drag_scroll')

        idle_editor.move_mouse((position[0], position[1] + 50), buttons=(1, 0, 0))

        drag_scroll.assert_called_once_with(position[1] + 50)
        idle_editor.mouse_up((position[0], position[1] + 50))

    @pytest.mark.draws_frames
    def test_canvas_drag_bypasses_sprite_iteration(self, idle_editor, mocker):
        """Drag on canvas skips expensive sprite iteration."""
        scene = idle_editor.scene
        start = idle_editor.canvas_point(x=1, y=1)
        idle_editor.mouse_down(start)
        canvas_drag = mocker.spy(scene.canvas, 'on_left_mouse_drag_event')

        idle_editor.move_mouse((100, 100), buttons=(1, 0, 0))

        canvas_drag.assert_called_once()
        assert canvas_drag.call_args.args[0].pos == (100, 100)
        idle_editor.mouse_up((100, 100))


class TestOnMouseMotionEvent:
    """Tests for on_mouse_motion_event."""

    @pytest.mark.draws_frames
    def test_updates_slider_hover_effects(self, idle_editor, mocker):
        """Mouse motion updates slider hover effects."""
        hover = mocker.spy(idle_editor.scene._slider_manager, 'update_slider_hover_effects')

        idle_editor.move_mouse((400, 300))

        hover.assert_called_once_with((400, 300))


class TestOnMouseButtonUpEvent:
    """Tests for on_mouse_button_up_event."""

    @pytest.mark.draws_frames
    def test_submits_pixel_changes(self, idle_editor, mocker):
        """The left button's release submits pixel changes."""
        position = idle_editor.empty_place()
        idle_editor.mouse_down(position)
        submit = mocker.spy(idle_editor.scene._frame_operations, 'submit_pixel_changes_if_ready')

        idle_editor.mouse_up(position)

        submit.assert_called_once()

    @pytest.mark.draws_frames
    def test_a_release_with_no_stroke_is_submitted_by_the_editor_alone(self, idle_editor, mocker):
        """A left release with no stroke in progress is submitted once, by the editor alone.

        The canvas is handed every left release (a drag let go outside it must still end), and
        ``end_stroke`` does nothing with no stroke in progress: it used to submit anyway, so every
        left release submitted twice
        (bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md).
        """
        scene = idle_editor.scene
        position = idle_editor.empty_place()
        assert not scene.canvas.rect.collidepoint(position)
        idle_editor.mouse_down(position)
        submit = mocker.spy(scene._frame_operations, 'submit_pixel_changes_if_ready')
        canvas_release = mocker.spy(scene.canvas, 'on_left_mouse_button_up_event')
        canvas_submit = mocker.spy(scene, 'submit_pixel_changes_if_ready')

        idle_editor.mouse_up(position)

        # The release reached the canvas, and only the editor's own handler submitted
        canvas_release.assert_called_once()
        canvas_submit.assert_not_called()
        submit.assert_called_once()

    @pytest.mark.draws_frames
    def test_releases_stuck_sliders(self, idle_editor):
        """The left button's release releases sliders that are in dragging state."""
        scene = idle_editor.scene
        position = idle_editor.empty_place()
        idle_editor.mouse_down(position)
        scene.red_slider.dragging = True
        scene.green_slider.dragging = True
        scene.blue_slider.dragging = True

        idle_editor.mouse_up(position)

        assert scene.red_slider.dragging is False
        assert scene.green_slider.dragging is False
        assert scene.blue_slider.dragging is False


# ===========================================================================
# 6. Keyboard Handlers
# ===========================================================================


class TestOnKeyDownEvent:
    """Tests for on_key_down_event."""

    @pytest.mark.draws_frames
    def test_debug_text_active_handles_input(self, idle_editor, mocker):
        """When debug text is active, key events route to it."""
        scene = idle_editor.scene
        scene.debug_text.is_active = True
        box_keys = mocker.spy(scene.debug_text, 'on_key_down_event')
        key_down = mocker.spy(scene, 'on_key_down_event')

        idle_editor.key_down(pygame.K_a)

        box_keys.assert_called_once()
        assert box_keys.call_args.args[0].key == pygame.K_a
        assert key_down.spy_return is None
        idle_editor.key_up(pygame.K_a)

    @pytest.mark.draws_frames
    def test_slider_text_input_handled(self, idle_editor, mocker):
        """When slider text is active, key events route to slider."""
        scene = idle_editor.scene
        box = scene.red_slider.text_sprite
        idle_editor.click(box.rect.center)
        assert box.is_active is True
        slider_text = mocker.spy(scene._slider_manager, 'handle_slider_text_input')
        key_down = mocker.spy(scene, 'on_key_down_event')

        idle_editor.press_key(pygame.K_1)

        slider_text.assert_called_once()
        assert key_down.spy_return is None

    @pytest.mark.draws_frames
    def test_film_strip_text_input_handled(self, idle_editor, mocker):
        """When film strip text is active, key events route to film strip.

        Clicking the animation's name opens its rename box, as a player opens it.
        """
        scene = idle_editor.scene
        strip = idle_editor.strip_sprite('strip_1')
        label = strip.film_strip_widget.animation_layouts['strip_1']
        idle_editor.click((strip.rect.x + label.centerx, strip.rect.y + label.centery))
        assert strip.film_strip_widget.editing_animation == 'strip_1'
        strip_text = mocker.spy(scene, '_handle_film_strip_text_input')
        key_down = mocker.spy(scene, 'on_key_down_event')

        idle_editor.press_key(pygame.K_a)

        assert strip_text.spy_return is None
        assert key_down.spy_return is None

    @pytest.mark.draws_frames
    def test_onion_skinning_toggle(self, idle_editor):
        """O key toggles onion skinning; the canvas's next update redraws it without the layer.

        O only asks for the repaint (marks the canvas): its update() makes it, once a frame.
        In the running editor that update is the frame's own, and the repaint is read on the
        screen. Frame 0 is the new canvas's (transparent, the key) and frame 1 is added from
        the film strip's tab and filled white with a Control-click.
        """
        from bitmappy import onion_skinning

        onion_manager = onion_skinning.get_onion_skinning_manager()
        idle_editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
        idle_editor.click_frame(animation='strip_1', frame=1)
        idle_editor.choose_color((255, 255, 255))
        idle_editor.key_down(pygame.K_LCTRL)
        idle_editor.click(idle_editor.canvas_point(x=0, y=0))
        idle_editor.key_up(pygame.K_LCTRL)
        idle_editor.click_frame(animation='strip_1', frame=0)
        onion_manager.toggle_frame_onion_skinning('strip_1', 1)
        # Onion skinning starts off: on here, as a first O leaves it, so this O turns it off
        onion_manager.toggle_global_onion_skinning()
        idle_editor.scene.canvas.force_redraw()
        idle_editor.settle()
        checkerboard_colors = {CHECKERBOARD_LIGHT, CHECKERBOARD_DARK}
        # Frame 0 is transparent (the key), so frame 1 shows through as an onion layer
        assert idle_editor.canvas_screen_rgb(x=5, y=5) not in checkerboard_colors

        idle_editor.press_key(pygame.K_o)
        idle_editor.settle()

        assert onion_manager.is_global_onion_skinning_enabled() is False
        # Redrawn without the onion layer: only the checkerboard remains
        assert idle_editor.canvas_screen_rgb(x=5, y=5) in checkerboard_colors

    @pytest.mark.draws_frames
    def test_ctrl_z_calls_undo(self, idle_editor, mocker):
        """Ctrl+Z triggers undo."""
        scene = idle_editor.scene
        shortcuts = mocker.spy(scene, '_handle_ctrl_key_shortcuts')
        undo = mocker.spy(scene, 'handle_undo')
        key_down = mocker.spy(scene, 'on_key_down_event')

        idle_editor.press_with_control(pygame.K_z)

        assert shortcuts.spy_return is True
        undo.assert_called_once()
        assert key_down.spy_return is None

    @pytest.mark.draws_frames
    def test_up_arrow_navigates_animation(self, idle_editor, mocker):
        """UP arrow navigates to previous animation."""
        scene = idle_editor.scene
        arrows = mocker.spy(scene, '_handle_arrow_key_navigation')
        key_down = mocker.spy(scene, 'on_key_down_event')

        idle_editor.press_key(pygame.K_UP)

        assert arrows.spy_return is True
        assert key_down.spy_return is None

    @pytest.mark.draws_frames
    def test_routes_to_canvas_when_no_special_handling(self, idle_editor, mocker):
        """Non-special keys route to canvas."""
        route = mocker.spy(idle_editor.scene, '_route_to_canvas_or_parent')

        idle_editor.press_key(pygame.K_x)

        route.assert_called_once()


class TestOnKeyUpEvent:
    """Tests for on_key_up_event."""

    @pytest.mark.draws_frames
    def test_non_ctrl_shift_arrow_passes_to_parent(self, idle_editor, mocker):
        """Non-Ctrl+Shift key releases pass to parent."""
        parent_key_up = mocker.spy(BitmapEditorScene.__bases__[0], 'on_key_up_event')
        idle_editor.key_down(pygame.K_a)

        # Should not raise
        idle_editor.key_up(pygame.K_a)

        parent_key_up.assert_called_once()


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

    def test_up_arrow_moves_the_canvas_to_the_previous_animation(self, mock_editor, mocker):
        """UP arrow is consumed and moves the canvas (the editor always has one)."""
        event = mocker.Mock()
        event.key = pygame.K_UP
        result = mock_editor._handle_arrow_key_navigation(event)
        assert result is True
        mock_editor.canvas.previous_animation.assert_called_once_with()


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
    """handle_undo takes the latest step from the one timeline (or none)."""

    def test_takes_the_latest_step_and_redraws(self, mock_editor, mocker):
        """A undo taken from the one timeline synchronizes and redraws the canvas."""
        mock_editor.undo_redo_manager.undo_latest_step.return_value = True
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_undo()

        mock_editor.undo_redo_manager.undo_latest_step.assert_called_once_with()
        synchronize.assert_called_once_with()
        mock_editor.canvas.request_redraw.assert_called_once_with()

    def test_with_nothing_taken_changes_nothing(self, mock_editor, mocker):
        """Nothing to undo: no synchronizing, no redraw."""
        mock_editor.undo_redo_manager.undo_latest_step.return_value = False
        mock_editor.undo_redo_manager.dropped_step = None
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_undo()

        synchronize.assert_not_called()
        mock_editor.canvas.request_redraw.assert_not_called()


class TestHandleRedo:
    """handle_redo takes the step undone last from the one timeline (or none)."""

    def test_takes_the_latest_step_and_redraws(self, mock_editor, mocker):
        """A redo taken from the one timeline synchronizes and redraws the canvas."""
        mock_editor.undo_redo_manager.redo_latest_step.return_value = True
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_redo()

        mock_editor.undo_redo_manager.redo_latest_step.assert_called_once_with()
        synchronize.assert_called_once_with()
        mock_editor.canvas.request_redraw.assert_called_once_with()

    def test_with_nothing_taken_changes_nothing(self, mock_editor, mocker):
        """Nothing to redo: no synchronizing, no redraw."""
        mock_editor.undo_redo_manager.redo_latest_step.return_value = False
        mock_editor.undo_redo_manager.dropped_step = None
        synchronize = mocker.patch.object(mock_editor, '_synchronize_canvas_state_after_undo')

        mock_editor.handle_redo()

        synchronize.assert_not_called()
        mock_editor.canvas.request_redraw.assert_not_called()


# ===========================================================================
# 12. Copy / Paste Frame
# ===========================================================================


class TestHandleCopyFrame:
    """Tests for FrameOperationManager.handle_copy_frame."""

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

    def test_successful_copy(self, bitmap_editor, tmp_path):
        """Successful copy stores frame data in clipboard."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        bitmap_editor.selected_animation = 'default'
        bitmap_editor.selected_frame = 0
        frame = bitmap_editor.canvas.animated_sprite.animation_data['default'][0]

        bitmap_editor._frame_operations.handle_copy_frame()

        clipboard = bitmap_editor._frame_operations._frame_clipboard
        assert clipboard is not None
        assert clipboard['width'] == 4
        assert clipboard['height'] == 4
        assert clipboard['pixels'] == frame.get_pixel_data()
        assert (clipboard['animation'], clipboard['frame']) == ('default', 0)


class TestHandlePasteFrame:
    """Tests for FrameOperationManager.handle_paste_frame."""

    def test_no_clipboard_warns(self, mock_editor):
        """Empty clipboard warns."""
        mock_editor._frame_operations._frame_clipboard = None
        mock_editor._frame_operations.handle_paste_frame()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.frame_operations',
        'Cannot paste frame: dimension mismatch (clipboard: 4x4, target: 8x8)',
    )
    def test_dimension_mismatch_warns(self):
        """Mismatched dimensions prevent paste: the 8x8 frame keeps its pixels."""
        editor = BitmapEditorScene(options={'size': '8x8'})
        frame = editor.canvas.animated_sprite.animation_data[editor.selected_animation][0]
        pixels_before = frame.get_pixel_data()
        editor._frame_operations._frame_clipboard = {
            'pixels': [(255, 0, 0)] * 16,
            'width': 4,
            'height': 4,
            'duration': 1.0,
            'animation': 'default',
            'frame': 0,
        }

        editor._frame_operations.handle_paste_frame()

        assert frame.get_pixel_data() == pixels_before
        assert frame.get_size() == (8, 8)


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
        """An editor with no film strips (built empty in __init__) returns False."""
        mock_editor.film_strips = {}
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
        """No controller info for instance_id returns early.

        It calls the handler itself: the engine drops a controller event from an instance
        that is not a device, so a posted press never arrives.
        """
        mock_editor.multi_controller_manager.get_controller_info.return_value = None
        event = mocker.Mock()
        event.instance_id = 42
        mock_editor.on_controller_button_down_event(event)
        # Should not crash

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_connected_controller_assigned(self, pad_editor):
        """Connected controller gets assigned on first press."""
        scene = pad_editor.scene
        assert scene.multi_controller_manager.controllers[PAD].status == ControllerStatus.CONNECTED

        pad_editor.controller_press(instance_id=PAD, button=pygame.CONTROLLER_BUTTON_A)

        assert 0 in scene.controller_selections
        assert scene.multi_controller_manager.assigned_controllers == {PAD: 0}

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_canvas_mode_dispatches_to_strategy(self, pad_editor, mocker):
        """Canvas mode dispatches to strategy's handle_button_down."""
        strategy = _assigned_in_mode(pad_editor, ControllerMode.CANVAS)
        button_down = mocker.spy(strategy, 'handle_button_down')

        pad_editor.controller_press(instance_id=PAD, button=pygame.CONTROLLER_BUTTON_A)

        button_down.assert_called_once_with(
            0,
            pygame.CONTROLLER_BUTTON_A,
        )

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_slider_mode_dispatches_to_strategy(self, pad_editor, mocker):
        """Slider mode dispatches to strategy's handle_button_down."""
        strategy = _assigned_in_mode(pad_editor, ControllerMode.R_SLIDER)
        button_down = mocker.spy(strategy, 'handle_button_down')

        pad_editor.controller_press(instance_id=PAD, button=pygame.CONTROLLER_BUTTON_DPAD_LEFT)

        button_down.assert_called_once_with(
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

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_no_controller_id_returns(self, pad_editor, mocker):
        """An instance with no controller id (the pad, not yet assigned) returns early."""
        button_up = mocker.spy(pad_editor.scene.controller_handler, 'on_controller_button_up_event')

        pad_editor.run_frame(
            pad_button(
                input_mode=PAD_EDITOR_INPUT_MODE,
                pad=STAND_IN_PAD,
                button=pygame.CONTROLLER_BUTTON_A,
                pressed=False,
            )
        )

        button_up.assert_called_once()

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_dispatches_to_strategy(self, pad_editor, mocker):
        """Button release dispatches to strategy's handle_button_up."""
        strategy = _assigned_in_mode(pad_editor, ControllerMode.FILM_STRIP)
        button_up = mocker.spy(strategy, 'handle_button_up')

        pad_editor.run_frame(
            pad_button(
                input_mode=PAD_EDITOR_INPUT_MODE,
                pad=STAND_IN_PAD,
                button=pygame.CONTROLLER_BUTTON_DPAD_LEFT,
                pressed=False,
            )
        )

        button_up.assert_called_once_with(
            0,
            pygame.CONTROLLER_BUTTON_DPAD_LEFT,
        )

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_a_button_release_dispatches_to_strategy(self, pad_editor, mocker):
        """A button release dispatches to strategy's handle_button_up."""
        strategy = _assigned_in_mode(pad_editor, ControllerMode.FILM_STRIP)
        button_up = mocker.spy(strategy, 'handle_button_up')

        pad_editor.run_frame(
            pad_button(
                input_mode=PAD_EDITOR_INPUT_MODE,
                pad=STAND_IN_PAD,
                button=pygame.CONTROLLER_BUTTON_A,
                pressed=False,
            )
        )

        button_up.assert_called_once_with(0, pygame.CONTROLLER_BUTTON_A)

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_no_strategy_no_crash(self, pad_editor, mocker):
        """No strategy for controller doesn't crash."""
        scene = pad_editor.scene
        _assigned_in_mode(pad_editor, ControllerMode.FILM_STRIP)
        scene.mode_switcher.unregister_controller(0)
        button_up = mocker.spy(scene.controller_handler, 'on_controller_button_up_event')

        pad_editor.run_frame(
            pad_button(
                input_mode=PAD_EDITOR_INPUT_MODE,
                pad=STAND_IN_PAD,
                button=pygame.CONTROLLER_BUTTON_A,
                pressed=False,
            )
        )

        button_up.assert_called_once()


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

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_trigger_axis_dispatches(self, pad_editor, mocker):
        """Trigger axis events dispatch to trigger handler."""
        trigger = mocker.spy(pad_editor.scene.controller_handler, '_handle_trigger_axis_motion')

        pad_editor.controller_axis(
            instance_id=PAD, axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT, value=32767
        )

        trigger.assert_called_once()
        assert trigger.call_args.args[0].axis == pygame.CONTROLLER_AXIS_TRIGGERLEFT

    @pytest.mark.draws_frames
    @ON_STAND_INS
    def test_stick_axis_returns_early(self, pad_editor, mocker):
        """Stick axis events are currently disabled and return early."""
        handler = pad_editor.scene.controller_handler
        axis_motion = mocker.spy(handler, 'on_controller_axis_motion_event')
        trigger = mocker.spy(handler, '_handle_trigger_axis_motion')

        # Should not raise
        pad_editor.controller_axis(instance_id=PAD, axis=pygame.CONTROLLER_AXIS_LEFTX, value=32767)

        axis_motion.assert_called_once()
        trigger.assert_not_called()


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

    def test_a_hidden_strip_is_not_the_film_strip_area(self, bitmap_editor, tmp_path):
        """A strip scrolled out of view is not there to drag: its rect does not count.

        With four animations the fourth strip is hidden at the place it was made, below the two
        slots, where no strip is shown.
        """
        open_sprite(
            editor=bitmap_editor,
            directory=tmp_path,
            frame_counts={'idle': 1, 'walk': 1, 'run': 1, 'jump': 1},
        )
        hidden_strip = bitmap_editor.film_strip_sprites['jump']
        assert not hidden_strip.visible
        point = hidden_strip.rect.center
        shown_rects = [
            sprite.rect for sprite in bitmap_editor.film_strip_sprites.values() if sprite.visible
        ]
        assert not any(rect.collidepoint(point) for rect in shown_rects)

        assert bitmap_editor.film_strip_coordinator.is_mouse_in_film_strip_area(point) is False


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

    def test_animation_missing_from_the_sprite_returns(self, bitmap_editor, tmp_path):
        """A current animation the canvas sprite does not have moves nothing."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 3})
        bitmap_editor.canvas.show_frame('default', 1)
        bitmap_editor.selected_frame = 1
        # The canvas names an animation the sprite does not have (as after a removal)
        bitmap_editor.canvas.current_animation = 'missing'

        bitmap_editor.film_strip_coordinator._navigate_frame(1)

        assert bitmap_editor.selected_frame == 1
        assert bitmap_editor.canvas.current_frame == 1

    def test_no_current_animation_returns(self, mock_editor):
        """No current animation returns early."""
        mock_editor.canvas.current_animation = ''
        mock_editor.film_strip_coordinator._navigate_frame(1)

    def test_navigate_forward_wraps(self, bitmap_editor, tmp_path):
        """Navigating past last frame wraps to first; the canvas and its strip follow."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        bitmap_editor.canvas.show_frame('default', 1)
        bitmap_editor.selected_frame = 1

        bitmap_editor.film_strip_coordinator._navigate_frame(1)

        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_frame == 0
        assert bitmap_editor.film_strips['default'].current_frame == 0

    def test_navigate_backward_wraps(self, bitmap_editor, tmp_path):
        """Navigating before first frame wraps to last; the canvas and its strip follow."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        assert bitmap_editor.selected_frame == 0

        bitmap_editor.film_strip_coordinator._navigate_frame(-1)

        assert bitmap_editor.selected_frame == 1
        assert bitmap_editor.canvas.current_frame == 1
        assert bitmap_editor.film_strips['default'].current_frame == 1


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

    def test_scroll_down_increments_offset(self, bitmap_editor, tmp_path):
        """Scrolling down increments offset when animations exceed visible."""
        _open_in_editor(bitmap_editor, tmp_path, {'anim1': 1, 'anim2': 1, 'anim3': 1})
        assert bitmap_editor.film_strip_scroll_offset == 0
        assert bitmap_editor.max_visible_strips == 2

        bitmap_editor.scroll_film_strips_down()

        assert bitmap_editor.film_strip_scroll_offset == 1
        shown = [name for name, strip in bitmap_editor.film_strip_sprites.items() if strip.visible]
        assert shown == ['anim2', 'anim3']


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

    def test_a_controller_with_no_mode_is_not_in_slider_mode(self, mock_editor, mocker):
        """A registered controller the mode switcher has no mode for returns False."""
        mock_editor.mode_switcher.controller_modes = {0: mocker.Mock()}
        mock_editor.mode_switcher.get_controller_mode.return_value = None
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


class TestSetCanvasPixel:
    """Tests for _set_canvas_pixel."""

    def test_sets_via_interface(self, mock_editor):
        """Sets pixel via canvas interface."""
        mock_editor.controller_handler.canvas._set_canvas_pixel(5, 5, (255, 0, 0))
        mock_editor.canvas.canvas_interface.set_pixel_at.assert_called_once_with(5, 5, (255, 0, 0))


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
        'WARNING',
        'game.tools.bitmappy',
        "Current animation 'deleted' no longer exists, switching to first",
    )
    def test_current_animation_not_found_switches(self, bitmap_editor, tmp_path):
        """Switches to first animation when current is deleted."""
        _open_in_editor(bitmap_editor, tmp_path, {'walk': 1, 'deleted': 2})
        bitmap_editor.canvas.show_frame('deleted', 1)
        bitmap_editor.canvas.animated_sprite.remove_animation('deleted')

        bitmap_editor._synchronize_canvas_state_after_undo()

        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'walk',
            0,
        )

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Current frame 5 is invalid for animation 'default' with 1 frames",
    )
    def test_invalid_frame_adjusts(self, bitmap_editor, tmp_path):
        """Invalid frame index is adjusted to last valid frame."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 6})
        bitmap_editor.canvas.show_frame('default', 5)
        # Frames 1 to 5 go, as undoing their additions takes them away
        for frame_index in (5, 4, 3, 2, 1):
            bitmap_editor.canvas.animated_sprite.remove_frame('default', frame_index)

        bitmap_editor._synchronize_canvas_state_after_undo()

        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'default',
            0,
        )

    def test_valid_state_forces_redraw(self, bitmap_editor, tmp_path):
        """Valid state redraws the canvas from the (undone) frame and updates film strips."""
        _open_in_editor(bitmap_editor, tmp_path, {'default': 2})
        canvas = bitmap_editor.canvas
        canvas.force_redraw()
        center = (canvas.pixel_width // 2, canvas.pixel_height // 2)
        drawn_before = tuple(canvas.image.get_at(center))[:3]
        # An undo changed frame 0 behind the canvas's back
        canvas.animated_sprite.animation_data['default'][0].set_pixel_data([(255, 0, 0, 255)] * 16)
        assert tuple(canvas.image.get_at(center))[:3] == drawn_before != (255, 0, 0)
        widget = bitmap_editor.film_strips['default']
        widget.force_redraw = False

        bitmap_editor._synchronize_canvas_state_after_undo()
        # The undo asks for a repaint; the canvas's update in that frame makes it
        canvas.update()

        assert tuple(canvas.image.get_at(center))[:3] == (255, 0, 0)
        assert (widget.current_animation, widget.current_frame) == ('default', 0)
        assert widget.force_redraw is True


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
        assert (
            mock_editor._slider_manager._is_slider_hovered(mock_editor.alpha_slider, (150, 115))
            is True
        )

    def test_not_hovered_returns_false(self, mock_editor):
        """Returns False when mouse is not over slider."""
        mock_editor.alpha_slider.rect = pygame.Rect(100, 100, 200, 30)
        assert (
            mock_editor._slider_manager._is_slider_hovered(mock_editor.alpha_slider, (0, 0))
            is False
        )

    def test_the_slider_edge_is_inclusive_left_and_exclusive_right(self, mock_editor):
        """A rect holds its left column and not the column one past its width."""
        mock_editor.alpha_slider.rect = pygame.Rect(100, 100, 200, 30)
        slider_manager = mock_editor._slider_manager
        assert slider_manager._is_slider_hovered(mock_editor.alpha_slider, (100, 100)) is True
        assert slider_manager._is_slider_hovered(mock_editor.alpha_slider, (300, 100)) is False


class TestIsSliderTextHovered:
    """Tests for SliderManager._is_slider_text_hovered."""

    def test_text_hovered(self, mock_editor, mocker):
        """Returns True when hovering over slider text sprite."""
        mock_editor.red_slider.text_sprite = mocker.Mock()
        mock_editor.red_slider.text_sprite.rect = pygame.Rect(100, 100, 50, 20)
        assert (
            mock_editor._slider_manager._is_slider_text_hovered(mock_editor.red_slider, (110, 110))
            is True
        )

    def test_off_the_text_box_returns_false(self, mock_editor, mocker):
        """Returns False when the mouse is beside the slider's text box."""
        mock_editor.red_slider.text_sprite = mocker.Mock()
        mock_editor.red_slider.text_sprite.rect = pygame.Rect(100, 100, 50, 20)
        assert (
            mock_editor._slider_manager._is_slider_text_hovered(mock_editor.red_slider, (150, 110))
            is False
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
        mock_editor.debug_text = mocker.Mock()
        mock_editor.cleanup()
        mock_editor._ai_integration.cleanup.assert_called_once()
        mock_editor._cleanup_voice_recognition.assert_called_once()
        mock_editor.debug_text.deactivate.assert_called_once()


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

    def test_the_submitted_changes_leave_the_collection(self, mock_editor):
        """The submitted step holds the painted pixel, and the collection is emptied."""
        change = (1, 1, (0, 0, 0), (255, 0, 0))
        mock_editor.current_pixel_changes_dict = {(1, 1): change}
        mock_editor._frame_operations.submit_pixel_changes_if_ready()
        submitted_changes = mock_editor.canvas_operation_tracker.add_frame_pixel_changes.call_args
        assert submitted_changes.args[2] == [change]
        assert mock_editor.current_pixel_changes_dict == {}

    def test_empty_no_submission(self, mock_editor):
        """Empty pixel changes don't trigger submission."""
        mock_editor.current_pixel_changes_dict = {}
        mock_editor._frame_operations.submit_pixel_changes_if_ready()
        mock_editor.canvas_operation_tracker.add_frame_pixel_changes.assert_not_called()
        mock_editor.canvas_operation_tracker.add_pixel_changes.assert_not_called()


class TestUpdateCanvasIndicators:
    """_update_canvas_indicators redraws the canvas while a controller is in canvas mode.

    The canvas draws controller "+" markers from live controller state on each redraw
    (CanvasRenderer._draw_controller_indicators_only), so the only job here is to
    trigger that redraw.
    """

    @staticmethod
    def _make_indicators(*, active=True, mode=ControllerMode.CANVAS, position_valid=True):
        """Build a real editor with one controller, and its visual indicators.

        The editor's canvas is a real AnimatedCanvasSprite of 8x8 pixels drawn 10x10 each, all
        white, so the marker of the controller at cell (3, 4) lands at a known place.

        Returns:
            tuple: (VisualIndicators, the canvas).

        """
        editor = BitmapEditorScene(options={})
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
        selection = ControllerSelection(controller_id=0, instance_id=INDICATOR_INSTANCE)
        if active:
            selection.activate()
        editor.controller_selections[0] = selection
        editor.mode_switcher.register_controller(0, mode)
        editor.mode_switcher.save_controller_position(0, (3, 4))
        position = editor.mode_switcher.get_controller_position(0)
        assert position is not None
        position.is_valid = position_valid
        editor.multi_controller_manager.controllers[INDICATOR_INSTANCE] = ControllerInfo(
            controller_id=0,
            instance_id=INDICATOR_INSTANCE,
            status=ControllerStatus.ACTIVE,
            color=(255, 0, 0),
        )
        return VisualIndicators(editor.controller_handler), canvas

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
            {'mode': ControllerMode.FILM_STRIP},
            {'position_valid': False},
        ],
        ids=['other_mode', 'invalid_position'],
    )
    def test_no_canvas_controller_means_no_redraw(self, controller_state):
        """No controller in canvas mode at a valid position: the canvas image is left alone."""
        indicators, canvas = self._make_indicators(**controller_state)
        image_before = canvas.image

        indicators._update_canvas_indicators()
        # As in the frame: a redraw asked for would happen here
        canvas.repaint_if_requested()

        assert canvas.image is image_before

    def test_an_inactive_controllers_marker_is_drawn_once_then_left_alone(self):
        """The canvas draws an inactive controller's marker too, so its first update redraws.

        The canvas redraws when the markers it would draw change (an unplugged pad's marker
        used to stay on screen); a later update with the same markers leaves the image alone,
        as nothing keeps an inactive controller's canvas redrawing.
        """
        indicators, canvas = self._make_indicators(active=False)
        image_before = canvas.image

        indicators._update_canvas_indicators()
        canvas.repaint_if_requested()
        image_with_the_marker = canvas.image
        indicators._update_canvas_indicators()
        canvas.repaint_if_requested()

        assert image_with_the_marker is not image_before
        assert tuple(image_with_the_marker.get_at((31, 41)))[:3] == (255, 0, 0)
        assert canvas.image is image_with_the_marker


# The side of the sprites TestSpritesWithOnlySomeMouseHandlers puts around an empty place
SOME_HANDLERS_SPRITE_SIZE = 4


class _MotionOnlySprite(pygame.sprite.DirtySprite):
    """A pygame sprite with one mouse handler, motion: the hit test takes it, it has no other.

    Attributes:
        center: Where it was put, the center of its square.
        calls: The handler's name, then the event's position, for each call.

    """

    def __init__(self, *, center: tuple[int, int]) -> None:
        """Make it, an opaque square around ``center``."""
        super().__init__()
        image = pygame.Surface((SOME_HANDLERS_SPRITE_SIZE, SOME_HANDLERS_SPRITE_SIZE))
        self.image = image
        self.rect = image.get_rect(center=center)
        self.center = center
        self.calls: list[tuple[str, tuple[int, int]]] = []

    def on_mouse_motion_event(self, event) -> None:
        """Note the motion."""
        self.calls.append(('on_mouse_motion_event', event.pos))


class _NoLeftDragSprite(_MotionOnlySprite):
    """A pygame sprite with each mouse handler the editor hands sprites but the left drag's."""

    def on_mouse_drag_event(self, event, trigger) -> None:
        """Note the drag."""
        self.calls.append(('on_mouse_drag_event', event.pos))

    def on_right_mouse_button_up_event(self, event) -> bool:
        """Note the right release, and leave it to the editor.

        Returns:
            bool: False, the release was not taken.

        """
        self.calls.append(('on_right_mouse_button_up_event', event.pos))
        return False

    def on_mouse_button_up_event(self, event) -> None:
        """Note the release."""
        self.calls.append(('on_mouse_button_up_event', event.pos))


class _EveryMouseHandlerSprite(_NoLeftDragSprite):
    """A pygame sprite with each mouse handler the editor hands sprites, noting each call."""

    def on_left_mouse_drag_event(self, event, trigger) -> None:
        """Note the left drag."""
        self.calls.append(('on_left_mouse_drag_event', event.pos))


class _HandlersOwnAttributeError(AttributeError):
    """The failure of a sprite's own left drag handler (a bug inside it, not a missing handler)."""


class _LeftDragRaisingSprite(_NoLeftDragSprite):
    """A pygame sprite whose own left drag handler fails with an AttributeError."""

    def on_left_mouse_drag_event(self, event, trigger) -> None:
        """Fail, as a bug in the handler would.

        Raises:
            _HandlersOwnAttributeError: Always.

        """
        raise _HandlersOwnAttributeError


def _put_under_one_place(editor: UndoingEditor, *sprites: _MotionOnlySprite) -> None:
    """Add sprites to the running editor's group, the first lowest, and check they are there."""
    editor.scene.all_sprites.add(*sprites)
    editor.settle()
    place = sprites[0].center
    assert editor.scene.sprites_at_position(pos=place) == list(sprites)


class TestSpritesWithOnlySomeMouseHandlers:
    """The editor asks each sprite under the pointer for a mouse handler before calling it.

    bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md: its right release, left
    drag, drag, release and motion called the handler on each sprite there unasked, so a sprite
    with only some of the handlers raised, or (the left drag, inside ``except AttributeError``)
    silently cut the call short for every sprite above it.
    """

    @pytest.mark.draws_frames
    def test_a_left_drag_reaches_each_sprite_past_one_without_its_handler(self, idle_editor):
        place = idle_editor.empty_place()
        no_left_drag = _NoLeftDragSprite(center=place)
        every_handler = _EveryMouseHandlerSprite(center=place)
        _put_under_one_place(idle_editor, no_left_drag, every_handler)
        dragged_to = (place[0] + 1, place[1])
        idle_editor.mouse_down(place)

        idle_editor.move_mouse(dragged_to, buttons=(1, 0, 0))

        assert ('on_left_mouse_drag_event', dragged_to) in every_handler.calls
        assert ('on_mouse_drag_event', dragged_to) in no_left_drag.calls
        idle_editor.mouse_up(dragged_to)

    @pytest.mark.draws_frames
    def test_a_drag_motion_and_release_pass_over_a_sprite_without_their_handlers(self, idle_editor):
        place = idle_editor.empty_place()
        motion_only = _MotionOnlySprite(center=place)
        every_handler = _EveryMouseHandlerSprite(center=place)
        _put_under_one_place(idle_editor, motion_only, every_handler)
        dragged_to = (place[0] + 1, place[1])

        idle_editor.mouse_down(place)
        idle_editor.move_mouse(dragged_to, buttons=(1, 0, 0))
        idle_editor.mouse_up(dragged_to)

        assert ('on_mouse_drag_event', dragged_to) in every_handler.calls
        assert ('on_left_mouse_drag_event', dragged_to) in every_handler.calls
        assert ('on_mouse_button_up_event', dragged_to) in every_handler.calls
        assert ('on_mouse_motion_event', dragged_to) in motion_only.calls

    @pytest.mark.draws_frames
    def test_a_right_release_reaches_each_sprite_past_one_without_its_handler(self, idle_editor):
        place = idle_editor.empty_place()
        motion_only = _MotionOnlySprite(center=place)
        every_handler = _EveryMouseHandlerSprite(center=place)
        _put_under_one_place(idle_editor, motion_only, every_handler)

        idle_editor.press_button(place, button=3)

        assert ('on_right_mouse_button_up_event', place) in every_handler.calls

    @pytest.mark.draws_frames
    def test_a_left_drag_handlers_own_attribute_error_reaches_the_editor(self, idle_editor):
        """A handler's own AttributeError is a bug in it: the editor neither hides nor skips it."""
        place = idle_editor.empty_place()
        _put_under_one_place(idle_editor, _LeftDragRaisingSprite(center=place))
        idle_editor.mouse_down(place)

        with pytest.raises(_HandlersOwnAttributeError):
            idle_editor.move_mouse((place[0] + 1, place[1]), buttons=(1, 0, 0))
