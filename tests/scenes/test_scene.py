"""Tests for Scene class functionality."""

import contextlib
import gc
import logging
import re
import sys
import typing
import weakref
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.backgrounds import (
    BackgroundPattern,
    background_pattern_surface,
    set_active_default_background_pattern,
)
from glitchygames.checks import MissingValueError, required
from glitchygames.color import BLUE, RED
from glitchygames.engine_context import EngineContext
from glitchygames.events import ALL_EVENTS, FPSEVENT, JOYBATTERYUPDATED, SDL_ONLY_EVENT_TYPE_NAMES
from glitchygames.events.base import event_type_name
from glitchygames.input.input_devices import InputMode
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.interfaces import SceneInterface
from glitchygames.lighting.lights import DEFAULT_LIGHT_SET
from glitchygames.lighting.scene import SceneLighting
from glitchygames.opacity import OPAQUE, has_per_pixel_alpha
from glitchygames.performance import AdaptiveClamping
from glitchygames.performance import adaptive_clamping as adaptive_clamping_module
from glitchygames.recording import post_input_event
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes import scene as scene_module
from glitchygames.scenes.scene import ACTIVE_SCENE, JITTER_SAMPLE_BUFFER_MAX_SIZE
from glitchygames.sources import advance_frame_clock
from glitchygames.sprite_calls import RemovalNotingGroup, SpriteHandlerPlans
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.transitions.fade import FadeTransition
from glitchygames.ui.input_settings import (
    gain_input_focus,
    input_focus_holds_begun,
    release_input_focus,
)
from tests.display_canvas import CANVAS_PATTERN
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK
from tests.logged_messages import logged_message
from tests.running_game_support import (
    ExpectedDiscards,
    RunningGame,
    controller_button,
    joystick_button,
    key_event,
    running_game,
)
from tests.ui.running_widgets_support import held_buttons, running_widgets

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from pytest_mock import MockType

    from glitchygames.events import KeyEvent


def _install_frame_input(*, mouse_position: tuple[int, int], mouse_focused: bool) -> None:
    """Make a snapshot with this mouse this frame's polled input (``current_input()``).

    The autouse ``reset_engine_sources`` fixture (tests/harness.py) resets it after the test.
    """
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=mouse_position,
            mouse_buttons=(False, False, False),
            mouse_focused=mouse_focused,
        )
    )


@contextlib.contextmanager
def _only_these_event_types_blocked(blocked_types: set[int]) -> Generator[None]:
    """Block exactly ``blocked_types`` at SDL's real queue, then restore each type's state.

    Yields:
        None: While only those types are blocked.

    """
    previously_blocked = {
        event_type: pygame.event.get_blocked(event_type)
        for event_type in (*ALL_EVENTS, *SDL_ONLY_EVENT_TYPE_NAMES)
    }
    pygame.event.set_allowed(None)
    for event_type in blocked_types:
        pygame.event.set_blocked(event_type)
    try:
        yield
    finally:
        for event_type, was_blocked in previously_blocked.items():
            if was_blocked:
                pygame.event.set_blocked(event_type)
            else:
                pygame.event.set_allowed(event_type)


class SpriteWithoutFocusLoss(pygame.sprite.DirtySprite):
    """pygame's own sprite, focused, with no ``on_focus_lost`` handler."""

    is_active: bool = True


class RecordingSprite(pygame.sprite.DirtySprite):
    """A real 8x8 sprite for a real sprite group that notes what the scene asks of it."""

    def __init__(self, *, dirty: int = 0, is_active: bool = False, name: str = 'test') -> None:
        """Make the sprite: red, at the origin, with no calls noted yet.

        Args:
            dirty: Its dirty flag (a group marks a sprite dirty when it is added).
            is_active: Whether it has keyboard focus.
            name: Its name.

        """
        super().__init__()
        image = pygame.Surface((8, 8))
        image.fill(RED)
        self.image = image
        self.rect = image.get_rect()
        self.dirty = dirty
        self.is_active = is_active
        self.name = name
        self.key_down_events: list[KeyEvent] = []
        self.update_count = 0
        self.nested_update_count = 0
        self.focus_lost_count = 0

    def update_nested_sprites(self) -> None:
        """Note that the scene asked for its nested sprites to be updated."""
        self.nested_update_count += 1

    def update(self, *args: object, **kwargs: object) -> None:
        """Note that the scene updated it."""
        self.update_count += 1

    def on_key_down_event(self, event: KeyEvent) -> None:
        """Note a key-down the scene gave it."""
        self.key_down_events.append(event)

    def on_focus_lost(self) -> None:
        """Note that the scene took its focus away."""
        self.focus_lost_count += 1


class PlainGame(Scene):
    """A plain Scene with nothing of its own, run as a game: the ``Scene()`` the tests made by hand.

    No sprite and no handler of its own, so each input reaches Scene's own handler (or the stub it
    falls through to), and a press or release is over nothing, as it was by hand.
    """

    NAME = 'Plain game'


@contextlib.contextmanager
def _running_plain_game() -> Generator[tuple[RunningGame, PlainGame]]:
    """Run the plain game, the stand-in stick and pad plugged in, the pad on its controller layer.

    Yields:
        The running game and its scene.

    """
    with running_game(
        scene_class=PlainGame,
        input_mode=InputMode.AUTO,
        stand_in_devices=(STAND_IN_STICK, STAND_IN_PAD),
    ) as running:
        yield running


def _take_quit_events() -> list[pygame.event.Event]:
    """Remove and return the QUIT events waiting in pygame's real event queue.

    Returns:
        The QUIT events.

    """
    return pygame.event.get(eventtype=pygame.QUIT)


def _types_and_keys(key_events: list[KeyEvent]) -> list[tuple[int, int]]:
    """Return the type and key of each key event a sprite noted, in order.

    The engine hands a sprite its own copy of the posted event, so the event cannot be compared
    by identity, as a hand call's could: its type and key are.

    Returns:
        The (type, key) of each event.

    """
    return [(key_event.type, key_event.key) for key_event in key_events]


# Where the tests point and press: the position the hand calls gave their events
POINTER = (100, 100)
# A key no scene acts on
PLAIN_KEY = pygame.K_a


def _press(button: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=POINTER, button=button)


def _release(button: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONUP, pos=POINTER, button=button)


def _touchpad(event_type: int) -> pygame.event.Event:
    return pygame.event.Event(
        event_type,
        instance_id=STAND_IN_PAD.instance_id,
        touchpad=0,
        finger=0,
        x=0.5,
        y=0.5,
        pressure=1.0,
    )


def _finger(event_type: int) -> pygame.event.Event:
    return pygame.event.Event(
        event_type, touch_id=0, finger_id=0, x=0.5, y=0.5, dx=0.0, dy=0.0, pressure=1.0
    )


def _unplugged(*, instance_id: int, mapped: bool) -> tuple[pygame.event.Event, ...]:
    """Return what SDL posts when a device is unplugged (a mapped pad: both layers)."""
    removed = pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=instance_id)
    if not mapped:
        return (removed,)
    return (removed, pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id))


# Each input handler of a plain Scene, and the frames of input a player sends that reach it: the
# hand calls' Mock events made real (a key no scene acts on; a press or release over nothing, at
# the hand calls' position; the stand-in stick's or pad's). A release is a lone one, as the hand
# call's was; a device is unplugged before it is plugged in again
PLAIN_SCENE_INPUT: dict[str, tuple[tuple[pygame.event.Event, ...], ...]] = {
    'on_key_down_event': ((key_event(event_type=pygame.KEYDOWN, key=PLAIN_KEY),),),
    'on_key_up_event': ((key_event(event_type=pygame.KEYUP, key=PLAIN_KEY),),),
    'on_mouse_button_down_event': ((_press(1),),),
    'on_mouse_button_up_event': ((_release(1),),),
    'on_left_mouse_button_down_event': ((_press(1),),),
    'on_middle_mouse_button_down_event': ((_press(2),),),
    'on_right_mouse_button_down_event': ((_press(3),),),
    'on_left_mouse_button_up_event': ((_release(1),),),
    'on_middle_mouse_button_up_event': ((_release(2),),),
    'on_right_mouse_button_up_event': ((_release(3),),),
    'on_mouse_motion_event': (
        (pygame.event.Event(pygame.MOUSEMOTION, pos=POINTER, rel=POINTER, buttons=(0, 0, 0)),),
    ),
    'on_mouse_wheel_event': (
        (pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1, flipped=False, which=0),),
    ),
    'on_joy_axis_motion_event': (
        (
            pygame.event.Event(
                pygame.JOYAXISMOTION, instance_id=STAND_IN_STICK.instance_id, axis=0, value=0.5
            ),
        ),
    ),
    'on_joy_button_down_event': (
        (joystick_button(instance_id=STAND_IN_STICK.instance_id, button=0, pressed=True),),
    ),
    'on_joy_button_up_event': (
        (joystick_button(instance_id=STAND_IN_STICK.instance_id, button=0, pressed=False),),
    ),
    'on_joy_hat_motion_event': (
        (
            pygame.event.Event(
                pygame.JOYHATMOTION, instance_id=STAND_IN_STICK.instance_id, hat=0, value=(1, 0)
            ),
        ),
    ),
    'on_joy_ball_motion_event': (
        (
            pygame.event.Event(
                pygame.JOYBALLMOTION, instance_id=STAND_IN_STICK.instance_id, ball=0, rel=(1, 0)
            ),
        ),
    ),
    'on_joy_device_added_event': (
        _unplugged(instance_id=STAND_IN_STICK.instance_id, mapped=False),
        (
            pygame.event.Event(
                pygame.JOYDEVICEADDED,
                device_index=STAND_IN_STICK.device_index,
                guid=STAND_IN_STICK.guid,
            ),
        ),
    ),
    'on_joy_device_removed_event': (
        _unplugged(instance_id=STAND_IN_STICK.instance_id, mapped=False),
    ),
    'on_controller_axis_motion_event': (
        (
            pygame.event.Event(
                pygame.CONTROLLERAXISMOTION,
                instance_id=STAND_IN_PAD.instance_id,
                axis=pygame.CONTROLLER_AXIS_LEFTX,
                value=16384,
            ),
        ),
    ),
    'on_controller_button_down_event': (
        (controller_button(instance_id=STAND_IN_PAD.instance_id, button=0, pressed=True),),
    ),
    'on_controller_button_up_event': (
        (controller_button(instance_id=STAND_IN_PAD.instance_id, button=0, pressed=False),),
    ),
    'on_controller_device_added_event': (
        _unplugged(instance_id=STAND_IN_PAD.instance_id, mapped=True),
        (
            pygame.event.Event(
                pygame.CONTROLLERDEVICEADDED,
                device_index=STAND_IN_PAD.device_index,
                guid=STAND_IN_PAD.guid,
            ),
        ),
    ),
    'on_controller_device_removed_event': (
        _unplugged(instance_id=STAND_IN_PAD.instance_id, mapped=True),
    ),
    'on_controller_device_remapped_event': (
        (
            pygame.event.Event(
                pygame.CONTROLLERDEVICEREMAPPED, instance_id=STAND_IN_PAD.instance_id
            ),
        ),
    ),
    'on_controller_touchpad_down_event': ((_touchpad(pygame.CONTROLLERTOUCHPADDOWN),),),
    'on_controller_touchpad_motion_event': ((_touchpad(pygame.CONTROLLERTOUCHPADMOTION),),),
    'on_controller_touchpad_up_event': ((_touchpad(pygame.CONTROLLERTOUCHPADUP),),),
    'on_touch_down_event': ((_finger(pygame.FINGERDOWN),),),
    'on_touch_motion_event': ((_finger(pygame.FINGERMOTION),),),
    'on_touch_up_event': ((_finger(pygame.FINGERUP),),),
    'on_drop_begin_event': ((pygame.event.Event(pygame.DROPBEGIN),),),
    'on_drop_file_event': (
        (pygame.event.Event(pygame.DROPFILE, file='/nonexistent/dropped.toml'),),
    ),
    'on_drop_text_event': ((pygame.event.Event(pygame.DROPTEXT, text='dropped'),),),
    'on_drop_complete_event': ((pygame.event.Event(pygame.DROPCOMPLETE),),),
    'on_text_input_event': ((pygame.event.Event(pygame.TEXTINPUT, text='a'),),),
}

# The handlers a plain Scene falls through to a stub for (glitchygames/events/
# input_event_interfaces.py), which reports the event: it raises under --no-unhandled-events,
# which the harness gives every game, and logs on a player's run (with --debug-events). The hand
# calls made the scene with a player's options, so these cases run as a player's game does: without
# the flag, with the log on, and each checks the stub logged the event it was sent
REPORTED_BY_A_STUB = frozenset({
    'on_mouse_motion_event',
    'on_mouse_wheel_event',
    'on_joy_axis_motion_event',
    'on_joy_hat_motion_event',
    'on_joy_ball_motion_event',
    'on_controller_axis_motion_event',
    'on_controller_touchpad_down_event',
    'on_controller_touchpad_motion_event',
    'on_controller_touchpad_up_event',
    'on_drop_begin_event',
    'on_drop_file_event',
    'on_drop_text_event',
    'on_drop_complete_event',
})
PLAYERS_RUN = pytest.mark.unhandled_events_allowed(
    reason=(
        "a plain Scene's stub on a player's run, as the scene the test made by hand had it: it "
        'logs the event and raises nothing'
    )
)


def _marks_of_a_stub(*, handler_name: str, debug_events: bool) -> list[pytest.MarkDecorator]:
    """Return the marks of a stub's case: a player's run, and the warning it logs if any.

    A plain run (no --debug-events) logs nothing. A run with --debug-events logs one warning,
    declared (glitchygames.testing.expected_logs) by the event's name, so a stub logging another
    event, or none, fails.

    Returns:
        The marks.

    """
    if not debug_events:
        return [PLAYERS_RUN]
    event_name = event_type_name(PLAIN_SCENE_INPUT[handler_name][-1][-1].type)
    return [
        PLAYERS_RUN,
        pytest.mark.expected_log('WARNING', 'game.events', f'Unhandled Event: {event_name} '),
    ]


def plain_scene_cases(handler_names: Sequence[str]) -> list[object]:
    """Return the cases of each handler: a stub's two player runs (``REPORTED_BY_A_STUB``).

    A stub runs plain (``debug_events`` False) and with --debug-events (True); any other handler
    runs once, plain.

    Returns:
        The ``pytest.param`` cases of (handler name, debug_events), with readable ids.

    """
    return [
        pytest.param(
            handler_name,
            debug_events,
            id=f'{handler_name}-{"debug-events" if debug_events else "plain"}'
            if handler_name in REPORTED_BY_A_STUB
            else handler_name,
            marks=_marks_of_a_stub(handler_name=handler_name, debug_events=debug_events)
            if handler_name in REPORTED_BY_A_STUB
            else [],
        )
        for handler_name in handler_names
        for debug_events in ((False, True) if handler_name in REPORTED_BY_A_STUB else (False,))
    ]


# A scene's mouse button handlers: the generic press and release, then each button's own
BUTTON_HANDLERS = (
    'on_mouse_button_down_event',
    'on_mouse_button_up_event',
    'on_left_mouse_button_down_event',
    'on_middle_mouse_button_down_event',
    'on_right_mouse_button_down_event',
    'on_left_mouse_button_up_event',
    'on_middle_mouse_button_up_event',
    'on_right_mouse_button_up_event',
)
BUTTON_SIDES = {1: 'left', 2: 'middle', 3: 'right'}


def _button_record(event: pygame.event.Event) -> dict[str, int]:
    """Return the counts a press or release of a button gives the scene's button handlers.

    The generic handler and the button's own, once each; the others none.

    Returns:
        The counts, by handler name.

    """
    half = 'down' if event.type == pygame.MOUSEBUTTONDOWN else 'up'
    acting = {
        f'on_mouse_button_{half}_event',
        f'on_{BUTTON_SIDES[event.button]}_mouse_button_{half}_event',
    }
    return {handler_name: int(handler_name in acting) for handler_name in BUTTON_HANDLERS}


def logged_unhandled_events(*, caplog, event: pygame.event.Event) -> list[str]:
    """Return the messages the stub logged for an event, by the event's name.

    Returns:
        The messages (``Unhandled Event: NAME ...``) of that event type.

    """
    prefix = f'Unhandled Event: {event_type_name(event.type)} '
    return [
        record.getMessage() for record in caplog.records if record.getMessage().startswith(prefix)
    ]


