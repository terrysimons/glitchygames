"""The playback tests' frame runner, ``step_finishing`` (tests/replay/playback_fixtures.py).

Its live frames must draw the same pictures however long each frame really took: a test that
draws compares its frames between runs and drivers (docs/quality/driver_comparison.md), and a
measured frame time once moved Zombies' TV static on a busy machine
(bugs/2026-12-13-live-test-frames-run-on-measured-frame-time.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Self, override

import pygame
import pytest

from glitchygames import clock
from glitchygames.live_sources import LiveSources
from glitchygames.render_target import display_surface
from glitchygames.replay.tools.golden_traces import FRAME_SECONDS
from tests.replay.playback_fixtures import step_finishing
from tests.world.frame_harness import running_scene
from tests.world.test_frame_integration import CameraFreeScene, ScreenSprite

if TYPE_CHECKING:
    from collections.abc import Callable

    from pytest_mock import MockerFixture

    from glitchygames.replay.tools.golden_traces import GoldenTraceSceneManager

# The live frames each run draws, and the ticks whose frames take long (a busy machine)
LIVE_FRAMES = 6
SLOW_TICKS = frozenset({2, 3})
# How much longer a slow frame takes than it really does: far more than a 60 FPS frame
SLOW_FRAME_EXTRA_SECONDS = 0.25
# The marker moves this far per second of game time, so any change in the dt its scene's
# logic received moves it by at least a pixel
MARKER_PIXELS_PER_SECOND = 1000
MARKER_TRAVEL_PIXELS = 200


class GameTimeMarkerScene(CameraFreeScene):
    """Draws a marker where its game time puts it, and tells a hook when each tick runs."""

    NAME = 'Game Time Marker'

    @override
    def setup(self: Self) -> None:
        """Add the marker; no tick has run and nobody listens for one yet."""
        super().setup()
        self.marker = ScreenSprite()
        self.all_sprites.add(self.marker)
        self.ticks_run = 0
        self.on_tick: Callable[[int], None] | None = None

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Tell the hook which tick this is, then move the marker to the game time's place.

        Args:
            dt: The frame's delta time in seconds.

        """
        if self.on_tick is not None:
            self.on_tick(self.ticks_run)
        self.ticks_run += 1
        marker_x = round(self.game_time * MARKER_PIXELS_PER_SECOND) % MARKER_TRAVEL_PIXELS
        self.marker.rect.x = marker_x
        self.marker.dirty = 1
        self.dirty = 1


def active_marker_scene(manager: GoldenTraceSceneManager) -> GameTimeMarkerScene:
    """Return the active scene, checked to be the marker scene.

    Returns:
        The active GameTimeMarkerScene.

    """
    scene = manager.active_scene
    assert isinstance(scene, GameTimeMarkerScene)
    return scene


def slow_counter(*, mocker: MockerFixture) -> Callable[[int], None]:
    """Patch the engine's counter to run ahead on slow ticks; return the scene's tick hook.

    The counter reads the real one plus the time slow ticks added, so a frame holding a slow
    tick measures SLOW_FRAME_EXTRA_SECONDS longer than it really took.

    Returns:
        The hook to give the scene's ``on_tick``.

    """
    real_counter = clock.raw_counter_seconds
    extra_seconds = [0.0]
    mocker.patch.object(
        clock, 'raw_counter_seconds', side_effect=lambda: real_counter() + extra_seconds[0]
    )

    def on_tick(tick: int) -> None:
        if tick in SLOW_TICKS:
            extra_seconds[0] += SLOW_FRAME_EXTRA_SECONDS

    return on_tick


def drawn_live_frames(*, on_tick: Callable[[int], None] | None) -> list[bytes]:
    """Run the marker scene's live frames with ``step_finishing`` (its defaults), one at a time.

    Args:
        on_tick: The scene's tick hook (slow ticks), or None.

    Returns:
        The display's RGB bytes after each frame.

    """
    frames: list[bytes] = []
    with running_scene(GameTimeMarkerScene) as manager:
        active_marker_scene(manager).on_tick = on_tick
        for _ in range(LIVE_FRAMES):
            step_finishing(manager)
            surface = display_surface()
            assert surface is not None
            frames.append(pygame.image.tobytes(surface, 'RGB'))
    return frames


@pytest.mark.draws_frames
def test_slow_live_frames_draw_what_quick_ones_do(mocker: MockerFixture):
    """Two slow live frames draw the same pictures as quick ones: live frames run on a fixed dt.

    The regression test for Zombies' stage-2 playback (its last live frames moved the TV static
    about one run in four under load). The fixed dt is the harness's (tests/live_frame_time.py).
    """
    quick_frames = drawn_live_frames(on_tick=None)
    slow_frames = drawn_live_frames(on_tick=slow_counter(mocker=mocker))

    differing = [
        index
        for index, (quick, slow) in enumerate(zip(quick_frames, slow_frames, strict=True))
        if quick != slow
    ]
    assert differing == []


@pytest.mark.draws_frames
def test_live_frames_take_the_fixed_frame_time(mocker: MockerFixture):
    """By default a slow live frame takes the harness's FRAME_SECONDS."""
    with running_scene(GameTimeMarkerScene) as manager:
        active_marker_scene(manager).on_tick = slow_counter(mocker=mocker)
        step_finishing(manager, frames=max(SLOW_TICKS) + 1)

        assert manager.dt == FRAME_SECONDS


@pytest.mark.draws_frames
def test_live_frames_take_a_given_frame_time_and_the_door_is_put_back(mocker: MockerFixture):
    """A caller may pin the live frames to another frame time; after them the door is as it was."""
    long_frame_seconds = 0.2
    door_before = LiveSources.__dict__['frame_seconds']
    with running_scene(GameTimeMarkerScene) as manager:
        active_marker_scene(manager).on_tick = slow_counter(mocker=mocker)
        step_finishing(manager, frames=max(SLOW_TICKS) + 1, live_frame_seconds=long_frame_seconds)

        assert manager.dt == long_frame_seconds
    assert LiveSources.__dict__['frame_seconds'] is door_before


@pytest.mark.measured_frame_time(reason='checks that an opted-in test gets the measurement')
@pytest.mark.frames_vary(reason='its live frames take their measured frame time, on purpose')
@pytest.mark.draws_frames
def test_measured_live_frames_take_the_slow_frames_real_time(mocker: MockerFixture):
    """In a test that measures its frame time, a slow frame's dt holds its delay."""
    with running_scene(GameTimeMarkerScene) as manager:
        active_marker_scene(manager).on_tick = slow_counter(mocker=mocker)
        step_finishing(manager, frames=max(SLOW_TICKS) + 1)

        assert manager.dt >= SLOW_FRAME_EXTRA_SECONDS
