"""Tests for ActionMap input action mapping."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self, override

import pygame
import pytest

from glitchygames.engine_context import EngineContext, current_context
from glitchygames.events import (
    ControllerAxisEvent,
    ControllerButtonEvent,
    HashableEvent,
    JoyAxisEvent,
    JoyButtonEvent,
    KeyEvent,
    MouseMotionEvent,
)
from glitchygames.input.action_map import DEFAULT_DEADZONE, SETTINGS_KEY, ActionMap
from glitchygames.input.input_devices import DeviceLayer, InputMode, dispatched_layer
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.scene import (
    SCENE_MANAGERS_SLOT,
    PressGivenTo,
    is_key_repeat_in_the_current_context,
)
from glitchygames.testing.keys import qwerty_scancode
from tests.running_game_support import key_event, key_repeat_frames, running_game

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.running_game_support import RunningGame


def _key_down(key: int) -> KeyEvent:
    """Create a KEYDOWN HashableEvent."""
    return KeyEvent(type=pygame.KEYDOWN, key=key, mod=0, unicode='')


def _key_up(key: int) -> KeyEvent:
    """Create a KEYUP HashableEvent."""
    return KeyEvent(type=pygame.KEYUP, key=key, mod=0)


def _button_down(button: int, instance_id: int = 0) -> ControllerButtonEvent:
    """Create a CONTROLLERBUTTONDOWN HashableEvent."""
    return ControllerButtonEvent(
        type=pygame.CONTROLLERBUTTONDOWN,
        button=button,
        instance_id=instance_id,
    )


def _button_up(button: int, instance_id: int = 0) -> ControllerButtonEvent:
    """Create a CONTROLLERBUTTONUP HashableEvent."""
    return ControllerButtonEvent(
        type=pygame.CONTROLLERBUTTONUP,
        button=button,
        instance_id=instance_id,
    )


def _joy_button_down(button: int, joy: int = 0) -> JoyButtonEvent:
    """Create a JOYBUTTONDOWN HashableEvent."""
    return JoyButtonEvent(
        type=pygame.JOYBUTTONDOWN,
        button=button,
        joy=joy,
    )


def _joy_button_up(button: int, joy: int = 0) -> JoyButtonEvent:
    """Create a JOYBUTTONUP HashableEvent."""
    return JoyButtonEvent(
        type=pygame.JOYBUTTONUP,
        button=button,
        joy=joy,
    )


def _axis_motion(axis: int, value: int, instance_id: int = 0) -> ControllerAxisEvent:
    """Create a CONTROLLERAXISMOTION HashableEvent.

    Args:
        axis: The axis constant.
        value: Raw SDL value (-32767 to 32767).
        instance_id: Controller instance.

    """
    return ControllerAxisEvent(
        type=pygame.CONTROLLERAXISMOTION,
        axis=axis,
        value=value,
        instance_id=instance_id,
    )


def _joy_axis_motion(axis: int, value: float, joy: int = 0) -> JoyAxisEvent:
    """Create a JOYAXISMOTION HashableEvent.

    Args:
        axis: The axis constant.
        value: Normalized float (-1.0 to 1.0).
        joy: Joystick instance.

    """
    return JoyAxisEvent(
        type=pygame.JOYAXISMOTION,
        axis=axis,
        value=value,
        joy=joy,
    )


class TestBasicLookup:
    """Tests for stateless event-to-action lookup."""

    def test_keyboard_binding_returns_action(self) -> None:
        """Bound keyboard key returns the action name."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        assert actions.get_action(_key_down(pygame.K_SPACE)) == 'jump'

    def test_controller_button_returns_action(self) -> None:
        """Bound controller button returns the action name."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'

    def test_joystick_button_returns_action(self) -> None:
        """Bound joystick button returns the action name (default mode)."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        assert actions.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'

    def test_unbound_event_returns_none(self) -> None:
        """Unbound event returns None."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        assert actions.get_action(_key_down(pygame.K_RETURN)) is None

    def test_multiple_bindings_same_action(self) -> None:
        """Multiple keys can map to the same action."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.bind('jump', keyboard=pygame.K_UP)
        assert actions.get_action(_key_down(pygame.K_SPACE)) == 'jump'
        assert actions.get_action(_key_down(pygame.K_UP)) == 'jump'

    def test_keyboard_and_controller_same_action(self) -> None:
        """Keyboard and controller can both map to the same action."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', keyboard=pygame.K_SPACE, controller_button=pygame.CONTROLLER_BUTTON_A)
        assert actions.get_action(_key_down(pygame.K_SPACE)) == 'jump'
        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'

    def test_get_actions_returns_all(self) -> None:
        """get_actions returns all matching action names."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.bind('confirm', keyboard=pygame.K_SPACE)
        result = actions.get_actions(_key_down(pygame.K_SPACE))
        assert 'jump' in result
        assert 'confirm' in result

    def test_mouse_event_ignored(self) -> None:
        """Non-input events return None without error."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        mouse_event = MouseMotionEvent(type=pygame.MOUSEMOTION, pos=(100, 200), rel=(1, 0))
        assert actions.get_action(mouse_event) is None

    def test_input_mode_determines_event_family(self) -> None:
        """Controller mode binds CONTROLLERBUTTONDOWN, joystick mode binds JOYBUTTONDOWN."""
        ctrl = ActionMap(input_mode='controller')
        ctrl.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        # Controller event matches, joystick event does not
        assert ctrl.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'
        assert ctrl.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_A)) is None

        joy = ActionMap(input_mode='joystick')
        joy.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        # Joystick event matches, controller event does not
        assert joy.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'
        assert joy.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) is None


class TestStateTracking:
    """Tests for frame-based held/pressed/released state."""

    def test_just_pressed_on_key_down(self) -> None:
        """just_pressed is True after handling a key down event."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.handle_event(_key_down(pygame.K_SPACE))
        assert actions.just_pressed('jump') is True

    def test_just_pressed_clears_after_begin_frame(self) -> None:
        """just_pressed is False after begin_frame."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.handle_event(_key_down(pygame.K_SPACE))
        actions.begin_frame()
        assert actions.just_pressed('jump') is False

    def test_dt_tick_sees_a_press_when_it_reads_before_begin_frame(self) -> None:
        """The frame order: dt_tick runs, then the frame's events (BUGS.md #209 item 11).

        A press handled in frame N's event phase is seen by frame N + 1's dt_tick when that
        dt_tick reads just_pressed first and calls begin_frame after; calling begin_frame first
        (as the docstring used to say) clears the press before dt_tick reads it.
        """

        def frame_reading_first(actions: ActionMap, *, events_after: list) -> bool:
            seen = actions.just_pressed('jump')
            actions.begin_frame()
            for event in events_after:
                actions.handle_event(event)
            return seen

        def frame_clearing_first(actions: ActionMap, *, events_after: list) -> bool:
            actions.begin_frame()
            seen = actions.just_pressed('jump')
            for event in events_after:
                actions.handle_event(event)
            return seen

        for frame, expected in ((frame_reading_first, True), (frame_clearing_first, False)):
            actions = ActionMap()
            actions.bind('jump', keyboard=pygame.K_SPACE)
            # Frame N: its dt_tick sees nothing, then its events bring the press
            assert frame(actions, events_after=[_key_down(pygame.K_SPACE)]) is False
            # Frame N + 1's dt_tick
            assert frame(actions, events_after=[]) is expected

    def test_is_held_while_down(self) -> None:
        """is_held is True while the key is held down."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.handle_event(_key_down(pygame.K_SPACE))
        assert actions.is_held('jump') is True

    def test_is_held_false_after_release(self) -> None:
        """is_held is False after key release."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.handle_event(_key_down(pygame.K_SPACE))
        actions.handle_event(_key_up(pygame.K_SPACE))
        assert actions.is_held('jump') is False

    def test_just_released_on_key_up(self) -> None:
        """just_released is True after releasing a held key."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.handle_event(_key_down(pygame.K_SPACE))
        actions.begin_frame()
        actions.handle_event(_key_up(pygame.K_SPACE))
        assert actions.just_released('jump') is True

    def test_controller_state_tracking(self) -> None:
        """State tracking works for controller buttons too."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        actions.handle_event(_button_down(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is True
        assert actions.just_pressed('jump') is True
        actions.begin_frame()
        actions.handle_event(_button_up(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is False
        assert actions.just_released('jump') is True

    def test_joystick_state_tracking(self) -> None:
        """State tracking works for joystick buttons (default mode)."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        actions.handle_event(_joy_button_down(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is True
        assert actions.just_pressed('jump') is True
        actions.begin_frame()
        actions.handle_event(_joy_button_up(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is False
        assert actions.just_released('jump') is True

    def test_repeated_keydown_no_double_press(self) -> None:
        """OS key repeat does not re-trigger just_pressed."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.handle_event(_key_down(pygame.K_SPACE))
        actions.begin_frame()
        # OS sends another KEYDOWN while held
        actions.handle_event(_key_down(pygame.K_SPACE))
        assert actions.just_pressed('jump') is False
        assert actions.is_held('jump') is True

    def test_is_held_persists_across_frames(self) -> None:
        """is_held stays True across multiple frames without release."""
        actions = ActionMap()
        actions.bind('run', keyboard=pygame.K_RIGHT)
        actions.handle_event(_key_down(pygame.K_RIGHT))
        actions.begin_frame()
        assert actions.is_held('run') is True
        actions.begin_frame()
        assert actions.is_held('run') is True


class TestControllerAxisHandling:
    """Tests for controller-mode analog axis to digital action conversion."""

    def test_axis_above_positive_threshold(self) -> None:
        """Axis value above positive threshold activates the action."""
        actions = ActionMap(input_mode='controller')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        # Value 20000/32767 ≈ 0.61, above threshold
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 20000))
        assert actions.is_held('move_right') is True

    def test_axis_below_positive_threshold(self) -> None:
        """Axis value below positive threshold does not activate."""
        actions = ActionMap(input_mode='controller')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        # Value 5000/32767 ≈ 0.15, below threshold
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 5000))
        assert actions.is_held('move_right') is False

    def test_negative_threshold(self) -> None:
        """Negative threshold detects negative axis direction."""
        actions = ActionMap(input_mode='controller')
        actions.bind('move_left', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, -0.3))
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, -20000))
        assert actions.is_held('move_left') is True

    def test_deadzone_filters_small_values(self) -> None:
        """Values below deadzone are treated as zero."""
        actions = ActionMap(deadzone=0.15, input_mode='controller')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        # Value 3000/32767 ≈ 0.09, below deadzone
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 3000))
        assert actions.axis_value('move_right') == 0.0

    def test_axis_value_returns_normalized(self) -> None:
        """axis_value returns the deadzone-filtered normalized float."""
        actions = ActionMap(input_mode='controller')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 20000))
        value = actions.axis_value('move_right')
        assert 0.5 < value < 0.7  # 20000/32767 ≈ 0.61

    def test_axis_release_on_return_to_center(self) -> None:
        """Action deactivates when axis returns below threshold."""
        actions = ActionMap(input_mode='controller')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 20000))
        assert actions.is_held('move_right') is True
        actions.begin_frame()
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0))
        assert actions.is_held('move_right') is False
        assert actions.just_released('move_right') is True


class TestJoystickAxisHandling:
    """Tests for joystick-mode analog axis to digital action conversion."""

    def test_joystick_axis_above_threshold(self) -> None:
        """Joystick axis above threshold activates the action."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.7))
        assert actions.is_held('move_right') is True

    def test_joystick_axis_value_is_float(self) -> None:
        """Joystick axis values are already -1.0 to 1.0 (no SDL normalization)."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.7))
        value = actions.axis_value('move_right')
        assert 0.6 < value < 0.8

    def test_joystick_axis_negative_threshold(self) -> None:
        """Joystick negative threshold detects negative direction."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('move_left', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, -0.3))
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, -0.6))
        assert actions.is_held('move_left') is True

    def test_joystick_axis_deadzone(self) -> None:
        """Joystick values below deadzone are treated as zero."""
        actions = ActionMap(deadzone=0.15, input_mode='joystick')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.1))
        assert actions.axis_value('move_right') == 0.0
        assert actions.is_held('move_right') is False

    def test_joystick_axis_release_on_return_to_center(self) -> None:
        """Joystick action deactivates when axis returns to center."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.7))
        assert actions.is_held('move_right') is True
        actions.begin_frame()
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.0))
        assert actions.is_held('move_right') is False
        assert actions.just_released('move_right') is True


class TestMultiController:
    """Tests for multi-controller instance filtering."""

    def test_instance_id_accepts_matching(self) -> None:
        """Binding with instance_id accepts matching controller."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A, instance_id=0)
        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A, instance_id=0)) == 'jump'

    def test_instance_id_rejects_nonmatching(self) -> None:
        """Binding with instance_id rejects non-matching controller."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A, instance_id=0)
        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A, instance_id=1)) is None

    def test_none_instance_id_accepts_any(self) -> None:
        """Binding with no instance_id accepts any controller."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A, instance_id=0)) == 'jump'
        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A, instance_id=1)) == 'jump'

    def test_separate_maps_per_player(self) -> None:
        """Separate ActionMaps track state independently per player."""
        p1 = ActionMap(input_mode='controller')
        p1.bind('up', controller_button=pygame.CONTROLLER_BUTTON_DPAD_UP, instance_id=0)
        p2 = ActionMap(input_mode='controller')
        p2.bind('up', controller_button=pygame.CONTROLLER_BUTTON_DPAD_UP, instance_id=1)

        event_p1 = _button_down(pygame.CONTROLLER_BUTTON_DPAD_UP, instance_id=0)
        p1.handle_event(event_p1)
        p2.handle_event(event_p1)

        assert p1.is_held('up') is True
        assert p2.is_held('up') is False

    def test_joystick_instance_uses_joy_attr(self) -> None:
        """Joystick events use event.joy for instance matching."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('up', controller_button=pygame.CONTROLLER_BUTTON_DPAD_UP, instance_id=0)
        assert actions.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_DPAD_UP, joy=0)) == 'up'
        assert actions.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_DPAD_UP, joy=1)) is None

    def test_joystick_separate_maps_state_tracking(self) -> None:
        """Joystick per-player ActionMaps track held state independently."""
        p1 = ActionMap(input_mode='joystick')
        p1.bind('up', controller_button=pygame.CONTROLLER_BUTTON_DPAD_UP, instance_id=0)
        p2 = ActionMap(input_mode='joystick')
        p2.bind('up', controller_button=pygame.CONTROLLER_BUTTON_DPAD_UP, instance_id=1)

        event_p1 = _joy_button_down(pygame.CONTROLLER_BUTTON_DPAD_UP, joy=0)
        p1.handle_event(event_p1)
        p2.handle_event(event_p1)

        assert p1.is_held('up') is True
        assert p2.is_held('up') is False


class TestModeExclusivity:
    """Verify each input_mode only responds to its own event family."""

    def test_controller_mode_ignores_joystick_state(self) -> None:
        """Controller mode handle_event ignores JOYBUTTONDOWN."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        actions.handle_event(_joy_button_down(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is False

    def test_joystick_mode_ignores_controller_state(self) -> None:
        """Joystick mode handle_event ignores CONTROLLERBUTTONDOWN."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        actions.handle_event(_button_down(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is False

    def test_controller_mode_ignores_joystick_axis(self) -> None:
        """Controller mode ignores JOYAXISMOTION events."""
        actions = ActionMap(input_mode='controller')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.7))
        assert actions.is_held('move_right') is False

    def test_joystick_mode_ignores_controller_axis(self) -> None:
        """Joystick mode ignores CONTROLLERAXISMOTION events."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 20000))
        assert actions.is_held('move_right') is False