def check_a_plain_scene_takes_its_input(
    *, handler_name: str, debug_events: bool, mocker, caplog
) -> None:
    """Post a handler's input to the running plain game: it reaches the handler, and raises nothing.

    The handler gets exactly one event, of the type posted last; every posted event is delivered
    (``RunningGame.run_frame``). A press or release of a mouse button is checked against the whole
    record of the scene's button handlers, so one handed to a wrong handler too fails. A handler
    that is a stub (``REPORTED_BY_A_STUB``) runs as each player's run: plain (``debug_events``
    False: no error, and no log record of the event) and with ``--debug-events`` (the event is
    posted twice, the handler gets both, and the stub logs the event by name once).
    """
    frames = PLAIN_SCENE_INPUT[handler_name]
    last_event = frames[-1][-1]
    is_a_stub = handler_name in REPORTED_BY_A_STUB
    with _running_plain_game() as (game, scene):
        if is_a_stub:
            assert scene.options['no_unhandled_events'] is False
            assert scene.options['debug_events'] is False
            scene.options['debug_events'] = debug_events
            caplog.set_level(logging.WARNING)
        button_handlers = (
            _spy_on_each(mocker, scene=scene, handler_names=BUTTON_HANDLERS)
            if handler_name in BUTTON_HANDLERS
            else {}
        )
        handler = button_handlers.get(handler_name) or mocker.spy(scene, handler_name)

        posts = 2 if debug_events else 1
        for _ in range(posts):
            for frame in frames:
                game.run_frame(*frame)

        assert handler.call_count == posts
        assert handler.call_args.args[0].type == last_event.type
        if button_handlers:
            assert _counts(button_handlers) == _button_record(last_event)
        if is_a_stub:
            logged = logged_unhandled_events(caplog=caplog, event=last_event)
            assert len(logged) == (1 if debug_events else 0)


class TestScene:
    """Test Scene class functionality."""

    def test_scene_initialization_default(self, mocker):
        """Test Scene initialization with default parameters."""
        scene = Scene()

        # Check basic attributes
        assert scene.target_fps == 0
        assert scene.fps == 0
        assert scene.dt == 0
        assert scene.dt_timer == 0
        assert scene.dirty == 1
        assert scene.options == {'debug_events': False, 'no_unhandled_events': False}
        assert scene.name == type(scene).__name__
        # No colour set: the background shows the default pattern (glitchygames/backgrounds.py)
        assert scene.background_color is None
        assert scene.background_pattern is CANVAS_PATTERN
        # No switch pending
        assert scene.next_scene is None
        assert scene.rects is None
        assert scene.screen is not None
        assert scene.screen_width > 0
        assert scene.screen_height > 0
        assert scene.all_sprites is not None
        assert scene.background is not None
        assert scene.image is not None
        assert scene.rect is not None

    def test_scene_initialization_with_options(self, mocker):
        """Test Scene initialization with options."""
        options = {'test': 'value'}
        scene = Scene(options=options)

        assert scene.options == options

    def test_scene_initialization_with_groups(self, mocker):
        """Test Scene initialization with sprite groups."""
        mock_groups = mocker.Mock()
        scene = Scene(groups=mock_groups)

        assert scene.all_sprites == mock_groups

    @pytest.mark.draws_frames
    def test_scene_screenshot_property(self):
        """The screenshot is a copy of what is on the display, not the display itself."""
        scene = Scene()
        assert scene.screen is not None
        scene.screen.fill(BLUE)

        screenshot = scene.screenshot
        scene.screen.fill(RED)  # a later frame must not change the screenshot

        assert screenshot is not scene.screen
        assert screenshot.get_size() == scene.screen.get_size()
        # RGB: the display's pixel format may or may not carry alpha
        screenshot_pixels = pygame.surfarray.pixels3d(screenshot)
        assert (screenshot_pixels == BLUE[:3]).all()
        del screenshot_pixels  # release the screenshot's pixel lock

    def test_scene_background_color_property(self, mocker):
        """Test Scene background_color property."""
        scene = Scene()

        # No colour until one is set: the background shows the default pattern
        assert scene.background_color is None

        # An RGB colour is normalized to opaque RGBA
        scene.background_color = RED
        assert scene.background_color == (*RED, OPAQUE)
        # A colour replaces the pattern
        assert scene.background_pattern is None
        # The background surface is filled with it, opaque (alpha 0 showed black on cocoa,
        # BUGS.md #142)
        background_pixels = pygame.surfarray.pixels3d(scene.background)
        assert (background_pixels == RED[:3]).all()
        del background_pixels  # release the background's pixel lock
        assert scene.background.get_at((0, 0)) == (*RED, OPAQUE)

    def test_scene_background_color_setter(self, mocker):
        """Test Scene background_color setter."""
        scene = Scene()

        # An RGB colour is normalized to opaque RGBA
        scene.background_color = BLUE
        assert scene.background_color == (*BLUE, OPAQUE)

    def test_scene_setup_method(self, mocker):
        """Test Scene setup method."""
        scene = Scene()

        # Test setup method (should not raise exceptions)
        scene.setup()

    def test_scene_update_method(self, mocker):
        """Test Scene update method."""
        scene = Scene()

        # Test update method (should not raise exceptions)
        scene.update()

    def test_scene_render_method(self):
        """render() clears the given surface to the scene's background."""
        scene = Scene()
        scene.background_color = BLUE
        target = pygame.Surface(scene.background.get_size())
        target.fill(RED)

        scene.render(target)

        # An empty group's first draw puts the whole background down (RGB compare)
        target_pixels = pygame.surfarray.pixels3d(target)
        assert (target_pixels == BLUE[:3]).all()
        del target_pixels  # release the target's pixel lock
        assert scene.rects is not None

    def test_scene_cleanup_method(self, mocker):
        """Test Scene cleanup method."""
        scene = Scene()

        # Test cleanup method (should not raise exceptions)
        scene.cleanup()

    def test_scene_on_user_event(self, mocker):
        """Test Scene on_user_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test user event handling
        scene.on_user_event(mock_event)

    def test_scene_on_quit_event(self, mocker):
        """Test Scene on_quit_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test quit event handling
        scene.on_quit_event(mock_event)

    def test_scene_on_fps_event(self, mocker):
        """Test Scene on_fps_event method."""
        scene = Scene()
        mock_event = mocker.Mock()
        mock_event.fps = 60

        # Test FPS event handling
        scene.on_fps_event(mock_event)

    def test_scene_on_game_event(self, mocker):
        """Test Scene on_game_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test game event handling
        scene.on_game_event(mock_event)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('handler_name', 'debug_events'),
        plain_scene_cases([
            'on_key_down_event',
            'on_key_up_event',
            'on_mouse_button_down_event',
            'on_mouse_button_up_event',
            'on_mouse_motion_event',
            'on_mouse_wheel_event',
        ]),
    )
    def test_a_plain_scene_takes_a_key_or_the_mouse(
        self, mocker, caplog, handler_name, debug_events
    ):
        """A key, a press, a release, a motion or a wheel turn a player sends raises nothing."""
        check_a_plain_scene_takes_its_input(
            handler_name=handler_name, debug_events=debug_events, mocker=mocker, caplog=caplog
        )


class TestSceneLifetime:
    """When a scene's memory is given back."""

    def test_a_scene_no_longer_referenced_is_freed_at_once(self):
        """A scene is not in a reference cycle with itself, so the last reference frees it.

        A scene in a cycle waits for the cycle collector, which counts objects, not bytes, so
        a few finished scenes holding megabytes of surfaces piled up (the Linux CI test job ran
        out of memory).
        """
        scene = Scene()
        scene_reference = weakref.ref(scene)
        gc.disable()
        try:
            del scene
            assert scene_reference() is None
        finally:
            gc.enable()


class TestSceneJoystickControllerEvents:
    """Test Scene joystick and controller event methods."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('handler_name', 'debug_events'),
        plain_scene_cases([
            'on_joy_axis_motion_event',
            'on_joy_button_down_event',
            'on_joy_button_up_event',
            'on_joy_hat_motion_event',
            'on_joy_ball_motion_event',
            'on_joy_device_added_event',
            'on_joy_device_removed_event',
            'on_controller_axis_motion_event',
            'on_controller_button_down_event',
            'on_controller_button_up_event',
            'on_controller_device_added_event',
            'on_controller_device_removed_event',
            'on_controller_device_remapped_event',
            'on_controller_touchpad_down_event',
            'on_controller_touchpad_motion_event',
            'on_controller_touchpad_up_event',
        ]),
    )
    def test_a_plain_scene_takes_a_joystick_or_controller_event(
        self, mocker, caplog, handler_name, debug_events
    ):
        """The stand-in stick's or pad's buttons, plugging and unplugging raise nothing.

        A device is unplugged before it is plugged in again, as a player does: the engine drops
        an add for a device it already has, and the stand-in stick is plugged in from the start,
        so its add without the unplug never reaches the scene.
        """
        check_a_plain_scene_takes_its_input(
            handler_name=handler_name, debug_events=debug_events, mocker=mocker, caplog=caplog
        )


class TestSceneWindowEvents:
    """Test Scene window and audio device event methods."""

    def test_scene_on_audio_device_added_event(self, mocker):
        """Test Scene on_audio_device_added_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test audio device added event handling
        scene.on_audio_device_added_event(mock_event)

    def test_scene_on_audio_device_removed_event(self, mocker):
        """Test Scene on_audio_device_removed_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test audio device removed event handling
        scene.on_audio_device_removed_event(mock_event)

    def test_scene_on_window_close_event(self, mocker):
        """Test Scene on_window_close_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window close event handling
        scene.on_window_close_event(mock_event)

    def test_scene_on_window_enter_event(self, mocker):
        """Test Scene on_window_enter_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window enter event handling
        scene.on_window_enter_event(mock_event)

    def test_scene_on_window_leave_event(self, mocker):
        """Test Scene on_window_leave_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window leave event handling
        scene.on_window_leave_event(mock_event)

    def test_scene_on_window_focus_gained_event(self, mocker):
        """Test Scene on_window_focus_gained_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window focus gained event handling
        scene.on_window_focus_gained_event(mock_event)

    def test_scene_on_window_focus_lost_event(self, mocker):
        """Test Scene on_window_focus_lost_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window focus lost event handling
        scene.on_window_focus_lost_event(mock_event)

    def test_scene_on_window_resized_event(self, mocker):
        """Test Scene on_window_resized_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window resized event handling
        scene.on_window_resized_event(mock_event)

    def test_scene_on_window_moved_event(self, mocker):
        """Test Scene on_window_moved_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window moved event handling
        scene.on_window_moved_event(mock_event)

    def test_scene_on_window_minimized_event(self, mocker):
        """Test Scene on_window_minimized_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window minimized event handling
        scene.on_window_minimized_event(mock_event)

    def test_scene_on_window_maximized_event(self, mocker):
        """Test Scene on_window_maximized_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window maximized event handling
        scene.on_window_maximized_event(mock_event)

    def test_scene_on_window_restored_event(self, mocker):
        """Test Scene on_window_restored_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window restored event handling
        scene.on_window_restored_event(mock_event)

    def test_scene_on_window_shown_event(self, mocker):
        """Test Scene on_window_shown_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window shown event handling
        scene.on_window_shown_event(mock_event)

    def test_scene_on_window_hidden_event(self, mocker):
        """Test Scene on_window_hidden_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window hidden event handling
        scene.on_window_hidden_event(mock_event)

    def test_scene_on_window_exposed_event(self, mocker):
        """Test Scene on_window_exposed_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window exposed event handling
        scene.on_window_exposed_event(mock_event)

    def test_scene_on_window_take_focus_event(self, mocker):
        """Test Scene on_window_take_focus_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window take focus event handling
        scene.on_window_take_focus_event(mock_event)

    def test_scene_on_window_size_changed_event(self, mocker):
        """Test Scene on_window_size_changed_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window size changed event handling
        scene.on_window_size_changed_event(mock_event)

    def test_scene_on_window_hit_test_event(self, mocker):
        """Test Scene on_window_hit_test_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test window hit test event handling
        scene.on_window_hit_test_event(mock_event)


class TestSceneInputEvents:
    """Test Scene touch, drop, text, MIDI, and font event methods."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('handler_name', 'debug_events'),
        plain_scene_cases([
            'on_touch_down_event',
            'on_touch_motion_event',
            'on_touch_up_event',
            'on_drop_begin_event',
            'on_drop_file_event',
            'on_drop_text_event',
            'on_drop_complete_event',
            'on_text_input_event',
        ]),
    )
    def test_a_plain_scene_takes_a_touch_drop_or_text_event(
        self, mocker, caplog, handler_name, debug_events
    ):
        """A finger on the screen, a drop or typed text a player sends raises nothing."""
        check_a_plain_scene_takes_its_input(
            handler_name=handler_name, debug_events=debug_events, mocker=mocker, caplog=caplog
        )

    def test_scene_on_multi_touch_down_event(self, mocker):
        """Test Scene on_multi_touch_down_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test multi touch down event handling
        scene.on_multi_touch_down_event(mock_event)

    def test_scene_on_multi_touch_motion_event(self, mocker):
        """Test Scene on_multi_touch_motion_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test multi touch motion event handling
        scene.on_multi_touch_motion_event(mock_event)

    def test_scene_on_multi_touch_up_event(self, mocker):
        """Test Scene on_multi_touch_up_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test multi touch up event handling
        scene.on_multi_touch_up_event(mock_event)

    def test_scene_on_text_editing_event(self, mocker):
        """Test Scene on_text_editing_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test text editing event handling
        scene.on_text_editing_event(mock_event)

    def test_scene_on_midi_in_event(self, mocker):
        """Test Scene on_midi_in_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test MIDI in event handling
        scene.on_midi_in_event(mock_event)

    def test_scene_on_midi_out_event(self, mocker):
        """Test Scene on_midi_out_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test MIDI out event handling
        scene.on_midi_out_event(mock_event)

    def test_scene_on_font_changed_event(self, mocker):
        """Test Scene on_font_changed_event method."""
        scene = Scene()
        mock_event = mocker.Mock()

        # Test font changed event handling
        scene.on_font_changed_event(mock_event)


class TestSceneDtTick:
    """Test Scene.dt_tick() method."""

    def test_dt_tick_updates_dt_and_timer(self):
        """Test dt_tick accumulates delta time."""
        scene = Scene()
        assert scene.dt == 0
        assert scene.dt_timer == 0

        scene.dt_tick(0.016)
        assert abs(scene.dt - 0.016) < 1e-9
        assert abs(scene.dt_timer - 0.016) < 1e-9

        scene.dt_tick(0.017)
        assert abs(scene.dt - 0.017) < 1e-9
        assert abs(scene.dt_timer - 0.033) < 0.001


class TestSceneAnimatesByTime:
    """A plain AnimatedSprite in a scene advances by the frame's dt, not 16 ms (BUGS.md #115)."""

    @staticmethod
    def _two_frame_sprite(scene: Scene) -> AnimatedSprite:
        """Return a playing AnimatedSprite of two 0.1 s frames in the scene's group.

        Returns:
            The sprite, on its first frame.

        """
        sprite = AnimatedSprite()
        surface = pygame.Surface((4, 4))
        sprite.add_animation(
            'blink', [SpriteFrame(surface, duration=0.1), SpriteFrame(surface, duration=0.1)]
        )
        sprite.play('blink')
        sprite.dirty = 2
        scene.all_sprites.add(sprite)
        return sprite

    def test_one_long_frame_advances_the_animation(self):
        """A 0.15 s frame (below 7 FPS) moves to the second frame; 16 ms would not."""
        scene = Scene()
        sprite = self._two_frame_sprite(scene)

        scene.dt_tick(0.15)
        scene.update()

        assert sprite.frame_manager.current_frame == 1

    def test_short_frames_do_not_advance_it_early(self):
        """Ten 1 ms frames are 10 ms: still the first frame (16 ms each would be 160 ms)."""
        scene = Scene()
        sprite = self._two_frame_sprite(scene)

        for _ in range(10):
            scene.dt_tick(0.001)
            scene.update()

        assert sprite.frame_manager.current_frame == 0

    def test_a_playing_sprite_keeps_animating_once_drawn(self):
        """A playing sprite whose dirty flag the draw cleared still advances, frame after frame.

        LayeredDirty resets dirty 1 to 0 when it draws a sprite, so gating the update on dirty
        froze any animation not pinned at dirty 2 after its first frame change.
        """
        scene = Scene()
        sprite = self._two_frame_sprite(scene)
        sprite.is_looping = True
        sprite.dirty = 1
        shown_frames = []
        for _ in range(4):
            sprite.dirty = 0  # what drawing it does
            scene.dt_tick(0.1)
            scene.update()
            shown_frames.append(sprite.frame_manager.current_frame)

        assert shown_frames == [1, 0, 1, 0]

    def test_a_paused_clean_sprite_is_left_alone(self, mocker):
        """A clean sprite that is not playing is still skipped: nothing of it changes."""
        scene = Scene()
        sprite = self._two_frame_sprite(scene)
        sprite.pause()
        sprite.dirty = 0
        update = mocker.spy(sprite, 'update')

        scene.dt_tick(0.1)
        scene.update()

        update.assert_not_called()


