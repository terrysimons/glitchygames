"""Tests for src/apps/bitmappy/src/bitmappy/controllers/strategies.py.

Each mode strategy maps controller buttons to editor actions. These tests press and release
buttons through the strategies the real editor's ModeSwitcher hands out, and check the canvas,
slider and undo state that results on the real editor.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pygame
import pytest

from bitmappy.controllers.manager import (
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
from bitmappy.controllers.modes import ControllerMode
from bitmappy.controllers.selection import ControllerSelection
from bitmappy.editor import BitmapEditorScene
from bitmappy.history.operations import (
    CanvasOperationTracker,
    ControllerPositionOperationTracker,
)
from glitchygames.input.state import InputSnapshot, set_current_input

if TYPE_CHECKING:
    from bitmappy.controllers.event_handler import ControllerEventHandler

CONTROLLER_ID = 0
INSTANCE_ID = 12
# The color the canvas tests paint with, and the color the slider tests start from
RED = (255, 0, 0, 255)
EVERY_CHANNEL_AT_100 = (100, 100, 100, 100)
# A blank canvas pixel: the transparency key
BLANK_PIXEL = (255, 0, 255, 0)


@pytest.fixture(autouse=True)
def fresh_controller_manager(mocker):
    """Give each test its own MultiControllerManager singleton, restoring the shared one after."""
    mocker.patch.object(MultiControllerManager, '_instance', None)


@pytest.fixture
def spies(mocker) -> SimpleNamespace:
    """Watch the editor's undo, redo, slider events and undo tracking (the real code still runs).

    Returns:
        The spies: undo, redo, slider_events, frame_pixel_changes and position_changes.

    """
    return SimpleNamespace(
        undo=mocker.spy(BitmapEditorScene, 'handle_undo'),
        redo=mocker.spy(BitmapEditorScene, 'handle_redo'),
        slider_events=mocker.spy(BitmapEditorScene, 'on_slider_event'),
        frame_pixel_changes=mocker.spy(CanvasOperationTracker, 'add_frame_pixel_changes'),
        position_changes=mocker.spy(
            ControllerPositionOperationTracker, 'add_controller_position_change'
        ),
    )


def _calls(spy: Any) -> list[tuple[Any, ...]]:
    """Return each call's arguments after ``self``, oldest first.

    Returns:
        The arguments of each call.

    """
    return [call.args[1:] for call in spy.call_args_list]


def _slider_events(spies: SimpleNamespace) -> list[tuple[str, int]]:
    """Return the (channel, value) of each slider event the editor received.

    Returns:
        The events, oldest first.

    """
    return [(trigger.name, trigger.value) for _event, trigger in _calls(spies.slider_events)]


def _make_handler(
    *,
    mode: ControllerMode,
    position: tuple[int, int] = (10, 10),
    color: tuple[int, int, int, int] = RED,
) -> tuple[ControllerEventHandler, BitmapEditorScene]:
    """Build a real editor with one controller in ``mode`` at ``position``, painting ``color``.

    The controller is known to the manager (slot 0, instance 12) and has a selection.

    Returns:
        The (handler, editor) pair.

    """
    editor = BitmapEditorScene(options={})
    red, green, blue, alpha = color
    editor.apply_color(red=red, green=green, blue=blue, alpha=alpha)
    editor.mode_switcher.register_controller(CONTROLLER_ID, mode)
    editor.mode_switcher.save_controller_position(CONTROLLER_ID, position)
    editor.multi_controller_manager.controllers[INSTANCE_ID] = ControllerInfo(
        controller_id=CONTROLLER_ID,
        instance_id=INSTANCE_ID,
        status=ControllerStatus.ACTIVE,
    )
    editor.controller_selections[CONTROLLER_ID] = ControllerSelection(
        controller_id=CONTROLLER_ID,
        instance_id=INSTANCE_ID,
    )
    return editor.controller_handler, editor


def _painted(editor: BitmapEditorScene) -> dict[tuple[int, int], tuple[int, ...]]:
    """Return the canvas pixels that are no longer blank, by position.

    Returns:
        Each painted pixel's color.

    """
    canvas = editor.canvas
    return {
        (index % canvas.pixels_across, index // canvas.pixels_across): tuple(pixel)
        for index, pixel in enumerate(canvas.pixels)
        if tuple(pixel) != BLANK_PIXEL
    }


def _strategy(editor: BitmapEditorScene) -> Any:
    """Return the strategy for the controller's current mode.

    Returns:
        The mode strategy.

    """
    strategy = editor.mode_switcher.get_strategy(CONTROLLER_ID)
    assert strategy is not None
    return strategy


def _position_of(editor: BitmapEditorScene) -> tuple[int, int]:
    """Return the controller's saved position in its current mode.

    Returns:
        The (x, y) position.

    """
    position = editor.mode_switcher.get_controller_position(CONTROLLER_ID)
    assert position is not None
    return position.position


def _hold_a_button(*, held: bool) -> None:
    """Make this frame's snapshot hold (or not) the controller's A, on the controller layer.

    The joystick layer's raw button of the same number holds the opposite: it is another
    button on pads whose raw numbering differs, and Bitmappy must not read it (this helper
    used to set only the joystick layer, pinning that wrong read).
    """
    buttons = [False] * pygame.CONTROLLER_BUTTON_MAX
    buttons[pygame.CONTROLLER_BUTTON_A] = held
    raw_buttons = [False] * pygame.CONTROLLER_BUTTON_MAX
    raw_buttons[pygame.CONTROLLER_BUTTON_A] = not held
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
            controller_buttons={INSTANCE_ID: tuple(buttons)},
            device_buttons={INSTANCE_ID: tuple(raw_buttons)},
        ),
    )


class TestFilmStripModeStrategy:
    """Film strip mode buttons."""

    def test_x_redoes_while_the_selected_frame_is_visible(self, spies):
        """X is redo when the selected frame is shown."""
        _handler, editor = _make_handler(mode=ControllerMode.FILM_STRIP)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_X)

        assert spies.redo.call_count == 1

    def test_x_does_nothing_while_the_selected_frame_is_hidden(self, spies):
        """X is disabled when the selected frame is hidden."""
        _handler, editor = _make_handler(mode=ControllerMode.FILM_STRIP)
        editor.selected_frame_visible = False

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_X)

        assert spies.redo.call_count == 0

    def test_b_undoes(self, spies):
        """B is undo."""
        _handler, editor = _make_handler(mode=ControllerMode.FILM_STRIP)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_B)

        assert spies.undo.call_count == 1

    @pytest.mark.parametrize(
        ('button', 'handler_method'),
        [
            (pygame.CONTROLLER_BUTTON_DPAD_RIGHT, 'multi_controller_next_frame'),
            (pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, 'multi_controller_next_frame'),
            (pygame.CONTROLLER_BUTTON_DPAD_UP, 'multi_controller_previous_animation'),
            (pygame.CONTROLLER_BUTTON_START, 'multi_controller_activate'),
        ],
    )
    def test_navigation_buttons_reach_the_film_strip(self, mocker, button, handler_method):
        """Navigation buttons call the film strip action for this controller."""
        handler, editor = _make_handler(mode=ControllerMode.FILM_STRIP)
        film_strip_action = mocker.patch.object(handler, handler_method)

        _strategy(editor).handle_button_down(CONTROLLER_ID, button)

        film_strip_action.assert_called_once_with(CONTROLLER_ID)

    def test_an_unmapped_button_and_any_release_do_nothing(self, spies):
        """Back is not mapped, and releases are no-ops in film strip mode."""
        _handler, editor = _make_handler(mode=ControllerMode.FILM_STRIP)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_BACK)
        _strategy(editor).handle_button_up(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_A)

        assert (spies.undo.call_count, spies.redo.call_count) == (0, 0)


class TestCanvasModeStrategyButtonDown:
    """Canvas mode button presses."""

    def test_a_starts_a_drag_and_paints(self):
        """A starts a drag and paints the pixel under the cursor."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_A)

        assert handler.controller_drags[CONTROLLER_ID]['active'] is True
        assert _painted(editor) == {(10, 10): RED}

    def test_a_does_nothing_while_the_selected_frame_is_hidden(self):
        """A is disabled when the selected frame is hidden."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        editor.selected_frame_visible = False

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_A)

        assert handler.controller_drags == {}
        assert _painted(editor) == {}

    def test_b_undoes_and_x_redoes(self, spies):
        """B is undo and X is redo while the selected frame is visible."""
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_B)
        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_X)

        assert (spies.undo.call_count, spies.redo.call_count) == (1, 1)

    def test_x_does_nothing_while_the_selected_frame_is_hidden(self, spies):
        """X is disabled when the selected frame is hidden."""
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        editor.selected_frame_visible = False

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_X)

        assert spies.redo.call_count == 0

    def test_y_toggles_the_selected_frame_visibility(self, mocker):
        """Y asks the film strip to toggle the selected frame's visibility."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        toggle = mocker.patch.object(handler, 'multi_controller_toggle_selected_frame_visibility')

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_Y)

        toggle.assert_called_once_with(CONTROLLER_ID)

    @pytest.mark.parametrize(
        ('button', 'expected_position'),
        [
            (pygame.CONTROLLER_BUTTON_DPAD_LEFT, (9, 10)),
            (pygame.CONTROLLER_BUTTON_DPAD_RIGHT, (11, 10)),
            (pygame.CONTROLLER_BUTTON_DPAD_UP, (10, 9)),
            (pygame.CONTROLLER_BUTTON_DPAD_DOWN, (10, 11)),
        ],
    )
    def test_dpad_starts_continuous_movement(self, button, expected_position):
        """A D-pad press moves one pixel at once and starts continuous movement."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)

        _strategy(editor).handle_button_down(CONTROLLER_ID, button)

        assert _position_of(editor) == expected_position
        assert CONTROLLER_ID in handler.canvas_continuous_movements

    def test_an_unmapped_button_changes_nothing(self, spies):
        """Back is not handled in canvas mode."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_BACK)

        assert _position_of(editor) == (10, 10)
        assert handler.controller_drags == {}
        assert (spies.undo.call_count, spies.redo.call_count) == (0, 0)


