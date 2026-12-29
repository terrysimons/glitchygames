r"""Probe a game's page in Chrome: audio gaps, start-up stalls, main-thread load, process CPU.

The triage tool for the browser's audio and frame problems. Where scripts/measure_browser_frames.py
times the game's own frames from inside the page, this drives a page the way a player does
(loads it, clicks the start overlay, plays) and records what the *browser* does around it, from
page hooks (scripts/browser_probe_hooks.js) and DevTools:

* every audio callback's start, length, lead and loudness: the gaps where the audio stalls, and
  whether a sound was playing through them;
* the long tasks and long animation frames, the animation frames, the game's own presents;
* the main thread's busy, script and layout time, and every Chrome process's CPU time, at the
  start and end of each phase (``Performance.getMetrics``, ``SystemInfo.getProcessInfo``);
* optionally a Chrome trace (``--trace``), and the frame-phase probe's per-phase and per-blit
  timing (``--frame-probe``, ``--blit-timing``: scripts/frame_phase_probe.py).

One run is the page loaded, the click, ``--settle`` seconds for the game's start-up (fonts, sound
compiles, the power-on), then the ``play`` phase of ``--seconds`` with the keys of ``--input``,
then ``--debug-panels`` more phases (``panel0``...) with the debug overlay's panels cycled.
The report (``--output``, default build/browser-probe/GAME-LABEL.json) is read by the sub-commands
of this module, which need no browser (scripts/browser_probe_report.py explains each number).

Usage:
    uv run python -m scripts.browser_probe run zombies-aint-my-neighbors --label before --headed
    uv run python -m scripts.browser_probe run brave-adventurer \
        --site https://play.glitchy.games/games --press-download-key --label live --headed
    uv run python -m scripts.browser_probe run mr-muncher --serve ../other-worktree/build/browser \
        --query '?opaque=1' --debug-panels 7 --label other
    uv run python -m scripts.browser_probe summary build/browser-probe/mr-muncher-live.json
    uv run python -m scripts.browser_probe startup build/browser-probe/*.json
    uv run python -m scripts.browser_probe compare before.json after.json
    uv run python -m scripts.browser_probe trace build/browser-probe/mr-muncher-trace.json

Where the page comes from, one of: a bundle built here (the default; the first build takes
minutes), ``--serve DIRECTORY`` (a built folder holding ``GAME/`` bundles, such as build/browser,
served on localhost), or ``--site URL`` (a deployed site, whose games are at ``URL/GAME/``).

Run ``--headed``: a headless Chrome paces and schedules differently from a player's window, and
audio stalls under main-thread load are what this measures. The machine's load changes every
number (a loaded machine stalls its browser too): the report records the load average, and
compare runs made at similar load, or run several. The probe's Chrome flags keep the window's
page from being throttled when it is behind others, but not from being starved by other work.

A game that plays through an AudioWorklet instead of a script processor shows no audio data.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import functools
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

import websockets
from pydantic import BaseModel, ConfigDict

from scripts import browser_probe_report as report_module
from scripts.browser_probe_report import (
    CONTRACT_VERSION,
    STALL_THRESHOLD_MILLISECONDS,
    ProbeReport,
    ProcessCpu,
    RunInfo,
)
from scripts.build_browser_bundle import GAMES, REPOSITORY_DIRECTORY, report
from scripts.measure_browser_frames import (
    DEFAULT_SCENES,
    DEVTOOLS_REQUEST_SECONDS,
    DOWNLOAD_KEY,
    READY_TEXT,
    ChromeRun,
    DevToolsSession,
    answer_loader_screen,
    click_start_overlay,
    console_text,
    devtools_targets_when_answered,
    find_chrome,
    in_daemon_thread,
    loader_screen_from_console,
    page_problem,
    report_from_console,
    run_chrome,
    save_trace,
    served,
    write_measurement_bundle,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

# The page's hooks, injected before the page's own scripts
HOOKS_PATH: Final = Path(__file__).with_name('browser_probe_hooks.js')
# The page-side calls this driver makes (the hooks file defines them)
MARK_CALL: Final = 'window.__probe.mark'
SNAPSHOT_EXPRESSION: Final = 'window.__probe.snapshot()'
CALIBRATE_EXPRESSION: Final = 'window.__probe.calibrate()'
# Chrome flags that keep a window's page running at full speed when it is behind another window
UNTHROTTLED_FLAGS: Final = (
    '--window-size=1100,900',
    '--disable-backgrounding-occluded-windows',
    '--disable-renderer-backgrounding',
    '--disable-background-timer-throttling',
)
# The keys the probe presses, as DevTools' Input.dispatchKeyEvent takes them
KEYS: Final = {
    'space': {'key': ' ', 'code': 'Space', 'windowsVirtualKeyCode': 32},
    'enter': {'key': 'Enter', 'code': 'Enter', 'windowsVirtualKeyCode': 13},
    'download': DOWNLOAD_KEY,
    'overlay': {'key': 'F3', 'code': 'F3', 'windowsVirtualKeyCode': 114},
    'next_panel': {'key': 'F4', 'code': 'F4', 'windowsVirtualKeyCode': 115},
    'up': {'key': 'ArrowUp', 'code': 'ArrowUp', 'windowsVirtualKeyCode': 38},
    'down': {'key': 'ArrowDown', 'code': 'ArrowDown', 'windowsVirtualKeyCode': 40},
}
# How long each arrow key is held while playing, and how often Space is pressed (every this
# many holds: it starts and unpauses the games whose screens wait for it)
HOLD_SECONDS: Final = 0.4
SPACE_EVERY_HOLDS: Final = 10
# The seconds after the start keys, before the first phase
AFTER_START_KEYS_SECONDS: Final = 3.0
# The console lines kept in the report
CONSOLE_TAIL_LINES: Final = 30
# Seconds the page may take to say it is ready for the click
READY_TIMEOUT_SECONDS: Final = 180.0
# The seconds the frame-phase probe measures, after its warmup, when asked for
# The scene the frame probe measures for each game: the one the probe's play phase is in. A game
# with a title or launcher screen first needs its play scene named, or the probe measures the
# title screen, ends before the play phase and times no blit
PROBE_SCENES: Final = {**DEFAULT_SCENES, 'brave-adventurer': 'BraveAdventurerScene'}
FRAME_PROBE_SECONDS: Final = 10.0
FRAME_PROBE_WARMUP_SECONDS: Final = 2.0

type InputMode = Literal['wiggle', 'none']


class ProbeOptions(BaseModel):
    """What one run does and where its page comes from."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    game: str
    # The address of a deployed site whose games are at ``site/GAME/`` (None: serve a build)
    site: str | None = None
    # A built folder holding ``GAME/`` bundles to serve (None with no site: build the bundle)
    serve_directory: Path | None = None
    # Added to the page's address (``?opaque=1``)
    query: str = ''
    # The game command line a bundle built here is given
    game_arguments: tuple[str, ...] = ()
    # Seconds of the ``play`` phase, and of each debug panel's phase
    seconds: float = 12.0
    # Seconds after the click, for the game's start-up to finish before the phases begin
    settle_seconds: float = 10.0
    # How many debug-overlay panels to cycle through after the ``play`` phase (0: none)
    debug_panels: int = 0
    # Answer the font loader's prompt with Download by pressing D after the click (a first
    # visit to a game whose faces are not bundled, as Brave Adventurer's)
    press_download_key: bool = False
    # Press Space and Enter after the settling, to start the game from its title
    start_keys: bool = True
    # What to press while playing: alternating Up and Down, or nothing
    input_mode: InputMode = 'wiggle'
    # Also build the frame-phase probe into the bundle and report it (a bundle built here only)
    frame_probe: bool = False
    # With the frame probe, measure only frames of the scene with this class name (None: the
    # game's play scene from PROBE_SCENES, else the first scene the page shows)
    scene: str | None = None
    # With the frame probe, time each blit too
    blit_timing: bool = False
    # Save a screenshot at the end of each phase beside the report (OUTPUT-PHASE.png): what the
    # game was showing while it was measured (a title screen costs less than a play scene)
    screenshots: bool = False
    headed: bool = False
    chrome: str | None = None
    trace_path: Path | None = None
    output: Path
    # Seconds allowed beyond the run's own steps: the page loading, a first visit's downloads
    timeout_seconds: float = 600.0


