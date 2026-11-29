"""Tests for src/apps/bitmappy/src/bitmappy/controllers/canvas_operations.py.

The canvas delegate paints, erases, moves and jumps a controller's canvas cursor and
collects drag strokes for undo. These tests drive the real editor's handler and canvas, and
check the pixels, positions and undo records that result. Four tests of canvas paths only a
stand-in canvas reaches (a canvas without an interface, an interface that fails to read) keep
their stand-ins, pending the owner's decision (2026-11-29).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.controllers.event_handler import ControllerEventHandler
from bitmappy.controllers.manager import MultiControllerManager
from bitmappy.controllers.modes import ControllerMode, ModeSwitcher
from bitmappy.editor import BitmapEditorScene
from bitmappy.history.commands import ControllerModeCommand
from bitmappy.history.operations import (
    CanvasOperationTracker,
    ControllerPositionOperationTracker,
)
from glitchygames.sources import advance_frame_clock

if TYPE_CHECKING:
    from collections.abc import Callable

CONTROLLER_ID = 0
# The color the tests paint with, and a color the canvas reads where nothing is painted
RED = (255, 0, 0, 255)
BLANK = (255, 0, 255, 0)
# What a drag pixel without a recorded old color undoes to
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)


@pytest.fixture(autouse=True)
def fresh_controller_manager(mocker):
    """Give each test its own MultiControllerManager singleton, restoring the shared one after."""
    mocker.patch.object(MultiControllerManager, '_instance', None)


@pytest.fixture
def spies(mocker) -> SimpleNamespace:
    """Watch the canvas's redraws and the two undo trackers (the real code still runs).

    Returns:
        The spies: redraws, frame_pixel_changes and position_changes.

    """
    return SimpleNamespace(
        redraws=mocker.spy(AnimatedCanvasSprite, 'request_redraw'),
        frame_pixel_changes=mocker.spy(CanvasOperationTracker, 'add_frame_pixel_changes'),
        position_changes=mocker.spy(
            ControllerPositionOperationTracker, 'add_controller_position_change'
        ),
    )


@pytest.fixture
def make_handler(spies) -> Callable[..., tuple[ControllerEventHandler, BitmapEditorScene]]:
    """Give a builder of real editors; the spies count only what follows the build.

    Returns:
        The builder: size (pixels across, tall) and the controller's canvas position.

    """

    def build(
        *, size: tuple[int, int] = (8, 8), position: tuple[int, int] | None = (2, 2)
    ) -> tuple[ControllerEventHandler, BitmapEditorScene]:
        editor = BitmapEditorScene(options={'size': f'{size[0]}x{size[1]}'})
        red, green, blue, alpha = RED
        editor.apply_color(red=red, green=green, blue=blue, alpha=alpha)
        if position is not None:
            editor.mode_switcher.register_controller(CONTROLLER_ID, ControllerMode.CANVAS)
            editor.mode_switcher.save_controller_position(CONTROLLER_ID, position)
        for spy in vars(spies).values():
            spy.reset_mock()
        return editor.controller_handler, editor

    return build


def _calls(spy: Any) -> list[tuple[Any, ...]]:
    """Return each call's arguments after ``self``, oldest first.

    Returns:
        The arguments of each call.

    """
    return [call.args[1:] for call in spy.call_args_list]


def _painted(editor: BitmapEditorScene) -> dict[tuple[int, int], tuple[int, ...]]:
    """Return the canvas pixels that are no longer blank, by position.

    Returns:
        Each painted pixel's color.

    """
    canvas = editor.canvas
    return {
        (index % canvas.pixels_across, index // canvas.pixels_across): tuple(pixel)
        for index, pixel in enumerate(canvas.pixels)
        if tuple(pixel) != BLANK
    }


def _mode_command(editor: BitmapEditorScene, description: str) -> ControllerModeCommand:
    """Make a real undo entry to stand in an undo stack (its kind does not matter here).

    Returns:
        The command.

    """
    command = ControllerModeCommand(
        editor=editor, controller_id=CONTROLLER_ID, old_mode='canvas', new_mode='canvas'
    )
    command.description = description
    return command


# The stand-ins of the four tests awaiting the owner's decision (module docstring)
class FakeCanvasInterface:
    """A canvas interface holding pixels in a dict (missing pixels read as white)."""

    def __init__(self, *, error_on_read: Exception | None = None) -> None:
        """Start with no painted pixels; optionally raise ``error_on_read`` on every read."""
        self.painted: dict[tuple[int, int], tuple[int, ...]] = {}
        self.error_on_read = error_on_read

    def get_pixel_at(self, x: int, y: int) -> tuple[int, ...]:
        """Return the pixel's color (white when never painted).

        Returns:
            The color tuple.

        """
        if self.error_on_read is not None:
            raise self.error_on_read
        return self.painted.get((x, y), WHITE)

    def set_pixel_at(self, x: int, y: int, color: tuple[int, ...]) -> None:
        """Record the pixel's new color."""
        self.painted[x, y] = color