class TestSceneLighting:
    """Every scene has lighting, empty at first, lit by the engine's step after update()."""

    def test_a_new_scene_has_lighting_without_lights(self):
        """Scene.lighting exists from the start and lights nothing."""
        scene = Scene()

        assert isinstance(scene.lighting, SceneLighting)
        assert scene.lighting.lights is None

    def test_update_leaves_the_lighting_to_the_lighting_step(self, mocker):
        """update() runs the frame's sprite updates only: lighting is a later step of its own."""
        scene = Scene()
        TestSceneAnimatesByTime._two_frame_sprite(scene)
        scene.lighting.lights = DEFAULT_LIGHT_SET
        light_sprites = mocker.spy(scene.lighting, 'light_sprites')

        scene.update()

        light_sprites.assert_not_called()

    def test_the_lighting_step_lights_the_scenes_sprites(self, mocker):
        """light_sprites() hands the scene's sprites to its lighting, which binds them."""
        scene = Scene()
        sprite = TestSceneAnimatesByTime._two_frame_sprite(scene)
        scene.lighting.lights = DEFAULT_LIGHT_SET
        light_sprites = mocker.spy(scene.lighting, 'light_sprites')

        scene.light_sprites()

        light_sprites.assert_called_once_with(sprites=scene.all_sprites)
        assert sprite.lighting is not None
        assert sprite.image is sprite.lit_frame_with_look()


class TestSceneCleanup:
    """Test Scene.cleanup() method."""

    def test_cleanup_runs_without_error(self):
        """Test cleanup() can be called without error."""
        scene = Scene()
        scene.cleanup()  # Base implementation is a no-op


class TestSceneLoadResources:
    """Test Scene.load_resources() method."""

    def test_load_resources_runs_without_error(self):
        """Test load_resources() can be called without error."""
        scene = Scene()
        scene.load_resources()  # Base implementation logs a debug message


class TestSceneSpritesAtPosition:
    """Test Scene.sprites_at_position() method."""

    def test_sprites_at_position_returns_list(self):
        """Test sprites_at_position returns a list."""
        scene = Scene()
        result = scene.sprites_at_position((100, 100))
        assert isinstance(result, list)

    def test_sprites_at_position_empty(self):
        """Test sprites_at_position returns empty list when no sprites."""
        scene = Scene()
        result = scene.sprites_at_position((100, 100))
        assert result == []


class TestSceneFocusManagement:
    """Test Scene focus management helper methods."""

    def test_get_collided_sprites(self):
        """Test _get_collided_sprites delegates to sprites_at_position."""
        scene = Scene()
        result = scene._get_collided_sprites((100, 100))
        assert isinstance(result, list)

    def test_get_focusable_sprites_empty(self):
        """Test _get_focusable_sprites with no focusable sprites."""
        scene = Scene()
        result = scene._get_focusable_sprites([])
        assert result == []

    def test_get_focusable_sprites_filters(self, mocker):
        """Test _get_focusable_sprites filters correctly."""
        scene = Scene()

        focusable = mocker.Mock()
        focusable.focusable = True

        non_focusable = mocker.Mock(spec=[])  # No focusable attribute

        result = scene._get_focusable_sprites([focusable, non_focusable])
        assert len(result) == 1
        assert result[0] == focusable

    def test_get_focused_sprites_empty(self):
        """Test _get_focused_sprites with no focused sprites."""
        scene = Scene()
        result = scene._get_focused_sprites()
        assert result == []

    def test_unfocus_sprites(self):
        """Test _unfocus_sprites deactivates sprites (real ones, in the scene's group)."""
        scene = Scene()
        sprite = RecordingSprite(is_active=True)
        scene.all_sprites.add(sprite)

        scene._unfocus_sprites([sprite])

        assert sprite.is_active is False
        assert sprite.focus_lost_count == 1

    def test_unfocus_sprites_without_on_focus_lost(self):
        """Test _unfocus_sprites with a pygame sprite that lacks on_focus_lost."""
        scene = Scene()
        sprite = SpriteWithoutFocusLoss()
        scene.all_sprites.add(sprite)

        scene._unfocus_sprites([sprite])

        assert sprite.is_active is False

    def test_handle_focus_management_unfocuses_when_no_focusable(self, mocker):
        """Test _handle_focus_management unfocuses when no focusable sprites."""
        scene = Scene()

        # A focused sprite in the scene's real sprite group
        focused_sprite = RecordingSprite(is_active=True)
        scene.all_sprites.add(focused_sprite)

        # Click on non-focusable sprites
        scene._handle_focus_management([])

        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1


class TestSceneHandleQuitKeyPress:
    """Test Scene._handle_quit_key_press() method."""

    def test_handle_quit_key_press_posts_quit_event(self, mocker):
        """Test quit key press posts a QUIT event."""
        scene = Scene()

        pygame.event.clear()  # the real queue: only this test's posts
        scene._handle_quit_key_press()
        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1


class TestSceneKeyUpEvent:
    """Test Scene.on_key_up_event() method."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_q, pygame.K_ESCAPE], ids=['q', 'escape'])
    def test_a_quit_key_quits_on_its_release_when_no_sprite_is_focused(self, key):
        """Q or Escape, pressed and let go of with no sprite focused, quits once, at its release."""
        with _running_plain_game() as (game, _scene):
            _take_quit_events()
            game.key_down(key)
            assert _take_quit_events() == []

            game.key_up(key)

            assert len(_take_quit_events()) == 1

    @pytest.mark.draws_frames
    def test_key_up_q_does_not_quit_without_a_press_in_this_scene(self, mocker):
        """A Q release whose press this scene never received does not quit.

        For example, a Q pressed during a transition or in the previous scene.
        """
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            release = mocker.spy(scene, 'on_key_up_event')

            game.key_up(pygame.K_q)

            assert release.call_count == 1
            assert _take_quit_events() == []

    @pytest.mark.draws_frames
    def test_each_quit_key_press_allows_one_quit_release(self, mocker):
        """A recorded press is consumed by its release: a second release of it quits no more."""
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            release = mocker.spy(scene, 'on_key_up_event')
            game.key_down(pygame.K_ESCAPE)
            game.key_up(pygame.K_ESCAPE)
            assert len(_take_quit_events()) == 1

            game.key_up(pygame.K_ESCAPE)

            assert release.call_count == 2
            assert _take_quit_events() == []

    @pytest.mark.draws_frames
    def test_key_up_does_not_quit_when_sprites_focused(self, mocker):
        """A quit key's release does not quit while a sprite has the focus.

        Q is pressed with nothing focused, so the scene records it; a sprite then takes the
        focus (its owner gives it, as a game opening a text box does) while Q is held.
        """
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            focused_sprite = RecordingSprite()
            scene.all_sprites.add(focused_sprite)
            game.key_down(pygame.K_q)
            focused_sprite.is_active = True
            release = mocker.spy(scene, 'on_key_up_event')

            game.key_up(pygame.K_q)

            assert release.call_count == 1
            assert _take_quit_events() == []


class TestSceneKeyDownEvent:
    """Test Scene.on_key_down_event() method."""

    @pytest.mark.draws_frames
    def test_key_down_q_does_not_quit_on_the_press(self, mocker):
        """Q's press posts no QUIT and sets no flag: Q quits on its release (BUGS.md #203)."""
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            press = mocker.spy(scene, 'on_key_down_event')

            game.key_down(pygame.K_q)

            assert press.call_count == 1
            assert _take_quit_events() == []
            assert not hasattr(scene, 'quit_requested')

    @pytest.mark.draws_frames
    def test_key_down_handled_by_focused_sprite(self):
        """Test key down is handled by focused sprite first."""
        with _running_plain_game() as (game, scene):
            focused_sprite = RecordingSprite(is_active=True)
            scene.all_sprites.add(focused_sprite)

            game.key_down(pygame.K_a)

            assert _types_and_keys(focused_sprite.key_down_events) == [(pygame.KEYDOWN, pygame.K_a)]


class TestSceneEventHandlers:
    """Test various Scene event handler stubs."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('handler_name', 'debug_events'),
        plain_scene_cases([
            'on_controller_button_down_event',
            'on_controller_button_up_event',
            'on_joy_button_down_event',
            'on_joy_button_up_event',
            'on_text_input_event',
            'on_touch_down_event',
            'on_touch_motion_event',
            'on_touch_up_event',
        ]),
    )
    def test_a_plain_scene_takes_a_button_text_or_touch(
        self, mocker, caplog, handler_name, debug_events
    ):
        """A pad's or a stick's button, typed text or a finger a player sends raises nothing."""
        check_a_plain_scene_takes_its_input(
            handler_name=handler_name, debug_events=debug_events, mocker=mocker, caplog=caplog
        )

    def test_on_audio_device_added_event(self, mocker):
        """Test audio device added event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_audio_device_added_event(event)  # Should not raise

    def test_on_audio_device_removed_event(self, mocker):
        """Test audio device removed event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_audio_device_removed_event(event)

    def test_on_menu_item_event(self, mocker):
        """Test menu item event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_menu_item_event(event)

    def test_on_sys_wm_event(self, mocker):
        """Test sys wm event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_sys_wm_event(event)

    def test_on_text_editing_event(self, mocker):
        """Test text editing event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_text_editing_event(event)

    def test_on_user_event(self, mocker):
        """Test user event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_user_event(event)

    def test_on_video_expose_event(self, mocker):
        """Test video expose event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_video_expose_event(event)

    def test_on_video_resize_event(self, mocker):
        """Test video resize event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_video_resize_event(event)

    def test_on_window_close_event(self, mocker):
        """Test window close event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_window_close_event(event)

    def test_on_window_enter_event(self, mocker):
        """Test window enter event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_window_enter_event(event)

    def test_on_window_exposed_event(self, mocker):
        """Test window exposed event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_window_exposed_event(event)

    def test_on_window_focus_gained_event(self, mocker):
        """Test window focus gained event handler."""
        scene = Scene()
        event = mocker.Mock()
        scene.on_window_focus_gained_event(event)


class TestSceneMouseEventHandlers:
    """Test mouse-related event handlers on Scene."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('handler_name', 'debug_events'),
        plain_scene_cases([
            'on_mouse_button_down_event',
            'on_left_mouse_button_up_event',
            'on_middle_mouse_button_up_event',
            'on_right_mouse_button_up_event',
            'on_left_mouse_button_down_event',
            'on_middle_mouse_button_down_event',
            'on_right_mouse_button_down_event',
        ]),
    )
    def test_a_press_or_release_over_nothing(self, mocker, caplog, handler_name, debug_events):
        """A press, or a release whose press the scene never got, over no sprite raises nothing."""
        check_a_plain_scene_takes_its_input(
            handler_name=handler_name, debug_events=debug_events, mocker=mocker, caplog=caplog
        )

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('handler_name', 'button'),
        [
            ('on_mouse_drag_event', 1),
            ('on_left_mouse_drag_event', 1),
            ('on_middle_mouse_drag_event', 2),
            ('on_right_mouse_drag_event', 3),
        ],
    )
    def test_a_drag(self, mocker, handler_name, button):
        """A button pressed and the mouse moved with it held: the scene's drag handler gets it.

        On the widget stage, whose backdrop takes the press, so the drag follows it there: a
        plain Scene with nothing under the press reports the motion and the release itself.
        """
        with running_widgets() as stage:
            drags = _spy_on_each(mocker, scene=stage.scene, handler_names=DRAG_HANDLERS)
            _press_beside_the_pointer(game=stage, button=button)
            assert _counts(drags) == dict.fromkeys(DRAG_HANDLERS, 0)

            stage.move_mouse(POINTER, buttons=held_buttons(button))

            # The whole drag: the generic handler and the button's own, once each
            assert _counts(drags) == _the_generic_and_the_buttons_own(
                handler_names=DRAG_HANDLERS, button=button
            )
            event, trigger = drags[handler_name].call_args.args
            assert (event.type, event.pos) == (pygame.MOUSEMOTION, POINTER)
            assert (trigger.type, trigger.button) == (pygame.MOUSEBUTTONDOWN, button)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('handler_name', 'button'),
        [
            ('on_mouse_drop_event', 1),
            ('on_left_mouse_drop_event', 1),
            ('on_middle_mouse_drop_event', 2),
            ('on_right_mouse_drop_event', 3),
        ],
    )
    def test_a_drop(self, mocker, handler_name, button):
        """A drag let go of: the scene's drop handler gets the release, and only then.

        On the widget stage, as the drag test says.
        """
        with running_widgets() as stage:
            drops = _spy_on_each(mocker, scene=stage.scene, handler_names=DROP_HANDLERS)
            _press_beside_the_pointer(game=stage, button=button)
            stage.move_mouse(POINTER, buttons=held_buttons(button))
            assert _counts(drops) == dict.fromkeys(DROP_HANDLERS, 0)

            stage.mouse_up(POINTER, button=button)

            # The whole drop: the generic handler and the button's own, once each
            assert _counts(drops) == _the_generic_and_the_buttons_own(
                handler_names=DROP_HANDLERS, button=button
            )
            event, trigger = drops[handler_name].call_args.args
            assert (event.type, event.pos, event.button) == (pygame.MOUSEBUTTONUP, POINTER, button)
            assert (trigger.type, trigger.button) == (pygame.MOUSEBUTTONUP, button)


# A scene's drag and drop handlers: the generic one, then the left, middle and right button's
DRAG_HANDLERS = (
    'on_mouse_drag_event',
    'on_left_mouse_drag_event',
    'on_middle_mouse_drag_event',
    'on_right_mouse_drag_event',
)
DROP_HANDLERS = (
    'on_mouse_drop_event',
    'on_left_mouse_drop_event',
    'on_middle_mouse_drop_event',
    'on_right_mouse_drop_event',
)


def _spy_on_each(mocker, *, scene: Scene, handler_names: Sequence[str]) -> dict[str, MockType]:
    """Spy on each of a scene's handlers.

    Returns:
        The spies, by handler name.

    """
    return {handler_name: mocker.spy(scene, handler_name) for handler_name in handler_names}


def _counts(spies: dict[str, MockType]) -> dict[str, int]:
    """Return how many times each spied handler was called.

    Returns:
        The counts, by handler name.

    """
    return {handler_name: spy.call_count for handler_name, spy in spies.items()}


def _the_generic_and_the_buttons_own(
    *, handler_names: Sequence[str], button: int
) -> dict[str, int]:
    """Return the counts a gesture of a button gives: the generic handler's and its own, once.

    Args:
        handler_names: The generic handler, then the left, middle and right button's.
        button: The button (1 left, 2 middle, 3 right).

    Returns:
        The counts, by handler name.

    """
    generic, *by_button = handler_names
    return {generic: 1} | {
        handler_name: int(number == button)
        for number, handler_name in enumerate(by_button, start=1)
    }


def _press_beside_the_pointer(*, game: RunningGame, button: int) -> None:
    """Move the mouse beside the tests' position and press a button there, a frame each."""
    beside = (POINTER[0] - 10, POINTER[1])
    game.run_frame(game.motion_to(beside))
    game.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=beside, button=button))