class PageWatcher:
    """Reads a page's DevTools events while the run waits: its console, problems and prompts."""

    def __init__(self, *, session: DevToolsSession) -> None:
        """Watch ``session`` (its reader is running).

        Args:
            session: The page's DevTools session.

        """
        self.session = session
        self.console: list[str] = []
        self.problems: list[str] = []
        self.frame_probe: dict[str, Any] | None = None

    async def pump(self, *, seconds: float, until: Callable[[str], bool] | None = None) -> bool:
        """Read events for ``seconds`` (or until a console line satisfies ``until``).

        Console lines are kept, the frame probe's report line is parsed, a font loader prompt is
        answered with Download, and a page error is recorded (the run goes on past it).

        Returns:
            Whether ``until`` was satisfied.

        """
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while (remaining := end - loop.time()) > 0:
            try:
                async with asyncio.timeout(remaining):
                    event = await self.session.events.get()
            except TimeoutError:
                break
            if await self._handle(event=event, until=until):
                return True
        return False

    async def _handle(self, *, event: dict[str, Any], until: Callable[[str], bool] | None) -> bool:
        problem = page_problem(event=event)
        if problem is not None:
            self.problems.append(problem)
        if event.get('method') != 'Runtime.consoleAPICalled':
            return False
        text = console_text(event_parameters=event['params'])
        frame_report = report_from_console(text=text)
        if frame_report is not None:
            self.frame_probe = frame_report
            return False
        self.console.append(text)
        screen = loader_screen_from_console(text=text)
        if screen is not None:
            await answer_loader_screen(session=self.session, screen=screen)
        return until is not None and until(text)


