"""The browser probe's reader (scripts/browser_probe_report.py): gaps, stalls, load, comparison.

The page's data is a probe's own recording, so most checks build a report from the contract
(``ProbeReport``: audio rows are [start ms, duration ms, lead ms, output latency ms, peak]) and
state what the summaries must say of it. Two real runs of Brave Adventurer in headed Chrome, as
the audio builder's triage saved them, trimmed to the seconds after the click and the start of
the ``overlay_off`` phase, are in tests/fixtures/browser_probe/ (their keys renamed to the
report's, ``contract_version`` added): one as the live site served it, one with the opaque sky
layer, whose main thread is the less busy.
"""

from __future__ import annotations

import json
import operator
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError
from scripts import browser_probe_report as probe_report
from scripts.browser_probe_report import (
    AUDIBLE_PEAK,
    CONTRACT_VERSION,
    ProbeReport,
    audio_gaps,
    load_report,
    summarize_audio,
)

from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

FIXTURES = PROJECT_ROOT / 'tests' / 'fixtures' / 'browser_probe'
BEFORE_FIXTURE = FIXTURES / 'brave_adventurer_before.json'
AFTER_FIXTURE = FIXTURES / 'brave_adventurer_after.json'
SOUNDING = AUDIBLE_PEAK * 10
SILENT = 0.0
THRESHOLD = 24.0


def callback(start: float, *, peak: float = SILENT, duration: float = 0.2, lead: float = 10.0):
    """Return an audio callback row: start, duration, lead, output latency and peak.

    Returns:
        The row.

    """
    return [start, duration, lead, 24.0, peak]


def report_data(**changes: Any) -> dict[str, Any]:
    """Return a report as the probe writes one: a click, one 12 s ``play`` phase, no data.

    Returns:
        The report's JSON-ready dict, with ``changes`` laid over it.

    """
    data: dict[str, Any] = {
        'contract_version': CONTRACT_VERSION,
        'run': {
            'game': 'paddleslap',
            'url': 'http://127.0.0.1:8000/paddleslap/',
            'headed': True,
        },
        'contexts': [{'sampleRate': 48000, 'state': 'running'}],
        'nodes': [{'size': 512, 'sampleRate': 48000}],
        'audio': [],
        'frames': [],
        'presents': [],
        'longtasks': [],
        'loaf': [],
        'marks': [
            {'name': 'clicked', 't': 1000.0},
            {'name': 'play_start', 't': 5000.0},
            {'name': 'play_end', 't': 6000.0},
        ],
        'user_agent': 'Chrome',
        'device_pixel_ratio': 2.0,
        'hardware_concurrency': 16,
    }
    data.update(changes)
    return data


def make_report(**changes: Any) -> ProbeReport:
    """Return ``report_data`` as a validated report.

    Returns:
        The report.

    """
    return ProbeReport.model_validate(report_data(**changes))


def metrics_at(*, timestamp: float, task: float, script: float = 0.0, layout: float = 0.0):
    """Return ``Performance.getMetrics`` values at a moment (seconds).

    Returns:
        The metrics.

    """
    return {
        'Timestamp': timestamp,
        'TaskDuration': task,
        'ScriptDuration': script,
        'LayoutDuration': layout,
        'RecalcStyleDuration': 0.0,
    }


class TestReportFile:
    """A report is a stored file: one version, no unknown fields."""

    def test_a_saved_report_reads_back_as_written(self, tmp_path: Path):
        path = tmp_path / 'report.json'
        path.write_text(json.dumps(report_data()), encoding='utf-8')

        loaded = load_report(path=path)

        assert loaded.run.game == 'paddleslap'
        assert loaded.model_dump(mode='json') == make_report().model_dump(mode='json')

    @pytest.mark.parametrize('version', [None, 0, 2, '1', 1.5])
    def test_another_version_is_refused_with_the_version_named(self, tmp_path: Path, version):
        data = report_data()
        if version is None:
            del data['contract_version']
        else:
            data['contract_version'] = version
        path = tmp_path / 'report.json'
        path.write_text(json.dumps(data), encoding='utf-8')

        with pytest.raises(ValueError, match=r'report version .*knows version 1'):
            load_report(path=path)

    def test_a_file_that_is_not_a_report_object_is_refused(self, tmp_path: Path):
        path = tmp_path / 'report.json'
        path.write_text('[1, 2]', encoding='utf-8')

        with pytest.raises(ValueError, match='knows version 1'):
            load_report(path=path)

    def test_an_unknown_field_is_refused(self, tmp_path: Path):
        path = tmp_path / 'report.json'
        path.write_text(json.dumps(report_data(surprise=1)), encoding='utf-8')

        with pytest.raises(ValidationError, match='surprise'):
            load_report(path=path)

    @pytest.mark.parametrize('fixture', [BEFORE_FIXTURE, AFTER_FIXTURE])
    def test_the_recorded_runs_are_valid_reports(self, fixture: Path):
        loaded = load_report(path=fixture)

        assert loaded.run.game == 'brave-adventurer'
        assert loaded.audio
        assert loaded.nodes[0]['size'] == 512