class TestScenePauseAndResume:
    """Test Scene pause/unpause/game_over methods."""

    def test_pause_requests_a_pause_scene_after_this_frame(self, mocker):
        """pause() sets next_scene instead of switching mid-frame.

        Switching during event processing would freeze the screenshot of the previous render
        while sprites have already moved this frame, so the paused picture and game state
        would disagree by one frame.
        """
        from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene

        scene = Scene()
        scene.scene_manager.switch_to_scene = mocker.Mock()

        scene.pause()

        assert isinstance(scene.next_scene, PauseScene)
        scene.scene_manager.switch_to_scene.assert_not_called()

    def test_bootstrap_scene_reaches_the_scene_its_init_requests(self, mocker):
        """A scene whose __init__ sets next_scene hands over at the end of its first frame.

        Bootstrap scenes (joystick_demo, scripts/cached_fonts.py) request their real scene in
        __init__; activating them must not wipe that request.
        """
        scene_manager = SceneManager()
        first_real_scene = Scene()

        class BootstrapScene(Scene):
            def __init__(self) -> None:
                super().__init__()
                self.next_scene = first_real_scene

        bootstrap_scene = BootstrapScene()

        scene_manager.switch_to_scene(bootstrap_scene)
        scene_manager._switch_to_requested_scene()

        assert scene_manager.active_scene is first_real_scene

    def test_resumed_scene_does_not_switch_back_to_the_old_pause_scene(self, mocker):
        """After pause -> resume, the game scene has no pending switch left over.

        A game that paused by setting next_scene would otherwise pause again one frame after
        resuming, because its next_scene still pointed at the old pause scene.
        """
        scene_manager = SceneManager()
        game_scene = Scene()
        pause_scene = Scene()
        scene_manager.switch_to_scene(game_scene)

        game_scene.next_scene = pause_scene  # the game requests a pause
        scene_manager._switch_to_requested_scene()
        assert scene_manager.active_scene is pause_scene

        scene_manager.switch_to_scene(scene_manager.previous_scene)  # resume
        scene_manager._switch_to_requested_scene()

        assert scene_manager.active_scene is game_scene
        assert game_scene.next_scene is None

    def test_a_scene_naming_itself_next_is_reset_to_none(self):
        """next_scene = self (an older way to say "stay") stays put, and the cycle is broken."""
        scene_manager = SceneManager()
        game_scene = Scene()
        scene_manager.switch_to_scene(game_scene)
        game_scene.next_scene = game_scene

        scene_manager._switch_to_requested_scene()

        assert scene_manager.active_scene is game_scene
        assert game_scene.next_scene is None

    def test_scene_left_through_a_transition_does_not_switch_back_on_return(self, mocker):
        """A next_scene left on a scene that leaves via a transition is cleared.

        Otherwise returning to that scene later would switch straight back to the stale
        next_scene (e.g. an old pause scene) at the end of the first frame.
        """
        scene_manager = SceneManager()
        game_scene = Scene()
        stale_pause_scene = Scene()
        next_floor_scene = Scene()
        scene_manager.switch_to_scene(game_scene)
        game_scene.next_scene = stale_pause_scene  # left over, then the game transitions

        scene_manager._start_transition(next_floor_scene, mocker.Mock())
        assert game_scene.next_scene is None

        scene_manager.switch_to_scene(game_scene)  # the game is returned to later
        scene_manager._switch_to_requested_scene()

        assert scene_manager.active_scene is game_scene

    def test_bootstrap_scene_reached_through_a_transition_still_hands_over(self, mocker):
        """A transition into a scene whose __init__ sets next_scene keeps that request."""
        scene_manager = SceneManager()
        first_real_scene = Scene()

        class BootstrapScene(Scene):
            def __init__(self) -> None:
                super().__init__()
                self.next_scene = first_real_scene

        scene_manager.switch_to_scene(Scene())
        scene_manager._start_transition(BootstrapScene(), mocker.Mock())
        scene_manager._switch_to_requested_scene()

        assert scene_manager.active_scene is first_real_scene

    def test_unpause_switches_to_the_scene_itself(self, mocker):
        """unpause() is the paused scene's own: it makes that scene active."""
        scene = Scene()
        scene.scene_manager.switch_to_scene = mocker.Mock()

        scene.unpause()

        scene.scene_manager.switch_to_scene.assert_called_once_with(scene)

    def test_game_over_creates_game_over_scene(self, mocker):
        """Test game_over() creates and switches to GameOverScene."""
        scene = Scene()
        scene.scene_manager.switch_to_scene = mocker.Mock()

        scene.game_over()

        scene.scene_manager.switch_to_scene.assert_called_once()


class TestSceneOnFpsEvent:
    """Test Scene.on_fps_event() method."""

    def test_on_fps_event_updates_fps(self, mocker):
        """Test FPS event updates the scene's fps attribute."""
        scene = Scene()
        event = mocker.Mock()
        event.fps = 59.5

        scene.on_fps_event(event)

        assert abs(scene.fps - 59.5) < 1e-9

    def test_on_fps_event_logs_once_per_interval_of_the_frame_clock(self, mocker):
        """The FPS log interval is measured on the frame clock, which a replay serves."""
        scene = Scene()
        scene.scene_manager.fps_log_interval_ms = 1000
        log_info = mocker.patch.object(scene.log, 'info')
        event = mocker.Mock()
        event.fps = 60.0

        advance_frame_clock(seconds=1.0)
        scene.on_fps_event(event)  # one interval since the scene started: logs
        scene.on_fps_event(event)  # no frame time since: silent
        advance_frame_clock(seconds=0.5)
        scene.on_fps_event(event)  # half an interval: silent
        advance_frame_clock(seconds=0.5)
        scene.on_fps_event(event)  # a full interval since the last log: logs

        assert log_info.call_count == 2


class TestSceneManagerHelpers:
    """Test SceneManager helper methods."""

    def test_a_scene_that_terminates_in_its_logic_finishes_the_frame(self, mocker):
        """terminate() from dt_tick leaves no active scene; the frame still runs to its end."""
        manager = SceneManager()

        class TerminatingScene(Scene):
            def dt_tick(self, dt: float) -> None:
                super().dt_tick(dt)
                self.scene_manager.terminate()

        manager.switch_to_scene(TerminatingScene())
        for frame_step in ('update_screen', '_render_scene', '_present_frame'):
            mocker.patch.object(manager, frame_step)

        manager._run_scene_frame()

        assert manager.active_scene is None

    def test_without_an_active_scene_the_scene_reads_answer_none(self):
        """No active scene (the run ended): no scene start, no presented scene, the raw dt."""
        manager = SceneManager()
        manager.switch_to_scene(None)
        manager.dt = 0.25

        assert manager.active_scene_start is None
        assert manager._presented_scene() is None
        assert manager._active_camera() is None
        assert manager._scene_frame_seconds() == manager.dt
        manager._begin_scene_logic_frame()  # nothing to begin

        assert manager.active_scene is None

    def test_a_scene_switched_to_without_an_engine_gets_none(self):
        """A bare SceneManager (no GameEngine) sets a scene up without handing it an engine."""
        manager = SceneManager()
        manager.game_engine = None
        scene = Scene()

        manager.switch_to_scene(scene)

        assert manager.active_scene is scene
        assert getattr(scene, 'game_engine', None) is None

    def test_a_scene_interface_stand_in_is_refused_and_the_active_scene_kept(self, mocker):
        """A SceneInterface that is not a Scene is refused before anything is torn down or set up.

        The scene manager reads the attributes Scene declares (its key-press records, camera,
        scene start), so a stand-in without them never becomes the active scene.
        """
        manager = SceneManager()
        active_scene = Scene()
        manager.switch_to_scene(active_scene)
        cleanup = mocker.spy(active_scene, 'cleanup')

        with pytest.raises(TypeError, match='must be a Scene or None, not SceneInterface'):
            manager.switch_to_scene(SceneInterface())

        assert manager.active_scene is active_scene
        cleanup.assert_not_called()

    def test_a_transition_frame_without_an_engine_has_no_events_to_process(self, mocker):
        """With no GameEngine (a bare SceneManager), a transition frame still plays."""
        manager = SceneManager()
        manager.game_engine = None
        transition = mocker.Mock()
        transition.update.return_value = False
        manager._active_transition = transition
        for frame_step in ('_update_frame_services', '_present_frame'):
            mocker.patch.object(manager, frame_step)

        manager._run_frame_contents()

        transition.render.assert_called_once_with(manager.screen)
        assert manager._active_transition is transition

    def test_debug_overlay_mouse_position_comes_from_the_frame_input(self, mocker):
        """The debug overlay shows the frame's polled mouse position, None without focus."""
        manager = SceneManager()

        _install_frame_input(mouse_position=(12, 34), mouse_focused=True)
        focused_info = manager._debug_frame_info(
            shake_offset=(0.0, 0.0), inspected_scene_label=None
        )
        _install_frame_input(mouse_position=(12, 34), mouse_focused=False)
        unfocused_info = manager._debug_frame_info(
            shake_offset=(0.0, 0.0), inspected_scene_label=None
        )

        assert focused_info.mouse_position == (12, 34)
        assert unfocused_info.mouse_position is None

    def test_scene_manager_stop(self, mocker):
        """Test SceneManager.stop() calls terminate."""
        manager = SceneManager()
        manager.switch_to_scene = mocker.Mock()
        manager.stop()
        manager.switch_to_scene.assert_called_once_with(None)

    def test_scene_manager_quit(self, mocker):
        """Test SceneManager.quit() posts QUIT event."""
        manager = SceneManager()
        pygame.event.clear()  # the real queue: only this test's posts
        manager.quit()
        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1

    def test_scene_manager_on_quit_event(self, mocker):
        """Test SceneManager.on_quit_event sets quit_requested."""
        manager = SceneManager()
        event = mocker.Mock()

        manager.on_quit_event(event)

        assert manager.quit_requested is True

    def test_scene_manager_all_sprites_with_active_scene(self, mocker):
        """Test SceneManager.all_sprites returns active scene's sprites."""
        manager = SceneManager()
        scene = Scene()
        manager.active_scene = scene

        assert manager.all_sprites == scene.all_sprites

    def test_scene_manager_all_sprites_without_active_scene(self):
        """Test SceneManager.all_sprites returns None without active scene."""
        manager = SceneManager()
        manager.active_scene = None

        assert manager.all_sprites is None


class TestLogJitterStats:
    """Test SceneManager._log_jitter_stats() method."""

    def test_log_jitter_stats_initializes_buffer_on_first_call(self, mocker):
        """Test that _log_jitter_stats initializes jitter buffer on first call."""
        manager = SceneManager()
        manager.fps_log_interval_ms = 1000

        mock_timer = mocker.Mock()
        mock_timer.ns_now.return_value = 1_000_000_000

        # First call should create _jitter_samples
        manager._log_jitter_stats(mock_timer, wake_ns=1_000_100, deadline_ns=1_000_000)

        assert hasattr(manager, '_jitter_samples')
        assert len(manager._jitter_samples) == 1
        assert manager._jitter_samples[0] == 100  # jitter_ns = wake - deadline

    def test_log_jitter_stats_accumulates_samples(self, mocker):
        """Test that _log_jitter_stats accumulates jitter samples."""
        manager = SceneManager()
        manager.fps_log_interval_ms = 1000

        mock_timer = mocker.Mock()
        # Return increasing timestamps, but not enough to trigger interval log
        mock_timer.ns_now.return_value = 100_000_000

        for i in range(5):
            manager._log_jitter_stats(mock_timer, wake_ns=1000 + i * 50, deadline_ns=1000)

        assert len(manager._jitter_samples) == 5

    def test_log_jitter_stats_trims_buffer_when_exceeds_max(self, mocker):
        """Test that _log_jitter_stats trims buffer when it exceeds max size."""
        manager = SceneManager()
        manager.fps_log_interval_ms = 100_000  # Large interval to avoid triggering log

        mock_timer = mocker.Mock()
        mock_timer.ns_now.return_value = 100_000_000

        # Pre-fill the buffer beyond max
        manager._jitter_samples = list(range(JITTER_SAMPLE_BUFFER_MAX_SIZE + 100))
        manager._jitter_last_log_ns = 0
        manager._jitter_interval_start_ns = 0
        manager._jitter_late_frames = 0

        manager._log_jitter_stats(mock_timer, wake_ns=2000, deadline_ns=1000)

        # Buffer should be trimmed to max size
        assert len(manager._jitter_samples) <= JITTER_SAMPLE_BUFFER_MAX_SIZE

    def test_log_jitter_stats_counts_late_frames(self, mocker):
        """Test that _log_jitter_stats counts late frames when jitter > 0."""
        manager = SceneManager()
        manager.fps_log_interval_ms = 100_000  # Large to avoid triggering log

        mock_timer = mocker.Mock()
        mock_timer.ns_now.return_value = 100_000_000

        # Call with positive jitter
        manager._log_jitter_stats(mock_timer, wake_ns=2000, deadline_ns=1000)
        manager._log_jitter_stats(mock_timer, wake_ns=3000, deadline_ns=1000)

        assert manager._jitter_late_frames == 2

    def test_log_jitter_stats_zero_jitter_not_late(self, mocker):
        """Test that _log_jitter_stats does not count zero jitter as late."""
        manager = SceneManager()
        manager.fps_log_interval_ms = 100_000

        mock_timer = mocker.Mock()
        mock_timer.ns_now.return_value = 100_000_000

        # Call with zero jitter (wake == deadline)
        manager._log_jitter_stats(mock_timer, wake_ns=1000, deadline_ns=1000)

        assert manager._jitter_late_frames == 0

    def test_log_jitter_stats_triggers_interval_log(self, mocker):
        """Test that _log_jitter_stats triggers interval log when time exceeds interval."""
        manager = SceneManager()
        manager.fps_log_interval_ms = 1  # 1ms interval (very short)

        mock_timer = mocker.Mock()
        # First call initializes
        mock_timer.ns_now.return_value = 0
        manager._log_jitter_stats(mock_timer, wake_ns=100, deadline_ns=0)

        # Second call exceeds interval (2ms later = 2_000_000 ns)
        mock_timer.ns_now.return_value = 2_000_000
        mock_log = mocker.patch.object(manager, 'log')
        manager._log_jitter_stats(mock_timer, wake_ns=2_000_100, deadline_ns=2_000_000)

        mock_log.info.assert_called()


class TestLogJitterInterval:
    """Test SceneManager._log_jitter_interval() method."""

    def test_log_jitter_interval_with_data(self, mocker):
        """Test _log_jitter_interval logs percentile statistics."""
        manager = SceneManager()
        manager._jitter_interval_start_ns = 0
        manager._jitter_late_frames = 5

        mock_log = mocker.patch.object(manager, 'log')

        buffer = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]
        manager._log_jitter_interval(buffer, now_ns=1_000_000_000)

        mock_log.info.assert_called_once()
        call_args = mock_log.info.call_args[0][0]
        assert 'p50=' in call_args
        assert 'p95=' in call_args
        assert 'p99=' in call_args
        assert 'max=' in call_args
        assert 'avg_fps=' in call_args
        assert 'late=' in call_args

    def test_log_jitter_interval_resets_counters(self, mocker):
        """Test _log_jitter_interval resets counters after logging."""
        manager = SceneManager()
        manager._jitter_interval_start_ns = 0
        manager._jitter_late_frames = 10
        mocker.patch.object(manager, 'log')

        now_ns = 5_000_000_000
        manager._log_jitter_interval([100, 200], now_ns=now_ns)

        assert manager._jitter_last_log_ns == now_ns
        assert manager._jitter_interval_start_ns == now_ns
        assert manager._jitter_late_frames == 0

    def test_log_jitter_interval_empty_buffer(self, mocker):
        """Test _log_jitter_interval with empty buffer does not log."""
        manager = SceneManager()
        manager._jitter_interval_start_ns = 0
        manager._jitter_late_frames = 0

        mock_log = mocker.patch.object(manager, 'log')
        manager._log_jitter_interval([], now_ns=1_000_000_000)

        # info should not be called since count is 0
        mock_log.info.assert_not_called()


class TestHandleFramePacing:
    """Test SceneManager._handle_frame_pacing() method."""

    def test_handle_frame_pacing_with_timer(self, mocker):
        """Test frame pacing delegates to timer when available."""
        manager = SceneManager()
        manager.engine_options = {'log_timer_jitter': False}

        mock_timer = mocker.Mock()
        mock_timer.compute_deadline.return_value = 2_000_000
        mock_timer.sleep_until_next.return_value = 2_000_100

        manager._handle_frame_pacing(
            timer=mock_timer,
            period_ns=16_666_667,
            prev_deadline_ns=1_000_000,
            paced_seconds=None,
        )

        mock_timer.compute_deadline.assert_called_once()
        mock_timer.sleep_until_next.assert_called_once()
        assert manager._timer_prev_deadline_ns == 2_000_000

    def test_handle_frame_pacing_with_timer_and_jitter_logging(self, mocker):
        """Test frame pacing calls jitter logging when enabled."""
        manager = SceneManager()
        manager.engine_options = {'log_timer_jitter': True}
        manager.fps_log_interval_ms = 100_000

        mock_timer = mocker.Mock()
        mock_timer.compute_deadline.return_value = 2_000_000
        mock_timer.sleep_until_next.return_value = 2_000_100
        mock_timer.ns_now.return_value = 100_000

        mock_log_jitter = mocker.patch.object(manager, '_log_jitter_stats')

        manager._handle_frame_pacing(
            timer=mock_timer,
            period_ns=16_666_667,
            prev_deadline_ns=1_000_000,
            paced_seconds=None,
        )

        mock_log_jitter.assert_called_once_with(mock_timer, 2_000_100, 2_000_000)

    def test_a_manager_without_an_engine_paces_through_the_clock_door(self, mocker):
        """The fallback timer waits with glitchygames.clock's delay, not a clock of its own.

        A 50 ms period from tick 1000 ms waits 50 ms through ``clock.raw_delay``.
        """
        manager = SceneManager()
        mocker.patch('glitchygames.clock.raw_ticks_milliseconds', return_value=1000)
        delay = mocker.patch('glitchygames.clock.raw_delay')

        manager._handle_frame_pacing(
            timer=manager.fallback_pacing_timer,
            period_ns=50_000_000,
            prev_deadline_ns=None,
            paced_seconds=None,
        )

        delay.assert_called_once_with(50)

    def test_handle_frame_pacing_uncapped_with_a_timer_waits_for_nothing(self, mocker):
        """A 0 ns period (target 0 FPS) has no deadline: the timer is neither asked nor slept."""
        manager = SceneManager()
        manager.target_fps = 0
        mock_timer = mocker.Mock()

        manager._handle_frame_pacing(
            timer=mock_timer, period_ns=0, prev_deadline_ns=None, paced_seconds=None
        )

        mock_timer.compute_deadline.assert_not_called()
        mock_timer.sleep_until_next.assert_not_called()

    def test_handle_frame_pacing_never_waits_for_an_unpaced_frame(self, mocker):
        """paced_seconds 0.0 (a headless replay): no timer deadline and no sleep."""
        manager = SceneManager()
        manager.target_fps = 60
        mock_timer = mocker.Mock()

        manager._handle_frame_pacing(
            timer=mock_timer,
            period_ns=0,
            prev_deadline_ns=1_000_000,
            paced_seconds=0.0,
        )
        manager._handle_frame_pacing(
            timer=None, period_ns=0, prev_deadline_ns=None, paced_seconds=0.0
        )

        mock_timer.compute_deadline.assert_not_called()
        mock_timer.sleep_until_next.assert_not_called()

    def test_handle_frame_pacing_waits_for_nothing_for_a_sub_nanosecond_period(self, mocker):
        """A positive period that rounds to 0 ns with a timer: no deadline and no sleep."""
        manager = SceneManager()
        manager.target_fps = 60
        mock_timer = mocker.Mock()

        manager._handle_frame_pacing(
            timer=mock_timer, period_ns=0, prev_deadline_ns=None, paced_seconds=1e-10
        )

        mock_timer.compute_deadline.assert_not_called()
        mock_timer.sleep_until_next.assert_not_called()


