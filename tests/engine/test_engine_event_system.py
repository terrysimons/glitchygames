"""Tests for GameEngine event system functionality.

This module tests GameEngine event handling, event processing, and event manager integration on
a real engine: real pygame events are posted to SDL's queue, pumped by the engine and routed by
its real event managers and the real SceneManager to the active scene, which records what it
receives. Only the joystick hardware is stood in for (no test machine has one attached).
"""

import contextlib
import os
import sys
from typing import TYPE_CHECKING, Any, override

import pygame
import pytest

from glitchygames import events
from glitchygames.checks import required
from glitchygames.engine import GameEngine
from glitchygames.engine_context import EngineContext
from glitchygames.events import HashableEvent, KeyEvent, MouseButtonEvent
from glitchygames.input.devices import (
    JOYSTICK_KIND,
    MIDI_READ_BATCH,
    DeviceDescriptor,
    LiveDeviceRegistry,
    MidiPortInfo,
)
from glitchygames.input.stand_in_devices import StandInDeviceSources, stand_in_registry
from glitchygames.recording import post_input_event
from glitchygames.render_target import set_render_target
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sources import active_sources
from glitchygames.sprites import Sprite
from glitchygames.ui import InputDialog
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK, install_stand_in_devices

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

# GameEngine parses sys.argv when it is constructed: a small window (the conftest puts the
# 800x600 test display back after the test), no frame pacing, quiet logs
ENGINE_ARGUMENTS = ('--resolution', '320x240', '--log-level', 'warning', '--target-fps', '0')

# The stand-in joystick's instance id, which its events carry
JOYSTICK_INSTANCE_ID = 0

# A game event subtype the tests register with the engine
TEST_GAME_EVENT_SUBTYPE = 7


class RecordingScene(Scene):
    """A game scene that records every event the engine routes to it, in order."""

    NAME = 'RecordingScene'
    VERSION = '1.0'

    def __init__(self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Start with no events received."""
        super().__init__(options=options, groups=groups)
        self.received: list[tuple[str, HashableEvent]] = []

    def on_key_down_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_key_down_event', event))

    def on_key_up_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_key_up_event', event))

    def on_mouse_button_down_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_mouse_button_down_event', event))

    def on_mouse_button_up_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_mouse_button_up_event', event))

    def on_mouse_motion_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_mouse_motion_event', event))

    def on_joy_button_down_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_joy_button_down_event', event))

    def on_joy_button_up_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_joy_button_up_event', event))

    def on_joy_axis_motion_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_joy_axis_motion_event', event))

    def on_joy_hat_motion_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_joy_hat_motion_event', event))

    def on_joy_ball_motion_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_joy_ball_motion_event', event))

    def on_active_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_active_event', event))

    def on_fps_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_fps_event', event))

    def on_menu_item_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_menu_item_event', event))

    def on_sys_wm_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_sys_wm_event', event))

    def on_text_input_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_text_input_event', event))

    def on_text_editing_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_text_editing_event', event))

    def on_window_take_focus_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_window_take_focus_event', event))

    def received_handler_names(self) -> list[str]:
        """Return the names of the handlers called so far, in order.

        Returns:
            list[str]: The handler names.

        """
        return [handler_name for handler_name, _ in self.received]


# The stand-in joystick (an unmapped one: its joystick events reach the scene)
STAND_IN_JOYSTICK = DeviceDescriptor(
    kind=JOYSTICK_KIND,
    device_index=0,
    instance_id=JOYSTICK_INSTANCE_ID,
    name='Stand-in joystick',
    guid=None,
    axis_count=2,
    button_count=4,
    hat_count=1,
    ball_count=1,
)


class NativeWindowMessagesScene(RecordingScene):
    """A game that asks for the window system's own messages (SYSWMEVENT)."""

    NAME = 'NativeWindowMessagesScene'
    NATIVE_WINDOW_MESSAGES = True


class EnvironmentRecordingScene(RecordingScene):
    """A game that also records the display, clipboard, locale and keymap events."""

    NAME = 'EnvironmentRecordingScene'

    def on_window_display_changed_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_window_display_changed_event', event))

    def on_clipboard_update_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_clipboard_update_event', event))

    def on_locale_changed_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_locale_changed_event', event))

    def on_keymap_changed_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_keymap_changed_event', event))


class QuietScene(Scene):
    """A game that defines no event handler of its own: Scene's defaults answer."""

    NAME = 'QuietScene'
    VERSION = '1.0'


# A key pressed and released, then the window losing and regaining the focus (pygame posts an
# ACTIVEEVENT with each change, whatever the game does)
KEY_AND_FOCUS_EVENTS = (
    pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a, mod=0, unicode='a', scancode=4),
    pygame.event.Event(pygame.KEYUP, key=pygame.K_a, mod=0, unicode='a', scancode=4),
    pygame.event.Event(pygame.ACTIVEEVENT, gain=0, state=1),
    pygame.event.Event(pygame.WINDOWFOCUSLOST, window=None),
    pygame.event.Event(pygame.ACTIVEEVENT, gain=1, state=1),
    pygame.event.Event(pygame.WINDOWFOCUSGAINED, window=None),
)


