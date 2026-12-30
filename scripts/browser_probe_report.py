r"""Read and compare the reports of scripts/browser_probe.py: audio gaps, start-up stalls, load.

The probe (scripts/browser_probe.py) drives a game's page in Chrome and saves one report: the
audio callbacks, the animation frames, the long tasks, the main thread's busy time and each
browser process's CPU time at the named moments of the run. This module is its reader and holds
no browser code, so a saved report can be summarized, compared with another run's, or checked
into a test long after the run:

    uv run python -m scripts.browser_probe summary build/browser-probe/zombies-before.json
    uv run python -m scripts.browser_probe startup build/browser-probe/*.json
    uv run python -m scripts.browser_probe compare before.json after.json

What the numbers mean:

audio gap
    The time from one audio callback's start to the next's. A page that feeds the audio device
    from its main thread (the browser's pygame does) stalls the audio whenever the main thread is
    busy: a gap well over the buffer's length (512 samples: 10.7 ms at 48 kHz) is a stretch where
    the device may have run dry. A gap is *audible* when the callback on either side of it filled
    its buffer with sound (peak over ``AUDIBLE_PEAK``): a stall in silence costs nothing, one
    inside a sound is a crackle or a cut.
start-up stall
    A gap over the threshold in the first seconds after the page was clicked (the ``clicked``
    mark): where the game compiles its sounds, builds its scenes and loads its fonts.
busy
    The share of a phase's wall time the page's main thread spent in tasks
    (``Performance.getMetrics``' ``TaskDuration``), with the scripting and layout shares.
process CPU
    Each Chrome process type's CPU seconds a second (``SystemInfo.getProcessInfo``): the renderer
    is the page's main thread and its helpers, the GPU process its compositing and drawing.

A phase is any pair of marks named ``NAME_start`` and ``NAME_end``. The report is a stored file
this module validates (``ProbeReport``): ``contract_version`` is 1, an unknown field or version
is refused.
"""

from __future__ import annotations

import collections
import itertools
import json
import operator
import statistics
from typing import TYPE_CHECKING, Any, Final

from pydantic import BaseModel, ConfigDict

from scripts.frame_phase_probe import distribution

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

# The report format's version: an integer, compared by equality
CONTRACT_VERSION: Final = 1
# The mark the page was clicked at (scripts/browser_probe.py)
CLICKED_MARK: Final = 'clicked'
# A callback whose buffer peaked over this (of 0..1) was sounding
AUDIBLE_PEAK: Final = 0.001
# An audio gap over this many milliseconds is a stall: over two 512-sample buffers at 48 kHz
STALL_THRESHOLD_MILLISECONDS: Final = 24.0
# The seconds after the click that the start-up stall finder looks at, and the lead before it
STARTUP_WINDOW_MILLISECONDS: Final = 6000.0
STARTUP_LEAD_MILLISECONDS: Final = 100.0
LONG_TASK_LEAD_MILLISECONDS: Final = 200.0
# Animation frame and present intervals counted as late, in milliseconds
LATE_FRAME_MILLISECONDS: Final = (33.0, 50.0)
# The row positions of an audio callback: start, duration, lead, output latency and peak
AUDIO_START, AUDIO_DURATION, AUDIO_LEAD, AUDIO_PEAK = 0, 1, 2, 4
MILLISECONDS_PER_SECOND: Final = 1000.0
MICROSECONDS_PER_MILLISECOND: Final = 1000.0
# The trace reader: a task this long is a long one, and the events it lists are over this long
TRACE_LONG_TASK_MICROSECONDS: Final = 20_000
TRACE_LISTED_EVENT_MICROSECONDS: Final = 4_000
TRACE_TASK_LIMITS_MILLISECONDS: Final = (8, 12, 16, 20, 30, 50)
TRACE_LONGEST_TASKS: Final = 8
TRACE_NESTED_EVENT_MICROSECONDS: Final = 1_000
TRACE_GARBAGE_COLLECTIONS: Final = frozenset({
    'MajorGC',
    'MinorGC',
    'V8.GC_MC_BACKGROUND_MARKING',
    'V8.GCFinalizeMC',
    'V8.GC_SCAVENGER',
})
# The task the page's game loop runs a frame in (the browser's message port), and the shortest
# one the frame task reader counts
FRAME_TASK_NAME: Final = 'MessagePort::Accept'
FRAME_TASK_MICROSECONDS: Final = 3_000


class Mark(BaseModel):
    """A named moment of the run: its page time, and the audio context's playback statistics."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    # ``performance.now()`` in milliseconds
    t: float
    # ``AudioContext.playbackStats`` (underrun counts) where Chrome offers it, else None
    ps: dict[str, float | None] | None = None


class ProcessCpu(BaseModel):
    """One browser process's CPU time so far (``SystemInfo.getProcessInfo``)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    type: str
    id: int
    cpu_seconds: float


