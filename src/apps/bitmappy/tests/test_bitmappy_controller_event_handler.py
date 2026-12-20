"""Tests for src/apps/bitmappy/src/bitmappy/controllers/event_handler.py.

The ControllerEventHandler routes controller and joystick events to the mode strategies,
switches modes from the triggers, and delegates to its canvas, slider, indicator and film
strip helpers. These tests drive the real editor's handler, with its own ModeSwitcher,
MultiControllerManager and undo history, and the frame's input snapshot.
"""

from __future__ import annotations

import dataclasses
import logging
from typing import TYPE_CHECKING, NamedTuple

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import (
    PAD_EDITOR_INPUT_MODE,
    DeviceDrivenEditor,
    editor_sees_stand_in_pads,
    running_editor_with_devices,
)

from bitmappy.controllers.manager import (
    NO_COLOR_YET,
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
from bitmappy.controllers.modes import SLIDER_MODES_TOP_TO_BOTTOM, ControllerMode
from bitmappy.controllers.selection import ControllerSelection
from bitmappy.editor import BitmapEditorScene
from bitmappy.history.commands import ControllerModeCommand
from glitchygames.checks import required
from glitchygames.events import ControllerAxisEvent, ControllerButtonEvent
from glitchygames.input.input_devices import InputDevices, InputMode
from glitchygames.input.state import InputSnapshot, current_input, set_current_input
from glitchygames.sources import advance_frame_clock, frame_clock_seconds
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK
from tests.running_game_support import ExpectedDiscards, controller_button, pad_button

if TYPE_CHECKING:
    from bitmappy.controllers.event_handler import ControllerEventHandler
    from glitchygames.input.devices import DeviceDescriptor

CONTROLLER_ID = 0
INSTANCE_ID = 12
HANDLER_LOGGER = 'game.tools.bitmappy.controllers.event_handler'
# SDL_JOYSTICK_AXIS_MAX: a controller-layer trigger fully pulled (SDL_gamecontroller.h:
# "Trigger axis values range from 0 (released) to SDL_JOYSTICK_AXIS_MAX (fully pressed)")
TRIGGER_FULLY_PULLED = 32767


@pytest.fixture(autouse=True)
def fresh_controller_manager(mocker):
    """Give each test its own MultiControllerManager singleton, restoring the shared one after."""
    mocker.patch.object(MultiControllerManager, '_instance', None)


def _make_handler() -> tuple[ControllerEventHandler, BitmapEditorScene]:
    """Build a real editor and return its controller handler with it.

    Returns:
        The (handler, editor) pair.

    """
    editor = BitmapEditorScene(options={})
    return editor.controller_handler, editor


def _mode_changes(editor: BitmapEditorScene) -> list[tuple[int, str, str]]:
    """Return the controller mode changes in the editor's undo history, oldest first.

    Returns:
        (controller id, old mode, new mode) for each.

    """
    return [
        (command.controller_id, command.old_mode, command.new_mode)
        for command in editor.undo_redo_manager.undo_stack
        if isinstance(command, ControllerModeCommand)
    ]


def _connect_controller(
    editor: BitmapEditorScene,
    *,
    status: ControllerStatus = ControllerStatus.CONNECTED,
    assigned: bool = False,
) -> ControllerInfo:
    """Make the manager know controller slot 0 as instance 12.

    Returns:
        The controller's info.

    """
    controller_info = ControllerInfo(
        controller_id=CONTROLLER_ID,
        instance_id=INSTANCE_ID,
        status=status,
    )
    editor.multi_controller_manager.controllers[INSTANCE_ID] = controller_info
    if assigned:
        editor.multi_controller_manager.assigned_controllers[INSTANCE_ID] = CONTROLLER_ID
    return controller_info


def _snapshot_with_axes(device_axes: dict[int, tuple[float, ...]]) -> None:
    """Make this frame's input snapshot hold the given device axes."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
            device_axes=device_axes,
        ),
    )


def _debug_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the handler's captured log messages.

    Returns:
        The messages, oldest first.

    """
    return [record.getMessage() for record in caplog.records if record.name == HANDLER_LOGGER]


class TestDelegation:
    """The handler's public methods forward to its composition delegates."""

    @pytest.mark.parametrize(
        ('handler_method', 'delegate', 'arguments'),
        [
            ('render_visual_indicators', ('indicators', 'render_visual_indicators'), ()),
            ('update_continuous_movements', ('canvas', 'update_canvas_continuous_movements'), ()),
            (
                'update_continuous_adjustments',
                ('slider', 'update_slider_continuous_adjustments'),
                (),
            ),
            ('handle_controller_drag_end', ('canvas', 'handle_controller_drag_end'), (3,)),
            (
                'start_canvas_continuous_movement',
                ('canvas', 'start_canvas_continuous_movement'),
                (3, 1, -1),
            ),
            (
                'stop_canvas_continuous_movement',
                ('canvas', 'stop_canvas_continuous_movement'),
                (3,),
            ),
            ('canvas_paint_horizontal_line', ('canvas', 'canvas_paint_horizontal_line'), (3, 8)),
            ('canvas_paint_vertical_line', ('canvas', 'canvas_paint_vertical_line'), (3, -8)),
            ('canvas_jump_horizontal', ('canvas', 'canvas_jump_horizontal'), (3, 8)),
            ('canvas_jump_vertical', ('canvas', 'canvas_jump_vertical'), (3, -8)),
            (
                'handle_slider_mode_navigation',
                ('slider', 'handle_slider_mode_navigation'),
                ('up', 3),
            ),
            (
                'stop_slider_continuous_adjustment',
                ('slider', 'stop_slider_continuous_adjustment'),
                (3,),
            ),
            (
                'update_controller_visual_indicator_for_mode',
                ('indicators', 'update_controller_visual_indicator_for_mode'),
                (3, ControllerMode.CANVAS),
            ),
            (
                'update_controller_canvas_visual_indicator',
                ('indicators', 'update_controller_canvas_visual_indicator'),
                (3,),
            ),
            ('multi_controller_activate', ('film_strip', 'multi_controller_activate'), (3,)),
            (
                'multi_controller_previous_frame',
                ('film_strip', 'multi_controller_previous_frame'),
                (3,),
            ),
            ('multi_controller_next_frame', ('film_strip', 'multi_controller_next_frame'), (3,)),
            (
                'multi_controller_previous_animation',
                ('film_strip', 'multi_controller_previous_animation'),
                (3,),
            ),
            (
                'multi_controller_next_animation',
                ('film_strip', 'multi_controller_next_animation'),
                (3,),
            ),
            (
                'multi_controller_select_current_frame',
                ('film_strip', 'multi_controller_select_current_frame'),
                (3,),
            ),
            (
                'multi_controller_toggle_onion_skinning',
                ('film_strip', 'multi_controller_toggle_onion_skinning'),
                (3,),
            ),
            (
                'multi_controller_toggle_selected_frame_visibility',
                ('film_strip', 'multi_controller_toggle_selected_frame_visibility'),
                (3,),
            ),
            (
                'reinitialize_multi_controller_system',
                ('film_strip', 'reinitialize_multi_controller_system'),
                ({1: ('walk', 2)},),
            ),
        ],
    )
    def test_forwards_to_the_delegate(self, mocker, handler_method, delegate, arguments):
        """Each public method calls its delegate's method with the same arguments."""
        handler, _editor = _make_handler()
        delegate_name, delegate_method = delegate
        delegate_action = mocker.patch.object(getattr(handler, delegate_name), delegate_method)

        getattr(handler, handler_method)(*arguments)

        delegate_action.assert_called_once_with(*arguments)

    def test_paint_forwards_force(self, mocker):
        """The paint call passes ``force`` through as a keyword."""
        handler, _editor = _make_handler()
        paint = mocker.patch.object(handler.canvas, 'canvas_paint_at_controller_position')

        handler.canvas_paint_at_controller_position(3, force=True)

        paint.assert_called_once_with(3, force=True)

    def test_start_slider_adjustment_forwards(self, mocker):
        """The slider adjustment start passes the controller and direction through."""
        handler, _editor = _make_handler()
        start = mocker.patch.object(handler.slider, 'start_slider_continuous_adjustment')

        handler.start_slider_continuous_adjustment(3, -1)

        start.assert_called_once_with(3, -1)


# ── On the running editor (the owner, 2026-12-17: input goes through the engine) ─────────────
#
# The press, release, axis and hat tests below run the real editor in the engine's harness on
# a stand-in pad (auto input mode) or an unmapped stand-in stick (joystick mode): each event is
# posted as a player's input (post_input_event) and delivered by the engine's own frame. The
# arrangement (a slot's status, assignment or mode) is set on the running editor's own objects.

# The stand-in pad's instance id; the editor gives it slot CONTROLLER_ID when it finds it
PAD = STAND_IN_PAD.instance_id
# The unmapped stick, with the axes (4 and 5) and buttons (9) the joystick tests use
STICK = dataclasses.replace(STAND_IN_STICK, axis_count=6, button_count=10)


def on_stand_ins(test):
    """Give a test the marks running (and so drawing) the real editor on stand-ins needs.

    Returns:
        The marked test.

    """
    for mark in ON_STAND_INS:
        test = mark(test)
    return test


ON_STAND_INS = [
    pytest.mark.draws_frames,
    pytest.mark.black_frame_expected(
        reason='the controller-layer tests inspect controller state, not the screen'
    ),
]


@pytest.fixture
def pad_editor():
    """The running editor with the stand-in pad plugged in (auto input mode), settled.

    Yields:
        DeviceDrivenEditor: The editor.

    """
    with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
        editor.settle()
        yield editor


@pytest.fixture
def stick_editor():
    """The running editor with the unmapped stand-in stick, in joystick input mode, settled.

    Yields:
        DeviceDrivenEditor: The editor.

    """
    with running_editor_with_devices(descriptors=[STICK], input_mode=InputMode.JOYSTICK) as editor:
        editor.settle()
        yield editor


def _assign_without_a_press(
    editor: DeviceDrivenEditor, *, status: ControllerStatus = ControllerStatus.CONNECTED
) -> None:
    """Make the pad's slot assigned, with the given status, as a press would have left it."""
    manager = editor.scene.multi_controller_manager
    manager.controllers[PAD].status = status
    manager.assigned_controllers[PAD] = CONTROLLER_ID


def _set_mode(editor: DeviceDrivenEditor, mode: ControllerMode) -> None:
    """Register the pad's slot afresh in a mode."""
    editor.scene.mode_switcher.unregister_controller(CONTROLLER_ID)
    editor.scene.mode_switcher.register_controller(CONTROLLER_ID, mode)


def _connect_the_stick(editor: DeviceDrivenEditor) -> None:
    """Make the manager know the unmapped stick's instance as slot CONTROLLER_ID, assigned."""
    manager = editor.scene.multi_controller_manager
    manager.controllers[STICK.instance_id] = ControllerInfo(
        controller_id=CONTROLLER_ID,
        instance_id=STICK.instance_id,
        status=ControllerStatus.CONNECTED,
    )
    manager.assigned_controllers[STICK.instance_id] = CONTROLLER_ID


def _stick_event(event_type: int, **fields) -> pygame.event.Event:
    """Return a joystick-layer event of the stand-in stick, as SDL reports one.

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(event_type, instance_id=STICK.instance_id, **fields)


def _dpad_left(*, pressed: bool) -> pygame.event.Event:
    """Return the pad's D-pad left press or release.

    Returns:
        pygame.event.Event: The CONTROLLERBUTTONDOWN or CONTROLLERBUTTONUP event.

    """
    return pad_button(
        input_mode=PAD_EDITOR_INPUT_MODE,
        pad=STAND_IN_PAD,
        button=pygame.CONTROLLER_BUTTON_DPAD_LEFT,
        pressed=pressed,
    )


def _pull_the_pads_left_trigger(editor: DeviceDrivenEditor) -> None:
    """Pull the pad's left trigger all the way, the right one released."""
    editor.controller_axis(
        instance_id=PAD, axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT, value=TRIGGER_FULLY_PULLED
    )


class TestOnControllerButtonDownEvent:
    """Controller button presses assign the controller and reach its mode's strategy."""

    pytestmark = ON_STAND_INS

    def test_the_first_press_assigns_and_reaches_the_strategy(self, pad_editor, mocker):
        """A connected controller is assigned on its first press and the press is handled."""
        scene = pad_editor.scene
        handle_undo = mocker.spy(scene, 'handle_undo')
        controller_info = scene.multi_controller_manager.controllers[PAD]
        assert controller_info.status == ControllerStatus.CONNECTED
        assert scene.mode_switcher.get_controller_mode(CONTROLLER_ID) == ControllerMode.FILM_STRIP

        pad_editor.controller_press(instance_id=PAD, button=pygame.CONTROLLER_BUTTON_B)

        assert scene.multi_controller_manager.assigned_controllers == {PAD: CONTROLLER_ID}
        assert controller_info.status == ControllerStatus.ASSIGNED
        assert scene.controller_selections[CONTROLLER_ID].instance_id == PAD
        assert handle_undo.call_count == 1

    def test_an_existing_selection_is_kept(self, pad_editor, mocker):
        """An assigned controller keeps its selection and its activity is updated."""
        scene = pad_editor.scene
        handle_undo = mocker.spy(scene, 'handle_undo')
        _assign_without_a_press(pad_editor, status=ControllerStatus.ACTIVE)
        existing_selection = ControllerSelection(controller_id=CONTROLLER_ID, instance_id=PAD)
        scene.controller_selections[CONTROLLER_ID] = existing_selection
        advance_frame_clock(seconds=0.5)
        now = frame_clock_seconds()

        pad_editor.controller_press(instance_id=PAD, button=pygame.CONTROLLER_BUTTON_B)

        assert scene.controller_selections[CONTROLLER_ID] is existing_selection
        assert existing_selection.state.last_update_time == pytest.approx(now)
        assert handle_undo.call_count == 1

    def test_an_assigned_controller_without_a_selection_gets_one(self, pad_editor):
        """An assigned controller that lost its selection gets a new one."""
        scene = pad_editor.scene
        _assign_without_a_press(pad_editor, status=ControllerStatus.ACTIVE)
        del scene.controller_selections[CONTROLLER_ID]

        pad_editor.controller_press(instance_id=PAD, button=pygame.CONTROLLER_BUTTON_B)

        assert scene.controller_selections[CONTROLLER_ID].controller_id == CONTROLLER_ID

    def test_a_controller_without_a_mode_skips_the_press(self, pad_editor, mocker):
        """No mode registered means no strategy, so the press is skipped."""
        scene = pad_editor.scene
        handle_undo = mocker.spy(scene, 'handle_undo')
        scene.mode_switcher.unregister_controller(CONTROLLER_ID)

        pad_editor.controller_press(instance_id=PAD, button=pygame.CONTROLLER_BUTTON_B)

        assert CONTROLLER_ID in scene.controller_selections
        assert handle_undo.call_count == 0


class TestPressesTheRunningEditorCannotArrange:
    """Presses the handler must ignore, in states the running editor never reaches.

    These call the handler itself. The engine delivers no event from an instance that is not a
    device (``InputDevices.dispatches``), so an unknown instance's press never reaches the
    editor; and the frame's own drawing sets a selection up again for every known controller
    (visual_indicators' ``_register_new_controllers``), so a selection-less, unassigned slot
    never lasts to a press.
    """

    @pytest.fixture(autouse=True)
    def the_pad_is_plugged_in(self, mocker):
        """The editor sees the controller the tests set up as a stand-in pad plugged in.

        Each press scans the device list first, which keeps only the controllers present.
        """
        editor_sees_stand_in_pads(mocker, instance_ids=[INSTANCE_ID])

    def test_an_unknown_instance_is_ignored(self):
        """A press from an instance the manager does not know changes nothing.

        It calls the handler itself: the engine drops a controller event from an instance
        that is not a device, so a posted press never arrives.
        """
        handler, editor = _make_handler()

        handler.on_controller_button_down_event(
            ControllerButtonEvent(pygame.CONTROLLERBUTTONDOWN, instance_id=99, button=0),
        )

        # The plugged-in pad is set up by the press's scan; the unknown instance gets nothing
        assert [selection.instance_id for selection in editor.controller_selections.values()] == [
            INSTANCE_ID
        ]
        assert editor.multi_controller_manager.assigned_controllers == {}

    def test_a_known_but_unassigned_controller_is_ignored(self, mocker):
        """A controller that is neither connected-and-new nor assigned does nothing.

        It calls the handler itself: each frame the editor sets up a selection again for every
        known controller, so an unassigned one with none cannot last until a posted press.
        """
        handler, editor = _make_handler()
        handle_undo = mocker.spy(editor, 'handle_undo')
        _connect_controller(editor, status=ControllerStatus.ACTIVE)
        editor.mode_switcher.register_controller(CONTROLLER_ID, ControllerMode.FILM_STRIP)

        handler.on_controller_button_down_event(
            ControllerButtonEvent(
                pygame.CONTROLLERBUTTONDOWN,
                instance_id=INSTANCE_ID,
                button=pygame.CONTROLLER_BUTTON_B,
            ),
        )

        assert editor.controller_selections == {}
        assert handle_undo.call_count == 0


class TestOnControllerButtonUpEvent:
    """Controller button releases reach the mode's strategy."""

    pytestmark = ON_STAND_INS

    def test_an_unassigned_instance_is_ignored(self, pad_editor, mocker):
        """A release from an unassigned instance reaches no strategy."""
        scene = pad_editor.scene
        _set_mode(pad_editor, ControllerMode.CANVAS)
        stop = mocker.spy(scene.controller_handler, 'stop_canvas_continuous_movement')

        pad_editor.run_frame(_dpad_left(pressed=False))

        stop.assert_not_called()

    def test_a_release_without_a_mode_is_ignored(self, pad_editor):
        """An assigned controller with no mode has no strategy to release to.

        The movement is started as a player starts one: the D-pad held down in canvas mode.
        """
        scene = pad_editor.scene
        handler = scene.controller_handler
        _assign_without_a_press(pad_editor)
        _set_mode(pad_editor, ControllerMode.CANVAS)
        pad_editor.run_frame(_dpad_left(pressed=True))
        assert CONTROLLER_ID in handler.canvas_continuous_movements
        scene.mode_switcher.unregister_controller(CONTROLLER_ID)

        pad_editor.run_frame(_dpad_left(pressed=False))

        assert CONTROLLER_ID in handler.canvas_continuous_movements

    def test_a_canvas_dpad_release_stops_the_movement(self, pad_editor):
        """In canvas mode a D-pad release ends continuous movement.

        The movement is started as a player starts one: the D-pad held down in canvas mode.
        """
        handler = pad_editor.scene.controller_handler
        _assign_without_a_press(pad_editor)
        _set_mode(pad_editor, ControllerMode.CANVAS)
        pad_editor.run_frame(_dpad_left(pressed=True))
        assert CONTROLLER_ID in handler.canvas_continuous_movements

        pad_editor.run_frame(_dpad_left(pressed=False))

        assert CONTROLLER_ID not in handler.canvas_continuous_movements


@pytest.mark.expected_log(
    'WARNING', 'game.tools.multi_controller_manager', 'has no game-controller mapping'
)
class TestJoystickEvents:
    """Joystick (non game controller) events."""

    pytestmark = ON_STAND_INS

    @pytest.mark.parametrize('button', [0, 1, 5, 9])
    def test_no_joystick_layer_button_acts(self, stick_editor, mocker, button):
        """Joystick-layer buttons do nothing: Bitmappy uses mapped game controllers only.

        Raw button 0 used to select a frame for the event's instance id taken as a slot, and
        raw button 1 to cancel; the left shoulder (9) and others did nothing.
        """
        scene = stick_editor.scene
        handler = scene.controller_handler
        _connect_the_stick(stick_editor)
        select = mocker.spy(handler.film_strip, 'multi_controller_select_current_frame')
        cancel = mocker.spy(handler.film_strip, 'controller_cancel')
        delivered = mocker.spy(handler, 'on_joy_button_down_event')

        stick_editor.run_frame(
            _stick_event(pygame.JOYBUTTONDOWN, button=button),
            _stick_event(pygame.JOYBUTTONUP, button=button),
        )

        delivered.assert_called_once()
        select.assert_not_called()
        cancel.assert_not_called()
        assert scene.controller_selections == {}

    def test_a_centered_hat_is_below_the_threshold(self, stick_editor, caplog):
        """A centered hat ((0, 0), as pygame reports it) is ignored as below the threshold."""
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER)

        stick_editor.run_frame(_stick_event(pygame.JOYHATMOTION, hat=0, value=(0, 0)))

        assert 'DEBUG: Joystick hat motion below threshold, ignoring' in _debug_messages(caplog)

    @pytest.mark.parametrize(
        ('hat_value', 'direction'),
        [((0, 1), 'up'), ((1, 0), 'right'), ((0, -1), 'down'), ((-1, 0), 'left')],
    )
    def test_hat_directions_are_disabled(self, stick_editor, caplog, hat_value, direction):
        """Each hat direction (pygame's (x, y) tuple) is recognised but left to the controllers.

        They are left to the multi-controller system; they were compared with integer bitmasks,
        which never matched.
        """
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER)

        stick_editor.run_frame(_stick_event(pygame.JOYHATMOTION, hat=0, value=hat_value))

        assert (
            f'DEBUG: Joystick hat {direction} - DISABLED (use multi-controller system)'
            in _debug_messages(caplog)
        )

    def test_a_diagonal_hat_matches_no_direction(self, stick_editor, caplog, mocker):
        """A diagonal passes the threshold but names none of the four directions."""
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER)
        delivered = mocker.spy(stick_editor.scene.controller_handler, 'on_joy_hat_motion_event')

        stick_editor.run_frame(_stick_event(pygame.JOYHATMOTION, hat=0, value=(1, 1)))

        delivered.assert_called_once()
        assert not any('DISABLED' in message for message in _debug_messages(caplog))
        assert not any('below threshold' in message for message in _debug_messages(caplog))

    def test_stick_axis_and_ball_motion_are_ignored(self, stick_editor, mocker):
        """Joystick stick axes and balls change no mode."""
        handler = stick_editor.scene.controller_handler
        axis_delivered = mocker.spy(handler, 'on_joy_axis_motion_event')
        ball_delivered = mocker.spy(handler, 'on_joy_ball_motion_event')

        stick_editor.run_frame(
            _stick_event(pygame.JOYAXISMOTION, axis=0, value=1.0),
            _stick_event(pygame.JOYBALLMOTION, ball=0, rel=(1, 1)),
        )

        axis_delivered.assert_called_once()
        ball_delivered.assert_called_once()
        assert stick_editor.scene.mode_switcher.controller_modes == {}

    @pytest.mark.parametrize('axis', [4, 5])
    def test_joystick_axes_4_and_5_switch_no_mode(self, stick_editor, mocker, axis):
        """Joystick-layer axes 4 and 5 are not taken for the triggers (SDL promises no order).

        They used to register the joystick by its device index as a slot, and a pull from -1.0
        to 1.0 on axis 4 moved it from film strip to canvas.
        """
        scene = stick_editor.scene
        _connect_the_stick(stick_editor)
        delivered = mocker.spy(scene.controller_handler, 'on_joy_axis_motion_event')

        for value in (-1.0, 1.0):
            stick_editor.run_frame(
                _stick_event(pygame.JOYAXISMOTION, joy=STICK.device_index, axis=axis, value=value)
            )

        assert delivered.call_count == 2
        assert scene.mode_switcher.controller_modes == {}
        assert _mode_changes(scene) == []