class TestPhases:
    """A phase is a pair of marks ``NAME_start`` and ``NAME_end``."""

    def test_phases_are_the_complete_pairs_in_the_order_they_started(self):
        report = make_report(
            marks=[
                {'name': 'clicked', 't': 1.0},
                {'name': 'panel0_start', 't': 5.0},
                {'name': 'play_start', 't': 2.0},
                {'name': 'play_end', 't': 4.0},
                {'name': 'lonely_start', 't': 7.0},
                {'name': 'ghost_end', 't': 8.0},
            ]
        )

        assert probe_report.phase_names(report=report) == ['play']

    def test_the_window_is_the_two_marks_times(self):
        assert probe_report.phase_window(report=make_report(), phase='play') == (5000.0, 6000.0)

    def test_a_phase_the_report_lacks_is_a_key_error_naming_the_ones_it_has(self):
        with pytest.raises(KeyError, match=r"no phase 'panel0'.*\['play'\]"):
            probe_report.phase_window(report=make_report(), phase='panel0')

    def test_a_mark_the_report_lacks_has_no_time(self):
        assert probe_report.mark_time(report=make_report(), name='nothing') is None

    def test_intervals_are_one_fewer_than_times_and_sum_to_the_span(self):
        times = [1.0, 2.5, 2.75, 10.0]

        spaced = probe_report.intervals(times=times)

        assert len(spaced) == len(times) - 1
        assert sum(spaced) == pytest.approx(times[-1] - times[0])
        assert probe_report.intervals(times=[3.0]) == []


class TestAudioGaps:
    """A gap is the time between two callbacks; it is audible when either side sounds."""

    def test_gaps_sum_to_the_span_of_the_callbacks(self):
        rows = [callback(start) for start in (0.0, 10.7, 21.3, 80.0, 90.7)]

        gaps = audio_gaps(rows=rows)

        assert len(gaps) == len(rows) - 1
        assert sum(gap.milliseconds for gap in gaps) == pytest.approx(90.7)
        assert [gap.start for gap in gaps] == [0.0, 10.7, 21.3, 80.0]

    @pytest.mark.parametrize(
        ('before_peak', 'after_peak', 'audible'),
        [(SILENT, SILENT, False), (SOUNDING, SILENT, True), (SILENT, SOUNDING, True)],
    )
    def test_a_gap_is_audible_when_either_side_sounds(self, before_peak, after_peak, audible):
        rows = [callback(0.0, peak=before_peak), callback(50.0, peak=after_peak)]

        assert [gap.audible for gap in audio_gaps(rows=rows)] == [audible]

    def test_a_peak_at_the_audible_level_is_silence(self):
        rows = [callback(0.0, peak=AUDIBLE_PEAK), callback(50.0, peak=AUDIBLE_PEAK)]

        assert [gap.audible for gap in audio_gaps(rows=rows)] == [False]

    def test_fewer_than_two_callbacks_have_no_gap(self):
        assert audio_gaps(rows=[]) == []
        assert audio_gaps(rows=[callback(0.0)]) == []

    def test_the_rows_between_two_times_are_those_that_started_in_them(self):
        report = make_report(audio=[callback(start) for start in (5.0, 10.0, 20.0, 30.0)])

        rows = probe_report.audio_rows_between(report=report, start=10.0, end=20.0)

        assert [row[0] for row in rows] == [10.0, 20.0]

    def test_the_buffer_is_its_samples_over_the_rate(self):
        assert probe_report.buffer_milliseconds(report=make_report()) == pytest.approx(
            10.6667, abs=1e-3
        )
        assert probe_report.buffer_milliseconds(report=make_report(nodes=[])) is None