class InterfaceCanvas:
    """A canvas reached through a canvas interface, like AnimatedCanvasSprite."""

    def __init__(
        self,
        *,
        pixels_across: int = 8,
        pixels_tall: int = 8,
        pixel_width: int = 1,
    ) -> None:
        """Make a canvas of the given pixel size, each pixel drawn ``pixel_width`` wide.

        As on AnimatedCanvasSprite, ``width``/``height`` are the on-screen size (pixel count
        times ``pixel_width``) and ``pixels_across``/``pixels_tall`` the pixel count.
        """
        self.canvas_interface = FakeCanvasInterface()
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall
        self.width = pixels_across * pixel_width
        self.height = pixels_tall * pixel_width
        self.current_animation: str | None = 'idle'
        self.current_frame: int | None = 0
        self.redraw_count = 0

    def request_redraw(self) -> None:
        """Count repaint requests (the canvas repaints them once in its frame)."""
        self.redraw_count += 1


class PixelListCanvas:
    """A canvas without a canvas interface: a flat pixel list with dirty flags."""

    def __init__(self, *, pixels_across: int = 4, pixels_tall: int = 4) -> None:
        """Make a white canvas of the given pixel size."""
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall
        self.pixels: list[tuple[int, ...]] = [WHITE] * (pixels_across * pixels_tall)
        self.dirty = 0


class StandInEditor:
    """The parts of the editor the canvas delegate reads."""

    def __init__(self, *, canvas: Any) -> None:
        """Make an editor with the given canvas and RED as the current color."""
        self.canvas = canvas
        self.mode_switcher = ModeSwitcher()
        self.multi_controller_manager = MultiControllerManager()
        self.controller_selections: dict[int, Any] = {}
        self.current_color: tuple[int, ...] = RED
        self.current_pixel_changes: list[Any] = []

    def get_current_color(self) -> tuple[int, ...]:
        """Return the color picker's color.

        Returns:
            The current color.

        """
        return self.current_color


def _make_stand_in_handler(*, canvas: Any, position: tuple[int, int] | None = (2, 2)):
    """Build a handler over a stand-in editor with one canvas-mode controller at ``position``.

    Args:
        canvas: The editor's canvas (an InterfaceCanvas when None).
        position: The controller's canvas position, or None to leave it unregistered.

    Returns:
        The (handler, editor) pair.

    """
    editor = StandInEditor(canvas=canvas)
    handler = ControllerEventHandler(editor=editor)  # type: ignore[arg-type]
    if position is not None:
        editor.mode_switcher.register_controller(CONTROLLER_ID, ControllerMode.CANVAS)
        editor.mode_switcher.save_controller_position(CONTROLLER_ID, position)
    return handler, editor


def _start_drag(handler: ControllerEventHandler, *, active: bool = True) -> dict[str, Any]:
    """Give the controller a drag record, as the A button does.

    Returns:
        The drag record.

    """
    drag_info: dict[str, Any] = {'active': active, 'pixels_drawn': [], 'start_time': 0.0}
    handler.controller_drags[CONTROLLER_ID] = drag_info
    return drag_info


def _position_of(editor: BitmapEditorScene) -> tuple[int, int]:
    """Return the controller's saved canvas position.

    Returns:
        The (x, y) position.

    """
    position = editor.mode_switcher.get_controller_position(CONTROLLER_ID)
    assert position is not None
    return position.position


class TestHandleControllerDragEnd:
    """Ending a drag submits its pixels for undo."""

    def test_without_a_drag_record_nothing_happens(self, make_handler, spies):
        """A controller that never started a drag submits nothing."""
        handler, _editor = make_handler()

        handler.canvas.handle_controller_drag_end(CONTROLLER_ID)

        assert _calls(spies.frame_pixel_changes) == []

    def test_an_inactive_drag_is_left_alone(self, make_handler, spies):
        """A drag that already ended is not ended again."""
        handler, _editor = make_handler()
        drag_info = _start_drag(handler, active=False)

        handler.canvas.handle_controller_drag_end(CONTROLLER_ID)

        assert 'end_time' not in drag_info
        assert _calls(spies.frame_pixel_changes) == []

    def test_a_drag_without_pixels_ends_and_submits_nothing(self, make_handler, spies):
        """An empty drag is marked ended with its end position, and nothing is submitted."""
        handler, _editor = make_handler(position=(3, 4))
        drag_info = _start_drag(handler)

        handler.canvas.handle_controller_drag_end(CONTROLLER_ID)

        assert drag_info['active'] is False
        assert drag_info['end_position'].position == (3, 4)
        assert _calls(spies.frame_pixel_changes) == []

    def test_a_drag_submits_its_pixels_for_the_current_frame(self, make_handler, spies):
        """The drawn pixels become one frame-specific undo submission."""
        handler, _editor = make_handler()
        drag_info = _start_drag(handler)
        drag_info['pixels_drawn'].append({'position': (1, 2), 'color': RED, 'old_color': WHITE})
        drag_info['pixels_drawn'].append({'position': (2, 2), 'color': RED})

        handler.canvas.handle_controller_drag_end(CONTROLLER_ID)

        assert _calls(spies.frame_pixel_changes) == [
            ('strip_1', 0, [(1, 2, WHITE, RED), (2, 2, BLACK, RED)]),
        ]


