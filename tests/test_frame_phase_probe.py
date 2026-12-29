"""The frame-phase probe's summaries and surface audit (scripts/frame_phase_probe.py)."""

from __future__ import annotations

import json
from typing import Any

import pygame
import pytest
from scripts import frame_phase_probe
from scripts.frame_phase_probe import (
    HITCH_FACTOR,
    PHASE_NAMES,
    audit_surfaces,
    blit_key,
    distribution,
    summarize,
    summarize_blits,
    summarize_ticks,
    surface_format,
)

from glitchygames.exit_codes import ExitCode

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

FRAME_SECONDS = 1 / 60


def frame_row(*, start: float, phases: dict[str, float] | None = None) -> dict[str, Any]:
    """Return a row as the probe records one (``FrameProbe._begin_frame`` and ``_end_frame``).

    Returns:
        The row.

    """
    return {
        'start': start,
        'scene': 'TitleScene',
        'game_time': start,
        'phases': phases or {'render_scene': 0.0004},
        'gc_pauses': [],
        'sprites_blitted': 5,
        'rect_count': 5,
        'rect_area': 66616,
        'duration': 0.0006,
    }


def tick(*, seconds: float, ran_frame: bool) -> dict[str, Any]:
    """Return a tick as the probe records one (its pacer wrapper).

    Returns:
        The tick.

    """
    return {
        'tick_seconds': seconds,
        'period_seconds': FRAME_SECONDS,
        'accumulated_before': 0.0,
        'accumulated_after': 0.0,
        'ticks_since_frame_before': 1,
        'ticks_since_frame_after': 0 if ran_frame else 1,
        'measured_tick_seconds': FRAME_SECONDS / 2,
        'ran_frame': ran_frame,
    }


class TestWrappedNames:
    """The engine names the probe wraps or reads by string still exist.

    The probe patches private SceneManager and TickPacer members by name, so a rename in the
    engine would otherwise break it only when someone next measures a browser.
    """

    def test_every_scene_manager_method_the_probe_wraps_exists(self):
        from glitchygames.scenes import scene as scene_module

        names = [frame_phase_probe.FRAME_METHOD, *frame_phase_probe.MANAGER_PHASES.values()]
        missing = [
            name for name in names if not callable(getattr(scene_module.SceneManager, name, None))
        ]
        assert missing == []

    def test_every_drawing_and_display_function_the_probe_wraps_exists(self):
        from glitchygames.scenes import scene as scene_module

        owners_and_names = [
            (pygame.sprite.LayeredDirty, 'clear'),
            (pygame.sprite.LayeredDirty, frame_phase_probe.DRAW_METHOD),
            (scene_module, 'make_opaque'),
            (pygame.display, 'update'),
            (pygame.display, 'flip'),
        ]
        missing = [
            name for owner, name in owners_and_names if not callable(getattr(owner, name, None))
        ]
        assert missing == []

    def test_the_sprite_groups_blit_method_the_blit_timer_wraps_exists(self):
        """``_draw_dirty_internal`` is pygame-ce's own; a pygame-ce that drops it fails here."""
        assert callable(getattr(pygame.sprite.LayeredDirty, frame_phase_probe.BLIT_METHOD, None))

    def test_the_pacer_method_and_both_counts_the_probe_reads_exist(self):
        from glitchygames import host

        pacer = host.TickPacer()
        assert callable(getattr(pacer, frame_phase_probe.PACER_METHOD, None))
        assert isinstance(getattr(pacer, frame_phase_probe.PACER_ACCUMULATOR), float)
        assert isinstance(getattr(pacer, frame_phase_probe.PACER_TICK_COUNT), int)

    def test_every_loader_screen_the_probe_announces_is_a_screen_of_the_loader(self):
        """Each is a method of the font flow's FontScreens protocol and of its screen."""
        from glitchygames.fonts.font_loader import FontScreens
        from glitchygames.fonts.font_loading_screen import FontLoadingScreen

        for name in frame_phase_probe.LOADER_SCREENS:
            assert callable(getattr(FontScreens, name, None)), name
            assert callable(getattr(FontLoadingScreen, name, None)), name


class StandInScreens:
    """A stand-in loader screen: its answer, and how often it was asked."""

    def __init__(self) -> None:
        """Start unasked."""
        self.calls = 0

    def download_answer(self, *, events: list[object]) -> str:
        """Answer as the prompt does when the player presses D.

        Returns:
            The answer.

        """
        del events
        self.calls += 1
        return 'download'