class QuietRunScene(QuietScene):
    """A game with no event handler: one event of KEY_AND_FOCUS_EVENTS a frame, then it ends."""

    NAME = 'QuietRunScene'

    def __init__(self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Start before the first event."""
        super().__init__(options=options, groups=groups)
        self.events_posted = 0

    def dt_tick(self, dt: float) -> None:
        """Post the next event; in the frame after the last one, end the run."""
        super().dt_tick(dt)
        if self.events_posted == len(KEY_AND_FOCUS_EVENTS):
            self.scene_manager.quit()
            return
        post_input_event(KEY_AND_FOCUS_EVENTS[self.events_posted])
        self.events_posted += 1


class ChordRecordingScene(Scene):
    """A game that acts on key chords: it notes each one's key and the keys held with it."""

    NAME = 'ChordRecordingScene'
    VERSION = '1.0'

    def __init__(self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Start with no chord received."""
        super().__init__(options=options, groups=groups)
        self.chords: list[tuple[str, int, list[int]]] = []

    def on_key_chord_down_event(self, event: KeyEvent, keys: tuple[KeyEvent, ...]) -> None:
        """Note the key pressed and the keys held."""
        self.chords.append(('down', event.key, [held.key for held in keys]))

    def on_key_chord_up_event(self, event: KeyEvent, keys: tuple[KeyEvent, ...]) -> None:
        """Note the key released and the keys still held."""
        self.chords.append(('up', event.key, [held.key for held in keys]))


class DeviceRecordingScene(RecordingScene):
    """A game that also records the raw device events (a pad plugged in, unplugged, remapped)."""

    NAME = 'DeviceRecordingScene'

    def on_joy_device_added_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_joy_device_added_event', event))

    def on_joy_device_removed_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_joy_device_removed_event', event))

    def on_controller_device_added_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_controller_device_added_event', event))

    def on_controller_device_removed_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_controller_device_removed_event', event))

    def on_controller_device_remapped_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_controller_device_remapped_event', event))


class DeviceHandlerError(RuntimeError):
    """A game's raw device handler failing (the test's own error)."""


class RaisingDeviceScene(Scene):
    """A game whose raw device handlers raise."""

    NAME = 'RaisingDeviceScene'
    VERSION = '1.0'

    def on_joy_device_removed_event(self, event: HashableEvent) -> None:
        """Fail.

        Raises:
            DeviceHandlerError: Always.

        """
        raise DeviceHandlerError(event)

    def on_controller_device_removed_event(self, event: HashableEvent) -> None:
        """Fail.

        Raises:
            DeviceHandlerError: Always.

        """
        raise DeviceHandlerError(event)

    def on_joy_device_added_event(self, event: HashableEvent) -> None:
        """Fail.

        Raises:
            DeviceHandlerError: Always.

        """
        raise DeviceHandlerError(event)

    def on_controller_device_added_event(self, event: HashableEvent) -> None:
        """Fail.

        Raises:
            DeviceHandlerError: Always.

        """
        raise DeviceHandlerError(event)


def _hot_plug_removals() -> list[pygame.event.Event]:
    """Return what SDL posts as the stand-in stick and pad are unplugged (the pad: both layers)."""
    return [
        pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=STAND_IN_STICK.instance_id),
        pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=STAND_IN_PAD.instance_id),
        pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=STAND_IN_PAD.instance_id),
    ]


def _hot_plug_additions() -> list[pygame.event.Event]:
    """Return what SDL posts as the stand-in stick and pad are plugged in (the pad: both layers)."""
    return [
        pygame.event.Event(
            pygame.JOYDEVICEADDED,
            device_index=STAND_IN_STICK.device_index,
            guid=STAND_IN_STICK.guid,
        ),
        pygame.event.Event(
            pygame.JOYDEVICEADDED, device_index=STAND_IN_PAD.device_index, guid=STAND_IN_PAD.guid
        ),
        pygame.event.Event(
            pygame.CONTROLLERDEVICEADDED,
            device_index=STAND_IN_PAD.device_index,
            guid=STAND_IN_PAD.guid,
        ),
    ]


class MidiRecordingScene(RecordingScene):
    """A game that also records the MIDI events the engine routes to it."""

    NAME = 'MidiRecordingScene'

    def on_midi_in_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_midi_in_event', event))

    def on_midi_out_event(self, event: HashableEvent) -> None:
        """Record the event."""
        self.received.append(('on_midi_out_event', event))


def constructed_engine(
    *, mocker, game: type[Scene], arguments: tuple[str, ...] = ()
) -> Generator[GoldenTraceEngine]:
    """Construct a real engine for a game; afterwards put pygame's blocked types back.

    The engine is GoldenTraceEngine (glitchygames/replay/tools/golden_traces.py): GameEngine
    opening a plain window, because SDL's dummy video driver warns "no fast renderer available"
    for GameEngine's SCALED window, an error under pytest's filterwarnings.

    Args:
        mocker: pytest-mock's fixture.
        game: The game scene class.
        arguments: Command-line arguments after the engine's usual ones.

    Yields:
        GoldenTraceEngine: The engine, constructed (not started).

    """
    mocker.patch.object(sys, 'argv', ['test_engine_event_system', *ENGINE_ARGUMENTS, *arguments])
    # The engine writes SDL hints to the environment; the test's own values come back after
    mocker.patch.dict(os.environ)
    blocked_before = [
        pygame.event.get_blocked(event_type) for event_type in range(pygame.NUMEVENTS)
    ]
    try:
        yield GoldenTraceEngine(game=game)
    finally:
        pygame.event.clear()
        # The event managers and the scene block and allow event types: put them back
        for event_type, was_blocked in enumerate(blocked_before):
            if was_blocked:
                pygame.event.set_blocked(event_type)
            else:
                pygame.event.set_allowed(event_type)


@pytest.fixture
def engine(mocker):
    """Construct a real engine for RecordingScene, leaving pygame as the test found it.

    Yields:
        GoldenTraceEngine: The engine, constructed (not started).

    """
    yield from constructed_engine(mocker=mocker, game=RecordingScene)


@pytest.fixture
def native_window_messages_engine(mocker):
    """Construct a real engine for a game that opts in to SYSWMEVENT.

    Yields:
        GoldenTraceEngine: The engine, constructed (not started).

    """
    yield from constructed_engine(mocker=mocker, game=NativeWindowMessagesScene)


@pytest.fixture
def midi_engine(mocker):
    """Construct a real engine for a game with MIDI handlers.

    Yields:
        GoldenTraceEngine: The engine, constructed (not started).

    """
    yield from constructed_engine(mocker=mocker, game=MidiRecordingScene)


@pytest.fixture
def environment_engine(mocker):
    """Construct a real engine for a game with the display, clipboard, locale and keymap hooks.

    Yields:
        GoldenTraceEngine: The engine, constructed (not started).

    """
    yield from constructed_engine(mocker=mocker, game=EnvironmentRecordingScene)


@pytest.fixture
def quiet_engine(mocker):
    """Construct a real engine, failing on unhandled events, for a game with no handlers.

    Yields:
        GoldenTraceEngine: The engine, constructed (not started).

    """
    yield from constructed_engine(
        mocker=mocker, game=QuietScene, arguments=('--no-unhandled-events',)
    )


@pytest.fixture
def scene(engine):
    """Start the engine's event managers with RecordingScene active, as start() does.

    Returns:
        RecordingScene: The active game scene.

    """
    # Hardware: one joystick attached (a stand-in, through the devices door)
    install_stand_in_devices(descriptors=[STAND_IN_JOYSTICK])
    engine.install_game(scene_class=RecordingScene)
    pygame.event.clear()
    return engine.scene_manager.active_scene


def process_posted(engine, posted_events: list[pygame.event.Event]) -> bool:
    """Post events to SDL's queue and let the engine pump and process them.

    Returns:
        bool: What process_events returned (True: every event was handled).

    """
    for event in posted_events:
        post_input_event(event)
    return engine.process_events()


# One event of each family the engine builds an event manager for, by the manager's attribute:
# the invariant below hands each to the engine's handler for its type and expects that manager to
# receive it. A manager the engine builds that is missing here fails the invariant, so a new one
# gets an entry. The joystick and controller events name the stand-in joystick (an unmapped one,
# whose joystick events are dispatched; a remap is a device event, never gated by layer).
MANAGER_FAMILY_EVENTS: dict[str, pygame.event.Event] = {
    'app_manager': pygame.event.Event(pygame.APP_LOWMEMORY),
    'audio_manager': pygame.event.Event(pygame.AUDIODEVICEADDED, which=0, iscapture=0),
    'controller_manager': pygame.event.Event(
        pygame.CONTROLLERDEVICEREMAPPED, instance_id=JOYSTICK_INSTANCE_ID
    ),
    'drop_manager': pygame.event.Event(pygame.DROPBEGIN),
    'game_manager': pygame.event.Event(events.FPSEVENT, fps=60.0),
    'joystick_manager': pygame.event.Event(
        pygame.JOYBUTTONDOWN, button=0, instance_id=JOYSTICK_INSTANCE_ID
    ),
    'keyboard_manager': pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a, mod=0, unicode='a'),
    'midi_manager': pygame.event.Event(pygame.MIDIIN, device_id=1, status=144, data1=60, data2=127),
    'mouse_manager': pygame.event.Event(pygame.MOUSEMOTION, pos=(1, 1), rel=(1, 1), buttons=()),
    'touch_manager': pygame.event.Event(pygame.FINGERDOWN, touch_id=0, finger_id=0, x=0.5, y=0.5),
    'window_manager': pygame.event.Event(pygame.WINDOWSHOWN),
}


def built_event_manager_names(engine: GameEngine) -> set[str]:
    """Return the attribute names of the event managers the engine built.

    Returns:
        set[str]: Each attribute holding an ``*EventManager`` (the font manager is no event
        manager, and the scene manager routes rather than receives).

    """
    return {
        name
        for name, value in vars(engine).items()
        if type(value).__name__.endswith('EventManager')
    }


class TestEngineEventSystem:
    """Test GameEngine event system functionality."""

    def test_game_engine_event_handlers_registration(self, engine):
        """Construction maps every event category to the engine's processing method."""
        assert isinstance(engine.EVENT_HANDLERS, dict)
        expected_handlers = {
            pygame.KEYDOWN: engine.process_keyboard_event,
            pygame.KEYUP: engine.process_keyboard_event,
            pygame.MOUSEBUTTONDOWN: engine.process_mouse_event,
            pygame.MOUSEMOTION: engine.process_mouse_event,
            pygame.JOYBUTTONDOWN: engine.process_joystick_event,
            pygame.ACTIVEEVENT: engine.process_game_event,
            pygame.QUIT: engine.process_game_event,
            events.FPSEVENT: engine.process_game_event,
        }
        for event_type, processing_method in expected_handlers.items():
            assert engine.EVENT_HANDLERS[event_type] == processing_method
        for event_type in [*events.KEYBOARD_EVENTS, *events.MOUSE_EVENTS, *events.JOYSTICK_EVENTS]:
            assert event_type in engine.EVENT_HANDLERS

    def test_game_engine_event_processing(self, engine, scene):
        """Posted events of every input kind reach the active scene, in order, all handled."""
        handled = process_posted(
            engine,
            [
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, mod=0, unicode=' '),
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 100)),
                pygame.event.Event(
                    pygame.JOYBUTTONDOWN, button=0, instance_id=JOYSTICK_INSTANCE_ID
                ),
            ],
        )

        assert handled is True
        assert scene.received_handler_names() == [
            'on_key_down_event',
            'on_mouse_button_down_event',
            'on_joy_button_down_event',
        ]

    def test_an_empty_batch_is_not_reported_as_handled(self, engine, scene):
        """With nothing queued, process_events reports nothing handled."""
        assert process_posted(engine, []) is False
        assert scene.received == []

    def test_game_engine_quit_event_handling(self, engine, scene):
        """A QUIT event asks the scene manager to stop the game loop."""
        assert engine.scene_manager.quit_requested is False

        handled = process_posted(engine, [pygame.event.Event(pygame.QUIT)])

        assert handled is True
        assert engine.scene_manager.quit_requested is True

    def test_game_engine_quit_key_handling(self, engine, scene):
        """Q with no focused sprite asks the scene manager to stop, through handle_event."""
        engine.handle_event(KeyEvent(type=pygame.KEYDOWN, key=pygame.K_q, mod=0))

        assert engine.scene_manager.quit_requested is True
        assert scene.received == []

    def test_game_engine_keyboard_event_handling(self, engine, scene):
        """KEYDOWN and KEYUP reach the scene's key handlers with their key."""
        process_posted(
            engine,
            [
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, mod=0, unicode=' '),
                pygame.event.Event(pygame.KEYUP, key=pygame.K_SPACE, mod=0, unicode=' '),
            ],
        )

        assert scene.received_handler_names() == ['on_key_down_event', 'on_key_up_event']
        assert [event.key for _, event in scene.received] == [pygame.K_SPACE, pygame.K_SPACE]

    def test_game_engine_mouse_event_handling(self, engine, scene):
        """Mouse button and motion events reach the scene with their positions."""
        process_posted(
            engine,
            [
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 100)),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(100, 100)),
                pygame.event.Event(
                    pygame.MOUSEMOTION, pos=(105, 105), rel=(5, 5), buttons=(0, 0, 0)
                ),
            ],
        )

        assert scene.received_handler_names() == [
            'on_mouse_button_down_event',
            'on_mouse_button_up_event',
            'on_mouse_motion_event',
        ]
        assert [event.pos for _, event in scene.received] == [(100, 100), (100, 100), (105, 105)]
        assert scene.received[2][1].rel == (5, 5)

    def test_game_engine_joystick_event_handling(self, engine, scene):
        """Joystick events reach the scene through the joystick's proxy, with their values."""
        joystick_events = [
            pygame.event.Event(pygame.JOYBUTTONDOWN, button=0, instance_id=JOYSTICK_INSTANCE_ID),
            pygame.event.Event(pygame.JOYBUTTONUP, button=0, instance_id=JOYSTICK_INSTANCE_ID),
            pygame.event.Event(
                pygame.JOYAXISMOTION, axis=0, value=0.5, instance_id=JOYSTICK_INSTANCE_ID
            ),
            pygame.event.Event(
                pygame.JOYHATMOTION, hat=0, value=(1, 0), instance_id=JOYSTICK_INSTANCE_ID
            ),
            pygame.event.Event(
                pygame.JOYBALLMOTION, ball=0, rel=(5, 5), instance_id=JOYSTICK_INSTANCE_ID
            ),
        ]

        handled = process_posted(engine, joystick_events)

        assert handled is True
        assert scene.received_handler_names() == [
            'on_joy_button_down_event',
            'on_joy_button_up_event',
            'on_joy_axis_motion_event',
            'on_joy_hat_motion_event',
            'on_joy_ball_motion_event',
        ]
        received = [event for _, event in scene.received]
        assert received[2].value == pytest.approx(0.5)
        assert received[3].value == (1, 0)
        assert received[4].rel == (5, 5)

    def test_game_engine_active_event_handling(self, engine, scene):
        """ACTIVEEVENT reaches the scene with its gain and state."""
        process_posted(engine, [pygame.event.Event(pygame.ACTIVEEVENT, gain=1, state=1)])

        assert scene.received_handler_names() == ['on_active_event']
        _, active_event = scene.received[0]
        assert (active_event.gain, active_event.state) == (1, 1)

    def test_text_events_reach_the_scenes_text_handlers(self, engine, scene):
        """TEXTINPUT and TEXTEDITING reach on_text_input/editing_event (BUGS.md #200 item 1).

        They went to process_unimplemented_event, so the scene's text handlers were never called.
        """
        handled = process_posted(
            engine,
            [
                pygame.event.Event(pygame.TEXTEDITING, text='ka', start=0, length=2),
                pygame.event.Event(pygame.TEXTINPUT, text='a'),
            ],
        )

        assert handled is True
        assert scene.received_handler_names() == ['on_text_editing_event', 'on_text_input_event']
        assert [event.text for _, event in scene.received] == ['ka', 'a']
        assert pygame.TEXTINPUT not in engine.unhandled_events

    def test_window_take_focus_reaches_the_scenes_handler(self, engine, scene):
        """WINDOWTAKEFOCUS reaches on_window_take_focus_event (BUGS.md #200 item 1)."""
        handled = process_posted(engine, [pygame.event.Event(pygame.WINDOWTAKEFOCUS)])

        assert handled is True
        assert scene.received_handler_names() == ['on_window_take_focus_event']

    def test_the_display_clipboard_locale_and_keymap_events_reach_the_scenes_handlers(
        self, environment_engine
    ):
        """WINDOWDISPLAYCHANGED, CLIPBOARDUPDATE, LOCALECHANGED and KEYMAPCHANGED reach the scene.

        Each was declined by the engine (counted as unhandled, never delivered), so a game could
        not learn that its window moved to another display, the clipboard or the locale changed,
        or the keyboard layout changed (the 2026-12-13 pygame event audit, gaps 1, 3 and 5).
        """
        environment_engine.install_game(scene_class=EnvironmentRecordingScene)
        pygame.event.clear()
        scene = environment_engine.scene_manager.active_scene

        handled = process_posted(
            environment_engine,
            [
                pygame.event.Event(pygame.WINDOWDISPLAYCHANGED, display_index=1, window=None),
                pygame.event.Event(pygame.CLIPBOARDUPDATE),
                pygame.event.Event(pygame.LOCALECHANGED),
                pygame.event.Event(pygame.KEYMAPCHANGED),
            ],
        )

        assert handled is True
        assert scene.received_handler_names() == [
            'on_window_display_changed_event',
            'on_clipboard_update_event',
            'on_locale_changed_event',
            'on_keymap_changed_event',
        ]
        display_changed = scene.received[0][1]
        assert isinstance(display_changed, events.WindowDisplayChangedEvent)
        assert display_changed.display_index == 1
        assert not set(environment_engine.unhandled_events) & {
            pygame.WINDOWDISPLAYCHANGED,
            pygame.CLIPBOARDUPDATE,
            pygame.LOCALECHANGED,
            pygame.KEYMAPCHANGED,
        }

    def test_a_game_without_those_handlers_takes_them_silently(self, quiet_engine):
        """A game that defines none of the four hooks gets Scene's own, which never raise.

        As for the window events and USEREVENT: these arrive whatever the game does (the player
        copies text in another program, drags the window to another monitor), so under
        ``--no-unhandled-events`` a game that ignores them must not fail.
        """
        assert quiet_engine.options['no_unhandled_events'] is True
        quiet_engine.install_game(scene_class=QuietScene)
        pygame.event.clear()

        handled = process_posted(
            quiet_engine,
            [
                pygame.event.Event(pygame.WINDOWDISPLAYCHANGED, display_index=0, window=None),
                pygame.event.Event(pygame.CLIPBOARDUPDATE),
                pygame.event.Event(pygame.LOCALECHANGED),
                pygame.event.Event(pygame.KEYMAPCHANGED),
            ],
        )

        assert handled is True

    def test_midi_events_reach_the_scenes_midi_handlers(self, midi_engine):
        """MIDIIN and MIDIOUT reach on_midi_in/out_event through the MIDI manager.

        They went to SceneManager.handle_event, which ignores them, and counted as handled
        (bugs/2026-11-22-midi-events-skip-the-midi-manager.md).
        """
        midi_engine.install_game(scene_class=MidiRecordingScene)
        pygame.event.clear()
        scene = midi_engine.scene_manager.active_scene

        handled = process_posted(
            midi_engine,
            [
                pygame.event.Event(pygame.MIDIIN, device_id=1, status=144, data1=60, data2=127),
                pygame.event.Event(pygame.MIDIOUT, device_id=2, status=128, data1=60, data2=0),
            ],
        )

        assert handled is True
        assert scene.received_handler_names() == ['on_midi_in_event', 'on_midi_out_event']
        assert [(event.device_id, event.status, event.data1) for _, event in scene.received] == [
            (1, 144, 60),
            (2, 128, 60),
        ]

    def test_every_event_manager_the_engine_builds_is_the_one_its_events_go_through(
        self, engine, scene, mocker
    ):
        """Each family's event reaches the manager the engine built for it, and counts handled.

        The class of bugs/2026-11-22-midi-events-skip-the-midi-manager.md: the MIDI manager was
        built but its events went around it, so its handlers never ran. Each manager is stood in
        for by a recording double after it is built: the engine's handler for the family must
        read the manager it built, and hand it the event.
        """
        assert built_event_manager_names(engine) == set(MANAGER_FAMILY_EVENTS)
        for manager_name, pygame_event in MANAGER_FAMILY_EVENTS.items():
            recording_manager = mocker.Mock()
            mocker.patch.object(engine, manager_name, recording_manager)
            event = HashableEvent.from_pygame(pygame_event)

            handled = engine.event_handlers[event.type](event)

            assert handled is True, manager_name
            received = [call.args for call in recording_manager.method_calls]
            assert received == [(event,)], manager_name

    def test_game_engine_user_event_handling(self, engine, scene):
        """FPSEVENT, a registered GAMEEVENT and MENUEVENT reach their handlers."""
        game_events_received: list[HashableEvent] = []
        engine.register_game_event(
            event_type=TEST_GAME_EVENT_SUBTYPE, callback=game_events_received.append
        )

        process_posted(
            engine,
            [
                pygame.event.Event(events.FPSEVENT, fps=60.0),
                pygame.event.Event(events.GAMEEVENT, subtype=TEST_GAME_EVENT_SUBTYPE),
                pygame.event.Event(events.MENUEVENT, menu='File'),
            ],
        )

        assert scene.received_handler_names() == ['on_fps_event', 'on_menu_item_event']
        assert scene.received[0][1].fps == pytest.approx(60.0)
        assert scene.received[1][1].menu == 'File'
        assert [event.subtype for event in game_events_received] == [TEST_GAME_EVENT_SUBTYPE]

    def test_game_engine_sys_wm_event_handling(self, native_window_messages_engine):
        """A game that opts in gets SYSWMEVENT in on_sys_wm_event, a plain HashableEvent."""
        native_window_messages_engine.install_game(scene_class=NativeWindowMessagesScene)
        pygame.event.clear()
        scene = native_window_messages_engine.scene_manager.active_scene

        process_posted(
            native_window_messages_engine,
            [pygame.event.Event(pygame.SYSWMEVENT, msg='test_message')],
        )

        assert scene.received_handler_names() == ['on_sys_wm_event']
        assert scene.received[0][1].msg == 'test_message'
        assert type(scene.received[0][1]) is HashableEvent