class TestCanvasModeStrategyShoulderButtons:
    """Shoulder buttons jump 8 pixels, or paint 8 while A is held, along the fill direction."""

    @pytest.mark.parametrize(
        ('button', 'fill_direction', 'expected_position'),
        [
            (pygame.CONTROLLER_BUTTON_LEFTSHOULDER, 'HORIZONTAL', (2, 10)),
            (pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, 'HORIZONTAL', (18, 10)),
            (pygame.CONTROLLER_BUTTON_LEFTSHOULDER, 'VERTICAL', (10, 2)),
            (pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, 'VERTICAL', (10, 18)),
        ],
    )
    def test_without_a_jumps_without_painting(self, button, fill_direction, expected_position):
        """Shoulder alone jumps along the fill direction and paints nothing."""
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        editor.controller_selections[CONTROLLER_ID].set_fill_direction(fill_direction)
        _hold_a_button(held=False)

        _strategy(editor).handle_button_down(CONTROLLER_ID, button)

        assert _position_of(editor) == expected_position
        assert _painted(editor) == {}

    @pytest.mark.parametrize(
        ('button', 'fill_direction', 'expected_pixels', 'expected_position'),
        [
            (
                pygame.CONTROLLER_BUTTON_RIGHTSHOULDER,
                'HORIZONTAL',
                [(x, 10) for x in range(10, 18)],
                (18, 10),
            ),
            (
                pygame.CONTROLLER_BUTTON_LEFTSHOULDER,
                'HORIZONTAL',
                [(x, 10) for x in range(3, 11)],
                (2, 10),
            ),
            (
                pygame.CONTROLLER_BUTTON_RIGHTSHOULDER,
                'VERTICAL',
                [(10, y) for y in range(10, 18)],
                (10, 18),
            ),
            (
                pygame.CONTROLLER_BUTTON_LEFTSHOULDER,
                'VERTICAL',
                [(10, y) for y in range(3, 11)],
                (10, 2),
            ),
        ],
    )
    def test_with_a_held_paints_a_line(
        self,
        button,
        fill_direction,
        expected_pixels,
        expected_position,
    ):
        """Shoulder with A held paints 8 pixels along the fill direction."""
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        editor.controller_selections[CONTROLLER_ID].set_fill_direction(fill_direction)
        _hold_a_button(held=True)

        _strategy(editor).handle_button_down(CONTROLLER_ID, button)

        assert sorted(_painted(editor)) == sorted(expected_pixels)
        assert _position_of(editor) == expected_position

    def test_a_left_stick_click_turns_the_shoulder_jump_vertical(self):
        """Clicking the left stick switches the fill direction (BUGS.md #200 item 7)."""
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        _hold_a_button(held=False)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_LEFTSTICK)
        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER)

        assert editor.controller_selections[CONTROLLER_ID].get_fill_direction() == 'VERTICAL'
        assert _position_of(editor) == (10, 18)

    def test_a_second_left_stick_click_turns_it_back(self):
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        _hold_a_button(held=False)

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_LEFTSTICK)
        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_LEFTSTICK)
        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER)

        assert _position_of(editor) == (18, 10)

    def test_a_left_stick_click_without_a_selection_does_nothing(self):
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        del editor.controller_selections[CONTROLLER_ID]

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_LEFTSTICK)

        assert _position_of(editor) == (10, 10)

    def test_a_controller_without_a_selection_does_nothing(self):
        """No controller selection: no fill direction, so the shoulder does nothing."""
        _handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        del editor.controller_selections[CONTROLLER_ID]

        _strategy(editor).handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_LEFTSHOULDER)

        assert _position_of(editor) == (10, 10)