async def press(*, session: DevToolsSession, key: str, release: bool = True) -> None:
    """Press a key of ``KEYS`` (and release it unless ``release`` is False)."""
    for event_type in ('keyDown', 'keyUp') if release else ('keyDown',):
        await session.send('Input.dispatchKeyEvent', type=event_type, **KEYS[key])


async def release_key(*, session: DevToolsSession, key: str) -> None:
    """Release a key of ``KEYS`` that was held."""
    await session.send('Input.dispatchKeyEvent', type='keyUp', **KEYS[key])


def hold_key(*, hold_number: int) -> str:
    """Return the arrow key the ``wiggle`` input holds the ``hold_number``-th time (from 1).

    Returns:
        ``'up'`` for odd holds, ``'down'`` for even ones.

    """
    return 'up' if hold_number % 2 else 'down'


def space_follows(*, hold_number: int) -> bool:
    """Return whether Space is pressed after the ``hold_number``-th hold (every tenth).

    Returns:
        True when it is.

    """
    return hold_number % SPACE_EVERY_HOLDS == 0


async def play_for(*, watcher: PageWatcher, seconds: float, input_mode: InputMode) -> None:
    """Play for ``seconds``: hold the arrow keys in turn, or just watch (``input_mode``)."""
    if input_mode == 'none':
        await watcher.pump(seconds=seconds)
        return
    loop = asyncio.get_running_loop()
    end = loop.time() + seconds
    hold_number = 0
    while (remaining := end - loop.time()) > 0:
        hold_number += 1
        key = hold_key(hold_number=hold_number)
        await press(session=watcher.session, key=key, release=False)
        await watcher.pump(seconds=min(HOLD_SECONDS, remaining))
        await release_key(session=watcher.session, key=key)
        if space_follows(hold_number=hold_number):
            await press(session=watcher.session, key='space')


class Recorder:
    """Marks moments in the page and takes the browser's measurements at them."""

    def __init__(self, *, session: DevToolsSession, browser: DevToolsSession) -> None:
        """Record through the page's session and the browser's.

        Args:
            session: The page's DevTools session.
            browser: The browser-level session (``SystemInfo``).

        """
        self.session = session
        self.browser = browser
        self.metrics: dict[str, dict[str, float]] = {}
        self.processes: dict[str, list[ProcessCpu]] = {}
        # The fixed loop's time (ms): before the click, then after the last phase
        self.calibrations: list[float] = []

    async def mark(self, *, name: str, measure: bool = False) -> None:
        """Name this moment in the page; with ``measure``, also take the browser's numbers."""
        await self.session.evaluate(f'{MARK_CALL}({json.dumps(name)})')
        if not measure:
            return
        answer = await self.session.send('Performance.getMetrics')
        self.metrics[name] = {metric['name']: metric['value'] for metric in answer['metrics']}
        info = await self.browser.send('SystemInfo.getProcessInfo')
        self.processes[name] = [
            ProcessCpu(type=process['type'], id=process['id'], cpu_seconds=process['cpuTime'])
            for process in info['processInfo']
        ]