@pytest.mark.measured_frame_time(
    reason='checks the frame time _finish_frame measures, on a patched counter'
)
class TestFinishFrameMeasurement:
    """SceneManager._finish_frame() measures frames with perf_counter, never the timer's clock."""

    def _patch_frame_bookkeeping(self, mocker):
        # The current context's manager: the one each caller holds
        SceneManager().engine_options = {'log_timer_jitter': False, 'fps_log_interval_ms': 1000}
        mocker.patch('glitchygames.scenes.scene.post_event')
        # The current context's manager records each frame: its one method the frame calls
        return mocker.patch.object(AdaptiveClamping, 'track_fps_from_event', autospec=True)

    def test_finish_frame_measures_dt_with_perf_counter_not_timer_clock(self, mocker):
        """Paced dt comes from perf_counter, so a whole-millisecond timer cannot quantize it."""
        manager = SceneManager()
        self._patch_frame_bookkeeping(mocker)
        frame_seconds = 1.0 / 60.0
        mocker.patch('glitchygames.clock.raw_counter_seconds', return_value=10.0 + frame_seconds)

        mock_timer = mocker.Mock()
        mock_timer.compute_deadline.return_value = 2_000_000
        # The timer reports a whole 17 ms wake, which would give dt = 1/0.017 = 58.8 FPS.
        mock_timer.sleep_until_next.return_value = 17_000_000

        closing_reading = manager._finish_frame(
            frame_start_seconds=10.0,
            timer=mock_timer,
            period_ns=16_666_667,
            paced_seconds=None,
            processing_seconds=0.001,
        )

        assert abs(1.0 / manager.dt - 60.0) < 0.01
        assert closing_reading == 10.0 + frame_seconds

    def test_whole_millisecond_timer_steps_record_steady_fps(self, mocker):
        """A 17/17/16 ms timer cadence over true 16.67 ms frames records ~60 FPS each frame."""
        manager = SceneManager()
        track_fps_from_event = self._patch_frame_bookkeeping(mocker)
        frame_seconds = 1.0 / 60.0
        whole_millisecond_wakes = [17_000_000, 34_000_000, 50_000_000]
        mock_perf_counter = mocker.patch('glitchygames.clock.raw_counter_seconds')
        mock_timer = mocker.Mock()
        mock_timer.compute_deadline.return_value = 0

        frame_start_seconds = 0.0
        for frame_index, wake_ns in enumerate(whole_millisecond_wakes):
            mock_timer.sleep_until_next.return_value = wake_ns
            mock_perf_counter.return_value = (frame_index + 1) * frame_seconds
            frame_start_seconds = manager._finish_frame(
                frame_start_seconds=frame_start_seconds,
                timer=mock_timer,
                period_ns=16_666_667,
                paced_seconds=None,
                processing_seconds=0.001,
            )

        recorded_values = [call.args[1] for call in track_fps_from_event.call_args_list]
        assert len(recorded_values) == 3
        for recorded_fps in recorded_values:
            assert abs(recorded_fps - 60.0) < 0.01

    def test_paced_frame_of_fractional_target_records_exact_fps(self, mocker):
        """A paced frame lasting exactly 1/60.5 s records 60.5 FPS."""
        manager = SceneManager()
        self._patch_frame_bookkeeping(mocker)
        mocker.patch('glitchygames.clock.raw_counter_seconds', return_value=5.0 + 1.0 / 60.5)
        mock_timer = mocker.Mock()
        mock_timer.compute_deadline.return_value = 0
        mock_timer.sleep_until_next.return_value = 17_000_000

        manager._finish_frame(
            frame_start_seconds=5.0,
            timer=mock_timer,
            period_ns=16_528_926,
            paced_seconds=None,
            processing_seconds=0.001,
        )

        assert abs(1.0 / manager.dt - 60.5) < 1e-6

    def test_handle_frame_pacing_does_not_write_dt(self, mocker):
        """Pacing only paces: the frame time is set once, by _finish_frame."""
        manager = SceneManager()
        manager.engine_options = {'log_timer_jitter': False}
        manager.dt = 0.25
        mock_timer = mocker.Mock()
        mock_timer.compute_deadline.return_value = 2_000_000
        mock_timer.sleep_until_next.return_value = 2_000_100

        manager._handle_frame_pacing(
            timer=mock_timer, period_ns=16_666_667, prev_deadline_ns=None, paced_seconds=None
        )

        assert manager.dt == 0.25


class TestPostFpsEvent:
    """Test SceneManager._post_fps_event() method."""

    def test_post_fps_event_uses_dt_when_available(self):
        """Test _post_fps_event computes FPS from dt when dt > 0."""
        manager = SceneManager()
        manager.dt = 0.016  # ~62.5 FPS

        pygame.event.clear()  # the real queue: only this test's posts

        manager._post_fps_event()

        posted = pygame.event.get(eventtype=FPSEVENT)
        assert len(posted) == 1
        assert posted[0].fps == pytest.approx(1.0 / 0.016)

    def test_post_fps_event_never_falls_back_to_the_clock(self, mocker):
        """A zero frame time posts 0 FPS, never a real-time clock's (a replay cannot serve one)."""
        manager = SceneManager()
        manager.dt = 0  # dt is zero: no frame time to measure FPS from

        pygame.event.clear()  # the real queue: only this test's posts

        manager._post_fps_event()

        posted = pygame.event.get(eventtype=FPSEVENT)
        assert len(posted) == 1
        assert posted[0].fps == 0.0


class TestTrackPerformance:
    """Test SceneManager._track_performance() method."""

    def _patch_performance_manager(self, mocker):
        # The current context's manager: _track_performance calls only this method of it
        return mocker.patch.object(AdaptiveClamping, 'track_fps_from_event', autospec=True)

    def test_track_performance_records_fps_from_measured_frame_time(self, mocker):
        """FPS is 1/dt exactly, not a quantized 10000/N value from pygame's clock."""
        manager = SceneManager()
        manager.dt = 1.0 / 437.3
        track_fps_from_event = self._patch_performance_manager(mocker)

        manager._track_performance(processing_time=0.008)

        recorded_fps = track_fps_from_event.call_args.args[1]
        assert abs(recorded_fps - 437.3) < 1e-6
        assert track_fps_from_event.call_args.args[0] is AdaptiveClamping()

    def test_track_performance_consecutive_frames_record_different_values(self, mocker):
        """Two frames with different dt are not repeated samples of one value."""
        manager = SceneManager()
        track_fps_from_event = self._patch_performance_manager(mocker)

        manager.dt = 1.0 / 400.0
        manager._track_performance(processing_time=0.001)
        manager.dt = 1.0 / 412.5
        manager._track_performance(processing_time=0.001)

        recorded_values = [call.args[1] for call in track_fps_from_event.call_args_list]
        assert len(recorded_values) == 2
        assert recorded_values[0] != recorded_values[1]
        assert abs(recorded_values[0] - 400.0) < 1e-6
        assert abs(recorded_values[1] - 412.5) < 1e-6

    def test_track_performance_zero_dt_records_zero(self, mocker):
        """A zero dt records 0.0 rather than dividing by zero."""
        manager = SceneManager()
        manager.dt = 0.0
        track_fps_from_event = self._patch_performance_manager(mocker)

        manager._track_performance(processing_time=0.008)

        recorded_fps = track_fps_from_event.call_args.args[1]
        assert recorded_fps == 0.0

    def test_track_performance_reads_no_context_slot(self, mocker):
        """The frame's tracking uses the manager the scene manager keeps: no slot read a frame."""
        manager = SceneManager()
        manager.dt = 0.016
        track_fps_from_event = self._patch_performance_manager(mocker)
        context_lookup = mocker.spy(adaptive_clamping_module, 'current_context')

        manager._track_performance(processing_time=0.008)

        context_lookup.assert_not_called()
        assert track_fps_from_event.call_args.args[0] is AdaptiveClamping()

    def test_each_contexts_scene_manager_keeps_that_contexts_performance_manager(self):
        """Both are per context, so the kept manager is the one AdaptiveClamping() answers there."""
        default_manager = SceneManager()
        with EngineContext(name='other').active():
            other_manager = SceneManager()
            assert other_manager.performance_manager is AdaptiveClamping()
        assert default_manager.performance_manager is AdaptiveClamping()
        assert other_manager.performance_manager is not default_manager.performance_manager


class TestSceneManagerOnFpsEvent:
    """Test SceneManager.on_fps_event() method."""

    def test_on_fps_event_delegates_to_active_scene(self, mocker):
        """Test on_fps_event delegates to active scene."""
        manager = SceneManager()
        scene = Scene()
        manager.active_scene = scene
        mock_on_fps = mocker.patch.object(scene, 'on_fps_event')

        event = mocker.Mock()
        event.fps = 60.0

        manager.on_fps_event(event)

        mock_on_fps.assert_called_once_with(event)

    def test_on_fps_event_no_active_scene(self, mocker):
        """Test on_fps_event does nothing when no active scene."""
        manager = SceneManager()
        manager.active_scene = None

        event = mocker.Mock()
        event.fps = 60.0

        # Should not raise
        manager.on_fps_event(event)


class TestSceneManagerMouseButtonsWithNoScene:
    """With no active scene, a release goes to the game engine and a press is thrown away.

    A press that reached the manager with no active scene would raise: its press handler requires
    one, as no frame can deliver a press without it.
    """

    @pytest.mark.draws_frames
    def test_a_press_during_a_transition_to_no_scene_is_thrown_away(self, mocker):
        """A press posted while no scene is active reaches neither a scene nor the game engine.

        The scene ends the run with ``transition_to(None, ...)``, which makes the active scene None
        for the transition's frames; they throw away presses
        (``TRANSITION_DISCARDED_EVENT_TYPES``), so no frame hands one to the manager, whose press
        handler requires an active scene. The game engine's ``missing_event`` is what it would
        answer with, and the scene that ended the run gets nothing either.
        """
        with _running_plain_game() as (game, scene):
            scene.transition_to(None, FadeTransition(duration=5.0))
            game.run_frame()
            assert game.manager.active_scene is None
            engine = required(game.manager.game_engine, what="the running game's engine")
            missing_event = mocker.spy(engine, 'missing_event')
            scene_presses = _spy_on_each(
                mocker,
                scene=scene,
                handler_names=('on_mouse_button_down_event', 'on_left_mouse_button_down_event'),
            )

            game.run_frame(
                _press(1),
                expected_discards=ExpectedDiscards(
                    events=(_press(1),),
                    reason='a press during a transition to no scene is thrown away',
                ),
            )

            assert missing_event.call_count == 0
            assert _counts(scene_presses) == {
                'on_mouse_button_down_event': 0,
                'on_left_mouse_button_down_event': 0,
            }

    def test_a_press_with_no_active_scene_outside_a_transition_raises(self):
        """The manager's press handler needs an active scene: a press with none is a bug.

        No frame reaches it so: a press during a transition to no scene is thrown away, and a
        frame with no scene stops before its events. So the scene is taken away outside a
        transition and the engine is asked to deliver the posted press itself
        (``GameEngine.process_events``), as a frame does.
        """
        with _running_plain_game() as (game, _scene):
            engine = required(game.manager.game_engine, what="the running game's engine")
            game.manager.active_scene = None
            post_input_event(_press(1))

            with pytest.raises(MissingValueError, match=f'^{re.escape(ACTIVE_SCENE)} is missing$'):
                engine.process_events()

    @pytest.mark.draws_frames
    def test_a_release_during_a_transition_to_no_scene_goes_to_the_game_engine(self, mocker):
        """A button held into a transition to no scene: its release goes to the game engine.

        The scene ends the run with ``transition_to(None, ...)``, which makes the active scene None
        for the transition's frames; they deliver the releases of what was held before
        (``SceneManager._process_transition_events``). The game engine answers both halves of the
        release (the left button's handler, then the generic one) with its ``missing_event``.
        """
        with _running_plain_game() as (game, scene):
            game.run_frame(_press(1))
            scene.transition_to(None, FadeTransition(duration=5.0))
            game.run_frame()
            assert game.manager.active_scene is None
            engine = required(game.manager.game_engine, what="the running game's engine")
            missing_event = engine.missing_event
            handed_to_the_engine: list[tuple[str | None, int, int]] = []

            def noting_the_handler(event: pygame.event.Event) -> None:
                handed_to_the_engine.append((engine.last_event_miss, event.type, event.button))
                missing_event(event)

            mocker.patch.object(engine, 'missing_event', side_effect=noting_the_handler)

            game.run_frame(_release(1))

            assert handed_to_the_engine == [
                ('on_left_mouse_button_up_event', pygame.MOUSEBUTTONUP, 1),
                ('on_mouse_button_up_event', pygame.MOUSEBUTTONUP, 1),
            ]


class TestSceneManagerOnGameEvent:
    """Test SceneManager.on_game_event() method."""

    def test_on_game_event_calls_registered_callback(self, mocker):
        """Test on_game_event calls the registered callback."""
        manager = SceneManager()
        mock_engine = mocker.Mock()
        callback = mocker.Mock()
        mock_engine.registered_events = {'my_event': callback}
        manager._game_engine = mock_engine

        event = mocker.Mock()
        event.subtype = 'my_event'

        manager.on_game_event(event)

        callback.assert_called_once_with(event)

    def test_on_game_event_unregistered_logs_error(self, mocker):
        """Test on_game_event logs error for unregistered event."""
        manager = SceneManager()
        mock_engine = mocker.Mock()
        mock_engine.registered_events = {}
        manager._game_engine = mock_engine

        event = mocker.Mock()
        event.subtype = 'unknown_event'

        mock_log = mocker.patch.object(manager, 'log')

        manager.on_game_event(event)

        mock_log.error.assert_called_once()


class TestSceneManagerHandleEvent:
    """Test SceneManager.handle_event() method."""

    def test_handle_event_quit(self, mocker):
        """Test handle_event sets quit_requested for QUIT events."""
        manager = SceneManager()
        mock_log = mocker.patch.object(manager, 'log')

        event = mocker.Mock()
        event.type = pygame.QUIT

        manager.handle_event(event)

        assert manager.quit_requested is True

    def test_handle_event_with_focused_sprite_keydown(self, mocker):
        """Test handle_event returns early when focused sprite gets KEYDOWN."""
        manager = SceneManager()
        scene = Scene()
        manager.active_scene = scene

        scene.all_sprites.add(RecordingSprite(is_active=True))

        event = mocker.Mock()
        event.type = pygame.KEYDOWN

        # Should return early without setting quit_requested
        manager.handle_event(event)
        assert manager.quit_requested is False

    def test_handle_event_no_active_scene(self, mocker):
        """Test handle_event does not crash when no active scene."""
        manager = SceneManager()
        manager.active_scene = None

        event = mocker.Mock()
        event.type = pygame.KEYDOWN

        # Should not raise
        manager.handle_event(event)