class TestControllerTriggerAxisMotion:
    """Controller triggers switch modes through the mode switcher."""

    @on_stand_ins
    def test_l2_moves_a_new_controller_from_film_strip_to_canvas(self, pad_editor):
        """An unregistered controller starts in film strip mode, and L2 moves it to canvas."""
        scene = pad_editor.scene
        _assign_without_a_press(pad_editor)
        scene.mode_switcher.unregister_controller(CONTROLLER_ID)

        _pull_the_pads_left_trigger(pad_editor)

        assert scene.mode_switcher.get_controller_mode(CONTROLLER_ID) == ControllerMode.CANVAS

    @on_stand_ins
    def test_a_trigger_mode_switch_records_the_old_and_new_mode_for_undo(self, pad_editor):
        """The undo record of a trigger mode switch holds the mode switched from (#95)."""
        scene = pad_editor.scene
        _assign_without_a_press(pad_editor)
        scene.mode_switcher.unregister_controller(CONTROLLER_ID)

        _pull_the_pads_left_trigger(pad_editor)

        assert _mode_changes(scene) == [
            (CONTROLLER_ID, 'film_strip', 'canvas'),
        ]

    @on_stand_ins
    def test_released_triggers_switch_nothing(self, pad_editor):
        """Triggers below the threshold leave the mode alone."""
        scene = pad_editor.scene
        _assign_without_a_press(pad_editor)
        _set_mode(pad_editor, ControllerMode.CANVAS)

        pad_editor.controller_axis(
            instance_id=PAD, axis=pygame.CONTROLLER_AXIS_TRIGGERRIGHT, value=0
        )

        assert scene.mode_switcher.get_controller_mode(CONTROLLER_ID) == ControllerMode.CANVAS
        assert _mode_changes(scene) == []

    @on_stand_ins
    def test_an_unassigned_controller_switches_nothing(self, pad_editor):
        """A trigger from an unassigned instance has no controller id, so nothing changes."""
        scene = pad_editor.scene
        scene.mode_switcher.unregister_controller(CONTROLLER_ID)

        _pull_the_pads_left_trigger(pad_editor)

        assert scene.mode_switcher.controller_modes == {}

    @on_stand_ins
    def test_a_stick_axis_is_ignored(self, pad_editor):
        """Stick motion on a controller is disabled and switches nothing."""
        scene = pad_editor.scene
        _assign_without_a_press(pad_editor)
        scene.mode_switcher.unregister_controller(CONTROLLER_ID)

        pad_editor.controller_axis(
            instance_id=PAD, axis=pygame.CONTROLLER_AXIS_LEFTX, value=TRIGGER_FULLY_PULLED
        )

        assert scene.mode_switcher.controller_modes == {}

    @pytest.mark.parametrize(
        ('position', 'expected'),
        [(-32768, 0.0), (0, 0.0), (TRIGGER_FULLY_PULLED, 1.0), (TRIGGER_FULLY_PULLED + 1, 1.0)],
        ids=['below-released', 'released', 'fully-pulled', 'beyond-fully-pulled'],
    )
    def test_a_trigger_position_reads_within_0_and_1(self, position, expected):
        """A position outside SDL's 0..32767 trigger range is held to 0.0..1.0."""
        handler, editor = _make_handler()
        _connect_controller(editor, assigned=True)
        event = ControllerAxisEvent(
            pygame.CONTROLLERAXISMOTION,
            instance_id=INSTANCE_ID,
            axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
            value=position,
        )

        assert handler._read_trigger_values(event, CONTROLLER_ID) == (expected, 0.0)