class TestAPlainSceneWithUnhandledEventsRaising:
    """Scene's defaults under ``--no-unhandled-events``: what a game may ignore, and what not.

    bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md.
    """

    @pytest.mark.draws_frames
    def test_a_run_survives_its_start_a_key_and_the_focus_changing(self, mocker):
        """A game with no handler runs from start() to its own end through every one of them."""
        # GameEngine._shutdown quits pygame; later tests on this worker still need it
        mocker.patch.object(pygame, 'quit')
        mocker.patch.object(pygame.display, 'quit')
        with contextlib.closing(
            constructed_engine(
                mocker=mocker, game=QuietRunScene, arguments=('--no-unhandled-events',)
            )
        ) as engine_construction:
            engine = next(engine_construction)
            assert engine.options['no_unhandled_events'] is True

            engine.start()

            game = engine.running_game.instance
            assert isinstance(game, QuietRunScene)
            assert game.events_posted == len(KEY_AND_FOCUS_EVENTS)

    @pytest.mark.parametrize(
        'posted_event',
        KEY_AND_FOCUS_EVENTS,
        ids=[
            f'{index}-{pygame.event.event_name(event.type)}'
            for index, event in enumerate(KEY_AND_FOCUS_EVENTS)
        ],
    )
    def test_a_key_or_focus_event_it_does_not_handle_is_taken_silently(
        self, quiet_engine, posted_event
    ):
        """Each of them alone: handled by Scene's default, none raises."""
        quiet_engine.install_game(scene_class=QuietScene)
        pygame.event.clear()

        assert process_posted(quiet_engine, [posted_event]) is True

    def test_mouse_motion_it_does_not_handle_still_raises(self, quiet_engine, mocker):
        """The safety net stays for the mouse: a game that ignores it may have a real gap."""
        quiet_engine.install_game(scene_class=QuietScene)
        pygame.event.clear()
        # Silence the expected error log
        mocker.patch('glitchygames.events.base.LOG.error')

        with pytest.raises(events.UnhandledEventError, match='MouseMotion'):
            process_posted(
                quiet_engine,
                [pygame.event.Event(pygame.MOUSEMOTION, pos=(5, 5), rel=(1, 1), buttons=(0, 0, 0))],
            )

    def test_a_game_that_defines_the_chord_handlers_receives_the_key_and_the_held_keys(
        self, mocker
    ):
        """Scene's defaults stand in only where a game defines nothing."""
        with contextlib.closing(
            constructed_engine(
                mocker=mocker, game=ChordRecordingScene, arguments=('--no-unhandled-events',)
            )
        ) as engine_construction:
            engine = next(engine_construction)
            engine.install_game(scene_class=ChordRecordingScene)
            pygame.event.clear()
            scene = engine.scene_manager.active_scene
            assert isinstance(scene, ChordRecordingScene)

            process_posted(
                engine,
                [
                    pygame.event.Event(event_type, key=key, mod=0, unicode='', scancode=0)
                    for event_type, key in (
                        (pygame.KEYDOWN, pygame.K_LCTRL),
                        (pygame.KEYDOWN, pygame.K_z),
                        (pygame.KEYUP, pygame.K_z),
                        (pygame.KEYUP, pygame.K_LCTRL),
                    )
                ],
            )

            assert scene.chords == [
                ('down', pygame.K_LCTRL, [pygame.K_LCTRL]),
                ('down', pygame.K_z, [pygame.K_LCTRL, pygame.K_z]),
                ('up', pygame.K_z, [pygame.K_LCTRL]),
                ('up', pygame.K_LCTRL, []),
            ]