class RunInfo(BaseModel):
    """How the run was made: what to know to repeat it or tell it from another."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    game: str
    # The page that was loaded (a built bundle's served address, or a deployed site's)
    url: str
    # The part of the address after the game's page (``?opaque=1``): a build's variant switch
    query: str = ''
    # The game command line a built bundle was given (empty for a deployed site)
    game_arguments: tuple[str, ...] = ()
    headed: bool
    # The load average as the run started and as it ended (None on Windows, which has none:
    # scripts/machine_load.py): a loaded machine slows every number
    load_average_before: tuple[float, float, float] | None = None
    load_average_after: tuple[float, float, float] | None = None


class PageState(BaseModel):
    """The window as the page saw it at the end of the run."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    viewport_width: int
    viewport_height: int
    # The first canvas's size in CSS pixels (None: the page has none)
    canvas_width: float | None
    canvas_height: float | None
    # ``document.visibilityState``: a hidden page is throttled
    visibility: str
    focused: bool


class ProbeReport(BaseModel):
    """One run's report (``contract_version`` 1): the page's data and the browser's."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    contract_version: int
    run: RunInfo
    contexts: list[dict[str, Any]]
    nodes: list[dict[str, Any]]
    # [start ms, duration ms, lead ms, output latency ms, peak] per audio callback
    audio: list[list[float]]
    frames: list[float]
    presents: list[float]
    # [start ms, duration ms] per long task
    longtasks: list[list[float]]
    # [start ms, duration ms, blocking ms, scripts] per long animation frame
    loaf: list[list[Any]]
    marks: list[Mark]
    user_agent: str
    device_pixel_ratio: float
    hardware_concurrency: int
    page: PageState | None = None
    # The time of a fixed JavaScript loop before the click and after the last phase (ms): how
    # fast the machine ran the page; compare busy percentages only between runs where it matches
    calibration_milliseconds: list[float] = []
    # ``Performance.getMetrics`` at each phase mark: the metric's name to its value
    metrics: dict[str, dict[str, float]] = {}
    # ``SystemInfo.getProcessInfo`` at each phase mark
    processes: dict[str, list[ProcessCpu]] = {}
    console_tail: list[str] = []
    # Page errors the run went on past (a thrown exception, a logged error)
    page_problems: list[str] = []
    # The frame-phase probe's report (scripts/frame_phase_probe.py) when the run asked for it
    frame_probe: dict[str, Any] | None = None
    # Where the Chrome trace was saved (``--trace``), or None
    trace_path: str | None = None


def load_report(*, path: Path) -> ProbeReport:
    """Read a saved report.

    Returns:
        The report.

    Raises:
        ValueError: When the file's ``contract_version`` is not ``CONTRACT_VERSION`` (a run of
            another version of the probe), or a field is unknown or malformed.

    """
    data: Any = json.loads(path.read_text(encoding='utf-8'))
    try:
        version = data['contract_version']
    except KeyError, TypeError, IndexError:  # not an object, or no version in it
        version = None
    if version != CONTRACT_VERSION:
        message = (
            f'{path} is report version {version!r}; this reader knows version {CONTRACT_VERSION}'
        )
        raise ValueError(message)
    return ProbeReport.model_validate(data)


# The phases ------------------------------------------------------------------------------------


def phase_names(*, report: ProbeReport) -> list[str]:
    """Return the report's phases in the order they started: each ``NAME`` with a start and end.

    Returns:
        The names.

    """
    names = {mark.name for mark in report.marks}
    return [
        mark.name.removesuffix('_start')
        for mark in report.marks
        if mark.name.endswith('_start') and mark.name.removesuffix('_start') + '_end' in names
    ]


def mark_time(*, report: ProbeReport, name: str) -> float | None:
    """Return the page time of the first mark called ``name`` (None when there is none).

    Returns:
        Milliseconds.

    """
    return next((mark.t for mark in report.marks if mark.name == name), None)


def phase_window(*, report: ProbeReport, phase: str) -> tuple[float, float]:
    """Return a phase's start and end page times in milliseconds.

    Returns:
        The two times.

    Raises:
        KeyError: When the report has no such phase.

    """
    start = mark_time(report=report, name=f'{phase}_start')
    end = mark_time(report=report, name=f'{phase}_end')
    if start is None or end is None:
        message = f'no phase {phase!r} (the report has {phase_names(report=report)})'
        raise KeyError(message)
    return start, end


def intervals(*, times: Sequence[float]) -> list[float]:
    """Return the time from each entry to the next.

    Returns:
        The intervals, one fewer than the times.

    """
    return [later - earlier for earlier, later in itertools.pairwise(times)]


def buffer_milliseconds(*, report: ProbeReport) -> float | None:
    """Return how long the first script processor's buffer lasts, in milliseconds.

    Returns:
        The length, or None when the page made no script processor (no audio).

    """
    if not report.nodes:
        return None
    node = report.nodes[0]
    return node['size'] / node['sampleRate'] * MILLISECONDS_PER_SECOND


# Audio -----------------------------------------------------------------------------------------


class AudioGap(BaseModel):
    """The gap between two consecutive audio callbacks."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # When the earlier callback started, in page milliseconds
    start: float
    milliseconds: float
    # Whether the callback on either side was sounding
    audible: bool