class TestSceneManagerGetattr:
    """Test SceneManager.__getattr__() proxy method."""

    @pytest.mark.draws_frames
    def test_the_manager_hands_a_key_down_to_the_active_scene(self, mocker):
        """A key-down the engine hands the scene manager reaches the active scene's handler.

        The manager defines on_key_down_event itself (it hands the key on "as the proxy would",
        after the debug overlay's keys), so a key-down does not go through ``__getattr__``.
        """
        with _running_plain_game() as (game, scene):
            press = mocker.spy(scene, 'on_key_down_event')

            game.key_down(pygame.K_a)

            assert press.call_count == 1
            assert press.call_args.args[0].key == pygame.K_a

    @pytest.mark.draws_frames
    def test_getattr_proxies_event_to_active_scene(self, mocker):
        """A key-up, which the manager has no handler of its own for, reaches the active scene.

        Through ``__getattr__``, as every event the manager does not define a handler for.
        """
        with _running_plain_game() as (game, scene):
            release = mocker.spy(scene, 'on_key_up_event')

            game.key_up(pygame.K_a)

            assert release.call_count == 1
            assert release.call_args.args[0].key == pygame.K_a

    def test_getattr_raises_for_non_event_attrs(self, mocker):
        """Test __getattr__ raises AttributeError for non-event attributes."""
        manager = SceneManager()

        with pytest.raises(AttributeError, match='object has no attribute'):
            _ = manager.nonexistent_attribute

    def test_getattr_falls_back_to_game_engine(self, mocker):
        """Test __getattr__ falls back to game engine when scene doesn't have method."""
        manager = SceneManager()
        manager.active_scene = None

        mock_engine = mocker.Mock()
        mock_engine.on_custom_event = mocker.Mock()
        manager._game_engine = mock_engine

        # When active_scene is None, getattr on it raises AttributeError,
        # so it falls through to game_engine
        method = manager.on_custom_event
        assert callable(method)


class TestSceneManagerShouldPostFpsEvent:
    """Test SceneManager._should_post_fps_event() method."""

    def test_should_post_fps_event_true(self, mocker):
        """Test returns True when time exceeds half the log interval."""
        manager = SceneManager()
        manager.engine_options = {'fps_log_interval_ms': 1000}

        # 600ms has passed, half of 1000ms = 500ms
        result = manager._should_post_fps_event(current_time=1.0, previous_fps_time=0.4)
        assert result is True

    def test_should_post_fps_event_false(self, mocker):
        """Test returns False when time does not exceed half the log interval."""
        manager = SceneManager()
        manager.engine_options = {'fps_log_interval_ms': 1000}

        # Only 100ms has passed, half of 1000ms = 500ms
        result = manager._should_post_fps_event(current_time=1.0, previous_fps_time=0.9)
        assert result is False


class TestSceneManagerPlay:
    """Test SceneManager.play() method."""

    def test_play_delegates_to_start(self, mocker):
        """Test play() calls start()."""
        manager = SceneManager()
        mock_start = mocker.patch.object(manager, 'start')

        manager.play()

        mock_start.assert_called_once()


class TestSceneManagerQuitGame:
    """Test SceneManager.quit_game() method."""

    def test_quit_game_posts_quit_event(self, mocker):
        """Test quit_game() posts a QUIT event to the pygame event queue."""
        manager = SceneManager()
        pygame.event.clear()  # the real queue: only this test's posts

        manager.quit_game()

        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1


class TestSceneManagerGetattrDeeper:
    """Test SceneManager.__getattr__ proxy method."""

    def test_getattr_proxies_event_method_to_active_scene(self):
        """Test __getattr__ proxies on_*_event calls to active scene."""

        class CustomEventScene(Scene):
            def on_custom_test_event(self, event: object) -> None:
                """A handler only this scene has."""

        manager = SceneManager()
        scene = CustomEventScene()
        manager.active_scene = scene

        handler = manager.on_custom_test_event
        assert handler == scene.on_custom_test_event

    def test_getattr_raises_for_non_event_attributes(self, mocker):
        """Test __getattr__ raises AttributeError for non-event attributes."""
        manager = SceneManager()
        with pytest.raises(AttributeError):
            _ = manager.some_random_attribute

    def test_getattr_falls_back_to_game_engine(self, mocker):
        """Test __getattr__ falls back to game_engine when scene has no handler."""
        manager = SceneManager()
        # Create a scene mock that raises AttributeError for on_some_obscure_event
        scene = mocker.Mock()
        del scene.on_some_obscure_event  # Force AttributeError on this attribute
        manager.active_scene = scene

        # Set _game_engine directly to avoid the setter's OPTIONS subscription
        mock_engine = mocker.Mock()
        mock_handler = mocker.Mock()
        mock_engine.on_some_obscure_event = mock_handler
        manager._game_engine = mock_engine

        handler = manager.on_some_obscure_event
        assert handler is mock_handler


class TestSceneManagerHandleEventDeeper:
    """Test SceneManager.handle_event method."""

    def test_handle_event_quit_sets_flag(self, mocker):
        """Test handle_event with QUIT event sets quit_requested."""
        manager = SceneManager()
        manager.active_scene = mocker.Mock()
        manager.active_scene.all_sprites = []

        event = mocker.Mock()
        event.type = pygame.QUIT

        manager.handle_event(event)
        assert manager.quit_requested is True

    def test_handle_event_keydown_with_focused_sprites(self, mocker):
        """Test handle_event KEYDOWN routes through to scene when sprites are focused."""
        manager = SceneManager()
        scene = Scene()
        scene.all_sprites.add(RecordingSprite(is_active=True))
        manager.active_scene = scene

        event = mocker.Mock()
        event.type = pygame.KEYDOWN
        event.key = pygame.K_a

        # This should not quit since there are focused sprites
        manager.handle_event(event)
        # quit_requested should remain False (not a quit event)
        assert manager.quit_requested is not True


class TestSceneManagerShouldPostFpsEventDeeper:
    """Test SceneManager._should_post_fps_event method."""

    def test_should_post_fps_event_true(self, mocker):
        """Test returns True when enough time has elapsed."""
        manager = SceneManager()
        manager.engine_options = {'fps_log_interval_ms': 1000}

        # 1 second elapsed, interval is 500ms (half of 1000)
        result = manager._should_post_fps_event(current_time=2.0, previous_fps_time=1.0)
        assert result is True

    def test_should_post_fps_event_false(self, mocker):
        """Test returns False when not enough time has elapsed."""
        manager = SceneManager()
        manager.engine_options = {'fps_log_interval_ms': 1000}

        # 0.1 second elapsed, interval is 500ms
        result = manager._should_post_fps_event(current_time=1.1, previous_fps_time=1.0)
        assert result is False


class TestSceneManagerPostFpsEvent:
    """Test SceneManager._post_fps_event method."""

    def test_post_fps_event_with_dt(self):
        """Test _post_fps_event posts event based on dt."""
        manager = SceneManager()
        manager.dt = 0.016  # ~60 FPS

        pygame.event.clear()  # the real queue: only this test's posts
        manager._post_fps_event()
        posted = pygame.event.get(eventtype=FPSEVENT)
        assert len(posted) == 1
        assert posted[0].fps == pytest.approx(62.5)

    def test_post_fps_event_with_zero_dt(self, mocker):
        """With a zero dt _post_fps_event posts 0 FPS, never pygame's clock.get_fps."""
        manager = SceneManager()
        manager.dt = 0

        pygame.event.clear()  # the real queue: only this test's posts
        manager._post_fps_event()
        posted = pygame.event.get(eventtype=FPSEVENT)
        assert len(posted) == 1
        assert posted[0].fps == 0.0


class TestSceneManagerUpdateDisplay:
    """Test SceneManager._update_display method."""

    @pytest.mark.draws_frames
    def test_update_display_update_with_rects(self, mocker):
        """Test _update_display with 'update' type and rects."""
        manager = SceneManager()
        manager.update_type = 'update'
        rects = [pygame.Rect(0, 0, 100, 100)]
        manager.active_scene = mocker.Mock()
        manager.active_scene.rects = rects

        # Should not raise
        manager._update_display()

    @pytest.mark.draws_frames
    def test_update_display_update_without_rects(self, mocker):
        """Test _update_display with 'update' type and no rects."""
        manager = SceneManager()
        manager.update_type = 'update'
        manager.active_scene = mocker.Mock()
        manager.active_scene.rects = []

        # Empty rects triggers full display update
        manager._update_display()

    @pytest.mark.draws_frames
    def test_update_display_flip(self, mocker):
        """Test _update_display with 'flip' type."""
        manager = SceneManager()
        manager.update_type = 'flip'
        manager.active_scene = mocker.Mock()

        # Should not raise
        manager._update_display()


class TestSceneManagerLogQuitInfo:
    """Test SceneManager._log_quit_info method."""

    def test_log_quit_info_does_not_raise(self, mocker):
        """Test _log_quit_info runs without error."""
        manager = SceneManager()
        manager.active_scene = mocker.Mock()
        manager.quit_requested = False
        # Should not raise
        manager._log_quit_info()


class TestSceneManagerTerminate:
    """Test SceneManager.terminate method."""

    def test_terminate_calls_switch_to_none(self, mocker):
        """Test terminate switches to None scene."""
        manager = SceneManager()
        manager.switch_to_scene = mocker.Mock()
        manager.terminate()
        manager.switch_to_scene.assert_called_once_with(None)


class TestSceneManagerQuitGameDeeper:
    """Test SceneManager.quit_game method."""

    def test_quit_game_posts_quit_event(self, mocker):
        """Test quit_game posts a QUIT event."""
        manager = SceneManager()
        pygame.event.clear()  # the real queue: only this test's posts
        manager.quit_game()
        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1

    def test_quit_alias_calls_quit_game(self, mocker):
        """Test quit() is an alias for quit_game."""
        manager = SceneManager()
        pygame.event.clear()  # the real queue: only this test's posts
        manager.quit()
        assert len(pygame.event.get(eventtype=pygame.QUIT)) == 1


class TestSceneManagerOnFpsEventDeeper:
    """Test SceneManager.on_fps_event method."""

    def test_on_fps_event_with_active_scene(self, mocker):
        """Test on_fps_event delegates to active scene."""
        manager = SceneManager()
        scene = mocker.Mock()
        manager.active_scene = scene

        event = mocker.Mock()
        event.fps = 60.0

        manager.on_fps_event(event)
        scene.on_fps_event.assert_called_once_with(event)

    def test_on_fps_event_without_active_scene(self, mocker):
        """Test on_fps_event does nothing without active scene."""
        manager = SceneManager()
        manager.active_scene = None

        event = mocker.Mock()
        event.fps = 60.0

        # Should not raise
        manager.on_fps_event(event)


class TestSceneScreenshotProperty:
    """Test Scene.screenshot property."""

    def test_screenshot_returns_surface(self):
        """Test screenshot returns a pygame Surface."""
        scene = Scene()
        screenshot = scene.screenshot
        assert isinstance(screenshot, pygame.Surface)

    def test_screenshot_has_correct_size(self):
        """Test screenshot has the same size as the screen."""
        scene = Scene()
        screenshot = scene.screenshot
        assert screenshot.get_width() == scene.screen_width
        assert screenshot.get_height() == scene.screen_height


class TestSceneBackgroundPattern:
    """A scene that sets no background shows the default pattern; a pattern can be chosen."""

    def test_a_new_scene_shows_the_active_default_pattern(self):
        """The background surface holds the default pattern, drawn at the screen's size."""
        scene = Scene()

        expected = background_pattern_surface(
            pattern=CANVAS_PATTERN, size=scene.background.get_size()
        )
        assert pygame.image.tobytes(scene.background, 'RGB') == pygame.image.tobytes(
            expected, 'RGB'
        )

    def test_the_default_follows_the_active_default_pattern(self):
        """A scene made after the default changes gets the new default."""
        set_active_default_background_pattern(pattern=BackgroundPattern.CHANNEL_THREE)

        assert Scene().background_pattern is BackgroundPattern.CHANNEL_THREE

    def test_choosing_a_pattern_replaces_a_colour(self):
        """Setting background_pattern draws the pattern and clears background_color."""
        scene = Scene()
        scene.background_color = RED

        scene.background_pattern = BackgroundPattern.CHANNEL_THREE

        assert scene.background_color is None
        assert scene.background_pattern is BackgroundPattern.CHANNEL_THREE
        expected = background_pattern_surface(
            pattern=BackgroundPattern.CHANNEL_THREE, size=scene.background.get_size()
        )
        assert pygame.image.tobytes(scene.background, 'RGB') == pygame.image.tobytes(
            expected, 'RGB'
        )


class TestSceneScreenshot:
    """Scene.screenshot: what the presented frame shows."""

    def test_the_screenshot_of_a_screen_with_per_pixel_alpha_is_opaque(self):
        """Transparent and translucent screen pixels keep their colours, opaque (BUGS.md #142).

        The screenshot shows what the presented frame shows (the display is made opaque
        before each present, glitchygames/opacity.py), never alpha 0 (black on cocoa). The
        screen is a per-pixel-alpha surface built explicitly, so this holds on dummy too.
        """
        scene = Scene()
        screen_with_alpha = pygame.Surface(
            (scene.screen_width, scene.screen_height), pygame.SRCALPHA
        )
        screen_with_alpha.fill((*BLUE, 0))
        screen_with_alpha.set_at((1, 1), (200, 100, 50, 128))
        scene.screen = screen_with_alpha

        screenshot = scene.screenshot

        assert screenshot.get_at((0, 0)) == (*BLUE, OPAQUE)
        assert screenshot.get_at((1, 1)) == (200, 100, 50, OPAQUE)
        if has_per_pixel_alpha(surface=screenshot):
            assert (pygame.surfarray.array_alpha(screenshot) == OPAQUE).all()


class TestSceneBackgroundColor:
    """Test Scene.background_color property."""

    def test_background_color_getter(self):
        """background_color is None by default (a pattern), and the colour once one is set."""
        scene = Scene()
        assert scene.background_color is None
        scene.background_color = BLUE
        assert scene.background_color == (*BLUE, OPAQUE)

    def test_background_color_setter(self):
        """Test background_color setter updates the color."""
        scene = Scene()
        # RGB gets normalized to opaque RGBA
        scene.background_color = (255, 0, 0)
        assert scene.background_color == (255, 0, 0, OPAQUE)

    def test_an_opaque_rgba_background_color_is_kept(self):
        """An RGBA colour with alpha 255 is kept as given."""
        scene = Scene()
        scene.background_color = (*RED, OPAQUE)
        assert scene.background_color == (*RED, OPAQUE)

    @pytest.mark.parametrize('alpha', [0, 128, 254])
    def test_a_translucent_background_color_is_refused(self, alpha):
        """The background is the frame's bottom layer: nothing is under it to show through.

        A translucent colour would be shown opaque by the dummy and x11 drivers and as black
        (alpha 0) or darkened on cocoa, so it is refused and the background is left as it was.
        """
        scene = Scene()
        scene.background_color = BLUE

        with pytest.raises(ValueError, match=f'must be opaque: .* has alpha {alpha},'):
            scene.background_color = (*RED, alpha)

        assert scene.background_color == (*BLUE, OPAQUE)
        assert scene.background.get_at((0, 0)) == (*BLUE, OPAQUE)

    def test_a_background_color_that_is_not_rgb_or_rgba_is_refused(self):
        """A colour of neither three nor four components is refused with its value."""
        scene = Scene()

        with pytest.raises(ValueError, match=r'\(1, 2\)'):
            scene.background_color = (1, 2)

    def test_the_background_copies_opaque_onto_a_surface_with_per_pixel_alpha(self):
        """Rendering onto a transparent per-pixel-alpha surface leaves it opaque (BUGS.md #142).

        Built explicitly so the rule holds on the dummy driver too, whose display has no alpha.
        """
        scene = Scene()
        scene.background_color = BLUE
        target = pygame.Surface(scene.background.get_size(), pygame.SRCALPHA)
        target.fill((0, 0, 0, 0))

        scene.render(target)

        assert target.get_at((0, 0)) == (*BLUE, OPAQUE)
        assert (pygame.surfarray.array_alpha(target) == OPAQUE).all()