class ReleaseCountingSprite(Sprite):
    """A widget that counts the releases it gets: from the generic handler, and a button's own."""

    def __init__(self, *, x: int, groups) -> None:
        """Stand at the top of the scene, with no release counted."""
        super().__init__(x=x, y=0, width=20, height=20, groups=groups)
        self.releases: list[HashableEvent] = []
        self.own_releases: list[HashableEvent] = []
        # Run as a button's own release arrives, as a button widget runs its callback
        self.on_its_own_release: Callable[[], None] | None = None

    @override
    def on_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        self.releases.append(event)

    @override
    def on_left_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        self._take_its_own_release(event)

    @override
    def on_middle_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        self._take_its_own_release(event)

    @override
    def on_right_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        self._take_its_own_release(event)

    def _take_its_own_release(self, event: MouseButtonEvent) -> None:
        self.own_releases.append(event)
        if self.on_its_own_release is not None:
            self.on_its_own_release()


class TwoWidgetScene(Scene):
    """A plain scene, with two widgets side by side at its top and no event handler."""

    NAME = 'TwoWidgetScene'
    VERSION = '1.0'

    @override
    def setup(self) -> None:
        super().setup()
        self.first = ReleaseCountingSprite(x=0, groups=self.all_sprites)
        self.second = ReleaseCountingSprite(x=100, groups=self.all_sprites)


class ReleaseOverridingScene(TwoWidgetScene):
    """The same scene, noting each release itself and then calling Scene's handler."""

    NAME = 'ReleaseOverridingScene'

    @override
    def setup(self) -> None:
        super().setup()
        self.releases_noted = 0

    @override
    def on_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        self.releases_noted += 1
        super().on_mouse_button_up_event(event)


class LeftReleaseOverridingScene(TwoWidgetScene):
    """The same scene, opening a widget where the left button is let go, after Scene's handler."""

    NAME = 'LeftReleaseOverridingScene'

    @override
    def setup(self) -> None:
        super().setup()
        self.opened: list[ReleaseCountingSprite] = []

    @override
    def on_left_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        super().on_left_mouse_button_up_event(event)
        self.opened.append(ReleaseCountingSprite(x=event.pos[0], groups=self.all_sprites))


class PressOverridingScene(TwoWidgetScene):
    """The same scene, handing every press to the sprites under it itself, not through Scene's."""

    NAME = 'PressOverridingScene'

    @override
    def on_mouse_button_down_event(self, event: MouseButtonEvent) -> None:
        for sprite in self.sprites_at_position(pos=event.pos):
            sprite.on_mouse_button_down_event(event)