class TestTrackControllerModeChange:
    """Mode changes are recorded for undo unless undo/redo is being applied."""

    def test_records_while_not_applying_undo(self):
        """A registered controller's mode change is recorded."""
        handler, editor = _make_handler()
        editor.mode_switcher.register_controller(CONTROLLER_ID, ControllerMode.FILM_STRIP)

        handler._track_controller_mode_change(CONTROLLER_ID, ControllerMode.CANVAS)

        assert _mode_changes(editor) == [
            (CONTROLLER_ID, 'film_strip', 'canvas'),
        ]

    def test_nothing_is_recorded_while_applying_undo(self):
        """A mode change made by undo/redo itself is not recorded again."""
        handler, editor = _make_handler()
        editor.mode_switcher.register_controller(CONTROLLER_ID, ControllerMode.FILM_STRIP)
        # The editor's flag, which undo and redo set (BUGS.md #178 item 22)
        editor.applying_undo_redo = True

        handler._track_controller_mode_change(CONTROLLER_ID, ControllerMode.CANVAS)

        assert _mode_changes(editor) == []

    def test_nothing_is_recorded_for_an_unregistered_controller(self):
        """A controller without a mode has no old mode to record."""
        handler, editor = _make_handler()

        handler._track_controller_mode_change(CONTROLLER_ID, ControllerMode.CANVAS)

        assert _mode_changes(editor) == []


class TestControllerLookup:
    """Finding a controller's info and reading its held buttons."""

    def test_find_controller_info_by_slot(self):
        """The info whose controller id matches the slot is found."""
        handler, editor = _make_handler()
        controller_info = _connect_controller(editor)

        assert handler.find_controller_info(CONTROLLER_ID) is controller_info
        assert handler.find_controller_info(3) is None


# ── Both SDL layers, through the engine (the owner's root fix, 2026-12-07) ───────────────────
#
# These run the real editor in the engine's harness on stand-in devices
# (tests/input/stand_in_devices.py), in --input-mode auto unless they say otherwise: events go
# through GameEngine dispatch, and the frame's input snapshot follows them layer by layer
# (PostedPolledInput). Bitmappy reads only mapped game controllers (Scene.input_devices), each
# from its own controller layer; an unmapped joystick gets no slot.

MANAGER_LOGGER = 'game.tools.multi_controller_manager'
UNMAPPED_MESSAGE = 'has no game-controller mapping'
# How close a trigger read must be to its pull (one step of SDL's int scale is 1/32767)
TRIGGER_TOLERANCE = 1e-3
# Past TriggerDetector.DEBOUNCE_TIME, so a second pull counts (the harness clock stands still)
PAST_THE_DEBOUNCE_SECONDS = 1.0
# Four mapped pads, one at instance id 0 (SDL numbers instance ids from 0) and one at a high id,
# beside the unmapped stick at device index 0
FOUR_PADS = tuple(
    dataclasses.replace(STAND_IN_PAD, device_index=device_index, instance_id=instance_id)
    for device_index, instance_id in ((1, 0), (2, 9), (3, 21), (4, 4000))
)
FIFTH_PAD = dataclasses.replace(STAND_IN_PAD, device_index=5, instance_id=77)
# Five mapped pads at device indexes 0..4, as SDL numbers the devices present at the start, so a
# device-added event can name each one's index again
HOT_PLUG_PADS = tuple(
    dataclasses.replace(STAND_IN_PAD, device_index=device_index, instance_id=30 + device_index)
    for device_index in range(5)
)


def runs_the_editor_on_devices(test_class):
    """The marks a test class running (and so drawing) the real editor on stand-ins needs."""
    test_class = pytest.mark.draws_frames(test_class)
    return pytest.mark.black_frame_expected(
        reason='the controller-layer tests inspect controller state, not the screen'
    )(test_class)


def _slots(editor: DeviceDrivenEditor) -> dict[int, int]:
    """Return Bitmappy's controller slots, by instance id (the devices it uses).

    Returns:
        Instance id to slot.

    """
    return {
        instance_id: info.controller_id
        for instance_id, info in editor.scene.multi_controller_manager.controllers.items()
    }


def _assert_every_selection_has_a_mode(editor: DeviceDrivenEditor) -> None:
    """Every slot with a selection has a mode, so its presses reach a strategy."""
    scene = editor.scene
    assert all(
        scene.mode_switcher.get_controller_mode(slot) is not None
        for slot in scene.controller_selections
    )


def _assign_pad(editor: DeviceDrivenEditor, *, instance_id: int = STAND_IN_PAD.instance_id) -> int:
    """Press the pad's A on the controller layer, so it is assigned; return its slot.

    Returns:
        The pad's slot.

    """
    editor.controller_press(instance_id=instance_id, button=pygame.CONTROLLER_BUTTON_A)
    return required(
        editor.scene.multi_controller_manager.get_controller_id(instance_id),
        what=f'the slot of instance {instance_id}',
    )


def _trigger_value(fraction: float) -> int:
    """Return a controller-layer trigger position for a pull fraction (SDL's 0..32767 scale).

    Returns:
        The position.

    """
    return round(fraction * TRIGGER_FULLY_PULLED)


