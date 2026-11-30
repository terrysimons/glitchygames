"""Tests for the SDL driver defaults that tests/harness.py applies to every test run.

Also the driver isolation it applies after each test (tests/sdl_driver_isolation.py): a test
that moved the SDL driver variables, display or mixer off the run's drivers (an engine run with
--headless) is put back on them. The run's drivers are 'dummy' on a dummy run, so these tests
move things off them by naming other drivers, which works on any run.
"""

import os

import pygame
import pytest

from glitchygames.checks import required
from glitchygames.display_mode import set_display_mode
from tests.display_canvas import (
    TEST_DISPLAY_SIZE,
    canvas_color_at,
    display_looks_entirely_black,
    real_display_surface,
    show_canvas_on_new_display,
)
from tests.harness import TEST_WINDOWS_HIDDEN
from tests.sdl_defaults import (
    SDL_DRIVER_ENVIRONMENT_FOR_RUN,
    SDL_DRIVER_VARIABLES,
    SDL_JOYSTICK_DRIVER_VARIABLES,
    SDL_SIGNAL_HANDLERS_VARIABLE,
    default_joystick_drivers_off,
    default_sdl_drivers_to_dummy,
    default_sdl_signal_handlers_off,
)
from tests.sdl_driver_isolation import (
    MixerState,
    SdlDriverState,
    live_sdl_driver_state,
    restore_run_sdl_drivers,
)

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# Driver names no run uses: a run state naming them makes the live drivers differ from the run's
OTHER_VIDEO_DRIVER = 'other-video-driver'
OTHER_AUDIO_DRIVER = 'other-audio-driver'
# A mixer format and channel count unlike pygame's defaults (44100 Hz, 16-bit, stereo, 8)
OTHER_MIXER_FORMAT = (22050, -16, 1)
OTHER_MIXING_CHANNEL_COUNT = 5


def test_real_input_devices_are_hidden_from_the_tests():
    """No joystick or game controller attached to the machine reaches a test.

    A real pad (a DualSense on the desk) changed what tests saw: SDL's joystick drivers are
    off for the run (tests/sdl_defaults.py), so only the tests' stand-ins exist
    (tests/input/stand_in_devices.py). Trivially true on a machine without pads, such as CI.
    """
    pygame.joystick.init()
    # Pump first: macOS reports connected pads as device-added events (--list-input-devices)
    pygame.event.pump()

    assert pygame.joystick.get_count() == 0


def test_defaulting_turns_sdls_signal_handlers_off(monkeypatch):
    """Unset, SDL_NO_SIGNAL_HANDLERS becomes '1': the run's pygame starts as an engine's would.

    The harness starts pygame for the whole run before any engine; without the hint SDL would
    install its own SIGINT/SIGTERM handlers, and every engine would warn that it found them.
    """
    monkeypatch.delenv(SDL_SIGNAL_HANDLERS_VARIABLE, raising=False)

    default_sdl_signal_handlers_off()

    assert os.environ[SDL_SIGNAL_HANDLERS_VARIABLE] == '1'


def test_defaulting_keeps_a_signal_handler_hint_the_invoker_set(monkeypatch):
    """A value the invoker set is left alone."""
    monkeypatch.setenv(SDL_SIGNAL_HANDLERS_VARIABLE, '0')

    default_sdl_signal_handlers_off()

    assert os.environ[SDL_SIGNAL_HANDLERS_VARIABLE] == '0'


def test_defaulting_turns_unset_joystick_drivers_off(monkeypatch):
    """Unset joystick-driver variables become '0', and are reported as defaulted."""
    for name in SDL_JOYSTICK_DRIVER_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    assert default_joystick_drivers_off() == SDL_JOYSTICK_DRIVER_VARIABLES
    for name in SDL_JOYSTICK_DRIVER_VARIABLES:
        assert os.environ[name] == '0'


def test_defaulting_keeps_a_joystick_driver_the_invoker_turned_on(monkeypatch):
    """A joystick driver the invoker set (to test with a real pad) is left alone."""
    for name in SDL_JOYSTICK_DRIVER_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('SDL_JOYSTICK_MFI', '1')

    defaulted = default_joystick_drivers_off()

    assert 'SDL_JOYSTICK_MFI' not in defaulted
    assert os.environ['SDL_JOYSTICK_MFI'] == '1'


def test_drivers_are_dummy_unless_the_invoker_set_them(sdl_variables_defaulted_at_startup):
    """Each driver is 'dummy' for this run, unless the process started with its own value."""
    for name in SDL_DRIVER_VARIABLES:
        if name in sdl_variables_defaulted_at_startup:
            assert os.environ[name] == 'dummy'
        else:
            assert os.environ[name], f'{name} was set by the invoker and must not be empty'