class TestCollectDragPixelChanges:
    """Collecting a drag's pixels merges the pending A-press pixel into one undo step."""

    def test_pending_pixels_come_first_and_their_undo_entry_is_removed(self, make_handler):
        """The A-press pixel is absorbed, cleared, and its separate undo entry popped."""
        handler, editor = make_handler()
        earlier_operation = _mode_command(editor, 'earlier')
        single_pixel_operation = _mode_command(editor, 'A press')
        editor.undo_redo_manager.undo_stack = [earlier_operation, single_pixel_operation]
        editor.current_pixel_changes = [(0, 0, WHITE, RED)]
        drag_info = {'pixels_drawn': [{'position': (1, 0), 'color': RED, 'old_color': WHITE}]}

        pixel_changes = handler.canvas._collect_drag_pixel_changes(CONTROLLER_ID, drag_info)

        assert pixel_changes == [(0, 0, WHITE, RED), (1, 0, WHITE, RED)]
        assert editor.current_pixel_changes == []
        assert editor.undo_redo_manager.undo_stack == [earlier_operation]

    def test_pending_pixels_with_an_empty_undo_stack(self, make_handler):
        """Pending pixels are absorbed even when there is no undo entry to remove."""
        handler, editor = make_handler()
        editor.current_pixel_changes = [(0, 0, WHITE, RED)]

        pixel_changes = handler.canvas._collect_drag_pixel_changes(
            CONTROLLER_ID,
            {'pixels_drawn': []},
        )

        assert pixel_changes == [(0, 0, WHITE, RED)]
        assert editor.undo_redo_manager.undo_stack == []

    def test_without_pending_pixels_the_undo_stack_is_kept(self, make_handler):
        """With no pending pixel nothing is popped from the undo stack."""
        handler, editor = make_handler()
        operation = _mode_command(editor, 'kept')
        editor.undo_redo_manager.undo_stack = [operation]

        pixel_changes = handler.canvas._collect_drag_pixel_changes(
            CONTROLLER_ID,
            {'pixels_drawn': [{'position': (1, 1), 'color': RED, 'old_color': WHITE}]},
        )

        assert pixel_changes == [(1, 1, WHITE, RED)]
        assert editor.undo_redo_manager.undo_stack == [operation]


class TestSubmitDragPixelChanges:
    """Submitting pixel changes picks frame-specific or global undo tracking."""

    def test_no_changes_submits_nothing(self, make_handler, spies):
        """An empty change list is not submitted."""
        handler, _editor = make_handler()

        handler.canvas._submit_drag_pixel_changes(CONTROLLER_ID, [])

        assert _calls(spies.frame_pixel_changes) == []


class TestCanvasPaintAtControllerPosition:
    """Painting at the controller's position."""

    def test_an_unregistered_controller_paints_nothing(self, make_handler):
        """A controller without a canvas position paints nothing."""
        handler, editor = make_handler(position=None)

        handler.canvas.canvas_paint_at_controller_position(CONTROLLER_ID)

        assert _painted(editor) == {}

    def test_an_invalid_position_paints_nothing(self, make_handler):
        """A position marked invalid paints nothing."""
        handler, editor = make_handler()
        position = editor.mode_switcher.get_controller_position(CONTROLLER_ID)
        assert position is not None
        position.is_valid = False

        handler.canvas.canvas_paint_at_controller_position(CONTROLLER_ID)

        assert _painted(editor) == {}

    def test_paints_and_tracks_the_old_color_in_the_drag(self, make_handler):
        """The pixel is painted and the drag remembers its old color for undo."""
        handler, editor = make_handler(position=(2, 3))
        drag_info = _start_drag(handler)

        handler.canvas.canvas_paint_at_controller_position(CONTROLLER_ID)

        assert _painted(editor) == {(2, 3): RED}
        assert len(drag_info['pixels_drawn']) == 1
        assert drag_info['pixels_drawn'][0]['position'] == (2, 3)
        assert drag_info['pixels_drawn'][0]['color'] == RED
        assert drag_info['pixels_drawn'][0]['old_color'] == BLANK

    def test_a_pixel_already_in_the_color_is_not_repainted(self, make_handler):
        """Debouncing: a pixel already in the current color is skipped."""
        handler, editor = make_handler(position=(2, 3))
        editor.canvas.canvas_interface.set_pixel_at(2, 3, RED)
        drag_info = _start_drag(handler)

        handler.canvas.canvas_paint_at_controller_position(CONTROLLER_ID)

        assert drag_info['pixels_drawn'] == []

    def test_force_repaints_a_pixel_already_in_the_color(self, make_handler):
        """``force=True`` paints and tracks even a pixel already in the color."""
        handler, editor = make_handler(position=(2, 3))
        editor.canvas.canvas_interface.set_pixel_at(2, 3, RED)
        drag_info = _start_drag(handler)

        handler.canvas.canvas_paint_at_controller_position(CONTROLLER_ID, force=True)

        assert drag_info['pixels_drawn'][0]['old_color'] == RED

    def test_paints_a_pixel_list_canvas(self):
        """A canvas without an interface has its pixel list updated and marked dirty."""
        canvas = PixelListCanvas()
        handler, _editor = _make_stand_in_handler(canvas=canvas, position=(1, 2))

        handler.canvas.canvas_paint_at_controller_position(CONTROLLER_ID)

        pixel_index = 2 * canvas.pixels_across + 1
        assert canvas.pixels[pixel_index] == RED
        assert canvas.dirty == 1


