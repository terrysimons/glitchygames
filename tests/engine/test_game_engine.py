"""Tests for glitchygames/engine/game_engine.py.

Combined from test_engine_coverage.py, test_game_engine_coverage.py,
and test_engine_deeper_coverage.py.

Covers:
- initialize_arguments method
- the window size on Linux machines (the removed Raspberry Pi rule)
- initialize_system_icons method
- _resolve_scene_name_for_error method
- _shutdown method
- handle_event method
- initialize_display method
- print_system_info and print_game_info
- screen_width and screen_height properties
- process_*_event dispatcher methods (audio, app, controller, drop, touch, midi, etc.)
- process_window_event: dispatch table routing
- _build_window_event_dispatch: dispatch table construction
- process_game_event: FPSEVENT, GAMEEVENT, MENUEVENT, ACTIVEEVENT, USEREVENT, etc.
- process_unimplemented_event: first-time logging; SDL-only event types (JOYBATTERYUPDATED)
- process_events main loop
- post_game_event: posting a game event
- suppress_event: event suppression logging
- register_game_event: event registration
- missing_event: unimplemented method logging
- start: game start lifecycle with profiling and error handling
- initialize_icon: with Path, Surface, and None
- _initialize_event_managers: pygame-ce detection
- handle_event: key events with no scene / no active sprites
- set_cursor: with custom cursor and None (default cursor)
- process_events main loop with scene process_event bypass
- start() method paths
- teardown reports (sprite counts) and the timer closed at teardown
- quit_game class method
"""

import argparse
import dataclasses
import logging
import os
import platform
import re
import sys
from pathlib import Path
from typing import override

import pygame
import pytest

from glitchygames import events
from glitchygames import screen_fit as screen_fit_module
from glitchygames.argument_types import non_negative_int, non_negative_percent, unit_interval
from glitchygames.backgrounds import (
    BackgroundPattern,
    active_default_background_pattern,
    background_pattern_surface,
)
from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.checks import required
from glitchygames.engine import GameEngine, NoRunningEngineError, current_engine
from glitchygames.engine import game_engine as game_engine_module
from glitchygames.engine.game_engine import (
    NOT_ASKED_IN_A_BROWSER,
    pygame_needs_fastevents,
    scene_class_of,
)
from glitchygames.engine_context import EngineContext, current_context
from glitchygames.events import base as events_base
from glitchygames.events.controller import ControllerEventManager
from glitchygames.exit_codes import ExitCode
from glitchygames.input.devices import (
    CONTROLLER_COUNT_CALL,
    IS_CONTROLLER_CALL,
    JOYSTICK_COUNT_CALL,
    MIDI_INPUT_KIND,
    MIDI_OUTPUT_KIND,
    MIDI_PORT_COUNT_CALL,
    MIDI_PORT_INFO_CALL,
    EnumerationAnswer,
    MidiPortDescriptor,
    MidiPortInfo,
    ReplayDeviceRegistry,
    ReplayMidiInput,
    ReplayMidiOutput,
)
from glitchygames.input.input_devices import (
    DeviceLayer,
    InputMode,
    RecordedDevices,
    dispatched_layer,
    recorded_devices,
)
from glitchygames.live_sources import LiveSources
from glitchygames.performance import AdaptiveClamping
from glitchygames.recording import json_safe_value, post_input_event
from glitchygames.replay.driver import apply_recorded_screen_size
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.scene import SCENE_MANAGERS_SLOT
from glitchygames.screen_fit import FitScreen
from glitchygames.sources import (
    active_sources,
    advance_frame_clock,
    install_sources,
    reset_sources,
)
from tests.display_canvas import CANVAS_PATTERN, show_canvas_on_new_display
from tests.engine.test_screen_fit import skip_unless_on_a_driver_without_a_desktop
from tests.input.stand_in_devices import (
    STAND_IN_PAD,
    STAND_IN_STICK,
    install_stand_in_devices,
)
from tests.leaked_state_guard import environment_holds
from tests.replay.replay_helpers import tamper_first_sprite_rect
from tests.slow_window_manager import SlowWindowManager, install_window_manager
from tests.world.test_gameplay_replay import (
    press_keys_while_held,
    record_session,
    replay_session_with_arguments,
)
from tests.world.test_transition_input import running_game, step

# The command line every engine in this file starts from: the default display's size
ENGINE_TEST_ARGUMENTS = ('--resolution', '800x600', '--log-level', 'info')
# A custom event type no engine handler maps (pygame refuses types past NUMEVENTS)
UNMAPPED_EVENT_TYPE = pygame.NUMEVENTS - 1
# Another one, for tests that need two
OTHER_UNMAPPED_EVENT_TYPE = pygame.NUMEVENTS - 2
# What a mocked game class reads as a Scene subclass's class attributes, from Scene itself (a
# Mock's own attributes are Mocks, which the sound compile and the font plan would read as set):
# no sounds, no fonts, no screen font, the default catalog package
SCENE_CLASS_ATTRIBUTES: dict[str, object] = {
    'SOUNDS': (),
    'FONTS': (),
    'SCREEN_FONT': Scene.SCREEN_FONT,
    'FONT_CATALOG_PACKAGE': Scene.FONT_CATALOG_PACKAGE,
}
GAME_NAME = 'TestGame'
GAME_VERSION = '1.0'


class EngineTestGame(Scene):
    """A real game scene class for the engine to configure (the engine never builds it here)."""

    NAME = GAME_NAME
    VERSION = GAME_VERSION

    @classmethod
    def args(cls, parser: argparse._ArgumentGroup) -> argparse._ArgumentGroup:
        """Add the game's own command-line option, as a game does.

        Returns:
            The argument group.

        """
        parser.add_argument('--test-flag', action='store_true', help='a game option')
        return parser


class FittedGame(EngineTestGame):
    """A game whose default window is the largest 16:9 size that fits the screen."""

    DEFAULT_RESOLUTION = FitScreen(aspect=(16, 9))


class RawEventGame(EngineTestGame):
    """A game whose scene takes every raw pygame event itself (event_system.md's porting path)."""

    def __init__(self, options=None, groups=None) -> None:
        """Keep every raw event it is handed."""
        super().__init__(options=options, groups=groups)
        self.raw_events: list[pygame.event.Event] = []

    def process_event(self, event: pygame.event.Event) -> None:
        """Keep the event."""
        self.raw_events.append(event)


class NoIconGame(EngineTestGame):
    """A game whose icon is None: the engine falls back to its own purple icon."""

    icon = None


class PlainWindowEngine(GameEngine):
    """The real GameEngine, opening a plain window instead of a SCALED (or FULLSCREEN) one.

    SDL's dummy video driver has no renderer for SCALED, so pygame warns "no fast renderer
    available" (an error under pytest's filterwarnings); on a real driver (cocoa, x11) SCALED and
    FULLSCREEN would change the display every later test on the worker draws on, and FULLSCREEN
    would take over the screen. mode_flags keeps what the engine chose, so tests can check it;
    glitchygames/replay/tools/golden_traces.py's GoldenTraceEngine opens its window the same way.
    """

    @override
    def initialize_display(self) -> None:
        """Open the display with no flags, keeping the engine's chosen mode_flags."""
        requested_mode_flags = self.mode_flags
        self.mode_flags = 0
        try:
            super().initialize_display()
        finally:
            self.mode_flags = requested_mode_flags


def _override_parsed_options(mocker, option_overrides: dict[str, object]) -> None:
    """Parse the real command line, then set options no command line can give.

    Args:
        mocker: pytest-mock's fixture.
        option_overrides: Option names and the values to give them after parsing.

    """
    real_parse_args = argparse.ArgumentParser.parse_args

    def parse_args_with_overrides(parser, *args, **kwargs):
        namespace = real_parse_args(parser, *args, **kwargs)
        for option_name, value in option_overrides.items():
            setattr(namespace, option_name, value)
        return namespace

    mocker.patch.object(argparse.ArgumentParser, 'parse_args', parse_args_with_overrides)


def _make_engine(
    mocker,
    *arguments: str,
    option_overrides: dict[str, object] | None = None,
    icon: pygame.Surface | None = None,
    game: type[Scene] = EngineTestGame,
):
    """Construct the real engine for EngineTestGame on the real display.

    Args:
        mocker: pytest-mock's fixture.
        *arguments: Command-line arguments after ENGINE_TEST_ARGUMENTS.
        option_overrides: Options to set after parsing (values no command line can give).
        icon: The icon to construct the engine with.
        game: The game scene class.

    Returns:
        PlainWindowEngine: The engine, constructed (not started).

    """
    mocker.patch.object(sys, 'argv', ['test_game_engine', *ENGINE_TEST_ARGUMENTS, *arguments])
    if option_overrides:
        _override_parsed_options(mocker, option_overrides)
    return PlainWindowEngine(game=game, icon=icon)


# SDL_JOYBATTERYUPDATED, written out so the test does not read the engine's own number back
SDL_JOYBATTERYUPDATED_VALUE = 0x607

# Named SDL types the engine's handlers decline: each is counted as unhandled and the engine never
# raises for it (docs/architecture/event_system.md, "Unhandled events"). Ignoring is right while
# nothing could receive the event: no scene or sprite handler exists for it (a stub in
# GameEventManager at most), so handling it would call nothing. A handler is a feature to add
# with its first user, not a gap to hide. A named type outside this table that a handler declines
# fails test_every_event_type_pygame_names_is_handled_or_deliberately_ignored
DELIBERATELY_IGNORED_EVENT_TYPES = {
    pygame.NOEVENT: 'SDL never delivers it: there is nothing to handle',
    pygame.RENDER_TARGETS_RESET: 'the engine draws on surfaces, not SDL render targets',
    pygame.RENDER_DEVICE_RESET: 'the engine draws on surfaces, not an SDL render device',
    pygame.MULTIGESTURE: 'no handler exists for it; touch games read FINGER* events',
    pygame.WINDOWICCPROFCHANGED: 'no handler exists for it; the engine does no color management',
}
# Fields the handlers read, for the types whose handlers fail without them (a real SDL event
# carries them; pygame-ce's own field names, from its event documentation)
DISPATCH_FIELDS = {
    pygame.KEYDOWN: {'key': pygame.K_a, 'mod': 0, 'unicode': 'a', 'scancode': 4},
    pygame.KEYUP: {'key': pygame.K_a, 'mod': 0, 'unicode': 'a', 'scancode': 4},
    pygame.MOUSEMOTION: {'pos': (1, 1), 'rel': (0, 0), 'buttons': (0, 0, 0)},
    pygame.MOUSEBUTTONDOWN: {'pos': (1, 1), 'button': 1},
    pygame.MOUSEBUTTONUP: {'pos': (1, 1), 'button': 1},
    pygame.JOYDEVICEREMOVED: {'instance_id': 77},
    pygame.CONTROLLERDEVICEADDED: {'device_index': 77},
    pygame.CONTROLLERDEVICEREMOVED: {'instance_id': 77},
    pygame.CONTROLLERDEVICEREMAPPED: {'instance_id': 77},
    pygame.WINDOWDISPLAYCHANGED: {'display_index': 0, 'window': None},
}
# SDL types pygame-ce 2.5.8 names nothing for, found arriving unnamed by pushing each with
# SDL_PushEvent (bugs/2026-12-07-joystick-battery-event-counted-as-unhandled.md): the sweep's
# uncovered list. Each is counted as unhandled if it arrives; name one in
# events.SDL_ONLY_EVENT_TYPE_NAMES (and delete it here) when a hand test shows it
KNOWN_UNNAMED_SDL_EVENT_TYPES = {
    0x150: 'SDL_DISPLAYEVENT',
    0x305: 'SDL_TEXTEDITING_EXT',
    0x1200: 'SDL_SENSORUPDATE',
    0x800: 'SDL_DOLLARGESTURE',
    0x801: 'SDL_DOLLARRECORD',
}
# An id no SDL 2.32 event and no pygame-ce 2.5.8 name uses (SDL's own types stop below 0x7F01)
UNUSED_SDL_TYPE = 0x7000


def named_types_the_engine_does_not_handle(engine):
    """Dispatch one event of every pygame-named SDL type through the engine's handler table.

    Returns:
        set[int]: The named types with no table entry, or whose handler answers False.

    """
    declined = set()
    for event_type in range(pygame.USEREVENT):
        if pygame.event.event_name(event_type) == 'Unknown':
            continue
        handler = engine.event_handlers.get(event_type)
        event = events.HashableEvent(event_type, **DISPATCH_FIELDS.get(event_type, {}))
        if handler is None or not handler(event):
            declined.add(event_type)
    return declined


def _raw_event(event_type, **attributes):
    """Build a real raw pygame event, as the live doors read from SDL's queue.

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(event_type, **attributes)


def _assert_active_cursor_is(cursor: list[str]) -> None:
    """Check SDL's active mouse cursor is the bitmap set_cursor compiles from these rows."""
    cursor_data, cursor_mask = pygame.cursors.compile(cursor, black='.', white='X', xor='o')
    active_cursor = pygame.mouse.get_cursor()
    assert active_cursor.type == 'bitmap'
    assert active_cursor.data == (
        (len(cursor[0]), len(cursor)),
        (0, 0),
        tuple(cursor_data),
        tuple(cursor_mask),
    )


# ---------------------------------------------------------------------------
# From test_engine_coverage.py
# ---------------------------------------------------------------------------


class TestGameEngineInitializeArguments:
    """Test GameEngine.initialize_arguments method on real command lines."""

    def test_initialize_arguments_parses_options(self, mocker):
        """initialize_arguments parses the command line into the options it returns."""
        mocker.patch.object(
            sys,
            'argv',
            ['test_game_engine', '--resolution', '640x480', '--update-type', 'flip', '-f', '30'],
        )

        result = GameEngine.initialize_arguments(EngineTestGame)

        assert result['test_flag'] is False
        assert result['resolution'] == '640x480'
        assert result['update_type'] == 'flip'
        assert result['target_fps'] == 30.0
        assert result['log_level'] == 'warning'

    def test_parsing_the_options_leaves_the_game_class_alone(self, mocker):
        """Two contexts running one game class never share its options (new audit row C20)."""
        mocker.patch.object(sys, 'argv', ['test_game_engine', *ENGINE_TEST_ARGUMENTS])
        options_before = vars(EngineTestGame).get('options')

        GameEngine.initialize_arguments(EngineTestGame)

        assert vars(EngineTestGame).get('options') is options_before

    def test_initialize_arguments_adds_the_game_options(self, mocker):
        """A game's args() class method adds its options to the engine's command line."""
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--test-flag'])

        result = GameEngine.initialize_arguments(EngineTestGame)

        assert result['test_flag'] is True

    def test_initialize_arguments_game_without_args_method(self, mocker, caplog):
        """A game without an args() class method gets the engine's options only."""

        class NoArgsGame(Scene):
            NAME = 'NoArgsGame'
            VERSION = '1.0'
            TARGET_FPS = None

        mocker.patch.object(sys, 'argv', ['test_game_engine'])

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            result = GameEngine.initialize_arguments(NoArgsGame)

        assert result['resolution'] == '800x480'
        assert 'Game does not implement arguments' in caplog.text

    @pytest.mark.parametrize(('log_level', 'shown'), [('info', True), ('warning', False)])
    def test_the_no_arguments_hint_shows_at_info_in_a_process_with_no_logging_yet(
        self, mocker, monkeypatch, capsys, log_level, shown
    ):
        """In a fresh process the hint reaches stderr at --log-level info, not at warning.

        D18's report: it was logged before ``logging.basicConfig`` ran, so only Python's
        last-resort handler (WARNING and up) saw it, and it never showed at any level. The root
        logger here has no handler, as in a game's own process (pytest's are put back after).
        """

        class NoArgsGame(Scene):
            NAME = 'NoArgsGame'
            VERSION = '1.0'
            TARGET_FPS = None

        monkeypatch.setattr(logging.root, 'level', logging.root.level)
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--log-level', log_level])
        # Emptied and refilled in place, not swapped with monkeypatch: monkeypatch is put back
        # after the folder's warning guard has removed its handler, so a swapped-out list would
        # bring that handler back for every later test
        handlers_before = logging.root.handlers[:]
        logging.root.handlers.clear()
        try:
            GameEngine.initialize_arguments(NoArgsGame)
        finally:
            for handler in logging.root.handlers:
                handler.close()
            logging.root.handlers[:] = handlers_before

        assert ('Game does not implement arguments' in capsys.readouterr().err) is shown

    @pytest.mark.parametrize('log_level', ['debug', 'info', 'warning', 'error', 'critical'])
    def test_debug_events_is_off_without_the_flag(self, mocker, log_level):
        """No --log-level turns debug_events on: only --debug-events does (BUGS.md #74)."""
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--log-level', log_level])

        result = GameEngine.initialize_arguments(EngineTestGame)

        assert result['debug_events'] is False

    def test_an_upper_case_log_level_no_longer_enables_debug_events(self, mocker):
        """debug_events is never derived from the log level, whatever its case (BUGS.md #74).

        A real command line cannot give an upper-case level (--log-level lower-cases it), so the
        parsed option is set directly: the old derivation compared with upper-case names.
        """
        mocker.patch.object(sys, 'argv', ['test_game_engine'])
        _override_parsed_options(mocker, {'log_level': 'DEBUG'})

        result = GameEngine.initialize_arguments(EngineTestGame)

        assert result['debug_events'] is False

    @pytest.mark.parametrize('log_level', ['info', 'error'])
    def test_the_debug_events_flag_enables_debug_events(self, mocker, log_level):
        """--debug-events turns debug_events on, at any log level."""
        mocker.patch.object(
            sys, 'argv', ['test_game_engine', '--debug-events', '--log-level', log_level]
        )

        result = GameEngine.initialize_arguments(EngineTestGame)

        assert result['debug_events'] is True


# Linux machines the window must open at the asked-for size on: 32-bit Pi OS (armv7l, which a
# removed 2019 rule forced to 800x480), 64-bit Pi OS and a PC
LINUX_MACHINES = ('armv7l', 'aarch64', 'x86_64')


class TestTheWindowOpensAtTheAskedForSizeOnLinux:
    """On every Linux machine the window opens at the requested or fitted size.

    The owner removed the Raspberry Pi 800x480 rule (2026-11-24), to retest on modern OSes.
    """

    @pytest.mark.parametrize('machine', LINUX_MACHINES)
    @pytest.mark.parametrize('display_mode_argument', ['--windowed', '--no-windowed'])
    def test_a_requested_resolution_opens_at_that_size(
        self, mocker, machine, display_mode_argument
    ):
        """--resolution 1024x768 opens a 1024x768 window, windowed or fullscreen."""
        mocker.patch('platform.system', return_value='Linux')
        mocker.patch('platform.machine', return_value=machine)

        engine = _make_engine(mocker, '--resolution', '1024x768', display_mode_argument)

        assert engine.screen.get_size() == (1024, 768)
        assert pygame.display.get_window_size() == (1024, 768)
        assert bool(engine.mode_flags & pygame.FULLSCREEN) is (
            display_mode_argument == '--no-windowed'
        )

    @pytest.mark.parametrize('machine', LINUX_MACHINES)
    @pytest.mark.parametrize('display_mode_argument', ['--windowed', '--no-windowed'])
    def test_a_fitted_default_opens_at_the_fitted_size(
        self, mocker, machine, display_mode_argument
    ):
        """A FitScreen default opens at its fit (the reference desktop's, on the dummy driver)."""
        skip_unless_on_a_driver_without_a_desktop()
        mocker.patch('platform.system', return_value='Linux')
        mocker.patch('platform.machine', return_value=machine)
        mocker.patch.object(
            sys, 'argv', ['test_game_engine', '--log-level', 'info', display_mode_argument]
        )

        engine = PlainWindowEngine(game=FittedGame)

        assert engine.screen.get_size() == (1728, 972)
        assert pygame.display.get_window_size() == (1728, 972)


# The warning's words that name it, to find it among the engine's log records
WINDOW_LARGER_THAN_DESKTOP_WARNING = 'is larger than the desktop'


def _window_larger_than_desktop_warnings(caplog) -> list[logging.LogRecord]:
    """Return the WARNING records saying the window is larger than the desktop.

    Returns:
        The records, in the order logged.

    """
    return [
        record
        for record in caplog.records
        if record.levelno == logging.WARNING
        and WINDOW_LARGER_THAN_DESKTOP_WARNING in record.getMessage()
    ]


def _on_a_driver_with_a_desktop(mocker, *, desktop_size: tuple[int, int]) -> None:
    """Make the window check see a real driver's desktop of this size (the window stays dummy's).

    Only the two reads the check makes are replaced: the driver's name and the desktop query.
    """
    mocker.patch('glitchygames.screen_fit.video_driver_name', return_value='cocoa')
    mocker.patch('pygame.display.get_desktop_sizes', return_value=[desktop_size])


def _on_a_driver_with_desktops(mocker, *, desktop_sizes: list[tuple[int, int]]) -> None:
    """Make the window check see a real driver with several displays (the window stays dummy's)."""
    mocker.patch('glitchygames.screen_fit.video_driver_name', return_value='cocoa')
    mocker.patch('pygame.display.get_desktop_sizes', return_value=desktop_sizes)


def _move_the_window_to_display(engine, *, display_index: int) -> None:
    """Hand the engine the WINDOWDISPLAYCHANGED SDL sends when the window reaches a display."""
    from glitchygames.events.window import WindowEventManager

    engine.scene_manager.active_scene = EngineTestGame(options={})
    engine.window_manager = WindowEventManager(game=engine.scene_manager)
    engine.process_window_event(
        events.WindowDisplayChangedEvent(
            pygame.WINDOWDISPLAYCHANGED, display_index=display_index, window=None
        )
    )