class TestAudioSummary:
    """Stalls are gaps over the threshold; audible ones cut a sound."""

    def test_stalls_are_gaps_strictly_over_the_threshold(self):
        rows = [callback(0.0), callback(THRESHOLD), callback(THRESHOLD + 25.0)]

        summary = summarize_audio(rows=rows, threshold_milliseconds=THRESHOLD)

        assert summary.stalls == 1
        assert summary.max_gap_milliseconds == pytest.approx(25.0)

    def test_audible_stalls_are_stalls_with_sound_beside_them(self):
        rows = [
            callback(0.0, peak=SOUNDING),
            callback(100.0, peak=SILENT),
            callback(200.0, peak=SILENT),
            callback(210.0, peak=SILENT),
        ]

        summary = summarize_audio(rows=rows, threshold_milliseconds=THRESHOLD)

        assert (summary.stalls, summary.audible_stalls) == (2, 1)
        assert summary.audible_callbacks == 1
        assert summary.callbacks == 4

    def test_audible_stalls_never_exceed_stalls_nor_stalls_the_gaps(self):
        rows = [
            callback(start * 7.3 % 97.0 + start * 11.0, peak=start % 2 * SOUNDING)
            for start in range(40)
        ]
        rows.sort(key=operator.itemgetter(0))

        summary = summarize_audio(rows=rows, threshold_milliseconds=THRESHOLD)

        assert summary.audible_stalls <= summary.stalls <= len(rows) - 1

    def test_underruns_are_callbacks_the_device_had_already_run_dry_for(self):
        rows = [callback(0.0, lead=5.0), callback(10.0, lead=-0.1), callback(20.0, lead=-3.0)]

        assert summarize_audio(rows=rows, threshold_milliseconds=THRESHOLD).underruns == 2

    def test_the_longest_callback_is_reported(self):
        rows = [callback(0.0, duration=0.3), callback(10.0, duration=7.5)]

        assert (
            summarize_audio(rows=rows, threshold_milliseconds=THRESHOLD).max_callback_milliseconds
            == 7.5
        )

    def test_no_callbacks_summarize_to_zeros(self):
        summary = summarize_audio(rows=[], threshold_milliseconds=THRESHOLD)

        assert summary.model_dump() == {
            'callbacks': 0,
            'audible_callbacks': 0,
            'max_gap_milliseconds': 0.0,
            'stalls': 0,
            'audible_stalls': 0,
            'max_callback_milliseconds': 0.0,
            'underruns': 0,
        }


class TestIntervals:
    """The spacing of frames and presents."""

    def test_even_sixty_hertz_has_no_late_frame(self):
        times = [index * 16.67 for index in range(100)]

        summary = probe_report.summarize_intervals(times=times)

        assert summary.count == 99
        assert summary.mean_milliseconds == pytest.approx(16.67)
        assert (summary.over_33, summary.over_50) == (0, 0)

    def test_late_frames_are_counted_at_each_limit(self):
        times = [0.0, 10.0, 50.0, 110.0, 120.0]  # intervals 10, 40, 60, 10

        summary = probe_report.summarize_intervals(times=times)

        assert (summary.over_33, summary.over_50) == (2, 1)
        assert summary.max_milliseconds == 60.0

    def test_fewer_than_two_times_summarize_to_zeros(self):
        summary = probe_report.summarize_intervals(times=[5.0])

        assert (summary.count, summary.mean_milliseconds, summary.max_milliseconds) == (0, 0.0, 0.0)

    def test_times_and_entries_between_are_inclusive(self):
        assert probe_report.times_between(times=[1.0, 2.0, 3.0, 4.0], start=2.0, end=3.0) == [
            2.0,
            3.0,
        ]
        assert probe_report.entries_between(
            entries=[[1.0, 9.0], [2.0, 9.0], [5.0, 9.0]], start=2.0, end=5.0
        ) == [[2.0, 9.0], [5.0, 9.0]]