class TestTheMapFollowsTheEnginesLayerRule:
    """A controller_button / controller_axis binding answers on the layers the engine dispatches.

    The engine's rule is input_devices.dispatched_layer (the layer a mapped pad's and an unmapped
    device's events reach handlers from); a map in a mode answers to a layer's events exactly
    when some device in that mode dispatches from it, so it neither misses a press the engine
    delivers nor binds a family the engine drops.
    """

    @pytest.mark.parametrize('input_mode', list(InputMode))
    def test_a_binding_answers_on_exactly_the_dispatched_layers(self, input_mode) -> None:
        dispatched = {
            dispatched_layer(input_mode=input_mode, mapped=mapped) for mapped in (True, False)
        }

        def held_after(event: HashableEvent, action: str) -> bool:
            actions = ActionMap(input_mode=input_mode)
            actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
            actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
            actions.handle_event(event)
            return actions.is_held(action)

        answers = {
            DeviceLayer.CONTROLLER: (
                held_after(_button_down(pygame.CONTROLLER_BUTTON_A), 'jump'),
                held_after(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 20000), 'move_right'),
            ),
            DeviceLayer.JOYSTICK: (
                held_after(_joy_button_down(pygame.CONTROLLER_BUTTON_A), 'jump'),
                held_after(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.7), 'move_right'),
            ),
        }

        assert answers == {
            layer: (layer in dispatched, layer in dispatched) for layer in DeviceLayer
        }