def audio_gaps(*, rows: Sequence[Sequence[float]]) -> list[AudioGap]:
    """Return the gap after each audio callback but the last.

    Returns:
        The gaps, in order.

    """
    return [
        AudioGap(
            start=earlier[AUDIO_START],
            milliseconds=later[AUDIO_START] - earlier[AUDIO_START],
            audible=earlier[AUDIO_PEAK] > AUDIBLE_PEAK or later[AUDIO_PEAK] > AUDIBLE_PEAK,
        )
        for earlier, later in itertools.pairwise(rows)
    ]


def audio_rows_between(*, report: ProbeReport, start: float, end: float) -> list[list[float]]:
    """Return the audio callbacks that started from ``start`` to ``end`` milliseconds.

    Returns:
        The rows.

    """
    return [row for row in report.audio if start <= row[AUDIO_START] <= end]


class AudioSummary(BaseModel):
    """One phase's audio callbacks."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    callbacks: int
    audible_callbacks: int
    max_gap_milliseconds: float
    # Gaps over the threshold, and those of them with sound on either side
    stalls: int
    audible_stalls: int
    max_callback_milliseconds: float
    # Callbacks the device had already run dry for: a negative lead
    underruns: int


def summarize_audio(
    *, rows: Sequence[Sequence[float]], threshold_milliseconds: float
) -> AudioSummary:
    """Summarize audio callbacks: their gaps, how many stall, how many of those are audible.

    Returns:
        The summary (zeros for no rows).

    """
    gaps = audio_gaps(rows=rows)
    stalls = [gap for gap in gaps if gap.milliseconds > threshold_milliseconds]
    return AudioSummary(
        callbacks=len(rows),
        audible_callbacks=sum(row[AUDIO_PEAK] > AUDIBLE_PEAK for row in rows),
        max_gap_milliseconds=max((gap.milliseconds for gap in gaps), default=0.0),
        stalls=len(stalls),
        audible_stalls=sum(gap.audible for gap in stalls),
        max_callback_milliseconds=max((row[AUDIO_DURATION] for row in rows), default=0.0),
        underruns=sum(row[AUDIO_LEAD] < 0 for row in rows),
    )


# Frames and long tasks -------------------------------------------------------------------------


class IntervalSummary(BaseModel):
    """The spacing of a list of times (animation frames, or the game's presents)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    count: int
    mean_milliseconds: float
    p99_milliseconds: float
    max_milliseconds: float
    # How many intervals were over ``LATE_FRAME_MILLISECONDS``'s two limits
    over_33: int
    over_50: int


def summarize_intervals(*, times: Sequence[float]) -> IntervalSummary:
    """Summarize the intervals between ``times`` (milliseconds).

    Returns:
        The summary (zeros for fewer than two times).

    """
    spaced = intervals(times=times)
    spread = distribution(values=spaced)
    first_limit, second_limit = LATE_FRAME_MILLISECONDS
    return IntervalSummary(
        count=len(spaced),
        mean_milliseconds=statistics.fmean(spaced) if spaced else 0.0,
        p99_milliseconds=spread['p99'],
        max_milliseconds=spread['max'],
        over_33=sum(value > first_limit for value in spaced),
        over_50=sum(value > second_limit for value in spaced),
    )


def times_between(*, times: Iterable[float], start: float, end: float) -> list[float]:
    """Return the times from ``start`` to ``end``.

    Returns:
        The times, in their order.

    """
    return [time for time in times if start <= time <= end]


def entries_between(
    *, entries: Iterable[Sequence[Any]], start: float, end: float
) -> list[Sequence[Any]]:
    """Return the long task or long-animation-frame entries that started from ``start`` to ``end``.

    Returns:
        The entries.

    """
    return [entry for entry in entries if start <= entry[0] <= end]


# Load ------------------------------------------------------------------------------------------


def metric_share(
    *, before: dict[str, float], after: dict[str, float], names: Sequence[str]
) -> float:
    """Return the named metrics' growth between two readings, as a percent of the wall time.

    Returns:
        The percent of the time between the readings' ``Timestamp`` seconds.

    """
    wall = after['Timestamp'] - before['Timestamp']
    return 100 * sum(after[name] - before[name] for name in names) / wall


def load_percentages(*, report: ProbeReport, phase: str) -> dict[str, float]:
    """Return what the main thread did over a phase, each as a percent of the phase's wall time.

    Returns:
        ``busy`` (tasks), ``script`` and ``layout`` (layout and style recalculation); empty
        when the run took no metrics at the phase's marks.

    """
    start = report.metrics.get(f'{phase}_start')
    end = report.metrics.get(f'{phase}_end')
    if start is None or end is None:
        return {}
    wall = end['Timestamp'] - start['Timestamp']
    if wall <= 0:
        return {}

    return {
        'busy': metric_share(before=start, after=end, names=['TaskDuration']),
        'script': metric_share(before=start, after=end, names=['ScriptDuration']),
        'layout': metric_share(
            before=start, after=end, names=['LayoutDuration', 'RecalcStyleDuration']
        ),
    }


def process_cpu_percentages(*, report: ProbeReport, phase: str) -> dict[str, float]:
    """Return each browser process type's CPU over a phase, as a percent of one core.

    Only processes present at both of the phase's marks count.

    Returns:
        The percent by process type (``renderer``, ``GPU``, ``browser``, ...); empty when the
        run took none.

    """
    start = report.processes.get(f'{phase}_start')
    end = report.processes.get(f'{phase}_end')
    metrics_start = report.metrics.get(f'{phase}_start')
    metrics_end = report.metrics.get(f'{phase}_end')
    if not start or not end or metrics_start is None or metrics_end is None:
        return {}
    wall = metrics_end['Timestamp'] - metrics_start['Timestamp']
    if wall <= 0:
        return {}
    earlier = {process.id: process for process in start}
    spent: dict[str, float] = collections.defaultdict(float)
    for process in end:
        before = earlier.get(process.id)
        if before is not None:
            spent[process.type] += process.cpu_seconds - before.cpu_seconds
    return {kind: 100 * seconds / wall for kind, seconds in sorted(spent.items())}


class PhaseSummary(BaseModel):
    """Everything the report says about one phase."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    seconds: float
    audio: AudioSummary | None
    frames: IntervalSummary
    presents: IntervalSummary
    long_tasks: int
    longest_long_task_milliseconds: float
    long_animation_frames: int
    load: dict[str, float]
    process_cpu: dict[str, float]


def summarize_phase(
    *, report: ProbeReport, phase: str, threshold_milliseconds: float
) -> PhaseSummary:
    """Summarize one phase of a report.

    Returns:
        The summary.

    """
    start, end = phase_window(report=report, phase=phase)
    rows = audio_rows_between(report=report, start=start, end=end)
    long_tasks = entries_between(entries=report.longtasks, start=start, end=end)
    return PhaseSummary(
        name=phase,
        seconds=(end - start) / MILLISECONDS_PER_SECOND,
        audio=(
            summarize_audio(rows=rows, threshold_milliseconds=threshold_milliseconds)
            if report.audio
            else None
        ),
        frames=summarize_intervals(times=times_between(times=report.frames, start=start, end=end)),
        presents=summarize_intervals(
            times=times_between(times=report.presents, start=start, end=end)
        ),
        long_tasks=len(long_tasks),
        longest_long_task_milliseconds=max((entry[1] for entry in long_tasks), default=0.0),
        long_animation_frames=len(entries_between(entries=report.loaf, start=start, end=end)),
        load=load_percentages(report=report, phase=phase),
        process_cpu=process_cpu_percentages(report=report, phase=phase),
    )


# Start-up --------------------------------------------------------------------------------------


class StartupStall(BaseModel):
    """An audio gap over the threshold in the seconds after the click."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Milliseconds after the click that the gap began
    offset_milliseconds: float
    gap_milliseconds: float
    audible: bool


class StartupSummary(BaseModel):
    """What stalled the audio just after the click."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    window_milliseconds: float
    threshold_milliseconds: float
    callbacks: int
    max_gap_milliseconds: float
    stalls: list[StartupStall]
    # The long tasks of the same stretch: (offset after the click, duration), in milliseconds
    long_tasks: list[tuple[float, float]]


def startup_summary(
    *,
    report: ProbeReport,
    threshold_milliseconds: float = STALL_THRESHOLD_MILLISECONDS,
    window_milliseconds: float = STARTUP_WINDOW_MILLISECONDS,
) -> StartupSummary | None:
    """List the audio stalls and long tasks from the click to ``window_milliseconds`` after it.

    Returns:
        The summary, or None when the run has no ``clicked`` mark.

    """
    clicked = mark_time(report=report, name=CLICKED_MARK)
    if clicked is None:
        return None
    end = clicked + window_milliseconds
    rows = audio_rows_between(report=report, start=clicked - STARTUP_LEAD_MILLISECONDS, end=end)
    gaps = audio_gaps(rows=rows)
    return StartupSummary(
        window_milliseconds=window_milliseconds,
        threshold_milliseconds=threshold_milliseconds,
        callbacks=len(rows),
        max_gap_milliseconds=max((gap.milliseconds for gap in gaps), default=0.0),
        stalls=[
            StartupStall(
                offset_milliseconds=gap.start - clicked,
                gap_milliseconds=gap.milliseconds,
                audible=gap.audible,
            )
            for gap in gaps
            if gap.milliseconds > threshold_milliseconds
        ],
        long_tasks=sorted(
            (entry[0] - clicked, entry[1])
            for entry in entries_between(
                entries=report.longtasks, start=clicked - LONG_TASK_LEAD_MILLISECONDS, end=end
            )
        ),
    )


# Text ------------------------------------------------------------------------------------------


def format_load_average(*, load_average: tuple[float, float, float] | None) -> str:
    """Return a load average as text (``n/a`` when it was not recorded).

    Returns:
        The text.

    """
    if load_average is None:
        return 'n/a'
    return ' '.join(f'{value:.1f}' for value in load_average)


def page_lines(*, report: ProbeReport) -> list[str]:
    """Return the lines for the window and the machine's speed (none the report lacks).

    Returns:
        The lines.

    """
    lines: list[str] = []
    page = report.page
    if page is not None:
        canvas = (
            'no canvas'
            if page.canvas_width is None or page.canvas_height is None
            else f'canvas {page.canvas_width:.0f}x{page.canvas_height:.0f} (CSS pixels)'
        )
        focus = 'focused' if page.focused else 'not focused'
        lines.append(
            f'Window: {page.viewport_width}x{page.viewport_height}, {canvas},'
            f' {page.visibility}, {focus}'
        )
    if report.calibration_milliseconds:
        before, *rest = report.calibration_milliseconds
        after = f', {rest[-1]:.1f} after the run' if rest else ''
        lines.append(f'Machine speed (a fixed loop, ms): {before:.1f} before the click{after}')
    return lines


def header_lines(*, report: ProbeReport) -> list[str]:
    """Return the lines that say how the run was made and the audio setup it saw.

    Returns:
        The lines.

    """
    run = report.run
    window = 'headed' if run.headed else 'headless'
    arguments = f' with {" ".join(run.game_arguments)}' if run.game_arguments else ''
    load_before = format_load_average(load_average=run.load_average_before)
    load_after = format_load_average(load_average=run.load_average_after)
    lines = [
        f'Run: {run.game} at {run.url}{run.query} ({window}){arguments}',
        f'Load average (1 5 15 min): {load_before} before, {load_after} after',
        (
            f'{report.user_agent}; {report.hardware_concurrency} cores,'
            f' device pixel ratio {report.device_pixel_ratio}'
        ),
    ]
    lines.extend(page_lines(report=report))
    buffer = buffer_milliseconds(report=report)
    if buffer is None:
        lines.append('Audio: no script processor was made (the page played nothing through one)')
    else:
        node = report.nodes[0]
        context = report.contexts[0] if report.contexts else {}
        lines.append(
            f'Audio: {node["sampleRate"]} Hz, buffer {node["size"]} samples ({buffer:.2f} ms),'
            f' context {context.get("state")}'
        )
    lines.extend(f'Page problem: {problem}' for problem in report.page_problems)
    return lines


def startup_lines(*, summary: StartupSummary) -> list[str]:
    """Return a start-up summary as text lines.

    Returns:
        The lines.

    """
    seconds = summary.window_milliseconds / MILLISECONDS_PER_SECOND
    lines = [
        (
            f'Start-up (first {seconds:.0f} s after the click): {summary.callbacks} audio'
            f' callbacks, longest gap {summary.max_gap_milliseconds:.0f} ms,'
            f' {len(summary.stalls)} gaps over {summary.threshold_milliseconds:.0f} ms'
        )
    ]
    lines.extend(
        (
            f'  {stall.offset_milliseconds:7.0f} ms after the click:'
            f' gap {stall.gap_milliseconds:.0f} ms'
            f' ({"AUDIBLE: a sound was cut" if stall.audible else "silent"})'
        )
        for stall in summary.stalls
    )
    if summary.long_tasks:
        tasks = ', '.join(f'{offset:.0f}+{length:.0f}' for offset, length in summary.long_tasks)
        lines.append(f'  long tasks (ms after the click+length): {tasks}')
    return lines


def phase_lines(*, summary: PhaseSummary) -> list[str]:
    """Return a phase summary as text lines.

    Returns:
        The lines.

    """
    lines = [f'Phase {summary.name} ({summary.seconds:.1f} s)']
    if summary.load:
        load = summary.load
        lines.append(
            f'  main thread busy {load["busy"]:.1f}% (script {load["script"]:.1f}%,'
            f' layout and style {load["layout"]:.1f}%)'
        )
    if summary.process_cpu:
        lines.append(
            '  CPU by process: '
            + ', '.join(f'{kind} {percent:.0f}%' for kind, percent in summary.process_cpu.items())
        )
    if summary.audio is not None:
        audio = summary.audio
        lines.append(
            f'  audio: {audio.audible_callbacks}/{audio.callbacks} callbacks sounding,'
            f' longest gap {audio.max_gap_milliseconds:.1f} ms,'
            f' {audio.stalls} stalls ({audio.audible_stalls} audible),'
            f' longest callback {audio.max_callback_milliseconds:.1f} ms,'
            f' {audio.underruns} underruns'
        )
    for label, spacing in (('animation frames', summary.frames), ('presents', summary.presents)):
        lines.append(
            f'  {label}: {spacing.count} intervals, mean {spacing.mean_milliseconds:.1f} ms,'
            f' p99 {spacing.p99_milliseconds:.1f} ms, max {spacing.max_milliseconds:.1f} ms,'
            f' {spacing.over_33} over 33 ms, {spacing.over_50} over 50 ms'
        )
    lines.append(
        f'  long tasks: {summary.long_tasks} (longest {summary.longest_long_task_milliseconds:.0f}'
        f' ms), long animation frames: {summary.long_animation_frames}'
    )
    return lines


def blit_lines(*, frame_probe: dict[str, Any] | None) -> list[str]:
    """Return the frame probe's blit totals as text lines (none without ``--blit-timing``).

    Returns:
        The lines, the most costly blit first.

    """
    summary: dict[str, Any] = (frame_probe or {}).get('summary') or {}
    blits: dict[str, dict[str, float]] = summary.get('blits') or {}
    if not blits:
        return []
    return ['Blits by size and alpha (frame probe):'] + [
        f'  {key:32} {entry["blits"]:6} blits {entry["seconds"] * MILLISECONDS_PER_SECOND:9.1f} ms'
        f' ({entry["seconds_per_blit"] * MILLISECONDS_PER_SECOND:.3f} ms each)'
        for key, entry in blits.items()
    ]


def summary_lines(*, report: ProbeReport, threshold_milliseconds: float) -> list[str]:
    """Return a report's summary: the run, the start-up stalls, each phase, the blits.

    Returns:
        The lines.

    """
    lines = header_lines(report=report)
    startup = startup_summary(report=report, threshold_milliseconds=threshold_milliseconds)
    if startup is not None:
        lines.extend(startup_lines(summary=startup))
    for phase in phase_names(report=report):
        lines.extend(
            phase_lines(
                summary=summarize_phase(
                    report=report, phase=phase, threshold_milliseconds=threshold_milliseconds
                )
            )
        )
    lines.extend(blit_lines(frame_probe=report.frame_probe))
    return lines


# Comparison ------------------------------------------------------------------------------------


def comparison_rows(
    *, before: ProbeReport, after: ProbeReport, threshold_milliseconds: float
) -> list[tuple[str, float | None, float | None]]:
    """Return what to compare of two runs: each measure's label and its value in each run.

    The start-up measures, then each phase both runs have (a value a run lacks is None).

    Returns:
        The rows.

    """
    rows: list[tuple[str, float | None, float | None]] = []
    first = startup_summary(report=before, threshold_milliseconds=threshold_milliseconds)
    second = startup_summary(report=after, threshold_milliseconds=threshold_milliseconds)
    if first is not None and second is not None:
        rows.extend([
            (
                'start-up: longest audio gap (ms)',
                first.max_gap_milliseconds,
                second.max_gap_milliseconds,
            ),
            ('start-up: gaps over threshold', len(first.stalls), len(second.stalls)),
            (
                'start-up: audible gaps',
                sum(stall.audible for stall in first.stalls),
                sum(stall.audible for stall in second.stalls),
            ),
        ])
    shared = [phase for phase in phase_names(report=before) if phase in phase_names(report=after)]
    for phase in shared:
        old, new = (
            summarize_phase(
                report=report, phase=phase, threshold_milliseconds=threshold_milliseconds
            )
            for report in (before, after)
        )
        rows.extend([
            (f'{phase}: main thread busy (%)', old.load.get('busy'), new.load.get('busy')),
            (
                f'{phase}: renderer CPU (% of a core)',
                old.process_cpu.get('renderer'),
                new.process_cpu.get('renderer'),
            ),
            (
                f'{phase}: longest audio gap (ms)',
                old.audio.max_gap_milliseconds if old.audio else None,
                new.audio.max_gap_milliseconds if new.audio else None,
            ),
            (
                f'{phase}: audio stalls',
                old.audio.stalls if old.audio else None,
                new.audio.stalls if new.audio else None,
            ),
            (
                f'{phase}: audible audio stalls',
                old.audio.audible_stalls if old.audio else None,
                new.audio.audible_stalls if new.audio else None,
            ),
            (
                f'{phase}: mean present interval (ms)',
                old.presents.mean_milliseconds,
                new.presents.mean_milliseconds,
            ),
            (
                f'{phase}: p99 present interval (ms)',
                old.presents.p99_milliseconds,
                new.presents.p99_milliseconds,
            ),
            (
                f'{phase}: longest long task (ms)',
                old.longest_long_task_milliseconds,
                new.longest_long_task_milliseconds,
            ),
        ])
    return rows


def format_measure(*, value: float | None, signed: bool = False) -> str:
    """Return a compared measure as text: a count with no decimals, a time with one.

    Returns:
        The text (``n/a`` for None).

    """
    if value is None:
        return 'n/a'
    if isinstance(value, int):
        return f'{value:+d}' if signed else str(value)
    return f'{value:+.1f}' if signed else f'{value:.1f}'


def comparison_lines(
    *, before: ProbeReport, after: ProbeReport, threshold_milliseconds: float
) -> list[str]:
    """Return two runs side by side: each measure before, after and the change.

    Returns:
        The lines, headed by how each run was made (the load average among it).

    """
    load_before = format_load_average(load_average=before.run.load_average_before)
    load_after = format_load_average(load_average=after.run.load_average_before)
    lines = [
        f'Before: {before.run.game} {before.run.url}{before.run.query}, load {load_before}',
        f'After:  {after.run.game} {after.run.url}{after.run.query}, load {load_after}',
        f'{"":44} {"before":>10} {"after":>10} {"change":>10}',
    ]
    for label, old, new in comparison_rows(
        before=before, after=after, threshold_milliseconds=threshold_milliseconds
    ):
        if old is None or new is None:
            lines.append(
                f'{label:44} {format_measure(value=old):>10} {format_measure(value=new):>10}'
            )
        else:
            change = format_measure(value=new - old, signed=True)
            lines.append(
                f'{label:44} {format_measure(value=old):>10} {format_measure(value=new):>10}'
                f' {change:>10}'
            )
    return lines


# Chrome traces ---------------------------------------------------------------------------------


def load_trace_events(*, path: Path) -> list[dict[str, Any]]:
    """Read a Chrome trace file (``--trace``'s, DevTools' JSON: a list or ``traceEvents``).

    Returns:
        The trace's events.

    """
    data: Any = json.loads(path.read_text(encoding='utf-8'))
    try:
        return data['traceEvents']
    except TypeError:  # a bare list of events
        return data


def main_thread_of(*, tasks: Sequence[dict[str, Any]]) -> tuple[int, int] | None:
    """Return the (process, thread) of the page's main thread: the one with the most long tasks.

    With no long task anywhere, the thread that ran the most tasks.

    Returns:
        The pair, or None for no tasks.

    """
    if not tasks:
        return None
    long_counts = collections.Counter(
        (task['pid'], task['tid']) for task in tasks if task['dur'] > TRACE_LONG_TASK_MICROSECONDS
    )
    counts = long_counts or collections.Counter((task['pid'], task['tid']) for task in tasks)
    return counts.most_common(1)[0][0]


def nested_event_totals(
    *, task: dict[str, Any], complete: Sequence[dict[str, Any]]
) -> collections.Counter[str]:
    """Total, by name, the milliseconds of the events nested inside ``task``.

    Only events over ``TRACE_NESTED_EVENT_MICROSECONDS`` count.

    Returns:
        The totals.

    """
    inside: collections.Counter[str] = collections.Counter()
    for event in complete:
        if (
            event is not task
            and task['ts'] <= event['ts']
            and event['ts'] + event['dur'] <= task['ts'] + task['dur']
            and event['dur'] > TRACE_NESTED_EVENT_MICROSECONDS
        ):
            inside[event['name']] += event['dur'] / MICROSECONDS_PER_MILLISECOND
    return inside


def garbage_collection_line(*, complete: Sequence[dict[str, Any]]) -> str:
    """Return the line about the main thread's garbage collection: each kind's count, the longest.

    Returns:
        The line.

    """
    collected = [event for event in complete if event['name'] in TRACE_GARBAGE_COLLECTIONS]
    by_kind = collections.Counter(event['name'] for event in collected)
    longest = max((event['dur'] for event in collected), default=0) / MICROSECONDS_PER_MILLISECOND
    kinds = ', '.join(f'{name} {count}' for name, count in by_kind.items()) or 'none'
    return f'Garbage collection on the main thread: {kinds}, longest {longest:.1f} ms'


def trace_lines(*, events: Sequence[dict[str, Any]]) -> list[str]:
    """Summarize a trace's main thread: its tasks, what the longest hold, its garbage collection.

    Returns:
        The lines.

    """
    tasks = [event for event in events if event.get('name') == 'RunTask' and event.get('ph') == 'X']
    thread = main_thread_of(tasks=tasks)
    if thread is None:
        return ['The trace holds no tasks']
    complete = [
        event
        for event in events
        if (event.get('pid'), event.get('tid')) == thread and event.get('ph') == 'X'
    ]
    main_tasks = sorted(
        (task for task in tasks if (task['pid'], task['tid']) == thread),
        key=operator.itemgetter('ts'),
    )
    durations = [task['dur'] / MICROSECONDS_PER_MILLISECOND for task in main_tasks]
    origin = main_tasks[0]['ts']
    lines = [
        (
            f'Main thread {thread}: {len(main_tasks)} tasks, {sum(durations):.0f} ms in tasks over'
            f' {(main_tasks[-1]["ts"] - origin) / 1e6:.1f} s'
        ),
        'Tasks over '
        + ', '.join(
            f'{limit} ms: {sum(duration > limit for duration in durations)}'
            for limit in TRACE_TASK_LIMITS_MILLISECONDS
        ),
    ]
    for task in sorted(main_tasks, key=operator.itemgetter('dur'), reverse=True)[
        :TRACE_LONGEST_TASKS
    ]:
        inside = nested_event_totals(task=task, complete=complete)
        contents = ', '.join(f'{name} {total:.1f}' for name, total in inside.most_common(6))
        lines.append(
            f'  task {task["dur"] / MICROSECONDS_PER_MILLISECOND:.1f} ms at'
            f' {(task["ts"] - origin) / 1e6:.2f} s: {contents or "nothing nested"}'
        )
    totals: collections.Counter[str] = collections.Counter()
    counts: collections.Counter[str] = collections.Counter()
    for event in complete:
        if event['name'] != 'RunTask' and event['dur'] > TRACE_LISTED_EVENT_MICROSECONDS:
            totals[event['name']] += event['dur'] / MICROSECONDS_PER_MILLISECOND
            counts[event['name']] += 1
    listed = ', '.join(
        f'{name} {counts[name]} {total:.0f}' for name, total in totals.most_common(12)
    )
    lines.extend([
        f'Events over 4 ms (name, count, total ms): {listed}',
        garbage_collection_line(complete=complete),
    ])
    return lines


def frame_task_lines(
    *, events: Sequence[dict[str, Any]], audio_buffer_milliseconds: float
) -> list[str]:
    """Summarize the page's game-loop tasks (``FRAME_TASK_NAME``) over 3 ms.

    The game's frame callback runs in the browser's message port task; its durations are what a
    frame costs the main thread, whatever else the page does.

    Returns:
        The lines.

    """
    tasks = [
        event
        for event in events
        if event.get('name') == FRAME_TASK_NAME
        and event.get('ph') == 'X'
        and event['dur'] > FRAME_TASK_MICROSECONDS
    ]
    if not tasks:
        return [f'The trace holds no {FRAME_TASK_NAME} task over 3 ms']
    thread = collections.Counter((task['pid'], task['tid']) for task in tasks).most_common(1)[0][0]
    durations = [
        task['dur'] / MICROSECONDS_PER_MILLISECOND
        for task in tasks
        if (task['pid'], task['tid']) == thread
    ]
    spread = distribution(values=durations)
    over_buffer = sum(value > audio_buffer_milliseconds for value in durations)
    over_stall = sum(value > STALL_THRESHOLD_MILLISECONDS for value in durations)
    return [
        (
            f'{FRAME_TASK_NAME} tasks over 3 ms: {len(durations)}, median {spread["median"]:.2f}'
            f' ms, p95 {spread["p95"]:.2f} ms, max {spread["max"]:.1f} ms, {over_buffer} over the'
            f' audio buffer ({audio_buffer_milliseconds:.1f} ms), {over_stall} over'
            f' {STALL_THRESHOLD_MILLISECONDS:.0f} ms'
        )
    ]


# The sub-commands' text ------------------------------------------------------------------------


def summary_command_lines(*, paths: Sequence[Path], threshold_milliseconds: float) -> list[str]:
    """Return the ``summary`` sub-command's output: each report's summary under its path.

    Returns:
        The lines.

    """
    lines: list[str] = []
    for path in paths:
        lines.append(f'== {path}')
        lines.extend(
            summary_lines(
                report=load_report(path=path), threshold_milliseconds=threshold_milliseconds
            )
        )
    return lines


def startup_command_lines(*, paths: Sequence[Path], threshold_milliseconds: float) -> list[str]:
    """Return the ``startup`` sub-command's output: each report's stalls after the click.

    Returns:
        The lines.

    """
    lines: list[str] = []
    for path in paths:
        lines.append(f'== {path}')
        startup = startup_summary(
            report=load_report(path=path), threshold_milliseconds=threshold_milliseconds
        )
        lines.extend(
            ['The run has no click mark'] if startup is None else startup_lines(summary=startup)
        )
    return lines


def compare_command_lines(*, before: Path, after: Path, threshold_milliseconds: float) -> list[str]:
    """Return the ``compare`` sub-command's output for two report files.

    Returns:
        The lines.

    """
    return comparison_lines(
        before=load_report(path=before),
        after=load_report(path=after),
        threshold_milliseconds=threshold_milliseconds,
    )


def trace_command_lines(*, path: Path, audio_buffer_milliseconds: float) -> list[str]:
    """Return the ``trace`` sub-command's output for a Chrome trace file.

    Returns:
        The lines.

    """
    events = load_trace_events(path=path)
    return [
        *trace_lines(events=events),
        *frame_task_lines(events=events, audio_buffer_milliseconds=audio_buffer_milliseconds),
    ]