class TestCanvasModeStrategyButtonUp:
    """Canvas mode button releases."""

    def test_dpad_release_stops_the_movement_and_records_it(self, spies):
        """Releasing the D-pad ends continuous movement as one undo step."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        strategy = _strategy(editor)
        strategy.handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_DPAD_RIGHT)
        handler.canvas._canvas_move_cursor(CONTROLLER_ID, 1, 0)

        strategy.handle_button_up(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_DPAD_RIGHT)

        assert CONTROLLER_ID not in handler.canvas_continuous_movements
        assert _calls(spies.position_changes)[-1] == (
            CONTROLLER_ID,
            (11, 10),
            (12, 10),
            'canvas',
            'canvas',
        )

    def test_a_release_ends_the_drag_and_submits_its_pixels(self, spies):
        """Releasing A ends the drag and submits the painted pixels for undo."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        strategy = _strategy(editor)
        strategy.handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_A)

        strategy.handle_button_up(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_A)

        assert handler.controller_drags[CONTROLLER_ID]['active'] is False
        assert _calls(spies.frame_pixel_changes) == [
            ('strip_1', 0, [(10, 10, BLANK_PIXEL, RED)]),
        ]

    def test_another_release_changes_nothing(self):
        """Releasing B neither stops a movement nor ends a drag."""
        handler, editor = _make_handler(mode=ControllerMode.CANVAS)
        strategy = _strategy(editor)
        strategy.handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_DPAD_DOWN)
        strategy.handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_A)

        strategy.handle_button_up(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_B)

        assert CONTROLLER_ID in handler.canvas_continuous_movements
        assert handler.controller_drags[CONTROLLER_ID]['active'] is True


