r"""Measure the sprite compile cache in a real browser: cold and warm visits, cache on and off.

A triage tool for plans/2026-12-28-persistent-sprite-compile-cache.md, decision 9 (the browser is
on by default only if a first visit's writes cost no frame stall and a second visit's read is
faster than the compile). It builds the game's browser bundle twice with the frame probe
(scripts/measure_browser_frames.py: ``write_measurement_bundle``), once with ``--sprite-cache ram``
(no sprite file is read or written: the baseline) and once with ``--sprite-cache disk`` (the page
keeps them in IndexedDB), and for each run starts Chrome with one new profile per variant and
loads the page ``--visits`` times in it, so the second visit finds what the first stored.

Per visit it records:

  load_seconds
      from the click on the start overlay to the probe's report, less the span of the measured
      frames: what the game spent before its first measured frame (the CRT power-on, the loading
      card, every compile or read), which is the same in both variants but for the sprite cache
  the measured frames' interval distribution and hitches
      a first visit's IndexedDB write-backs fall in the measured window (``--warmup`` 0), so a
      stall shows as a hitch or a large maximum interval

Compare a variant with the other at the same visit number only (the second visit of both has the
browser's own file cache warm; the first of both does not), alternated in time (the variants swap
order every run), and compare only runs of this tool with each other: it shares
measure_browser_frames.py's Chrome, probe and window (1024x768), and it records the window, the
device pixel ratio and the machine's load average with every visit.

Usage:
    uv run python -m scripts.measure_browser_sprite_cache zombies-aint-my-neighbors --headed \
        --runs 3 -- --crt-power-on off
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import itertools
import json
import operator
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import websockets
from pydantic import BaseModel, ConfigDict

from glitchygames.process import ErrorOutput, StartOptions, start_command, stop_command
from scripts.build_browser_bundle import GAMES, REPOSITORY_DIRECTORY, report
from scripts.machine_load import one_minute_load
from scripts.measure_browser_frames import (
    DEFAULT_SCENES,
    DevToolsSession,
    chrome_command,
    devtools_port_when_listening,
    devtools_targets_when_answered,
    find_chrome,
    keep_page_running,
    run_until_report,
    served,
    write_measurement_bundle,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import IO

# The two builds: no sprite file at all (the baseline), and the cache on
VARIANTS: Final = ('ram', 'disk')
# How long a page is left after its report, so a visit's write-backs and its page-hide flush end
# before the next visit (the first visit's files must be in IndexedDB when the second starts)
SETTLE_SECONDS: Final = 3.0
# Counts, in every IndexedDB database of the page, the stored files and the sprite cache's among
# them (Emscripten's IDBFS keeps a mount's files as the keys of its FILE_DATA store, by path)
STORED_SPRITES_EXPRESSION: Final = (
    '(async () => { const counts = {}; for (const info of await indexedDB.databases()) {'
    ' await new Promise((done) => { const request = indexedDB.open(info.name);'
    ' request.onerror = () => done(); request.onsuccess = () => { const database = request.result;'
    " if (!database.objectStoreNames.contains('FILE_DATA')) { database.close(); return done(); }"
    " const keys = database.transaction('FILE_DATA').objectStore('FILE_DATA').getAllKeys();"
    ' keys.onerror = () => { database.close(); done(); }; keys.onsuccess = () => {'
    ' counts[info.name] = { files: keys.result.length,'
    " sprites: keys.result.filter((key) => String(key).endsWith('.gsc')).length };"
    ' database.close(); done(); }; }; }); } return counts; })()'
)
# Enter, as DevTools' Input.dispatchKeyEvent takes it (its DOM key and code, and the legacy keyCode
# Emscripten hands SDL): Zombies' title joins on the first press and starts on the second
ENTER_KEY: Final = {'key': 'Enter', 'code': 'Enter', 'windowsVirtualKeyCode': 13}
# How long the scene's first frames are held apart (its loading card's, with a warmup of 0)
FIRST_SECONDS: Final = 2.0
# The window Chrome is started with (measure_browser_frames.chrome_command's --window-size)
WINDOW_SIZE: Final = '1024x768'


def load_seconds(*, clicked: float, reported: float, rows: Sequence[dict[str, Any]]) -> float:
    """Return what a visit spent between its click and its first measured frame.

    Args:
        clicked: When the start overlay was clicked, in seconds.
        reported: When the probe's report arrived, in seconds.
        rows: The probe's measured frames, each with its ``start``.

    Returns:
        The wall time click to report, less the measured frames' span.
    """
    span = rows[-1]['start'] - rows[0]['start'] if len(rows) > 1 else 0.0
    return reported - clicked - span


def busy_milliseconds_by_scene(*, rows: Sequence[dict[str, Any]]) -> dict[str, float]:
    """Add up the measured frames' own durations by the scene that ran them.

    Args:
        rows: The probe's measured frames, each with its ``scene`` and ``duration``.

    Returns:
        Each scene class's total frame time in milliseconds (the work inside frames, not the
        waiting between them).
    """
    totals: dict[str, float] = {}
    for row in rows:
        totals[row['scene']] = totals.get(row['scene'], 0.0) + row['duration'] * 1000
    return {scene: round(total, 1) for scene, total in totals.items()}


def largest_gaps(*, rows: Sequence[dict[str, Any]], count: int = 3) -> list[dict[str, Any]]:
    """Name the frames that sit before a visit's longest gaps between frame starts.

    A maximum interval alone (the 2026-12-29 warm visit's 97 ms against 50 ms) does not say
    whether the frame itself ran long (work inside it) or the page lost time between frames
    (outside the game), nor which scene it fell in.

    Args:
        rows: The probe's measured frames, each with ``start``, ``duration``, ``scene``,
            ``phases`` and ``game_time``.
        count: How many gaps to report.

    Returns:
        The longest gaps, longest first: the seconds since the first measured frame, the scene
        before and after the gap, the gap and the frame before it in milliseconds, and that
        frame's slowest phase.
    """
    gaps: list[dict[str, Any]] = []
    for earlier, later in itertools.pairwise(rows):
        phases: dict[str, float] = earlier.get('phases') or {}
        slowest = max(phases, key=phases.__getitem__) if phases else None
        gaps.append({
            'at_seconds': round(earlier['start'] - rows[0]['start'], 2),
            'scene_before': earlier['scene'],
            'scene_after': later['scene'],
            'gap_ms': round((later['start'] - earlier['start']) * 1000, 1),
            'frame_ms': round(earlier['duration'] * 1000, 1),
            'slowest_phase': slowest,
            'slowest_phase_ms': round(phases[slowest] * 1000, 1) if slowest else 0.0,
        })
    return sorted(gaps, key=operator.itemgetter('gap_ms'), reverse=True)[:count]


def visit_figures(*, probe_report: dict[str, Any], load: float) -> dict[str, Any]:
    """Pick the figures a visit is compared by from its probe report.

    The loading card counts its work in pieces, never in time (docs/architecture/sprite_cache.md),
    so a cached load takes the same ticks and the same wall time as a compile: what the cache
    saves is the work inside each frame. The first seconds' frames (the scene's loading card, with
    ``--warmup`` 0) say so: their mean and largest frame duration.

    Args:
        probe_report: The probe's whole report.
        load: The visit's ``load_seconds``.

    Returns:
        The load time, the frame count, the intervals' median, p99 and maximum (milliseconds), the
        number of hitches, and the mean and largest duration (milliseconds) of the frames in the
        first ``FIRST_SECONDS`` of the measured scene.
    """
    summary = probe_report['summary']
    intervals = summary['interval_seconds']
    rows = probe_report['rows']
    first = [
        row['duration'] * 1000 for row in rows if row['start'] - rows[0]['start'] < FIRST_SECONDS
    ]
    return {
        'load_seconds': round(load, 3),
        'frames': summary['frames'],
        'interval_median_ms': round(intervals['median'] * 1000, 2),
        'interval_p99_ms': round(intervals['p99'] * 1000, 2),
        'interval_max_ms': round(intervals['max'] * 1000, 2),
        'hitches': len(summary['hitches']),
        'first_frames_mean_ms': round(statistics.fmean(first), 2),
        'first_frames_max_ms': round(max(first), 2),
        'busy_ms_by_scene': busy_milliseconds_by_scene(rows=rows),
        'largest_gaps': largest_gaps(rows=rows),
    }


def medians(*, visits: Sequence[dict[str, Any]]) -> dict[str, float]:
    """Take each figure's median over the runs' visits.

    Args:
        visits: One variant's visits at one visit number, one per run.

    Returns:
        Each numeric figure's median.
    """
    return {
        name: round(statistics.median(visit[name] for visit in visits), 3)
        for name in visits[0]
        if isinstance(visits[0][name], int | float)
    } | {
        f'{scene} busy_ms': round(
            statistics.median(visit['busy_ms_by_scene'].get(scene, 0.0) for visit in visits), 1
        )
        for scene in sorted({scene for visit in visits for scene in visit['busy_ms_by_scene']})
    }


async def press_enter_after(*, session: DevToolsSession, seconds: Sequence[float]) -> None:
    """Press Enter at each of these times (seconds after the start click), as a player does.

    Args:
        session: The page's DevTools session.
        seconds: When to press, in order, each counted from the click.
    """
    elapsed = 0.0
    for moment in seconds:
        await asyncio.sleep(moment - elapsed)
        elapsed = moment
        for event_type in ('keyDown', 'keyUp'):
            await session.send('Input.dispatchKeyEvent', type=event_type, **ENTER_KEY)


async def measure_visit(
    *, session: DevToolsSession, url: str, echo_console: bool, presses: Sequence[float] = ()
) -> dict[str, Any]:
    """Load the page, click start when ready, and return the visit's record.

    Args:
        session: The page's DevTools session.
        url: The bundle's page.
        echo_console: Whether the page's console is printed.
        presses: When to press Enter after the click (to get past a title into the scene that
            loads the sprites).

    Returns:
        The visit's figures, with the environment: load average, device pixel ratio, window.
    """
    clicks: list[float] = []
    keys: list[asyncio.Task[None]] = []
    load_average = one_minute_load()

    def note_the_click() -> None:
        clicks.append(time.monotonic())
        keys.append(asyncio.create_task(press_enter_after(session=session, seconds=presses)))

    await session.send('Page.navigate', url=url)
    probe_report = await run_until_report(
        session=session,
        echo_console=echo_console,
        on_start_click=note_the_click,
    )
    for key_task in keys:
        key_task.cancel()
    reported = time.monotonic()
    load = load_seconds(clicked=clicks[0], reported=reported, rows=probe_report['rows'])
    stored = await session.send(
        'Runtime.evaluate',
        expression=STORED_SPRITES_EXPRESSION,
        awaitPromise=True,
        returnByValue=True,
    )
    return {
        **visit_figures(probe_report=probe_report, load=load),
        'stored_in_indexeddb': stored.get('result', {}).get('value'),
        'load_average': None if load_average is None else round(load_average, 1),
        'device_pixel_ratio': await session.evaluate('window.devicePixelRatio'),
        'window': WINDOW_SIZE,
        'inner_size': await session.evaluate('[window.innerWidth, window.innerHeight]'),
    }


async def measure_visits(
    *, chrome_errors: IO[str], visits: int, url: str, echo_console: bool, presses: Sequence[float]
) -> list[dict[str, Any]]:
    """Load the page ``visits`` times in one Chrome, with a pause after each.

    Args:
        chrome_errors: Chrome's standard error (where it says where DevTools listens).
        visits: How many times to load the page.
        url: The bundle's page.
        echo_console: Whether the page's console is printed.
        presses: When to press Enter after each visit's click.

    Returns:
        One record per visit, first visit first.

    Raises:
        RuntimeError: When Chrome has no page target.
    """
    port = await devtools_port_when_listening(chrome_errors=chrome_errors)
    targets = await devtools_targets_when_answered(devtools_port=port)
    page = next((target for target in targets if target.get('type') == 'page'), None)
    if page is None:
        message = 'Chrome has no page target'
        raise RuntimeError(message)
    records: list[dict[str, Any]] = []
    async with websockets.connect(page['webSocketDebuggerUrl'], max_size=None) as connection:
        session = DevToolsSession(connection=connection)
        reader = asyncio.create_task(session.run())
        try:
            for command in ('Runtime.enable', 'Page.enable', 'Log.enable'):
                await session.send(command)
            await keep_page_running(session=session)
            for _ in range(visits):
                records.append(
                    await measure_visit(
                        session=session, url=url, echo_console=echo_console, presses=presses
                    )
                )
                # Away from the page (its hide flush runs), then a pause for the write-back
                await session.send('Page.navigate', url='about:blank')
                await asyncio.sleep(SETTLE_SECONDS)
                while not session.events.empty():
                    session.events.get_nowait()
        finally:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader
    return records


class PageVisits(BaseModel):
    """What one Chrome is asked to do: load a page several times."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # The bundle's page
    url: str
    # How many times to load it in the one profile
    visits: int
    # The bound on the whole variant, in seconds
    timeout_seconds: float
    # Whether the page's console is printed as it comes
    echo_console: bool
    # When to press Enter after each visit's click, in seconds
    presses: tuple[float, ...] = ()