class TestLoaderScreenAnnouncements:
    """``announce_first_call``: one console line on a waiting screen's first frame."""

    def test_the_first_call_is_announced_once_and_every_call_answered(self, mocker):
        emitted: list[str] = []
        mocker.patch.object(StandInScreens, 'download_answer', StandInScreens.download_answer)
        probe = frame_phase_probe.FrameProbe(
            measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=emitted.append
        )

        probe.announce_first_call(owner=StandInScreens, name='download_answer')
        screens = StandInScreens()
        answers = [screens.download_answer(events=[]) for _ in range(3)]

        assert emitted == [frame_phase_probe.LOADER_SCREEN_MARKER + 'download_answer']
        assert answers == ['download'] * 3
        assert screens.calls == 3

    def test_the_report_lists_the_screens_announced_in_order(self, mocker):
        """The report says which waiting screens came before the first frame (none: [])."""
        emitted: list[str] = []
        for name in ('download_answer',):
            mocker.patch.object(StandInScreens, name, getattr(StandInScreens, name))
        probe = frame_phase_probe.FrameProbe(
            measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=emitted.append
        )
        probe.announce_first_call(owner=StandInScreens, name='download_answer')
        StandInScreens().download_answer(events=[])

        probe.report()

        report_line = emitted[-1]
        assert report_line.startswith(frame_phase_probe.REPORT_MARKER)
        report = json.loads(report_line[len(frame_phase_probe.REPORT_MARKER) :])
        assert report['loader_screens'] == ['download_answer']

    def test_installing_announces_every_waiting_screen_of_the_loading_screen(self, mocker):
        """Installing wraps each of FontLoadingScreen's LOADER_SCREENS (restored after the test)."""
        from glitchygames.fonts.font_loading_screen import FontLoadingScreen

        originals = {
            name: getattr(FontLoadingScreen, name) for name in frame_phase_probe.LOADER_SCREENS
        }
        for name, original in originals.items():
            mocker.patch.object(FontLoadingScreen, name, original)
        probe = frame_phase_probe.FrameProbe(
            measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=lambda _line: None
        )

        probe._wrap_loader_screens()

        wrapped = {name: getattr(FontLoadingScreen, name) for name in originals}
        assert all(wrapped[name] is not originals[name] for name in originals)
        assert all(wrapped[name].__wrapped__ is originals[name] for name in originals)


class TestDistribution:
    """``distribution``: count, median, nearest-rank percentiles and maximum."""

    def test_no_values_is_all_zero(self):
        assert distribution(values=[]) == {
            'count': 0,
            'median': 0.0,
            'p95': 0.0,
            'p99': 0.0,
            'max': 0.0,
        }

    def test_percentiles_are_nearest_rank(self):
        """Of 1 to 100, the 95th percentile is 95 and the 99th is 99 (nearest rank)."""
        result = distribution(values=[float(value) for value in range(100, 0, -1)])

        assert result == {'count': 100, 'median': 50.5, 'p95': 95.0, 'p99': 99.0, 'max': 100.0}

    def test_every_statistic_lies_within_the_values(self):
        values = [0.3, 0.1, 0.9, 0.4]
        result = distribution(values=values)

        assert min(values) <= result['median'] <= result['p95'] <= result['p99'] <= result['max']
        assert result['max'] == max(values)