def _resize_the_window(engine, *, size: tuple[int, int]) -> None:
    """Resize the open window, then hand the engine the WINDOWSIZECHANGED event SDL sends."""
    from glitchygames.backgrounds import paint_default_background
    from glitchygames.events.window import WindowEventManager

    # The resized display shows the default background, as a newly opened one does
    paint_default_background(surface=pygame.display.set_mode(size, 0))
    engine.scene_manager.active_scene = EngineTestGame(options={})
    engine.window_manager = WindowEventManager(game=engine.scene_manager)
    engine.process_window_event(
        events.WindowGeometryEvent(pygame.WINDOWSIZECHANGED, x=size[0], y=size[1])
    )


class TestTheWindowLargerThanTheDesktopWarning:
    """A window wider or taller than its desktop logs one WARNING per distinct size."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'The window (800x600) is larger than the desktop (640x480)',
    )
    def test_a_window_larger_than_the_desktop_warns_once(self, mocker, caplog):
        """An 800x600 window on a 640x480 desktop warns, naming both sizes and the remedy."""
        _on_a_driver_with_a_desktop(mocker, desktop_size=(640, 480))

        with caplog.at_level(logging.WARNING):
            _make_engine(mocker)

        warnings = _window_larger_than_desktop_warnings(caplog)
        assert len(warnings) == 1
        message = warnings[0].getMessage()
        assert '800x600' in message
        assert '640x480' in message
        assert '--resolution' in message
        assert 'FitScreen' in message

    @pytest.mark.parametrize('desktop_size', [(800, 600), (1728, 1117)])
    def test_a_window_that_fits_does_not_warn(self, mocker, caplog, desktop_size):
        """An 800x600 window on a desktop as large or larger does not warn."""
        _on_a_driver_with_a_desktop(mocker, desktop_size=desktop_size)

        with caplog.at_level(logging.WARNING):
            _make_engine(mocker)

        assert _window_larger_than_desktop_warnings(caplog) == []

    @pytest.mark.expected_log('WARNING', 'game.engine', 'is larger than the desktop (900x700)')
    @pytest.mark.parametrize('too_large_size', [(1000, 600), (800, 1000)])
    def test_a_resize_past_the_desktop_warns(self, mocker, caplog, too_large_size):
        """A window that fit and is resized wider or taller than the desktop warns."""
        _on_a_driver_with_a_desktop(mocker, desktop_size=(900, 700))
        engine = _make_engine(mocker)

        with caplog.at_level(logging.WARNING):
            _resize_the_window(engine, size=too_large_size)

        warnings = _window_larger_than_desktop_warnings(caplog)
        assert len(warnings) == 1
        assert f'{too_large_size[0]}x{too_large_size[1]}' in warnings[0].getMessage()

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'The window (1000x600) is larger than the desktop (900x700) and runs off its edge: ask for',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'The window (1100x600) is larger than the desktop (900x700) and runs off its edge: ask for',
    )
    def test_the_same_size_twice_warns_once(self, mocker, caplog):
        """Two resize events at the same too-large size warn once; a new size warns again."""
        _on_a_driver_with_a_desktop(mocker, desktop_size=(900, 700))
        engine = _make_engine(mocker)

        with caplog.at_level(logging.WARNING):
            _resize_the_window(engine, size=(1000, 600))
            _resize_the_window(engine, size=(1000, 600))
            assert len(_window_larger_than_desktop_warnings(caplog)) == 1
            _resize_the_window(engine, size=(1100, 600))

        assert len(_window_larger_than_desktop_warnings(caplog)) == 2

    def test_the_dummy_driver_never_warns(self, mocker, caplog):
        """On the dummy driver (no real desktop) no window warns, as it opens or resizes.

        Even when the desktop query would report a smaller desktop.
        """
        mocker.patch('pygame.display.get_desktop_sizes', return_value=[(640, 480)])

        with caplog.at_level(logging.WARNING):
            engine = _make_engine(mocker)
            _resize_the_window(engine, size=(1000, 900))

        assert _window_larger_than_desktop_warnings(caplog) == []

    def test_a_headless_run_never_warns(self, mocker, caplog):
        """A headless run has no window to see, whatever the driver reports."""
        _on_a_driver_with_a_desktop(mocker, desktop_size=(640, 480))

        with caplog.at_level(logging.WARNING):
            _make_engine(mocker, '--headless')

        assert _window_larger_than_desktop_warnings(caplog) == []

    def test_a_render_target_never_warns(self, mocker, caplog):
        """An engine drawing on a render target has no window of its own to check.

        Not as it is built (initialize_display returns before the check), nor on a resize event
        reaching it, which is where the check's own render-target skip is needed: the process's
        window behind it is larger than the desktop.
        """
        from glitchygames.events.window import WindowEventManager
        from glitchygames.render_target import set_render_target

        _on_a_driver_with_a_desktop(mocker, desktop_size=(640, 480))
        set_render_target(surface=pygame.Surface((10, 10)))
        try:
            with caplog.at_level(logging.WARNING):
                engine = _make_engine(mocker)
                engine.scene_manager.active_scene = EngineTestGame(options={})
                engine.window_manager = WindowEventManager(game=engine.scene_manager)
                engine.process_window_event(
                    events.WindowGeometryEvent(pygame.WINDOWSIZECHANGED, x=800, y=600)
                )
        finally:
            set_render_target(surface=None)

        assert pygame.display.get_window_size()[0] > 640
        assert _window_larger_than_desktop_warnings(caplog) == []


class TestTheWindowMovedToAnotherDisplay:
    """A window moved to another display is checked against that display's desktop.

    pygame opens the window on display 0, and the check read display 0 for the whole run: a
    window dragged to a smaller monitor ran off its edge unnoticed, and one dragged from a small
    monitor to a large one was still judged by the small one (the 2026-12-13 event audit, gap 1).
    """

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'The window (800x600) is larger than the desktop (640x480)',
    )
    def test_moving_to_a_smaller_display_warns(self, mocker, caplog):
        """An 800x600 window fits display 0 (1920x1080) and warns once moved to a 640x480 one."""
        _on_a_driver_with_desktops(mocker, desktop_sizes=[(1920, 1080), (640, 480)])
        engine = _make_engine(mocker)

        with caplog.at_level(logging.WARNING):
            assert _window_larger_than_desktop_warnings(caplog) == []
            _move_the_window_to_display(engine, display_index=1)

        warnings = _window_larger_than_desktop_warnings(caplog)
        assert len(warnings) == 1
        assert '640x480' in warnings[0].getMessage()

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        'The window (800x600) is larger than the desktop (640x480)',
    )
    def test_a_resize_after_the_move_is_checked_against_the_new_display(self, mocker, caplog):
        """Opened on a 640x480 display 0 (warned), moved to a large display 1, a resize fits it."""
        _on_a_driver_with_desktops(mocker, desktop_sizes=[(640, 480), (1920, 1080)])
        engine = _make_engine(mocker)

        with caplog.at_level(logging.WARNING):
            _move_the_window_to_display(engine, display_index=1)
            _resize_the_window(engine, size=(1000, 700))

        # Only the opening's warning: neither the move nor the resize is past display 1's edge
        assert len(_window_larger_than_desktop_warnings(caplog)) == 1

    @pytest.mark.expected_log(
        'WARNING', 'game.engine', 'The window (800x600) is larger than the desktop (640x480)'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.engine', 'The window (800x600) is larger than the desktop (700x500)'
    )
    def test_each_too_small_display_is_named_once(self, mocker, caplog):
        """The same window on two displays too small for it warns once for each desktop.

        The warnings were kept by window size alone, so the second display, as small, went
        unreported and the only warning named the first display's desktop.
        """
        _on_a_driver_with_desktops(mocker, desktop_sizes=[(1920, 1080), (640, 480), (700, 500)])
        engine = _make_engine(mocker)

        with caplog.at_level(logging.WARNING):
            _move_the_window_to_display(engine, display_index=1)
            _move_the_window_to_display(engine, display_index=2)
            _move_the_window_to_display(engine, display_index=1)

        warnings = [record.getMessage() for record in _window_larger_than_desktop_warnings(caplog)]
        assert [message.split('desktop ')[1][:9] for message in warnings] == [
            '(640x480)',
            '(700x500)',
        ]

    def test_a_display_this_machine_does_not_have_is_not_checked(self, mocker, caplog):
        """A display index past this machine's displays (a recording's) neither warns nor fails."""
        _on_a_driver_with_desktops(mocker, desktop_sizes=[(1920, 1080)])
        engine = _make_engine(mocker)

        with caplog.at_level(logging.WARNING):
            _move_the_window_to_display(engine, display_index=3)

        assert _window_larger_than_desktop_warnings(caplog) == []


class TestGameEngineResolveSceneName:
    """Test GameEngine._resolve_scene_name_for_error method."""

    def test_resolve_with_active_scene(self, mocker):
        """Test _resolve_scene_name_for_error with an active scene."""
        engine = _make_engine(mocker)
        engine.scene_manager = mocker.Mock()
        engine.scene_manager.active_scene = mocker.Mock()
        engine.scene_manager.active_scene.NAME = 'ActiveScene'

        result = engine._resolve_scene_name_for_error()
        assert result == 'ActiveScene'

    def test_resolve_with_active_scene_no_name(self, mocker):
        """Test _resolve_scene_name_for_error when the active scene has no NAME."""
        engine = _make_engine(mocker)
        engine.scene_manager = mocker.Mock()
        engine.scene_manager.active_scene = mocker.Mock()
        engine.scene_manager.active_scene.NAME = None
        engine.scene_manager.active_scene.__class__.__name__ = 'FallbackScene'

        result = engine._resolve_scene_name_for_error()
        assert result == 'FallbackScene'

    def test_resolve_with_previous_scene(self, mocker):
        """Test _resolve_scene_name_for_error falls back to previous scene."""
        engine = _make_engine(mocker)
        engine.scene_manager = mocker.Mock()
        engine.scene_manager.active_scene = None
        engine.scene_manager.previous_scene = mocker.Mock()
        engine.scene_manager.previous_scene.NAME = 'PrevScene'

        result = engine._resolve_scene_name_for_error()
        assert result == 'PrevScene'

    def test_resolve_with_no_scenes(self, mocker):
        """Test _resolve_scene_name_for_error with no scenes returns 'None'."""
        engine = _make_engine(mocker)
        engine.scene_manager = mocker.Mock()
        engine.scene_manager.active_scene = None
        engine.scene_manager.previous_scene = None

        result = engine._resolve_scene_name_for_error()
        assert result == 'None'


class TestGameEngineDisplayMethods:
    """Test GameEngine display-related methods."""

    def test_screen_width_property(self, mocker):
        """Test GameEngine screen_width property."""
        engine = _make_engine(mocker)
        assert engine.screen_width == 800
        assert (
            engine.screen_width
            == required(pygame.display.get_surface(), what='the display').get_width()
        )

    def test_screen_height_property(self, mocker):
        """Test GameEngine screen_height property."""
        engine = _make_engine(mocker)
        assert engine.screen_height == 600
        assert (
            engine.screen_height
            == required(pygame.display.get_surface(), what='the display').get_height()
        )

    def test_initialize_display_update_mode(self, mocker):
        """initialize_display opens the real display at the resolution and presents by update."""
        engine = _make_engine(mocker, '--resolution', '640x480')
        assert engine.display_update == pygame.display.update
        assert engine.screen is pygame.display.get_surface()
        assert engine.screen.get_size() == (640, 480)
        assert engine.scene_manager.screen is engine.screen
        # Windowed: the engine asks for a scaled, resizable window, never fullscreen
        assert engine.mode_flags & pygame.SCALED
        assert not engine.mode_flags & pygame.FULLSCREEN

    def test_a_headless_display_asks_for_no_window_flags(self, mocker):
        """--headless opens the display without SCALED or RESIZABLE (BUGS.md #178 item 32).

        The dummy driver has no renderer for SCALED, so it warned "no fast renderer available".
        """
        # The test already runs on the dummy driver: keep the SDL variables as they are
        mocker.patch.object(GameEngine, '_enter_headless_mode')

        engine = _make_engine(mocker, '--headless', '--resolution', '640x480')

        assert engine.mode_flags == 0
        assert engine.screen.get_size() == (640, 480)

    def test_initialize_display_waits_for_a_late_resize(self, mocker):
        """A window manager answering after set_mode returns: the game sees the new size."""
        window_manager = SlowWindowManager(pumps_until_resized=4, final_size=(640, 480))
        install_window_manager(mocker, window_manager=window_manager)

        engine = _make_engine(mocker, '--resolution', '640x480')

        assert engine.screen.get_size() == (640, 480)
        assert engine.screen_width == 640
        assert engine.screen_height == 480
        assert window_manager.pumps == 4

    def test_initialize_display_flip_mode(self, mocker):
        """Test GameEngine initialize_display with flip update type."""
        engine = _make_engine(mocker, '--update-type', 'flip')
        assert engine.display_update == pygame.display.flip


class TestGameEngineHandleEvent:
    """Test GameEngine.handle_event method."""

    def test_handle_quit_event(self, mocker):
        """Test handle_event with QUIT event sets quit_requested."""
        engine = _make_engine(mocker)
        quit_event = events.HashableEvent(pygame.QUIT)

        engine.handle_event(quit_event)
        assert engine.scene_manager.quit_requested is True

    def test_handle_event_with_focused_sprites(self, mocker):
        """Test handle_event routes key events to scene when sprites are focused."""
        engine = _make_engine(mocker)

        # Set up a scene with a focused sprite
        mock_sprite = mocker.Mock()
        mock_sprite.is_active = True
        engine.scene_manager.active_scene = mocker.Mock()
        engine.scene_manager.active_scene.all_sprites = [mock_sprite]

        # Mock handle_event on scene_manager since it's a real method
        mock_handle = mocker.patch.object(engine.scene_manager, 'handle_event')

        key_event = events.KeyEvent(pygame.KEYDOWN)
        engine.handle_event(key_event)
        mock_handle.assert_called_once_with(key_event)


class TestGameEngineShutdown:
    """Test GameEngine._shutdown method."""

    def test_shutdown_completes_without_error(self, mocker):
        """Test _shutdown completes without error."""
        engine = _make_engine(mocker)

        try:
            engine._shutdown()

            # _shutdown closes the display and quits pygame, for real
            assert not pygame.display.get_init()
            assert not pygame.get_init()
        finally:
            # Later tests on this worker need pygame and the default display
            pygame.init()
            show_canvas_on_new_display()


class TestGameEngineInitializeEventHandlers:
    """Test GameEngine event handler initialization."""

    def test_event_handlers_populated(self, mocker):
        """Test that initialize_event_handlers populates the engine's event_handlers dict."""
        engine = _make_engine(mocker)
        # After initialization, event_handlers should have entries
        assert len(engine.event_handlers) > 0

    def test_input_event_handlers_include_all_types(
        self,
        mocker,
    ):
        """Test that input event handlers cover controller, keyboard, mouse, etc."""
        engine = _make_engine(mocker)

        # Check that keyboard events are registered
        assert pygame.KEYDOWN in engine.event_handlers
        assert pygame.KEYUP in engine.event_handlers

        # Check that mouse events are registered
        assert pygame.MOUSEBUTTONDOWN in engine.event_handlers
        assert pygame.MOUSEBUTTONUP in engine.event_handlers
        assert pygame.MOUSEMOTION in engine.event_handlers


class TestGameEngineSystemInfo:
    """Test GameEngine system info methods."""

    def test_print_game_info(self, mocker, caplog):
        """print_game_info logs the game's title and version, not the engine's placeholder.

        The engine's own NAME, "Boilerplate Adventures", names no game (BUGS.md #178 item 27).
        """
        engine = _make_engine(mocker)

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            engine.print_game_info(game=EngineTestGame)

        assert f'Game Title: {GAME_NAME}' in caplog.text
        assert f'Game Version: {GAME_VERSION}' in caplog.text
        assert GameEngine.NAME not in caplog.text

    def test_print_system_info(self, mocker, caplog):
        """print_system_info logs the real display driver and resolution."""
        engine = _make_engine(mocker)

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            engine.print_system_info()

        assert f'Display Driver: {pygame.display.get_driver()}' in caplog.text
        assert 'Display inited: True' in caplog.text
        assert f'Initial Resolution: {engine.initial_resolution}' in caplog.text

    def test_the_platform_and_processor_are_read_on_the_desktop(self, mocker, caplog):
        """On the desktop the platform's and processor's names are the platform module's."""
        engine = _make_engine(mocker)
        mocker.patch.object(platform, 'platform', return_value='macOS-26-arm64')
        mocker.patch.object(platform, 'processor', return_value='arm')

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            engine.print_system_info()

        assert 'Platform: macOS-26-arm64' in caplog.text
        assert 'Platform (Terse): macOS-26-arm64' in caplog.text
        assert 'Processor: arm' in caplog.text

    def test_a_browser_page_never_asks_the_platform_for_the_processor(
        self, mocker, monkeypatch, caplog
    ):
        """platform.platform() and processor() run ``uname -p`` in a child; a page starts none."""
        engine = _make_engine(mocker)
        platform_name = mocker.patch.object(platform, 'platform', return_value='macOS-26-arm64')
        processor = mocker.patch.object(platform, 'processor', return_value='arm')
        monkeypatch.setattr(sys, 'platform', BROWSER_PLATFORM)

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            engine.print_system_info()

        platform_name.assert_not_called()
        processor.assert_not_called()
        for label in ('Platform', 'Platform (Terse)', 'Processor'):
            assert f'{label}: {NOT_ASKED_IN_A_BROWSER}' in caplog.text

    def test_the_window_manager_info_is_never_asked_for_on_wayland(self, mocker, caplog):
        """pygame-ce 2.5.8's get_wm_info() segfaults with a window open on Wayland.

        Every game crashed at start on a Raspberry Pi's Wayland session once the engine chose
        Wayland by default. A Wayland display cannot run here, so the driver's name is patched.
        """
        engine = _make_engine(mocker)
        mocker.patch.object(pygame.display, 'get_driver', return_value='wayland')
        get_wm_info = mocker.patch.object(pygame.display, 'get_wm_info')

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            engine.print_system_info()

        get_wm_info.assert_not_called()
        assert 'Window Manager Info: not asked for on wayland' in caplog.text

    def test_the_window_manager_info_is_logged_on_other_drivers(self, mocker, caplog):
        """On every other driver the window manager info is still logged."""
        engine = _make_engine(mocker)
        mocker.patch.object(pygame.display, 'get_driver', return_value='x11')
        mocker.patch.object(pygame.display, 'get_wm_info', return_value={'window': 42})

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            engine.print_system_info()

        assert "Window Manager Info: {'window': 42}" in caplog.text

    def test_print_system_info_logs_display_info_as_text(self, mocker, caplog):
        """The display info reaches logging already formatted, never as the VidInfo object.

        pygame-ce 2.5.7's VidInfo raises AttributeError for every unknown attribute, __class__
        included. logging.LogRecord runs isinstance(args[0], Mapping) on a single argument, and
        on CPython 3.14.2 (Pyodide 314's) that isinstance raises, so logging the object itself
        fails in the browser. (This interpreter's isinstance tolerates it, so the test checks
        what logging is given rather than reproducing the failure.)
        """
        engine = _make_engine(mocker)

        with caplog.at_level(logging.INFO, logger=GameEngine.log.name):
            engine.print_system_info()

        # Engine construction logs it too (_make_engine): every such record is checked
        display_info_records = [
            record for record in caplog.records if record.msg == 'Display Info: %s'
        ]
        assert display_info_records
        for record in display_info_records:
            assert record.args == (str(engine.display_info),)

    def test_initialize_system_icons(self, mocker):
        """initialize_system_icons captions the window with the game's name and version.

        Not the engine's placeholder "Boilerplate Adventures" (BUGS.md #178 item 27). A game
        with no icon.
        """
        engine = _make_engine(mocker, game=NoIconGame)
        pygame.display.set_caption('something else')

        engine.initialize_system_icons()

        expected_caption = f'{NoIconGame.NAME} v{NoIconGame.VERSION}'
        assert pygame.display.get_caption() == (expected_caption, expected_caption)


class TestGameEngineRegistersItsQuit:
    """A default-context engine registers quit_game with pygame, once (pygame cannot undo it)."""

    def test_a_default_context_engine_registers_quit_game_once(self, mocker):
        """The host's own engine is the one that posts QUIT when pygame quits."""
        register_quit = mocker.patch('pygame.register_quit')

        engine = _make_engine(mocker)

        register_quit.assert_called_once_with(engine.quit_game)


class TestGameEngineIconWithSurface:
    """Test GameEngine.initialize_icon with a pygame.Surface."""

    def test_engine_constructed_with_a_surface_icon_keeps_it(self, mocker):
        """GameEngine(icon=surface) makes that real Surface the engine's icon."""
        icon = pygame.Surface((64, 64))
        icon.fill((10, 200, 30))

        _make_engine(mocker, icon=icon)

        assert GameEngine.icon is icon


# ---------------------------------------------------------------------------
# From test_game_engine_coverage.py
# ---------------------------------------------------------------------------


class TestProcessWindowEvent:
    """Test GameEngine.process_window_event dispatch table."""

    def test_window_size_changed(self, mocker):
        """Test WINDOWSIZECHANGED dispatches through dispatch table."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowGeometryEvent(pygame.WINDOWSIZECHANGED)

        result = engine.process_window_event(event)
        assert result is True
        engine.window_manager.on_window_size_changed_event.assert_called_once_with(event)

    def test_window_restored(self, mocker):
        """Test WINDOWRESTORED dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowEvent(pygame.WINDOWRESTORED)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_hidden(self, mocker):
        """Test WINDOWHIDDEN dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowEvent(pygame.WINDOWHIDDEN)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_minimized(self, mocker):
        """Test WINDOWMINIMIZED dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowEvent(pygame.WINDOWMINIMIZED)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_maximized(self, mocker):
        """Test WINDOWMAXIMIZED dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowEvent(pygame.WINDOWMAXIMIZED)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_moved(self, mocker):
        """Test WINDOWMOVED dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowGeometryEvent(pygame.WINDOWMOVED)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_close(self, mocker):
        """Test WINDOWCLOSE dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowEvent(pygame.WINDOWCLOSE)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_exposed(self, mocker):
        """Test WINDOWEXPOSED dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowEvent(pygame.WINDOWEXPOSED)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_resized(self, mocker):
        """Test WINDOWRESIZED dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowGeometryEvent(pygame.WINDOWRESIZED)

        result = engine.process_window_event(event)
        assert result is True

    def test_window_hit_test(self, mocker):
        """Test WINDOWHITTEST dispatches correctly."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.WindowEvent(pygame.WINDOWHITTEST)

        result = engine.process_window_event(event)
        assert result is True

    def test_unknown_window_event_returns_false(self, mocker):
        """Test unhandled window event returns False."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        event = events.HashableEvent(99999)

        result = engine.process_window_event(event)
        assert result is False


class TestBuildWindowEventDispatch:
    """Test GameEngine._build_window_event_dispatch method."""

    def test_dispatch_table_has_all_window_events(
        self,
        mocker,
    ):
        """Test dispatch table includes all expected window event types."""
        engine = _make_engine(mocker)
        engine.window_manager = mocker.Mock()

        dispatch = engine._build_window_event_dispatch()

        expected_event_types = [
            pygame.WINDOWSIZECHANGED,
            pygame.WINDOWRESTORED,
            pygame.WINDOWHITTEST,
            pygame.WINDOWHIDDEN,
            pygame.WINDOWMINIMIZED,
            pygame.WINDOWMAXIMIZED,
            pygame.WINDOWMOVED,
            pygame.WINDOWCLOSE,
            pygame.WINDOWEXPOSED,
            pygame.WINDOWFOCUSLOST,
            pygame.WINDOWFOCUSGAINED,
            pygame.WINDOWRESIZED,
            pygame.WINDOWLEAVE,
            pygame.WINDOWENTER,
            pygame.WINDOWSHOWN,
        ]

        for event_type in expected_event_types:
            assert event_type in dispatch, f'Missing event type {event_type} in dispatch table'


class TestProcessGameEvent:
    """Test GameEngine.process_game_event for various game event types."""

    def test_fps_event(self, mocker):
        """Test process_game_event dispatches FPSEVENT."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(events.FPSEVENT)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_fps_event.assert_called_once_with(event)

    def test_game_event(self, mocker):
        """Test process_game_event dispatches GAMEEVENT."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(events.GAMEEVENT)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_game_event.assert_called_once_with(event)

    def test_menu_event(self, mocker):
        """Test process_game_event dispatches MENUEVENT."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(events.MENUEVENT)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_menu_item_event.assert_called_once_with(event)

    def test_active_event(self, mocker):
        """Test process_game_event dispatches ACTIVEEVENT."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.ActiveEvent(pygame.ACTIVEEVENT)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_active_event.assert_called_once_with(event)

    def test_user_event(self, mocker):
        """Test process_game_event dispatches USEREVENT."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(pygame.USEREVENT)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_user_event.assert_called_once_with(event)

    def test_video_resize_event(self, mocker):
        """Test process_game_event dispatches VIDEORESIZE."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.VideoResizeEvent(pygame.VIDEORESIZE)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_video_resize_event.assert_called_once_with(event)

    def test_video_expose_event(self, mocker):
        """Test process_game_event dispatches VIDEOEXPOSE."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(pygame.VIDEOEXPOSE)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_video_expose_event.assert_called_once_with(event)

    def test_sys_wm_event(self, mocker):
        """Test process_game_event dispatches SYSWMEVENT."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(pygame.SYSWMEVENT)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_sys_wm_event.assert_called_once_with(event)

    def test_quit_event(self, mocker):
        """Test process_game_event dispatches QUIT."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(pygame.QUIT)

        result = engine.process_game_event(event)
        assert result is True
        engine.game_manager.on_quit_event.assert_called_once_with(event)

    def test_unhandled_returns_false(self, mocker):
        """Test process_game_event returns False for unknown game events."""
        engine = _make_engine(mocker)
        engine.game_manager = mocker.Mock()

        event = events.HashableEvent(99999)

        result = engine.process_game_event(event)
        assert result is False


class TestProcessUnimplementedEvent:
    """Test GameEngine.process_unimplemented_event method."""

    def test_first_unimplemented_event_is_logged(self, mocker):
        """Test first occurrence of an unimplemented event is logged."""
        engine = _make_engine(mocker)
        # Clear prior state
        engine.unimplemented_events.clear()

        event = events.HashableEvent(55555)  # An arbitrary unused event type

        engine.process_unimplemented_event(event)
        assert 55555 in engine.unimplemented_events

    def test_duplicate_unimplemented_event_not_added_twice(
        self,
        mocker,
    ):
        """Test duplicate unimplemented events are not appended again."""
        engine = _make_engine(mocker)
        engine.unimplemented_events.clear()

        event = events.HashableEvent(55556)

        engine.process_unimplemented_event(event)
        engine.process_unimplemented_event(event)
        assert engine.unimplemented_events.count(55556) == 1


class TestSdlOnlyEvents:
    """SDL event types pygame-ce 2.5.8 has no name for: the engine names and routes them.

    pygame-ce passes such a type through with its SDL number and no fields (``Unknown`` from
    ``pygame.event.event_name``). Real SDL delivered 1543, SDL_JOYBATTERYUPDATED (0x607), twice
    on a DualSense on macOS, and it was counted as unhandled and logged as ``UNKNOWN (1543)``.
    """

    def test_the_battery_event_is_named_by_sdls_number(self):
        assert events.JOYBATTERYUPDATED == SDL_JOYBATTERYUPDATED_VALUE
        assert events.event_type_name(events.JOYBATTERYUPDATED) == 'JOYBATTERYUPDATED'
        assert events.JOYBATTERYUPDATED in events.JOYSTICK_EVENTS

    def test_a_type_pygame_names_keeps_pygames_name(self):
        assert events.event_type_name(pygame.JOYAXISMOTION) == 'JoyAxisMotion'

    def test_the_battery_event_is_handled_and_never_counted_as_unhandled(self, mocker):
        """It goes through the real dispatch, is handled, and leaves no unhandled record."""
        engine = _make_engine(mocker)
        mocker.patch('pygame.event.get', return_value=[_raw_event(events.JOYBATTERYUPDATED)])

        assert engine.process_events() is True
        assert engine.unhandled_events == {}
        assert engine.unimplemented_events == []
        assert engine.unhandled_event_report() == []

    def test_the_battery_event_reaches_no_scene_handler(self, mocker):
        """The engine reads no battery level today: the event is a deliberate no-op."""
        engine, scene = _engine_with_devices(mocker)

        assert engine.process_joystick_event(events.HashableEvent(events.JOYBATTERYUPDATED))
        assert scene.received == []

    def test_the_battery_event_does_not_raise_under_no_unhandled_events(self, mocker):
        engine = _make_engine(mocker, '--no-unhandled-events')
        mocker.patch('pygame.event.get', return_value=[_raw_event(events.JOYBATTERYUPDATED)] * 2)

        assert engine.process_events() is True

    def test_a_type_nothing_names_is_still_reported_by_its_number(self, mocker):
        engine = _make_engine(mocker)
        mocker.patch('pygame.event.get', return_value=[_raw_event(UNUSED_SDL_TYPE)])

        assert engine.process_events() is False
        assert engine.unhandled_event_report()[0].startswith(f'UNKNOWN ({UNUSED_SDL_TYPE}) x1')

    @pytest.mark.expected_log(
        'WARNING', 'game.input.devices', 'Device 77 is not in the recording; using a named stand-in'
    )
    def test_every_event_type_pygame_names_is_handled_or_deliberately_ignored(self, mocker):
        """Each named SDL type goes through its handler: declined exactly when listed.

        A named type no handler takes (a newer pygame-ce naming one, or a handler removed) is
        declined and not listed, which fails here; a listed type that a handler now takes is a
        stale entry, which fails too.
        """
        engine, _scene = _engine_with_devices(mocker, game_class=EveryTypeGame)

        declined = named_types_the_engine_does_not_handle(engine)

        assert declined == set(DELIBERATELY_IGNORED_EVENT_TYPES)
        assert all(DELIBERATELY_IGNORED_EVENT_TYPES.values())

    @pytest.mark.expected_log(
        'WARNING', 'game.input.devices', 'Device 77 is not in the recording; using a named stand-in'
    )
    def test_a_newly_named_type_nothing_handles_fails_the_invariant(self, mocker):
        """Planted: pygame-ce names an unused id after the engine built its table."""
        engine, _scene = _engine_with_devices(mocker, game_class=EveryTypeGame)
        real_event_name = pygame.event.event_name
        mocker.patch(
            'pygame.event.event_name',
            side_effect=lambda event_type: (
                'NewSdlThing' if event_type == UNUSED_SDL_TYPE else real_event_name(event_type)
            ),
        )

        declined = named_types_the_engine_does_not_handle(engine)

        assert UNUSED_SDL_TYPE in declined
        assert declined != set(DELIBERATELY_IGNORED_EVENT_TYPES)

    @pytest.mark.expected_log(
        'WARNING', 'game.input.devices', 'Device 77 is not in the recording; using a named stand-in'
    )
    def test_a_handler_taking_a_listed_type_makes_its_entry_stale(self, mocker):
        engine, _scene = _engine_with_devices(mocker, game_class=EveryTypeGame)
        mocker.patch.dict(engine.event_handlers, {pygame.MULTIGESTURE: lambda _event: True})

        declined = named_types_the_engine_does_not_handle(engine)

        assert pygame.MULTIGESTURE not in declined
        assert declined != set(DELIBERATELY_IGNORED_EVENT_TYPES)

    def test_the_unnamed_sdl_types_found_in_the_sweep_are_still_unnamed(self):
        """When pygame-ce or the engine names one, move it out of the list."""
        for event_type, sdl_name in KNOWN_UNNAMED_SDL_EVENT_TYPES.items():
            assert pygame.event.event_name(event_type) == 'Unknown', sdl_name
            assert event_type not in events.SDL_ONLY_EVENT_TYPE_NAMES, sdl_name

    def test_an_unnamed_type_in_the_sweep_is_counted_unhandled_not_raised(self, mocker):
        engine = _make_engine(mocker, '--no-unhandled-events')
        mocker.patch(
            'pygame.event.get',
            return_value=[_raw_event(event_type) for event_type in KNOWN_UNNAMED_SDL_EVENT_TYPES],
        )

        assert engine.process_events() is False
        assert set(engine.unhandled_events) == set(KNOWN_UNNAMED_SDL_EVENT_TYPES)

    def test_every_type_the_engine_names_without_pygame_is_one_pygame_does_not_name(self):
        for event_type, name in events.SDL_ONLY_EVENT_TYPE_NAMES.items():
            assert pygame.event.event_name(event_type) == 'Unknown', name
            assert event_type < pygame.USEREVENT, name


class TestUnhandledEventTracking:
    """GameEngine keeps per-type statistics of unhandled events and reports them at teardown."""

    def test_counts_and_first_seen_time_per_type(self, mocker):
        """Each type is counted; its first-seen time is the frame clock since the engine started."""
        engine = _make_engine(mocker)

        advance_frame_clock(seconds=0.25)
        engine.process_unimplemented_event(events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED))
        advance_frame_clock(seconds=1.75)
        engine.process_unimplemented_event(events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED))
        engine.process_unimplemented_event(events.DropEvent(pygame.DROPBEGIN))

        joystick_record = engine.unhandled_events[pygame.JOYDEVICEADDED]
        assert joystick_record.count == 2
        assert joystick_record.first_seen_seconds == pytest.approx(0.25)
        drop_record = engine.unhandled_events[pygame.DROPBEGIN]
        assert drop_record.count == 1
        assert drop_record.first_seen_seconds == pytest.approx(2.0)

    def test_first_seen_times_count_from_this_engines_start(self, mocker):
        """An earlier run's frame clock never leaks in: the engine restarts it (reset_sources)."""
        advance_frame_clock(seconds=500.0)
        engine = _make_engine(mocker)

        advance_frame_clock(seconds=0.5)
        engine.process_unimplemented_event(events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED))

        assert engine.unhandled_events[pygame.JOYDEVICEADDED].first_seen_seconds == pytest.approx(
            0.5
        )

    def test_records_attribute_names_of_first_event_only(self, mocker):
        """The first event's attribute names are kept, sorted; values never appear."""
        engine = _make_engine(mocker)

        engine.process_unimplemented_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, guid='secret-guid', device_index=3)
        )
        engine.process_unimplemented_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, instance_id=9)
        )

        assert engine.unhandled_events[pygame.JOYDEVICEADDED].attribute_names == (
            'device_index',
            'guid',
        )
        (report_line,) = engine.unhandled_event_report()
        assert 'secret-guid' not in report_line
        assert 'attributes: device_index, guid' in report_line

    def test_report_is_sorted_by_count_descending(self, mocker):
        """The most frequent type comes first."""
        engine = _make_engine(mocker)
        advance_frame_clock(seconds=0.3)
        engine.process_unimplemented_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, device_index=0, guid='a')
        )
        for _ in range(3):
            engine.process_unimplemented_event(events.DropEvent(pygame.DROPBEGIN))

        report = engine.unhandled_event_report()

        drop_name = pygame.event.event_name(pygame.DROPBEGIN).upper()
        assert report == [
            f'{drop_name} ({pygame.DROPBEGIN}) x3, first at 0.3 s, attributes: none',
            (
                f'JOYDEVICEADDED ({pygame.JOYDEVICEADDED}) x1, first at 0.3 s, '
                'attributes: device_index, guid'
            ),
        ]

    def test_custom_event_type_appears_with_its_number(self, mocker):
        """An unknown or custom type is reported with its numeric type."""
        engine = _make_engine(mocker)
        custom_event_type = 88886

        engine.process_unimplemented_event(events.HashableEvent(custom_event_type, payload=1))

        (report_line,) = engine.unhandled_event_report()
        assert f'({custom_event_type}) x1' in report_line

    def test_teardown_logs_the_unhandled_event_table(self, mocker, caplog):
        """_shutdown logs every unhandled event type with the shutdown statistics."""
        engine = _make_engine(mocker)
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')
        engine.process_unimplemented_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, device_index=0, guid='a')
        )

        with caplog.at_level('INFO', logger='game.engine'):
            engine._shutdown()

        engine_messages = [
            record.getMessage() for record in caplog.records if record.name == 'game.engine'
        ]
        assert 'Unhandled events:' in engine_messages
        assert (
            f'  JOYDEVICEADDED ({pygame.JOYDEVICEADDED}) x1, first at 0.0 s, '
            'attributes: device_index, guid'
        ) in engine_messages

    def test_teardown_logs_nothing_when_every_event_was_handled(self, mocker, caplog):
        """No unhandled events means no report line at all."""
        engine = _make_engine(mocker)
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')

        with caplog.at_level('INFO', logger='game.engine'):
            engine._shutdown()

        assert not [
            record
            for record in caplog.records
            if record.name == 'game.engine' and 'Unhandled events' in record.getMessage()
        ]

    def test_teardown_without_an_fps_log_interval(self, mocker):
        """An engine without an FPS log interval leaves the performance manager's as it was.

        --fps-log-interval-ms always gives a number, so the parsed option is set directly.
        """
        from glitchygames.performance import performance_manager

        # The real manager is process-wide: put its settings back after the test
        mocker.patch.object(
            performance_manager, '_fps_log_interval_ms', performance_manager._fps_log_interval_ms
        )
        mocker.patch.object(performance_manager, '_target_fps', performance_manager._target_fps)
        performance_manager.set_fps_log_interval(250.0)
        engine = _make_engine(mocker, option_overrides={'fps_log_interval_ms': None})
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')

        engine._shutdown()

        assert performance_manager._fps_log_interval_ms == 250.0
        assert performance_manager._target_fps == engine.fps

    def test_teardown_empties_the_queue_even_when_pygame_stays_up(self, mocker):
        """A run leaves no event for the next run in the process (BUGS.md #276).

        Quitting pygame empties SDL's queue too, but a host that keeps pygame running (the
        test harness, as here) would hand the next run a stale QUIT or custom event.
        """
        engine = _make_engine(mocker)
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')
        post_input_event(pygame.event.Event(pygame.QUIT))
        post_input_event(pygame.event.Event(pygame.USEREVENT, left='over'))
        # The events are queued before the shutdown, or an empty queue after it shows nothing
        assert pygame.event.peek(pygame.QUIT)
        assert pygame.event.peek(pygame.USEREVENT)

        engine._shutdown()

        # Only these types: on a real driver the window system may queue its own events after
        left_over = [
            event.type
            for event in pygame.event.get()
            if event.type == pygame.QUIT or event.type >= pygame.USEREVENT
        ]
        assert left_over == []