FIRST_WIDGET = (5, 5)
SECOND_WIDGET = (105, 5)
NO_WIDGET = (60, 60)
# Over no widget, at their height: a widget opened here is under the pointer
BETWEEN_THE_WIDGETS = (60, 5)


def _mouse_button(
    event_type: int, *, pos: tuple[int, int], button: int = pygame.BUTTON_LEFT
) -> pygame.event.Event:
    return pygame.event.Event(event_type, pos=pos, button=button)


class TestAPlainSceneHandsOverAMouseRelease:
    """Scene hands a release to the sprites under it, once, and reports one over nothing.

    bugs/2026-12-16-a-plain-scene-raises-on-a-release-its-widget-took.md.
    """

    @staticmethod
    def _open(engine, scene_class):
        """Make the scene the running game, with the flag on.

        Returns:
            The scene.

        """
        engine.install_game(scene_class=scene_class)
        pygame.event.clear()
        scene = engine.scene_manager.active_scene
        assert isinstance(scene, scene_class)
        assert engine.options['no_unhandled_events'] is True
        return scene

    @pytest.mark.parametrize('scene_class', [TwoWidgetScene, ReleaseOverridingScene])
    def test_a_clicked_widget_gets_its_release_exactly_once(self, quiet_engine, scene_class):
        """Also when the scene overrides the handler and calls Scene's: no second delivery."""
        scene = self._open(quiet_engine, scene_class)

        process_posted(
            quiet_engine,
            [
                _mouse_button(pygame.MOUSEBUTTONDOWN, pos=FIRST_WIDGET),
                _mouse_button(pygame.MOUSEBUTTONUP, pos=FIRST_WIDGET),
            ],
        )

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)
        assert (len(scene.second.releases), len(scene.second.own_releases)) == (0, 0)
        if isinstance(scene, ReleaseOverridingScene):
            assert scene.releases_noted == 1

    def test_a_release_over_another_widget_goes_to_the_pressed_one_only(self, quiet_engine):
        """Pressed on the first, let go on the second: the first gets it once (pointer capture).

        bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md.
        """
        scene = self._open(quiet_engine, TwoWidgetScene)

        process_posted(
            quiet_engine,
            [
                _mouse_button(pygame.MOUSEBUTTONDOWN, pos=FIRST_WIDGET),
                _mouse_button(pygame.MOUSEBUTTONUP, pos=SECOND_WIDGET),
            ],
        )

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)
        assert (len(scene.second.releases), len(scene.second.own_releases)) == (0, 0)

    def test_a_widget_that_leaves_on_its_release_has_still_taken_it(self, quiet_engine):
        """A button that removes itself as it is let go: nothing is under the release by then."""
        scene = self._open(quiet_engine, TwoWidgetScene)
        scene.first.on_its_own_release = scene.first.kill

        process_posted(
            quiet_engine,
            [
                _mouse_button(pygame.MOUSEBUTTONDOWN, pos=FIRST_WIDGET),
                _mouse_button(pygame.MOUSEBUTTONUP, pos=FIRST_WIDGET),
            ],
        )

        assert scene.first not in scene.all_sprites
        assert len(scene.first.own_releases) == 1

    @staticmethod
    def _click(engine, *, pos, button=pygame.BUTTON_LEFT):
        """Press and let go a button at one place."""
        process_posted(
            engine,
            [
                _mouse_button(pygame.MOUSEBUTTONDOWN, pos=pos, button=button),
                _mouse_button(pygame.MOUSEBUTTONUP, pos=pos, button=button),
            ],
        )

    @pytest.mark.parametrize(
        'button',
        [pygame.BUTTON_LEFT, pygame.BUTTON_MIDDLE, pygame.BUTTON_RIGHT],
        ids=['left', 'middle', 'right'],
    )
    @pytest.mark.parametrize('scene_class', [TwoWidgetScene, ReleaseOverridingScene])
    def test_a_widget_the_click_opens_does_not_get_its_release(
        self, quiet_engine, scene_class, button
    ):
        """A button opens a widget under the pointer: it never saw the press, so no release."""
        scene = self._open(quiet_engine, scene_class)
        opened = []
        scene.first.on_its_own_release = lambda: opened.append(
            ReleaseCountingSprite(x=0, groups=scene.all_sprites)
        )

        self._click(quiet_engine, pos=FIRST_WIDGET, button=button)

        assert [(len(widget.releases), len(widget.own_releases)) for widget in opened] == [(0, 0)]
        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)

    def test_an_input_dialog_the_click_opens_keeps_the_keyboard(self, quiet_engine):
        """Its box is active when it opens, and stays so: a release beside the box ends that."""
        scene = self._open(quiet_engine, TwoWidgetScene)
        opened = []

        def open_the_dialog() -> None:
            dialog = InputDialog(x=0, y=0, width=200, height=160, groups=scene.all_sprites)
            dialog.input_box.activate()
            opened.append(dialog)

        scene.first.on_its_own_release = open_the_dialog

        self._click(quiet_engine, pos=FIRST_WIDGET)

        assert [dialog.input_box.is_active for dialog in opened] == [True]
        opened[0].input_box.deactivate()

    def test_a_button_that_opens_a_widget_and_leaves_has_taken_the_release(self, quiet_engine):
        """The button is gone and the new widget gets nothing: the release is still not reported."""
        scene = self._open(quiet_engine, TwoWidgetScene)
        opened = []

        def open_a_widget_and_leave() -> None:
            opened.append(ReleaseCountingSprite(x=0, groups=scene.all_sprites))
            scene.first.kill()

        scene.first.on_its_own_release = open_a_widget_and_leave

        self._click(quiet_engine, pos=FIRST_WIDGET)

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (0, 1)
        assert [len(widget.releases) for widget in opened] == [0]

    def test_overlapping_widgets_get_the_release_once_each(self, quiet_engine):
        """Also when one of them leaves as it takes it: the other still gets both its calls."""
        scene = self._open(quiet_engine, TwoWidgetScene)
        over_the_first = ReleaseCountingSprite(x=0, groups=scene.all_sprites)
        over_the_first.on_its_own_release = over_the_first.kill

        self._click(quiet_engine, pos=FIRST_WIDGET)

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)
        assert (len(over_the_first.releases), len(over_the_first.own_releases)) == (0, 1)

    def test_a_widget_that_moves_as_it_takes_the_release_gets_both_calls(self, quiet_engine):
        """It swaps places with another as it takes it: the release stays the first one's."""
        scene = self._open(quiet_engine, TwoWidgetScene)

        def swap_places() -> None:
            scene.first.rect.x, scene.second.rect.x = scene.second.rect.x, scene.first.rect.x

        scene.first.on_its_own_release = swap_places

        self._click(quiet_engine, pos=FIRST_WIDGET)

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)
        assert (len(scene.second.releases), len(scene.second.own_releases)) == (0, 0)

    def test_a_scene_that_opens_a_widget_on_the_left_release(self, quiet_engine, mocker):
        """After Scene's own handler: the new widget gets nothing, over a widget or not."""
        scene = self._open(quiet_engine, LeftReleaseOverridingScene)

        self._click(quiet_engine, pos=FIRST_WIDGET)

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)
        assert [len(widget.releases) for widget in scene.opened] == [0]

        # Silence the expected error log
        mocker.patch('glitchygames.events.base.LOG.error')
        with pytest.raises(events.UnhandledEventError, match='MouseButtonUp'):
            self._click(quiet_engine, pos=BETWEEN_THE_WIDGETS)

        assert [len(widget.releases) for widget in scene.opened] == [0, 0]

    def test_a_scene_that_keeps_the_left_release_still_hands_over_the_generic_one(
        self, quiet_engine, mocker
    ):
        """Scene's left handler never ran, so its generic one finds the widget by itself."""
        scene = self._open(quiet_engine, TwoWidgetScene)
        mocker.patch.object(scene, 'on_left_mouse_button_up_event')

        self._click(quiet_engine, pos=FIRST_WIDGET)
        self._click(quiet_engine, pos=SECOND_WIDGET)

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 0)
        assert (len(scene.second.releases), len(scene.second.own_releases)) == (1, 0)

    def test_a_release_kept_from_the_generic_handler_does_not_steer_the_next_one(
        self, quiet_engine
    ):
        """Scene's left handler saw a release its generic one never got: the next is its own."""
        scene = self._open(quiet_engine, TwoWidgetScene)
        # Both presses reached the scene, as the scene manager notes them: a lone release reaches
        # no sprite (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
        scene.record_mouse_press(button=1)
        scene.record_mouse_press(button=6)

        scene.on_left_mouse_button_up_event(
            MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=FIRST_WIDGET, button=1)
        )
        scene.on_mouse_button_up_event(
            MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=SECOND_WIDGET, button=6)
        )

        assert (len(scene.first.releases), len(scene.second.releases)) == (0, 1)

    def test_each_click_is_handed_over_anew(self, quiet_engine):
        """The widget a click opened gets the next click there, with the widget under it."""
        scene = self._open(quiet_engine, TwoWidgetScene)
        opened = []

        def open_a_widget_once() -> None:
            scene.first.on_its_own_release = None
            opened.append(ReleaseCountingSprite(x=0, groups=scene.all_sprites))

        scene.first.on_its_own_release = open_a_widget_once

        self._click(quiet_engine, pos=FIRST_WIDGET)
        self._click(quiet_engine, pos=FIRST_WIDGET)

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (2, 2)
        assert [(len(widget.releases), len(widget.own_releases)) for widget in opened] == [(1, 1)]

    def test_a_release_over_a_sprite_with_no_handlers_skips_it(self, quiet_engine):
        """A plain pygame sprite, as a replay's ghost is, lies over the widget: only it is skipped.

        The middle button: ``Scene``'s handler for any button is the one under test, and the left
        button's own would call the plain sprite first.
        """
        scene = self._open(quiet_engine, TwoWidgetScene)
        plain_sprite = pygame.sprite.DirtySprite()
        plain_sprite.image = pygame.Surface((20, 20))
        plain_sprite.rect = pygame.Rect(0, 0, 20, 20)
        scene.all_sprites.add(plain_sprite)
        # Its press reached the scene, as the scene manager notes it: a lone release reaches no
        # sprite (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md)
        scene.record_mouse_press(button=2)

        scene.on_mouse_button_up_event(
            MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=FIRST_WIDGET, button=2)
        )

        assert len(scene.first.releases) == 1

    @pytest.mark.parametrize('scene_class', [TwoWidgetScene, ReleaseOverridingScene])
    def test_a_release_over_nothing_still_raises(self, quiet_engine, scene_class, mocker):
        """A release whose press went to no sprite, and that no sprite is under, is reported.

        One pressed on a widget goes to it (pointer capture,
        bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md).
        """
        self._open(quiet_engine, scene_class)
        # Silence the expected error log
        mocker.patch('glitchygames.events.base.LOG.error')

        with pytest.raises(events.UnhandledEventError, match='MouseButtonUp'):
            process_posted(
                quiet_engine,
                [
                    _mouse_button(pygame.MOUSEBUTTONDOWN, pos=NO_WIDGET),
                    _mouse_button(pygame.MOUSEBUTTONUP, pos=NO_WIDGET),
                ],
            )