class TestLoad:
    """The main thread's busy share and each process type's CPU, over a phase."""

    def test_the_shares_are_the_metric_deltas_over_the_wall_time(self):
        report = make_report(
            metrics={
                'play_start': metrics_at(timestamp=100.0, task=1.0, script=0.1, layout=0.0),
                'play_end': metrics_at(timestamp=110.0, task=6.0, script=1.1, layout=0.5),
            }
        )

        shares = probe_report.load_percentages(report=report, phase='play')

        assert shares == pytest.approx({'busy': 50.0, 'script': 10.0, 'layout': 5.0})

    def test_a_phase_without_metrics_has_no_shares(self):
        assert probe_report.load_percentages(report=make_report(), phase='play') == {}

    def test_a_phase_whose_clock_did_not_advance_has_no_shares(self):
        same = metrics_at(timestamp=100.0, task=1.0)
        process = [{'type': 'renderer', 'id': 1, 'cpu_seconds': 1.0}]
        report = make_report(
            metrics={'play_start': same, 'play_end': same},
            processes={'play_start': process, 'play_end': process},
        )

        assert probe_report.load_percentages(report=report, phase='play') == {}
        assert probe_report.process_cpu_percentages(report=report, phase='play') == {}

    def test_process_cpu_sums_each_type_over_the_processes_present_at_both_marks(self):
        def processes(*rows: tuple[str, int, float]) -> list[dict[str, Any]]:
            return [{'type': kind, 'id': ident, 'cpu_seconds': cpu} for kind, ident, cpu in rows]

        report = make_report(
            metrics={
                'play_start': metrics_at(timestamp=100.0, task=0.0),
                'play_end': metrics_at(timestamp=110.0, task=0.0),
            },
            processes={
                'play_start': processes(
                    ('renderer', 1, 10.0), ('renderer', 2, 1.0), ('GPU', 3, 0.0)
                ),
                'play_end': processes(
                    ('renderer', 1, 18.0),
                    ('renderer', 2, 2.0),
                    ('GPU', 3, 1.0),
                    ('renderer', 9, 50.0),
                ),
            },
        )

        cpu = probe_report.process_cpu_percentages(report=report, phase='play')

        assert cpu == pytest.approx({'GPU': 10.0, 'renderer': 90.0})

    def test_a_phase_without_process_data_has_none(self):
        report = make_report(
            metrics={
                'play_start': metrics_at(timestamp=1.0, task=0.0),
                'play_end': metrics_at(timestamp=2.0, task=0.0),
            }
        )

        assert probe_report.process_cpu_percentages(report=report, phase='play') == {}

    def test_the_recorded_phase_matches_the_metrics_computed_by_hand(self):
        raw = json.loads(BEFORE_FIXTURE.read_text(encoding='utf-8'))
        start, end = raw['metrics']['overlay_off_start'], raw['metrics']['overlay_off_end']
        expected = (
            100
            * (end['TaskDuration'] - start['TaskDuration'])
            / (end['Timestamp'] - start['Timestamp'])
        )

        summary = probe_report.summarize_phase(
            report=load_report(path=BEFORE_FIXTURE),
            phase='overlay_off',
            threshold_milliseconds=THRESHOLD,
        )

        assert summary.load['busy'] == pytest.approx(expected)
        assert 0 < summary.load['busy'] < 100
        assert summary.process_cpu['renderer'] > summary.load['busy']


class TestPhaseSummary:
    """One phase of a report, whole."""

    def test_a_phase_gathers_what_fell_inside_its_window(self):
        report = make_report(
            audio=[
                callback(start, peak=SOUNDING) for start in (4990.0, 5000.0, 5100.0, 6000.0, 6100.0)
            ],
            frames=[4000.0, 5000.0, 5016.0, 6000.0, 7000.0],
            presents=[5000.0, 5050.0],
            longtasks=[[100.0, 500.0], [5500.0, 80.0]],
            loaf=[[5200.0, 120.0, 0, []]],
        )

        summary = probe_report.summarize_phase(
            report=report, phase='play', threshold_milliseconds=THRESHOLD
        )

        assert summary.seconds == 1.0
        assert summary.audio is not None
        assert summary.audio.callbacks == 3
        assert summary.audio.stalls == 2
        assert summary.frames.count == 2
        assert summary.presents.count == 1
        assert (summary.long_tasks, summary.longest_long_task_milliseconds) == (1, 80.0)
        assert summary.long_animation_frames == 1

    def test_a_page_with_no_audio_has_no_audio_summary(self):
        summary = probe_report.summarize_phase(
            report=make_report(), phase='play', threshold_milliseconds=THRESHOLD
        )

        assert summary.audio is None