async def save_screenshot(*, session: DevToolsSession, path: Path) -> None:
    """Save the page as it shows now to ``path`` (a PNG)."""
    answer = await session.send('Page.captureScreenshot', format='png')
    write_png(path=path, encoded=answer['data'])


def write_png(*, path: Path, encoded: str) -> None:
    """Write DevTools' base64 screenshot to ``path``, making its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64decode(encoded))


def browser_websocket_address(*, devtools_port: int) -> str:
    """Return the address of Chrome's browser-level DevTools endpoint.

    Returns:
        The WebSocket address.

    """
    url = f'http://127.0.0.1:{devtools_port}/json/version'
    with urllib.request.urlopen(url, timeout=DEVTOOLS_REQUEST_SECONDS) as response:
        return json.loads(response.read())['webSocketDebuggerUrl']


def page_address(*, options: ProbeOptions, served_url: str | None) -> str:
    """Return the address of the game's page.

    Args:
        options: The run's options.
        served_url: The address of the local server, when one serves the page.

    Returns:
        ``SITE/GAME/QUERY`` for a deployed site, the local server's otherwise.

    """
    base = (options.site if options.site is not None else served_url or '').rstrip('/')
    return f'{base}/{options.game}/{options.query}'


def steps_seconds(*, options: ProbeOptions) -> float:
    """Return how long a run's own steps take, in seconds (the page's loading not counted).

    Returns:
        The settling, the start keys' wait and every phase.

    """
    return (
        options.settle_seconds
        + AFTER_START_KEYS_SECONDS
        + options.seconds * (1 + options.debug_panels)
    )


async def run_phases(*, watcher: PageWatcher, recorder: Recorder, options: ProbeOptions) -> None:
    """Play the run: click, settle, start the game, the ``play`` phase, then the panels'.

    Raises:
        RuntimeError: When the page never says it waits for the click.

    """
    session = watcher.session
    if not await watcher.pump(
        seconds=READY_TIMEOUT_SECONDS, until=lambda text: text.endswith(READY_TEXT)
    ):
        message = f'The page never said it was ready for the click ({READY_TEXT!r}): did it boot?'
        raise RuntimeError(message)
    recorder.calibrations.append(float(str(await session.evaluate(CALIBRATE_EXPRESSION))))
    await click_start_overlay(session=session)
    await recorder.mark(name=report_module.CLICKED_MARK)
    await watcher.pump(seconds=options.settle_seconds)
    if options.press_download_key:
        await press(session=session, key='download')
        await watcher.pump(seconds=options.settle_seconds)
    if options.start_keys:
        await press(session=session, key='space')
        await press(session=session, key='enter')
    await watcher.pump(seconds=AFTER_START_KEYS_SECONDS)
    phases = ['play', *(f'panel{index}' for index in range(options.debug_panels))]
    for index, phase in enumerate(phases):
        if index == 1:
            await press(session=session, key='overlay')
        await recorder.mark(name=f'{phase}_start', measure=True)
        await play_for(watcher=watcher, seconds=options.seconds, input_mode=options.input_mode)
        await recorder.mark(name=f'{phase}_end', measure=True)
        if options.screenshots:
            await save_screenshot(
                session=session,
                path=options.output.with_name(f'{options.output.stem}-{phase}.png'),
            )
        if index >= 1:
            await press(session=session, key='next_panel')


async def probe_page(*, devtools_port: int, options: ProbeOptions, url: str) -> dict[str, Any]:
    """Load ``url`` in Chrome's page, run the phases, and build the report.

    The caller bounds the run (``asyncio.timeout``).

    Returns:
        The report as a JSON-ready dict (``ProbeReport``).

    Raises:
        RuntimeError: When Chrome has no page target.

    """
    targets = await devtools_targets_when_answered(devtools_port=devtools_port)
    page = next((target for target in targets if target.get('type') == 'page'), None)
    if page is None:
        message = 'Chrome has no page target'
        raise RuntimeError(message)
    browser_address = await in_daemon_thread(
        functools.partial(browser_websocket_address, devtools_port=devtools_port)
    )
    load_before = os.getloadavg()
    async with (
        websockets.connect(page['webSocketDebuggerUrl'], max_size=None) as page_connection,
        websockets.connect(browser_address, max_size=None) as browser_connection,
    ):
        session = DevToolsSession(connection=page_connection)
        browser = DevToolsSession(connection=browser_connection)
        readers = [asyncio.create_task(session.run()), asyncio.create_task(browser.run())]
        try:
            return await probe_connected(
                session=session,
                browser=browser,
                options=options,
                url=url,
                load_before=load_before,
            )
        finally:
            for reader in readers:
                reader.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await reader


async def probe_connected(
    *,
    session: DevToolsSession,
    browser: DevToolsSession,
    options: ProbeOptions,
    url: str,
    load_before: tuple[float, float, float],
) -> dict[str, Any]:
    """Run the probe on connected sessions and build the report.

    Returns:
        The report as a JSON-ready dict.

    """
    for method in ('Runtime.enable', 'Page.enable', 'Log.enable', 'Performance.enable'):
        await session.send(method)
    await session.send(
        'Page.addScriptToEvaluateOnNewDocument', source=HOOKS_PATH.read_text(encoding='utf-8')
    )
    await session.send('Page.bringToFront')
    await session.send('Emulation.setFocusEmulationEnabled', enabled=True)
    if options.trace_path is not None:
        await session.send(
            'Tracing.start',
            transferMode='ReturnAsStream',
            traceConfig={'includedCategories': list(TRACE_CATEGORIES)},
        )
    await session.send('Page.navigate', url=url)
    watcher = PageWatcher(session=session)
    recorder = Recorder(session=session, browser=browser)
    await run_phases(watcher=watcher, recorder=recorder, options=options)
    if options.trace_path is not None:
        await save_trace(session=session, path=options.trace_path)
    recorder.calibrations.append(float(str(await session.evaluate(CALIBRATE_EXPRESSION))))
    page_data = json.loads(str(await session.evaluate(SNAPSHOT_EXPRESSION)))
    return ProbeReport(
        contract_version=CONTRACT_VERSION,
        run=RunInfo(
            game=options.game,
            url=url.removesuffix(options.query),
            query=options.query,
            game_arguments=options.game_arguments,
            headed=options.headed,
            load_average_before=load_before,
            load_average_after=os.getloadavg(),
        ),
        **page_data,
        calibration_milliseconds=recorder.calibrations,
        metrics=recorder.metrics,
        processes=recorder.processes,
        console_tail=watcher.console[-CONSOLE_TAIL_LINES:],
        page_problems=watcher.problems,
        frame_probe=watcher.frame_probe,
        trace_path=None if options.trace_path is None else str(options.trace_path),
    ).model_dump(mode='json')


# What a Chrome trace records for this probe: the timeline (tasks, frames, paints), V8 and its
# garbage collection, the compositor and the GPU
TRACE_CATEGORIES: Final = (
    'devtools.timeline',
    'disabled-by-default-devtools.timeline',
    'v8',
    'v8.execute',
    'disabled-by-default-v8.gc',
    'blink',
    'cc',
    'gpu',
)


def frame_probe_settings(*, options: ProbeOptions) -> dict[str, object] | None:
    """Return the frame-phase probe's settings for a bundle built here (None: no probe).

    Returns:
        The ``frame_probe`` entry of the bundle's boot_config.json, or None.

    """
    if not options.frame_probe:
        return None
    return {
        'measure_seconds': FRAME_PROBE_SECONDS,
        'warmup_seconds': FRAME_PROBE_WARMUP_SECONDS,
        'scene_name': options.scene or PROBE_SCENES.get(options.game),
        'time_blits': options.blit_timing,
    }


def run_probe(*, options: ProbeOptions) -> dict[str, Any]:
    """Get the page (build it, serve a folder, or take a deployed site) and probe it in Chrome.

    Returns:
        The report as a JSON-ready dict.

    Raises:
        RuntimeError: When no Chrome is found, or a probe of the frame-phase probe was asked for
            of a page that was not built here.

    """
    chrome = options.chrome or find_chrome()
    if chrome is None:
        message = 'No Chrome or Chromium found: pass --chrome'
        raise RuntimeError(message)
    if options.frame_probe and (options.site is not None or options.serve_directory is not None):
        message = '--frame-probe needs a bundle built here (not --site or --serve)'
        raise RuntimeError(message)
    with contextlib.ExitStack() as stack:
        served_url: str | None = None
        if options.site is None:
            directory = options.serve_directory
            if directory is None:
                directory = REPOSITORY_DIRECTORY / 'build' / 'browser-probe' / options.game
                write_measurement_bundle(
                    game=options.game,
                    output_directory=directory / options.game,
                    game_arguments=list(options.game_arguments),
                    probe_settings=frame_probe_settings(options=options),
                )
            served_url = stack.enter_context(served(directory=directory))
        url = page_address(options=options, served_url=served_url)
        report(f'Probing {url}')

        async def drive(devtools_port: int) -> dict[str, Any]:
            return await probe_page(devtools_port=devtools_port, options=options, url=url)

        return run_chrome(
            run=ChromeRun(
                chrome=chrome,
                url=url,
                headed=options.headed,
                timeout_seconds=options.timeout_seconds + steps_seconds(options=options),
                trace_path=options.trace_path,
                echo_console=False,
                extra_arguments=UNTHROTTLED_FLAGS,
            ),
            drive=drive,
        )


def run_arguments(*, parser: argparse.ArgumentParser) -> None:
    """Add the ``run`` sub-command's options to ``parser``."""
    parser.add_argument('game', choices=sorted(GAMES))
    where = parser.add_mutually_exclusive_group()
    where.add_argument('--site', default=None, help='a deployed site: its games are at URL/GAME/')
    where.add_argument('--serve', type=Path, default=None, help='a built folder of GAME/ bundles')
    parser.add_argument('--query', default='', help="added to the page's address, as ?opaque=1")
    parser.add_argument('--label', default='run', help='names the report: GAME-LABEL.json')
    parser.add_argument('--output', type=Path, default=None, help='the report (default: by label)')
    parser.add_argument('--seconds', type=float, default=12.0, help='seconds of each phase')
    parser.add_argument(
        '--settle', type=float, default=10.0, help='seconds after the click, before playing'
    )
    parser.add_argument(
        '--debug-panels', type=int, default=0, help='debug overlay panels to measure after play'
    )
    parser.add_argument(
        '--press-download-key', action='store_true', help='press D to download missing fonts'
    )
    parser.add_argument(
        '--no-start-keys', action='store_true', help='do not press Space and Enter to start'
    )
    parser.add_argument(
        '--input', choices=('wiggle', 'none'), default='wiggle', help='what to press'
    )
    parser.add_argument('--frame-probe', action='store_true', help='also run the frame-phase probe')
    parser.add_argument(
        '--scene', default=None, help='with the frame probe, measure this scene class only'
    )
    parser.add_argument('--blit-timing', action='store_true', help='with it, time each blit')
    parser.add_argument(
        '--screenshots', action='store_true', help='save a screenshot at the end of each phase'
    )
    parser.add_argument('--trace', type=Path, default=None, help='also save a Chrome trace here')
    parser.add_argument('--chrome', default=None, help='the Chrome or Chromium binary')
    parser.add_argument('--headed', action='store_true', help='use a visible browser window')
    parser.add_argument(
        '--timeout', type=float, default=600.0, help='seconds allowed beyond the run itself'
    )
    parser.add_argument('game_arguments', nargs='*', help='after --: the game command line')