@runs_the_editor_on_devices
class TestMappedControllersOnly:
    """Bitmappy's slots come from the engine's mapped controllers (Scene.input_devices)."""

    @pytest.mark.expected_log('WARNING', MANAGER_LOGGER, UNMAPPED_MESSAGE)
    def test_an_unmapped_stick_takes_no_slot_and_the_pad_takes_slot_0(self):
        """The stick (device index 0, scanned first) used to take slot 0, the pad slot 1."""
        with running_editor_with_devices(descriptors=[STAND_IN_STICK, STAND_IN_PAD]) as editor:
            slot = _assign_pad(editor)

            assert _slots(editor) == {STAND_IN_PAD.instance_id: 0}
            assert slot == 0

    def test_a_lone_stand_in_pad_is_found(self):
        """STAND_IN_PAD alone (device index 1 beside a stick) is found, as SDL's index 0."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            _assign_pad(editor)

            assert _slots(editor) == {STAND_IN_PAD.instance_id: 0}

    @pytest.mark.expected_log('WARNING', MANAGER_LOGGER, UNMAPPED_MESSAGE, count=2)
    def test_in_joystick_mode_no_device_takes_a_slot_and_joystick_a_does_nothing(self):
        """--input-mode joystick: no controller layer, so no slot, and A acts on no one.

        Joystick A used to hand the pad's instance id (9) to select_current_frame as a slot.
        """
        with running_editor_with_devices(
            descriptors=[STAND_IN_STICK, STAND_IN_PAD], input_mode=InputMode.JOYSTICK
        ) as editor:
            for button in range(STAND_IN_PAD.button_count):
                editor.run_frame(
                    pygame.event.Event(
                        pygame.JOYBUTTONDOWN,
                        instance_id=STAND_IN_PAD.instance_id,
                        joy=STAND_IN_PAD.device_index,
                        button=button,
                    )
                )

            assert _slots(editor) == {}
            assert editor.scene.controller_selections == {}
            assert editor.scene.mode_switcher.controller_modes == {}

    @pytest.mark.expected_log('WARNING', MANAGER_LOGGER, UNMAPPED_MESSAGE)
    @pytest.mark.parametrize('pad', FOUR_PADS, ids=lambda pad: f'instance-{pad.instance_id}')
    def test_each_of_four_pads_presses_into_its_own_slot(self, pad):
        """Four mapped pads take slots 0..3 in device order; the stick shifts none of them.

        Instance id 0 and a high instance id map to their own slot (the joystick A path used
        the instance id itself as the slot, so instance 0 acted on slot 0's owner).
        """
        expected_slot = FOUR_PADS.index(pad)
        with running_editor_with_devices(descriptors=[STAND_IN_STICK, *FOUR_PADS]) as editor:
            slot = _assign_pad(editor, instance_id=pad.instance_id)

            assert slot == expected_slot
            assert _slots(editor) == {
                each.instance_id: position for position, each in enumerate(FOUR_PADS)
            }
            assert editor.scene.controller_selections[expected_slot].instance_id == pad.instance_id
            # Only that pad's slot was assigned: no press reached another slot
            assert editor.scene.multi_controller_manager.assigned_controllers == {
                pad.instance_id: expected_slot
            }

    @pytest.mark.expected_log('WARNING', MANAGER_LOGGER, 'all 4 controller slots are taken')
    def test_a_fifth_mapped_pad_takes_no_slot(self):
        with running_editor_with_devices(descriptors=[*FOUR_PADS, FIFTH_PAD]) as editor:
            editor.controller_press(
                instance_id=FIFTH_PAD.instance_id, button=pygame.CONTROLLER_BUTTON_A
            )

            assert FIFTH_PAD.instance_id not in _slots(editor)
            assert FIFTH_PAD.instance_id not in (
                editor.scene.multi_controller_manager.assigned_controllers
            )
            assert all(
                selection.instance_id != FIFTH_PAD.instance_id
                for selection in editor.scene.controller_selections.values()
            )

    def test_hot_plug_remove_frees_the_slot_and_plugging_back_in_takes_it_again(self):
        """A pad unplugged leaves its slot; plugged back in, it is the free slot again."""
        first_pad, second_pad = FOUR_PADS[0], FOUR_PADS[1]
        first_pad, second_pad = (
            dataclasses.replace(first_pad, device_index=0),
            dataclasses.replace(second_pad, device_index=1),
        )
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            _assign_pad(editor, instance_id=second_pad.instance_id)
            assert _slots(editor) == {first_pad.instance_id: 0, second_pad.instance_id: 1}

            editor.unplug(instance_id=first_pad.instance_id)
            editor.run_frame()

            assert _slots(editor) == {second_pad.instance_id: 1}

            editor.plug_in(device_index=first_pad.device_index)
            editor.run_frame()
            slot = _assign_pad(editor, instance_id=first_pad.instance_id)

            assert slot == 0
            assert _slots(editor) == {first_pad.instance_id: 0, second_pad.instance_id: 1}


@runs_the_editor_on_devices
class TestHotPlugIsFollowedAtOnce:
    """Bitmappy follows a pad plugged in or unplugged from the very event that says so.

    The scan reads the engine's device list each time it is called: once per frame the editor
    draws, and once per controller button press (so a press in the frame its pad arrived finds
    it). The harness clock stands still, so none of these tests waits.
    """

    @pytest.mark.parametrize('frames_before_the_press', [0, 1])
    def test_a_press_in_the_frame_a_pad_is_plugged_in_or_the_next_takes_effect(
        self, frames_before_the_press
    ):
        """The pad's first press, Start, assigns and activates it, even in its arrival frame."""
        first_pad, second_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            editor.run_frame()
            editor.unplug(instance_id=first_pad.instance_id)
            editor.run_frame()
            assert _slots(editor) == {second_pad.instance_id: 1}

            editor.plug_in(device_index=first_pad.device_index)
            for _ in range(frames_before_the_press):
                editor.run_frame()
            editor.controller_press(
                instance_id=first_pad.instance_id, button=pygame.CONTROLLER_BUTTON_START
            )

            scene = editor.scene
            manager = scene.multi_controller_manager
            assert manager.assigned_controllers == {first_pad.instance_id: 0}
            assert scene.controller_selections[0].instance_id == first_pad.instance_id
            # The press reached Film Strip's strategy: Start activated the pad
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP
            assert scene.controller_selections[0].is_active()
            _assert_every_selection_has_a_mode(editor)

    def test_a_press_in_the_editors_first_frame_takes_effect(self):
        """A pad present at the start, pressed in the editor's very first frame, is set up."""
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            editor.controller_press(
                instance_id=pad.instance_id, button=pygame.CONTROLLER_BUTTON_START
            )

            scene = editor.scene
            assert scene.multi_controller_manager.assigned_controllers == {pad.instance_id: 0}
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP
            assert scene.controller_selections[0].is_active()
            _assert_every_selection_has_a_mode(editor)

    def test_an_unplugged_pad_loses_its_slot_at_once_and_a_late_press_does_nothing(self):
        first_pad, second_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            _assign_pad(editor, instance_id=second_pad.instance_id)
            selections_before = dict(editor.scene.controller_selections)

            editor.unplug(instance_id=first_pad.instance_id)
            # A press SDL queued before the removal arrives in the same frame
            late_press = (
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=first_pad,
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=True,
                ),
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=first_pad,
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=False,
                ),
            )
            editor.run_frame(
                *late_press,
                expected_discards=ExpectedDiscards(
                    events=late_press, reason='the pad is unplugged: the game no longer sees it'
                ),
            )

            manager = editor.scene.multi_controller_manager
            assert _slots(editor) == {second_pad.instance_id: 1}
            assert manager.assigned_controllers == {second_pad.instance_id: 1}
            assert 0 not in editor.scene.controller_selections
            assert editor.scene.controller_selections[1] is selections_before[1]

    @pytest.mark.expected_log(
        'WARNING', MANAGER_LOGGER, 'all 4 controller slots are taken', count=2
    )
    def test_two_pads_plugged_in_in_one_frame_each_take_a_slot_and_a_fifth_still_none(self):
        pads = HOT_PLUG_PADS
        with running_editor_with_devices(descriptors=pads) as editor:
            editor.run_frame()
            for pad in (pads[0], pads[1], pads[4]):
                editor.unplug(instance_id=pad.instance_id)
            editor.run_frame()
            assert _slots(editor) == {pads[2].instance_id: 2, pads[3].instance_id: 3}

            editor.plug_in(device_index=pads[0].device_index)
            editor.plug_in(device_index=pads[1].device_index)
            editor.run_frame(
                *(
                    pad_button(
                        input_mode=PAD_EDITOR_INPUT_MODE,
                        pad=pad,
                        button=pygame.CONTROLLER_BUTTON_A,
                        pressed=pressed,
                    )
                    for pad in (pads[0], pads[1])
                    for pressed in (True, False)
                )
            )

            assert _slots(editor) == {pad.instance_id: slot for slot, pad in enumerate(pads[:4])}
            manager = editor.scene.multi_controller_manager
            assert manager.assigned_controllers == {pads[0].instance_id: 0, pads[1].instance_id: 1}

            # The fifth is plugged back in: every slot is taken again, so it takes none
            editor.plug_in(device_index=pads[4].device_index)
            editor.controller_press(
                instance_id=pads[4].instance_id, button=pygame.CONTROLLER_BUTTON_A
            )

            assert pads[4].instance_id not in manager.controllers
            assert pads[4].instance_id not in manager.assigned_controllers

    def test_a_pad_plugged_back_in_under_a_new_instance_id_takes_the_slot_fresh(self):
        """SDL gives a replugged pad a new instance id: the old id goes, the new one starts fresh.

        The pad leaves slot 0 in CANVAS with L2 held and comes back as a new instance; its first
        press, in the frame it arrives, assigns it slot 0 in Film Strip with both triggers
        released, and nothing still names the old instance. The stand-in registry keeps the
        other pad at index 1, so the new instance takes index 2 (SDL would renumber).
        """
        first_pad, second_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        first_pad_again = dataclasses.replace(first_pad, device_index=2, instance_id=55)
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            scene = editor.scene
            slot = _assign_pad(editor, instance_id=first_pad.instance_id)
            editor.controller_axis(
                instance_id=first_pad.instance_id,
                axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
                value=TRIGGER_FULLY_PULLED,
            )
            assert scene.mode_switcher.get_controller_mode(slot) is ControllerMode.CANVAS

            editor.unplug(instance_id=first_pad.instance_id)
            editor.plug_in_new_device(descriptor=first_pad_again)
            editor.controller_press(
                instance_id=first_pad_again.instance_id, button=pygame.CONTROLLER_BUTTON_A
            )

            manager = scene.multi_controller_manager
            assert _slots(editor) == {first_pad_again.instance_id: 0, second_pad.instance_id: 1}
            assert manager.assigned_controllers == {first_pad_again.instance_id: 0}
            assert scene.controller_selections[0].instance_id == first_pad_again.instance_id
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP
            detector = scene.mode_switcher.trigger_detector
            assert (detector.get_trigger_state(0, 'L2'), detector.get_trigger_state(0, 'R2')) == (
                0.0,
                0.0,
            )
            assert scene.controller_handler.controller_drags == {}

    def test_a_pad_absent_at_the_start_is_picked_up_on_its_first_event(self):
        """A pad first plugged in after the editor started acts on a press in its arrival frame."""
        present_pad, later_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        with running_editor_with_devices(descriptors=[present_pad]) as editor:
            editor.run_frame()
            assert _slots(editor) == {present_pad.instance_id: 0}

            editor.plug_in_new_device(descriptor=later_pad)
            editor.controller_press(
                instance_id=later_pad.instance_id, button=pygame.CONTROLLER_BUTTON_A
            )

            manager = editor.scene.multi_controller_manager
            assert _slots(editor) == {present_pad.instance_id: 0, later_pad.instance_id: 1}
            assert manager.assigned_controllers == {later_pad.instance_id: 1}
            assert editor.scene.controller_selections[1].instance_id == later_pad.instance_id
            assert editor.scene.mode_switcher.get_strategy(1) is not None
            assert editor.scene.mode_switcher.get_controller_mode(1) is ControllerMode.FILM_STRIP

    def test_each_frame_reads_the_device_list_once_plus_once_per_button_press(self, mocker):
        first_pad, second_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            editor.run_frame()
            scans = mocker.spy(MultiControllerManager, 'scan_for_controllers')
            reads = mocker.spy(InputDevices, '__iter__')

            editor.run_frame()
            assert (scans.call_count, reads.call_count) == (1, 1)

            editor.run_frame(
                *(
                    pad_button(
                        input_mode=PAD_EDITOR_INPUT_MODE,
                        pad=pad,
                        button=pygame.CONTROLLER_BUTTON_X,
                        pressed=pressed,
                    )
                    for pad in (first_pad, second_pad)
                    for pressed in (True, False)
                )
            )
            assert (scans.call_count, reads.call_count) == (1 + 3, 1 + 3)