class TestKeyboardGamepadCoexistence:
    """Verify keyboard and gamepad bindings work together in both modes."""

    def test_keyboard_and_joystick_coexist(self) -> None:
        """Keyboard and joystick bindings both work in joystick mode."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('jump', keyboard=pygame.K_SPACE, controller_button=pygame.CONTROLLER_BUTTON_A)

        # Keyboard works
        actions.handle_event(_key_down(pygame.K_SPACE))
        assert actions.is_held('jump') is True
        actions.handle_event(_key_up(pygame.K_SPACE))
        assert actions.is_held('jump') is False

        # Joystick button works
        actions.handle_event(_joy_button_down(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is True
        actions.handle_event(_joy_button_up(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is False

    def test_keyboard_and_controller_coexist(self) -> None:
        """Keyboard and controller bindings both work in controller mode."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', keyboard=pygame.K_SPACE, controller_button=pygame.CONTROLLER_BUTTON_A)

        # Keyboard works
        actions.handle_event(_key_down(pygame.K_SPACE))
        assert actions.is_held('jump') is True
        actions.handle_event(_key_up(pygame.K_SPACE))
        assert actions.is_held('jump') is False

        # Controller button works
        actions.handle_event(_button_down(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is True
        actions.handle_event(_button_up(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is False

    def test_keyboard_always_works_regardless_of_mode(self) -> None:
        """Keyboard bindings use KEYDOWN/KEYUP in both modes."""
        for mode in ('joystick', 'controller'):
            actions = ActionMap(input_mode=mode)
            actions.bind('pause', keyboard=pygame.K_ESCAPE)
            assert actions.get_action(_key_down(pygame.K_ESCAPE)) == 'pause'


class TestUnbindAndClear:
    """Tests for unbind and clear operations."""

    def test_unbind_removes_action(self) -> None:
        """Unbind removes all bindings for an action."""
        actions = ActionMap(input_mode='controller')
        actions.bind('jump', keyboard=pygame.K_SPACE, controller_button=pygame.CONTROLLER_BUTTON_A)
        actions.unbind('jump')
        assert actions.get_action(_key_down(pygame.K_SPACE)) is None
        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) is None

    def test_unbind_keeps_other_actions_on_a_shared_key(self) -> None:
        """A key bound to two actions keeps the action that was not unbound."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.bind('confirm', keyboard=pygame.K_SPACE)

        actions.unbind('jump')

        assert actions.get_action(_key_down(pygame.K_SPACE)) == 'confirm'
        assert actions.get_actions(_key_down(pygame.K_SPACE)) == ['confirm']

    def test_clear_removes_everything(self) -> None:
        """Clear removes all bindings and state."""
        actions = ActionMap()
        actions.bind('jump', keyboard=pygame.K_SPACE)
        actions.bind('run', keyboard=pygame.K_RIGHT)
        actions.handle_event(_key_down(pygame.K_SPACE))
        actions.clear()
        assert actions.get_action(_key_down(pygame.K_SPACE)) is None
        assert actions.is_held('jump') is False


class TestFromEngineOptions:
    """ActionMap.from_engine_options: a map in the engine's input settings."""

    def test_the_input_mode_and_deadzone_come_from_the_options(self) -> None:
        actions = ActionMap.from_engine_options({'input_mode': 'controller', 'axis_deadzone': 0.3})

        assert actions.input_mode is InputMode.CONTROLLER
        assert actions.deadzone == 0.3

    def test_missing_options_are_the_defaults(self) -> None:
        actions = ActionMap.from_engine_options({})

        assert actions.input_mode is InputMode.AUTO
        assert actions.deadzone == DEFAULT_DEADZONE

    def test_the_deadzone_is_applied(self) -> None:
        """A stick position inside the option's deadzone reads as centered."""
        actions = ActionMap.from_engine_options({'input_mode': 'joystick', 'axis_deadzone': 0.5})
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.1))

        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.4))
        assert actions.is_held('move_right') is False
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.6))
        assert actions.is_held('move_right') is True


def _saved_settings(input_mode: str, *, deadzone: float = DEFAULT_DEADZONE) -> dict[str, object]:
    """Return a saved map's settings entry (``SETTINGS_KEY``), as to_dict writes it.

    Returns:
        The entry, as a dict to merge into the expected data.

    """
    return {SETTINGS_KEY: {'input_mode': input_mode, 'deadzone': deadzone}}