class TestSceneManagerGameEngineSetter:
    """SceneManager.game_engine's setter configures the performance manager from the engine."""

    def test_setting_the_engine_configures_the_performance_manager(self, mocker):
        """The setter itself gives the performance manager the engine's interval and target FPS.

        GameEngine.start configures the performance manager again later, which once hid an
        edit that moved this configuration out of the setter: the setter is tested alone here.
        """
        from glitchygames.performance import performance_manager

        # The real manager is process-wide: put its settings back after the test
        mocker.patch.object(
            performance_manager, '_fps_log_interval_ms', performance_manager._fps_log_interval_ms
        )
        mocker.patch.object(performance_manager, '_target_fps', performance_manager._target_fps)
        engine = _make_engine(mocker, '--target-fps', '30', '--fps-log-interval-ms', '250')
        performance_manager.set_fps_log_interval(interval_ms=1000.0)
        performance_manager.set_target_fps(target_fps=0.0)

        engine.scene_manager.game_engine = engine

        assert performance_manager._fps_log_interval_ms == 250.0
        assert performance_manager._target_fps == 30.0


class TestPostGameEvent:
    """Test GameEngine.post_game_event method."""

    def test_post_game_event_posts_to_pygame(self, mocker):
        """post_game_event puts a GAMEEVENT with its subtype and data on SDL's real queue."""
        engine = _make_engine(mocker)
        pygame.event.clear(events.GAMEEVENT)

        engine.post_game_event('custom_subtype', {'key': 'value'})

        (posted_event,) = pygame.event.get(events.GAMEEVENT)
        assert posted_event.dict == {'subtype': 'custom_subtype', 'key': 'value'}


class TestSuppressEvent:
    """Test GameEngine.suppress_event method."""

    def test_suppress_event_does_not_raise(self, mocker):
        """Test suppress_event completes without error."""
        engine = _make_engine(mocker)
        engine.suppress_event('arg1', 'arg2', attr='some_event')


class TestRegisterGameEvent:
    """Test GameEngine.register_game_event method."""

    def test_register_game_event_stores_callback(self, mocker):
        """Test register_game_event stores the callback in registered_events."""
        engine = _make_engine(mocker)
        engine.registered_events = {}

        callback = mocker.Mock()
        engine.register_game_event('my_event', callback)
        assert 'my_event' in engine.registered_events
        assert engine.registered_events['my_event'] is callback


class TestMissingEvent:
    """Test GameEngine.missing_event method."""

    def test_missing_event_logs_once(self, mocker):
        """Test missing_event logs the method name once."""
        engine = _make_engine(mocker)
        engine.missing_events.clear()
        engine.last_event_miss = 'on_some_unknown_event'

        engine.missing_event('arg1', kwarg1='val')
        assert 'on_some_unknown_event' in engine.missing_events

    def test_missing_event_not_duplicated(self, mocker):
        """Test missing_event does not duplicate entries."""
        engine = _make_engine(mocker)
        engine.missing_events.clear()
        engine.last_event_miss = 'on_duplicate_event'

        engine.missing_event()
        engine.missing_event()
        assert engine.missing_events.count('on_duplicate_event') == 1

    def test_an_event_handler_nobody_has_reaches_missing_event(self, mocker):
        """A handler the engine does not have resolves to missing_event, which notes it once.

        The scene manager hands an on_*_event its active scene lacks to the engine
        (SceneManager.__getattr__), and the engine's __getattr__ answers it.
        """
        engine = _make_engine(mocker)

        handler = engine.on_never_defined_event
        handler(events.HashableEvent(pygame.USEREVENT))

        assert handler == engine.missing_event
        assert GameEngine.LAST_EVENT_MISS == 'on_never_defined_event'
        assert GameEngine.MISSING_EVENTS == ['on_never_defined_event']

    def test_a_non_event_attribute_the_engine_lacks_raises(self, mocker):
        """Only on_*_event names fall back to missing_event; anything else is an error."""
        engine = _make_engine(mocker)

        with pytest.raises(AttributeError, match='not_an_event_handler'):
            _ = engine.not_an_event_handler