class TestCanvasPixelAccess:
    """Reading and writing single pixels through either canvas kind."""

    @pytest.mark.parametrize('error_type', [IndexError, AttributeError, TypeError])
    def test_an_interface_read_error_reads_as_black(self, error_type):
        """A canvas interface that fails to read gives black instead of raising."""
        canvas = InterfaceCanvas()
        canvas.canvas_interface = FakeCanvasInterface(error_on_read=error_type())
        handler, _editor = _make_stand_in_handler(canvas=canvas)

        assert handler.canvas._get_canvas_pixel_color(0, 0) == BLACK

    def test_a_pixel_list_read_inside_and_outside_the_canvas(self):
        """A pixel list canvas gives the pixel inside its bounds and None outside."""
        canvas = PixelListCanvas()
        canvas.pixels[canvas.pixels_across + 2] = RED
        handler, _editor = _make_stand_in_handler(canvas=canvas)

        assert handler.canvas._get_canvas_pixel_color(2, 1) == RED
        assert handler.canvas._get_canvas_pixel_color(canvas.pixels_across, 0) is None
        assert handler.canvas._get_canvas_pixel_color(0, -1) is None

    def test_a_pixel_list_write_outside_the_canvas_is_ignored(self):
        """Writing outside a pixel list canvas changes nothing."""
        canvas = PixelListCanvas()
        handler, _editor = _make_stand_in_handler(canvas=canvas)

        handler.canvas._set_canvas_pixel(canvas.pixels_across, 0, RED)

        assert RED not in canvas.pixels
        assert canvas.dirty == 0


class TestTrackControllerDragPixel:
    """Only an active drag records painted pixels."""

    def test_an_inactive_drag_records_nothing(self, make_handler):
        """A drag that is not active records no pixels."""
        handler, _editor = make_handler()
        drag_info = _start_drag(handler, active=False)

        handler.canvas._track_controller_drag_pixel(CONTROLLER_ID, (0, 0), RED, WHITE)

        assert drag_info['pixels_drawn'] == []

    def test_without_a_drag_record_nothing_is_recorded(self, make_handler):
        """A controller with no drag record does not get one."""
        handler, _editor = make_handler()

        handler.canvas._track_controller_drag_pixel(CONTROLLER_ID, (0, 0), RED, WHITE)

        assert handler.controller_drags == {}