class TestStartup:
    """The stalls and long tasks in the seconds after the click."""

    def test_stalls_are_offset_from_the_click_and_marked_audible(self):
        report = make_report(
            audio=[
                callback(1000.0),
                callback(1010.0, peak=SOUNDING),
                callback(1100.0, peak=SILENT),
                callback(1110.0),
                callback(1500.0),
            ],
            longtasks=[[1005.0, 90.0], [900.0, 50.0], [9000.0, 70.0]],
        )

        summary = probe_report.startup_summary(report=report, threshold_milliseconds=THRESHOLD)

        assert summary is not None
        assert [(s.offset_milliseconds, s.gap_milliseconds, s.audible) for s in summary.stalls] == [
            (10.0, 90.0, True),
            (110.0, 390.0, False),
        ]
        assert summary.max_gap_milliseconds == 390.0
        assert summary.long_tasks == [(-100.0, 50.0), (5.0, 90.0)]

    def test_callbacks_after_the_window_do_not_count(self):
        report = make_report(audio=[callback(1000.0), callback(1010.0), callback(9000.0)])

        summary = probe_report.startup_summary(
            report=report, threshold_milliseconds=THRESHOLD, window_milliseconds=2000.0
        )

        assert summary is not None
        assert summary.stalls == []
        assert summary.callbacks == 2

    def test_a_run_that_was_never_clicked_has_no_startup(self):
        report = make_report(marks=[{'name': 'play_start', 't': 1.0}])

        assert probe_report.startup_summary(report=report) is None

    def test_the_recorded_runs_stalls_are_all_over_the_threshold(self):
        for fixture in (BEFORE_FIXTURE, AFTER_FIXTURE):
            summary = probe_report.startup_summary(report=load_report(path=fixture))

            assert summary is not None
            assert summary.stalls
            assert all(
                stall.gap_milliseconds > summary.threshold_milliseconds for stall in summary.stalls
            )
            assert summary.max_gap_milliseconds >= max(
                stall.gap_milliseconds for stall in summary.stalls
            )