class TestProcessEvents:
    """Test GameEngine.process_events main event loop.

    pygame.event.get, which the live doors read SDL's queue with, is patched to hand over each
    test's real events: on a real video driver the OS queues events of its own (window, mouse)
    at any moment, which a test of exact batches cannot allow.
    """

    def test_process_events_with_scene_process_event(
        self,
        mocker,
    ):
        """Test process_events bypasses engine processing when scene has process_event."""
        engine = _make_engine(mocker)

        raw_event = _raw_event(pygame.KEYDOWN, key=pygame.K_a)
        # SDL's queue stands in for the keyboard: on a real driver the OS adds its own events
        mocker.patch('pygame.event.get', return_value=[raw_event])

        mock_scene = mocker.Mock()
        mock_scene.process_event = mocker.Mock()
        engine.scene_manager.active_scene = mock_scene

        result = engine.process_events()
        assert result is True
        mock_scene.process_event.assert_called_once_with(raw_event)

    def test_process_events_handles_event_through_handlers(
        self,
        mocker,
    ):
        """Test process_events routes events through the engine's event_handlers."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock(spec=[])  # No process_event

        raw_event = _raw_event(pygame.KEYDOWN, key=pygame.K_a, mod=0, unicode='a')
        mocker.patch('pygame.event.get', return_value=[raw_event])

        key_down_handler = mocker.Mock(return_value=True)
        mocker.patch.dict(engine.event_handlers, {pygame.KEYDOWN: key_down_handler})

        result = engine.process_events()
        assert result is True
        key_down_handler.assert_called_once()
        assert key_down_handler.call_args.args[0].key == pygame.K_a

    def test_process_events_no_events_returns_false(
        self,
        mocker,
    ):
        """Test process_events returns False when no events in queue."""
        engine = _make_engine(mocker)
        mocker.patch('pygame.event.get', return_value=[])

        result = engine.process_events()
        assert result is False

    def test_process_events_unhandled_event(self, mocker):
        """Test process_events routes unhandled events to process_unimplemented_event."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock(spec=[])  # No process_event
        engine.unimplemented_events.clear()

        mocker.patch('pygame.event.get', return_value=[_raw_event(UNMAPPED_EVENT_TYPE)])
        assert UNMAPPED_EVENT_TYPE not in engine.event_handlers

        result = engine.process_events()

        assert result is False
        assert engine.unhandled_events[UNMAPPED_EVENT_TYPE].count == 1
        assert UNMAPPED_EVENT_TYPE in engine.unimplemented_events

    def test_process_events_unhandled_event_does_not_drop_rest_of_batch(self, mocker):
        """An unhandled event must not drop the key-down queued after it in the same batch."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock(spec=[])  # No process_event

        unhandled_raw_event = _raw_event(pygame.KEYUP, key=pygame.K_b)
        key_down_raw_event = _raw_event(pygame.KEYDOWN, key=pygame.K_a)
        mocker.patch('pygame.event.get', return_value=[unhandled_raw_event, key_down_raw_event])

        key_up_handler = mocker.Mock(return_value=False)
        key_down_handler = mocker.Mock(return_value=True)
        mocker.patch.dict(
            engine.event_handlers,
            {pygame.KEYUP: key_up_handler, pygame.KEYDOWN: key_down_handler},
        )
        mock_unimplemented = mocker.patch.object(engine, 'process_unimplemented_event')

        result = engine.process_events()

        key_down_handler.assert_called_once()
        assert key_down_handler.call_args.args[0].key == pygame.K_a
        mock_unimplemented.assert_called_once()
        assert mock_unimplemented.call_args.args[0].type == pygame.KEYUP
        assert result is False

    def test_the_scene_managers_raw_event_scene_gets_the_raw_events(self, mocker):
        """A real scene with process_event, active where a run keeps it, gets the batch raw.

        The scene manager holds the active scene; the engine once looked for process_event on
        a field of its own that nothing assigned, so in a run no such scene got any event.
        """
        engine = _make_engine(mocker)
        scene = RawEventGame(options={})
        engine.scene_manager.active_scene = scene
        raw_events = [
            _raw_event(pygame.KEYDOWN, key=pygame.K_a),
            _raw_event(pygame.KEYUP, key=pygame.K_a),
        ]
        mocker.patch('pygame.event.get', return_value=raw_events)

        assert engine.process_events() is True
        assert scene.raw_events == raw_events

    @pytest.mark.draws_frames
    def test_a_raw_event_game_gets_its_events_in_a_running_frame(self):
        """In a game that is really running, a frame hands the raw-event scene its events."""
        with running_game(RawEventGame) as manager:
            step(manager, _raw_event(pygame.KEYDOWN, key=pygame.K_a, scancode=4, mod=0))
            scene = manager.active_scene

        assert isinstance(scene, RawEventGame)
        assert [
            (event.type, event.key) for event in scene.raw_events if event.type == pygame.KEYDOWN
        ] == [(pygame.KEYDOWN, pygame.K_a)]

    def test_the_engine_keeps_no_active_scene_of_its_own(self, mocker):
        """The scene manager's active scene is the only one, so no copy can go stale.

        A copy the engine kept (``_active_scene``) was never assigned in a run, and tests that
        set it by hand passed while raw-event scenes got nothing.
        """
        engine = _make_engine(mocker)

        assert not hasattr(engine, '_active_scene')

    def test_process_events_raw_event_scene_receives_every_event_in_order(self, mocker):
        """A scene with process_event receives all N events of a batch, in order."""
        engine = _make_engine(mocker)
        raw_events = [
            _raw_event(pygame.KEYDOWN, key=pygame.K_a),
            _raw_event(pygame.MOUSEMOTION, pos=(1, 2)),
            _raw_event(pygame.KEYUP, key=pygame.K_a),
        ]
        mocker.patch('pygame.event.get', return_value=raw_events)
        mock_scene = mocker.Mock()
        engine.scene_manager.active_scene = mock_scene

        result = engine.process_events()

        assert [call.args[0] for call in mock_scene.process_event.call_args_list] == raw_events
        assert result is True

    def test_process_events_unmapped_type_after_handled_event_is_unhandled(self, mocker):
        """A type missing from the engine's event_handlers never inherits the previous result."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock(spec=[])  # No process_event
        unmapped_event_type = OTHER_UNMAPPED_EVENT_TYPE
        assert unmapped_event_type not in engine.event_handlers

        raw_events = [
            _raw_event(pygame.KEYDOWN, key=pygame.K_a),
            _raw_event(unmapped_event_type),
        ]
        mocker.patch('pygame.event.get', return_value=raw_events)
        mocker.patch.dict(engine.event_handlers, {pygame.KEYDOWN: mocker.Mock(return_value=True)})
        mock_unimplemented = mocker.patch.object(engine, 'process_unimplemented_event')

        result = engine.process_events()

        mock_unimplemented.assert_called_once()
        assert mock_unimplemented.call_args.args[0].type == unmapped_event_type
        assert result is False

    def test_process_events_returns_true_only_when_every_event_handled(self, mocker):
        """The return value is True only if every event of the batch was handled."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock(spec=[])  # No process_event
        raw_events = [
            _raw_event(pygame.KEYDOWN, key=pygame.K_a),
            _raw_event(pygame.KEYUP, key=pygame.K_a),
        ]
        mocker.patch('pygame.event.get', return_value=raw_events)
        mocker.patch.dict(
            engine.event_handlers,
            {
                pygame.KEYDOWN: mocker.Mock(return_value=True),
                pygame.KEYUP: mocker.Mock(return_value=True),
            },
        )
        mock_unimplemented = mocker.patch.object(engine, 'process_unimplemented_event')

        assert engine.process_events() is True
        mock_unimplemented.assert_not_called()

        # A handled event after an unhandled one does not turn the result back to True
        mocker.patch('pygame.event.get', return_value=list(reversed(raw_events)))
        engine.event_handlers[pygame.KEYUP] = mocker.Mock(return_value=False)

        assert engine.process_events() is False
        mock_unimplemented.assert_called_once()

    def test_process_events_returns_false_when_every_event_is_discarded(self, mocker):
        """No event dispatched (all discarded) is reported as False, like an empty batch."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock(spec=[])  # No process_event
        raw_events = [_raw_event(pygame.KEYDOWN, key=pygame.K_a)]
        mocker.patch('pygame.event.get', return_value=raw_events)
        key_down_handler = mocker.Mock(return_value=True)
        mocker.patch.dict(engine.event_handlers, {pygame.KEYDOWN: key_down_handler})
        mock_unimplemented = mocker.patch.object(engine, 'process_unimplemented_event')

        result = engine.process_events(should_discard=lambda _event: True)

        assert result is False
        key_down_handler.assert_not_called()
        mock_unimplemented.assert_not_called()

    def test_process_events_discards_only_matching_events(self, mocker):
        """Kept events are dispatched and decide the result; discarded ones do not count."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock(spec=[])  # No process_event
        raw_events = [
            _raw_event(pygame.KEYDOWN, key=pygame.K_a),
            _raw_event(pygame.KEYUP, key=pygame.K_a),
        ]
        mocker.patch('pygame.event.get', return_value=raw_events)
        key_down_handler = mocker.Mock(return_value=True)
        key_up_handler = mocker.Mock(return_value=True)
        mocker.patch.dict(
            engine.event_handlers,
            {pygame.KEYDOWN: key_down_handler, pygame.KEYUP: key_up_handler},
        )

        result = engine.process_events(should_discard=lambda event: event.type == pygame.KEYDOWN)

        assert result is True
        key_down_handler.assert_not_called()
        key_up_handler.assert_called_once()


class TestHandleEventAdditionalPaths:
    """Test GameEngine.handle_event additional code paths."""

    def test_handle_event_no_scene(self, mocker):
        """Test handle_event when active_scene is None."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = None
        engine.scene_manager.handle_event = mocker.Mock()

        event = events.KeyEvent(pygame.KEYDOWN, key=pygame.K_q)

        engine.handle_event(event)
        assert engine.scene_manager.quit_requested is True

    def test_handle_event_with_unfocused_sprites(self, mocker):
        """Test handle_event with sprites that are not focused."""
        engine = _make_engine(mocker)
        mock_sprite = mocker.Mock()
        mock_sprite.is_active = False  # Not focused
        engine.scene_manager.active_scene = mocker.Mock()
        engine.scene_manager.active_scene.all_sprites = [mock_sprite]
        engine.scene_manager.handle_event = mocker.Mock()

        event = events.KeyEvent(pygame.KEYDOWN, key=pygame.K_a)

        engine.handle_event(event)
        engine.scene_manager.handle_event.assert_called_once_with(event)

    def test_handle_event_non_key_event_passes_to_scene_manager(
        self,
        mocker,
    ):
        """Test non-KEYDOWN events always pass to scene_manager."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock()
        engine.scene_manager.active_scene.all_sprites = []
        engine.scene_manager.handle_event = mocker.Mock()

        event = events.MouseButtonEvent(pygame.MOUSEBUTTONDOWN)

        engine.handle_event(event)
        engine.scene_manager.handle_event.assert_called_once_with(event)

    def test_handle_event_quit_event(self, mocker):
        """Test QUIT event sets quit_requested without passing to scene_manager."""
        engine = _make_engine(mocker)
        engine.scene_manager.handle_event = mocker.Mock()

        event = events.HashableEvent(pygame.QUIT)

        engine.handle_event(event)
        assert engine.scene_manager.quit_requested is True
        engine.scene_manager.handle_event.assert_not_called()


class TestInitializeIcon:
    """Test GameEngine.initialize_icon class method."""

    def test_initialize_icon_with_none(self):
        """Test initialize_icon with None does nothing."""
        original_icon = GameEngine.icon
        GameEngine.initialize_icon(None)
        assert GameEngine.icon is original_icon

    def test_initialize_icon_with_surface(self, mocker):
        """Test initialize_icon with a Surface sets it directly."""
        mock_surface = pygame.Surface((32, 32))
        GameEngine.initialize_icon(mock_surface)
        assert GameEngine.icon is mock_surface

    def test_initialize_icon_with_path(self):
        """A missing icon file is ignored: the icon stays as it was."""
        original_icon = GameEngine.icon

        GameEngine.initialize_icon(Path('/nonexistent/icon.png'))

        assert GameEngine.icon is original_icon

    def test_initialize_icon_loads_an_image_file(self, tmp_path):
        """An icon path is loaded with the real image loader."""
        icon_path = tmp_path / 'icon.png'
        drawn_icon = pygame.Surface((16, 16))
        drawn_icon.fill((200, 40, 90))
        pygame.image.save(drawn_icon, icon_path)

        GameEngine.initialize_icon(str(icon_path))

        assert isinstance(GameEngine.icon, pygame.Surface)
        assert GameEngine.icon.get_size() == (16, 16)
        assert GameEngine.icon.get_at((8, 8))[:3] == (200, 40, 90)


class TestSetCursorWithCustomCursor:
    """Test GameEngine.set_cursor with a custom cursor."""

    def test_set_cursor_with_custom_cursor(self):
        """set_cursor makes a custom cursor the real active cursor."""
        custom_cursor = [
            'XX      ',
            'XXX     ',
            'XXXX    ',
            'XX.XX   ',
            'XX..XX  ',
            'XX...XX ',
            'XX....XX',
            'XXXXXXXX',
        ]
        result = GameEngine.set_cursor(cursor=custom_cursor)
        assert result == custom_cursor
        _assert_active_cursor_is(custom_cursor)


class TestInitializeEventManagers:
    """Test GameEngine._initialize_event_managers method."""

    @pytest.mark.usefixtures('event_blocking_restored')
    def test_initialize_event_managers_sets_up_all_managers(self, mocker):
        """_initialize_event_managers builds every manager on the real scene manager and devices.

        Input mode auto (the default) builds both gamepad managers and leaves controller events
        allowed at SDL; the devices are stand-ins (no test machine is assumed to have any).
        """
        from glitchygames.events.audio import AudioEventManager
        from glitchygames.events.keyboard import KeyboardEventManager
        from glitchygames.events.mouse import MouseEventManager
        from glitchygames.events.window import WindowEventManager

        engine = _make_engine(mocker)
        # As GameEngine.start() does before it builds the managers (the game_engine setter)
        engine.scene_manager.engine_options = engine.options
        install_stand_in_devices(descriptors=[STAND_IN_STICK, STAND_IN_PAD])

        engine._initialize_event_managers()

        assert isinstance(engine.audio_manager, AudioEventManager)
        assert isinstance(engine.keyboard_manager, KeyboardEventManager)
        assert isinstance(engine.mouse_manager, MouseEventManager)
        assert isinstance(engine.window_manager, WindowEventManager)
        for manager in (
            engine.app_manager,
            engine.drop_manager,
            engine.touch_manager,
            engine.font_manager,
            engine.game_manager,
            engine.joystick_manager,
            engine.midi_manager,
        ):
            assert manager is not None
        assert engine.options['input_mode'] == 'auto'
        assert engine.controller_manager is not None
        assert not any(
            pygame.event.get_blocked(event_type) for event_type in events.CONTROLLER_EVENTS
        )
        # Both devices, the mapped pad with its controller layer (glitchygames/input/
        # input_devices.py)
        assert engine.input_devices.input_mode is InputMode.AUTO
        assert {
            device.instance_id: device.controller is not None for device in engine.input_devices
        } == {STAND_IN_STICK.instance_id: False, STAND_IN_PAD.instance_id: True}

    @pytest.mark.usefixtures('event_blocking_restored')
    def test_joystick_mode_blocks_controller_events_and_builds_no_controller_manager(self, mocker):
        """--input-mode joystick: no controller manager, and SDL drops controller events.

        The lone pad is the device seen, on its joystick layer only. (STAND_IN_PAD alone was
        at device index 1 while counted as one device, so the engine opened index 0 and saw
        an 'Unrecorded device 0' stand-in instead; stand_in_registry numbers it 0 now.)
        """
        engine = _make_engine(mocker, '--input-mode', 'joystick')
        engine.scene_manager.engine_options = engine.options
        install_stand_in_devices(descriptors=[STAND_IN_PAD])

        engine._initialize_event_managers()

        assert engine.controller_manager is None
        assert all(pygame.event.get_blocked(event_type) for event_type in events.CONTROLLER_EVENTS)
        assert [(device.instance_id, device.controller) for device in engine.input_devices] == [
            (STAND_IN_PAD.instance_id, None)
        ]

    @pytest.mark.usefixtures('event_blocking_restored')
    @pytest.mark.parametrize('input_mode', list(InputMode))
    def test_a_controller_manager_exactly_when_the_mode_dispatches_controller_events(
        self, mocker, input_mode
    ):
        """The engine's rule (input_devices.dispatched_layer) decides the controller manager.

        Some device dispatches controller-layer events in the mode: a manager, and SDL's
        controller events allowed. None does: no manager, and the events blocked.
        """
        engine = _make_engine(mocker, '--input-mode', input_mode.value)
        engine.scene_manager.engine_options = engine.options
        install_stand_in_devices(descriptors=[STAND_IN_PAD])
        controller_layer_dispatched = DeviceLayer.CONTROLLER in {
            dispatched_layer(input_mode=input_mode, mapped=mapped) for mapped in (True, False)
        }

        engine._initialize_event_managers()

        assert (engine.controller_manager is not None) is controller_layer_dispatched
        assert [
            pygame.event.get_blocked(event_type) for event_type in events.CONTROLLER_EVENTS
        ] == [not controller_layer_dispatched] * len(events.CONTROLLER_EVENTS)


class TestStartMethod:
    """Test GameEngine.start method paths."""

    def test_start_with_no_game_raises(self, mocker):
        """Test start raises RuntimeError when game is None."""
        engine = _make_engine(mocker)
        engine.game = None

        with pytest.raises(RuntimeError, match='Game not initialized'):
            engine.start()

        # Re-init pygame for other tests
        pygame.init()
        show_canvas_on_new_display()


class TestResolveSceneNameForError:
    """Test _resolve_scene_name_for_error additional paths."""

    def test_previous_scene_with_no_name(self, mocker):
        """Test falls back to class name when previous scene has NAME=None."""
        engine = _make_engine(mocker)
        engine.scene_manager = mocker.Mock()
        engine.scene_manager.active_scene = None
        engine.scene_manager.previous_scene = mocker.Mock()
        engine.scene_manager.previous_scene.NAME = None
        engine.scene_manager.previous_scene.__class__.__name__ = 'FallbackPrevScene'

        result = engine._resolve_scene_name_for_error()
        assert result == 'FallbackPrevScene'


class TestProcessTextEventUnhandled:
    """Test GameEngine.process_text_event returns False path (line 1250)."""

    def test_unhandled_text_event_returns_false(self, mocker):
        """Test process_text_event returns False for unhandled text event types."""
        engine = _make_engine(mocker)

        event = events.HashableEvent(99999)  # Not TEXTEDITING or TEXTINPUT

        result = engine.process_text_event(event)
        assert result is False


# ---------------------------------------------------------------------------
# From test_engine_deeper_coverage.py
# ---------------------------------------------------------------------------


class TestProcessAudioEvent:
    """Test GameEngine.process_audio_event dispatcher."""

    def test_audio_device_added(self, mocker):
        """Test process_audio_event dispatches AUDIODEVICEADDED."""
        engine = _make_engine(mocker)
        engine.audio_manager = mocker.Mock()

        event = events.AudioDeviceEvent(pygame.AUDIODEVICEADDED)

        result = engine.process_audio_event(event)
        assert result is True
        engine.audio_manager.on_audio_device_added_event.assert_called_once_with(event)

    def test_audio_device_removed(self, mocker):
        """Test process_audio_event dispatches AUDIODEVICEREMOVED."""
        engine = _make_engine(mocker)
        engine.audio_manager = mocker.Mock()

        event = events.AudioDeviceEvent(pygame.AUDIODEVICEREMOVED)

        result = engine.process_audio_event(event)
        assert result is True
        engine.audio_manager.on_audio_device_removed_event.assert_called_once_with(event)

    def test_audio_unhandled_event_returns_false(self, mocker):
        """Test process_audio_event returns False for unknown audio events."""
        engine = _make_engine(mocker)
        engine.audio_manager = mocker.Mock()

        event = events.HashableEvent(99999)  # Unknown event type

        result = engine.process_audio_event(event)
        assert result is False


class TestProcessAppEvent:
    """Test GameEngine.process_app_event dispatcher."""

    def test_app_did_enter_background(self, mocker):
        """Test process_app_event dispatches APP_DIDENTERBACKGROUND."""
        engine = _make_engine(mocker)
        engine.app_manager = mocker.Mock()

        event = events.HashableEvent(pygame.APP_DIDENTERBACKGROUND)

        result = engine.process_app_event(event)
        assert result is True
        engine.app_manager.on_app_did_enter_background_event.assert_called_once_with(event)

    def test_app_did_enter_foreground(self, mocker):
        """Test process_app_event dispatches APP_DIDENTERFOREGROUND."""
        engine = _make_engine(mocker)
        engine.app_manager = mocker.Mock()

        event = events.HashableEvent(pygame.APP_DIDENTERFOREGROUND)

        result = engine.process_app_event(event)
        assert result is True
        engine.app_manager.on_app_did_enter_foreground_event.assert_called_once_with(event)

    def test_app_will_enter_background(self, mocker):
        """Test process_app_event dispatches APP_WILLENTERBACKGROUND."""
        engine = _make_engine(mocker)
        engine.app_manager = mocker.Mock()

        event = events.HashableEvent(pygame.APP_WILLENTERBACKGROUND)

        result = engine.process_app_event(event)
        assert result is True

    def test_app_will_enter_foreground(self, mocker):
        """Test process_app_event dispatches APP_WILLENTERFOREGROUND."""
        engine = _make_engine(mocker)
        engine.app_manager = mocker.Mock()

        event = events.HashableEvent(pygame.APP_WILLENTERFOREGROUND)

        result = engine.process_app_event(event)
        assert result is True

    def test_app_low_memory(self, mocker):
        """Test process_app_event dispatches APP_LOWMEMORY."""
        engine = _make_engine(mocker)
        engine.app_manager = mocker.Mock()

        event = events.HashableEvent(pygame.APP_LOWMEMORY)

        result = engine.process_app_event(event)
        assert result is True
        engine.app_manager.on_app_low_memory_event.assert_called_once_with(event)

    def test_app_terminating(self, mocker):
        """Test process_app_event dispatches APP_TERMINATING."""
        engine = _make_engine(mocker)
        engine.app_manager = mocker.Mock()

        event = events.HashableEvent(pygame.APP_TERMINATING)

        result = engine.process_app_event(event)
        assert result is True
        engine.app_manager.on_app_terminating_event.assert_called_once_with(event)

    def test_app_unhandled_returns_false(self, mocker):
        """Test process_app_event returns False for unknown app events."""
        engine = _make_engine(mocker)
        engine.app_manager = mocker.Mock()

        event = events.HashableEvent(99999)

        result = engine.process_app_event(event)
        assert result is False


class TestProcessDropEvent:
    """Test GameEngine.process_drop_event dispatcher."""

    def test_drop_begin(self, mocker):
        """Test process_drop_event dispatches DROPBEGIN."""
        engine = _make_engine(mocker)
        engine.drop_manager = mocker.Mock()

        event = events.DropEvent(pygame.DROPBEGIN)

        result = engine.process_drop_event(event)
        assert result is True
        engine.drop_manager.on_drop_begin_event.assert_called_once_with(event)

    def test_drop_complete(self, mocker):
        """Test process_drop_event dispatches DROPCOMPLETE."""
        engine = _make_engine(mocker)
        engine.drop_manager = mocker.Mock()

        event = events.DropEvent(pygame.DROPCOMPLETE)

        result = engine.process_drop_event(event)
        assert result is True

    def test_drop_file(self, mocker):
        """Test process_drop_event dispatches DROPFILE."""
        engine = _make_engine(mocker)
        engine.drop_manager = mocker.Mock()

        event = events.DropFileEvent(pygame.DROPFILE)

        result = engine.process_drop_event(event)
        assert result is True

    def test_drop_text(self, mocker):
        """Test process_drop_event dispatches DROPTEXT."""
        engine = _make_engine(mocker)
        engine.drop_manager = mocker.Mock()

        event = events.DropTextEvent(pygame.DROPTEXT)

        result = engine.process_drop_event(event)
        assert result is True

    def test_drop_unhandled_returns_false(self, mocker):
        """Test process_drop_event returns False for unknown drop events."""
        engine = _make_engine(mocker)
        engine.drop_manager = mocker.Mock()

        event = events.HashableEvent(99999)

        result = engine.process_drop_event(event)
        assert result is False


class TestProcessTouchEvent:
    """Test GameEngine.process_touch_event dispatcher."""

    def test_finger_down(self, mocker):
        """Test process_touch_event dispatches FINGERDOWN."""
        engine = _make_engine(mocker)
        engine.touch_manager = mocker.Mock()

        event = events.TouchFingerEvent(pygame.FINGERDOWN)

        result = engine.process_touch_event(event)
        assert result is True
        engine.touch_manager.on_touch_down_event.assert_called_once_with(event)

    def test_finger_up(self, mocker):
        """Test process_touch_event dispatches FINGERUP."""
        engine = _make_engine(mocker)
        engine.touch_manager = mocker.Mock()

        event = events.TouchFingerEvent(pygame.FINGERUP)

        result = engine.process_touch_event(event)
        assert result is True

    def test_finger_motion(self, mocker):
        """Test process_touch_event dispatches FINGERMOTION."""
        engine = _make_engine(mocker)
        engine.touch_manager = mocker.Mock()

        event = events.TouchFingerEvent(pygame.FINGERMOTION)

        result = engine.process_touch_event(event)
        assert result is True

    def test_touch_unhandled_returns_false(self, mocker):
        """Test process_touch_event returns False for unknown touch events."""
        engine = _make_engine(mocker)
        engine.touch_manager = mocker.Mock()

        event = events.HashableEvent(99999)

        result = engine.process_touch_event(event)
        assert result is False


class TestProcessMouseEvent:
    """Test GameEngine.process_mouse_event dispatcher."""

    def test_mouse_motion(self, mocker):
        """Test process_mouse_event dispatches MOUSEMOTION."""
        engine = _make_engine(mocker)
        engine.mouse_manager = mocker.Mock()

        event = events.MouseMotionEvent(pygame.MOUSEMOTION)

        result = engine.process_mouse_event(event)
        assert result is True
        engine.mouse_manager.on_mouse_motion_event.assert_called_once_with(event)

    def test_mouse_button_up(self, mocker):
        """Test process_mouse_event dispatches MOUSEBUTTONUP."""
        engine = _make_engine(mocker)
        engine.mouse_manager = mocker.Mock()

        event = events.MouseButtonEvent(pygame.MOUSEBUTTONUP)

        result = engine.process_mouse_event(event)
        assert result is True

    def test_mouse_button_down(self, mocker):
        """Test process_mouse_event dispatches MOUSEBUTTONDOWN."""
        engine = _make_engine(mocker)
        engine.mouse_manager = mocker.Mock()

        event = events.MouseButtonEvent(pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 100))

        result = engine.process_mouse_event(event)
        assert result is True

    def test_mouse_wheel(self, mocker):
        """Test process_mouse_event dispatches MOUSEWHEEL."""
        engine = _make_engine(mocker)
        engine.mouse_manager = mocker.Mock()

        event = events.MouseWheelEvent(pygame.MOUSEWHEEL)

        result = engine.process_mouse_event(event)
        assert result is True

    def test_mouse_unhandled_returns_false(self, mocker):
        """Test process_mouse_event returns False for unknown mouse events."""
        engine = _make_engine(mocker)
        engine.mouse_manager = mocker.Mock()

        event = events.HashableEvent(99999)

        result = engine.process_mouse_event(event)
        assert result is False


class TestProcessKeyboardEvent:
    """Test GameEngine.process_keyboard_event dispatcher."""

    def test_key_down(self, mocker):
        """Test process_keyboard_event dispatches KEYDOWN."""
        engine = _make_engine(mocker)
        engine.keyboard_manager = mocker.Mock()

        event = events.KeyEvent(pygame.KEYDOWN)

        result = engine.process_keyboard_event(event)
        assert result is True
        engine.keyboard_manager.on_key_down_event.assert_called_once_with(event)

    def test_key_up(self, mocker):
        """Test process_keyboard_event dispatches KEYUP."""
        engine = _make_engine(mocker)
        engine.keyboard_manager = mocker.Mock()

        event = events.KeyEvent(pygame.KEYUP)

        result = engine.process_keyboard_event(event)
        assert result is True

    def test_keyboard_unhandled_returns_false(self, mocker):
        """Test process_keyboard_event returns False for unknown keyboard events."""
        engine = _make_engine(mocker)
        engine.keyboard_manager = mocker.Mock()

        event = events.HashableEvent(99999)

        result = engine.process_keyboard_event(event)
        assert result is False


class DeviceRecordingGame(EngineTestGame):
    """A game scene recording the gamepad events and device notices the engine sends it."""

    def __init__(self, options=None, groups=None):
        """Start with nothing received."""
        super().__init__(options=options, groups=groups)
        self.received: list[tuple[str, events.HashableEvent]] = []
        self.devices_added: list[int] = []
        self.devices_removed: list[int] = []

    def on_input_device_added(self, *, device):
        self.devices_added.append(device.instance_id)

    def on_input_device_removed(self, *, device):
        self.devices_removed.append(device.instance_id)

    def on_joy_axis_motion_event(self, event):
        self.received.append(('on_joy_axis_motion_event', event))

    def on_joy_ball_motion_event(self, event):
        self.received.append(('on_joy_ball_motion_event', event))

    def on_joy_hat_motion_event(self, event):
        self.received.append(('on_joy_hat_motion_event', event))

    def on_joy_button_down_event(self, event):
        self.received.append(('on_joy_button_down_event', event))

    def on_joy_button_up_event(self, event):
        self.received.append(('on_joy_button_up_event', event))

    def on_joy_device_added_event(self, event):
        self.received.append(('on_joy_device_added_event', event))

    def on_joy_device_removed_event(self, event):
        self.received.append(('on_joy_device_removed_event', event))

    def on_controller_axis_motion_event(self, event):
        self.received.append(('on_controller_axis_motion_event', event))

    def on_controller_button_down_event(self, event):
        self.received.append(('on_controller_button_down_event', event))

    def on_controller_button_up_event(self, event):
        self.received.append(('on_controller_button_up_event', event))

    def on_controller_touchpad_down_event(self, event):
        self.received.append(('on_controller_touchpad_down_event', event))

    def on_controller_touchpad_motion_event(self, event):
        self.received.append(('on_controller_touchpad_motion_event', event))

    def on_controller_touchpad_up_event(self, event):
        self.received.append(('on_controller_touchpad_up_event', event))

    def on_controller_sensor_update_event(self, event):
        self.received.append(('on_controller_sensor_update_event', event))

    def on_controller_device_added_event(self, event):
        self.received.append(('on_controller_device_added_event', event))

    def on_controller_device_removed_event(self, event):
        self.received.append(('on_controller_device_removed_event', event))

    def on_controller_device_remapped_event(self, event):
        self.received.append(('on_controller_device_remapped_event', event))


class EveryTypeGame(DeviceRecordingGame):
    """The game of the sweep over every event type: it ignores the types Scene leaves to games."""

    def on_mouse_motion_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_mouse_button_up_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_mouse_wheel_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_drop_begin_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_drop_file_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_drop_text_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_drop_complete_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_app_terminating_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_app_low_memory_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_app_will_enter_background_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_app_did_enter_background_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_app_will_enter_foreground_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_app_did_enter_foreground_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_midi_in_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""

    def on_midi_out_event(self, event):
        """Ignore it: the sweep asks the engine's table, not the scene."""


