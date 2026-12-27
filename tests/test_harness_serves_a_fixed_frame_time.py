"""The test harness serves every test's live frames a fixed frame time (tests/live_frame_time.py).

Live play gives scene logic each frame's measured start-to-start time, so a frame drawn after a
slow frame on a busy machine differs from the same frame on an idle one: Zombies' stage-2
playback test moved its TV static about one run in four under load
(bugs/2026-12-13-live-test-frames-run-on-measured-frame-time.md). These tests run the engine's
own live loop (``begin_frames`` and ``run_frame_step``, as ``start()`` and ``run_async`` do) and
make two of its frames slow through the engine's counter.
"""

from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.live_sources import LiveSources
from glitchygames.render_target import display_surface
from glitchygames.replay.tools.golden_traces import FRAME_SECONDS
from tests.inner_pytest_run import run_inner_pytest
from tests.live_frame_time import FIXED_LIVE_FRAME_SECONDS
from tests.replay.test_playback_fixtures import (
    LIVE_FRAMES,
    SLOW_FRAME_EXTRA_SECONDS,
    GameTimeMarkerScene,
    active_marker_scene,
    slow_counter,
)
from tests.world.frame_harness import running_scene

if TYPE_CHECKING:
    from collections.abc import Callable

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

INNER_RUN_TIMEOUT_SECONDS = 120.0
# Inner tests: the door's answer by default and when measured, and the markers the harness
# requires of a test that measures its frame time
INNER_FRAME_TIME_TESTS = textwrap.dedent(
    """
    import pytest

    from glitchygames.live_sources import LiveSources

    MEASURED_SECONDS = 0.25


    def test_a_default_frame_is_fixed():
        assert LiveSources.frame_seconds(None, measured=MEASURED_SECONDS) == 1 / 60


    @pytest.mark.measured_frame_time(reason='times real frames')
    def test_b_measured_frame_is_measured():
        assert LiveSources.frame_seconds(None, measured=MEASURED_SECONDS) == MEASURED_SECONDS


    @pytest.mark.measured_frame_time(reason='times real frames')
    @pytest.mark.draws_frames
    def test_c_measured_and_drawing_without_frames_vary():
        pass


    @pytest.mark.measured_frame_time(reason='times real frames')
    @pytest.mark.frames_vary(reason='its frames take their measured time')
    @pytest.mark.draws_frames
    def test_d_measured_and_drawing_with_frames_vary():
        pass


    @pytest.mark.measured_frame_time
    def test_e_measured_without_a_reason():
        pass


    def test_f_the_next_default_frame_is_fixed_again():
        assert LiveSources.frame_seconds(None, measured=MEASURED_SECONDS) == 1 / 60
    """
)


def live_loop_frames(*, on_tick: Callable[[int], None] | None) -> tuple[list[bytes], list[float]]:
    """Run the marker scene's live loop, unpaced, one frame step at a time.

    Args:
        on_tick: The scene's tick hook (slow ticks), or None.

    Returns:
        The display's RGB bytes after each frame, and each frame's dt as it ended.

    """
    frames: list[bytes] = []
    frame_times: list[float] = []
    with running_scene(GameTimeMarkerScene) as manager:
        active_marker_scene(manager).on_tick = on_tick
        frame_start_seconds = manager.begin_frames()
        for _ in range(LIVE_FRAMES):
            frame_start_seconds = manager.run_frame_step(
                frame_start_seconds=frame_start_seconds, paced=False
            )
            surface = display_surface()
            assert surface is not None
            frames.append(pygame.image.tobytes(surface, 'RGB'))
            frame_times.append(manager.dt)
        return frames, frame_times


@pytest.mark.draws_frames
def test_slow_live_loop_frames_draw_what_quick_ones_do(mocker: MockerFixture):
    """Two slow frames of the live loop draw the same pictures as quick ones."""
    quick_frames, _ = live_loop_frames(on_tick=None)
    slow_frames, slow_frame_times = live_loop_frames(on_tick=slow_counter(mocker=mocker))

    differing = [
        index
        for index, (quick, slow) in enumerate(zip(quick_frames, slow_frames, strict=True))
        if quick != slow
    ]
    assert differing == []
    assert set(slow_frame_times) == {FRAME_SECONDS}


@pytest.mark.measured_frame_time(reason='checks that the opted-in live loop takes the measurement')
@pytest.mark.frames_vary(reason='its live frames take their measured frame time, on purpose')
@pytest.mark.draws_frames
def test_a_test_that_measures_its_frame_time_gets_the_slow_frames_real_time(
    mocker: MockerFixture,
):
    """Opted in, the live loop's slow frame gives logic its measured, longer dt."""
    _, frame_times = live_loop_frames(on_tick=slow_counter(mocker=mocker))

    assert max(frame_times) >= SLOW_FRAME_EXTRA_SECONDS