@runs_the_editor_on_devices
class TestTheFirstPressActsWhetherAOrStart:
    """A newly set up pad's first A selects its frame at once, and Start still activates it.

    The owner, 2026-12-07: "Both should work." The scan sets the pad up (an active selection on
    the first animation, Film Strip); the first press assigns the pad without replacing that
    selection, so A acts; the first A or Start gives the pad its color (TestStartStepsAPadsColor
    covers the later Starts).
    Each case runs for a pad present at the start (its press in the editor's first frame) and
    for one plugged in mid-session (its press in its arrival frame).
    """

    @staticmethod
    def _pad_arrives(editor: DeviceDrivenEditor, *, arrival: str) -> int:
        """Bring the pad in as the case says; return its instance id.

        Returns:
            The pad's instance id.

        """
        pad = HOT_PLUG_PADS[0]
        if arrival == 'plugged_in_mid_session':
            editor.run_frame()
            editor.plug_in_new_device(descriptor=pad)
        return pad.instance_id

    @staticmethod
    def _descriptors(arrival: str) -> list:
        return [HOT_PLUG_PADS[0]] if arrival == 'present_at_the_start' else []

    @pytest.mark.parametrize('arrival', ['present_at_the_start', 'plugged_in_mid_session'])
    def test_a_first_press_of_a_selects_the_pads_frame(self, arrival, mocker):
        with running_editor_with_devices(descriptors=self._descriptors(arrival)) as editor:
            scene = editor.scene
            selections_shown = mocker.spy(scene, 'update_film_strip_selection_state')
            instance_id = self._pad_arrives(editor, arrival=arrival)

            editor.controller_press(instance_id=instance_id, button=pygame.CONTROLLER_BUTTON_A)

            selection = scene.controller_selections[0]
            first_animation = next(iter(scene.film_strips))
            assert selection.instance_id == instance_id
            assert selection.is_active()
            assert selection.get_selection() == (first_animation, 0)
            assert selections_shown.call_count == 1
            assert (scene.selected_animation, scene.selected_frame) == (first_animation, 0)
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP
            # A first makes the pad visible too: its color, once, and its film strip indicator
            manager = scene.multi_controller_manager
            pad_color = manager.CONTROLLER_COLORS[0]
            assert manager.controllers[instance_id].color == pad_color
            # The first free color, given once
            assert [info.color for info in manager.controllers.values()] == [pad_color]
            editor.settle()
            assert pad_color in editor.film_strip_indicator_row_colors(
                animation=first_animation, frame=0
            )

    def test_a_press_on_a_slot_left_without_a_selection_sets_it_up(self):
        """A press on a known slot that lost its selection sets the slot up, so the press acts.

        The slot lost it as in a scene recreated around the manager, before any render.
        """
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            scene = editor.scene
            editor.run_frame()
            # The recreated scene has neither the slot's selection nor its mode
            del scene.controller_selections[0]
            scene.mode_switcher.unregister_controller(0)

            editor.controller_press(instance_id=pad.instance_id, button=pygame.CONTROLLER_BUTTON_A)

            selection = scene.controller_selections[0]
            assert selection.is_active()
            assert selection.get_selection() == (next(iter(scene.film_strips)), 0)
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP
            manager = scene.multi_controller_manager
            assert manager.controllers[pad.instance_id].color == manager.CONTROLLER_COLORS[0]

    @pytest.mark.parametrize('arrival', ['present_at_the_start', 'plugged_in_mid_session'])
    def test_a_first_press_of_start_activates_and_colors_the_pad(self, arrival):
        with running_editor_with_devices(descriptors=self._descriptors(arrival)) as editor:
            scene = editor.scene
            instance_id = self._pad_arrives(editor, arrival=arrival)

            editor.controller_press(instance_id=instance_id, button=pygame.CONTROLLER_BUTTON_START)

            manager = scene.multi_controller_manager
            assert scene.controller_selections[0].is_active()
            assert manager.controllers[instance_id].color == manager.CONTROLLER_COLORS[0]
            assert [info.color for info in manager.controllers.values()] == [
                manager.CONTROLLER_COLORS[0]
            ]

    @pytest.mark.parametrize('arrival', ['present_at_the_start', 'plugged_in_mid_session'])
    @pytest.mark.parametrize(
        ('buttons', 'color_index'),
        [
            ((pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_A), 0),
            ((pygame.CONTROLLER_BUTTON_START, pygame.CONTROLLER_BUTTON_A), 0),
            # A gives the color; the Start after it is a later Start, so it steps
            ((pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_START), 1),
            ((pygame.CONTROLLER_BUTTON_START, pygame.CONTROLLER_BUTTON_START), 1),
        ],
        ids=['a_then_a', 'start_then_a', 'a_then_start', 'start_then_start'],
    )
    def test_a_and_start_in_either_order_leave_one_active_selection_with_one_color(
        self, arrival, buttons, color_index
    ):
        with running_editor_with_devices(descriptors=self._descriptors(arrival)) as editor:
            scene = editor.scene
            instance_id = self._pad_arrives(editor, arrival=arrival)
            for button in buttons:
                editor.controller_press(instance_id=instance_id, button=button)
            editor.run_frame()

            manager = scene.multi_controller_manager
            assert list(scene.controller_selections) == [0]
            assert scene.controller_selections[0].instance_id == instance_id
            assert scene.controller_selections[0].is_active()
            assert manager.controllers[instance_id].color == manager.CONTROLLER_COLORS[color_index]
            assert len(manager.controllers) == 1
            _assert_every_selection_has_a_mode(editor)


@runs_the_editor_on_devices
class TestStartStepsAPadsColor:
    """The first A or Start gives a pad its color; each later Start moves it to the next free one.

    The owner, 2026-12-07 ("Yes"): pressing Start again re-colors a pad (the documented
    behavior); A never re-colors. "Next free" skips the colors other pads hold and wraps after
    Yellow. A slot a pad left and then took again starts fresh, uncolored.
    """

    @staticmethod
    def _color_of(editor: DeviceDrivenEditor, *, instance_id: int) -> tuple[int, int, int]:
        """Return the color the manager holds for the pad.

        Returns:
            The pad's RGB color.

        """
        return editor.scene.multi_controller_manager.controllers[instance_id].color

    @staticmethod
    def _press(editor: DeviceDrivenEditor, *, pad: DeviceDescriptor, button: int) -> None:
        editor.controller_press(instance_id=pad.instance_id, button=button)

    def test_later_starts_step_the_color_and_wrap_after_yellow(self):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            colors = editor.scene.multi_controller_manager.CONTROLLER_COLORS
            seen = []
            for _ in range(len(colors) + 1):
                self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
                seen.append(self._color_of(editor, instance_id=pad.instance_id))

            assert seen == [*colors, colors[0]]

    @pytest.mark.parametrize(
        'first_button',
        [pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_START],
        ids=['a_first', 'start_first'],
    )
    def test_a_never_re_colors_a_pad(self, first_button):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            colors = editor.scene.multi_controller_manager.CONTROLLER_COLORS
            self._press(editor, pad=pad, button=first_button)
            for _ in range(3):
                self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_A)

            assert self._color_of(editor, instance_id=pad.instance_id) == colors[0]

    def test_a_pad_that_started_by_a_is_stepped_by_a_later_start(self):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            colors = editor.scene.multi_controller_manager.CONTROLLER_COLORS
            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_A)
            assert self._color_of(editor, instance_id=pad.instance_id) == colors[0]

            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)

            assert self._color_of(editor, instance_id=pad.instance_id) == colors[1]

    def test_the_collision_managers_indicator_follows_the_pads_color_on_every_start(self):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            scene = editor.scene
            for _ in range(3):
                self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
                indicators = scene.visual_collision_manager.get_visible_indicators()
                assert [indicator.color for indicator in indicators] == [
                    self._color_of(editor, instance_id=pad.instance_id)
                ]

    def test_a_re_color_marks_the_film_strips_dirty_so_they_redraw(self, mocker):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            scene = editor.scene
            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
            marks = [mocker.spy(strip, 'mark_dirty') for strip in scene.film_strips.values()]

            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)

            assert marks
            assert all(mark.call_count >= 1 for mark in marks)

    def test_start_skips_the_colors_other_pads_hold(self):
        first_pad, second_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            colors = editor.scene.multi_controller_manager.CONTROLLER_COLORS
            self._press(editor, pad=first_pad, button=pygame.CONTROLLER_BUTTON_START)
            self._press(editor, pad=second_pad, button=pygame.CONTROLLER_BUTTON_START)
            assert self._color_of(editor, instance_id=first_pad.instance_id) == colors[0]
            assert self._color_of(editor, instance_id=second_pad.instance_id) == colors[1]

            # Green is held by the second pad, so the first pad steps from Red to Blue
            self._press(editor, pad=first_pad, button=pygame.CONTROLLER_BUTTON_START)

            assert self._color_of(editor, instance_id=first_pad.instance_id) == colors[2]
            assert self._color_of(editor, instance_id=second_pad.instance_id) == colors[1]

    def test_no_two_pads_ever_share_a_color_however_they_press_start(self):
        pads = HOT_PLUG_PADS[:3]
        with running_editor_with_devices(descriptors=list(pads)) as editor:
            for pad in pads:
                self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
            for round_index in range(9):
                pad = pads[round_index % len(pads)]
                self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
                held = [self._color_of(editor, instance_id=each.instance_id) for each in pads]
                assert len(set(held)) == len(held)

    def test_start_with_every_color_held_leaves_the_pad_as_it_is(self):
        pads = HOT_PLUG_PADS[:4]
        with running_editor_with_devices(descriptors=list(pads)) as editor:
            for pad in pads:
                self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
            before = [self._color_of(editor, instance_id=pad.instance_id) for pad in pads]

            self._press(editor, pad=pads[0], button=pygame.CONTROLLER_BUTTON_START)

            assert [self._color_of(editor, instance_id=pad.instance_id) for pad in pads] == before

    def test_a_forgotten_and_returned_slot_starts_fresh(self):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            for _ in range(2):
                self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
            editor.unplug(instance_id=pad.instance_id)
            editor.run_frame()
            editor.plug_in(device_index=pad.device_index)
            editor.run_frame()
            assert self._color_of(editor, instance_id=pad.instance_id) == NO_COLOR_YET

            # Its first A colors it; a later A does not; a later Start steps it
            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_A)
            colored = self._color_of(editor, instance_id=pad.instance_id)
            assert colored != NO_COLOR_YET
            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_A)
            assert self._color_of(editor, instance_id=pad.instance_id) == colored
            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
            assert self._color_of(editor, instance_id=pad.instance_id) != colored

    def test_a_pad_plugged_back_in_alone_takes_red_again(self):
        """No pad holds Red, so a pad back in under a new instance id takes Red, not Green.

        The owner, 2026-12-07, on a real DualSense: "Unplug/replug turned me from red into green".
        """
        pad = HOT_PLUG_PADS[0]
        pad_again = dataclasses.replace(pad, device_index=1, instance_id=55)
        with running_editor_with_devices(descriptors=[pad]) as editor:
            colors = editor.scene.multi_controller_manager.CONTROLLER_COLORS
            self._press(editor, pad=pad, button=pygame.CONTROLLER_BUTTON_START)
            assert self._color_of(editor, instance_id=pad.instance_id) == colors[0]
            editor.unplug(instance_id=pad.instance_id)
            editor.run_frame()
            editor.plug_in_new_device(descriptor=pad_again)
            editor.run_frame()

            self._press(editor, pad=pad_again, button=pygame.CONTROLLER_BUTTON_A)

            assert self._color_of(editor, instance_id=pad_again.instance_id) == colors[0]

    @pytest.mark.parametrize(
        'first_button',
        [pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_START],
        ids=['a_first', 'start_first'],
    )
    def test_a_new_pad_takes_the_first_color_no_pad_holds(self, first_button):
        """Red and Green held, Red leaves: a new pad takes Red, the first free color.

        The owner, 2026-12-07: a pad's first color is the first color no present pad holds,
        not the next in a count of activations (which gave Blue here).
        """
        red_pad, green_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        new_pad = dataclasses.replace(HOT_PLUG_PADS[2], instance_id=77)
        with running_editor_with_devices(descriptors=[red_pad, green_pad]) as editor:
            colors = editor.scene.multi_controller_manager.CONTROLLER_COLORS
            self._press(editor, pad=red_pad, button=pygame.CONTROLLER_BUTTON_START)
            self._press(editor, pad=green_pad, button=pygame.CONTROLLER_BUTTON_START)
            assert self._color_of(editor, instance_id=green_pad.instance_id) == colors[1]
            editor.unplug(instance_id=red_pad.instance_id)
            editor.run_frame()
            editor.plug_in_new_device(descriptor=new_pad)
            editor.run_frame()

            self._press(editor, pad=new_pad, button=first_button)

            assert self._color_of(editor, instance_id=new_pad.instance_id) == colors[0]
            assert self._color_of(editor, instance_id=green_pad.instance_id) == colors[1]