class TestSceneUpdate:
    """Test Scene.update() method."""

    def test_update_with_dirty_sprites(self, mocker):
        """Test update calls update on dirty sprites."""
        scene = Scene()
        scene.dirty = 0
        dirty_sprite = RecordingSprite(dirty=1)
        clean_sprite = RecordingSprite()
        scene.all_sprites.add(dirty_sprite, clean_sprite)
        clean_sprite.dirty = 0  # LayeredDirty marks a sprite dirty when it is added

        scene.update()

        # Every sprite updates its nested sprites; only the dirty one is updated
        assert dirty_sprite.nested_update_count == 1
        assert clean_sprite.nested_update_count == 1
        assert dirty_sprite.update_count == 1
        assert clean_sprite.update_count == 0

    def test_a_frames_update_makes_no_per_frame_typing_or_lookup_calls(self, mocker):
        """Nothing the update pass needs about a class is rebuilt per frame: no cast, no lookup.

        A ``typing.cast`` is a Python call, and so is asking the plans for the animated-class
        table; both ran every frame, a fixed cost a one-sprite scene pays
        (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md). A count of calls, not a time.
        """
        scene = Scene()
        scene.dirty = 0
        sprite = RecordingSprite()
        scene.all_sprites.add(sprite)
        sprite.dirty = 0
        scene.update()
        table_asked = mocker.spy(SpriteHandlerPlans, 'kind_answers')
        typing_calls = 0

        def count_typing_calls(frame, event, argument):
            nonlocal typing_calls
            del argument
            if event == 'call' and frame.f_code.co_filename == typing.__file__:
                typing_calls += 1

        sys.setprofile(count_typing_calls)
        try:
            scene.update()
        finally:
            sys.setprofile(None)

        assert typing_calls == 0
        assert table_asked.call_count == 0

    def test_update_forces_redraw_when_scene_dirty(self, mocker):
        """Test update forces redraw on all sprites when scene is dirty."""
        scene = Scene()
        scene.dirty = 1
        clean_sprite = RecordingSprite()
        always_dirty_sprite = RecordingSprite()
        scene.all_sprites.add(clean_sprite, always_dirty_sprite)
        # LayeredDirty marks a sprite dirty when it is added
        clean_sprite.dirty = 0
        always_dirty_sprite.dirty = 2

        scene.update()
        # The clean sprite is marked dirty once; an always-dirty sprite stays always dirty
        assert clean_sprite.dirty == 1
        assert always_dirty_sprite.dirty == 2


class TestSceneRender:
    """Test Scene.render() method."""

    @pytest.mark.draws_frames
    def test_render_draws_the_sprites_onto_the_screen(self):
        """render() clears to the background, draws the sprites, and keeps the changed rects."""
        scene = Scene()
        sprite = RecordingSprite(dirty=1)
        sprite_rect = required(sprite.rect, what="the sprite's rect")
        sprite_rect.topleft = (40, 30)
        scene.all_sprites.add(sprite)
        screen = pygame.display.get_surface()
        assert screen is not None
        screen.fill(BLUE)

        scene.render(screen)

        # The sprite's pixels on the real display are its color (RGB: the display's pixel
        # format may or may not carry alpha)
        drawn_pixels = pygame.surfarray.pixels3d(screen)[40:48, 30:38]
        assert (drawn_pixels == RED[:3]).all()
        del drawn_pixels  # release the display's pixel lock
        # The changed rects cover the sprite (a group's first draw reports the whole screen)
        assert scene.rects is not None
        assert any(pygame.Rect(rect).contains(sprite_rect) for rect in scene.rects)


class TestSceneOnKeyDownEventDeeper:
    """Test Scene.on_key_down_event with non-quit keys."""

    @pytest.mark.draws_frames
    def test_key_down_q_posts_no_quit(self, mocker):
        """Q's press with no focused sprite posts no QUIT (it quits on release)."""
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            press = mocker.spy(scene, 'on_key_down_event')

            game.key_down(pygame.K_q)

            assert press.call_count == 1
            assert _take_quit_events() == []

    @pytest.mark.draws_frames
    def test_key_down_non_quit_key(self, mocker):
        """Test non-quit key does not set quit_requested when no focused sprites."""
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            press = mocker.spy(scene, 'on_key_down_event')

            game.key_down(pygame.K_a)

            assert press.call_count == 1
            assert not hasattr(scene, 'quit_requested')
            assert _take_quit_events() == []


class TestSceneOnKeyUpEventDeeper:
    """Test Scene.on_key_up_event with non-quit keys."""

    @pytest.mark.draws_frames
    def test_key_up_non_quit_key_no_effect(self, mocker):
        """Test non-quit key up has no quit effect."""
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            release = mocker.spy(scene, 'on_key_up_event')

            game.key_up(pygame.K_a)

            assert release.call_count == 1
            assert _take_quit_events() == []

    @pytest.mark.draws_frames
    def test_the_release_of_a_non_quit_key_pressed_in_this_scene_does_not_quit(self, mocker):
        """A pressed and let go of with nothing focused: its press is recorded, and still no quit.

        Beside the lone release above, whose press the scene never got, so its release could
        not quit whatever the key.
        """
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            release = mocker.spy(scene, 'on_key_up_event')
            game.key_down(pygame.K_a)
            assert _take_quit_events() == []

            game.key_up(pygame.K_a)

            assert release.call_count == 1
            assert _take_quit_events() == []


class TestSceneHandleFocusManagementWithFocusable:
    """Test Scene._handle_focus_management with focusable sprites."""

    def test_handle_focus_management_unfocuses_when_another_focusable_clicked(
        self,
        mocker,
    ):
        """A press on another focusable sprite takes the focus from the focused one."""
        scene = Scene()

        focused_sprite = RecordingSprite(is_active=True)
        scene.all_sprites.add(focused_sprite)

        focusable_sprite = mocker.Mock()
        focusable_sprite.focusable = True

        scene._handle_focus_management([focusable_sprite])
        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1


class TestSceneOnMouseButtonDownEventDeeper:
    """Test Scene.on_mouse_button_down_event with sprite collisions."""

    @pytest.mark.draws_frames
    def test_mouse_button_down_logs_collision_info(self, mocker):
        """Test mouse button down logs collision info."""
        with _running_plain_game() as (game, scene):
            press = mocker.spy(scene, 'on_mouse_button_down_event')

            # Should not raise even with no sprites
            game.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(50, 50), button=1))

            assert press.call_count == 1


class TestSceneManagerAllSprites:
    """Test SceneManager.all_sprites property edge cases."""

    def test_all_sprites_with_scene(self, mocker):
        """Test all_sprites returns scene's sprites."""
        manager = SceneManager()
        scene = Scene()
        manager.active_scene = scene
        assert manager.all_sprites is scene.all_sprites

    def test_all_sprites_without_scene(self):
        """Test all_sprites returns None without active scene."""
        manager = SceneManager()
        manager.active_scene = None
        assert manager.all_sprites is None


class TestSceneSetup:
    """Test Scene.setup() method."""

    def test_setup_does_not_raise(self):
        """Test setup() can be called without error."""
        scene = Scene()
        scene.setup()  # Base implementation is a no-op


class TestSceneManagerSwitchToScene:
    """Test SceneManager.switch_to_scene full lifecycle."""

    def test_switch_to_scene_tracks_previous(self, mocker):
        """Test switch_to_scene records previous scene."""
        manager = SceneManager()
        first_scene = Scene()
        manager.active_scene = first_scene

        second_scene = Scene()
        second_scene.NAME = 'SecondScene'
        second_scene.VERSION = '2.0'

        # Mock sub-methods to prevent side effects
        manager._game_engine = mocker.Mock()
        manager._game_engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': 1000,
            'target_fps': 60,
        }
        manager.engine_options = manager._game_engine.options
        manager.target_fps = 60

        manager.switch_to_scene(second_scene)

        assert manager.previous_scene is first_scene
        assert manager.active_scene is second_scene

    def test_switch_to_same_scene_does_nothing(self, mocker):
        """Test switch_to_scene with same scene is a no-op."""
        manager = SceneManager()
        scene = Scene()
        manager.active_scene = scene
        old_previous = manager.previous_scene

        manager.switch_to_scene(scene)
        # previous_scene should not change
        assert manager.previous_scene is old_previous

    def test_switch_to_none_terminates(self, mocker):
        """Test switch_to_scene with None sets active_scene to None."""
        manager = SceneManager()
        scene = Scene()
        manager.active_scene = scene

        manager.switch_to_scene(None)
        assert manager.active_scene is None


class TestSceneManagerCleanupAndSetup:
    """Test SceneManager cleanup and setup helper methods."""

    def test_cleanup_current_scene_calls_cleanup(self, mocker):
        """Test _cleanup_current_scene calls active scene cleanup."""
        manager = SceneManager()
        scene = Scene()
        scene.cleanup = mocker.Mock()
        manager.active_scene = scene

        manager._cleanup_current_scene()
        scene.cleanup.assert_called_once()

    def test_cleanup_current_scene_none(self):
        """Test _cleanup_current_scene does nothing with None scene."""
        manager = SceneManager()
        manager.active_scene = None
        manager._cleanup_current_scene()  # Should not raise

    def test_a_scene_knows_whether_the_manager_cleaned_it_up(self):
        """Not until it is left, not while it waits behind a takeover, not once set up again."""

        class PauseLikeScene(Scene):
            PAUSES_PREVIOUS_SCENE = True

        manager = SceneManager()
        scene = Scene()
        seen = [scene.input_focus_holds_at_cleanup is not None]
        for next_scene in (scene, PauseLikeScene(), scene, Scene(), scene, PauseLikeScene()):
            manager.switch_to_scene(next_scene)
            seen.append(scene.input_focus_holds_at_cleanup is not None)
        manager.switch_to_scene(None)
        seen.append(scene.input_focus_holds_at_cleanup is not None)

        #        built, active, paused, unpaused, left, set up again, paused, left while paused
        assert seen == [False, False, False, False, True, False, False, True]

    @pytest.mark.parametrize('cleanup_fails', [False, True], ids=['returns', 'raises'])
    @pytest.mark.parametrize('paused', [False, True], ids=['active', 'paused'])
    def test_a_cleanup_is_recorded_as_it_ends_even_if_it_raises(self, *, paused, cleanup_fails):
        """The active scene's and the paused one's alike: a hold it began counts as before it."""

        class PauseLikeScene(Scene):
            PAUSES_PREVIOUS_SCENE = True

        class FocusTakingScene(Scene):
            def cleanup(self):
                gain_input_focus(holder=self, delay=200)
                release_input_focus(holder=self)
                if cleanup_fails:
                    message = 'planted'
                    raise RuntimeError(message)

        manager = SceneManager()
        scene = FocusTakingScene()
        manager.switch_to_scene(scene)
        if paused:
            manager.switch_to_scene(PauseLikeScene())
            assert scene.input_focus_holds_at_cleanup is None
        holds_before = input_focus_holds_begun()

        expected = (
            pytest.raises(RuntimeError, match='planted')
            if cleanup_fails
            else contextlib.nullcontext()
        )
        with expected:
            manager.switch_to_scene(Scene())

        assert scene.input_focus_holds_at_cleanup == holds_before + 1

    def test_setup_new_scene_calls_setup(self, mocker):
        """Test _setup_new_scene calls new scene setup."""
        manager = SceneManager()
        scene = Scene()
        scene.setup = mocker.Mock()
        manager._game_engine = mocker.Mock()

        manager._setup_new_scene(scene)
        scene.setup.assert_called_once()
        # The scene reaches the engine through its scene manager, not an attribute of its own
        assert scene.scene_manager.game_engine is manager._game_engine
        assert 'game_engine' not in vars(scene)

    def test_setup_new_scene_none(self):
        """Test _setup_new_scene does nothing with None scene."""
        manager = SceneManager()
        manager._setup_new_scene(None)  # Should not raise


class TestSceneManagerConfigureActiveScene:
    """Test SceneManager._configure_active_scene and sub-methods."""

    @pytest.mark.draws_frames
    def test_configure_active_scene_sets_caption(self, mocker):
        """Test _configure_active_scene sets display caption."""
        manager = SceneManager()
        scene = Scene()
        scene.NAME = 'TestGame'
        scene.VERSION = '1.0'
        scene.dirty = 0
        scene.background.fill(BLUE)
        manager.active_scene = scene
        manager.target_fps = 60
        screen = pygame.display.get_surface()
        assert screen is not None
        screen.fill(RED)

        pygame.display.set_caption('before')
        manager._configure_active_scene()

        # The real window's title (and its icon title)
        assert pygame.display.get_caption() == ('TestGame v1.0', 'TestGame v1.0')
        # The new scene's background replaced the old frame on the display (RGB: the
        # display's pixel format may or may not carry alpha), and the scene is marked dirty
        screen_pixels = pygame.surfarray.pixels3d(screen)
        assert (screen_pixels == BLUE[:3]).all()
        del screen_pixels  # release the display's pixel lock
        assert scene.dirty == 1
        assert scene.target_fps == 60

    def test_configure_active_scene_none(self):
        """Test _configure_active_scene does nothing with None scene."""
        manager = SceneManager()
        manager.active_scene = None
        manager._configure_active_scene()  # Should not raise

    def test_set_display_caption_name_only(self, mocker):
        """Test _set_display_caption with NAME but no VERSION."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.NAME = 'MyGame'
        scene.VERSION = ''
        manager.active_scene = scene

        pygame.display.set_caption('before')
        manager._set_display_caption()

        assert pygame.display.get_caption() == ('MyGame', 'MyGame')

    def test_set_display_caption_version_only(self, mocker):
        """A scene with a VERSION but no NAME gets the version alone, with no leading space."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.NAME = ''
        scene.VERSION = '2.1'
        manager.active_scene = scene

        pygame.display.set_caption('before')
        manager._set_display_caption()

        assert pygame.display.get_caption() == ('v2.1', 'v2.1')

    def test_configure_scene_fps(self, mocker):
        """Test _configure_scene_fps sets target_fps on scene."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.target_fps = 0
        manager.active_scene = scene
        manager.target_fps = 120

        manager._configure_scene_fps()
        assert scene.target_fps == 120

    def test_log_scene_rendering_info_unlimited_fps(self, mocker):
        """Test _log_scene_rendering_info with unlimited FPS."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.NAME = 'UnlimitedGame'
        scene.target_fps = 0
        manager.active_scene = scene

        # Should not raise
        manager._log_scene_rendering_info()

    def test_log_scene_rendering_info_fixed_fps(self, mocker):
        """Test _log_scene_rendering_info with fixed FPS."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.NAME = 'FixedGame'
        scene.target_fps = 60
        manager.active_scene = scene

        manager._log_scene_rendering_info()

    def test_setup_event_proxies(self, mocker):
        """Test _setup_event_proxies sets proxies list."""
        manager = SceneManager()
        scene = mocker.Mock()
        manager.active_scene = scene

        manager._setup_event_proxies()
        assert len(manager.proxies) == 2
        assert manager.proxies[0] is manager
        assert manager.proxies[1] is scene

    def test_force_scene_redraw(self, mocker):
        """Test _force_scene_redraw marks scene dirty."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.dirty = 0
        manager.active_scene = scene

        manager._force_scene_redraw()
        assert scene.dirty == 1

    def test_apply_scene_fps_is_noop(self, mocker):
        """Test _apply_scene_fps is a no-op (intentionally)."""
        manager = SceneManager()
        scene = mocker.Mock()
        manager.active_scene = scene

        # Should not raise or modify anything
        manager._apply_scene_fps()


class TestSceneManagerLogBlockedEvents:
    """Test SceneManager._log_blocked_events."""

    def test_log_blocked_events_with_scene(self, mocker):
        """Test _log_blocked_events logs for active scene."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.name = 'TestScene'
        manager._log_blocked_events(scene)  # Should not raise

    def test_blocked_events_are_logged_on_one_line(self, mocker):
        """A replay blocks dozens of types: one INFO line names them all, not one line each."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.name = 'TestScene'
        blocked_types = {pygame.KEYDOWN, pygame.MOUSEMOTION}
        info = mocker.patch.object(manager.log, 'info')
        with _only_these_event_types_blocked(blocked_types):
            manager._log_blocked_events(scene)
        # In ALL_EVENTS order
        expected_names = [
            pygame.event.event_name(event_type)
            for event_type in ALL_EVENTS
            if event_type in blocked_types
        ]
        assert len(expected_names) == len(blocked_types)
        (blocked_events_call,) = info.call_args_list
        assert logged_message(blocked_events_call) == (
            f'Scene TestScene blocked events: {", ".join(expected_names)}'
        )

    def test_a_blocked_sdl_only_type_is_logged_by_the_engines_name(self, mocker):
        """A replay blocks JOYBATTERYUPDATED; the line names it, not 'Unknown'."""
        manager = SceneManager()
        scene = mocker.Mock()
        scene.name = 'TestScene'
        info = mocker.patch.object(manager.log, 'info')
        with _only_these_event_types_blocked({JOYBATTERYUPDATED}):
            manager._log_blocked_events(scene)
        (blocked_events_call,) = info.call_args_list
        assert logged_message(blocked_events_call) == (
            'Scene TestScene blocked events: JOYBATTERYUPDATED'
        )

    def test_no_blocked_events_are_logged_as_none(self, mocker):
        manager = SceneManager()
        scene = mocker.Mock()
        scene.name = 'TestScene'
        info = mocker.patch.object(manager.log, 'info')
        with _only_these_event_types_blocked(set()):
            manager._log_blocked_events(scene)
        (blocked_events_call,) = info.call_args_list
        assert logged_message(blocked_events_call) == 'Scene TestScene blocked events: None'

    def test_log_blocked_events_none(self):
        """Test _log_blocked_events with None scene does nothing."""
        manager = SceneManager()
        manager._log_blocked_events(None)  # Should not raise