class TestSummarize:
    """``summarize``: the frames' phases, intervals and hitches."""

    def test_even_frames_have_no_hitches(self):
        rows = [frame_row(start=index * FRAME_SECONDS) for index in range(60)]

        summary = summarize(rows=rows)

        assert summary['frames'] == 60
        assert summary['hitches'] == []
        assert summary['interval_seconds']['median'] == pytest.approx(FRAME_SECONDS)

    def test_a_late_frame_is_a_hitch_named_by_the_frame_before_it(self):
        starts = [index * FRAME_SECONDS for index in range(10)]
        # The gap after the sixth frame is two frames long
        starts[6:] = [start + FRAME_SECONDS for start in starts[6:]]
        rows = [frame_row(start=start) for start in starts]
        rows[5]['phases'] = {'sprites_draw': 0.002, 'display_update': 0.001}

        hitches = summarize(rows=rows)['hitches']

        assert len(hitches) == 1
        assert hitches[0]['game_time'] == rows[5]['game_time']
        assert hitches[0]['interval'] == pytest.approx(2 * FRAME_SECONDS)
        assert hitches[0]['slowest_phase'] == 'sprites_draw'

    def test_a_gap_at_the_hitch_factor_is_not_a_hitch(self):
        """Only intervals over HITCH_FACTOR times the median count."""
        starts = [index * FRAME_SECONDS for index in range(10)]
        starts[6:] = [start + (HITCH_FACTOR - 1) * FRAME_SECONDS * 0.99 for start in starts[6:]]

        assert summarize(rows=[frame_row(start=start) for start in starts])['hitches'] == []

    def test_every_phase_is_summarized_even_where_it_never_ran(self):
        summary = summarize(rows=[frame_row(start=0.0), frame_row(start=FRAME_SECONDS)])

        assert tuple(summary['phase_seconds']) == PHASE_NAMES
        assert summary['phase_seconds']['display_flip']['max'] == 0.0


class TestSummarizeTicks:
    """``summarize_ticks``: the outer ticks and how many each frame waited."""

    def test_sixty_fps_on_one_hundred_twenty_hertz_waits_two_ticks_a_frame(self):
        ticks = [
            tick(seconds=index * FRAME_SECONDS / 2, ran_frame=index % 2 == 0) for index in range(20)
        ]

        pacing = summarize_ticks(ticks=ticks)

        assert pacing['ticks'] == 20
        assert pacing['ticks_per_frame'] == {'2': 9}
        assert pacing['skipped_tick_gaps'] == []

    def test_uneven_waits_are_counted_by_length(self):
        """The judder measured in Chrome at 120 Hz: a frame after one tick, then after three."""
        ran = [True, False, True, True, False, False, True, False, True]
        ticks = [
            tick(seconds=index * FRAME_SECONDS / 2, ran_frame=runs)
            for index, runs in enumerate(ran)
        ]

        assert summarize_ticks(ticks=ticks)['ticks_per_frame'] == {'1': 1, '2': 2, '3': 1}

    def test_a_late_tick_is_a_skipped_tick_gap(self):
        seconds = [index * FRAME_SECONDS / 2 for index in range(10)]
        seconds[7:] = [value + FRAME_SECONDS for value in seconds[7:]]
        ticks = [tick(seconds=value, ran_frame=True) for value in seconds]

        gaps = summarize_ticks(ticks=ticks)['skipped_tick_gaps']

        assert [gap['tick_seconds'] for gap in gaps] == [seconds[7]]

    def test_no_ticks_summarize_to_nothing(self):
        assert summarize_ticks(ticks=[]) == {
            'ticks': 0,
            'interval_seconds': distribution(values=[]),
            'ticks_per_frame': {},
            'skipped_tick_gaps': [],
        }


class TestSurfaceAudit:
    """``audit_surfaces`` and ``surface_format``: what decides each sprite's blit cost."""

    def test_a_per_pixel_alpha_image_in_the_display_format_matches_it(self):
        display = pygame.Surface((80, 48), depth=32)
        image = pygame.Surface((10, 10), pygame.SRCALPHA, depth=32)
        sprite = pygame.sprite.DirtySprite()
        sprite.image = image
        sprite.dirty = 2

        audit = audit_surfaces(display=display, sprites=[sprite])

        (audited,) = audit['sprites']
        assert audited['format']['per_pixel_alpha'] is True
        assert audited['dirty'] == 2
        assert audited['matches_display'] is (
            image.get_bitsize() == display.get_bitsize()
            and image.get_masks()[:3] == display.get_masks()[:3]
        )

    def test_an_image_of_another_depth_does_not_match(self):
        display = pygame.Surface((80, 48), depth=32)
        sprite = pygame.sprite.DirtySprite()
        sprite.image = pygame.Surface((10, 10), depth=16)

        (audited,) = audit_surfaces(display=display, sprites=[sprite])['sprites']

        assert audited['matches_display'] is False

    def test_without_a_display_nothing_matches_and_spriteless_images_are_skipped(self):
        imaged = pygame.sprite.DirtySprite()
        imaged.image = pygame.Surface((4, 4))
        imageless = pygame.sprite.DirtySprite()

        audit = audit_surfaces(display=None, sprites=[imaged, imageless])

        assert audit['display'] is None
        assert [entry['matches_display'] for entry in audit['sprites']] == [False]

    def test_surface_format_reports_a_colorkey(self):
        surface = pygame.Surface((4, 4), depth=32)
        surface.set_colorkey((255, 0, 255))

        assert surface_format(surface=surface)['colorkey'][:3] == [255, 0, 255]