def received_handler_names(scene: DeviceRecordingGame) -> list[str]:
    """Return the handlers a DeviceRecordingGame had called so far, in order.

    Returns:
        The handler names.

    """
    return [handler_name for handler_name, _event in scene.received]


@pytest.fixture
def event_blocking_restored():
    """Put back the event types the managers block and allow (controller events, mostly).

    Yields:
        None, while the test runs.

    """
    blocked_before = [
        pygame.event.get_blocked(event_type) for event_type in range(pygame.NUMEVENTS)
    ]
    yield
    for event_type, was_blocked in enumerate(blocked_before):
        if was_blocked:
            pygame.event.set_blocked(event_type)
        else:
            pygame.event.set_allowed(event_type)


def _engine_with_devices(
    mocker, *, input_mode='auto', plugged_in_at_start=True, game_class=DeviceRecordingGame
):
    """Build the engine's real managers on stand-in devices, with ``game_class`` active.

    The devices are STAND_IN_STICK (unmapped) and STAND_IN_PAD (a mapped game pad), through
    the devices door (tests/input/stand_in_devices.py).

    Returns:
        The engine and its active scene.

    """
    engine = _make_engine(mocker, '--input-mode', input_mode)
    # As GameEngine.start() does before it builds the managers
    engine.scene_manager.game_engine = engine
    install_stand_in_devices(
        descriptors=[STAND_IN_STICK, STAND_IN_PAD], plugged_in_at_start=plugged_in_at_start
    )
    engine._initialize_event_managers()
    scene = game_class(options=engine.options)
    engine.scene_manager.switch_to_scene(scene)
    return engine, scene


# One input event of each joystick-layer type, as pygame delivers them, by instance id
def _joystick_input_events(instance_id):
    return [
        events.JoyAxisEvent(pygame.JOYAXISMOTION, instance_id=instance_id, axis=0, value=0.5),
        events.JoyBallEvent(pygame.JOYBALLMOTION, instance_id=instance_id, ball=0, rel=(1, 2)),
        events.JoyHatEvent(pygame.JOYHATMOTION, instance_id=instance_id, hat=0, value=(0, 1)),
        events.JoyButtonEvent(pygame.JOYBUTTONDOWN, instance_id=instance_id, button=1),
        events.JoyButtonEvent(pygame.JOYBUTTONUP, instance_id=instance_id, button=1),
    ]


# One input event of each controller-layer type, as pygame delivers them, by instance id
def _controller_input_events(instance_id):
    touch = {'touch_id': 0, 'finger_id': 0, 'x': 0.5, 'y': 0.5, 'pressure': 1.0}
    return [
        events.ControllerAxisEvent(
            pygame.CONTROLLERAXISMOTION, instance_id=instance_id, axis=0, value=1000
        ),
        events.ControllerButtonEvent(
            pygame.CONTROLLERBUTTONDOWN, instance_id=instance_id, button=0
        ),
        events.ControllerButtonEvent(pygame.CONTROLLERBUTTONUP, instance_id=instance_id, button=0),
        events.ControllerTouchpadEvent(
            pygame.CONTROLLERTOUCHPADDOWN, instance_id=instance_id, **touch
        ),
        events.ControllerTouchpadEvent(
            pygame.CONTROLLERTOUCHPADMOTION, instance_id=instance_id, **touch
        ),
        events.ControllerTouchpadEvent(
            pygame.CONTROLLERTOUCHPADUP, instance_id=instance_id, **touch
        ),
        events.HashableEvent(
            pygame.CONTROLLERSENSORUPDATE, instance_id=instance_id, sensor=1, data=(0.0, 0.0, 0.0)
        ),
    ]


JOYSTICK_HANDLER_NAMES = [
    'on_joy_axis_motion_event',
    'on_joy_ball_motion_event',
    'on_joy_hat_motion_event',
    'on_joy_button_down_event',
    'on_joy_button_up_event',
]
CONTROLLER_HANDLER_NAMES = [
    'on_controller_axis_motion_event',
    'on_controller_button_down_event',
    'on_controller_button_up_event',
    'on_controller_touchpad_down_event',
    'on_controller_touchpad_motion_event',
    'on_controller_touchpad_up_event',
    'on_controller_sensor_update_event',
]


@pytest.mark.usefixtures('event_blocking_restored')
class TestProcessJoystickEvent:
    """GameEngine.process_joystick_event: the joystick layer of every device the game sees."""

    def test_an_unmapped_joysticks_events_reach_the_scene(self, mocker):
        """Every joystick input event of an unmapped joystick is dispatched, in order."""
        engine, scene = _engine_with_devices(mocker)

        results = [
            engine.process_joystick_event(event)
            for event in _joystick_input_events(STAND_IN_STICK.instance_id)
        ]

        assert results == [True] * len(JOYSTICK_HANDLER_NAMES)
        assert received_handler_names(scene) == JOYSTICK_HANDLER_NAMES

    def test_a_mapped_pads_joystick_events_are_dropped(self, mocker):
        """A mapped pad dispatches its controller events only: its joystick events are dropped.

        Dropped events count as handled (deliberately not dispatched, never unhandled).
        """
        engine, scene = _engine_with_devices(mocker)

        results = [
            engine.process_joystick_event(event)
            for event in _joystick_input_events(STAND_IN_PAD.instance_id)
        ]

        assert results == [True] * len(JOYSTICK_HANDLER_NAMES)
        assert scene.received == []

    def test_events_of_a_device_the_game_does_not_see_are_dropped(self, mocker):
        """An instance id the registry does not hold reaches nothing (and raises nothing)."""
        engine, scene = _engine_with_devices(mocker)

        assert engine.process_joystick_event(
            events.JoyButtonEvent(pygame.JOYBUTTONDOWN, instance_id=77, button=0)
        )
        assert scene.received == []

    def test_joystick_mode_dispatches_every_devices_joystick_events(self, mocker):
        """--input-mode joystick: a mapped pad is read on its joystick layer only."""
        engine, scene = _engine_with_devices(mocker, input_mode='joystick')
        # The pad has no trackball, so SDL never sends it a ball motion
        pad_events = [
            event
            for event in _joystick_input_events(STAND_IN_PAD.instance_id)
            if event.type != pygame.JOYBALLMOTION
        ]

        for event in pad_events:
            engine.process_joystick_event(event)

        assert received_handler_names(scene) == [
            name for name in JOYSTICK_HANDLER_NAMES if name != 'on_joy_ball_motion_event'
        ]
        assert [device.controller for device in engine.input_devices] == [None, None]

    def test_controller_mode_hides_an_unmapped_joystick(self, mocker):
        """--input-mode controller: an unmapped joystick is not seen; its events are dropped."""
        engine, scene = _engine_with_devices(mocker, input_mode='controller')

        for event in _joystick_input_events(STAND_IN_STICK.instance_id):
            engine.process_joystick_event(event)

        assert scene.received == []
        assert [device.instance_id for device in engine.input_devices] == [STAND_IN_PAD.instance_id]

    def test_a_hot_plugged_joystick_is_announced_then_removed(self, mocker):
        """Device added and removed: the managers' events, then the scene's device notices."""
        engine, scene = _engine_with_devices(mocker, plugged_in_at_start=False)
        assert list(engine.input_devices) == []

        engine.process_joystick_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, device_index=0, guid='g')
        )
        added = engine.input_devices.get(instance_id=STAND_IN_STICK.instance_id)
        engine.process_joystick_event(
            events.JoyDeviceRemovedEvent(
                pygame.JOYDEVICEREMOVED, instance_id=STAND_IN_STICK.instance_id
            )
        )

        assert added is not None
        assert added.name == STAND_IN_STICK.name
        assert received_handler_names(scene) == [
            'on_joy_device_added_event',
            'on_joy_device_removed_event',
        ]
        assert scene.devices_added == [STAND_IN_STICK.instance_id]
        assert scene.devices_removed == [STAND_IN_STICK.instance_id]
        assert list(engine.input_devices) == []

    def test_joystick_unhandled_returns_false(self, mocker):
        """An event type the joystick dispatcher does not know is not handled."""
        engine, _scene = _engine_with_devices(mocker)

        assert engine.process_joystick_event(events.HashableEvent(99999)) is False


@pytest.mark.usefixtures('event_blocking_restored')
class TestProcessControllerEvent:
    """GameEngine.process_controller_event: the controller layer of every mapped pad."""

    def test_a_mapped_pads_controller_events_reach_the_scene(self, mocker):
        """Every controller input event of a mapped pad is dispatched, in order."""
        engine, scene = _engine_with_devices(mocker)

        results = [
            engine.process_controller_event(event)
            for event in _controller_input_events(STAND_IN_PAD.instance_id)
        ]

        assert results == [True] * len(CONTROLLER_HANDLER_NAMES)
        assert received_handler_names(scene) == CONTROLLER_HANDLER_NAMES

    def test_controller_events_of_a_device_without_a_controller_layer_are_dropped(self, mocker):
        """An unmapped joystick has no controller layer: such events reach nothing."""
        engine, scene = _engine_with_devices(mocker)

        for event in _controller_input_events(STAND_IN_STICK.instance_id):
            assert engine.process_controller_event(event) is True

        assert scene.received == []

    def test_a_hot_plugged_pad_is_announced_once_with_both_layers(self, mocker):
        """A mapped pad arrives twice (joystick, then controller) and leaves twice: one notice each.

        Its remapping reaches the scene's handler by instance id (BUGS.md #181).
        """
        engine, scene = _engine_with_devices(mocker, plugged_in_at_start=False)
        pad_id = STAND_IN_PAD.instance_id

        engine.process_joystick_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, device_index=1, guid='g')
        )
        announced_after_joystick = list(scene.devices_added)
        engine.process_controller_event(
            events.ControllerDeviceAddedEvent(
                pygame.CONTROLLERDEVICEADDED, device_index=1, guid='g'
            )
        )
        pad = engine.input_devices.get(instance_id=pad_id)
        engine.process_controller_event(
            events.ControllerDeviceEvent(pygame.CONTROLLERDEVICEREMAPPED, instance_id=pad_id)
        )
        engine.process_joystick_event(
            events.JoyDeviceRemovedEvent(pygame.JOYDEVICEREMOVED, instance_id=pad_id)
        )
        removed_after_joystick = list(scene.devices_removed)
        engine.process_controller_event(
            events.ControllerDeviceEvent(pygame.CONTROLLERDEVICEREMOVED, instance_id=pad_id)
        )

        assert announced_after_joystick == []
        assert scene.devices_added == [pad_id]
        assert pad is not None
        assert pad.controller is not None
        assert removed_after_joystick == []
        assert scene.devices_removed == [pad_id]
        assert received_handler_names(scene) == [
            'on_joy_device_added_event',
            'on_controller_device_added_event',
            'on_controller_device_remapped_event',
            'on_joy_device_removed_event',
            'on_controller_device_removed_event',
        ]

    def test_controller_event_in_joystick_mode_is_not_handled(self, mocker):
        """Joystick input mode has no controller manager: controller events are not handled."""
        engine, _scene = _engine_with_devices(mocker, input_mode='joystick')

        assert engine.controller_manager is None
        assert (
            engine.process_controller_event(
                events.ControllerButtonEvent(pygame.CONTROLLERBUTTONDOWN, instance_id=9, button=0)
            )
            is False
        )

    def test_controller_unhandled_returns_false(self, mocker):
        """An event type the controller dispatcher does not know is not handled."""
        engine, _scene = _engine_with_devices(mocker)

        assert engine.process_controller_event(events.HashableEvent(99999)) is False


# A played recording's devices: the stand-ins' kinds and counts, other instance ids
RECORDED_STICK = dataclasses.replace(STAND_IN_STICK, instance_id=40)
RECORDED_PAD = dataclasses.replace(STAND_IN_PAD, device_index=0, instance_id=41)
# A stick the recording plugs in while it plays (device index 1, after RECORDED_STICK)
RECORDED_LATE_STICK = dataclasses.replace(STAND_IN_STICK, device_index=1, instance_id=42)


def _playback_door(mocker, *, descriptors, answers):
    """Make a played recording's devices door the active one, as a playback scope pushes it.

    Returns:
        The door.

    """
    registry = ReplayDeviceRegistry(descriptors=descriptors, enumeration_answers=answers)
    mocker.patch.object(active_sources(), 'devices', return_value=registry)
    return registry