class TestText:
    """What the summaries print."""

    def test_the_recorded_run_is_summarized_by_run_start_up_and_phase(self):
        lines = probe_report.summary_lines(
            report=load_report(path=BEFORE_FIXTURE), threshold_milliseconds=THRESHOLD
        )
        text = '\n'.join(lines)

        assert 'Run: brave-adventurer at http://127.0.0.1:8103/ (headed)' in text
        assert 'n/a before, 177.7 178.9 157.3 after' in text
        assert 'Audio: 48000 Hz, buffer 512 samples (10.67 ms), context running' in text
        assert 'Start-up (first 6 s after the click)' in text
        assert 'Phase overlay_off (10.1 s)' in text
        assert 'main thread busy' in text
        assert 'CPU by process:' in text
        assert 'long tasks: 0' in text

    def test_the_window_the_page_and_the_machines_speed_are_in_the_summary(self):
        # The same game read 44% busy in one hour and 77% in another on one unchanged site: what
        # tells such runs apart is the window, whether the page was shown, and a fixed loop's time
        report = make_report(
            page={
                'viewport_width': 1100,
                'viewport_height': 900,
                'canvas_width': 800.0,
                'canvas_height': 480.0,
                'visibility': 'visible',
                'focused': True,
            },
            calibration_milliseconds=[41.25, 43.5],
        )

        text = '\n'.join(
            probe_report.summary_lines(report=report, threshold_milliseconds=THRESHOLD)
        )

        assert 'Window: 1100x900, canvas 800x480 (CSS pixels), visible, focused' in text
        assert 'Machine speed (a fixed loop, ms): 41.2 before the click, 43.5 after the run' in text

    def test_an_unfocused_hidden_page_is_said_so(self):
        report = make_report(
            page={
                'viewport_width': 10,
                'viewport_height': 20,
                'canvas_width': None,
                'canvas_height': None,
                'visibility': 'hidden',
                'focused': False,
            }
        )

        text = '\n'.join(
            probe_report.summary_lines(report=report, threshold_milliseconds=THRESHOLD)
        )

        assert 'Window: 10x20, no canvas, hidden, not focused' in text

    def test_a_report_without_them_prints_neither_line(self):
        text = '\n'.join(
            probe_report.summary_lines(report=make_report(), threshold_milliseconds=THRESHOLD)
        )

        assert 'Window:' not in text
        assert 'Machine speed' not in text

    def test_audible_stalls_are_called_out_at_start_up(self):
        report = make_report(audio=[callback(1000.0, peak=SOUNDING), callback(1200.0)])

        text = '\n'.join(
            probe_report.summary_lines(report=report, threshold_milliseconds=THRESHOLD)
        )

        assert 'AUDIBLE: a sound was cut' in text
        assert 'long tasks (ms after' not in text

    def test_a_run_never_clicked_summarizes_its_phases_without_a_start_up(self):
        report = make_report(
            marks=[{'name': 'play_start', 't': 1.0}, {'name': 'play_end', 't': 2.0}]
        )

        text = '\n'.join(
            probe_report.summary_lines(report=report, threshold_milliseconds=THRESHOLD)
        )

        assert 'Start-up' not in text
        assert 'Phase play' in text

    def test_long_tasks_at_start_up_are_listed(self):
        report = make_report(longtasks=[[1500.0, 400.0]])

        text = '\n'.join(
            probe_report.summary_lines(report=report, threshold_milliseconds=THRESHOLD)
        )

        assert '500+400' in text

    def test_a_page_without_audio_or_metrics_says_so(self):
        report = make_report(
            nodes=[],
            page_problems=['The page threw: x'],
            run={
                'game': 'g',
                'url': 'u/',
                'headed': False,
                'query': '?a=1',
                'game_arguments': ['--x'],
            },
        )

        text = '\n'.join(
            probe_report.summary_lines(report=report, threshold_milliseconds=THRESHOLD)
        )

        assert 'no script processor was made' in text
        assert 'Page problem: The page threw: x' in text
        assert 'u/?a=1 (headless) with --x' in text
        assert 'main thread busy' not in text
        assert 'audio:' not in text

    def test_load_averages_are_three_numbers_or_not_recorded(self):
        assert probe_report.format_load_average(load_average=None) == 'n/a'
        assert probe_report.format_load_average(load_average=(1.0, 2.25, 3.0)) == '1.0 2.2 3.0'

    def test_blit_totals_list_the_costliest_first(self):
        frame_probe = {
            'summary': {
                'blits': {
                    '800x240 per-pixel-alpha': {
                        'blits': 60,
                        'seconds': 0.3,
                        'seconds_per_blit': 0.005,
                    },
                }
            }
        }

        lines = probe_report.blit_lines(frame_probe=frame_probe)

        assert lines[0].startswith('Blits by size and alpha')
        assert '800x240 per-pixel-alpha' in lines[1]
        assert '5.000 ms each' in lines[1]

    @pytest.mark.parametrize('frame_probe', [None, {}, {'summary': {}}, {'summary': {'blits': {}}}])
    def test_no_blit_timing_prints_no_blit_lines(self, frame_probe):
        assert probe_report.blit_lines(frame_probe=frame_probe) == []

    def test_a_summary_ends_with_the_frame_probes_blits(self):
        report = make_report(
            frame_probe={
                'summary': {
                    'blits': {
                        '1x1 opaque': {'blits': 1, 'seconds': 0.001, 'seconds_per_blit': 0.001}
                    }
                }
            }
        )

        lines = probe_report.summary_lines(report=report, threshold_milliseconds=THRESHOLD)

        assert any('1x1 opaque' in line for line in lines)

    @pytest.mark.parametrize(
        ('value', 'signed', 'text'),
        [
            (None, False, 'n/a'),
            (3, False, '3'),
            (3, True, '+3'),
            (-2, True, '-2'),
            (2.25, False, '2.2'),
            (-0.04, True, '-0.0'),
            (12.34, True, '+12.3'),
        ],
    )
    def test_a_measure_is_a_count_or_a_time(self, value, signed, text):
        assert probe_report.format_measure(value=value, signed=signed) == text