def options_from(*, arguments: argparse.Namespace) -> ProbeOptions:
    """Return the run's options from its parsed command line.

    Returns:
        The options.

    """
    output = arguments.output or (
        REPOSITORY_DIRECTORY
        / 'build'
        / 'browser-probe'
        / f'{arguments.game}-{arguments.label}.json'
    )
    return ProbeOptions(
        game=arguments.game,
        site=arguments.site,
        serve_directory=arguments.serve,
        query=arguments.query,
        game_arguments=tuple(arguments.game_arguments),
        seconds=arguments.seconds,
        settle_seconds=arguments.settle,
        debug_panels=arguments.debug_panels,
        press_download_key=arguments.press_download_key,
        start_keys=not arguments.no_start_keys,
        input_mode=arguments.input,
        frame_probe=arguments.frame_probe,
        scene=arguments.scene,
        blit_timing=arguments.blit_timing,
        screenshots=arguments.screenshots,
        headed=arguments.headed,
        chrome=arguments.chrome,
        trace_path=arguments.trace,
        output=output,
        timeout_seconds=arguments.timeout,
    )


def command_run(*, arguments: argparse.Namespace) -> int:
    """Run a probe, write its report and print its summary.

    Returns:
        0 with a report; 1 when the probe failed.

    """
    options = options_from(arguments=arguments)
    try:
        report_data = run_probe(options=options)
    except (TimeoutError, RuntimeError, OSError) as error:
        report(f'Probe failed: {error!r}')
        return 1
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(report_data, indent=2) + '\n', encoding='utf-8')
    probe_report = ProbeReport.model_validate(report_data)
    for line in report_module.summary_lines(
        report=probe_report, threshold_milliseconds=STALL_THRESHOLD_MILLISECONDS
    ):
        report(line)
    report(f'Report: {options.output}')
    if options.trace_path is not None:
        report(f'Chrome trace: {options.trace_path} (`trace` reads it)')
    return 0