def test_the_harness_pins_the_live_door_for_the_test():
    """While a test runs, the live door answers the harness's fixed frame time."""
    assert LiveSources(random_seed=1).frame_seconds(measured=0.25) == FIXED_LIVE_FRAME_SECONDS


# Inner tests: a module-scoped fixture pins the door during the first test's setup, which the
# harness would drop at that test's end; the fixture's own undo then, at the module's end, puts
# back the first test's harness door over the last test's
INNER_WIDE_PIN_TESTS = textwrap.dedent(
    """
    import pytest

    from glitchygames.live_sources import LiveSources


    @pytest.fixture(scope='module')
    def module_wide_door():
        patcher = pytest.MonkeyPatch()
        patcher.setattr(LiveSources, 'frame_seconds', lambda sources, *, measured: 0.5)
        yield
        patcher.undo()


    def test_a_first_test_under_a_module_pin(module_wide_door):
        assert LiveSources.frame_seconds(None, measured=0.25) == 0.5


    def test_b_the_last_test_under_the_module_pin_errors_at_the_modules_end(monkeypatch):
        monkeypatch.setattr(LiveSources, 'frame_seconds', lambda sources, *, measured: 0.5)
        assert LiveSources.frame_seconds(None, measured=0.25) == 0.5
    """
)

# Inner test: a pin in function scope is undone before the harness looks at the door
INNER_FUNCTION_SCOPED_PIN_TESTS = textwrap.dedent(
    """
    import pytest

    from glitchygames.live_sources import LiveSources


    @pytest.fixture
    def function_scoped_door(monkeypatch):
        monkeypatch.setattr(LiveSources, 'frame_seconds', lambda sources, *, measured: 0.5)


    def test_a_fixture_pin_in_function_scope_passes(function_scoped_door):
        assert LiveSources.frame_seconds(None, measured=0.25) == 0.5


    def test_a_pin_inside_the_test_passes(mocker):
        mocker.patch.object(LiveSources, 'frame_seconds', return_value=0.5)
        assert LiveSources.frame_seconds(None, measured=0.25) == 0.5
    """
)


def test_a_wider_scoped_pin_of_the_door_fails_loudly(pytester: pytest.Pytester):
    """A module-scoped fixture's pin would be dropped after its first test: both ends fail.

    At the first test's end the door is the fixture's, not the harness's; at the module's end
    the fixture's own teardown puts back the first test's harness door, not the current one.
    """
    tests = pytester.makepyfile(test_inner_wide_pin=INNER_WIDE_PIN_TESTS)

    result = run_inner_pytest(
        pytester=pytester,
        arguments=['-rE', str(tests)],
        plugins=('tests.harness', 'glitchygames.testing.frame_fingerprints'),
        timeout_seconds=INNER_RUN_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=2, errors=2)
    result.stdout.fnmatch_lines([
        '*ERROR at teardown of test_a_first_test_under_a_module_pin*',
        '*left the live frame-time door pinned past its teardown*pin*only in function scope*',
        '*ERROR at teardown of test_b_the_last_test_under_the_module_pin_errors*',
    ])


def test_a_function_scoped_pin_of_the_door_passes(pytester: pytest.Pytester):
    """A pin undone at the test's own end (a fixture's or the test's) trips no check."""
    tests = pytester.makepyfile(test_inner_function_pin=INNER_FUNCTION_SCOPED_PIN_TESTS)

    result = run_inner_pytest(
        pytester=pytester,
        arguments=['-rE', str(tests)],
        plugins=('tests.harness', 'glitchygames.testing.frame_fingerprints'),
        timeout_seconds=INNER_RUN_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=2)


def test_the_markers_a_measured_frame_time_needs_are_enforced(pytester: pytest.Pytester):
    """Measured and drawing needs frames_vary, and a reason; the door is fixed again after.

    The inner run loads the harness, and the frame fingerprints plugin for its markers.
    """
    tests = pytester.makepyfile(test_inner_frame_time=INNER_FRAME_TIME_TESTS)

    result = run_inner_pytest(
        pytester=pytester,
        arguments=['-rE', str(tests)],
        plugins=('tests.harness', 'glitchygames.testing.frame_fingerprints'),
        timeout_seconds=INNER_RUN_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=4, errors=2)
    result.stdout.fnmatch_lines([
        (
            '*test_c_measured_and_drawing_without_frames_vary is marked measured_frame_time '
            'and draws_frames*mark it frames_vary(reason=...) too*'
        ),
        '*test_e_measured_without_a_reason is marked measured_frame_time without a reason*',
    ])