class TestPersistence:
    """Tests for serialization and deserialization."""

    def test_to_dict_round_trip(self) -> None:
        """Bindings survive a to_dict → from_dict round trip."""
        original = ActionMap(input_mode='controller')
        original.bind('jump', keyboard=pygame.K_SPACE)
        original.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)

        data = original.to_dict()
        restored = ActionMap.from_dict(data)

        assert restored.get_action(_key_down(pygame.K_SPACE)) == 'jump'
        # Restored in the mode it was saved in (controller), so the controller event matches
        # and the joystick one does not (BUGS.md #184.6)
        assert restored.input_mode is InputMode.CONTROLLER
        assert restored.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'
        assert restored.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_A)) is None

    def test_the_callers_mode_wins_over_the_saved_one(self) -> None:
        """A game loads a saved map in the mode it runs in (BUGS.md #184.6)."""
        original = ActionMap(input_mode='controller')
        original.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)
        defaults = ActionMap(input_mode='auto')

        restored = ActionMap.from_dict(
            original.to_dict(), defaults=defaults, input_mode=InputMode.JOYSTICK
        )

        assert restored.input_mode is InputMode.JOYSTICK
        assert restored.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'
        assert restored.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) is None

    def test_the_defaults_mode_wins_over_the_saved_one(self) -> None:
        original = ActionMap(input_mode='controller')
        original.bind('jump', keyboard=pygame.K_SPACE)

        restored = ActionMap.from_dict(
            original.to_dict(), defaults=ActionMap(input_mode='joystick')
        )

        assert restored.input_mode is InputMode.JOYSTICK

    def test_a_map_saved_without_a_mode_loads_in_auto(self) -> None:
        """A map saved before the mode was recorded."""
        restored = ActionMap.from_dict({'jump': [{'type': 'KeyDown', 'code': pygame.K_SPACE}]})

        assert restored.input_mode is InputMode.AUTO
        assert restored.get_action(_key_down(pygame.K_SPACE)) == 'jump'

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.action_map',
        "The saved action map names an unknown input mode 'paddle'; using auto",
    )
    def test_an_unknown_saved_mode_loads_in_auto_and_is_logged(self, caplog) -> None:
        with caplog.at_level('WARNING', logger='game.input.action_map'):
            restored = ActionMap.from_dict({SETTINGS_KEY: {'input_mode': 'paddle'}})

        assert restored.input_mode is InputMode.AUTO
        assert "unknown input mode 'paddle'" in caplog.text

    def test_the_saved_settings_are_no_action(self) -> None:
        """The reserved key is skipped on load, and bind() refuses it as an action name."""
        saved = _saved_settings('joystick', deadzone=0.3)
        restored = ActionMap.from_dict(saved)

        assert restored.to_dict() == saved
        with pytest.raises(ValueError, match='not an action'):
            restored.bind(SETTINGS_KEY, keyboard=pygame.K_SPACE)

    def test_a_saved_deadzone_wins_over_the_defaults(self) -> None:
        """The deadzone is the player's: their saved one beats the game's (BUGS.md #184.7)."""
        original = ActionMap(deadzone=0.3)

        restored = ActionMap.from_dict(original.to_dict(), defaults=ActionMap(deadzone=0.25))

        assert restored.deadzone == 0.3

    def test_the_callers_deadzone_wins_over_the_saved_one(self) -> None:
        restored = ActionMap.from_dict(_saved_settings('auto', deadzone=0.3), deadzone=0.1)

        assert restored.deadzone == 0.1

    def test_without_a_saved_deadzone_the_defaults_is_used(self) -> None:
        """A map saved before the deadzone was recorded keeps the game's tuning."""
        restored = ActionMap.from_dict(
            {'jump': [{'type': 'KeyDown', 'code': pygame.K_SPACE}]},
            defaults=ActionMap(deadzone=0.25),
        )

        assert restored.deadzone == 0.25

    def test_without_any_deadzone_the_default_is_used(self) -> None:
        assert ActionMap.from_dict({}).deadzone == DEFAULT_DEADZONE

    @pytest.mark.expected_log(
        'WARNING', 'game.input.action_map', 'The saved action map names an unusable deadzone'
    )
    @pytest.mark.parametrize('saved', ['wide', -0.1, True])
    def test_an_unusable_saved_deadzone_is_skipped_and_logged(self, saved, caplog) -> None:
        with caplog.at_level('WARNING', logger='game.input.action_map'):
            restored = ActionMap.from_dict(
                {SETTINGS_KEY: {'deadzone': saved}}, defaults=ActionMap(deadzone=0.25)
            )

        assert restored.deadzone == 0.25
        assert 'unusable deadzone' in caplog.text

    def test_malformed_settings_are_skipped(self) -> None:
        """Settings that are not a dict are read as none."""
        restored = ActionMap.from_dict({SETTINGS_KEY: 'joystick'})

        assert restored.input_mode is InputMode.AUTO
        assert restored.deadzone == DEFAULT_DEADZONE

    def test_from_dict_with_defaults(self) -> None:
        """File data overrides defaults; missing actions use defaults."""
        defaults = ActionMap()
        defaults.bind('jump', keyboard=pygame.K_SPACE)
        defaults.bind('run', keyboard=pygame.K_RIGHT)

        # File only overrides 'jump' to K_RETURN
        file_data: dict[str, list[dict[str, object]]] = {
            'jump': [{'type': 'KeyDown', 'code': pygame.K_RETURN}],
        }
        restored = ActionMap.from_dict(file_data, defaults=defaults)

        # Jump is overridden
        assert restored.get_action(_key_down(pygame.K_RETURN)) == 'jump'
        assert restored.get_action(_key_down(pygame.K_SPACE)) is None
        # Run kept from defaults
        assert restored.get_action(_key_down(pygame.K_RIGHT)) == 'run'

    def test_axis_binding_round_trip(self) -> None:
        """Axis bindings survive serialization."""
        original = ActionMap(input_mode='controller')
        original.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))

        data = original.to_dict()
        restored = ActionMap.from_dict(data)

        # Restored in the mode it was saved in (controller): a controller axis event
        restored.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 20000))
        assert restored.is_held('move_right') is True

    def test_joystick_mode_gamepad_buttons_survive_a_round_trip(self) -> None:
        """A gamepad button bound in joystick mode (the default) is saved and restored.

        to_dict() kept only KEYDOWN and CONTROLLERBUTTONDOWN bindings, so a joystick-mode
        button (JOYBUTTONDOWN) was dropped, and the restored action had no gamepad button.
        """
        original = ActionMap()
        original.bind('jump', keyboard=pygame.K_SPACE, controller_button=0, instance_id=2)
        original.bind('mute', joystick_button=15)

        restored = ActionMap.from_dict(original.to_dict())

        assert restored.get_action(_joy_button_down(0, joy=2)) == 'jump'
        assert restored.get_action(_joy_button_down(0, joy=3)) is None
        assert restored.get_action(_joy_button_down(15)) == 'mute'
        assert restored.to_dict() == original.to_dict()

    def test_instance_ids_are_saved_and_restored(self) -> None:
        original = ActionMap(input_mode='controller')
        original.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A, instance_id=1)
        original.bind('steer', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.5), instance_id=1)

        data = original.to_dict()

        assert data == {
            **_saved_settings('controller'),
            'jump': [{'type': 'ControllerButtonDown', 'code': 0, 'instance_id': 1}],
            'steer': [
                {
                    'type': 'AxisMotion',
                    'axis': pygame.CONTROLLER_AXIS_LEFTX,
                    'threshold': 0.5,
                    'instance_id': 1,
                }
            ],
        }
        restored = ActionMap.from_dict(data)
        restored.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 30000, instance_id=2))
        assert restored.is_held('steer') is False
        restored.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 30000, instance_id=1))
        assert restored.is_held('steer') is True

    def test_an_action_with_keys_and_axes_lists_both(self) -> None:
        original = ActionMap()
        original.bind(
            'move_right',
            keyboard=pygame.K_RIGHT,
            controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3),
        )
        original.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_RIGHTX, 0.3))

        assert [entry['type'] for entry in original.to_dict()['move_right']] == [
            'KeyDown',
            'AxisMotion',
            'AxisMotion',
        ]

    def test_from_dict_skips_malformed_entries(self) -> None:
        """Non-list actions, non-dict entries and incomplete or unknown entries bind nothing."""
        data: dict[str, object] = {
            'not_a_list': {'type': 'KeyDown', 'code': pygame.K_a},
            'jump': [
                'not a dict',
                {'type': 'AxisMotion', 'axis': pygame.CONTROLLER_AXIS_LEFTX},
                {'type': 'KeyDown'},
                {'type': 'MouseButtonDown', 'code': 1},
                {'type': 'KeyDown', 'code': pygame.K_SPACE},
            ],
        }

        restored = ActionMap.from_dict(data)

        assert restored.to_dict() == {
            **_saved_settings('auto'),
            'jump': [{'type': 'KeyDown', 'code': pygame.K_SPACE}],
        }

    def test_default_axes_fill_actions_the_file_leaves_out(self) -> None:
        defaults = ActionMap()
        defaults.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))
        defaults.bind('jump', controller_axis=(pygame.CONTROLLER_AXIS_LEFTY, -0.5))

        restored = ActionMap.from_dict(
            {'jump': [{'type': 'KeyDown', 'code': pygame.K_SPACE}]}, defaults=defaults
        )

        restored.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.7))
        restored.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTY, -0.9))
        assert restored.is_held('move_right') is True
        assert restored.is_held('jump') is False