class TestCanvasMoveCursor:
    """Moving the canvas cursor clamps, records undo, and paints during a drag."""

    def test_moves_and_records_the_position_change(self, make_handler, spies):
        """A move updates the position and records it for undo with the mode."""
        handler, editor = make_handler(position=(2, 2))

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, -1)

        assert _position_of(editor) == (3, 1)
        assert _calls(spies.position_changes) == [
            (CONTROLLER_ID, (2, 2), (3, 1), 'canvas', 'canvas'),
        ]

    def test_clamps_to_the_canvas(self, make_handler, spies):
        """A move past the edge stops at the last pixel."""
        handler, editor = make_handler(position=(7, 0))

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 5, -5)

        assert _position_of(editor) == (7, 0)
        assert _calls(spies.position_changes) == []

    def test_clamps_to_the_pixel_count_not_the_screen_size(self, make_handler):
        """An 8x8 canvas drawn at 16x clamps the cursor to pixel 7, not 127 (BUGS.md #97)."""
        handler, editor = make_handler(size=(8, 8), position=(6, 1))
        canvas = editor.canvas

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 50, 50)

        assert canvas.width > canvas.pixels_across
        assert _position_of(editor) == (7, 7)

    def test_an_unregistered_controller_starts_at_the_origin(self, make_handler, spies):
        """A controller with no position is treated as at (0, 0) and records nothing."""
        handler, editor = make_handler(position=None)

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, 1)

        assert editor.mode_switcher.get_controller_position(CONTROLLER_ID) is None
        assert _calls(spies.position_changes) == []

    def test_no_undo_record_while_applying_undo(self, make_handler, spies):
        """A move made by undo/redo itself is not recorded again."""
        handler, editor = make_handler(position=(2, 2))
        # The editor's flag, which undo and redo set (BUGS.md #178 item 22)
        editor.applying_undo_redo = True

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, 0)

        assert _position_of(editor) == (3, 2)
        assert _calls(spies.position_changes) == []

    def test_no_undo_record_during_continuous_movement(self, make_handler, spies):
        """Steps of a held D-pad are recorded once, when it is released, not here."""
        handler, _editor = make_handler(position=(2, 2))
        handler.canvas_continuous_movements[CONTROLLER_ID] = {}

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, 0)

        assert _calls(spies.position_changes) == []

    def test_no_undo_record_during_slider_adjustment(self, make_handler, spies):
        """A controller adjusting a slider counts as in continuous movement too."""
        handler, _editor = make_handler(position=(2, 2))
        handler.slider_continuous_adjustments[CONTROLLER_ID] = {}

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, 0)

        assert _calls(spies.position_changes) == []

    def test_an_active_drag_paints_the_new_position(self, make_handler):
        """Moving during a drag paints the pixel moved onto."""
        handler, editor = make_handler(position=(2, 2))
        drag_info = _start_drag(handler)

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, 0)

        assert _painted(editor) == {(3, 2): RED}
        assert [pixel['position'] for pixel in drag_info['pixels_drawn']] == [(3, 2)]

    def test_an_inactive_drag_does_not_paint(self, make_handler):
        """Moving after a drag ended paints nothing."""
        handler, editor = make_handler(position=(2, 2))
        _start_drag(handler, active=False)

        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, 0)

        assert _painted(editor) == {}


class TestContinuousCanvasMovement:
    """Holding the D-pad moves the cursor with acceleration."""

    def test_start_moves_once_and_records_the_movement(self, make_handler):
        """Starting moves immediately and remembers where the movement began."""
        handler, editor = make_handler(position=(2, 2))

        handler.canvas.start_canvas_continuous_movement(CONTROLLER_ID, 1, 0)

        assert _position_of(editor) == (3, 2)
        movement_data = handler.canvas_continuous_movements[CONTROLLER_ID]
        assert (movement_data['dx'], movement_data['dy']) == (1, 0)
        assert (movement_data['start_x'], movement_data['start_y']) == (3, 2)
        assert movement_data['acceleration_level'] == 0

    def test_start_for_an_unregistered_controller_begins_at_the_origin(self, make_handler):
        """A controller without a position starts its movement at (0, 0)."""
        handler, _editor = make_handler(position=None)

        handler.canvas.start_canvas_continuous_movement(CONTROLLER_ID, 0, 1)

        movement_data = handler.canvas_continuous_movements[CONTROLLER_ID]
        assert (movement_data['start_x'], movement_data['start_y']) == (0, 0)

    def test_stop_records_one_undo_step_for_the_whole_movement(self, make_handler, spies):
        """Stopping records the move from the start to the final position."""
        handler, _editor = make_handler(position=(2, 2))
        handler.canvas_continuous_movements[CONTROLLER_ID] = {'start_x': 0, 'start_y': 2}

        handler.canvas.stop_canvas_continuous_movement(CONTROLLER_ID)

        assert CONTROLLER_ID not in handler.canvas_continuous_movements
        assert _calls(spies.position_changes) == [
            (CONTROLLER_ID, (0, 2), (2, 2), 'canvas', 'canvas'),
        ]

    def test_stop_without_a_change_records_nothing(self, make_handler, spies):
        """A movement that ended where it started records no undo step."""
        handler, _editor = make_handler(position=(2, 2))
        handler.canvas_continuous_movements[CONTROLLER_ID] = {'start_x': 2, 'start_y': 2}

        handler.canvas.stop_canvas_continuous_movement(CONTROLLER_ID)

        assert CONTROLLER_ID not in handler.canvas_continuous_movements
        assert _calls(spies.position_changes) == []

    def test_stop_for_an_unregistered_controller_records_the_origin(self, make_handler, spies):
        """A controller whose position is gone counts as ending at (0, 0)."""
        handler, _editor = make_handler(position=None)
        handler.canvas_continuous_movements[CONTROLLER_ID] = {'start_x': 3, 'start_y': 3}

        handler.canvas.stop_canvas_continuous_movement(CONTROLLER_ID)

        assert _calls(spies.position_changes) == [
            (CONTROLLER_ID, (3, 3), (0, 0), None, None),
        ]

    def test_stop_without_a_movement_does_nothing(self, make_handler, spies):
        """Stopping a controller that is not moving records nothing."""
        handler, _editor = make_handler(position=(2, 2))

        handler.canvas.stop_canvas_continuous_movement(CONTROLLER_ID)

        assert _calls(spies.position_changes) == []

    def test_update_waits_for_the_interval(self, make_handler):
        """Before the first interval (0.15 s at level 0) the cursor does not move."""
        handler, editor = make_handler(position=(2, 2))
        handler.canvas.start_canvas_continuous_movement(CONTROLLER_ID, 1, 0)
        advance_frame_clock(seconds=0.1)

        handler.canvas.update_canvas_continuous_movements()

        assert _position_of(editor) == (3, 2)

    @pytest.mark.parametrize(
        ('held_seconds', 'expected_level', 'expected_step'),
        [(0.2, 0, 1), (1.0, 1, 2), (2.0, 2, 4), (3.0, 3, 8)],
    )
    def test_update_accelerates_the_longer_the_dpad_is_held(
        self,
        make_handler,
        held_seconds,
        expected_level,
        expected_step,
    ):
        """Each acceleration level doubles the step, capped at 8 pixels."""
        handler, editor = make_handler(size=(64, 64), position=(10, 10))
        canvas = editor.canvas
        handler.canvas.start_canvas_continuous_movement(CONTROLLER_ID, 1, 0)
        advance_frame_clock(seconds=held_seconds)

        handler.canvas.update_canvas_continuous_movements()

        movement_data = handler.canvas_continuous_movements[CONTROLLER_ID]
        assert movement_data['acceleration_level'] == expected_level
        assert _position_of(editor) == (11 + expected_step, 10)

    def test_update_paints_during_a_drag(self, make_handler):
        """A held D-pad with an active drag paints the pixels moved onto."""
        handler, editor = make_handler(position=(2, 2))
        handler.canvas.start_canvas_continuous_movement(CONTROLLER_ID, 0, 1)
        drag_info = _start_drag(handler)
        advance_frame_clock(seconds=0.2)

        handler.canvas.update_canvas_continuous_movements()

        assert _position_of(editor) == (2, 4)
        assert _painted(editor) == {(2, 4): RED}
        assert [pixel['position'] for pixel in drag_info['pixels_drawn']] == [(2, 4)]