# What an instant replay's journal holds of a scene that started with a keyboard and a synth
RECORDED_MIDI_JOURNAL = RecordedDevices(
    input_mode=InputMode.AUTO,
    scene_start_devices=(),
    scene_start_midi_ports=(
        MidiPortDescriptor(kind=MIDI_INPUT_KIND, port_id=0, name='Keys', interface='CoreMIDI'),
        MidiPortDescriptor(kind=MIDI_OUTPUT_KIND, port_id=1, name='Synth', interface='CoreMIDI'),
    ),
)


def _engine_with_live_midi_ports(mocker):
    """Build the engine's managers on the live door, PortMidi's hardware a mock.

    The run named Keys (port 0, an input) and Synth (port 1, an output); both open.

    Returns:
        The engine and the mocked ``pygame.midi``.

    """
    midi_module = mocker.Mock()
    midi_module.get_count.return_value = 2
    midi_module.get_device_info.side_effect = [
        (b'CoreMIDI', b'Keys', 1, 0, 0),
        (b'CoreMIDI', b'Synth', 0, 1, 0),
    ].__getitem__
    mocker.patch('glitchygames.input.devices.import_midi_module', return_value=midi_module)
    engine = _make_engine(mocker, '--midi-input', 'Keys', '--midi-output', 'Synth')
    engine.scene_manager.game_engine = engine
    install_sources(sources=LiveSources(random_seed=1))
    engine._initialize_event_managers()
    # Reaching the live ports is what the tests look for, from here on
    midi_module.Output.return_value.reset_mock()
    return engine, midi_module


def _spied_midi_calls(mocker, *, registry):
    """Spy every MIDI question and open of a door.

    Returns:
        The spies.

    """
    return [
        mocker.spy(registry, name)
        for name in (
            'midi_port_count',
            'midi_port_info',
            'default_midi_input_id',
            'default_midi_output_id',
            'open_midi_input',
            'open_midi_output',
        )
    ]


@pytest.mark.usefixtures('event_blocking_restored')
class TestPlaybackDevices:
    """A playback scope sees its recording's devices; the live ones wait (BUGS.md #184.3)."""

    def test_a_recording_files_devices_replace_the_live_ones_until_the_scope_ends(self, mocker):
        """Opened through the scope's door in the recorded mode; put back as they were."""
        engine, scene = _engine_with_devices(mocker)
        live_devices = engine.input_devices
        live_joysticks = engine.joystick_manager.joysticks
        live_controller_manager = engine.controller_manager
        assert live_controller_manager is not None
        live_controllers = live_controller_manager.controllers
        registry = _playback_door(
            mocker,
            descriptors=[RECORDED_STICK],
            answers=[EnumerationAnswer(call=JOYSTICK_COUNT_CALL, device_index=None, value=1)],
        )

        engine.enter_playback_devices(
            recorded=RecordedDevices(input_mode=InputMode.JOYSTICK, scene_start_devices=None),
            registry=registry,
        )

        assert [device.instance_id for device in engine.input_devices] == [40]
        assert engine.input_devices.input_mode is InputMode.JOYSTICK
        assert engine.controller_manager is None
        assert scene.devices_added == []  # No scene is told

        engine.exit_playback_devices()

        assert engine.input_devices is live_devices
        assert engine.joystick_manager.joysticks is live_joysticks
        assert engine.controller_manager is live_controller_manager
        assert live_controller_manager.controllers is live_controllers
        assert [device.instance_id for device in engine.input_devices] == [
            STAND_IN_PAD.instance_id,
            STAND_IN_STICK.instance_id,
        ]
        assert scene.devices_removed == []

    def test_a_device_the_recording_plugs_in_never_reaches_the_live_game(self, mocker):
        """The played JOYDEVICEADDED changes the scope's devices only, and goes with them."""
        engine, _scene = _engine_with_devices(mocker)
        registry = _playback_door(
            mocker,
            descriptors=[RECORDED_STICK, RECORDED_LATE_STICK],
            answers=[EnumerationAnswer(call=JOYSTICK_COUNT_CALL, device_index=None, value=1)],
        )
        engine.enter_playback_devices(
            recorded=RecordedDevices(input_mode=InputMode.JOYSTICK, scene_start_devices=None),
            registry=registry,
        )

        engine.process_joystick_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, device_index=1, guid='g')
        )
        assert [device.instance_id for device in engine.input_devices] == [40, 42]

        engine.exit_playback_devices()

        assert RECORDED_LATE_STICK.instance_id not in engine.joystick_manager.joysticks
        assert engine.input_devices.get(instance_id=RECORDED_LATE_STICK.instance_id) is None

    def test_an_auto_recording_played_in_joystick_mode_has_a_controller_manager_of_its_own(
        self, mocker
    ):
        """Made for the scope, controller events kept blocked at SDL, released as it ends."""
        engine, _scene = _engine_with_devices(mocker, input_mode='joystick')
        assert engine.controller_manager is None
        registry = _playback_door(
            mocker,
            descriptors=[RECORDED_PAD],
            answers=[
                EnumerationAnswer(call=CONTROLLER_COUNT_CALL, device_index=None, value=1),
                EnumerationAnswer(call=IS_CONTROLLER_CALL, device_index=0, value=True),
                EnumerationAnswer(call=JOYSTICK_COUNT_CALL, device_index=None, value=1),
            ],
        )

        engine.enter_playback_devices(
            recorded=RecordedDevices(input_mode=InputMode.AUTO, scene_start_devices=None),
            registry=registry,
        )

        scope_controller_manager = engine.controller_manager
        assert scope_controller_manager is not None
        assert list(scope_controller_manager.controllers) == [RECORDED_PAD.instance_id]
        assert [device.controller is not None for device in engine.input_devices] == [True]
        assert pygame.event.get_blocked(pygame.CONTROLLERDEVICEADDED)

        engine.exit_playback_devices()

        assert engine.controller_manager is None
        assert ControllerEventManager not in current_context().value(
            slot=events_base.SHARED_INSTANCES_SLOT
        )

    @pytest.mark.parametrize('recorded_mode', list(InputMode))
    @pytest.mark.parametrize(
        'live_input_mode', ['auto', 'joystick'], ids=['live-manager', 'no-live-manager']
    )
    def test_a_scope_has_a_controller_manager_exactly_when_its_mode_dispatches_controller_events(
        self, mocker, recorded_mode, live_input_mode
    ):
        """The recording's mode decides by the engine's rule (input_devices.dispatched_layer).

        The scope uses the live manager when there is one and it is needed, makes its own when
        it is needed and there is none (released as the scope ends), and has none otherwise;
        the live game's manager, or none, is back after the scope.
        """
        engine, _scene = _engine_with_devices(mocker, input_mode=live_input_mode)
        live_controller_manager = engine.controller_manager
        registry = _playback_door(
            mocker,
            descriptors=[RECORDED_PAD],
            answers=[
                EnumerationAnswer(call=CONTROLLER_COUNT_CALL, device_index=None, value=1),
                EnumerationAnswer(call=IS_CONTROLLER_CALL, device_index=0, value=True),
                EnumerationAnswer(call=JOYSTICK_COUNT_CALL, device_index=None, value=1),
            ],
        )
        controller_layer_dispatched = DeviceLayer.CONTROLLER in {
            dispatched_layer(input_mode=recorded_mode, mapped=mapped) for mapped in (True, False)
        }

        engine.enter_playback_devices(
            recorded=RecordedDevices(input_mode=recorded_mode, scene_start_devices=None),
            registry=registry,
        )

        scope_controller_manager = engine.controller_manager
        assert (scope_controller_manager is not None) is controller_layer_dispatched
        assert (
            live_controller_manager is not None
            and scope_controller_manager is live_controller_manager
        ) is (live_controller_manager is not None and controller_layer_dispatched)

        engine.exit_playback_devices()

        assert engine.controller_manager is live_controller_manager
        # A manager the scope made is released with it; the live game's stays
        assert (
            ControllerEventManager
            in current_context().value(slot=events_base.SHARED_INSTANCES_SLOT)
        ) is (live_controller_manager is not None)

    def test_an_instant_replays_devices_are_adopted_asking_the_door_nothing(self, mocker):
        """The journal's devices become stand-ins: no count, open or is_controller is asked.

        Each of those answers is the played scene's own (its __init__ and setup()), so taking
        one would leave the scene a wrong one.
        """
        engine, _scene = _engine_with_devices(mocker)
        registry = _playback_door(mocker, descriptors=[], answers=[])
        asked = [
            mocker.spy(registry, name)
            for name in (
                'joystick_count',
                'controller_count',
                'is_controller',
                'open_joystick',
                'open_controller',
            )
        ]
        unmapped_stick = dataclasses.replace(RECORDED_STICK, device_index=1)

        engine.enter_playback_devices(
            recorded=RecordedDevices(
                input_mode=InputMode.AUTO, scene_start_devices=(RECORDED_PAD, unmapped_stick)
            ),
            registry=registry,
        )

        assert [
            (device.instance_id, device.controller is not None) for device in engine.input_devices
        ] == [(RECORDED_PAD.instance_id, True), (unmapped_stick.instance_id, False)]
        assert registry.joystick_for_instance(instance_id=RECORDED_PAD.instance_id) is not None
        for spy in asked:
            spy.assert_not_called()

    def test_an_instant_replay_adopts_stand_in_midi_ports_and_restores_the_live_ones(self, mocker):
        """The journal's ports are stand-ins in the scope; the live proxies come back, the same."""
        engine, _midi_module = _engine_with_live_midi_ports(mocker)
        live_ports = engine.midi_manager.ports
        live_proxies = dict(live_ports)
        assert list(live_proxies) == [(MIDI_INPUT_KIND, 0), (MIDI_OUTPUT_KIND, 1)]
        registry = _playback_door(mocker, descriptors=[], answers=[])
        asked = _spied_midi_calls(mocker, registry=registry)

        engine.enter_playback_devices(recorded=RECORDED_MIDI_JOURNAL, registry=registry)

        scope_ports = engine.midi_manager.ports
        assert list(scope_ports) == [(MIDI_INPUT_KIND, 0), (MIDI_OUTPUT_KIND, 1)]
        assert isinstance(scope_ports[MIDI_INPUT_KIND, 0].port, ReplayMidiInput)
        assert isinstance(scope_ports[MIDI_OUTPUT_KIND, 1].port, ReplayMidiOutput)
        # The played scene asking the door for the port it holds gets the very stand-in
        assert registry.midi_output_for_port(port_id=1) is scope_ports[MIDI_OUTPUT_KIND, 1].port
        for spy in asked:
            spy.assert_not_called()

        engine.exit_playback_devices()

        assert engine.midi_manager.ports is live_ports
        assert dict(engine.midi_manager.ports) == live_proxies

    def test_a_write_during_an_instant_replay_reaches_no_live_port(self, mocker):
        """The scope's output drops what the played scene writes; the live one plays after it."""
        engine, midi_module = _engine_with_live_midi_ports(mocker)
        live_output = midi_module.Output.return_value
        registry = _playback_door(mocker, descriptors=[], answers=[])
        engine.enter_playback_devices(recorded=RECORDED_MIDI_JOURNAL, registry=registry)

        scope_proxy = engine.midi_manager.ports[MIDI_OUTPUT_KIND, 1]
        scope_proxy.note_on(60, 100)
        scope_proxy.write_short(0x90, 60, 100)
        assert live_output.mock_calls == []

        engine.exit_playback_devices()
        engine.midi_manager.ports[MIDI_OUTPUT_KIND, 1].note_on(61, 90)
        live_output.note_on.assert_called_once_with(61, 90)

    def test_a_journal_without_midi_ports_adopts_none(self, mocker, caplog):
        """A journal with no MIDI field: no port in the scope, nothing asked, no warning."""
        engine, _midi_module = _engine_with_live_midi_ports(mocker)
        live_ports = engine.midi_manager.ports
        registry = _playback_door(mocker, descriptors=[], answers=[])
        asked = _spied_midi_calls(mocker, registry=registry)

        with caplog.at_level('WARNING'):
            engine.enter_playback_devices(
                recorded=recorded_devices(
                    # The journal decides, whatever options stand beside it
                    options={'midi_input': json_safe_value(['Keys'])},
                    scene_start_devices={'input_mode': 'auto', 'devices': []},
                ),
                registry=registry,
            )

        assert engine.midi_manager.ports == {}
        for spy in asked:
            spy.assert_not_called()
        assert [
            record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING
        ] == []
        engine.exit_playback_devices()
        assert engine.midi_manager.ports is live_ports

    def test_a_recording_files_midi_ports_open_through_the_scopes_door_by_recorded_names(
        self, mocker, caplog
    ):
        """The file's own names open (Pads), not the live command line's (Keys, Synth)."""
        engine, midi_module = _engine_with_live_midi_ports(mocker)
        live_ports = engine.midi_manager.ports
        live_opens = midi_module.Input.call_count
        pads = MidiPortInfo(interface='ALSA', name='Pads', is_input=True, is_output=False)
        registry = ReplayDeviceRegistry(
            descriptors=[],
            enumeration_answers=[
                EnumerationAnswer(call=CONTROLLER_COUNT_CALL, device_index=None, value=0),
                EnumerationAnswer(call=JOYSTICK_COUNT_CALL, device_index=None, value=0),
                EnumerationAnswer(call=MIDI_PORT_COUNT_CALL, device_index=None, value=1),
                EnumerationAnswer(
                    call=MIDI_PORT_INFO_CALL, device_index=0, value=pads.to_answer_value()
                ),
            ],
            midi_ports=[
                MidiPortDescriptor(kind=MIDI_INPUT_KIND, port_id=0, name='Pads', interface='ALSA')
            ],
        )
        mocker.patch.object(active_sources(), 'devices', return_value=registry)

        with caplog.at_level('WARNING'):
            engine.enter_playback_devices(
                recorded=recorded_devices(
                    options={
                        'midi_input': json_safe_value(['Pads']),
                        'midi_output': json_safe_value([]),
                    },
                    scene_start_devices=None,
                ),
                registry=registry,
            )

        (proxy,) = engine.midi_manager.ports.values()
        assert proxy.descriptor.name == 'Pads'
        assert proxy.port is registry.midi_input_for_port(port_id=0)
        assert [
            record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING
        ] == []
        engine.exit_playback_devices()
        assert engine.midi_manager.ports is live_ports
        assert midi_module.Input.call_count == live_opens

    @pytest.mark.parametrize(
        'options',
        [
            None,
            {},
            # As a header holds them (a list is tagged)
            {'midi_input': json_safe_value([]), 'midi_output': json_safe_value([])},
        ],
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration controller_count(None) is not in the recording; answering 0',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration joystick_count(None) is not in the recording; answering 0',
    )
    def test_a_recording_file_naming_no_midi_port_asks_the_scopes_door_nothing(
        self, mocker, options
    ):
        """Whatever the live run named: an old recording's door holds no MIDI answer."""
        engine, _midi_module = _engine_with_live_midi_ports(mocker)
        registry = _playback_door(mocker, descriptors=[], answers=[])
        asked = _spied_midi_calls(mocker, registry=registry)

        engine.enter_playback_devices(
            recorded=recorded_devices(options=options, scene_start_devices=None),
            registry=registry,
        )

        assert engine.midi_manager.ports == {}
        for spy in asked:
            spy.assert_not_called()

    @pytest.mark.parametrize('failing', ['adopt_device', 'adopt_midi_port'])
    def test_live_midi_ports_come_back_when_entering_fails_part_way(self, mocker, failing):
        """An error while the scope's devices are made: ending the scope still restores all."""
        engine, _midi_module = _engine_with_live_midi_ports(mocker)
        live_ports = engine.midi_manager.ports
        live_joysticks = engine.joystick_manager.joysticks
        registry = _playback_door(mocker, descriptors=[], answers=[])
        mocker.patch.object(registry, failing, side_effect=RuntimeError('cannot adopt'))
        recorded = dataclasses.replace(RECORDED_MIDI_JOURNAL, scene_start_devices=(RECORDED_PAD,))

        with pytest.raises(RuntimeError, match='cannot adopt'):
            engine.enter_playback_devices(recorded=recorded, registry=registry)
        engine.exit_playback_devices()

        assert engine.midi_manager.ports is live_ports
        assert engine.joystick_manager.joysticks is live_joysticks

    @pytest.mark.expected_log(
        'WARNING',
        'game.input.devices',
        'Device enumeration joystick_count(None) is not in the recording; answering 0',
    )
    def test_entering_twice_is_refused(self, mocker):
        engine, _scene = _engine_with_devices(mocker)
        registry = _playback_door(mocker, descriptors=[], answers=[])
        recorded = RecordedDevices(input_mode=InputMode.JOYSTICK, scene_start_devices=None)
        engine.enter_playback_devices(recorded=recorded, registry=registry)

        with pytest.raises(RuntimeError, match='already holds the devices'):
            engine.enter_playback_devices(recorded=recorded, registry=registry)

    def test_exiting_without_a_scope_changes_nothing(self, mocker):
        engine, _scene = _engine_with_devices(mocker)
        live_devices = engine.input_devices

        engine.exit_playback_devices()

        assert engine.input_devices is live_devices


class TestProcessMidiEvent:
    """Test GameEngine.process_midi_event dispatcher."""

    def test_midi_in(self, mocker):
        """Test process_midi_event dispatches MIDIIN to the MIDI manager."""
        engine = _make_engine(mocker)
        engine.midi_manager = mocker.Mock()

        event = events.MidiEvent(pygame.MIDIIN)

        result = engine.process_midi_event(event)
        assert result is True
        engine.midi_manager.on_midi_in_event.assert_called_once_with(event)

    def test_midi_out(self, mocker):
        """Test process_midi_event dispatches MIDIOUT to the MIDI manager."""
        engine = _make_engine(mocker)
        engine.midi_manager = mocker.Mock()

        event = events.MidiEvent(pygame.MIDIOUT)

        result = engine.process_midi_event(event)
        assert result is True
        engine.midi_manager.on_midi_out_event.assert_called_once_with(event)

    def test_midi_unhandled_returns_false(self, mocker):
        """Test process_midi_event returns False for unknown midi events."""
        engine = _make_engine(mocker)

        event = events.HashableEvent(99999)

        result = engine.process_midi_event(event)
        assert result is False


class TestProcessTextEvent:
    """Test GameEngine.process_text_event dispatcher."""

    def test_text_editing(self, mocker):
        """process_text_event passes TEXTEDITING to the scene manager (BUGS.md #200 item 1)."""
        engine = _make_engine(mocker)
        engine.scene_manager = mocker.Mock()
        mocker.patch.object(engine, 'process_unimplemented_event')

        event = events.TextEditingEvent(pygame.TEXTEDITING)

        result = engine.process_text_event(event)
        assert result is True
        engine.scene_manager.on_text_editing_event.assert_called_once_with(event)
        engine.process_unimplemented_event.assert_not_called()

    def test_text_input(self, mocker):
        """process_text_event passes TEXTINPUT to the scene manager (BUGS.md #200 item 1)."""
        engine = _make_engine(mocker)
        engine.scene_manager = mocker.Mock()
        mocker.patch.object(engine, 'process_unimplemented_event')

        event = events.TextInputEvent(pygame.TEXTINPUT)

        result = engine.process_text_event(event)
        assert result is True
        engine.scene_manager.on_text_input_event.assert_called_once_with(event)
        engine.process_unimplemented_event.assert_not_called()


class TestGameEngineHandleEventDeeper:
    """Test GameEngine.handle_event deeper paths."""

    def test_handle_event_keydown_q_with_no_focused_sprites(
        self,
        mocker,
    ):
        """Test handle_event with K_q and no focused sprites sets quit_requested."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock()
        engine.scene_manager.active_scene.all_sprites = []
        engine.scene_manager.handle_event = mocker.Mock()

        event = events.KeyEvent(pygame.KEYDOWN, key=pygame.K_q)

        engine.handle_event(event)
        assert engine.scene_manager.quit_requested is True

    def test_handle_event_passes_non_key_events_to_scene_manager(
        self,
        mocker,
    ):
        """Test handle_event passes non-key events to scene_manager."""
        engine = _make_engine(mocker)
        engine.scene_manager.active_scene = mocker.Mock()
        engine.scene_manager.active_scene.all_sprites = []
        engine.scene_manager.handle_event = mocker.Mock()

        event = events.MouseMotionEvent(pygame.MOUSEMOTION)

        engine.handle_event(event)
        engine.scene_manager.handle_event.assert_called_once_with(event)


class TestGameEngineSetCursorDefault:
    """Test GameEngine.set_cursor with None for default cursor."""

    def test_set_cursor_with_none_creates_default(self):
        """Test set_cursor with None creates the default cursor."""
        result = GameEngine.set_cursor(cursor=None)

        assert len(result) == 24
        assert all(len(row) == 24 for row in result)
        _assert_active_cursor_is(result)


class TestGameEngineQuitGame:
    """Test GameEngine.quit_game class method."""

    def test_quit_game_posts_quit_event(self):
        """With a scene manager in the context, quit_game puts one QUIT on SDL's real queue."""
        SceneManager()
        pygame.event.clear(pygame.QUIT)

        GameEngine.quit_game()

        assert len(pygame.event.get(pygame.QUIT)) == 1

    def test_quit_game_in_a_context_with_no_scene_manager_makes_none_and_posts_nothing(self):
        """No run to end: no scene manager is made and no QUIT posted.

        pygame calls quit_game at every ``pygame.quit()`` (``register_quit``), also in a context
        with no manager, and a QUIT posted from there is lost with SDL's queue anyway.
        """
        fresh_context = EngineContext(name='no scene manager')
        pygame.event.clear(pygame.QUIT)

        with fresh_context.active():
            GameEngine.quit_game()

        assert fresh_context.value(slot=SCENE_MANAGERS_SLOT) == {}
        assert pygame.event.get(pygame.QUIT) == []