def _positional_key_down(*, key: int, scancode: int) -> KeyEvent:
    """Create a KEYDOWN HashableEvent with the physical key position it came from."""
    return KeyEvent(type=pygame.KEYDOWN, key=key, scancode=scancode, mod=0, unicode='')


def _positional_key_up(*, key: int, scancode: int) -> KeyEvent:
    """Create a KEYUP HashableEvent with the physical key position it came from."""
    return KeyEvent(type=pygame.KEYUP, key=key, scancode=scancode, mod=0)


class TestScancodeBindings:
    """scancode= binds a physical key position, the same place on every keyboard layout."""

    def test_a_position_matches_whatever_the_layout_calls_the_key(self) -> None:
        """On AZERTY the key in QWERTY's A position reports K_q; its scancode is still A's."""
        actions = ActionMap()
        actions.bind('move_left', scancode=pygame.KSCAN_A)
        azerty_press = _positional_key_down(key=pygame.K_q, scancode=pygame.KSCAN_A)
        assert actions.get_action(azerty_press) == 'move_left'

    def test_a_key_code_binding_follows_the_layout_instead(self) -> None:
        """keyboard= stays the layout's key (mnemonic keys: P for pause)."""
        actions = ActionMap()
        actions.bind('move_left', keyboard=pygame.K_a)
        azerty_press = _positional_key_down(key=pygame.K_q, scancode=pygame.KSCAN_A)
        assert actions.get_action(azerty_press) is None

    def test_a_scancode_is_never_matched_against_a_key_code(self) -> None:
        """The two kinds of key binding are looked up apart (KSCAN_A and a key code can be 4)."""
        actions = ActionMap()
        actions.bind('move_left', scancode=pygame.KSCAN_A)
        other_key = _positional_key_down(key=pygame.KSCAN_A, scancode=pygame.KSCAN_B)
        assert actions.get_action(other_key) is None

    def test_an_event_without_a_scancode_matches_no_position(self) -> None:
        actions = ActionMap()
        actions.bind('move_left', scancode=pygame.KSCAN_A)
        assert actions.get_action(_key_down(pygame.K_a)) is None

    def test_held_pressed_and_released_by_position(self) -> None:
        actions = ActionMap()
        actions.bind('jump', scancode=pygame.KSCAN_SPACE)
        actions.handle_event(_positional_key_down(key=pygame.K_SPACE, scancode=pygame.KSCAN_SPACE))
        assert actions.is_held('jump') is True
        assert actions.just_pressed('jump') is True
        actions.begin_frame()
        actions.handle_event(_positional_key_up(key=pygame.K_SPACE, scancode=pygame.KSCAN_SPACE))
        assert actions.is_held('jump') is False
        assert actions.just_released('jump') is True

    def test_a_position_and_a_key_code_can_share_an_action(self) -> None:
        actions = ActionMap()
        actions.bind('move_left', scancode=pygame.KSCAN_A, keyboard=pygame.K_LEFT)
        assert actions.get_actions(
            _positional_key_down(key=pygame.K_LEFT, scancode=pygame.KSCAN_LEFT)
        ) == ['move_left']
        assert actions.get_actions(
            _positional_key_down(key=pygame.K_q, scancode=pygame.KSCAN_A)
        ) == ['move_left']

    def test_unbind_and_clear_remove_positions(self) -> None:
        press = _positional_key_down(key=pygame.K_a, scancode=pygame.KSCAN_A)
        actions = ActionMap()
        actions.bind('move_left', scancode=pygame.KSCAN_A)
        actions.unbind('move_left')
        assert actions.get_action(press) is None
        actions.bind('move_left', scancode=pygame.KSCAN_A)
        actions.clear()
        assert actions.get_action(press) is None

    def test_positions_round_trip_through_to_dict(self) -> None:
        original = ActionMap()
        original.bind('move_left', scancode=pygame.KSCAN_A)
        data = original.to_dict()
        assert data == {
            **_saved_settings('auto'),
            'move_left': [{'type': 'KeyDown', 'scancode': pygame.KSCAN_A}],
        }
        restored = ActionMap.from_dict(data)
        press = _positional_key_down(key=pygame.K_q, scancode=pygame.KSCAN_A)
        assert restored.get_action(press) == 'move_left'

    def test_default_positions_fill_actions_the_file_leaves_out(self) -> None:
        defaults = ActionMap()
        defaults.bind('move_left', scancode=pygame.KSCAN_A)
        defaults.bind('jump', scancode=pygame.KSCAN_SPACE)
        file_data: dict[str, list[dict[str, object]]] = {
            'jump': [{'type': 'KeyDown', 'code': pygame.K_RETURN}],
        }
        restored = ActionMap.from_dict(file_data, defaults=defaults)
        assert (
            restored.get_action(_positional_key_down(key=pygame.K_q, scancode=pygame.KSCAN_A))
            == 'move_left'
        )
        assert (
            restored.get_action(
                _positional_key_down(key=pygame.K_SPACE, scancode=pygame.KSCAN_SPACE)
            )
            is None
        )


class TestQwertyScancodes:
    """Fabricated key events carry the US QWERTY position of their key (testing/keys.py)."""

    @pytest.mark.parametrize(
        ('key', 'scancode'),
        [
            (pygame.K_w, pygame.KSCAN_W),
            (pygame.K_s, pygame.KSCAN_S),
            (pygame.K_LSHIFT, pygame.KSCAN_LSHIFT),
            (pygame.K_RIGHT, pygame.KSCAN_RIGHT),
            (pygame.K_ESCAPE, pygame.KSCAN_ESCAPE),
            (pygame.K_SPACE, pygame.KSCAN_SPACE),
            (pygame.K_1, pygame.KSCAN_1),
            (pygame.K_KP_1, pygame.KSCAN_KP_1),
        ],
    )
    def test_a_key_maps_to_its_qwerty_position(self, key, scancode):
        assert qwerty_scancode(key=key) == scancode

    def test_a_key_with_no_position_is_unknown(self):
        """SDL's own answer for a key it cannot place."""
        assert qwerty_scancode(key=-1) == pygame.KSCAN_UNKNOWN

    def test_a_fabricated_press_is_bound_by_its_position(self):
        actions = ActionMap()
        actions.bind('move_left', scancode=pygame.KSCAN_A)
        press = KeyEvent(
            type=pygame.KEYDOWN, key=pygame.K_a, scancode=qwerty_scancode(key=pygame.K_a), mod=0
        )
        assert actions.get_action(press) == 'move_left'