def test_defaulting_sets_unset_drivers_to_dummy(monkeypatch):
    """Unset driver variables become 'dummy', and are reported as defaulted."""
    for name in SDL_DRIVER_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    assert default_sdl_drivers_to_dummy() == SDL_DRIVER_VARIABLES
    for name in SDL_DRIVER_VARIABLES:
        assert os.environ[name] == 'dummy'


def test_defaulting_keeps_a_value_the_invoker_set(monkeypatch):
    """A driver the invoker already chose is left alone and not reported as defaulted."""
    monkeypatch.setenv('SDL_VIDEODRIVER', 'cocoa')
    monkeypatch.delenv('SDL_AUDIODRIVER', raising=False)

    assert default_sdl_drivers_to_dummy() == ('SDL_AUDIODRIVER',)
    assert os.environ['SDL_VIDEODRIVER'] == 'cocoa'
    assert os.environ['SDL_AUDIODRIVER'] == 'dummy'


def test_the_run_environment_is_the_variables_after_defaulting():
    """The run's variables are the ones decided at startup, for every driver variable."""
    assert tuple(SDL_DRIVER_ENVIRONMENT_FOR_RUN) == SDL_DRIVER_VARIABLES
    for name in SDL_DRIVER_VARIABLES:
        assert SDL_DRIVER_ENVIRONMENT_FOR_RUN[name]


def test_the_run_state_is_what_every_test_starts_on(run_sdl_driver_state):
    """Each test starts on the run's display and mixer drivers, with the run's mixer format."""
    assert run_sdl_driver_state.video_driver is not None
    assert run_sdl_driver_state.mixer is not None
    assert live_sdl_driver_state().driver_names() == run_sdl_driver_state.driver_names()
    for name in SDL_DRIVER_VARIABLES:
        assert os.environ[name] == SDL_DRIVER_ENVIRONMENT_FOR_RUN[name]


def test_nothing_is_restored_when_nothing_changed(run_sdl_driver_state):
    """A test that changed no driver costs a few reads: the display is not reopened."""
    display_before = real_display_surface()

    restored = restore_run_sdl_drivers(
        run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
        run_state=run_sdl_driver_state,
        hides_windows=TEST_WINDOWS_HIDDEN,
    )

    assert restored == []
    assert real_display_surface() is display_before


def test_driver_variables_a_test_changed_are_put_back(monkeypatch, run_sdl_driver_state):
    """What --headless leaves behind: the variables naming another driver are set back."""
    monkeypatch.setenv('SDL_VIDEODRIVER', OTHER_VIDEO_DRIVER)
    monkeypatch.delenv('SDL_AUDIODRIVER')

    restored = restore_run_sdl_drivers(
        run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
        run_state=run_sdl_driver_state,
        hides_windows=TEST_WINDOWS_HIDDEN,
    )

    assert restored == [
        f"SDL_VIDEODRIVER (was '{OTHER_VIDEO_DRIVER}')",
        'SDL_AUDIODRIVER (was None)',
    ]
    for name in SDL_DRIVER_VARIABLES:
        assert os.environ[name] == SDL_DRIVER_ENVIRONMENT_FOR_RUN[name]


def test_a_display_on_another_driver_is_reopened_on_the_runs_showing_the_canvas(
    run_sdl_driver_state,
):
    """The display is restarted on the run's driver and shows the canvas, never black.

    The run state names another driver, so the live display differs from it on any run; it
    is restarted on the driver the run's variables name (the live one here).
    """
    live_video_driver = pygame.display.get_driver()
    required(pygame.display.get_surface(), what='the display').fill((0, 0, 0))
    set_display_mode(size=(320, 200))
    other_run_state = run_sdl_driver_state.model_copy(update={'video_driver': OTHER_VIDEO_DRIVER})

    restored = restore_run_sdl_drivers(
        run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
        run_state=other_run_state,
        hides_windows=TEST_WINDOWS_HIDDEN,
    )

    assert restored == [f"the display (video driver '{live_video_driver}')"]
    display = real_display_surface()
    assert display is not None
    assert display.get_size() == TEST_DISPLAY_SIZE
    assert not display_looks_entirely_black(display)
    assert display.get_at((0, 0))[:3] == canvas_color_at(x=0, y=0)[:3]
    assert live_sdl_driver_state().driver_names() == run_sdl_driver_state.driver_names()