@runs_the_editor_on_devices
class TestAFreedSlotStartsFresh:
    """A pad that takes a slot another pad freed starts in that slot's fresh state.

    Slots are the lowest free one, so a slot is routinely taken by a different pad. Everything
    Bitmappy keeps per slot (mode, trigger state, selection, drag, movements, indicators) goes
    with the pad that left; the next occupant must not inherit a mode, a held trigger or a drag
    (the review's probe: pad B in slot 0 stayed in CANVAS with L2 at 1.0, so its first A painted
    and its first L2 pull was swallowed).
    """

    def test_a_different_pad_in_a_freed_slot_starts_in_the_fresh_state(self):
        first_pad = dataclasses.replace(STAND_IN_PAD, device_index=0, instance_id=3)
        second_pad = dataclasses.replace(STAND_IN_PAD, device_index=1, instance_id=4)
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            scene = editor.scene
            # The first pad takes slot 0, then pulls L2 fully and holds it: CANVAS
            slot = _assign_pad(editor, instance_id=first_pad.instance_id)
            editor.controller_axis(
                instance_id=first_pad.instance_id,
                axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
                value=TRIGGER_FULLY_PULLED,
            )
            assert slot == 0
            assert scene.mode_switcher.get_controller_mode(slot) is ControllerMode.CANVAS
            # ...and holds A: a drag in progress
            editor.run_frame(
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=first_pad,
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=True,
                )
            )
            assert scene.controller_handler.controller_drags[slot]['active'] is True
            history = scene.undo_redo_manager
            undo_steps_while_dragging = editor.undo_steps()
            editor_steps_while_dragging = len(history.undo_stack)

            # Both leave; the second pad comes back alone and takes the freed slot 0
            editor.unplug(instance_id=first_pad.instance_id)
            editor.unplug(instance_id=second_pad.instance_id)
            editor.run_frame()
            # While slot 0 is empty, nothing is kept for it
            assert scene.mode_switcher.get_controller_mode(0) is None
            assert 0 not in scene.controller_selections
            assert 0 not in scene.mode_switcher.trigger_detector.last_trigger_states
            assert 0 not in scene.controller_handler.controller_drags
            assert 0 not in scene.visual_collision_manager.indicators
            # The drag ended as a release would: its paint is one undo step; the slot's own
            # controller steps (its mode change) left the history with it
            editor_steps_dropped = editor_steps_while_dragging - len(history.undo_stack)
            assert editor_steps_dropped == 1
            assert editor.undo_steps() == undo_steps_while_dragging + 1 - editor_steps_dropped
            editor.plug_in(device_index=second_pad.device_index)
            editor.run_frame()

            assert _slots(editor) == {second_pad.instance_id: 0}
            detector = scene.mode_switcher.trigger_detector
            assert detector.get_trigger_state(0, 'L2') == 0.0
            assert detector.get_trigger_state(0, 'R2') == 0.0
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP
            assert all(
                selection.instance_id != first_pad.instance_id
                for selection in scene.controller_selections.values()
            )
            assert scene.controller_handler.controller_drags == {}
            assert (
                scene.controller_handler.is_controller_button_held(0, pygame.CONTROLLER_BUTTON_A)
                is False
            )

            # Its first A press paints nothing; its first L2 pull steps the mode
            pixels_before = [tuple(pixel) for pixel in scene.canvas.pixels]
            _assign_pad(editor, instance_id=second_pad.instance_id)
            assert [tuple(pixel) for pixel in scene.canvas.pixels] == pixels_before
            assert scene.controller_handler.controller_drags == {}
            assert scene.controller_selections[0].instance_id == second_pad.instance_id
            advance_frame_clock(seconds=PAST_THE_DEBOUNCE_SECONDS)
            editor.controller_axis(
                instance_id=second_pad.instance_id,
                axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
                value=TRIGGER_FULLY_PULLED,
            )

            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.CANVAS

    def test_a_new_pad_never_redoes_the_steps_of_the_pad_that_left(self):
        """A step the departed pad undid is not redone onto the pad that takes its slot.

        The replug triage's probe: pad A enters Canvas, Ctrl+Z puts it back in Film Strip, A is
        unplugged and pad B takes slot 0; Ctrl+Y switched B to Canvas. The owner, 2026-12-07: a
        freed slot's undo and redo steps go with it.
        """
        pad = HOT_PLUG_PADS[0]
        other_pad = dataclasses.replace(pad, device_index=1, instance_id=55)
        with running_editor_with_devices(descriptors=[pad]) as editor:
            scene = editor.scene
            _assign_pad(editor, instance_id=pad.instance_id)
            for position in (TRIGGER_FULLY_PULLED, 0):
                editor.controller_axis(
                    instance_id=pad.instance_id,
                    axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
                    value=position,
                )
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.CANVAS
            scene.handle_undo()
            editor.run_frame()
            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP
            editor.unplug(instance_id=pad.instance_id)
            editor.run_frame()
            editor.plug_in_new_device(descriptor=other_pad)
            editor.run_frame()
            assert scene.controller_selections[0].instance_id == other_pad.instance_id

            scene.handle_redo()
            editor.run_frame()

            assert scene.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP

    def test_a_freed_slots_steps_leave_the_history_and_its_order(self):
        """No undo or redo step names a freed slot, and the history's order still matches it.

        Each step on the editor's stack has one entry in its timeline, so dropping a step drops
        its entry: the timeline counts as many editor entries as the stack holds steps.
        """
        from bitmappy.history.commands import ControllerModeCommand, ControllerPositionCommand
        from bitmappy.history.undo_redo import EDITOR_STACK

        pads = HOT_PLUG_PADS[:2]
        with running_editor_with_devices(descriptors=list(pads)) as editor:
            scene = editor.scene
            history = scene.undo_redo_manager
            for pad in pads:
                _assign_pad(editor, instance_id=pad.instance_id)
                for position in (TRIGGER_FULLY_PULLED, 0):
                    editor.controller_axis(
                        instance_id=pad.instance_id,
                        axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
                        value=position,
                    )
                advance_frame_clock(seconds=PAST_THE_DEBOUNCE_SECONDS)
            editor.controller_press(
                instance_id=pads[0].instance_id, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT
            )
            scene.handle_undo()
            editor.run_frame()

            def slots_named(stack):
                return [
                    command.controller_id
                    for command in stack
                    if isinstance(command, (ControllerModeCommand, ControllerPositionCommand))
                ]

            assert 0 in slots_named(history.undo_stack) + slots_named(history.redo_stack)

            editor.unplug(instance_id=pads[0].instance_id)
            editor.run_frame()

            assert 0 not in slots_named(history.undo_stack) + slots_named(history.redo_stack)
            # The other pad's steps stay
            assert 1 in slots_named(history.undo_stack)
            assert history.undo_timeline.count(EDITOR_STACK) == len(history.undo_stack)
            assert history.redo_timeline.count(EDITOR_STACK) == len(history.redo_stack)

    def test_a_freed_slot_loses_its_slider_indicator(self):
        """A pad that leaves in a slider mode takes its slider indicator with it."""
        first_pad, second_pad = HOT_PLUG_PADS[0], HOT_PLUG_PADS[1]
        with running_editor_with_devices(descriptors=[first_pad, second_pad]) as editor:
            scene = editor.scene
            handler = scene.controller_handler
            slot = _assign_pad(editor, instance_id=first_pad.instance_id)
            # Start activates it (only an active controller shows on a slider)
            editor.controller_press(
                instance_id=first_pad.instance_id, button=pygame.CONTROLLER_BUTTON_START
            )
            # Two L2 pulls: Film Strip to Canvas, then Canvas to the first slider
            for _ in range(2):
                for position in (TRIGGER_FULLY_PULLED, 0):
                    editor.controller_axis(
                        instance_id=first_pad.instance_id,
                        axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
                        value=position,
                    )
                advance_frame_clock(seconds=PAST_THE_DEBOUNCE_SECONDS)
            editor.run_frame()
            assert scene.mode_switcher.get_controller_mode(slot) in SLIDER_MODES_TOP_TO_BOTTOM
            indicator = handler.slider_indicators[slot]
            assert indicator in scene.all_sprites

            editor.unplug(instance_id=first_pad.instance_id)
            editor.run_frame()

            assert slot not in handler.slider_indicators
            assert indicator not in scene.all_sprites


@runs_the_editor_on_devices
class TestUnplugAndReplugOnTheScreen:
    """What the player sees when a pad is unplugged and plugged back in (the owner, 2026-12-07).

    The owner, on a real DualSense: unplugged while painting in Canvas mode, "the gamepad icon
    stays on the screen"; plugged back in (SDL gives it a new instance id), nothing changes; its
    first Start makes the old icon go, and the pad comes back Green, though no pad holds Red.
    These read the display after idle frames, as the player sees it.
    """

    @staticmethod
    def _enter_canvas_mode(editor: DeviceDrivenEditor, *, instance_id: int) -> None:
        """Pull L2 fully and release it: Film Strip to Canvas."""
        for position in (TRIGGER_FULLY_PULLED, 0):
            editor.controller_axis(
                instance_id=instance_id, axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT, value=position
            )
        advance_frame_clock(seconds=PAST_THE_DEBOUNCE_SECONDS)

    def test_a_pad_unplugged_in_canvas_mode_leaves_no_marker_on_the_canvas(self):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            editor.controller_press(
                instance_id=pad.instance_id, button=pygame.CONTROLLER_BUTTON_START
            )
            editor.settle()
            canvas_without_a_marker = editor.canvas_screen_digest()
            self._enter_canvas_mode(editor, instance_id=pad.instance_id)
            editor.settle()
            assert editor.scene.mode_switcher.get_controller_mode(0) is ControllerMode.CANVAS
            # The pad's marker shows on the canvas (else the check below proves nothing)
            assert editor.canvas_screen_digest() != canvas_without_a_marker

            editor.unplug(instance_id=pad.instance_id)
            editor.settle()

            assert editor.canvas_screen_digest() == canvas_without_a_marker

    def test_a_pad_unplugged_in_film_strip_mode_leaves_no_triangle_on_the_strip(self):
        pad = HOT_PLUG_PADS[0]
        with running_editor_with_devices(descriptors=[pad]) as editor:
            scene = editor.scene
            colors = scene.multi_controller_manager.CONTROLLER_COLORS
            editor.controller_press(
                instance_id=pad.instance_id, button=pygame.CONTROLLER_BUTTON_START
            )
            editor.settle()
            first_animation = next(iter(scene.film_strips))
            assert colors[0] in editor.film_strip_indicator_row_colors(
                animation=first_animation, frame=0
            )

            editor.unplug(instance_id=pad.instance_id)
            editor.settle()

            assert colors[0] not in editor.film_strip_indicator_row_colors(
                animation=first_animation, frame=0
            )

    def test_the_owners_unplug_replug_start_sequence_on_the_screen(self):
        """Unplug in Canvas: the marker goes; replug: nothing of the pad shows; Start: Red."""
        pad = HOT_PLUG_PADS[0]
        pad_again = dataclasses.replace(pad, device_index=1, instance_id=55)
        with running_editor_with_devices(descriptors=[pad]) as editor:
            scene = editor.scene
            manager = scene.multi_controller_manager
            colors = manager.CONTROLLER_COLORS
            first_animation = next(iter(scene.film_strips))
            editor.controller_press(
                instance_id=pad.instance_id, button=pygame.CONTROLLER_BUTTON_START
            )
            assert manager.controllers[pad.instance_id].color == colors[0]
            editor.settle()
            canvas_without_a_marker = editor.canvas_screen_digest()
            self._enter_canvas_mode(editor, instance_id=pad.instance_id)
            editor.settle()
            assert editor.canvas_screen_digest() != canvas_without_a_marker

            editor.unplug(instance_id=pad.instance_id)
            editor.settle()
            assert editor.canvas_screen_digest() == canvas_without_a_marker, 'unplugged'

            editor.plug_in_new_device(descriptor=pad_again)
            editor.settle()
            assert editor.canvas_screen_digest() == canvas_without_a_marker, 'plugged back in'

            editor.controller_press(
                instance_id=pad_again.instance_id, button=pygame.CONTROLLER_BUTTON_START
            )
            editor.settle()
            assert editor.canvas_screen_digest() == canvas_without_a_marker, 'after Start'
            assert manager.controllers[pad_again.instance_id].color == colors[0]
            row = editor.film_strip_indicator_row_colors(animation=first_animation, frame=0)
            assert colors[0] in row
            assert colors[1] not in row