def test_the_report_marker_is_one_console_line_prefix():
    """measure_browser_frames finds the report by this prefix on a console line."""
    assert frame_phase_probe.REPORT_MARKER.endswith(' ')
    assert '\n' not in frame_phase_probe.REPORT_MARKER


@pytest.mark.parametrize(
    'exit_code',
    [code for code in ExitCode if code is not ExitCode.SUCCESS],
    ids=lambda code: code.name,
)
def test_a_desktop_run_that_ends_unsuccessfully_exits_with_the_engines_exit_code(
    mocker, monkeypatch, exit_code
):
    """A crash, a refusal or a signal before the report is that exit code, never discarded.

    The game runs in this process and the engine ends it with SystemExit; the probe's own
    wrappers and the game are stand-ins, as a desktop run can't happen in a test.
    """
    mocker.patch.object(frame_phase_probe.FrameProbe, 'install')
    engine = mocker.patch('glitchygames.engine.GameEngine')
    # After the patch above, which imports its target with import_module
    mocker.patch.object(frame_phase_probe.importlib, 'import_module')
    engine.return_value.start.side_effect = SystemExit(exit_code)
    monkeypatch.setattr(frame_phase_probe.sys, 'argv', list(frame_phase_probe.sys.argv))

    with pytest.raises(SystemExit) as raised:
        frame_phase_probe.main(['zombies-aint-my-neighbors'])

    assert raised.value.code is exit_code


def test_a_desktop_run_that_ends_successfully_before_the_report_returns_one(mocker, monkeypatch):
    """The engine's SUCCESS is not a report: the probe still says it never reported."""
    mocker.patch.object(frame_phase_probe.FrameProbe, 'install')
    engine = mocker.patch('glitchygames.engine.GameEngine')
    # After the patch above, which imports its target with import_module
    mocker.patch.object(frame_phase_probe.importlib, 'import_module')
    engine.return_value.start.side_effect = SystemExit(ExitCode.SUCCESS)
    monkeypatch.setattr(frame_phase_probe.sys, 'argv', list(frame_phase_probe.sys.argv))

    assert frame_phase_probe.main(['zombies-aint-my-neighbors']) == 1