class TestSceneManagerGameEvents:
    """Test SceneManager game event handling."""

    def test_on_game_event_registered(self, mocker):
        """Test on_game_event calls registered callback."""
        manager = SceneManager()
        manager._game_engine = mocker.Mock()
        callback = mocker.Mock()
        manager._game_engine.registered_events = {42: callback}

        event = mocker.Mock()
        event.subtype = 42

        manager.on_game_event(event)
        callback.assert_called_once_with(event)

    @pytest.mark.expected_log(
        'ERROR', 'game.scenes', '(call self.register_game_event(<event subtype>, <event data>))'
    )
    def test_on_game_event_unregistered(self, mocker):
        """Test on_game_event logs error for unregistered event."""
        manager = SceneManager()
        manager._game_engine = mocker.Mock()
        manager._game_engine.registered_events = {}

        event = mocker.Mock()
        event.subtype = 999

        # Should not raise, logs error
        manager.on_game_event(event)

    def test_register_game_event_delegates(self, mocker):
        """Test register_game_event delegates to game engine."""
        manager = SceneManager()
        manager._game_engine = mocker.Mock()

        callback = mocker.Mock()
        manager.register_game_event(42, callback)
        manager._game_engine.register_game_event.assert_called_once_with(
            event_type=42,
            callback=callback,
        )


class TestSceneManagerUpdateScreen:
    """Test SceneManager.update_screen."""

    def test_update_screen_when_none(self, mocker):
        """Test update_screen gets surface when screen is None."""
        manager = SceneManager()
        manager.screen = None

        manager.update_screen()
        assert manager.screen is not None

    def test_update_screen_when_already_set(self, mocker):
        """Test update_screen does nothing when screen exists."""
        manager = SceneManager()
        original_screen = manager.screen

        manager.update_screen()
        assert manager.screen is original_screen


class TestSceneOnKeyDownWithFocusedSprites:
    """Test Scene.on_key_down_event with focused sprites for non-quit keys."""

    @pytest.mark.draws_frames
    def test_key_down_q_with_no_focused_sprite_posts_no_quit(self, mocker):
        """Q's press posts no QUIT: Scene acts on no key press (BUGS.md #203)."""
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            press = mocker.spy(scene, 'on_key_down_event')

            game.key_down(pygame.K_q)

            assert press.call_count == 1
            assert _take_quit_events() == []

    @pytest.mark.draws_frames
    def test_key_down_non_quit_with_focused_sprite(self):
        """Test non-quit key is dispatched to focused sprite."""
        with _running_plain_game() as (game, scene):
            focused_sprite = RecordingSprite(is_active=True)
            scene.all_sprites.add(focused_sprite)

            game.key_down(pygame.K_a)

            assert _types_and_keys(focused_sprite.key_down_events) == [(pygame.KEYDOWN, pygame.K_a)]

    @pytest.mark.draws_frames
    def test_key_down_non_quit_no_focused_sprites(self, mocker):
        """Test non-quit key with no focused sprites does not quit."""
        with _running_plain_game() as (game, scene):
            _take_quit_events()
            press = mocker.spy(scene, 'on_key_down_event')

            game.key_down(pygame.K_a)

            assert press.call_count == 1
            assert _take_quit_events() == []
            # No quit state on the scene (BUGS.md #203: Scene has no quit_requested)
            assert not hasattr(scene, 'quit_requested')


class TestSceneUpdateWithFilmStrip:
    """Test Scene.update with Film Strip sprite — updated via the normal dirty-sprite path."""

    def test_update_with_dirty_film_strip_sprite(self, mocker):
        """Test dirty Film Strip sprites get updated via the normal dirty-sprite path."""
        scene = Scene()
        scene.dt = 0.016

        film_strip = RecordingSprite(dirty=1, name='Film Strip')

        scene.all_sprites.add(film_strip)
        scene.update()

        # Film strip should be updated via the dirty sprite loop, once
        assert film_strip.update_count == 1


class TestSceneManagerResetSceneTimers:
    """Test SceneManager._reset_scene_timers."""

    def test_reset_scene_timers(self):
        """_reset_scene_timers zeroes the timer and leaves the manager's frame time alone."""
        manager = SceneManager()
        manager.dt = 0.5
        manager.timer = 10.0

        manager._reset_scene_timers()
        assert manager.dt == 0.5
        assert manager.timer == 0


class TestSceneManagerLogSceneSwitch:
    """Test SceneManager._log_scene_switch."""

    def test_log_scene_switch_does_not_raise(self, mocker):
        """Test _log_scene_switch runs without error."""
        manager = SceneManager()
        scene = mocker.Mock()
        manager._log_scene_switch(scene)  # Should not raise


class TestSceneManagerPlayDeeperCoverage:
    """Test SceneManager.play delegates to start."""

    def test_play_calls_start(self, mocker):
        """Test play() delegates to start()."""
        manager = SceneManager()
        manager.start = mocker.Mock()
        manager.play()
        manager.start.assert_called_once()


# What a scene raises when its display surface is missing (glitchygames.checks.required)
NO_DISPLAY_SURFACE = "the scene's display surface is missing"


class TestMissingDisplaySurfaceStopsTheScene:
    """A scene step that draws needs a display surface; without one it stops with an error.

    A scene is built after the display exists, so a missing surface is a bug, never a game's
    mistake.
    """

    def test_a_scene_built_before_the_display_exists_stops(self, mocker):
        """Building a scene reads the display's size, so it needs a display surface."""
        mocker.patch('glitchygames.scenes.scene.display_surface', return_value=None)

        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_DISPLAY_SURFACE)}$'):
            Scene()

    def test_a_scene_whose_display_goes_away_while_it_is_built_stops(self, mocker):
        """The scene's background is made in the display's format, so it needs the surface too."""
        # The scene manager reads the display surface once, as it is first built: build it
        # first, so the two reads below are the scene's own
        SceneManager()
        mocker.patch(
            'glitchygames.scenes.scene.display_surface',
            side_effect=[pygame.display.get_surface(), None],
        )

        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_DISPLAY_SURFACE)}$'):
            Scene()

    def test_a_screenshot_stops_without_a_display_surface(self):
        """A screenshot copies the display surface."""
        scene = Scene()
        scene.screen = None

        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_DISPLAY_SURFACE)}$'):
            _ = scene.screenshot

    def test_a_background_color_stops_without_a_display_surface(self):
        """A new background color repaints the display surface."""
        scene = Scene()
        scene.screen = None

        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_DISPLAY_SURFACE)}$'):
            scene.background_color = BLUE

    def test_a_background_pattern_stops_without_a_display_surface(self):
        """A new background pattern repaints the display surface."""
        scene = Scene()
        scene.screen = None

        with pytest.raises(MissingValueError, match=f'^{re.escape(NO_DISPLAY_SURFACE)}$'):
            scene.background_pattern = BackgroundPattern.CHANNEL_THREE


class _PlayerScene(Scene):
    """A scene with a screen-space ``player`` sprite in the given dirty mode."""

    def __init__(self, *, player_mode: int) -> None:
        self.player_mode = player_mode
        super().__init__()

    def setup(self) -> None:
        """Add the player, in its mode."""
        self.player = RecordingSprite(name='player')
        self.all_sprites.add(self.player)
        self.player.dirty = self.player_mode


class TestTransitionCaptureKeepsThePlayersMode:
    """The screenshots of a transition hide the player, then give it back its own mode.

    A player at 0 or 1 is marked to draw once (it was hidden, then shown); one pinned at 2 stays
    pinned. The capture used to leave every player at 2
    (bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md).
    """

    @pytest.mark.parametrize(('before', 'after'), [(0, 1), (1, 1), (2, 2)])
    def test_both_players_keep_their_mode(self, mocker, before, after):
        """The leaving and the arriving player end the capture in their own mode."""
        scene_manager = SceneManager()
        leaving = _PlayerScene(player_mode=before)
        scene_manager.switch_to_scene(leaving)
        leaving.player.dirty = before
        arriving = _PlayerScene(player_mode=before)

        scene_manager._start_transition(arriving, mocker.Mock())

        assert scene_manager.active_scene is arriving
        assert leaving.player.dirty == after
        assert arriving.player.dirty == after
        assert leaving.player.visible
        assert arriving.player.visible


class _TickingSprite(pygame.sprite.DirtySprite):
    """A sprite that notes each tick, and may remove another sprite as it is ticked."""

    def __init__(self, *, name: str, log: list[str]):
        """Make the sprite; ``victim`` is set by the test."""
        super().__init__()
        self.name = name
        self.log = log
        self.victim: pygame.sprite.Sprite | None = None
        self.on_tick: Callable[[], None] | None = None
        image = pygame.Surface((1, 1))
        self.image = image
        self.rect = image.get_rect()

    def dt_tick(self, dt: float) -> None:
        """Note the tick, then remove the victim."""
        self.log.append(f'{self.name}:{dt}')
        if self.victim is not None:
            self.victim.kill()
        if self.on_tick is not None:
            self.on_tick()


class _AskCountingTickingSprite(_TickingSprite):
    """A ticking sprite that counts how often a group's table hashes it (each question does)."""

    def __init__(self, *, name: str, log: list[str]):
        """Start with no question asked."""
        super().__init__(name=name, log=log)
        self.questions = 0

    def __hash__(self) -> int:
        """Count the question, then hash as the base class does (by identity)."""
        self.questions += 1
        return id(self)

    def __eq__(self, other: object) -> bool:
        """Equal only to itself, as the base class."""
        return self is other


class TestTickSpritesSkipRemovedSprites:
    """A sprite removed by an earlier sprite's tick in the same frame gets no tick that frame.

    The owner, 2026-12-28 ("removed means skipped", as for input and collisions): a ball that
    breaks a brick leaves the brick no tick that frame
    (bugs/2026-12-28-a-sprite-ticked-after-an-earlier-tick-removed-it.md). Test gap: no tick
    test had a sprite whose tick removed another.
    """

    @staticmethod
    def _scene_with(*sprites: pygame.sprite.Sprite) -> Scene:
        scene = Scene()
        scene.all_sprites.add(*sprites)
        return scene

    def test_a_sprite_removed_by_an_earlier_tick_gets_no_tick(self):
        """The first sprite's tick removes the second: the second is not ticked."""
        log: list[str] = []
        remover = _TickingSprite(name='remover', log=log)
        victim = _TickingSprite(name='victim', log=log)
        remover.victim = victim
        scene = self._scene_with(remover, victim)
        # Walk order is the group's order: the remover must come first for the test to mean it
        assert list(scene.all_sprites) == [remover, victim]

        scene.tick_sprites(dt=0.25)

        assert log == ['remover:0.25']
        assert not victim.alive()

    def test_a_sprite_removed_and_added_back_by_an_earlier_tick_is_ticked(self):
        """Present when its turn comes, so it is ticked."""
        log: list[str] = []
        mover = _TickingSprite(name='mover', log=log)
        other = _TickingSprite(name='other', log=log)
        scene = self._scene_with(mover, other)

        def move_other_out_and_back() -> None:
            other.kill()
            scene.all_sprites.add(other)

        mover.on_tick = move_other_out_and_back
        scene.tick_sprites(dt=0.5)

        assert log == ['mover:0.5', 'other:0.5']

    def test_a_sprite_added_by_a_tick_waits_for_the_next_frame(self):
        """Not in the frame's snapshot, so not ticked until the next tick."""
        log: list[str] = []
        adder = _TickingSprite(name='adder', log=log)
        newcomer = _TickingSprite(name='newcomer', log=log)
        scene = self._scene_with(adder)

        def add_the_newcomer() -> None:
            scene.all_sprites.add(newcomer)

        adder.on_tick = add_the_newcomer
        scene.tick_sprites(dt=0.5)
        assert log == ['adder:0.5']

        scene.tick_sprites(dt=0.5)
        assert 'newcomer:0.5' in log

    def test_a_sprite_without_a_tick_is_passed_over(self):
        """A sprite with no dt_tick (pygame's own) is passed over: the frame goes on."""
        log: list[str] = []
        ticking = _TickingSprite(name='ticking', log=log)
        scene = self._scene_with(pygame.sprite.DirtySprite(), ticking)

        scene.tick_sprites(dt=0.1)

        assert log == ['ticking:0.1']

    def test_the_tick_pass_does_not_ask_each_sprite_by_name_each_frame(self, mocker):
        """The class decides once: no per-sprite, per-frame lookup of ``dt_tick`` by name.

        The test gap (bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md): tests checked
        which ticks ran, never how the pass asked for them. On the base this made one
        ``call_sprite_handler`` per sprite per frame (15 here).
        """
        log: list[str] = []
        scene = self._scene_with(*(_TickingSprite(name=str(n), log=log) for n in range(5)))
        asked = mocker.spy(scene_module, 'call_sprite_handler')

        for _ in range(3):
            scene.tick_sprites(dt=0.25)

        assert len(log) == 15
        assert asked.call_count == 0

    def test_a_class_is_decided_once_however_many_sprites_and_frames(self, mocker):
        """One decision for the class, not one per sprite or per frame."""
        log: list[str] = []
        scene = self._scene_with(*(_TickingSprite(name=str(n), log=log) for n in range(5)))
        decided = mocker.spy(SpriteHandlerPlans, '_decide')

        for _ in range(3):
            scene.tick_sprites(dt=0.25)

        assert decided.call_count == 1

    def test_a_tick_walk_where_nothing_left_asks_the_group_nothing(self):
        """No membership question per sprite when nothing was removed during the walk.

        The test gap (bugs/2026-12-28-removal-hook-marks-who-left-during-a-walk.md): tests
        checked what a walk skipped, never what it asked to decide that. On the base this made
        one ``spritedict`` lookup per sprite (5 here).
        """
        log: list[str] = []
        sprites = [_AskCountingTickingSprite(name=str(n), log=log) for n in range(5)]
        scene = self._scene_with(*sprites)
        for sprite in sprites:
            sprite.questions = 0

        scene.tick_sprites(dt=0.25)

        assert len(log) == 5
        assert [sprite.questions for sprite in sprites] == [0] * 5

    @pytest.mark.parametrize(
        'group_class',
        [
            pytest.param(RemovalNotingGroup, id='engine-group'),
            pytest.param(pygame.sprite.LayeredDirty, id='plain-pygame-group'),
        ],
    )
    def test_the_walk_keeps_its_semantics_on_the_engines_group_and_on_a_plain_one(
        self, group_class
    ):
        """Removed skipped, removed and added back ticked, added waits: whichever group it is.

        A game may hand a scene a group of its own (a plain ``LayeredDirty``), which is asked
        per sprite as before; the engine's group notes who left.
        """
        log: list[str] = []
        scene = Scene(groups=group_class())
        actor = _TickingSprite(name='actor', log=log)
        victim = _TickingSprite(name='victim', log=log)
        mover = _TickingSprite(name='mover', log=log)
        bystander = _TickingSprite(name='bystander', log=log)
        newcomer = _TickingSprite(name='newcomer', log=log)
        scene.all_sprites.add(actor, victim, mover, bystander)

        def disturb_the_group() -> None:
            victim.kill()
            mover.kill()
            scene.all_sprites.add(mover)
            scene.all_sprites.add(newcomer)

        actor.on_tick = disturb_the_group
        scene.tick_sprites(dt=0.5)

        assert log == ['actor:0.5', 'mover:0.5', 'bystander:0.5']
        scene.tick_sprites(dt=0.25)
        # The next frame ticks what is in the group now: the newcomer too
        # (the re-added mover now stands after the bystander in the group's order)
        assert log[3:] == ['actor:0.25', 'bystander:0.25', 'mover:0.25', 'newcomer:0.25']

    def test_the_scenes_default_group_is_the_engines_and_a_given_one_is_kept(self):
        """A scene made with no group notes removals; one handed a group uses it as it is."""
        plain = pygame.sprite.LayeredDirty()

        assert isinstance(Scene().all_sprites, RemovalNotingGroup)
        assert Scene(groups=plain).all_sprites is plain

    def test_a_tick_given_to_one_instance_is_still_called(self):
        """A plain pygame sprite given its own ``dt_tick`` is ticked, as asking by name did."""
        log: list[str] = []

        class GivenItsOwnTick(pygame.sprite.DirtySprite):
            def __init__(self) -> None:
                super().__init__()
                self.dt_tick: Callable[[float], None] = lambda dt: log.append(f'own:{dt}')

        sprite = GivenItsOwnTick()
        scene = self._scene_with(sprite)

        scene.tick_sprites(dt=0.5)

        assert log == ['own:0.5']

    def test_the_tick_order_is_the_groups_order(self):
        """Sprites of different classes are ticked in the group's order."""
        log: list[str] = []

        class OtherTicking(_TickingSprite):
            pass

        first = _TickingSprite(name='first', log=log)
        second = OtherTicking(name='second', log=log)
        third = _TickingSprite(name='third', log=log)
        scene = self._scene_with(first, second, third)

        scene.tick_sprites(dt=0.1)

        assert log == ['first:0.1', 'second:0.1', 'third:0.1']
