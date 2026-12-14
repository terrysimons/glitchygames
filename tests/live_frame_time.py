"""The test harness serves every test's live frames a fixed frame time (tests/harness.py).

Live play gives scene logic each frame's measured start-to-start time through the live
frame-time door (``LiveSources.frame_seconds``), so a frame drawn after a slow frame on a busy
machine differs from the same frame on an idle one: Zombies' stage-2 playback test moved its TV
static about one run in four under load
(bugs/2026-12-13-live-test-frames-run-on-measured-frame-time.md). So the harness pins that door,
for every test from the start of its setup to the end of its teardown, to ``FRAME_SECONDS`` (the
golden-trace harness's 1/60 s): every live loop a test runs in this process (``start()``,
``begin_frames``/``run_frame_step``, ``GameHost.run_async``, the playback tests'
``step_finishing``) takes it. A replay's frames still take the recording's dt, and a test's own
pin of the door (``mocker.patch.object(LiveSources, 'frame_seconds', ...)``) goes over this one
for as long as it holds.

A test about real frame timing opts out with ``@pytest.mark.measured_frame_time(reason=...)``:
its live frames take their measurement. Such a test's frames vary with the machine's load, so a
test that also draws (``draws_frames``) must be marked ``frames_vary(reason=...)`` too, or the
harness fails it at setup (``measured_frame_time_problem``).

Not covered: a game a test runs in a child process, which measures its own frames.
"""

from __future__ import annotations

import pytest

from glitchygames.live_sources import LiveSources
from glitchygames.replay.tools.golden_traces import FRAME_SECONDS
from glitchygames.testing.frame_fingerprints import DRAWS_FRAMES_MARKER, FRAMES_VARY_MARKER

MEASURED_FRAME_TIME_MARKER = 'measured_frame_time'
MEASURED_FRAME_TIME_MARKER_HELP = (
    f'{MEASURED_FRAME_TIME_MARKER}(reason): the test is about real frame timing, so its live '
    'frames take their measured frame time instead of the fixed FRAME_SECONDS the harness '
    f'serves every other test (tests/live_frame_time.py); one that draws must also be marked '
    f'{FRAMES_VARY_MARKER}(reason)'
)
# The frame time the harness serves every live frame
FIXED_LIVE_FRAME_SECONDS = FRAME_SECONDS
# Where an item keeps the patcher that pins its live door, from setup to teardown
LIVE_FRAME_TIME_PATCH_KEY = pytest.StashKey[pytest.MonkeyPatch]()


def fixed_live_frame_seconds(self: LiveSources, *, measured: float) -> float:
    """Answer the live frame-time door with the harness's fixed frame time.

    Args:
        self: The live doors (not used).
        measured: The frame's measured start-to-start time (not used).

    Returns:
        ``FIXED_LIVE_FRAME_SECONDS``.

    """
    del self, measured
    return FIXED_LIVE_FRAME_SECONDS


def measures_its_frame_time(*, item: pytest.Item) -> bool:
    """Tell whether a test opted into its live frames' measured frame time.

    Args:
        item: The test.

    Returns:
        True when it is marked ``measured_frame_time``.

    """
    return item.get_closest_marker(MEASURED_FRAME_TIME_MARKER) is not None


def measured_frame_time_problem(*, item: pytest.Item) -> str | None:
    """Say why a test's markers are wrong for a measured frame time, if they are.

    Args:
        item: The test.

    Returns:
        The problem: a test that measures its frame time and draws without ``frames_vary``, or
        one marked ``measured_frame_time`` with no reason; else None.

    """
    marker = item.get_closest_marker(MEASURED_FRAME_TIME_MARKER)
    if marker is None:
        return None
    if not str(marker.kwargs.get('reason', '')).strip():
        return (
            f'{item.nodeid} is marked {MEASURED_FRAME_TIME_MARKER} without a reason: say why it '
            'needs its live frames measured, as reason=...'
        )
    draws = item.get_closest_marker(DRAWS_FRAMES_MARKER) is not None
    varies = item.get_closest_marker(FRAMES_VARY_MARKER) is not None
    if draws and not varies:
        return (
            f'{item.nodeid} is marked {MEASURED_FRAME_TIME_MARKER} and {DRAWS_FRAMES_MARKER}: '
            "its live frames take their measured time, so its frames vary with the machine's "
            f'load; mark it {FRAMES_VARY_MARKER}(reason=...) too, or drop '
            f'{MEASURED_FRAME_TIME_MARKER} so the harness serves it FRAME_SECONDS'
        )
    return None


def pin_live_frame_time(*, item: pytest.Item) -> None:
    """Pin the live frame-time door to the fixed frame time for a test, unless it opted out.

    Args:
        item: The test about to be set up.

    """
    if measures_its_frame_time(item=item):
        return
    patcher = pytest.MonkeyPatch()
    patcher.setattr(LiveSources, 'frame_seconds', fixed_live_frame_seconds)
    item.stash[LIVE_FRAME_TIME_PATCH_KEY] = patcher


def unpin_live_frame_time(*, item: pytest.Item) -> None:
    """Put back the live frame-time door a test's setup pinned (nothing if it was not pinned).

    Args:
        item: The test that has been torn down.

    """
    patcher = item.stash.get(LIVE_FRAME_TIME_PATCH_KEY, None)
    if patcher is None:
        return
    del item.stash[LIVE_FRAME_TIME_PATCH_KEY]
    patcher.undo()