def measure_variant(*, chrome: str, headed: bool, page: PageVisits) -> list[dict[str, Any]]:
    """Start Chrome with a new profile and load a page in it ``visits`` times.

    Args:
        chrome: The Chrome binary.
        headed: Whether to show the window.
        page: The page and how often to load it.

    Returns:
        One record per visit.

    Raises:
        RuntimeError: When Chrome starts without a standard error pipe.
    """
    with (
        tempfile.TemporaryDirectory(prefix='measure-sprite-cache-chrome-') as profile,
        Path(os.devnull).open('w', encoding='utf-8') as discarded,
    ):
        process = start_command(
            command=chrome_command(chrome=chrome, profile_directory=Path(profile), headed=headed),
            environment=os.environ,
            output=discarded,
            errors=ErrorOutput.PIPED,
            options=StartOptions(ends_with_this_process=True),
        )
        try:
            chrome_errors = process.stderr
            if chrome_errors is None:
                message = 'Chrome was started without a standard error pipe'
                raise RuntimeError(message)

            async def bounded() -> list[dict[str, Any]]:
                async with asyncio.timeout(page.timeout_seconds):
                    return await measure_visits(
                        chrome_errors=chrome_errors,
                        visits=page.visits,
                        url=page.url,
                        echo_console=page.echo_console,
                        presses=page.presses,
                    )

            return asyncio.run(bounded())
        finally:
            stop_command(process=process)