class TestGetAttrAttributeError:
    """Test GameEngine.__getattr__ raises AttributeError (line 1532)."""

    def test_non_event_attribute_raises(self, mocker):
        """Test __getattr__ raises AttributeError for non-event attributes."""
        engine = _make_engine(mocker)

        with pytest.raises(AttributeError, match="has no attribute 'some_random_attr'"):
            engine.some_random_attr  # ruff: ignore[useless-expression]


class TestVideoDriverArgument:
    """--video-driver offers SDL 2's own drivers for the platform (BUGS.md #76)."""

    @pytest.mark.parametrize(
        ('platform_name', 'expected_choices'),
        [
            ('Darwin', ['cocoa', 'offscreen', 'dummy']),
            ('Windows', ['windows', 'offscreen', 'dummy']),
            ('Linux', ['x11', 'wayland', 'kmsdrm', 'offscreen', 'dummy']),
            ('FreeBSD', ['offscreen', 'dummy']),
        ],
    )
    def test_the_choices_are_the_platforms_sdl_drivers(
        self, mocker, platform_name, expected_choices
    ):
        mocker.patch.object(game_engine_module.platform, 'system', return_value=platform_name)

        video_driver = _engine_parser_action(destination='video_driver')

        assert video_driver.choices == expected_choices
        assert video_driver.default is None

    def test_the_help_no_longer_says_the_option_is_not_applied(self):
        assert 'not applied' not in str(_engine_parser_action(destination='video_driver').help)


class TestVideoDriverApplied:
    """--video-driver sets SDL_VIDEODRIVER for the run and puts it back after (BUGS.md #210)."""

    def test_the_driver_is_set_before_the_display_starts(self, mocker):
        mocker.patch.dict(os.environ, {'SDL_VIDEODRIVER': 'before-the-run'})
        # The driver the test display already runs on (dummy, or the native one in the driver
        # comparison's second run), so nothing is restarted: asking for another one restarts
        # the display, which the native run used to do here (it asked for dummy)
        running_driver = pygame.display.get_driver()
        display_quit = mocker.spy(pygame.display, 'quit')

        engine = _make_engine(mocker, '--video-driver', running_driver)

        assert os.environ['SDL_VIDEODRIVER'] == running_driver
        assert pygame.display.get_driver() == running_driver
        display_quit.assert_not_called()
        engine._restore_sdl_driver_variables()
        assert os.environ['SDL_VIDEODRIVER'] == 'before-the-run'

    def test_an_unset_variable_is_unset_again_after_the_run(self, mocker):
        mocker.patch.dict(os.environ)
        os.environ.pop('SDL_VIDEODRIVER', None)

        engine = _make_engine(mocker, '--video-driver', 'dummy')
        engine._restore_sdl_driver_variables()

        assert environment_holds(name='SDL_VIDEODRIVER', value=None)

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        "pygame was started before the engine; restarting the display (video driver 'cocoa')",
    )
    def test_a_display_on_another_driver_is_restarted(self, mocker):
        mocker.patch.dict(os.environ)
        engine = _make_engine(mocker)
        # As if pygame had started the display on another driver before the engine
        mocker.patch.object(pygame.display, 'get_init', return_value=True)
        mocker.patch.object(pygame.display, 'get_driver', return_value='cocoa')
        display_quit = mocker.patch.object(pygame.display, 'quit')

        engine._enter_video_driver(video_driver='dummy')

        display_quit.assert_called_once_with()
        assert os.environ['SDL_VIDEODRIVER'] == 'dummy'

    @pytest.mark.expected_log(
        'WARNING',
        'game.engine',
        "--headless runs on the 'dummy' video driver; --video-driver offscreen is ignored",
    )
    def test_headless_wins_over_the_video_driver(self, mocker):
        enter_headless_mode = mocker.patch.object(GameEngine, '_enter_headless_mode')
        enter_video_driver = mocker.patch.object(GameEngine, '_enter_video_driver')

        _make_engine(mocker, '--headless', '--video-driver', 'offscreen')

        enter_headless_mode.assert_called_once_with()
        enter_video_driver.assert_not_called()


class TestWaylandByDefault:
    """A Linux Wayland session runs on Wayland unless something else chose a driver."""

    @staticmethod
    def _session(mocker, monkeypatch, *, system='Linux', wayland_display='wayland-0', driver=None):
        """Set up the session the engine reads, with _enter_video_driver stood in for.

        Returns:
            The stand-in.

        """
        mocker.patch.object(platform, 'system', return_value=system)
        monkeypatch.setenv('WAYLAND_DISPLAY', wayland_display)
        if driver is None:
            monkeypatch.delenv('SDL_VIDEODRIVER', raising=False)
        else:
            monkeypatch.setenv('SDL_VIDEODRIVER', driver)
        return mocker.patch.object(GameEngine, '_enter_video_driver')

    def test_a_wayland_session_tries_wayland_then_x11(self, mocker, monkeypatch):
        enter_video_driver = self._session(mocker, monkeypatch)

        _make_engine(mocker)

        enter_video_driver.assert_called_once_with(video_driver='wayland,x11')

    @pytest.mark.parametrize(
        'session',
        [
            {'system': 'Darwin'},
            {'wayland_display': ''},
            {'driver': 'x11'},
        ],
        ids=['not-linux', 'no-wayland-session', 'the-variable-already-chose'],
    )
    def test_nothing_is_chosen_otherwise(self, mocker, monkeypatch, session):
        enter_video_driver = self._session(mocker, monkeypatch, **session)

        _make_engine(mocker)

        enter_video_driver.assert_not_called()

    def test_the_option_wins_over_the_default(self, mocker, monkeypatch):
        enter_video_driver = self._session(mocker, monkeypatch)

        _make_engine(mocker, '--video-driver', 'x11')

        enter_video_driver.assert_called_once_with(video_driver='x11')

    def test_headless_wins_over_the_default(self, mocker, monkeypatch):
        enter_video_driver = self._session(mocker, monkeypatch)
        enter_headless_mode = mocker.patch.object(GameEngine, '_enter_headless_mode')

        _make_engine(mocker, '--headless')

        enter_headless_mode.assert_called_once_with()
        enter_video_driver.assert_not_called()

    @pytest.mark.parametrize(
        ('running_driver', 'restarted'),
        [
            pytest.param('wayland', False, id='already-on-the-first-choice'),
            pytest.param(
                'x11',
                True,
                marks=pytest.mark.expected_log(
                    'WARNING', 'game.engine', 'pygame was started before the engine; restarting'
                ),
                id='on-another',
            ),
        ],
    )
    def test_a_started_display_restarts_only_when_not_on_the_first_choice(
        self, mocker, running_driver, restarted
    ):
        mocker.patch.dict(os.environ)
        engine = _make_engine(mocker)
        mocker.patch.object(pygame.display, 'get_init', return_value=True)
        mocker.patch.object(pygame.display, 'get_driver', return_value=running_driver)
        quit_display = mocker.patch.object(pygame.display, 'quit')

        engine._enter_video_driver(video_driver='wayland,x11')

        assert quit_display.called is restarted
        assert os.environ['SDL_VIDEODRIVER'] == 'wayland,x11'


class TestGameEngineFastEvents:
    """Test USE_FASTEVENTS path (lines 341, 354-355, 924).

    Note: pygame.fastevent was removed in modern pygame versions.
    We mock the fastevent module to test these legacy code paths.
    """

    def test_use_fastevents_with_old_pygame(self, mocker):
        """Test USE_FASTEVENTS is set for old pygame versions (line 341)."""
        # Mock pygame version to be < 2.2
        mocker.patch.object(pygame.version, 'vernum', (1, 1, 0))
        # Create a fake fastevent module
        mock_fastevent = mocker.Mock()
        mocker.patch.object(pygame, 'fastevent', mock_fastevent, create=True)
        # The engine sets the class attribute; patching it undoes that at teardown (BUGS.md #65)
        mocker.patch.object(GameEngine, 'USE_FASTEVENTS', new=False)

        engine = _make_engine(mocker)
        assert engine.USE_FASTEVENTS is True
        mock_fastevent.init.assert_called_once()

    @pytest.mark.parametrize(
        ('vernum', 'expected'),
        [
            ((1, 1, 0), True),
            ((1, 9, 6), True),
            ((2, 1, 3), True),
            ((2, 2, 0), False),
            ((2, 5, 2), False),
            ((3, 0, 0), False),
        ],
    )
    def test_pygame_needs_fastevents_compares_major_and_minor_together(
        self, mocker, vernum, expected
    ):
        """Any pygame older than 2.2 needs fastevent, pygame 1.9 included (BUGS.md #75)."""
        mocker.patch.object(pygame.version, 'vernum', vernum)

        assert pygame_needs_fastevents() is expected

    def test_process_events_with_fastevents(self, mocker):
        """Test process_events uses fastevent.get when USE_FASTEVENTS is True (line 924)."""
        engine = _make_engine(mocker)
        # The live doors decide fastevent use when created (glitchygames/live_sources.py)
        install_sources(sources=LiveSources(random_seed=engine.random_seed, use_fastevents=True))
        # Create a fake fastevent module
        mock_fastevent = mocker.Mock()
        mock_fastevent.get.return_value = []
        mocker.patch.object(pygame, 'fastevent', mock_fastevent, create=True)

        result = engine.process_events()
        assert result is False
        mock_fastevent.get.assert_called_once()


class TestGameEngineFullscreen:
    """Test fullscreen mode flags (line 381)."""

    def test_no_windowed_asks_for_fullscreen(self, mocker):
        """--no-windowed asks for a fullscreen display (BUGS.md #76).

        PlainWindowEngine never opens it: mode_flags keeps what the engine chose.
        """
        engine = _make_engine(mocker, '--no-windowed')

        assert engine.windowed is False
        assert engine.mode_flags & pygame.FULLSCREEN
        assert engine.mode_flags & pygame.SCALED

    @pytest.mark.parametrize('windowed_arguments', [(), ('--windowed',), ('-w',)])
    def test_windowed_is_the_default_and_the_old_flags_still_ask_for_it(
        self, mocker, windowed_arguments
    ):
        """No flag, --windowed and -w (the command lines from before) all ask for a window."""
        engine = _make_engine(mocker, *windowed_arguments)

        assert engine.windowed is True
        assert not engine.mode_flags & pygame.FULLSCREEN
        assert engine.mode_flags & pygame.SCALED

    def test_the_last_windowed_flag_wins(self, mocker):
        """--no-windowed after --windowed is fullscreen, as argparse reads flags in order."""
        engine = _make_engine(mocker, '--windowed', '--no-windowed')

        assert engine.mode_flags & pygame.FULLSCREEN


class TestGameEngineInvalidUpdateType:
    """Test invalid update_type logs error (line 424)."""

    @pytest.mark.expected_log(
        'ERROR', 'game.engine', 'Screen update type was neither "update" nor "flip".'
    )
    def test_invalid_update_type_logs_error(self, mocker, caplog):
        """Test invalid update_type logs an error (line 424)."""
        # --update-type only accepts update or flip, so the parsed option is set directly
        with caplog.at_level(logging.ERROR, logger=GameEngine.log.name):
            engine = _make_engine(mocker, option_overrides={'update_type': 'invalid_type'})

        assert 'Screen update type was neither "update" nor "flip".' in caplog.text
        # The display still opens
        assert engine.screen is pygame.display.get_surface()


# How many sprites the teardown report test makes (each 2 x 1 pixels)
TEARDOWN_REPORT_SPRITES = 3


class TestGameEngineTeardownReports:
    """The sprite counts are reported by the teardown, never by a finaliser (BUGS.md #188)."""

    def test_teardown_logs_the_sprite_counts(self, mocker, caplog):
        """_shutdown logs the total sprite count, then each sprite type's counters."""
        from glitchygames.sprites import Sprite

        class TeardownReportSprite(Sprite):
            """A sprite type only this test makes."""

        engine = _make_engine(mocker)
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')
        for _ in range(TEARDOWN_REPORT_SPRITES):
            TeardownReportSprite(x=0, y=0, width=2, height=1)

        with caplog.at_level('INFO', logger='game.engine'):
            engine._shutdown()

        engine_messages = [
            record.getMessage() for record in caplog.records if record.name == 'game.engine'
        ]
        sprite_type = str(TeardownReportSprite)
        assert f'Sprite Count: {TEARDOWN_REPORT_SPRITES}' in engine_messages
        assert f'{sprite_type} Sprite count: {TEARDOWN_REPORT_SPRITES}' in engine_messages
        assert f'{sprite_type} Sprite pixels: {2 * TEARDOWN_REPORT_SPRITES}' in engine_messages

    def test_the_engine_has_no_finaliser(self):
        """No __del__: a finaliser that logs can fail mid-write to the log's stream."""
        assert not hasattr(GameEngine, '__del__')

    def test_teardown_closes_the_timer(self, mocker):
        """_shutdown gives back what the frame-pacing timer holds (its close, not its __del__)."""
        from glitchygames.timing import FastTimer

        engine = _make_engine(mocker)
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')
        engine.timer = FastTimer()
        close = mocker.spy(engine.timer, 'close')

        engine._shutdown()

        close.assert_called_once_with()

    def test_teardown_without_a_timer(self, mocker):
        """An engine whose timer failed to start (None) still tears down."""
        engine = _make_engine(mocker)
        mocker.patch('pygame.display.quit')
        mocker.patch('pygame.quit')
        engine.timer = None

        engine._shutdown()

        assert engine.timer is None


class TestGameEngineTimerCalibration:
    """--timer-backend auto: a paced game calibrates its timer as the engine starts."""

    def _start_with_timer(self, *, engine, mocker, target_fps):
        """Start the engine with a mock timer and the given target FPS; return the order of calls.

        Returns:
            The calls, in order: 'calibrate' (the timer's) and 'first frame' (the scenes').

        """
        calls = []
        timer = mocker.Mock()
        timer.calibrate.side_effect = lambda: calls.append('calibrate')
        mocker.patch('glitchygames.engine.game_engine.create_timer', return_value=timer)
        # The methods start() calls on the current context's performance manager
        for method_name in ('set_trim_percent', 'set_histogram_mode'):
            mocker.patch.object(AdaptiveClamping, method_name, autospec=True)
        # A Scene subclass's defaults: no sounds to compile, no fonts to plan
        # Its scene is a Scene, as RunningGame.instance requires
        engine.game = mocker.Mock(**SCENE_CLASS_ATTRIBUTES, return_value=mocker.Mock(spec=Scene))
        engine.options = {
            'profile': False,
            'timer_backend': 'auto',
            'target_fps': target_fps,
            'perf_trim_percent': 5.0,
        }
        engine.scene_manager = mocker.Mock()
        engine.scene_manager.start.side_effect = lambda: calls.append('first frame')
        engine._initialize_event_managers = mocker.Mock()
        engine._shutdown = mocker.Mock()
        engine.start()
        return calls

    def test_a_paced_game_calibrates_before_its_first_frame(self, mocker):
        engine = _make_engine(mocker)
        calls = self._start_with_timer(engine=engine, mocker=mocker, target_fps=60.0)
        assert calls == ['calibrate', 'first frame']

    def test_an_uncapped_game_does_not_calibrate(self, mocker):
        engine = _make_engine(mocker)
        calls = self._start_with_timer(engine=engine, mocker=mocker, target_fps=0.0)
        assert calls == ['first frame']


class TestGameEngineTimerBackendError:
    """Test timer backend initialization failure (lines 828-830)."""

    def test_timer_backend_value_error(self, mocker):
        """Test timer backend ValueError sets timer to None (lines 828-830)."""
        engine = _make_engine(mocker)

        # Mock create_timer to raise ValueError
        mocker.patch(
            'glitchygames.engine.game_engine.create_timer',
            side_effect=ValueError('Invalid backend'),
        )

        # Mock scene manager and game for start()
        mock_game_class = mocker.Mock(**SCENE_CLASS_ATTRIBUTES)
        mock_game_instance = mocker.Mock(spec=Scene)
        mock_game_class.return_value = mock_game_instance
        engine.game = mock_game_class
        engine.options = {
            'profile': False,
            'timer_backend': 'invalid',
            'perf_trim_percent': 5.0,
        }

        # Mock the scene manager loop to immediately stop
        engine.scene_manager = mocker.Mock()
        engine.scene_manager.quit_requested = True
        engine._initialize_event_managers = mocker.Mock()
        engine._shutdown = mocker.Mock()

        engine.start()
        assert engine.timer is None


class TestGameEnginePerformanceImportError:
    """Test performance module ImportError path (lines 784-785)."""

    def test_shutdown_performance_import_error(self, mocker):
        """Test _shutdown handles ImportError for performance module (lines 784-785)."""
        engine = _make_engine(mocker)

        # Mock the performance import to fail
        mocker.patch.dict('sys.modules', {'glitchygames.performance': None})

        try:
            # _shutdown goes on past the ImportError: it still quits pygame, for real
            engine._shutdown()

            assert not pygame.get_init()
        finally:
            # Later tests on this worker need pygame and the default display
            pygame.init()
            show_canvas_on_new_display()


class TestDefaultBackgroundArgument:
    """--default-background picks what a scene that sets none shows (backgrounds.py)."""

    def test_without_the_option_the_default_stays_and_the_display_shows_it(self, mocker):
        """No option: the process default (the canvas here) is kept and painted on the display."""
        engine = _make_engine(mocker)

        assert engine.screen is pygame.display.get_surface()
        assert active_default_background_pattern() is CANVAS_PATTERN
        expected = background_pattern_surface(pattern=CANVAS_PATTERN, size=engine.screen.get_size())
        assert pygame.image.tobytes(engine.screen, 'RGB') == pygame.image.tobytes(expected, 'RGB')

    # The case whose pattern is the canvas leaves the canvas, so draws nothing; the others draw
    @pytest.mark.parametrize(
        'pattern',
        [
            pattern
            if pattern is CANVAS_PATTERN
            else pytest.param(pattern, marks=pytest.mark.draws_frames)
            for pattern in BackgroundPattern
        ],
    )
    def test_the_option_sets_the_default_and_the_new_display_shows_it(self, mocker, pattern):
        """--default-background NAME: new scenes and the new display show that pattern."""
        engine = _make_engine(mocker, '--default-background', pattern.value)

        assert active_default_background_pattern() is pattern
        assert Scene(options={}).background_pattern is pattern
        expected = background_pattern_surface(pattern=pattern, size=engine.screen.get_size())
        assert pygame.image.tobytes(engine.screen, 'RGB') == pygame.image.tobytes(expected, 'RGB')

    def test_an_unknown_pattern_is_refused_by_the_parser(self, mocker):
        """The parser refuses a name that is not a pattern, as for any other choice."""
        with pytest.raises(SystemExit):
            _make_engine(mocker, '--default-background', 'snow')