class TestAMousePressTheSceneWasGiven:
    """The scene manager notes each press the scene got, and the scene forgets it when it is over.

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md, the review's round.
    """

    @pytest.mark.parametrize(
        'button',
        [pygame.BUTTON_LEFT, pygame.BUTTON_MIDDLE, pygame.BUTTON_RIGHT],
        ids=['left', 'middle', 'right'],
    )
    def test_a_widget_the_click_opens_gets_no_release_when_the_scene_hands_out_presses(
        self, quiet_engine, button
    ):
        """No press noted for the generic handler: it goes where the button's own half went.

        Not to the sprites under the release, which by then include the widget just opened
        (#407's protection, bugs/2026-12-16-a-plain-scene-raises-on-a-release-its-widget-took.md).
        """
        scene = TestAPlainSceneHandsOverAMouseRelease._open(quiet_engine, PressOverridingScene)
        opened = []
        scene.first.on_its_own_release = lambda: opened.append(
            ReleaseCountingSprite(x=0, groups=scene.all_sprites)
        )

        TestAPlainSceneHandsOverAMouseRelease._click(quiet_engine, pos=FIRST_WIDGET, button=button)

        assert [(len(widget.releases), len(widget.own_releases)) for widget in opened] == [(0, 0)]
        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)

    @staticmethod
    def _post_a_lone_release(engine, mocker, *, pos):
        """Let go of the left button with no press of it in the scene (one pressed before it).

        It goes nowhere, quietly: no sprite gets it, even over one, and nothing is reported or
        raised under --no-unhandled-events (the owner, 2026-12-17). Each caller checks the
        sprites.
        """
        error_log = mocker.patch('glitchygames.events.base.LOG.error')
        process_posted(engine, [_mouse_button(pygame.MOUSEBUTTONUP, pos=pos)])
        error_log.assert_not_called()

    def test_a_widget_gets_one_release_however_many_come(self, quiet_engine, mocker):
        """A second release with no press between (one pressed before the scene) is not its."""
        scene = TestAPlainSceneHandsOverAMouseRelease._open(quiet_engine, TwoWidgetScene)
        process_posted(
            quiet_engine,
            [
                _mouse_button(pygame.MOUSEBUTTONDOWN, pos=FIRST_WIDGET),
                _mouse_button(pygame.MOUSEBUTTONUP, pos=NO_WIDGET),
            ],
        )

        self._post_a_lone_release(quiet_engine, mocker, pos=SECOND_WIDGET)

        assert (len(scene.first.releases), len(scene.first.own_releases)) == (1, 1)
        assert (len(scene.second.releases), len(scene.second.own_releases)) == (0, 0)

    def test_a_scene_left_while_a_widget_was_held_does_not_keep_it(self, quiet_engine, mocker):
        """Pressed, left for a scene that gets the release, shown again: a release is not its."""
        scene = TestAPlainSceneHandsOverAMouseRelease._open(quiet_engine, TwoWidgetScene)
        held_widget = scene.first
        process_posted(quiet_engine, [_mouse_button(pygame.MOUSEBUTTONDOWN, pos=FIRST_WIDGET)])
        next_scene = TwoWidgetScene()
        quiet_engine.scene_manager.switch_to_scene(next_scene)
        self._post_a_lone_release(quiet_engine, mocker, pos=SECOND_WIDGET)
        quiet_engine.scene_manager.switch_to_scene(scene)

        self._post_a_lone_release(quiet_engine, mocker, pos=SECOND_WIDGET)

        assert held_widget in scene.all_sprites
        assert (len(held_widget.releases), len(held_widget.own_releases)) == (0, 0)
        assert (len(scene.second.releases), len(scene.second.own_releases)) == (0, 0)
        assert (len(next_scene.second.releases), len(next_scene.second.own_releases)) == (0, 0)


KEYBOARD_PORT = MidiPortInfo(interface='CoreMIDI', name='Keys', is_input=True, is_output=False)
NOTE_ON = [0x90, 60, 100, 0]