# Unplug/replug sequences for the conservation invariants. Each step names a pad by its place in
# the sequence's pad list; 'replug' brings that pad back as a new device (SDL gives a replugged
# pad a new instance id), 'undo' is the editor's Ctrl+Z.
UNPLUG_REPLUG_SEQUENCES = {
    'the_owners_run': (
        1,
        [('start', 0), ('canvas', 0), ('unplug', 0), ('replug', 0), ('start', 0)],
    ),
    'two_pads_the_first_leaves_and_returns': (
        2,
        [
            ('start', 0),
            ('start', 1),
            ('canvas', 0),
            ('unplug', 0),
            ('replug', 0),
            ('a', 0),
            ('canvas', 0),
        ],
    ),
    'two_pads_the_second_leaves_first': (
        2,
        [
            ('a', 0),
            ('start', 1),
            ('canvas', 1),
            ('unplug', 1),
            ('start', 0),
            ('replug', 1),
            ('a', 1),
        ],
    ),
    'three_pads_two_leave_and_return_in_the_other_order': (
        3,
        [
            ('start', 0),
            ('start', 1),
            ('start', 2),
            ('canvas', 1),
            ('unplug', 1),
            ('unplug', 0),
            ('replug', 1),
            ('start', 1),
            ('replug', 0),
            ('a', 0),
        ],
    ),
    'a_pad_leaves_with_an_undone_step': (
        2,
        [
            ('start', 0),
            ('canvas', 0),
            ('start', 1),
            ('canvas', 1),
            ('undo', 1),
            ('unplug', 1),
            ('replug', 1),
            ('start', 1),
        ],
    ),
}


class _PadState(NamedTuple):
    """What the screen shows of one pad: its slot, device, color and mode."""

    slot: int
    descriptor: DeviceDescriptor
    color: tuple[int, int, int]
    mode: ControllerMode | None


def _pad_states(
    editor: DeviceDrivenEditor, *, descriptors: dict[int, DeviceDescriptor]
) -> list[_PadState]:
    """Return every pad holding a slot, in slot order.

    Args:
        editor: The running editor.
        descriptors: Every pad plugged in so far, by instance id.

    Returns:
        The pads' states.

    """
    scene = editor.scene
    return sorted(
        (
            _PadState(
                slot=info.controller_id,
                descriptor=descriptors[instance_id],
                color=info.color,
                mode=scene.mode_switcher.get_controller_mode(info.controller_id),
            )
            for instance_id, info in scene.multi_controller_manager.controllers.items()
        ),
        key=lambda state: state.slot,
    )


def _slots_named_by_per_slot_state(editor: DeviceDrivenEditor) -> dict[str, set[int]]:
    """Return the slots each per-slot container of the editor names.

    Returns:
        Container name to the slots it holds.

    """
    from bitmappy.history.commands import ControllerModeCommand, ControllerPositionCommand

    scene = editor.scene
    handler = scene.controller_handler
    detector = scene.mode_switcher.trigger_detector
    collisions = scene.visual_collision_manager
    history = scene.undo_redo_manager
    return {
        'selections': set(scene.controller_selections),
        'modes': set(scene.mode_switcher.controller_modes),
        'trigger states': set(detector.last_trigger_states),
        'trigger times': set(detector.last_trigger_times),
        'drags': set(handler.controller_drags),
        'canvas movements': set(handler.canvas_continuous_movements),
        'slider adjustments': set(handler.slider_continuous_adjustments),
        'slider indicators': set(handler.slider_indicators),
        'slider indicator sprites': set(handler.slider_indicator_sprites),
        'collision indicators': set(collisions.indicators),
        'film strip collision indicators': set(collisions.film_strip_indicators),
        'canvas collision indicators': set(collisions.canvas_indicators),
        'slider collision indicators': set(collisions.slider_indicators),
        'film strip selections': {
            slot
            for controllers in handler.film_strip_controller_selections.values()
            for slot in controllers
        },
        'history steps': {
            step.controller_id
            for step in [*history.undo_stack, *history.redo_stack]
            if isinstance(step, (ControllerModeCommand, ControllerPositionCommand))
        },
    }


def _assert_each_first_color_is_the_first_free_one(
    editor: DeviceDrivenEditor, *, colors_before: dict[int, tuple[int, int, int]], where: str
) -> None:
    """Each pad gray before the step and colored after it holds the first color no other holds."""
    manager = editor.scene.multi_controller_manager
    for instance_id, info in manager.controllers.items():
        newly_colored = (
            colors_before.get(instance_id, NO_COLOR_YET) == NO_COLOR_YET
            and info.color != NO_COLOR_YET
        )
        if not newly_colored:
            continue
        held_by_others = {
            other.color for other in manager.controllers.values() if other is not info
        }
        first_free = next(
            color for color in manager.CONTROLLER_COLORS if color not in held_by_others
        )
        assert info.color == first_free, f'{where}: first color {info.color}, not {first_free}'


def _pull_left_trigger(editor: DeviceDrivenEditor, *, instance_id: int) -> None:
    """Pull L2 fully and release it (one mode step forward), past the debounce."""
    for position in (TRIGGER_FULLY_PULLED, 0):
        editor.controller_axis(
            instance_id=instance_id, axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT, value=position
        )
    advance_frame_clock(seconds=PAST_THE_DEBOUNCE_SECONDS)


def _screen_bytes() -> bytes:
    """The whole display's RGB bytes: what the player sees."""
    return pygame.image.tobytes(
        required(pygame.display.get_surface(), what='the display surface'), 'RGB'
    )


def _placeholder_pad(slot: int) -> DeviceDescriptor:
    """A stand-in pad that holds a slot no pad holds, until it leaves.

    Returns:
        Its descriptor.

    """
    return dataclasses.replace(STAND_IN_PAD, device_index=slot, instance_id=900 + slot)


def _descriptors_filling_the_slots(states: list[_PadState]) -> list[DeviceDescriptor]:
    """Each held pad at its slot's device index, a placeholder in each slot below left empty.

    Returns:
        The descriptors, in slot order.

    """
    held = {state.slot: state.descriptor for state in states}
    return [
        dataclasses.replace(held[slot], device_index=slot)
        if slot in held
        else _placeholder_pad(slot)
        for slot in range(max(held, default=-1) + 1)
    ]


def _press_start_until_colored(editor: DeviceDrivenEditor, *, state: _PadState) -> None:
    """Press the pad's Start until it shows the state's color (the palette's length at most)."""
    manager = editor.scene.multi_controller_manager
    controller = manager.controllers[state.descriptor.instance_id]
    for _ in range(len(manager.CONTROLLER_COLORS) + 1):
        if controller.color == state.color:
            break
        editor.controller_press(
            instance_id=state.descriptor.instance_id, button=pygame.CONTROLLER_BUTTON_START
        )
    assert controller.color == state.color


def _fresh_editor_screen(states: list[_PadState], *, mocker) -> bytes:
    """Start a fresh editor, bring it to the pads' states, and return its settled screen.

    Placeholder pads fill the slots below the highest held one that no pad holds, then leave, so
    each pad takes its own slot; each colored pad's Start is pressed until it shows its color
    (colors are distinct, so it gets there); each pad in Canvas pulls L2 once. The editor gets
    its own MultiControllerManager singleton, as a fresh process would.

    Returns:
        The display's RGB bytes after idle frames.

    """
    mocker.patch.object(MultiControllerManager, '_instance', None)
    descriptors = _descriptors_filling_the_slots(states)
    held_slots = {state.slot for state in states}
    with running_editor_with_devices(descriptors=descriptors) as editor:
        editor.run_frame()
        for slot in range(len(descriptors)):
            if slot not in held_slots:
                editor.unplug(instance_id=_placeholder_pad(slot).instance_id)
        editor.run_frame()
        for state in states:
            if state.color != NO_COLOR_YET:
                _press_start_until_colored(editor, state=state)
        for state in states:
            if state.mode is ControllerMode.CANVAS:
                _pull_left_trigger(editor, instance_id=state.descriptor.instance_id)
        editor.settle()
        by_instance = {descriptor.instance_id: descriptor for descriptor in descriptors}
        assert _pad_states(editor, descriptors=by_instance) == [
            state._replace(descriptor=by_instance[state.descriptor.instance_id]) for state in states
        ]
        return _screen_bytes()


class _SequenceRun:
    """One unplug/replug sequence on the running editor: its pads and the steps it takes."""

    def __init__(self, editor: DeviceDrivenEditor, *, pad_count: int) -> None:
        """Hold the editor and the sequence's pads (the first ``pad_count`` hot-plug pads)."""
        self.editor = editor
        self.pads = list(HOT_PLUG_PADS[:pad_count])
        self.descriptors = {pad.instance_id: pad for pad in self.pads}
        self.next_device_index = len(HOT_PLUG_PADS)

    def take(self, *, action: str, pad_index: int) -> None:
        """Take one step on a pad, then settle."""
        editor = self.editor
        instance_id = self.pads[pad_index].instance_id
        if action == 'a':
            editor.controller_press(instance_id=instance_id, button=pygame.CONTROLLER_BUTTON_A)
        elif action == 'start':
            editor.controller_press(instance_id=instance_id, button=pygame.CONTROLLER_BUTTON_START)
        elif action == 'canvas':
            _pull_left_trigger(editor, instance_id=instance_id)
        elif action == 'undo':
            editor.scene.handle_undo()
        elif action == 'unplug':
            editor.unplug(instance_id=instance_id)
        else:
            self.replug(pad_index=pad_index)
        editor.settle()

    def replug(self, *, pad_index: int) -> None:
        """Plug the pad back in as a new device (SDL gives it a new instance id)."""
        returning = dataclasses.replace(
            self.pads[pad_index],
            device_index=self.next_device_index,
            instance_id=100 + self.next_device_index,
        )
        self.next_device_index += 1
        self.pads[pad_index] = returning
        self.descriptors[returning.instance_id] = returning
        self.editor.plug_in_new_device(descriptor=returning)


@pytest.mark.draws_frames
class TestUnplugReplugInvariants:
    """Conservation invariants over unplug and replug sequences (the replug review, 2026-12-07).

    After every step of each sequence, with the real editor on stand-in pads:
    - every per-slot container (selections, modes, trigger history, drags, movements, slider,
      collision and film strip indicators, undo and redo steps naming a slot) holds only slots
      a pad holds: a freed slot keeps nothing;
    - a pad colored in that step for the first time holds the first palette color no other pad
      holds;
    - the settled screen equals that of a freshly started editor brought to the same pads
      (slots, colors, modes): nothing a departed pad drew stays.
    """

    @pytest.mark.parametrize('sequence_name', sorted(UNPLUG_REPLUG_SEQUENCES))
    def test_every_step_keeps_the_invariants(self, sequence_name, mocker):
        pad_count, steps = UNPLUG_REPLUG_SEQUENCES[sequence_name]
        screens: list[tuple[str, list[_PadState], bytes]] = []
        with running_editor_with_devices(descriptors=list(HOT_PLUG_PADS[:pad_count])) as editor:
            run = _SequenceRun(editor, pad_count=pad_count)
            manager = editor.scene.multi_controller_manager
            editor.run_frame()
            for step_index, (action, pad_index) in enumerate(steps):
                where = f'{sequence_name} step {step_index} ({action} pad {pad_index})'
                colors_before = {
                    instance_id: info.color for instance_id, info in manager.controllers.items()
                }
                run.take(action=action, pad_index=pad_index)

                held_slots = {info.controller_id for info in manager.controllers.values()}
                for container, slots in _slots_named_by_per_slot_state(editor).items():
                    assert slots <= held_slots, f'{where}: {container} keeps {slots - held_slots}'
                _assert_each_first_color_is_the_first_free_one(
                    editor, colors_before=colors_before, where=where
                )
                states = _pad_states(editor, descriptors=run.descriptors)
                screens.append((where, states, _screen_bytes()))

        for where, states, screen in screens:
            assert _fresh_editor_screen(states, mocker=mocker) == screen, (
                f'{where}: the screen differs'
            )