class TestAutoMode:
    """'auto' (the default, the engine's --input-mode default) binds both event families.

    The engine dispatches each device's events from one layer only (a mapped pad's controller
    events, any other device's joystick events), so each press reaches the map once.
    """

    def test_default_mode_is_auto(self) -> None:
        """A map made without an input mode answers both families."""
        actions = ActionMap()
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)

        assert actions.get_action(_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'
        assert actions.get_action(_joy_button_down(pygame.CONTROLLER_BUTTON_A)) == 'jump'

    def test_auto_mode_tracks_buttons_from_either_family(self) -> None:
        """A controller press and a joystick release of the same button pair up."""
        actions = ActionMap(input_mode='auto')
        actions.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)

        actions.handle_event(_button_down(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is True
        actions.handle_event(_joy_button_up(pygame.CONTROLLER_BUTTON_A))
        assert actions.is_held('jump') is False

    def test_auto_mode_reads_both_axis_families(self) -> None:
        """Controller axes (int scale) and joystick axes (float scale) both drive the action."""
        actions = ActionMap(input_mode='auto')
        actions.bind('move_right', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, 0.3))

        actions.handle_event(_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 20000))
        assert actions.is_held('move_right') is True
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, 0.0))
        assert actions.is_held('move_right') is False

    def test_an_auto_mode_map_survives_a_round_trip_without_doubling(self) -> None:
        """Saving writes both families; loading binds each event once."""
        original = ActionMap()
        original.bind('jump', controller_button=pygame.CONTROLLER_BUTTON_A)

        restored = ActionMap.from_dict(original.to_dict())

        assert restored.get_actions(_joy_button_down(pygame.CONTROLLER_BUTTON_A)) == ['jump']
        assert restored.get_actions(_button_down(pygame.CONTROLLER_BUTTON_A)) == ['jump']
        assert restored.to_dict() == original.to_dict()

    def test_an_unknown_input_mode_is_refused(self) -> None:
        """Only InputMode's modes are accepted."""
        with pytest.raises(ValueError, match='gamepad'):
            ActionMap(input_mode='gamepad')


class TestControllerLayerButton:
    """``controller_layer_button=`` binds the controller layer only, in every mode (#178.26).

    The counterpart of ``joystick_button=``: for a button whose raw joystick index differs from
    its controller-layer number (Brave Adventurer's mic: 15 and 16), so the raw button with the
    controller-layer number is not bound too.
    """

    MIC = 15

    @pytest.mark.parametrize('input_mode', ['auto', 'controller', 'joystick'])
    def test_only_the_controller_layer_is_bound(self, input_mode: str) -> None:
        """The raw button with the same number is not bound, in any mode."""
        actions = ActionMap(input_mode=input_mode)
        actions.bind('mic_toggle', controller_layer_button=self.MIC)

        assert actions.get_action(_button_down(self.MIC)) == 'mic_toggle'
        assert actions.get_action(_button_up(self.MIC)) == 'mic_toggle'
        assert actions.get_action(_joy_button_down(self.MIC)) is None
        assert actions.get_action(_joy_button_up(self.MIC)) is None

    def test_a_controller_button_binds_the_raw_button_too(self) -> None:
        """What the new keyword avoids: controller_button binds both layers in auto mode."""
        actions = ActionMap(input_mode='auto')
        actions.bind('jump', controller_button=self.MIC)

        assert actions.get_action(_joy_button_down(self.MIC)) == 'jump'

    def test_the_instance_filter_applies(self) -> None:
        """Only the given controller's press is the action."""
        actions = ActionMap()
        actions.bind('mic_toggle', controller_layer_button=self.MIC, instance_id=2)

        assert actions.get_action(_button_down(self.MIC, instance_id=2)) == 'mic_toggle'
        assert actions.get_action(_button_down(self.MIC, instance_id=1)) is None

    @pytest.mark.parametrize('input_mode', ['auto', 'controller', 'joystick'])
    def test_a_saved_map_loads_the_binding_as_it_was(self, input_mode: str) -> None:
        """Saved with its flag, it loads on the controller layer only again."""
        original = ActionMap(input_mode=input_mode)
        original.bind('mic_toggle', controller_layer_button=self.MIC, instance_id=2)

        saved = original.to_dict()
        restored = ActionMap.from_dict(saved, input_mode=input_mode)

        assert saved['mic_toggle'] == [
            {
                'type': 'ControllerButtonDown',
                'code': self.MIC,
                'instance_id': 2,
                'controller_layer_only': True,
            }
        ]
        assert restored.get_action(_button_down(self.MIC, instance_id=2)) == 'mic_toggle'
        assert restored.get_action(_joy_button_down(self.MIC)) is None
        assert restored.to_dict() == saved

    def test_an_entry_without_the_flag_loads_as_a_controller_button(self) -> None:
        """A save from before the keyword (or from a controller_button) binds both layers."""
        saved = {'jump': [{'type': 'ControllerButtonDown', 'code': self.MIC}]}

        restored = ActionMap.from_dict(saved, input_mode='auto')

        assert restored.get_action(_button_down(self.MIC)) == 'jump'
        assert restored.get_action(_joy_button_down(self.MIC)) == 'jump'


TRIGGER_AXIS = pygame.CONTROLLER_AXIS_TRIGGERLEFT
# Pulls as (controller layer raw value, joystick layer value, expected reading): SDL's joystick
# layer rests a trigger at -1.0 (raw -32768); the controller layer rests it at 0
TRIGGER_PULLS = [
    pytest.param(0, -1.0, 0.0, id='rest'),
    pytest.param(8192, -0.5, 0.25, id='quarter'),
    pytest.param(16384, 0.0, 0.5, id='half'),
    pytest.param(32767, 1.0, 1.0, id='full'),
]


def _trigger_reading(
    *, layer: str, controller_raw: int, joystick_value: float, bound: bool
) -> float:
    """Return a trigger binding's axis value after one motion on the given layer."""
    actions = ActionMap(input_mode='controller' if layer == 'controller' else 'joystick')
    actions.bind('fire', controller_axis=(TRIGGER_AXIS, 0.5), trigger=bound)
    if layer == 'controller':
        actions.handle_event(_axis_motion(TRIGGER_AXIS, controller_raw))
    else:
        actions.handle_event(_joy_axis_motion(TRIGGER_AXIS, joystick_value))
    return actions.axis_value('fire')