class TestRawDeviceEvents:
    """Raw device hot-plugs: Scene's defaults, a game's overrides, and the registry on a raise."""

    def test_a_game_without_device_handlers_takes_hot_plugs_silently(self, quiet_engine):
        """A pad unplugged, remapped and plugged in again reaches Scene's defaults: none raises.

        A hot-plug arrives whatever the game does, as an audio device does, so under
        ``--no-unhandled-events`` a game that ignores the raw device events must not fail; it
        learns of the devices through ``on_input_device_added`` / ``_removed``, which follow the
        registry (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
        """
        assert quiet_engine.options['no_unhandled_events'] is True
        install_stand_in_devices(descriptors=[STAND_IN_STICK, STAND_IN_PAD])
        quiet_engine.install_game(scene_class=QuietScene)
        pygame.event.clear()
        devices_at_the_start = {device.instance_id for device in quiet_engine.input_devices}
        if devices_at_the_start != {STAND_IN_STICK.instance_id, STAND_IN_PAD.instance_id}:
            pytest.fail(f'The stand-ins were not both opened: {devices_at_the_start}')

        handled = process_posted(
            quiet_engine,
            [
                *_hot_plug_removals(),
                pygame.event.Event(
                    pygame.CONTROLLERDEVICEREMAPPED, instance_id=STAND_IN_PAD.instance_id
                ),
            ],
        )
        devices_after_the_removals = {device.instance_id for device in quiet_engine.input_devices}
        handled_again = process_posted(quiet_engine, _hot_plug_additions())

        assert handled is True
        assert handled_again is True
        assert devices_after_the_removals == set()
        assert {device.instance_id for device in quiet_engine.input_devices} == (
            devices_at_the_start
        )

    def test_a_game_that_overrides_the_device_handlers_still_receives_them(self, mocker):
        """Scene's defaults stand in only where a game defines nothing: an override gets each."""
        for device_engine in constructed_engine(
            mocker=mocker, game=DeviceRecordingScene, arguments=('--no-unhandled-events',)
        ):
            install_stand_in_devices(descriptors=[STAND_IN_STICK, STAND_IN_PAD])
            device_engine.install_game(scene_class=DeviceRecordingScene)
            pygame.event.clear()
            scene = device_engine.scene_manager.active_scene
            assert isinstance(scene, DeviceRecordingScene)

            process_posted(
                device_engine,
                [
                    pygame.event.Event(
                        pygame.CONTROLLERDEVICEREMAPPED, instance_id=STAND_IN_PAD.instance_id
                    ),
                    *_hot_plug_removals(),
                ],
            )
            process_posted(device_engine, _hot_plug_additions())

            assert scene.received_handler_names() == [
                'on_controller_device_remapped_event',
                'on_joy_device_removed_event',
                'on_joy_device_removed_event',
                'on_controller_device_removed_event',
                'on_joy_device_added_event',
                'on_joy_device_added_event',
                'on_controller_device_added_event',
            ]

    @pytest.mark.parametrize(
        'device_event',
        [
            pytest.param(
                pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=STAND_IN_STICK.instance_id),
                id='joystick-removed',
            ),
            pytest.param(
                pygame.event.Event(
                    pygame.CONTROLLERDEVICEREMOVED, instance_id=STAND_IN_PAD.instance_id
                ),
                id='controller-removed',
            ),
        ],
    )
    def test_the_registry_follows_a_device_event_whose_scene_handler_raises(
        self, mocker, device_event
    ):
        """The managers and ``input_devices`` forget an unplugged device however its handler ends.

        The devices door forgets it before the scene's raw handler runs, so a raising handler
        must not leave the managers or the registry holding a device the door has dropped
        (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
        """
        for device_engine in constructed_engine(mocker=mocker, game=RaisingDeviceScene):
            install_stand_in_devices(descriptors=[STAND_IN_STICK, STAND_IN_PAD])
            device_engine.install_game(scene_class=RaisingDeviceScene)
            pygame.event.clear()
            scene = device_engine.scene_manager.active_scene
            assert isinstance(scene, RaisingDeviceScene)
            gone = device_event.instance_id

            with pytest.raises(DeviceHandlerError):
                process_posted(device_engine, [device_event])

            joysticks_held = set(device_engine.joystick_manager.joysticks)
            controllers_held = set(
                required(
                    device_engine.controller_manager, what='the controller manager'
                ).controllers
            )
            in_the_registry = {device.instance_id for device in device_engine.input_devices}
            if device_event.type == pygame.JOYDEVICEREMOVED:
                assert gone not in joysticks_held
                assert gone not in in_the_registry
            else:
                # A mapped pad stays on its joystick layer until that layer's own removal
                # (input_devices rule 3)
                assert gone not in controllers_held
            assert in_the_registry == joysticks_held | controllers_held

    @pytest.mark.parametrize(
        ('plugged_in', 'expected_joysticks', 'expected_controllers'),
        [
            pytest.param(
                _hot_plug_additions()[:1],
                {STAND_IN_STICK.instance_id},
                set(),
                id='joystick-added',
            ),
            pytest.param(
                _hot_plug_additions()[1:],
                {STAND_IN_PAD.instance_id},
                {STAND_IN_PAD.instance_id},
                id='controller-added',
            ),
        ],
    )
    def test_the_registry_follows_a_device_added_whose_scene_handler_raises(
        self, mocker, plugged_in, expected_joysticks, expected_controllers
    ):
        """``input_devices`` holds a plugged-in device however the scene's raw handler ends.

        The managers open the device before the scene's raw handler runs, so a raising handler
        must not leave the registry missing a device the managers hold
        (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
        """
        for device_engine in constructed_engine(mocker=mocker, game=RaisingDeviceScene):
            install_stand_in_devices(
                descriptors=[STAND_IN_STICK, STAND_IN_PAD], plugged_in_at_start=False
            )
            device_engine.install_game(scene_class=RaisingDeviceScene)
            pygame.event.clear()
            assert not list(device_engine.input_devices)

            for added in plugged_in:
                with pytest.raises(DeviceHandlerError):
                    process_posted(device_engine, [added])

            joysticks_held = set(device_engine.joystick_manager.joysticks)
            controllers_held = set(
                required(
                    device_engine.controller_manager, what='the controller manager'
                ).controllers
            )
            in_the_registry = {device.instance_id for device in device_engine.input_devices}
            assert (joysticks_held, controllers_held) == (expected_joysticks, expected_controllers)
            assert in_the_registry == joysticks_held | controllers_held


class TestMidiInputInTheFrame:
    """MIDI input arrives in the frame's event batch, like every other event."""

    @staticmethod
    def start_scene(midi_engine, *, port_count=4):
        """Install stand-in doors with input ports, open them all, and return (scene, doors)."""
        devices = install_stand_in_devices(descriptors=[], midi_ports=[KEYBOARD_PORT] * port_count)
        midi_engine.install_game(scene_class=MidiRecordingScene)
        pygame.event.clear()
        for port_id in range(port_count):
            devices.open_midi_input(port_id=port_id)
        return midi_engine.scene_manager.active_scene, devices

    def test_midi_input_reaches_the_scenes_handler_in_its_frame(self, midi_engine):
        """A queued note-on is one MidiEvent in on_midi_in_event, in the frame it was queued."""
        scene, devices = self.start_scene(midi_engine)
        devices.queue_midi_input(port_id=3, messages=[(NOTE_ON, 1234)])

        handled = midi_engine.process_events()

        assert handled is True
        assert scene.received_handler_names() == ['on_midi_in_event']
        event = scene.received[0][1]
        assert (event.status, event.data1, event.data2, event.data3) == (0x90, 60, 100, 0)
        assert (event.timestamp, event.vice_id) == (1234, 3)

    def test_a_burst_larger_than_one_read_arrives_whole_and_in_order(self, midi_engine):
        """More messages than one read takes all arrive, oldest first, in one frame."""
        scene, devices = self.start_scene(midi_engine)
        count = MIDI_READ_BATCH * 3 + 8
        devices.queue_midi_input(
            port_id=0, messages=[(NOTE_ON, timestamp) for timestamp in range(count)]
        )

        midi_engine.process_events()

        assert count == 200
        assert [event.timestamp for _, event in scene.received] == list(range(count))
        assert scene.received_handler_names() == ['on_midi_in_event'] * count

    @pytest.mark.expected_log(
        'ERROR', 'game.input.devices', 'MIDI input port 0 (Keys) failed and is no longer read'
    )
    def test_a_failing_midi_port_is_dropped_and_the_others_still_read(self, midi_engine, caplog):
        """A port raising a plain Exception (PortMidi's way) is logged once and then not read."""
        scene, devices = self.start_scene(midi_engine, port_count=2)
        devices.fail_midi_input(port_id=0)
        devices.queue_midi_input(port_id=0, messages=[(NOTE_ON, 1)])
        devices.queue_midi_input(port_id=1, messages=[(NOTE_ON, 2)])

        with caplog.at_level('ERROR', logger='game.input.devices'):
            midi_engine.process_events()
            devices.queue_midi_input(port_id=1, messages=[(NOTE_ON, 3)])
            midi_engine.process_events()

        assert [(event.vice_id, event.timestamp) for _, event in scene.received] == [(1, 2), (1, 3)]
        failures = [record.getMessage() for record in caplog.records if 'failed' in record.message]
        assert len(failures) == 1
        assert 'port 0 (Keys)' in failures[0]


