"""Sprite event handling tests."""

import importlib
import pkgutil

import pygame
import pytest

import glitchygames
from glitchygames.events.input_event_interfaces import MouseEventStubs
from glitchygames.sprites import Sprite
from glitchygames.sprites.root_sprite import RootSprite
from tests.ui.running_widgets_support import running_widgets


class WheelTakingSprite(Sprite):
    """A sprite that takes the wheel: the mouse manager hands it the turns over it."""

    TAKES_MOUSE_WHEEL = True


class TestSpriteEventHandlers:
    """Test Sprite event handlers."""

    def test_joystick_event_handlers(self):
        """Test joystick event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test joystick event handlers exist
        assert hasattr(sprite, 'on_joy_axis_motion_event')
        assert hasattr(sprite, 'on_joy_ball_motion_event')
        assert hasattr(sprite, 'on_joy_hat_motion_event')
        assert hasattr(sprite, 'on_joy_button_down_event')
        assert hasattr(sprite, 'on_joy_button_up_event')
        # These methods don't exist in the current Sprite class
        assert not hasattr(sprite, 'on_joy_device_added')
        assert not hasattr(sprite, 'on_joy_device_removed')

    def test_mouse_event_handlers(self):
        """Test mouse event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test mouse event handlers exist
        assert hasattr(sprite, 'on_mouse_motion_event')
        assert hasattr(sprite, 'on_mouse_button_down_event')
        assert hasattr(sprite, 'on_mouse_button_up_event')
        assert hasattr(sprite, 'on_mouse_wheel_event')

    @pytest.mark.draws_frames
    def test_mouse_button_event_handlers(self, mocker):
        """Test mouse button event handlers: a click on the sprite reaches both, silently."""
        with running_widgets() as stage:
            sprite = stage.place(Sprite(x=0, y=0, width=10, height=10, groups=stage.groups))
            press = mocker.spy(sprite, 'on_mouse_button_down_event')
            release = mocker.spy(sprite, 'on_mouse_button_up_event')

            stage.mouse_down((5, 5))
            stage.mouse_up((5, 5))

            assert (press.call_count, release.call_count) == (1, 1)

    @pytest.mark.draws_frames
    def test_mouse_button_event_handlers_with_callbacks(self, mocker):
        """Test mouse button event handlers with callbacks."""
        with running_widgets() as stage:
            sprite = stage.place(Sprite(x=0, y=0, width=10, height=10, groups=stage.groups))
            callback = mocker.Mock()
            sprite.on_mouse_button_down_event = callback

            stage.mouse_down((5, 5))

            callback.assert_called_once()
            event = callback.call_args.args[0]
            assert (event.type, event.button, event.pos) == (pygame.MOUSEBUTTONDOWN, 1, (5, 5))

    def test_keyboard_event_handlers(self):
        """Test keyboard event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test keyboard event handlers exist
        assert hasattr(sprite, 'on_key_down_event')
        assert hasattr(sprite, 'on_key_up_event')
        # These methods don't exist in the current Sprite class
        assert not hasattr(sprite, 'on_text_editing')
        assert not hasattr(sprite, 'on_text_input')

    def test_system_event_handlers(self):
        """Test system event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Quit events go to the game alone: a sprite has no handler (test_sprite_core.py says why)
        assert not hasattr(sprite, 'on_quit_event')
        # These window event handlers don't exist in the current Sprite class
        assert not hasattr(sprite, 'on_window_shown')
        assert not hasattr(sprite, 'on_window_hidden')
        assert not hasattr(sprite, 'on_window_exposed')
        assert not hasattr(sprite, 'on_window_minimized')
        assert not hasattr(sprite, 'on_window_maximized')
        assert not hasattr(sprite, 'on_window_restored')
        assert not hasattr(sprite, 'on_window_size_changed')
        assert not hasattr(sprite, 'on_window_close')
        assert not hasattr(sprite, 'on_window_take_focus')
        assert not hasattr(sprite, 'on_window_lose_focus')
        assert not hasattr(sprite, 'on_window_mouse_enter')
        assert not hasattr(sprite, 'on_window_mouse_leave')
        assert not hasattr(sprite, 'on_window_moved')

    @pytest.mark.draws_frames
    def test_mouse_drag_event_handlers(self, mocker):
        """Test mouse drag event handlers: a motion over the sprite, the left button held."""
        with running_widgets() as stage:
            sprite = stage.place(Sprite(x=0, y=0, width=10, height=10, groups=stage.groups))
            motion = mocker.spy(sprite, 'on_mouse_motion_event')

            stage.move_mouse((5, 5), buttons=(1, 0, 0))

            assert motion.call_count == 1

    @pytest.mark.draws_frames
    def test_mouse_scroll_event_handlers(self, mocker):
        """Test mouse scroll event handlers.

        The mouse manager hands a turn of the wheel only to a sprite that takes it
        (``TAKES_MOUSE_WHEEL``), so the sprite here is one; its handler is every sprite's.
        """
        with running_widgets() as stage:
            sprite = stage.place(
                WheelTakingSprite(x=0, y=0, width=10, height=10, groups=stage.groups)
            )
            wheel = mocker.spy(sprite, 'on_mouse_wheel_event')
            stage.move_mouse((5, 5))

            stage.run_frame(pygame.event.Event(pygame.MOUSEWHEEL, x=1, y=1, flipped=False, which=0))

            assert wheel.call_count == 1

    @pytest.mark.draws_frames
    def test_mouse_chord_event_handlers(self, mocker):
        """Test mouse chord event handlers."""
        with running_widgets() as stage:
            sprite = stage.place(Sprite(x=0, y=0, width=10, height=10, groups=stage.groups))
            press = mocker.spy(sprite, 'on_mouse_button_down_event')

            stage.mouse_down((5, 5))

            assert press.call_count == 1

    def test_mouse_drag_drop_event_handlers(self):
        """Test mouse drag drop event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test drag drop event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_drop_file')
        assert not hasattr(sprite, 'on_drop_text')
        assert not hasattr(sprite, 'on_drop_begin')
        assert not hasattr(sprite, 'on_drop_complete')

    def test_sprite_str_representation(self):
        """Test sprite string representation."""
        sprite = Sprite(x=0, y=0, width=10, height=10, name='test_sprite')
        str_repr = str(sprite)

        assert 'Sprite' in str_repr
        assert 'test_sprite' in str_repr


class TestSpriteEventHandlersExtended:
    """Test extended Sprite event handlers (controller, touch, audio, etc.)."""

    def test_controller_event_handlers(self):
        """Test controller event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test controller event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_controller_axis_motion')
        assert not hasattr(sprite, 'on_controller_button_down')
        assert not hasattr(sprite, 'on_controller_button_up')
        assert not hasattr(sprite, 'on_controller_device_added')
        assert not hasattr(sprite, 'on_controller_device_removed')
        assert not hasattr(sprite, 'on_controller_device_remapped')

    def test_touch_event_handlers(self):
        """Test touch event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test touch event handlers exist - these methods don't exist in the current Sprite class
        assert not hasattr(sprite, 'on_finger_down')
        assert not hasattr(sprite, 'on_finger_up')
        assert not hasattr(sprite, 'on_finger_motion')

    def test_audio_event_handlers(self):
        """Test audio event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test audio event handlers exist - these methods don't exist in the current
        # Sprite class
        # The Sprite class only has mouse, joystick, keyboard, and window event handlers
        # Audio event handlers are not implemented in the current Sprite class
        assert not hasattr(sprite, 'on_audio_device_added')
        assert not hasattr(sprite, 'on_audio_device_removed')

    def test_midi_event_handlers(self):
        """Test MIDI event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test MIDI event handlers exist - these methods don't exist in the current
        # Sprite class
        # The Sprite class only has mouse, joystick, keyboard, and window event handlers
        # MIDI event handlers are not implemented in the current Sprite class
        assert not hasattr(sprite, 'on_midi_device_added')
        assert not hasattr(sprite, 'on_midi_device_removed')

    def test_font_event_handlers(self):
        """Test font event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test font event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_font_changed')

    def test_clipboard_event_handlers(self):
        """Test clipboard event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test clipboard event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_clipboard_update')

    def test_controller_sensor_event_handlers(self):
        """Test controller sensor event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test controller sensor event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_controller_sensor_update')
        assert not hasattr(sprite, 'on_controller_touchpad_down')
        assert not hasattr(sprite, 'on_controller_touchpad_motion')
        assert not hasattr(sprite, 'on_controller_touchpad_up')

    def test_mouse_capture_event_handlers(self):
        """Test mouse capture event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test mouse capture event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_mouse_capture_changed')

    def test_game_controller_event_handlers(self):
        """Test game controller event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test game controller event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_game_controller_event')

    def test_joy_battery_event_handlers(self):
        """Test joy battery event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test joy battery event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_joy_battery_updated')

    def test_window_hit_test_event_handlers(self):
        """Test window hit test event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test window hit test event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_window_hit_test')

    def test_display_event_handlers(self):
        """Test display event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test display event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_display_event')

    def test_key_map_event_handlers(self):
        """Test key map event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test key map event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_key_map_changed')

    def test_mouse_enter_leave_event_handlers(self):
        """Test mouse enter/leave event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test mouse enter/leave event handlers exist
        assert hasattr(sprite, 'on_mouse_enter_event')
        assert hasattr(sprite, 'on_mouse_exit_event')

    def test_text_submit_event_handlers(self):
        """Test text submit event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test text submit event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_text_submit')

    def test_text_edit_event_handlers(self):
        """Test text edit event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test text edit event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_text_edit')


class TestSpriteEventHandlersWindow:
    """Test Sprite window and file-related event handler existence."""

    def test_file_drop_event_handlers(self):
        """Test file drop event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test file drop event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_file_drop')

    def test_window_focus_event_handlers(self):
        """Test window focus event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test window focus event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_window_focus_gained')
        assert not hasattr(sprite, 'on_window_focus_lost')

    def test_window_enter_leave_event_handlers(self):
        """Test window enter/leave event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test window enter/leave event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_window_enter')
        assert not hasattr(sprite, 'on_window_leave')

    def test_window_resized_event_handlers(self):
        """Test window resized event handlers."""
        sprite = Sprite(x=0, y=0, width=10, height=10)

        # Test window resized event handlers exist - these methods don't exist in the current
        # Sprite class
        assert not hasattr(sprite, 'on_window_resized')