class TestTriggerAxisBinding:
    """BUGS.md #248: a trigger binding reads 0.0 (rest) to 1.0 on both layers."""

    @pytest.mark.parametrize(('controller_raw', 'joystick_value', 'expected'), TRIGGER_PULLS)
    @pytest.mark.parametrize('layer', ['controller', 'joystick'])
    def test_pull_reads_the_same_on_both_layers(
        self, layer: str, controller_raw: int, joystick_value: float, expected: float
    ) -> None:
        """Rest, quarter, half and full pull read the same on either layer."""
        reading = _trigger_reading(
            layer=layer,
            controller_raw=controller_raw,
            joystick_value=joystick_value,
            bound=True,
        )
        assert reading == pytest.approx(expected, abs=1e-3)

    def test_trigger_is_not_held_at_rest_on_the_joystick_layer(self) -> None:
        """A resting joystick trigger (-1.0) holds neither a trigger binding nor reads pushed."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('fire', controller_axis=(TRIGGER_AXIS, 0.05), trigger=True)
        actions.handle_event(_joy_axis_motion(TRIGGER_AXIS, -1.0))
        assert actions.is_held('fire') is False
        assert actions.axis_value('fire') == 0.0

    @pytest.mark.parametrize('layer', ['controller', 'joystick'])
    def test_half_pull_fires_a_half_threshold_binding(self, layer: str) -> None:
        """A +0.5 trigger binding fires at half pull on both layers, and not below it."""
        actions = ActionMap(input_mode='controller' if layer == 'controller' else 'joystick')
        actions.bind('fire', controller_axis=(TRIGGER_AXIS, 0.5), trigger=True)
        quarter = _axis_motion(TRIGGER_AXIS, 8192) if layer == 'controller' else None
        if quarter is None:
            quarter = _joy_axis_motion(TRIGGER_AXIS, -0.5)
        actions.handle_event(quarter)
        assert actions.is_held('fire') is False
        half = (
            _axis_motion(TRIGGER_AXIS, 16384)
            if layer == 'controller'
            else _joy_axis_motion(TRIGGER_AXIS, 0.0)
        )
        actions.handle_event(half)
        assert actions.is_held('fire') is True

    def test_deadzone_applies_near_rest_for_a_trigger(self) -> None:
        """A joystick trigger barely off rest (stretched below the deadzone) reads 0.0."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('fire', controller_axis=(TRIGGER_AXIS, 0.5), trigger=True)
        actions.handle_event(_joy_axis_motion(TRIGGER_AXIS, -0.9))  # stretched: 0.05
        assert actions.axis_value('fire') == 0.0

    def test_stick_axes_are_unchanged(self) -> None:
        """Without trigger=True the joystick layer's value is used as it is."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('left', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, -0.3))
        actions.handle_event(_joy_axis_motion(pygame.CONTROLLER_AXIS_LEFTX, -0.5))
        assert actions.axis_value('left') == -0.5
        assert actions.is_held('left') is True

    def test_a_stick_and_a_trigger_on_one_axis_filter_separately(self) -> None:
        """Two bindings on one axis each read their own scale."""
        actions = ActionMap(input_mode='joystick')
        actions.bind('stick', controller_axis=(TRIGGER_AXIS, 0.3))
        actions.bind('trigger', controller_axis=(TRIGGER_AXIS, 0.3), trigger=True)
        actions.handle_event(_joy_axis_motion(TRIGGER_AXIS, 0.0))
        assert actions.axis_value('stick') == 0.0
        assert actions.axis_value('trigger') == pytest.approx(0.5)

    def test_flag_survives_a_save_and_load(self) -> None:
        """The trigger flag is saved and loaded with the binding."""
        original = ActionMap()
        original.bind('fire', controller_axis=(TRIGGER_AXIS, 0.5), trigger=True)
        original.bind('left', controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, -0.3))
        saved = original.to_dict()
        assert saved['fire'][0]['trigger'] is True
        assert 'trigger' not in saved['left'][0]
        restored = ActionMap.from_dict(saved)
        assert restored.to_dict() == saved

    def test_old_saved_axis_loads_as_not_a_trigger(self) -> None:
        """A saved axis binding without the flag loads as a stick."""
        restored = ActionMap.from_dict({
            'fire': [{'type': 'AxisMotion', 'axis': TRIGGER_AXIS, 'threshold': 0.5}]
        })
        assert 'trigger' not in restored.to_dict()['fire'][0]
        restored_joystick = ActionMap.from_dict(
            {'fire': [{'type': 'AxisMotion', 'axis': TRIGGER_AXIS, 'threshold': 0.5}]},
            input_mode='joystick',
        )
        restored_joystick.handle_event(_joy_axis_motion(TRIGGER_AXIS, 0.0))
        assert restored_joystick.axis_value('fire') == 0.0

    def test_trigger_without_an_axis_is_refused(self) -> None:
        """trigger=True with no controller_axis is an error, not silently ignored."""
        with pytest.raises(ValueError, match='trigger=True'):
            ActionMap().bind('fire', keyboard=pygame.K_SPACE, trigger=True)

    @pytest.mark.parametrize('threshold', [-0.5, 0.0])
    def test_trigger_with_a_threshold_that_is_not_positive_is_refused(
        self, threshold: float
    ) -> None:
        """A trigger rests at 0.0, so a threshold of 0 or less would fire at rest."""
        with pytest.raises(ValueError, match='must be positive'):
            ActionMap().bind('fire', controller_axis=(TRIGGER_AXIS, threshold), trigger=True)

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.action_map',
        "The saved action map has a trigger binding for 'fire' with a threshold of -0.5",
    )
    def test_a_saved_trigger_with_a_threshold_that_is_not_positive_is_skipped(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A bad saved trigger is skipped with a warning, like other unusable saved data."""
        restored = ActionMap.from_dict({
            'fire': [
                {'type': 'AxisMotion', 'axis': TRIGGER_AXIS, 'threshold': -0.5, 'trigger': True}
            ]
        })
        assert 'fire' not in restored.to_dict()
        assert 'not positive' in caplog.text


# How long the key-repeat tests hold a key: the press, 5 of SDL's repeats, then the release
HELD_FRAMES = 40


class ActionNamingScene(Scene):
    """A stand-in game scene that hands every key event to its ActionMap, as the games do.

    Each frame's ``dt_tick`` notes the actions ``just_pressed`` then calls ``begin_frame`` (the
    documented order), and each key press notes the actions ``get_actions`` names for it.
    """

    NAME = 'ActionNaming'
    VERSION = '1.0'

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Make the scene with an empty map (the test binds it) and nothing noted."""
        super().__init__(options=options, groups=groups)
        self.actions = ActionMap()
        # (frame, action) for each action named for a key press, and each just_pressed seen
        self.named: list[tuple[int, str]] = []
        self.just_pressed_seen: list[tuple[int, str]] = []
        # Every key press handed to the scene, as it was handed
        self.key_downs: list[KeyEvent] = []
        self.frame = 0

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Note what was just pressed (in the frame before), then start the next frame's."""
        super().dt_tick(dt)
        self.just_pressed_seen.extend(
            (self.frame - 1, action)
            for action in ('jump', 'next')
            if self.actions.just_pressed(action)
        )
        self.actions.begin_frame()

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Feed the press to the map, then note it and the actions it names."""
        self.key_downs.append(event)
        self.actions.handle_event(event)
        self.named.extend((self.frame, action) for action in self.actions.get_actions(event))

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Feed the release to the map (the base scene's quit keys are not bound here)."""
        self.actions.handle_event(event)


@pytest.fixture
def naming_game() -> Generator[tuple[RunningGame, ActionNamingScene]]:
    """The stand-in scene running in the engine's frame harness, 'jump' on Up and 'next' on Down.

    'next' is bound with ``key_repeats=True``: it acts on its key's repeats too.

    Yields:
        The running game and its scene.

    """
    with running_game(scene_class=ActionNamingScene, frame_seconds=1 / 60) as (game, scene):
        scene.actions.bind('jump', keyboard=pygame.K_UP)
        scene.actions.bind('next', scancode=pygame.KSCAN_DOWN, key_repeats=True)
        yield game, scene


def _hold(game: RunningGame, scene: ActionNamingScene, key: int, *, with_repeats: bool) -> None:
    """Hold a key through the engine (``RunningGame.hold_key``), the scene counting frames."""

    def next_frame(frame: int) -> None:
        scene.frame = frame + 1

    game.hold_key(key, frames=HELD_FRAMES, with_repeats=with_repeats, after_each_frame=next_frame)