class TestCanvasPaintLines:
    """Shoulder + A paints an 8-pixel line and moves the cursor past it."""

    def test_horizontal_line_to_the_right(self, make_handler, spies):
        """A positive distance paints rightwards and ends one past the line."""
        handler, editor = make_handler(size=(16, 16), position=(2, 3))
        canvas = editor.canvas
        drag_info = _start_drag(handler)

        handler.canvas.canvas_paint_horizontal_line(CONTROLLER_ID, 4)

        assert sorted(_painted(editor)) == [(2, 3), (3, 3), (4, 3), (5, 3)]
        assert len(drag_info['pixels_drawn']) == 4
        assert spies.redraws.call_count == 1
        assert _position_of(editor) == (6, 3)

    def test_horizontal_line_to_the_left_is_clamped(self, make_handler):
        """A line past the left edge repaints the edge pixel and stops at column 0."""
        handler, editor = make_handler(size=(16, 16), position=(1, 3))
        canvas = editor.canvas

        drag_info = _start_drag(handler)

        handler.canvas.canvas_paint_horizontal_line(CONTROLLER_ID, -4)

        assert sorted(_painted(editor)) == [(0, 3), (1, 3)]
        # The edge pixel is painted once: after that it is already the color (#155.5)
        assert [pixel['position'] for pixel in drag_info['pixels_drawn']] == [(1, 3), (0, 3)]
        assert _position_of(editor) == (0, 3)

    def test_vertical_line_down(self, make_handler, spies):
        """A positive distance paints downwards and ends one past the line."""
        handler, editor = make_handler(size=(16, 16), position=(2, 3))
        canvas = editor.canvas

        handler.canvas.canvas_paint_vertical_line(CONTROLLER_ID, 3)

        assert sorted(_painted(editor)) == [(2, 3), (2, 4), (2, 5)]
        assert spies.redraws.call_count == 1
        assert _position_of(editor) == (2, 6)

    def test_vertical_line_up_is_clamped(self, make_handler):
        """A line past the top edge stops at row 0."""
        handler, editor = make_handler(size=(16, 16), position=(2, 1))
        canvas = editor.canvas

        drag_info = _start_drag(handler)

        handler.canvas.canvas_paint_vertical_line(CONTROLLER_ID, -8)

        assert sorted(_painted(editor)) == [(2, 0), (2, 1)]
        assert [pixel['position'] for pixel in drag_info['pixels_drawn']] == [(2, 1), (2, 0)]
        assert _position_of(editor) == (2, 0)

    def test_a_line_over_pixels_already_that_color_tracks_only_the_changed_ones(self, make_handler):
        """A line skips pixels that already have the color: nothing to paint or undo (#155.5)."""
        handler, editor = make_handler(size=(16, 16), position=(2, 3))
        canvas = editor.canvas
        drag_info = _start_drag(handler)
        handler.canvas.canvas_paint_horizontal_line(CONTROLLER_ID, 2)
        editor.mode_switcher.save_controller_position(CONTROLLER_ID, (2, 3))

        handler.canvas.canvas_paint_horizontal_line(CONTROLLER_ID, 4)

        assert [pixel['position'] for pixel in drag_info['pixels_drawn']] == [
            (2, 3),
            (3, 3),
            (4, 3),
            (5, 3),
        ]

    def test_lines_clamp_at_the_far_edges(self, make_handler):
        """Lines past the right and bottom edges stop at the last pixel."""
        handler, editor = make_handler(size=(4, 4), position=(2, 2))
        canvas = editor.canvas

        handler.canvas.canvas_paint_horizontal_line(CONTROLLER_ID, 8)
        assert _position_of(editor) == (3, 2)

        handler.canvas.canvas_paint_vertical_line(CONTROLLER_ID, 8)
        assert _position_of(editor) == (3, 3)
        assert sorted(_painted(editor)) == [(2, 2), (3, 2), (3, 3)]

    @pytest.mark.parametrize(
        'line_method', ['canvas_paint_horizontal_line', 'canvas_paint_vertical_line']
    )
    def test_an_unregistered_controller_paints_no_line(self, make_handler, spies, line_method):
        """A controller without a canvas position paints nothing."""
        handler, editor = make_handler(position=None)

        getattr(handler.canvas, line_method)(CONTROLLER_ID, 8)

        assert _painted(editor) == {}
        assert spies.redraws.call_count == 0