class TestResolutionArgument:
    """--resolution's help names the default it really has (BUGS.md #76)."""

    def test_the_help_shows_the_real_default(self):
        parser = GameEngine.args(argparse.ArgumentParser(prog='game'))
        resolution = next(action for action in parser._actions if action.dest == 'resolution')

        assert resolution.default == '800x480'
        assert 'default: 800x480' in ' '.join(parser.format_help().split())

    def test_the_help_of_a_game_shows_its_own_default(self, mocker, capsys):
        class WideGame(EngineTestGame):
            DEFAULT_RESOLUTION = (1920, 1080)

        for game, shown in ((WideGame, '1920x1080'), (EngineTestGame, '800x480')):
            mocker.patch.object(sys, 'argv', ['test_game_engine', '--help'])
            with pytest.raises(SystemExit):
                GameEngine.initialize_arguments(game)
            help_text = ' '.join(capsys.readouterr().out.split())

            assert f'the resolution to use (default: {shown})' in help_text

    def test_an_undeclared_game_keeps_the_engine_default(self, mocker):
        mocker.patch.object(sys, 'argv', ['test_game_engine'])

        assert GameEngine.initialize_arguments(EngineTestGame)['resolution'] == '800x480'

    def test_a_declared_default_resolution_is_used(self, mocker):
        class WideGame(EngineTestGame):
            DEFAULT_RESOLUTION = (1920, 1080)

        mocker.patch.object(sys, 'argv', ['test_game_engine'])

        assert GameEngine.initialize_arguments(WideGame)['resolution'] == '1920x1080'

    def test_an_explicit_resolution_overrides_the_declared_default(self, mocker):
        class WideGame(EngineTestGame):
            DEFAULT_RESOLUTION = (1920, 1080)

        mocker.patch.object(sys, 'argv', ['test_game_engine', '--resolution', '800x480'])

        assert GameEngine.initialize_arguments(WideGame)['resolution'] == '800x480'

    def test_a_declared_default_resolution_reaches_the_engine(self, mocker):
        class WideGame(EngineTestGame):
            DEFAULT_RESOLUTION = (1920, 1080)

        mocker.patch.object(sys, 'argv', ['test_game_engine'])
        options = GameEngine.initialize_arguments(WideGame)

        assert options['resolution'] == '1920x1080'
        # What a recording stores, and what the replay then asks for (a replay's screen_size
        # replaces it, whatever the game declares now)
        replay_options = dict(options)
        apply_recorded_screen_size(options=replay_options, screen_size=(800, 480))
        assert replay_options['resolution'] == '800x480'

    def test_the_help_of_a_fitted_game_says_it_fits_the_screen(self, mocker, capsys):
        """A FitScreen default is resolved as the engine starts: --help says what it does."""
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--help'])
        with pytest.raises(SystemExit):
            GameEngine.initialize_arguments(FittedGame)
        help_text = ' '.join(capsys.readouterr().out.split())

        assert 'the resolution to use (default: fits the screen at 16:9)' in help_text

    def test_a_fitted_default_is_kept_until_the_display_starts(self, mocker):
        """The parsed options hold the fit itself: the desktop can be read only after init."""
        mocker.patch.object(sys, 'argv', ['test_game_engine'])

        assert GameEngine.initialize_arguments(FittedGame)['resolution'] == FitScreen(
            aspect=(16, 9)
        )

    def test_an_explicit_resolution_overrides_a_fitted_default(self, mocker):
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--resolution', '800x480'])

        assert GameEngine.initialize_arguments(FittedGame)['resolution'] == '800x480'

    def test_a_fitted_default_opens_the_reference_fit_on_the_dummy_driver(self, mocker):
        """On the dummy driver the fit is the reference desktop's: 1728x972 for 16:9.

        The options then hold the size, as a recording's header stores it.
        """
        skip_unless_on_a_driver_without_a_desktop()
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--log-level', 'info'])
        engine = PlainWindowEngine(game=FittedGame)

        assert engine.options['resolution'] == '1728x972'
        assert engine.desired_resolution == (1728, 972)
        assert engine.screen.get_size() == (1728, 972)

    @pytest.mark.parametrize(
        ('desktop_size', 'expected'),
        [
            ((1728, 1117), (1728, 972)),
            ((1920, 1080), (1728, 972)),
            ((2560, 1440), (2368, 1332)),
            ((800, 480), (672, 378)),
        ],
    )
    def test_a_fitted_default_follows_the_desktop(self, mocker, desktop_size, expected):
        """With a real desktop (only the fit's reads replaced) the fit is that desktop's.

        The engine's other reads of the driver (the system info, the window) see the real one.
        Skipped on a real driver: the window opens at the fitted size, up to 2368x1332.
        """
        skip_unless_on_a_driver_without_a_desktop()
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--log-level', 'info'])
        mocker.patch.object(screen_fit_module, 'video_driver_name', return_value='cocoa')
        mocker.patch.object(
            screen_fit_module.pygame.display, 'get_desktop_sizes', return_value=[desktop_size]
        )
        engine = PlainWindowEngine(game=FittedGame)

        assert engine.options['resolution'] == f'{expected[0]}x{expected[1]}'
        assert engine.desired_resolution == expected

    def test_an_explicit_resolution_overrides_a_fitted_default_in_the_engine(self, mocker):
        mocker.patch.object(
            sys, 'argv', ['test_game_engine', '--log-level', 'info', '--resolution', '640x480']
        )
        engine = PlainWindowEngine(game=FittedGame)

        assert engine.options['resolution'] == '640x480'
        assert engine.screen.get_size() == (640, 480)

    def test_a_declared_fit_is_checked_and_returned(self):
        assert GameEngine.declared_default_resolution(game=FittedGame) == FitScreen(aspect=(16, 9))

    @pytest.mark.parametrize(
        ('declared', 'error'),
        [
            ((1920,), TypeError),
            ('1920x1080', TypeError),
            ((1920.0, 1080), TypeError),
            ((True, 1080), TypeError),
            ((0, 1080), ValueError),
            ((1920, -1), ValueError),
        ],
    )
    def test_a_bad_declared_default_resolution_is_refused(self, mocker, declared, error):
        class BadGame(EngineTestGame):
            DEFAULT_RESOLUTION = declared

        mocker.patch.object(sys, 'argv', ['test_game_engine'])

        with pytest.raises(error, match='DEFAULT_RESOLUTION'):
            GameEngine.initialize_arguments(BadGame)


def _engine_parser_action(*, destination: str) -> argparse.Action:
    """Return the engine parser's action for one option.

    Args:
        destination: The option's dest (its name in the options).

    Returns:
        argparse.Action: The action.

    """
    parser = GameEngine.args(argparse.ArgumentParser(prog='game'))
    return next(action for action in parser._actions if action.dest == destination)


class TestEveryOptionHasHelp:
    """Every engine option says what it does in --help (none is listed bare)."""

    def test_no_engine_option_is_without_help(self):
        parser = GameEngine.args(argparse.ArgumentParser(prog='game'))

        options_without_help = [
            action.option_strings for action in parser._actions if not action.help
        ]

        assert options_without_help == []

    def test_the_windowed_help_names_both_modes(self):
        parser = GameEngine.args(argparse.ArgumentParser(prog='game'))

        assert '-w, --windowed, --no-windowed' in parser.format_help()
        assert 'fullscreen' in str(_engine_parser_action(destination='windowed').help)

    def test_the_use_gfxdraw_help_says_it_is_not_used(self):
        assert 'not used' in str(_engine_parser_action(destination='use_gfxdraw').help)


class TestDebugEventsArgument:
    """--debug-events is an opt-in diagnostic flag (BUGS.md #74)."""

    def test_it_is_an_off_by_default_flag_in_the_diagnostics_group(self):
        parser = GameEngine.args(argparse.ArgumentParser(prog='game'))
        debug_events = next(action for action in parser._actions if action.dest == 'debug_events')
        diagnostics_group = next(
            group for group in parser._action_groups if group.title == 'Diagnostics Options'
        )

        assert debug_events.option_strings == ['--debug-events']
        assert debug_events.default is False
        assert debug_events in diagnostics_group._group_actions
        assert 'unhandled event' in str(debug_events.help)

    @pytest.mark.unhandled_events_allowed(
        reason='--debug-events logs an unhandled event only in a run where one does not raise'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.events', "Unhandled Event: UserEvent HashableEvent({'type': 65534})"
    )
    def test_the_flag_logs_each_unhandled_event_type_once(self, mocker, caplog):
        """With --debug-events, unhandled_event() warns once per unhandled event type."""
        mocker.patch.object(sys, 'argv', ['test_game_engine', '--debug-events'])
        options = GameEngine.initialize_arguments(EngineTestGame)
        scene = Scene(options=options)
        unhandled_event = events.HashableEvent(UNMAPPED_EVENT_TYPE)

        with caplog.at_level(logging.WARNING, logger=events.LOG.name):
            events.unhandled_event(game=scene, event=unhandled_event)
            events.unhandled_event(game=scene, event=unhandled_event)

        unhandled_warnings = [
            record for record in caplog.records if record.getMessage().startswith('Unhandled Event')
        ]
        assert len(unhandled_warnings) == 1


class TestShakeAndAudioArguments:
    """Test the screen shake, rumble and live voice pool arguments."""

    @pytest.mark.parametrize(('text', 'expected'), [('0', 0.0), ('0.5', 0.5), ('1', 1.0)])
    def test_unit_interval_accepts_range(self, text, expected):
        """Test unit_interval accepts values from 0.0 to 1.0 inclusive."""
        assert unit_interval(text) == expected

    @pytest.mark.parametrize('text', ['-0.01', '1.01', 'abc', 'nan'])
    def test_unit_interval_rejects(self, text):
        """Test unit_interval rejects out-of-range, non-numeric and NaN text."""
        with pytest.raises(argparse.ArgumentTypeError):
            unit_interval(text)

    @pytest.mark.parametrize('text', ['-1', '1.5', 'x'])
    def test_non_negative_int_rejects(self, text):
        """Test non_negative_int rejects negatives, floats and non-numeric text."""
        with pytest.raises(argparse.ArgumentTypeError):
            non_negative_int(text)

    @pytest.mark.parametrize(('text', 'expected'), [('0', 0.0), ('12.5', 12.5)])
    def test_non_negative_percent_accepts_zero_and_up(self, text, expected):
        """--max-processing-slowdown takes any finite percentage >= 0."""
        assert non_negative_percent(text) == expected

    @pytest.mark.parametrize(
        ('text', 'reason'),
        [
            ('fast', 'is not a number'),
            ('-1', 'must be a finite number >= 0'),
            ('inf', 'must be a finite number >= 0'),
            ('nan', 'must be a finite number >= 0'),
        ],
    )
    def test_non_negative_percent_rejects(self, text, reason):
        """Non-numeric, negative and non-finite text is refused with its reason."""
        with pytest.raises(argparse.ArgumentTypeError, match=reason):
            non_negative_percent(text)

    def test_non_negative_int_accepts_zero(self):
        """Test non_negative_int accepts zero (a zero-size voice pool is valid)."""
        assert non_negative_int('0') == 0

    def test_defaults(self):
        """Test the new arguments default to full shake, full rumble and four voices."""
        parser = argparse.ArgumentParser()
        GameEngine.args(parser)
        options = vars(parser.parse_args([]))
        assert options['screen_shake_intensity'] == 1.0
        assert options['rumble_intensity'] == 1.0
        assert options['live_voice_pool'] == 4

    def test_values_are_parsed(self):
        """Test explicit command-line values reach the parsed options."""
        parser = argparse.ArgumentParser()
        GameEngine.args(parser)
        options = vars(
            parser.parse_args([
                '--screen-shake-intensity',
                '0.25',
                '--rumble-intensity',
                '0',
                '--live-voice-pool',
                '0',
            ])
        )
        assert options['screen_shake_intensity'] == 0.25
        assert options['rumble_intensity'] == 0.0
        assert options['live_voice_pool'] == 0


class TestFpsHistogramArgument:
    """Test the --fps-histogram argument and its plumbing to the performance manager."""

    @staticmethod
    def _parse(arguments):
        parser = argparse.ArgumentParser()
        GameEngine.args(parser)
        return vars(parser.parse_args(arguments))

    def test_defaults_to_equal_range(self):
        """Test the default histogram mode is equal-range."""
        assert self._parse([])['fps_histogram'] == 'equal-range'

    @pytest.mark.parametrize('choice', ['equal-range', 'target-relative'])
    def test_both_choices_parse(self, choice):
        """Test both documented choices parse."""
        assert self._parse(['--fps-histogram', choice])['fps_histogram'] == choice

    def test_invalid_choice_is_rejected(self, capsys):
        """Test an unknown choice makes argparse exit with a usage error."""
        with pytest.raises(SystemExit) as exit_info:
            self._parse(['--fps-histogram', 'logarithmic'])
        assert exit_info.value.code == ExitCode.ARGUMENT_PARSER_ERROR
        assert 'invalid choice' in capsys.readouterr().err

    def test_choices_match_the_performance_modes(self):
        """Test the CLI choices are exactly the FpsHistogramMode values."""
        from glitchygames.performance.adaptive_clamping import FpsHistogramMode

        parser = argparse.ArgumentParser()
        GameEngine.args(parser)
        action = next(
            action for action in parser._actions if '--fps-histogram' in action.option_strings
        )
        assert list(required(action.choices, what='the choices')) == [
            mode.value for mode in FpsHistogramMode
        ]

    def test_start_passes_the_mode_to_the_performance_manager(self, mocker):
        """Test start() calls set_histogram_mode with the parsed option."""
        engine = _make_engine(mocker)
        mocker.patch('glitchygames.engine.game_engine.create_timer')
        # The methods start() calls on the current context's performance manager
        set_trim_percent = mocker.patch.object(AdaptiveClamping, 'set_trim_percent', autospec=True)
        set_histogram_mode = mocker.patch.object(
            AdaptiveClamping, 'set_histogram_mode', autospec=True
        )
        # A Scene subclass's defaults: no sounds to compile, no fonts to plan
        # Its scene is a Scene, as RunningGame.instance requires
        engine.game = mocker.Mock(**SCENE_CLASS_ATTRIBUTES, return_value=mocker.Mock(spec=Scene))
        engine.options = {
            'profile': False,
            'timer_backend': 'fast',
            'perf_trim_percent': 5.0,
            'fps_histogram': 'target-relative',
        }
        engine.scene_manager = mocker.Mock()
        engine._initialize_event_managers = mocker.Mock()
        engine._shutdown = mocker.Mock()

        engine.start()

        set_histogram_mode.assert_called_once_with(AdaptiveClamping(), 'target-relative')
        set_trim_percent.assert_called_once_with(AdaptiveClamping(), 5.0)

    def test_an_unknown_histogram_mode_is_logged_and_the_run_goes_on(self, mocker, caplog):
        """A mode the performance manager refuses (set in options, not parsed) never ends a run."""
        from glitchygames.performance import performance_manager

        engine = _make_engine(mocker)
        mocker.patch('glitchygames.engine.game_engine.create_timer')
        # The real manager is process-wide: put its settings back after the test
        mocker.patch.object(performance_manager, '_trim_percent', performance_manager._trim_percent)
        mocker.patch.object(
            performance_manager, '_histogram_mode', performance_manager._histogram_mode
        )
        histogram_mode_before = performance_manager._histogram_mode
        # A Scene subclass's defaults: no sounds to compile, no fonts to plan
        # Its scene is a Scene, as RunningGame.instance requires
        engine.game = mocker.Mock(**SCENE_CLASS_ATTRIBUTES, return_value=mocker.Mock(spec=Scene))
        engine.options = {
            'profile': False,
            'timer_backend': 'fast',
            'perf_trim_percent': 7.5,
            'fps_histogram': 'sideways',
        }
        engine.scene_manager = mocker.Mock()
        engine._initialize_event_managers = mocker.Mock()
        engine._shutdown = mocker.Mock()

        with caplog.at_level(logging.DEBUG, logger=engine.log.name):
            engine.start()

        assert 'FPS histogram mode configuration failed' in caplog.text
        assert "Unknown FPS histogram mode 'sideways'" in caplog.text
        assert performance_manager._histogram_mode == histogram_mode_before
        assert performance_manager._trim_percent == 7.5
        engine._shutdown.assert_called_once()

    def test_start_sets_the_mode_even_when_set_trim_percent_raises(self, mocker):
        """Test a bad trim value cannot skip setting the histogram mode."""
        engine = _make_engine(mocker)
        mocker.patch('glitchygames.engine.game_engine.create_timer')
        # The methods start() calls on the current context's performance manager
        set_trim_percent = mocker.patch.object(
            AdaptiveClamping, 'set_trim_percent', autospec=True, side_effect=ValueError('bad trim')
        )
        set_histogram_mode = mocker.patch.object(
            AdaptiveClamping, 'set_histogram_mode', autospec=True
        )
        # A Scene subclass's defaults: no sounds to compile, no fonts to plan
        # Its scene is a Scene, as RunningGame.instance requires
        engine.game = mocker.Mock(**SCENE_CLASS_ATTRIBUTES, return_value=mocker.Mock(spec=Scene))
        engine.options = {
            'profile': False,
            'timer_backend': 'fast',
            'perf_trim_percent': 5.0,
            'fps_histogram': 'target-relative',
        }
        engine.scene_manager = mocker.Mock()
        engine._initialize_event_managers = mocker.Mock()
        engine._shutdown = mocker.Mock()

        engine.start()

        set_trim_percent.assert_called_once_with(AdaptiveClamping(), 5.0)
        set_histogram_mode.assert_called_once_with(AdaptiveClamping(), 'target-relative')


class TestReplayRestartExitStatus:
    """A watched replay's restart exits with the status the restarted replays ended with."""

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason=(
            "its watched replay shows the live window's mouse focus, which the dummy driver "
            'always has'
        )
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.engine',
        'Replay diverged at frame 3: sprite Marker#1 rect expected [100, 11, 4, 4]',
    )
    def test_a_status_no_exit_code_names_is_passed_through(self, mocker, tmp_path, caplog):
        """A restarted replay that ends with a game's own status (42) ends this run with it."""
        game_own_exit_status = 42
        relaunch = mocker.patch.object(
            game_engine_module, 'relaunch_replay', return_value=game_own_exit_status
        )
        recording_path = record_session(tmp_path=tmp_path, mocker=mocker)
        tamper_first_sprite_rect(recording_path=recording_path, frame_number=3)
        # Space starts the replay; it pauses after the divergent frame 3, and , steps back
        press_keys_while_held(mocker=mocker, keys=(pygame.K_SPACE, pygame.K_COMMA))

        with (
            caplog.at_level(logging.INFO, logger=GameEngine.log.name),
            pytest.raises(SystemExit) as exit_info,
        ):
            replay_session_with_arguments(
                recording_path=recording_path, mocker=mocker, arguments=()
            )

        relaunch.assert_called_once()
        assert exit_info.value.code == game_own_exit_status
        assert f'Exiting with {ExitCode.describe_status(game_own_exit_status)}' in caplog.text


class TestSceneClassOf:
    """scene_class_of: the one spelling of class-or-instance (BUGS.md #224 item 15)."""

    def test_a_class_is_its_own_scene_class(self):
        """A scene class comes back as it is."""
        assert scene_class_of(EngineTestGame) is EngineTestGame

    def test_an_instance_gives_its_class(self, mocker):
        """A scene instance gives its class, and so does a stand-in that is not a Scene."""
        stand_in = mocker.NonCallableMock()

        assert scene_class_of(EngineTestGame.__new__(EngineTestGame)) is EngineTestGame
        assert scene_class_of(stand_in) is type(stand_in)


def test_current_engine_answers_with_each_contexts_own_engine(mocker):
    """current_engine() is the engine made last in the current context (answer 2)."""
    first_context = EngineContext(name='first')
    second_context = EngineContext(name='second')
    with first_context.active():
        first_engine = _make_engine(mocker, '--target-fps', '30')
    with second_context.active():
        second_engine = _make_engine(mocker, '--target-fps', '50')
    with first_context.active():
        first_answer = current_engine()
    with second_context.active():
        second_answer = current_engine()
    for context in (first_context, second_context):
        with context.active():
            reset_sources()

    assert first_answer is first_engine
    assert second_answer is second_engine


def test_each_engine_keeps_the_options_it_was_started_with(mocker):
    """Two engines started with different options in two contexts keep their own (C8, C7).

    The spike's goldens recorded the same options, so a mix-up could not show there.
    """
    first_context = EngineContext(name='first')
    second_context = EngineContext(name='second')
    with first_context.active():
        first_engine = _make_engine(mocker, '--target-fps', '30')
        first_engine.scene_manager.game_engine = first_engine
    with second_context.active():
        second_engine = _make_engine(mocker, '--target-fps', '50')
        second_engine.scene_manager.game_engine = second_engine
    with first_context.active():
        first_manager_target = SceneManager().OPTIONS['target_fps']
        first_view_options = GameEngine.OPTIONS
    for context in (first_context, second_context):
        with context.active():
            reset_sources()

    assert first_engine.OPTIONS['target_fps'] == 30.0
    assert second_engine.OPTIONS['target_fps'] == 50.0
    assert first_manager_target == 30.0
    # Read on the class, the view is None where no engine runs (here one does)
    assert first_view_options is not None
    assert first_view_options['target_fps'] == 30.0


def test_current_engine_refuses_when_no_engine_runs_in_the_context():
    """A context no engine was made in names itself in the refusal."""
    with (
        EngineContext(name='idle').active(),
        pytest.raises(
            NoRunningEngineError,
            match=re.escape("No game engine is running in the engine context 'idle'"),
        ),
    ):
        current_engine()


def test_an_engine_that_shut_down_is_no_longer_current(mocker):
    """_shutdown clears the context's engine, so the finished engine is not kept alive."""
    engine = _make_engine(mocker, '--target-fps', '30')
    mocker.patch('pygame.display.quit')
    mocker.patch('pygame.quit')
    engine._shutdown()

    with pytest.raises(NoRunningEngineError):
        current_engine()


class HalfMadeEngineError(RuntimeError):
    """Raised by a stand-in display open, after the engine made itself current."""


def test_an_engine_whose_init_fails_after_registering_is_not_left_current(mocker):
    """A failure after __init__ registers the engine clears it again, and propagates."""
    mocker.patch.object(PlainWindowEngine, 'initialize_display', side_effect=HalfMadeEngineError)

    with pytest.raises(HalfMadeEngineError):
        _make_engine(mocker, '--target-fps', '30')
    with pytest.raises(NoRunningEngineError):
        current_engine()


def test_an_engine_that_is_not_current_shuts_down_leaving_the_current_one(mocker):
    """Only the engine the context holds is cleared: a newer engine stays current."""
    earlier_engine = _make_engine(mocker, '--target-fps', '30')
    later_engine = _make_engine(mocker, '--target-fps', '50')
    mocker.patch('pygame.display.quit')
    mocker.patch('pygame.quit')
    earlier_engine._shutdown()

    assert current_engine() is later_engine


def test_each_engine_keeps_its_own_game(mocker):
    """An engine built before another keeps its own game (audit C9)."""
    first_context = EngineContext(name='first')
    second_context = EngineContext(name='second')
    with first_context.active():
        first_engine = _make_engine(mocker, '--target-fps', '30', game=EngineTestGame)
    with second_context.active():
        _make_engine(mocker, '--target-fps', '50', game=NoIconGame)
    for context in (first_context, second_context):
        with context.active():
            reset_sources()

    assert first_engine.game is EngineTestGame


def test_each_engine_notes_its_own_missing_and_unimplemented_events(mocker, caplog):
    """One engine's missing handlers and unimplemented events are never another's (C11)."""
    first_context = EngineContext(name='first')
    second_context = EngineContext(name='second')
    with first_context.active():
        first_engine = _make_engine(mocker, '--target-fps', '30')
    with second_context.active():
        second_engine = _make_engine(mocker, '--target-fps', '50')
    first_engine.on_never_defined_event(events.HashableEvent(pygame.USEREVENT))
    first_engine.process_unimplemented_event(events.HashableEvent(UNMAPPED_EVENT_TYPE))
    # Only the second engine's record may answer the check below, whatever level was in force
    # for the first engine's (Task 7 review, minor 1)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger='game.engine'):
        second_engine.on_never_defined_event(events.HashableEvent(pygame.USEREVENT))
    for context in (first_context, second_context):
        with context.active():
            reset_sources()

    assert any(
        record.getMessage().startswith('Unimplemented method called: on_never_defined_event')
        for record in caplog.records
    )
    assert UNMAPPED_EVENT_TYPE not in second_engine.unimplemented_events