class TestComparison:
    """Two runs, side by side."""

    def test_the_second_runs_lower_main_thread_load_shows_as_a_negative_change(self):
        lines = probe_report.comparison_lines(
            before=load_report(path=BEFORE_FIXTURE),
            after=load_report(path=AFTER_FIXTURE),
            threshold_milliseconds=THRESHOLD,
        )

        busy = next(line for line in lines if 'main thread busy' in line)
        before_busy, after_busy, change = (
            float(part.replace('+', '')) for part in busy.split()[-3:]
        )
        assert after_busy < before_busy
        assert change == pytest.approx(after_busy - before_busy, abs=0.15)
        assert 'load n/a' in lines[0]
        assert '?opaque=1' in lines[1]

    def test_comparing_a_run_with_itself_changes_nothing(self):
        report = load_report(path=BEFORE_FIXTURE)

        rows = probe_report.comparison_rows(
            before=report, after=report, threshold_milliseconds=THRESHOLD
        )

        assert rows
        assert all(old == new for _label, old, new in rows)

    def test_only_the_phases_both_runs_have_are_compared(self):
        marks = [
            {'name': 'clicked', 't': 1000.0},
            {'name': 'panel0_start', 't': 5000.0},
            {'name': 'panel0_end', 't': 6000.0},
        ]
        rows = probe_report.comparison_rows(
            before=make_report(), after=make_report(marks=marks), threshold_milliseconds=THRESHOLD
        )

        assert not any(label.startswith(('play', 'panel0')) for label, _old, _new in rows)
        assert any(label.startswith('start-up') for label, _old, _new in rows)

    def test_a_measure_one_run_lacks_prints_not_available(self):
        before = make_report(
            audio=[callback(5000.0), callback(5010.0)],
            metrics={
                'play_start': metrics_at(timestamp=1.0, task=0.0),
                'play_end': metrics_at(timestamp=2.0, task=0.5),
            },
        )

        lines = probe_report.comparison_lines(
            before=before, after=make_report(), threshold_milliseconds=THRESHOLD
        )

        busy = next(line for line in lines if 'main thread busy' in line)
        assert busy.split()[-2:] == ['50.0', 'n/a'] or 'n/a' in busy
        assert next(line for line in lines if 'audio stalls' in line).rstrip().endswith('n/a')

    def test_runs_never_clicked_compare_their_phases_only(self):
        marks = [{'name': 'play_start', 't': 1.0}, {'name': 'play_end', 't': 2.0}]

        rows = probe_report.comparison_rows(
            before=make_report(marks=marks),
            after=make_report(marks=marks),
            threshold_milliseconds=THRESHOLD,
        )

        assert not any(label.startswith('start-up') for label, _old, _new in rows)
        assert any(label.startswith('play') for label, _old, _new in rows)


def task(*, process: int = 1, thread: int = 1, start: int, duration: int, name: str = 'RunTask'):
    """Return a Chrome trace's complete event (microseconds), as the trace file holds one.

    Returns:
        The event.

    """
    return {
        'ph': 'X',
        'name': name,
        'pid': process,
        'tid': thread,
        'ts': start,
        'dur': duration,
    }