class TestCanvasJumps:
    """Shoulder buttons alone jump 8 pixels without painting."""

    def test_horizontal_jump_is_clamped(self, make_handler):
        """A jump past the right edge lands on the last column."""
        handler, editor = make_handler(position=(2, 2))

        handler.canvas.canvas_jump_horizontal(CONTROLLER_ID, 8)

        assert _position_of(editor) == (7, 2)
        assert _painted(editor) == {}

    def test_vertical_jump_is_clamped(self, make_handler):
        """A jump past the top edge lands on row 0."""
        handler, editor = make_handler(position=(2, 2))

        handler.canvas.canvas_jump_vertical(CONTROLLER_ID, -8)

        assert _position_of(editor) == (2, 0)

    @pytest.mark.parametrize('jump_method', ['canvas_jump_horizontal', 'canvas_jump_vertical'])
    def test_an_invalid_position_does_not_jump(self, make_handler, jump_method):
        """A position marked invalid stays where it is."""
        handler, editor = make_handler(position=(2, 2))
        position = editor.mode_switcher.get_controller_position(CONTROLLER_ID)
        assert position is not None
        position.is_valid = False

        getattr(handler.canvas, jump_method)(CONTROLLER_ID, 8)

        assert position.position == (2, 2)


class TestControllerPaintColorInTheRealEditor:
    """Controller painting uses the same RGBA color as mouse painting, in the real editor."""

    @staticmethod
    def _editor_with_half_transparent_red():
        """Build a real editor whose sliders pick (255, 0, 0, 128), with a canvas controller.

        Returns:
            The editor, with controller CONTROLLER_ID in canvas mode at (2, 2).

        """
        from bitmappy.editor import BitmapEditorScene
        from glitchygames import events

        editor = BitmapEditorScene(options={})
        for channel_name, channel_value in (('R', 255), ('G', 0), ('B', 0), ('A', 128)):
            editor.on_slider_event(
                event=events.HashableEvent(0),
                trigger=events.HashableEvent(0, name=channel_name, value=channel_value),
            )
        editor.mode_switcher.register_controller(CONTROLLER_ID, ControllerMode.CANVAS)
        editor.mode_switcher.save_controller_position(CONTROLLER_ID, (2, 2))
        return editor

    def test_controller_paints_the_alpha_the_mouse_paints(self):
        """A controller-painted pixel carries the alpha slider's value, like canvas.active_color.

        The controller used to paint the RGB slider values only, so its pixels were opaque.
        """
        editor = self._editor_with_half_transparent_red()

        editor.controller_handler.canvas_paint_at_controller_position(CONTROLLER_ID)

        assert editor.canvas.active_color == (255, 0, 0, 128)
        assert editor.canvas.canvas_interface.get_pixel_at(2, 2) == (255, 0, 0, 128)

    def test_controller_lines_paint_the_alpha_too(self):
        """Horizontal and vertical controller lines paint the RGBA color as well."""
        editor = self._editor_with_half_transparent_red()
        _start_drag(editor.controller_handler)

        editor.controller_handler.canvas.canvas_paint_horizontal_line(CONTROLLER_ID, 2)
        editor.controller_handler.canvas.canvas_paint_vertical_line(CONTROLLER_ID, 2)

        # The horizontal line paints (2, 2) and (3, 2) and leaves the cursor at (4, 2), where
        # the vertical line paints (4, 2) and (4, 3)
        canvas_interface = editor.canvas.canvas_interface
        for painted_position in ((2, 2), (3, 2), (4, 2), (4, 3)):
            assert canvas_interface.get_pixel_at(*painted_position) == (255, 0, 0, 128)

    def test_painting_a_pixel_already_that_color_is_skipped(self):
        """A second paint of the same pixel records nothing more for undo.

        The debounce compared the RGBA pixel with the RGB slider color, so it never matched
        and every repeat paint was tracked again.
        """
        editor = self._editor_with_half_transparent_red()
        drag_info = _start_drag(editor.controller_handler)

        editor.controller_handler.canvas_paint_at_controller_position(CONTROLLER_ID)
        editor.controller_handler.canvas_paint_at_controller_position(CONTROLLER_ID)

        assert len(drag_info['pixels_drawn']) == 1