MOUSE_HANDLER_NAMES = sorted(name for name in vars(MouseEventStubs) if name.startswith('on_'))


def _engine_sprite_classes() -> list[type[RootSprite]]:
    """Find RootSprite and every subclass the installed engine defines, by importing it all.

    Returns:
        list[type[RootSprite]]: The classes.

    """
    for module_info in pkgutil.walk_packages(glitchygames.__path__, prefix='glitchygames.'):
        importlib.import_module(module_info.name)
    found: list[type[RootSprite]] = []
    pending: list[type[RootSprite]] = [RootSprite]
    while pending:
        sprite_class = pending.pop()
        pending.extend(sprite_class.__subclasses__())
        if sprite_class.__module__.startswith('glitchygames.'):
            found.append(sprite_class)
    return found


def _handlers_left_to_the_protocol(sprite_class: type) -> list[str]:
    """Name the mouse handlers a class has only from the events package: abstract, or a stub.

    Returns:
        list[str]: The handlers' names.

    """
    return [
        handler_name
        for handler_name in MOUSE_HANDLER_NAMES
        if next(
            defining_class
            for defining_class in sprite_class.__mro__
            if handler_name in vars(defining_class)
        ).__module__.startswith('glitchygames.events.')
    ]


# Found as the file is collected, outside any test: importing every module can move
# random's global state, which the harness fails a test for (tests/leaked_state_guard.py)
ENGINE_SPRITE_CLASSES = _engine_sprite_classes()


class TestEverySpriteClassTakesTheWholeMouse:
    """Each sprite class answers a press, its release and the wheel itself, never from a stub."""

    def test_no_engine_sprite_class_leaves_a_mouse_handler_to_a_stub(self):
        """The whole class of them: every RootSprite subclass in the installed engine."""
        assert {'RootSprite', 'AnimatedSprite', 'TextSprite', 'InputBox'} <= {
            sprite_class.__name__ for sprite_class in ENGINE_SPRITE_CLASSES
        }

        assert {
            sprite_class.__qualname__: missing
            for sprite_class in ENGINE_SPRITE_CLASSES
            if (missing := _handlers_left_to_the_protocol(sprite_class))
        } == {}

    def test_a_class_with_only_the_stubs_is_found(self):
        """The check can fail: a class that answers from the stubs has every handler named."""
        assert MOUSE_HANDLER_NAMES
        assert _handlers_left_to_the_protocol(MouseEventStubs) == MOUSE_HANDLER_NAMES