class TestTrace:
    """A Chrome trace's main thread, read from the trace event format's complete events."""

    def test_the_main_thread_is_the_one_with_the_most_long_tasks(self):
        tasks = [
            *(task(thread=2, start=index * 100, duration=1_000) for index in range(10)),
            task(thread=1, start=0, duration=30_000),
            task(thread=1, start=50_000, duration=25_000),
        ]

        assert probe_report.main_thread_of(tasks=tasks) == (1, 1)

    def test_without_a_long_task_it_is_the_busiest_thread(self):
        tasks = [task(thread=2, start=0, duration=100), task(thread=2, start=200, duration=100)]
        tasks.append(task(thread=3, start=0, duration=100))

        assert probe_report.main_thread_of(tasks=tasks) == (1, 2)

    def test_no_tasks_have_no_main_thread(self):
        assert probe_report.main_thread_of(tasks=[]) is None
        assert probe_report.trace_lines(events=[]) == ['The trace holds no tasks']

    def test_the_longest_task_names_what_ran_inside_it(self):
        events = [
            task(start=0, duration=40_000),
            task(start=100_000, duration=5_000),
            task(start=1_000, duration=12_000, name='FunctionCall'),
            task(start=14_000, duration=2_000, name='Layout'),
            task(start=18_000, duration=500, name='Tiny'),
            task(start=30_000, duration=6_000, name='MajorGC'),
            task(thread=9, start=1_000, duration=99_000, name='OtherThread'),
        ]

        text = '\n'.join(probe_report.trace_lines(events=events))

        assert 'Main thread (1, 1): 2 tasks, 45 ms in tasks over 0.1 s' in text
        assert 'Tasks over 8 ms: 1, 12 ms: 1, 16 ms: 1, 20 ms: 1, 30 ms: 1, 50 ms: 0' in text
        assert 'task 40.0 ms at 0.00 s: FunctionCall 12.0, MajorGC 6.0, Layout 2.0' in text
        assert 'Tiny' not in text
        assert 'OtherThread' not in text
        assert 'Garbage collection on the main thread: MajorGC 1, longest 6.0 ms' in text

    def test_a_trace_without_garbage_collection_says_none(self):
        text = '\n'.join(probe_report.trace_lines(events=[task(start=0, duration=25_000)]))

        assert 'Garbage collection on the main thread: none, longest 0.0 ms' in text
        assert 'nothing nested' in text

    def test_frame_tasks_are_the_message_port_tasks_over_three_milliseconds(self):
        port = probe_report.FRAME_TASK_NAME
        events = [
            task(start=0, duration=2_000, name=port),
            task(start=10_000, duration=4_000, name=port),
            task(start=20_000, duration=30_000, name=port),
            task(thread=4, start=0, duration=9_000, name=port),
            task(start=0, duration=9_000, name='Other'),
        ]

        lines = probe_report.frame_task_lines(events=events, audio_buffer_milliseconds=10.7)

        assert len(lines) == 1
        assert 'over 3 ms: 2,' in lines[0]
        assert 'max 30.0 ms' in lines[0]
        assert '1 over the audio buffer (10.7 ms), 1 over 24 ms' in lines[0]

    def test_a_trace_with_no_frame_tasks_says_so(self):
        lines = probe_report.frame_task_lines(events=[], audio_buffer_milliseconds=10.7)

        assert lines == [f'The trace holds no {probe_report.FRAME_TASK_NAME} task over 3 ms']

    @pytest.mark.parametrize('layout', ['wrapped', 'bare list'])
    def test_a_trace_file_is_a_list_or_holds_trace_events(self, tmp_path: Path, layout: str):
        events = [task(start=0, duration=25_000)]
        path = tmp_path / 'trace.json'
        path.write_text(
            json.dumps({'traceEvents': events} if layout == 'wrapped' else events), encoding='utf-8'
        )

        assert probe_report.load_trace_events(path=path) == events


class TestSubcommandText:
    """What each reading sub-command prints for its files."""

    def test_summary_names_each_file_before_its_summary(self, tmp_path: Path):
        lines = probe_report.summary_command_lines(
            paths=[BEFORE_FIXTURE, AFTER_FIXTURE], threshold_milliseconds=THRESHOLD
        )

        assert [line for line in lines if line.startswith('== ')] == [
            f'== {BEFORE_FIXTURE}',
            f'== {AFTER_FIXTURE}',
        ]

    def test_startup_says_when_a_run_was_never_clicked(self, tmp_path: Path):
        path = tmp_path / 'unclicked.json'
        path.write_text(
            json.dumps(report_data(marks=[{'name': 'play_start', 't': 1.0}])), encoding='utf-8'
        )

        lines = probe_report.startup_command_lines(
            paths=[path, BEFORE_FIXTURE], threshold_milliseconds=THRESHOLD
        )

        assert lines[:2] == [f'== {path}', 'The run has no click mark']
        assert any(line.startswith('Start-up') for line in lines)

    def test_compare_prints_the_comparison_of_two_files(self):
        lines = probe_report.compare_command_lines(
            before=BEFORE_FIXTURE, after=AFTER_FIXTURE, threshold_milliseconds=THRESHOLD
        )

        assert lines[0].startswith('Before: brave-adventurer')

    def test_trace_prints_the_main_thread_then_the_frame_tasks(self, tmp_path: Path):
        path = tmp_path / 'trace.json'
        path.write_text(json.dumps([task(start=0, duration=25_000)]), encoding='utf-8')

        lines = probe_report.trace_command_lines(path=path, audio_buffer_milliseconds=10.7)

        assert lines[0].startswith('Main thread')
        assert lines[-1].startswith(f'The trace holds no {probe_report.FRAME_TASK_NAME}')