# A stand-in controller's instance id (no real device: the manager is told about it)
DRAG_INSTANCE = 12


def _press_on_the_real_editor(editor, button: int, *, down: bool = True) -> None:
    """Press or release a controller button through the real editor's handler."""
    import pygame

    from glitchygames.events import ControllerButtonEvent

    handler = editor.controller_handler
    if down:
        handler.on_controller_button_down_event(
            ControllerButtonEvent(
                pygame.CONTROLLERBUTTONDOWN, instance_id=DRAG_INSTANCE, button=button
            )
        )
    else:
        handler.on_controller_button_up_event(
            ControllerButtonEvent(
                pygame.CONTROLLERBUTTONUP, instance_id=DRAG_INSTANCE, button=button
            )
        )


class TestAControllerDragIsOneUndoStep:
    """A controller's A-button drag on the canvas is one undo step, and leaves nothing pending.

    The canvas interface looked for the drags on the editor (parent_scene.controller_drags), where
    nothing puts them: they live on its controller handler. So it recorded the drag's pixels as
    if they were the mouse's and left them pending, and the next submit made a second, duplicate
    step (a Ctrl+Z that changed nothing).
    """

    @staticmethod
    def _drag_three_pixels(editor) -> list:
        import pygame

        from bitmappy.controllers.manager import ControllerInfo, ControllerStatus

        manager = editor.multi_controller_manager
        manager.controllers[DRAG_INSTANCE] = ControllerInfo(
            controller_id=0, instance_id=DRAG_INSTANCE, status=ControllerStatus.CONNECTED
        )
        manager.last_scan_time = 0.0
        _press_on_the_real_editor(editor, pygame.CONTROLLER_BUTTON_B)
        _press_on_the_real_editor(editor, pygame.CONTROLLER_BUTTON_B, down=False)
        editor.mode_switcher.register_controller(0, ControllerMode.CANVAS)
        editor.mode_switcher.save_controller_position(0, (0, 0))
        editor.apply_color(red=255, green=0, blue=0, alpha=255)
        before = [tuple(pixel) for pixel in editor.canvas.pixels[:3]]

        _press_on_the_real_editor(editor, pygame.CONTROLLER_BUTTON_A)
        for _ in range(2):
            editor.controller_handler.canvas._canvas_move_cursor(0, 1, 0)
        _press_on_the_real_editor(editor, pygame.CONTROLLER_BUTTON_A, down=False)
        assert [tuple(pixel)[:3] for pixel in editor.canvas.pixels[:3]] == [(255, 0, 0)] * 3
        return before

    def test_nothing_is_left_pending_after_the_drag(self, bitmap_editor):
        self._drag_three_pixels(bitmap_editor)

        assert bitmap_editor.current_pixel_changes_dict == {}

    def test_one_undo_takes_the_drag_back_and_no_duplicate_step_follows(self, bitmap_editor):
        before = self._drag_three_pixels(bitmap_editor)
        # What the next mouse stroke's release does: submit whatever is pending
        bitmap_editor._submit_pixel_changes_if_ready()
        frame = bitmap_editor.canvas.animated_sprite.animation_data[
            bitmap_editor.canvas.current_animation
        ][bitmap_editor.canvas.current_frame]

        assert len(bitmap_editor.undo_redo_manager.frame_undo_stacks[frame]) == 1
        bitmap_editor.handle_undo()
        assert [tuple(pixel) for pixel in bitmap_editor.canvas.pixels[:3]] == before