@runs_the_editor_on_devices
class TestTriggersOnTheControllerLayer:
    """Triggers are read from the controller layer's own values (0..32767 as 0.0..1.0)."""

    @pytest.mark.parametrize(
        'fraction', [0.0, 0.25, 0.5, 1.0], ids=['rest', 'quarter', 'half', 'full']
    )
    def test_a_pull_reads_its_fraction_on_both_triggers(self, fraction):
        """Each trigger, pulled on the controller layer, reads its pull; the other reads 0.0."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            slot = _assign_pad(editor)
            detector = editor.scene.mode_switcher.trigger_detector
            for axis, name, other in (
                (pygame.CONTROLLER_AXIS_TRIGGERLEFT, 'L2', 'R2'),
                (pygame.CONTROLLER_AXIS_TRIGGERRIGHT, 'R2', 'L2'),
            ):
                editor.controller_axis(
                    instance_id=STAND_IN_PAD.instance_id, axis=axis, value=_trigger_value(fraction)
                )

                assert detector.get_trigger_state(slot, name) == pytest.approx(
                    fraction, abs=TRIGGER_TOLERANCE
                )
                assert detector.get_trigger_state(slot, other) == pytest.approx(
                    0.0, abs=TRIGGER_TOLERANCE
                )
                editor.controller_axis(instance_id=STAND_IN_PAD.instance_id, axis=axis, value=0)

    @pytest.mark.parametrize(
        'axis', [pygame.CONTROLLER_AXIS_TRIGGERLEFT, pygame.CONTROLLER_AXIS_TRIGGERRIGHT]
    )
    def test_a_trigger_at_rest_never_reads_as_pressed_or_steps_the_mode(self, axis):
        """A released trigger used to read both triggers half pulled and step CANVAS on."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            slot = _assign_pad(editor)
            editor.scene.mode_switcher.register_controller(slot, ControllerMode.CANVAS)

            editor.controller_axis(instance_id=STAND_IN_PAD.instance_id, axis=axis, value=0)

            detector = editor.scene.mode_switcher.trigger_detector
            assert detector.get_trigger_state(slot, 'L2') < detector.TRIGGER_THRESHOLD
            assert detector.get_trigger_state(slot, 'R2') < detector.TRIGGER_THRESHOLD
            assert editor.scene.mode_switcher.get_controller_mode(slot) is ControllerMode.CANVAS
            assert _mode_changes(editor.scene) == []

    def test_a_full_l2_pull_steps_canvas_to_the_a_slider_once_and_its_release_steps_nothing(self):
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            slot = _assign_pad(editor)
            editor.scene.mode_switcher.register_controller(slot, ControllerMode.CANVAS)
            left = pygame.CONTROLLER_AXIS_TRIGGERLEFT

            editor.controller_axis(
                instance_id=STAND_IN_PAD.instance_id, axis=left, value=TRIGGER_FULLY_PULLED
            )
            advance_frame_clock(seconds=PAST_THE_DEBOUNCE_SECONDS)
            editor.controller_axis(instance_id=STAND_IN_PAD.instance_id, axis=left, value=0)

            assert editor.scene.mode_switcher.get_controller_mode(slot) is ControllerMode.A_SLIDER
            assert _mode_changes(editor.scene) == [(slot, 'canvas', 'a_slider')]

    def test_the_other_trigger_is_read_from_the_snapshots_controller_layer(self):
        """R2 held on the controller layer while L2 moves: both read on that layer.

        The joystick layer's axes 4 and 5 are made to disagree (an SDL mapping such as
        lefttrigger:a2 puts the triggers elsewhere), and must not be read.
        """
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            slot = _assign_pad(editor)
            pad = STAND_IN_PAD.instance_id
            # The joystick-layer copies, dropped at dispatch in auto mode, but in the snapshot
            copies = (
                pygame.event.Event(pygame.JOYAXISMOTION, instance_id=pad, axis=4, value=1.0),
                pygame.event.Event(pygame.JOYAXISMOTION, instance_id=pad, axis=5, value=1.0),
            )
            editor.run_frame(
                *copies,
                expected_discards=ExpectedDiscards(events=copies, reason=JOYSTICK_LAYER_COPY),
            )
            editor.controller_axis(
                instance_id=pad,
                axis=pygame.CONTROLLER_AXIS_TRIGGERRIGHT,
                value=_trigger_value(0.25),
            )
            editor.controller_axis(
                instance_id=pad, axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT, value=_trigger_value(0.5)
            )

            detector = editor.scene.mode_switcher.trigger_detector
            assert detector.get_trigger_state(slot, 'L2') == pytest.approx(
                0.5, abs=TRIGGER_TOLERANCE
            )
            assert detector.get_trigger_state(slot, 'R2') == pytest.approx(
                0.25, abs=TRIGGER_TOLERANCE
            )


# Why a mapped pad's joystick-layer event is dropped in auto mode (input_devices.py, rule 1)
JOYSTICK_LAYER_COPY = "a mapped pad's joystick-layer copy: auto mode dispatches its controller"


@runs_the_editor_on_devices
class TestOneDeviceOnBothLayers:
    """A mapped pad's joystick-layer copy is dropped (rule 1): one slot, one action per press."""

    def test_a_joystick_layer_copy_of_a_press_and_a_pull_does_nothing_more(self):
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            pad = STAND_IN_PAD.instance_id
            # One physical A press, as SDL sends it: on both layers
            joystick_press = pygame.event.Event(
                pygame.JOYBUTTONDOWN, instance_id=pad, joy=STAND_IN_PAD.device_index, button=0
            )
            editor.run_frame(
                joystick_press,
                # The controller half is the controller layer by name: the test is about the copy
                controller_button(instance_id=pad, button=pygame.CONTROLLER_BUTTON_A, pressed=True),
                expected_discards=ExpectedDiscards(
                    events=(joystick_press,), reason=JOYSTICK_LAYER_COPY
                ),
            )
            slot = required(
                editor.scene.multi_controller_manager.get_controller_id(pad), what='the pad slot'
            )
            editor.scene.mode_switcher.register_controller(slot, ControllerMode.CANVAS)

            # A full L2 pull, on both layers in one frame: the mode steps once
            joystick_pull = pygame.event.Event(
                pygame.JOYAXISMOTION,
                instance_id=pad,
                joy=STAND_IN_PAD.device_index,
                axis=4,
                value=1.0,
            )
            editor.run_frame(
                joystick_pull,
                pygame.event.Event(
                    pygame.CONTROLLERAXISMOTION,
                    instance_id=pad,
                    axis=pygame.CONTROLLER_AXIS_TRIGGERLEFT,
                    value=TRIGGER_FULLY_PULLED,
                ),
                expected_discards=ExpectedDiscards(
                    events=(joystick_pull,), reason=JOYSTICK_LAYER_COPY
                ),
            )
            advance_frame_clock(seconds=PAST_THE_DEBOUNCE_SECONDS)
            # The joystick-layer copy alone (its release and another pull) steps nothing
            for value in (-1.0, 1.0):
                joystick_move = pygame.event.Event(
                    pygame.JOYAXISMOTION,
                    instance_id=pad,
                    joy=STAND_IN_PAD.device_index,
                    axis=4,
                    value=value,
                )
                editor.run_frame(
                    joystick_move,
                    expected_discards=ExpectedDiscards(
                        events=(joystick_move,), reason=JOYSTICK_LAYER_COPY
                    ),
                )

            assert _slots(editor) == {pad: slot}
            assert editor.scene.multi_controller_manager.assigned_controllers == {pad: slot}
            assert _mode_changes(editor.scene) == [(slot, 'canvas', 'a_slider')]


@runs_the_editor_on_devices
class TestButtonsHeldOnTheControllerLayer:
    """The editor's 'is this button held' answer is the controller layer's."""

    @pytest.mark.parametrize(
        'button',
        [pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_B, pygame.CONTROLLER_BUTTON_X],
    )
    def test_the_editors_answer_equals_the_controller_layers_as_layers_disagree(self, button):
        """The editor follows the controller layer only, whatever the joystick layer holds.

        Joystick-layer raw buttons 0..2 are held and nothing on the controller layer, then the
        button is held on the controller layer.
        """
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            slot = _assign_pad(editor)
            pad = STAND_IN_PAD.instance_id
            handler = editor.scene.controller_handler
            # The pad's raw buttons are another numbering (dropped at dispatch, in the snapshot)
            raw_presses = tuple(
                pygame.event.Event(
                    pygame.JOYBUTTONDOWN,
                    instance_id=pad,
                    joy=STAND_IN_PAD.device_index,
                    button=raw_button,
                )
                for raw_button in range(3)
            )
            editor.run_frame(
                *raw_presses,
                expected_discards=ExpectedDiscards(events=raw_presses, reason=JOYSTICK_LAYER_COPY),
            )

            assert handler.is_controller_button_held(
                slot, button
            ) is current_input().controller_button(device_id=pad, button=button)
            assert handler.is_controller_button_held(slot, button) is False

            editor.posted_input.follow(
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE, pad=STAND_IN_PAD, button=button, pressed=True
                )
            )
            editor.run_frame()

            assert handler.is_controller_button_held(slot, button) is True
            assert current_input().controller_button(device_id=pad, button=button) is True


@runs_the_editor_on_devices
class TestAControllerStrokeIsOneUndoStepHoweverLongItLasts:
    """A press of A to its release is one undo step of the frame's, however long it is held.

    The controller's sibling of the mouse's bug
    (bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md): a controller
    stroke records its own pixels and submits them at A's release, and the canvas records none
    of them, so no timer can split it. Each frame's clock is advanced by one frame's dt.
    """

    @pytest.mark.parametrize('still_frames', [0, 10])
    def test_a_held_then_moved_is_one_step_on_the_frame(self, still_frames):
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            scene = editor.scene
            pad = STAND_IN_PAD.instance_id
            slot = _assign_pad(editor)
            scene.mode_switcher.register_controller(slot, ControllerMode.CANVAS)
            scene.mode_switcher.save_controller_position(slot, (2, 3))
            scene.apply_color(red=10, green=200, blue=30, alpha=255)
            history = scene.undo_redo_manager

            def frame_steps() -> int:
                return sum(len(stack) for stack in history.frame_undo_stacks.values())

            steps_before = frame_steps()

            def frame(*frame_events: pygame.event.Event) -> None:
                advance_frame_clock(seconds=1 / 60)
                editor.run_frame(*frame_events)

            frame(
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=STAND_IN_PAD,
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=True,
                )
            )
            for _ in range(still_frames):
                frame()
            for _ in range(2):
                for pressed in (True, False):
                    frame(
                        pad_button(
                            input_mode=PAD_EDITOR_INPUT_MODE,
                            pad=STAND_IN_PAD,
                            button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT,
                            pressed=pressed,
                        )
                    )
            for _ in range(still_frames):
                frame()
            frame(
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=STAND_IN_PAD,
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=False,
                )
            )

            canvas = scene.canvas.canvas_interface
            assert [canvas.get_pixel_at(x, 3)[:3] for x in (2, 3, 4)] == [(10, 200, 30)] * 3
            assert frame_steps() == steps_before + 1
            assert scene.current_pixel_changes_dict == {}