class TestBlitTiming:
    """``time_blits``: each blit of the sprite group's draw, by the size blitted and the alpha."""

    def test_a_key_names_the_size_blitted_and_whether_the_image_has_alpha(self):
        alpha = pygame.Surface((8, 4), pygame.SRCALPHA)
        opaque = pygame.Surface((8, 4))

        assert blit_key(image=alpha, area=None) == '8x4 per-pixel-alpha'
        assert blit_key(image=opaque, area=None) == '8x4 opaque'
        assert blit_key(image=opaque, area=(1, 1, 3, 2)) == '3x2 opaque'
        assert blit_key(image=opaque, area=pygame.Rect(0, 0, 5, 6)) == '5x6 opaque'

    def test_rows_total_by_key_the_most_costly_first(self):
        rows = [
            {'blits': {'a': [2, 0.002], 'b': [1, 0.010]}},
            {'blits': {'a': [3, 0.003]}},
            {},
        ]

        totals = summarize_blits(rows=rows)

        assert list(totals) == ['b', 'a']
        assert totals['a'] == {'blits': 5, 'seconds': 0.005, 'seconds_per_blit': 0.001}
        assert totals['b']['blits'] == 1

    def test_the_summary_has_blits_only_when_a_row_timed_them(self):
        plain = [frame_row(start=index * FRAME_SECONDS) for index in range(3)]
        timed = [{**row, 'blits': {'8x4 opaque': [1, 0.001]}} for row in plain]

        assert 'blits' not in summarize(rows=plain)
        assert summarize(rows=timed)['blits'] == {
            '8x4 opaque': {'blits': 3, 'seconds': pytest.approx(0.003), 'seconds_per_blit': 0.001}
        }

    def test_a_group_draws_the_same_pixels_while_each_blit_is_timed(self, mocker):
        """Wrapping changes nothing drawn: the target holds the sprites' pixels either way."""
        # The probe wraps this private pygame method by name (BLIT_METHOD), so the test reads it
        # the same way: ty does not know the private name (the owner allowed it, 2026-12-29)
        method = frame_phase_probe.BLIT_METHOD
        original = getattr(pygame.sprite.LayeredDirty, method)
        mocker.patch.object(pygame.sprite.LayeredDirty, method, staticmethod(original))
        probe = frame_phase_probe.FrameProbe(
            measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=lambda _line: None
        )
        probe._frame = {'blits': {}}

        def drawn(*, timed: bool) -> bytes:
            if timed:
                probe._wrap_blits()
            target = pygame.Surface((16, 16))
            target.fill((0, 0, 0))
            group: pygame.sprite.LayeredDirty[pygame.sprite.DirtySprite] = (
                pygame.sprite.LayeredDirty()
            )
            sprite = pygame.sprite.DirtySprite(group)
            image = pygame.Surface((4, 4), pygame.SRCALPHA)
            image.fill((200, 100, 50, 255))
            sprite.image = image
            sprite.rect = pygame.Rect(2, 2, 4, 4)
            group.draw(target)
            sprite.rect = pygame.Rect(6, 6, 4, 4)
            sprite.dirty = 1
            group.draw(target)
            return pygame.image.tobytes(target, 'RGB')

        plain_pixels = drawn(timed=False)
        timed_pixels = drawn(timed=True)

        assert timed_pixels == plain_pixels
        assert probe._frame['blits']
        assert all(key.endswith('per-pixel-alpha') for key in probe._frame['blits'])

    def test_a_blit_between_frames_is_not_recorded(self):
        probe = frame_phase_probe.FrameProbe(
            measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=lambda _line: None
        )

        probe._record_blit(image=pygame.Surface((2, 2)), area=None, seconds=0.001)

        assert probe._frame is None

    def test_installing_with_time_blits_wraps_them_and_without_does_not(self, mocker):
        from glitchygames.scenes import scene as scene_module

        for owner, name in (
            (scene_module.SceneManager, frame_phase_probe.FRAME_METHOD),
            *(
                (scene_module.SceneManager, method)
                for method in frame_phase_probe.MANAGER_PHASES.values()
            ),
            (pygame.sprite.LayeredDirty, 'clear'),
            (pygame.sprite.LayeredDirty, frame_phase_probe.DRAW_METHOD),
            (pygame.sprite.LayeredDirty, frame_phase_probe.BLIT_METHOD),
            (scene_module, 'make_opaque'),
            (pygame.display, 'update'),
            (pygame.display, 'flip'),
        ):
            mocker.patch.object(owner, name, getattr(owner, name))
        mocker.patch.object(frame_phase_probe.FrameProbe, '_wrap_pacer')
        mocker.patch.object(frame_phase_probe.FrameProbe, '_wrap_loader_screens')
        mocker.patch.object(frame_phase_probe.gc, 'callbacks', [])
        wrap_blits = mocker.patch.object(frame_phase_probe.FrameProbe, '_wrap_blits')
        make = frame_phase_probe.FrameProbe

        make(measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=print).install()
        wrap_blits.assert_not_called()
        timing = make(measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=print)
        timing.install(time_blits=True)

        wrap_blits.assert_called_once()
        assert timing.time_blits is True

    def test_the_browsers_setting_turns_blit_timing_on(self, mocker):
        install = mocker.patch.object(frame_phase_probe.FrameProbe, 'install')

        frame_phase_probe.install_in_browser(
            settings={'measure_seconds': 1, 'warmup_seconds': 0, 'time_blits': True},
            emit=print,
        )
        frame_phase_probe.install_in_browser(
            settings={'measure_seconds': 1, 'warmup_seconds': 0}, emit=print
        )

        assert [call.kwargs for call in install.call_args_list] == [
            {'time_blits': True},
            {'time_blits': False},
        ]

    def test_a_frame_that_times_blits_starts_with_none(self, mocker):
        probe = frame_phase_probe.FrameProbe(
            measure_seconds=0.0, warmup_seconds=0.0, scene_name=None, emit=lambda _line: None
        )
        probe.time_blits = True

        probe._begin_frame(manager=mocker.Mock(active_scene=None))

        assert probe._frame is not None
        assert probe._frame['blits'] == {}