class TestSliderModeStrategy:
    """Slider mode buttons."""

    @pytest.mark.parametrize(
        ('button', 'expected_value'),
        [
            (pygame.CONTROLLER_BUTTON_DPAD_LEFT, 99),
            (pygame.CONTROLLER_BUTTON_DPAD_RIGHT, 101),
            (pygame.CONTROLLER_BUTTON_LEFTSHOULDER, 92),
            (pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, 108),
        ],
    )
    def test_adjusting_buttons_start_continuous_adjustment(self, button, expected_value):
        """D-pad left/right adjust by 1 and the shoulders by 8, continuing while held."""
        handler, editor = _make_handler(mode=ControllerMode.R_SLIDER, color=EVERY_CHANNEL_AT_100)

        _strategy(editor).handle_button_down(CONTROLLER_ID, button)

        assert editor.red_slider.value == expected_value
        assert CONTROLLER_ID in handler.slider_continuous_adjustments

    @pytest.mark.parametrize(
        ('button', 'expected_mode'),
        [
            (pygame.CONTROLLER_BUTTON_DPAD_UP, ControllerMode.R_SLIDER),
            (pygame.CONTROLLER_BUTTON_DPAD_DOWN, ControllerMode.B_SLIDER),
        ],
    )
    def test_dpad_up_and_down_switch_sliders(self, button, expected_mode):
        """D-pad up/down move between the R, G and B sliders."""
        _handler, editor = _make_handler(mode=ControllerMode.G_SLIDER)

        _strategy(editor).handle_button_down(CONTROLLER_ID, button)

        assert editor.mode_switcher.get_controller_mode(CONTROLLER_ID) == expected_mode

    @pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_BACK])
    def test_a_and_unmapped_buttons_do_nothing(self, button):
        """A has no slider action, and Back is not mapped."""
        handler, editor = _make_handler(mode=ControllerMode.R_SLIDER, color=EVERY_CHANNEL_AT_100)

        _strategy(editor).handle_button_down(CONTROLLER_ID, button)

        assert editor.red_slider.value == 100
        assert handler.slider_continuous_adjustments == {}

    def test_releasing_an_adjusting_button_stops_the_adjustment(self, spies):
        """Releasing a D-pad or shoulder button ends the adjustment; its step set the color."""
        handler, editor = _make_handler(mode=ControllerMode.R_SLIDER, color=EVERY_CHANNEL_AT_100)
        strategy = _strategy(editor)
        strategy.handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER)

        strategy.handle_button_up(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER)

        assert handler.slider_continuous_adjustments == {}
        assert _slider_events(spies) == [('R', 108)]

    def test_releasing_another_button_keeps_the_adjustment(self, spies):
        """Releasing A leaves a held adjustment running."""
        handler, editor = _make_handler(mode=ControllerMode.R_SLIDER, color=EVERY_CHANNEL_AT_100)
        strategy = _strategy(editor)
        strategy.handle_button_down(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_DPAD_LEFT)

        strategy.handle_button_up(CONTROLLER_ID, pygame.CONTROLLER_BUTTON_A)

        assert CONTROLLER_ID in handler.slider_continuous_adjustments
        assert _slider_events(spies) == [('R', 99)]