def command_read(*, arguments: argparse.Namespace) -> int:
    """Run a reading sub-command (``summary``, ``startup``, ``compare``, ``trace``).

    Returns:
        0 when every file was read; 1 when one could not be.

    """
    try:
        lines = read_command_lines(arguments=arguments)
    except (OSError, ValueError, KeyError) as error:
        report(f'Cannot read: {error}')
        return 1
    for line in lines:
        report(line)
    return 0


def read_command_lines(*, arguments: argparse.Namespace) -> list[str]:
    """Return a reading sub-command's output.

    Returns:
        The lines.

    """
    match arguments.command:
        case 'summary':
            return report_module.summary_command_lines(
                paths=arguments.paths, threshold_milliseconds=arguments.threshold
            )
        case 'startup':
            return report_module.startup_command_lines(
                paths=arguments.paths, threshold_milliseconds=arguments.threshold
            )
        case 'compare':
            return report_module.compare_command_lines(
                before=arguments.before,
                after=arguments.after,
                threshold_milliseconds=arguments.threshold,
            )
        case _:
            return report_module.trace_command_lines(
                path=arguments.path, audio_buffer_milliseconds=arguments.buffer
            )


def build_parser() -> argparse.ArgumentParser:
    """Return the command line's parser: ``run`` and the four reading sub-commands.

    Returns:
        The parser.

    """
    parser = argparse.ArgumentParser(description="Probe a game's page in Chrome.")
    commands = parser.add_subparsers(dest='command', required=True)
    run_arguments(parser=commands.add_parser('run', help='probe a game in Chrome'))
    for name, help_text in (
        ('summary', 'summarize reports: audio, frames, load'),
        ('startup', 'list the audio stalls just after the click'),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument('paths', nargs='+', type=Path, help='report files')
    compare = commands.add_parser('compare', help='two reports side by side')
    compare.add_argument('before', type=Path)
    compare.add_argument('after', type=Path)
    trace = commands.add_parser('trace', help="read a Chrome trace's main thread")
    trace.add_argument('path', type=Path, help='a trace saved by run --trace')
    trace.add_argument(
        '--buffer', type=float, default=10.7, help='the audio buffer in ms, for the frame tasks'
    )
    for name in ('summary', 'startup', 'compare'):
        commands.choices[name].add_argument(
            '--threshold',
            type=float,
            default=STALL_THRESHOLD_MILLISECONDS,
            help='an audio gap over this many ms is a stall',
        )
    commands.choices['trace'].set_defaults(threshold=STALL_THRESHOLD_MILLISECONDS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line.

    Returns:
        The exit status: 0 on success.

    """
    arguments = build_parser().parse_args(argv)
    if arguments.command == 'run':
        return command_run(arguments=arguments)
    return command_read(arguments=arguments)


if __name__ == '__main__':
    sys.exit(main())