class TestAHeldKeyActsOncePerPress:
    """A key's repeats are no new presses, unless its binding asks for them.

    bugs/2026-12-19-a-held-key-repeats-its-action.md: with key repeat on, a held jump key
    jumped again on every landing, as ``get_action`` named the action for every repeat. The key
    is held through the engine, which tells a repeat from a press (``HeldPresses``).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('with_repeats', [True, False], ids=['repeats', 'no repeats'])
    def test_a_held_key_names_its_action_once(
        self, naming_game: tuple[RunningGame, ActionNamingScene], with_repeats
    ) -> None:
        """Up held: 'jump' is named for the press only, with SDL's repeats or without."""
        game, scene = naming_game
        _hold(game, scene, pygame.K_UP, with_repeats=with_repeats)
        assert scene.named == [(0, 'jump')]

    @pytest.mark.draws_frames
    def test_a_held_key_is_just_pressed_once(
        self, naming_game: tuple[RunningGame, ActionNamingScene]
    ) -> None:
        """Up held with repeats: just_pressed('jump') is True in one frame, and it stays held."""
        game, scene = naming_game
        held_frames: list[int] = []

        def note_held(frame: int) -> None:
            scene.frame = frame + 1
            if scene.actions.is_held('jump'):
                held_frames.append(frame)

        game.hold_key(pygame.K_UP, frames=HELD_FRAMES, after_each_frame=note_held)
        game.settle(frames=1)
        assert scene.just_pressed_seen == [(0, 'jump')]
        # Held from the press until the release's frame
        assert held_frames == list(range(HELD_FRAMES - 1))

    @pytest.mark.draws_frames
    def test_a_binding_that_asks_for_repeats_acts_on_each(
        self, naming_game: tuple[RunningGame, ActionNamingScene]
    ) -> None:
        """Down (bound with key_repeats=True) held: 'next' on the press and on every repeat."""
        game, scene = naming_game
        _hold(game, scene, pygame.K_DOWN, with_repeats=True)
        game.settle(frames=1)
        acting_frames = [0, *key_repeat_frames(frames=HELD_FRAMES)]
        assert len(acting_frames) > 1
        assert scene.named == [(frame, 'next') for frame in acting_frames]
        assert scene.just_pressed_seen == [(frame, 'next') for frame in acting_frames]

    @pytest.mark.draws_frames
    def test_a_binding_that_asks_for_repeats_acts_once_without_them(
        self, naming_game: tuple[RunningGame, ActionNamingScene]
    ) -> None:
        """Down held with key repeat off: 'next' on the press only."""
        game, scene = naming_game
        _hold(game, scene, pygame.K_DOWN, with_repeats=False)
        assert scene.named == [(0, 'next')]

    @pytest.mark.draws_frames
    def test_each_new_press_acts(self, naming_game: tuple[RunningGame, ActionNamingScene]) -> None:
        """Two holds of Up, each with repeats: 'jump' once for each press."""
        game, scene = naming_game
        _hold(game, scene, pygame.K_UP, with_repeats=True)
        scene.frame = 0
        _hold(game, scene, pygame.K_UP, with_repeats=True)
        assert scene.named == [(0, 'jump'), (0, 'jump')]


class TestKeyRepeatsBinding:
    """``bind(key_repeats=True)``: refused without a key, kept by a save."""

    def test_key_repeats_without_a_key_is_refused(self) -> None:
        """Only keys repeat (SDL repeats no gamepad button)."""
        with pytest.raises(ValueError, match='key_repeats=True'):
            ActionMap().bind('next', controller_button=pygame.CONTROLLER_BUTTON_A, key_repeats=True)

    def test_key_repeats_is_saved_and_loaded(self) -> None:
        """A key code and a key position binding keep the flag through to_dict and from_dict."""
        original = ActionMap()
        original.bind('next', keyboard=pygame.K_DOWN, scancode=pygame.KSCAN_S, key_repeats=True)
        original.bind('jump', keyboard=pygame.K_UP)
        saved = original.to_dict()
        assert saved['next'] == [
            {'type': 'KeyDown', 'code': pygame.K_DOWN, 'key_repeats': True},
            {'type': 'KeyDown', 'scancode': pygame.KSCAN_S, 'key_repeats': True},
        ]
        assert saved['jump'] == [{'type': 'KeyDown', 'code': pygame.K_UP}]
        assert ActionMap.from_dict(saved).to_dict() == saved

    @pytest.mark.draws_frames
    def test_a_map_saved_before_the_flag_acts_once_per_press(
        self, naming_game: tuple[RunningGame, ActionNamingScene]
    ) -> None:
        """A saved map with no 'key_repeats' field loads as press-only: a held key acts once."""
        game, scene = naming_game
        scene.actions = ActionMap.from_dict({
            'jump': [{'type': 'KeyDown', 'code': pygame.K_UP}],
            'next': [{'type': 'KeyDown', 'scancode': pygame.KSCAN_DOWN}],
        })
        _hold(game, scene, pygame.K_UP, with_repeats=True)
        scene.frame = 0
        _hold(game, scene, pygame.K_DOWN, with_repeats=True)
        assert scene.named == [(0, 'jump'), (0, 'next')]


class TestIsKeyRepeatInTheCurrentContext:
    """The engine's answer ActionMap asks for, outside a key press's delivery."""

    def test_anything_but_a_key_press_is_no_repeat(self) -> None:
        assert is_key_repeat_in_the_current_context(event=_key_up(pygame.K_UP)) is False
        assert is_key_repeat_in_the_current_context(event=_button_down(0)) is False

    def test_a_press_with_no_scene_manager_is_no_repeat(self) -> None:
        """A map used outside a running game: every key press is a press."""
        assert current_context().value(slot=SCENE_MANAGERS_SLOT).get(SceneManager) is None
        assert is_key_repeat_in_the_current_context(event=_key_down(pygame.K_UP)) is False

    @pytest.mark.draws_frames
    def test_a_press_asked_about_after_its_delivery_is_a_press(
        self, naming_game: tuple[RunningGame, ActionNamingScene]
    ) -> None:
        """A saved key press names its action whenever it is asked about outside a delivery.

        The repeat answer is the delivery's own: a repeat delivered since, or the key's release,
        changes nothing for a press asked about between frames (the review's probe, I1).
        """
        game, scene = naming_game
        game.run_frame(key_event(event_type=pygame.KEYDOWN, key=pygame.K_UP))
        saved_press = scene.key_downs[0]
        answers = [scene.actions.get_actions(saved_press)]
        game.run_frame(key_event(event_type=pygame.KEYDOWN, key=pygame.K_UP))
        # Precondition: that frame's key-down was a repeat, named nothing
        assert scene.named == [(0, 'jump')]
        answers.append(scene.actions.get_actions(saved_press))
        game.run_frame(key_event(event_type=pygame.KEYUP, key=pygame.K_UP))
        answers.append(scene.actions.get_actions(saved_press))
        assert answers == [['jump'], ['jump'], ['jump']]

    def test_a_manager_held_under_a_subclass_answers(self) -> None:
        """A context whose only scene manager is held under a subclass's class still answers.

        Two deliveries of the same key press, with no release between, through the manager's
        own ``deliver_event``: the first is a press, the second a repeat (review M4).
        """
        context = EngineContext(name='subclassed scene manager')
        press = key_event(event_type=pygame.KEYDOWN, key=pygame.K_UP)
        answers: list[bool] = []

        def deliver(raw_event: pygame.event.Event) -> bool:
            answers.append(
                is_key_repeat_in_the_current_context(event=HashableEvent.from_pygame(raw_event))
            )
            return True

        with context.active():
            manager = SubclassedSceneManager()
            assert set(current_context().value(slot=SCENE_MANAGERS_SLOT)) == {
                SubclassedSceneManager
            }
            for _ in range(2):
                manager._held_presses.drops_release(event=press, press_goes_to=PressGivenTo.SCENE)
                manager.deliver_event(deliver=deliver, event=press)
            # Outside the delivery, the same press is no repeat
            answers.append(
                is_key_repeat_in_the_current_context(event=HashableEvent.from_pygame(press))
            )
        assert answers == [False, True, False]


class SubclassedSceneManager(SceneManager):
    """A scene manager subclass, made before any SceneManager in its context."""