class TestNativeWindowMessages:
    """SYSWMEVENT (the window system's raw messages) stays blocked unless the game opts in."""

    def test_blocked_by_default_even_after_something_allowed_it(self, mocker):
        """The engine's allow-all keeps SDL's default: no SYSWMEVENT for a game not asking."""
        pygame.event.set_allowed(pygame.SYSWMEVENT)
        engine_construction = constructed_engine(mocker=mocker, game=RecordingScene)
        engine = next(engine_construction)
        try:
            engine.install_game(scene_class=RecordingScene)
            pygame.event.clear()

            assert pygame.event.get_blocked(pygame.SYSWMEVENT) is True
            process_posted(engine, [pygame.event.Event(pygame.SYSWMEVENT, msg='dropped')])

            scene = engine.scene_manager.active_scene
            assert isinstance(scene, RecordingScene)
            assert scene.received == []
            # Every other type stays allowed
            assert pygame.event.get_blocked(pygame.ACTIVEEVENT) is False
        finally:
            engine_construction.close()
            pygame.event.set_blocked(pygame.SYSWMEVENT)

    def test_a_game_that_opts_in_is_allowed_them(self, native_window_messages_engine):
        """NATIVE_WINDOW_MESSAGES = True on the game unblocks SYSWMEVENT."""
        assert pygame.event.get_blocked(pygame.SYSWMEVENT) is False

    def test_the_opt_in_must_be_a_bool(self, mocker):
        """Anything but True or False is refused, naming the game."""
        # Made with type(): the class attribute is declared bool, and the engine must still
        # refuse a game that sets something else
        truthy_scene = type('TruthyScene', (RecordingScene,), {'NATIVE_WINDOW_MESSAGES': 'yes'})

        engine_construction = constructed_engine(mocker=mocker, game=truthy_scene)
        with pytest.raises(TypeError, match=r'TruthyScene\.NATIVE_WINDOW_MESSAGES must be a bool'):
            next(engine_construction)
        assert GameEngine.native_window_messages(game=NativeWindowMessagesScene()) is True

    def test_allowing_every_type_keeps_them_blocked_unless_asked(self):
        """allow_every_event_type unblocks every type, SYSWMEVENT only when asked."""
        pygame.event.set_blocked([pygame.KEYDOWN, pygame.SYSWMEVENT])
        try:
            events.allow_every_event_type(native_window_messages=False)
            assert pygame.event.get_blocked(pygame.KEYDOWN) is False
            assert pygame.event.get_blocked(pygame.SYSWMEVENT) is True

            events.allow_every_event_type(native_window_messages=True)
            assert pygame.event.get_blocked(pygame.SYSWMEVENT) is False
        finally:
            pygame.event.set_blocked(pygame.SYSWMEVENT)

    def test_setting_event_types_allowed_changes_sdl_outside_an_inner_context(self):
        """The default context allows and blocks at SDL, as pygame.event.set_allowed/blocked do."""
        try:
            events.set_event_types_allowed(event_types=pygame.MOUSEWHEEL, allowed=False)
            assert pygame.event.get_blocked(pygame.MOUSEWHEEL) is True

            events.set_event_types_allowed(event_types=[pygame.MOUSEWHEEL], allowed=True)
            assert pygame.event.get_blocked(pygame.MOUSEWHEEL) is False
        finally:
            pygame.event.set_allowed(pygame.MOUSEWHEEL)

    def test_setting_event_types_allowed_changes_nothing_in_an_inner_context(self):
        """Row S6: an inner context (one with a render target) never changes SDL's blocked set."""
        inner_context = EngineContext(name='inner')
        pygame.event.set_blocked(pygame.MOUSEWHEEL)
        try:
            with inner_context.active():
                set_render_target(surface=pygame.Surface((8, 8)))
                events.set_event_types_allowed(event_types=None, allowed=True)
                events.allow_every_event_type(native_window_messages=True)
                events.set_event_types_allowed(event_types=pygame.KEYDOWN, allowed=False)

            assert pygame.event.get_blocked(pygame.MOUSEWHEEL) is True
            assert pygame.event.get_blocked(pygame.SYSWMEVENT) is True
            assert pygame.event.get_blocked(pygame.KEYDOWN) is False
        finally:
            pygame.event.set_allowed(pygame.MOUSEWHEEL)

    def test_game_engine_event_manager_integration(self, engine, scene):
        """The engine's managers route to the scene manager, whose active scene is the game."""
        assert engine.running_game.instance is scene
        assert engine.game is type(scene)
        assert engine.scene_manager is SceneManager()
        assert engine.scene_manager.active_scene is scene
        for manager in (
            engine.keyboard_manager,
            engine.mouse_manager,
            engine.joystick_manager,
            engine.game_manager,
        ):
            assert manager.game is engine.scene_manager


class TestMidiPortOptions:
    """--midi-input and --midi-output name the ports the engine opens; none named, none asked."""

    def test_no_named_port_means_portmidi_is_never_initialized(self, mocker, midi_engine):
        """Default options: pygame.midi.init is never called and no MIDI answer is recorded."""
        initialize = mocker.patch('pygame.midi.init')

        midi_engine.install_game(scene_class=MidiRecordingScene)

        initialize.assert_not_called()
        assert midi_engine.midi_manager.ports == {}
        answers = active_sources().devices().take_enumeration_answers()
        assert [answer.call for answer in answers if 'midi' in answer.call] == []

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration midi_port_count(None) is not in the recording; answering 2',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration midi_port_info(0) is not in the recording',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration midi_port_info(1) is not in the recording',
    )
    def test_the_named_ports_open_through_the_engines_doors(self, mocker):
        """--midi-input Keys --midi-output Synth: one proxy each, answers recorded."""
        synth = MidiPortInfo(interface='CoreMIDI', name='Synth', is_input=False, is_output=True)
        engine_construction = constructed_engine(
            mocker=mocker,
            game=MidiRecordingScene,
            arguments=('--midi-input', 'Keys', '--midi-output', 'Synth'),
        )
        engine = next(engine_construction)
        try:
            devices = install_stand_in_devices(descriptors=[], midi_ports=[KEYBOARD_PORT, synth])
            engine.install_game(scene_class=MidiRecordingScene)

            assert engine.options['midi_input'] == ['Keys']
            assert engine.options['midi_output'] == ['Synth']
            assert list(engine.midi_manager.ports) == [('midi_input', 0), ('midi_output', 1)]
            calls = [answer.call for answer in devices.take_enumeration_answers()]
            assert 'open_midi_input' in calls
            assert 'open_midi_output' in calls
        finally:
            engine_construction.close()

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration midi_port_count(None) is not in the recording; answering 1',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration midi_port_info(0) is not in the recording',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.midi', "MIDI midi_input port 'Nope' is not present: skipped"
    )
    def test_a_port_that_is_not_there_does_not_stop_the_run(self, mocker, caplog):
        """A named port that is absent is logged and the engine still installs its game."""
        engine_construction = constructed_engine(
            mocker=mocker, game=MidiRecordingScene, arguments=('--midi-input', 'Nope')
        )
        engine = next(engine_construction)
        try:
            install_stand_in_devices(descriptors=[], midi_ports=[KEYBOARD_PORT])
            with caplog.at_level('WARNING', logger='game.midi'):
                engine.install_game(scene_class=MidiRecordingScene)

            assert engine.midi_manager.ports == {}
            assert 'Nope' in caplog.text
        finally:
            engine_construction.close()

    def test_a_real_teardown_closes_the_ports(self, mocker, midi_engine):
        """_shutdown reaches the live registry's close: deleting the call fails this test."""
        close = mocker.patch.object(LiveDeviceRegistry, 'close_midi_ports')
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')

        midi_engine._shutdown()

        close.assert_called_once_with()

    @pytest.mark.expected_log('ERROR', 'game.engine', 'Closing the MIDI ports failed')
    def test_a_failing_close_does_not_stop_the_teardown(self, mocker, midi_engine, caplog):
        """A close that raises is logged, and pygame still shuts down."""
        mocker.patch.object(
            LiveDeviceRegistry, 'close_midi_ports', side_effect=RuntimeError('quit failed')
        )
        mocker.patch('pygame.display.quit')
        pygame_quit = mocker.patch('pygame.quit')

        with caplog.at_level('ERROR', logger='game.engine'):
            midi_engine._shutdown()

        pygame_quit.assert_called_once_with()
        assert 'Closing the MIDI ports failed' in caplog.text

    def test_a_replay_has_no_live_ports_to_close(self, mocker, midi_engine):
        """A replay has no live doors: nothing is closed."""
        close = mocker.patch.object(LiveDeviceRegistry, 'close_midi_ports')
        midi_engine.live_sources = None

        midi_engine._close_midi_ports()

        close.assert_not_called()

    def test_stand_in_devices_have_no_port_to_close(self, mocker, midi_engine):
        """Live doors over stand-in devices hold no PortMidi port: nothing is closed."""
        close = mocker.patch.object(LiveDeviceRegistry, 'close_midi_ports')
        midi_engine.live_sources = StandInDeviceSources(
            registry=stand_in_registry(descriptors=[]), random_seed=1
        )

        midi_engine._close_midi_ports()

        close.assert_not_called()