def summary_lines(*, results: dict[str, list[list[dict[str, Any]]]]) -> list[str]:
    """Print each variant's median figures per visit number, and the runs' conditions.

    Args:
        results: For each variant, one list of visit records per run.

    Returns:
        The report's lines.
    """
    lines: list[str] = []
    for variant, runs in results.items():
        for visit_number in range(len(runs[0])):
            visits = [run[visit_number] for run in runs]
            conditions = (
                f'    load averages {[visit["load_average"] for visit in visits]}, '
                f'device pixel ratio {visits[0]["device_pixel_ratio"]}, '
                f'window {visits[0]["window"]} (inner {visits[0]["inner_size"]})'
            )
            lines.extend((
                f'{variant} visit {visit_number + 1}: {medians(visits=visits)}',
                conditions,
            ))
    return lines


def main(argv: list[str] | None = None) -> int:
    """Build both variants, alternate them in Chrome, and print and write the figures.

    Returns:
        0 with a report; 1 when Chrome is missing or a measurement failed.
    """
    parser = argparse.ArgumentParser(
        description='Measure the sprite cache in Chrome, cold and warm.'
    )
    parser.add_argument('game', choices=sorted(GAMES))
    parser.add_argument('--runs', type=int, default=3, help='runs per variant, alternated')
    parser.add_argument('--visits', type=int, default=2, help='page loads in one Chrome profile')
    parser.add_argument('--seconds', type=float, default=8.0, help='measured scene seconds')
    parser.add_argument('--scene', default=None, help="the scene to measure (default: the game's)")
    parser.add_argument(
        '--any-scene', action='store_true', help='measure every scene, from the first frame'
    )
    parser.add_argument(
        '--press-enter',
        default='',
        help='seconds after the click to press Enter, comma separated (Zombies: 3,5 starts a game)',
    )
    parser.add_argument('--output', type=Path, default=None, help='the figures as JSON')
    parser.add_argument('--chrome', default=None, help='the Chrome or Chromium binary')
    parser.add_argument('--headed', action='store_true', help='use a visible browser window')
    parser.add_argument('--timeout', type=float, default=600.0, help='seconds for one variant')
    parser.add_argument('--echo-console', action='store_true', help="print the page's console")
    parser.add_argument('game_arguments', nargs='*', help='after --: the game command line')
    arguments = parser.parse_args(argv)
    chrome = arguments.chrome or find_chrome()
    if chrome is None:
        report('No Chrome or Chromium found: pass --chrome')
        return 1
    directory = (
        REPOSITORY_DIRECTORY / 'build' / 'browser-measure' / f'{arguments.game}-sprite-cache'
    )
    output_path = arguments.output or directory / 'figures.json'
    for variant in VARIANTS:
        write_measurement_bundle(
            game=arguments.game,
            output_directory=directory / variant,
            game_arguments=[*arguments.game_arguments, '--sprite-cache', variant],
            probe_settings={
                'measure_seconds': arguments.seconds,
                'warmup_seconds': 0.0,
                'scene_name': None
                if arguments.any_scene
                else arguments.scene or DEFAULT_SCENES.get(arguments.game),
            },
        )
        # A normal bundle runs without the sprite cache (browser/browser_boot.py): switch it on
        # in the build that measures it
        config_path = directory / variant / 'boot_config.json'
        config = json.loads(config_path.read_text(encoding='utf-8'))
        config['sprite_cache_in_the_browser'] = variant == 'disk'
        config_path.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    results: dict[str, list[list[dict[str, Any]]]] = {variant: [] for variant in VARIANTS}
    try:
        with served(directory=directory) as served_url:
            for run_number in range(arguments.runs):
                # Alternate who goes first, so neither variant always gets the quieter minute
                order = VARIANTS if run_number % 2 == 0 else tuple(reversed(VARIANTS))
                for variant in order:
                    results[variant].append(
                        measure_variant(
                            chrome=chrome,
                            headed=arguments.headed,
                            page=PageVisits(
                                url=f'{served_url}{variant}/',
                                visits=arguments.visits,
                                timeout_seconds=arguments.timeout,
                                echo_console=arguments.echo_console,
                                presses=tuple(
                                    float(moment)
                                    for moment in arguments.press_enter.split(',')
                                    if moment
                                ),
                            ),
                        )
                    )
    except (TimeoutError, RuntimeError) as error:
        report(f'Measurement failed: {error!r}')
        return 1
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    for line in summary_lines(results=results):
        report(line)
    report(f'Figures: {output_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