def test_a_display_reopened_in_a_run_that_hides_its_windows_is_hidden(run_sdl_driver_state):
    """A run that hides its test windows gets its reopened display hidden too (BUGS.md #272).

    The restore opened the display through pygame's own set_mode, captured before the harness
    hid test windows (tests/hidden_test_windows.py), so on cocoa every test after a --headless
    engine ran on a shown window: one that could take the keyboard, and lose it as the next
    game's set_mode hid it again, posting a WINDOWFOCUSLOST that paused Clockwork Keep.
    Hidden is told by ``pygame.display.get_active`` (False for a hidden window, on dummy too).
    """
    other_run_state = run_sdl_driver_state.model_copy(update={'video_driver': OTHER_VIDEO_DRIVER})
    try:
        restore_run_sdl_drivers(
            run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
            run_state=other_run_state,
            hides_windows=True,
        )

        assert real_display_surface() is not None
        assert not pygame.display.get_active()
    finally:
        # The run's own window back for the next test (shown on a run that shows its windows)
        show_canvas_on_new_display()


def test_a_display_reopened_in_a_run_that_shows_its_windows_is_shown(run_sdl_driver_state):
    """A run that shows its test windows (dummy, or asked to) reopens its display shown."""
    other_run_state = run_sdl_driver_state.model_copy(update={'video_driver': OTHER_VIDEO_DRIVER})
    try:
        restore_run_sdl_drivers(
            run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
            run_state=other_run_state,
            hides_windows=False,
        )

        assert real_display_surface() is not None
        assert pygame.display.get_active()
    finally:
        # The run's own window back for the next test (hidden on a run that hides its windows)
        show_canvas_on_new_display()


def test_a_mixer_on_another_driver_is_restarted_with_the_runs_format(run_sdl_driver_state):
    """The mixer comes back on the run's driver with the run's format and channel count."""
    run_mixer = run_sdl_driver_state.mixer
    assert run_mixer is not None
    other_run_state = SdlDriverState(
        video_driver=run_sdl_driver_state.video_driver,
        mixer=MixerState(
            audio_driver=OTHER_AUDIO_DRIVER,
            mixer_format=OTHER_MIXER_FORMAT,
            mixing_channel_count=OTHER_MIXING_CHANNEL_COUNT,
        ),
    )
    try:
        restored = restore_run_sdl_drivers(
            run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
            run_state=other_run_state,
            hides_windows=TEST_WINDOWS_HIDDEN,
        )

        assert restored == [f"the mixer (audio driver '{run_mixer.audio_driver}')"]
        assert pygame.mixer.get_init() == OTHER_MIXER_FORMAT
        assert pygame.mixer.get_num_channels() == OTHER_MIXING_CHANNEL_COUNT
    finally:
        # The run's own mixer back for the next test: the live one now differs from a state
        # naming yet another driver, so it is restarted with the run's format
        restore_run_sdl_drivers(
            run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
            run_state=run_sdl_driver_state.model_copy(
                update={'mixer': run_mixer.model_copy(update={'audio_driver': OTHER_AUDIO_DRIVER})}
            ),
            hides_windows=TEST_WINDOWS_HIDDEN,
        )
    assert live_sdl_driver_state() == run_sdl_driver_state


def test_a_mixer_a_test_stopped_is_started_again(run_sdl_driver_state):
    """A stopped mixer is started again with the run's format, as every test starts with one."""
    pygame.mixer.quit()

    restored = restore_run_sdl_drivers(
        run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
        run_state=run_sdl_driver_state,
        hides_windows=TEST_WINDOWS_HIDDEN,
    )

    assert restored == ['the mixer (audio driver None)']
    assert live_sdl_driver_state() == run_sdl_driver_state


def test_without_pygame_running_only_the_variables_are_put_back(monkeypatch, run_sdl_driver_state):
    """After pygame.quit() nothing is started: the next test's setup starts pygame."""
    monkeypatch.setenv('SDL_AUDIODRIVER', OTHER_AUDIO_DRIVER)
    pygame.quit()

    restored = restore_run_sdl_drivers(
        run_environment=SDL_DRIVER_ENVIRONMENT_FOR_RUN,
        run_state=run_sdl_driver_state,
        hides_windows=TEST_WINDOWS_HIDDEN,
    )

    assert restored == [f"SDL_AUDIODRIVER (was '{OTHER_AUDIO_DRIVER}')"]
    assert not pygame.get_init()
    assert live_sdl_driver_state() == SdlDriverState(video_driver=None, mixer=None)
