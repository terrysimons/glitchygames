r"""Measure a game's frames in a real browser: build it with the frame probe, run it in Chrome.

It builds the game's browser bundle (scripts/build_browser_bundle.py) with the frame-phase probe
(scripts/frame_phase_probe.py) copied in and switched on in boot_config.json, serves it on
localhost, starts Chrome (headless unless ``--headed``) with a throwaway profile, and drives it
over the DevTools protocol: it loads the page, clicks the start overlay once the game is ready,
answers the font loader's download prompt with Download when the probe says it shows, collects
the probe's report from the console, and prints a summary. Any page error ends it
(``page_problem``). scripts/check_browser_games_load.py loads every game of a built site through
the same path (``add_frame_probe``, ``served``, ``run_chrome``). ``--trace`` also records a
Chrome performance trace of the measured run (open it in DevTools' Performance panel), which
shows what happens outside Python: canvas copies, the browser's own garbage collection, frames
the compositor dropped.

The report (``--output``, default build/browser-measure/<game>/report.json) holds the probe's
whole JSON: the environment, the surface audit, the summary and one row per frame.
``measured_run`` in it says what was measured: the game, its edition (``-- --game papyrus``), the
scene class it expected (``--scene``, else the edition's scene, else the game's first), the
frame count of every scene measured, ``warnings`` and the machine's load averages (one, five and
fifteen minutes) before and after the run. A run that measured another scene than the expected
one (or, with no expectation, several scenes) prints the warnings, still writes its report and
exits 1, so a comparison never silently mixes a title screen with a level.

Usage:
    uv run python -m scripts.measure_browser_frames zombies-aint-my-neighbors
    uv run python -m scripts.measure_browser_frames zombies-aint-my-neighbors --seconds 15 \
        --trace build/browser-measure/title-trace.json -- --crt-power-on off

Headless Chrome paces animation frames itself and draws in software, so compare runs with each
other (before and after a change), not with a player's browser; ``--headed`` uses a real window.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import functools
import itertools
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Final, override

import websockets
from pydantic import BaseModel, ConfigDict

from glitchygames.process import ErrorOutput, StartOptions, start_command, stop_command
from scripts import frame_phase_probe, machine_load
from scripts.build_browser_bundle import (
    GAMES,
    PYGAME_CE_DIRECTORY,
    REPOSITORY_DIRECTORY,
    WHEEL_OUTPUT_DIRECTORY_NAME,
    BundleRequestHandler,
    bind_server,
    build_wheel,
    fetch_bundle_files,
    report,
    reusable_wheel,
    shared_pyodide_directory,
    submodule_commit,
    write_bundle,
    write_pyodide,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator, Sequence

    from websockets.asyncio.client import ClientConnection

    from scripts.machine_load import LoadAverages

# How another tool drives the page (``run_chrome``'s ``drive``): DevTools' port in, report out
type PageDriver = Callable[[int], Awaitable[dict[str, Any]]]
# Where Chrome is looked for when --chrome is not given, in order
CHROME_CANDIDATES: Final = (
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    'google-chrome',
    'google-chrome-stable',
    'chromium',
    'chromium-browser',
)
# The line Chrome writes to standard error once DevTools listens (--remote-debugging-port=0)
DEVTOOLS_LISTENING_PATTERN: Final = re.compile(r'DevTools listening on ws://[^:/]+:(?P<port>\d+)/')
# What the page's status line ends with once the game waits for the player's click
# (browser/browser_boot.py's main)
READY_TEXT: Final = ': click to play'
# The start overlay's middle in page coordinates, or null while it is hidden
OVERLAY_MIDDLE_EXPRESSION: Final = (
    "(() => { const overlay = document.getElementById('start-overlay');"
    " if (!overlay || getComputedStyle(overlay).display === 'none') return null;"
    ' const box = overlay.getBoundingClientRect();'
    ' return [box.x + box.width / 2, box.y + box.height / 2]; })()'
)
# What the trace records: the timeline (tasks, frames, paints), V8 and its garbage collection
TRACE_CATEGORIES: Final = (
    'devtools.timeline',
    'disabled-by-default-devtools.timeline',
    'disabled-by-default-devtools.timeline.frame',
    'v8',
    'v8.execute',
    'disabled-by-default-v8.gc',
    'blink',
    'cc',
    'gpu',
)
# Chrome flags that keep the page running at full speed whatever the desktop shows. A headed
# Chrome started without them, behind another window or from a process that is not the desktop's
# front app, reports the page ``visibilityState`` "hidden" and runs no animation frames at all
# (measured 2026-12-29: 0 frames in two seconds, against 241 with them), so the game never ticks
# and the run waits for its bound. They cost a headless run nothing.
UNTHROTTLED_FLAGS: Final = (
    '--disable-backgrounding-occluded-windows',
    '--disable-renderer-backgrounding',
    '--disable-background-timer-throttling',
)
# The key that answers the font loader's download prompt with Download (glitchygames/fonts/
# font_loading_screen.py: D or 1), as DevTools' Input.dispatchKeyEvent takes it: its DOM key and
# code, and the legacy keyCode Emscripten hands SDL
DOWNLOAD_KEY: Final = {'key': 'd', 'code': 'KeyD', 'windowsVirtualKeyCode': 68}
# Why the page cannot go on, for each loader screen the page's driver does not answer
# (frame_phase_probe.LOADER_SCREENS but the download prompt)
UNANSWERED_LOADER_SCREENS: Final = {
    'consent_answer': "asks for the player's yes to a fetch-only font, which it never gives here",
    'report_dismissed': 'shows the missing-fonts report: a font is still missing',
    'substitute_answer': 'shows the missing-fonts report: a font download failed',
}
# What a Python log line at ERROR level holds on the page's console (browser_boot.py's LOG_FORMAT,
# '%(name)s - %(levelname)s - %(message)s': the engine logs a game's crash so, and the page
# throws nothing)
LOGGED_ERROR_TEXT: Final = ' - ERROR - '
# After a console error, how long and how many more console lines are gathered into the failure
# (a Python traceback follows its error line, one console line each)
ERROR_DETAIL_SECONDS: Final = 2.0
# The socket timeout of the DevTools target lookup (a Chrome that accepts and never answers)
DEVTOOLS_REQUEST_SECONDS: Final = 10.0
ERROR_DETAIL_LINES: Final = 40
# The scene each game's measurement waits for by default (its first scene class)
DEFAULT_SCENES: Final = {'zombies-aint-my-neighbors': 'TitleScene'}
# The scene a game's ``--game EDITION`` runs when it plays (brave-adventurer's launcher takes the
# edition from its command line; without it the page shows the title screen)
EDITION_SCENES: Final = {
    'brave-adventurer': {
        'classic': 'BraveAdventurerScene',
        'papyrus': 'PapyrusBraveAdventurerScene',
    }
}
# The command-line option that names a game's edition (brave_adventurer_modes/launcher.py)
EDITION_OPTION: Final = '--game'
# The key of the report JSON that says what was measured and how loaded the machine was
MEASURED_RUN_KEY: Final = 'measured_run'


def find_chrome(*, candidates: Sequence[str] = CHROME_CANDIDATES) -> str | None:
    """Return the first Chrome or Chromium found: a path that exists or a name on PATH.

    Returns:
        Its path, or None when none is installed.

    """
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
        found = shutil.which(candidate)
        if found is not None:
            return found
    return None


def console_text(*, event_parameters: dict[str, Any]) -> str:
    """Return a ``Runtime.consoleAPICalled`` event's text: its arguments' values, spaced.

    Returns:
        The text (an argument without a value, such as an object, shows its description).

    """
    return ' '.join(
        str(argument.get('value', argument.get('description', '')))
        for argument in event_parameters.get('args', [])
    )


def report_from_console(*, text: str) -> dict[str, Any] | None:
    """Return the probe's report when a console line is its report line.

    Returns:
        The parsed report, or None for any other line.

    """
    if not text.startswith(frame_phase_probe.REPORT_MARKER):
        return None
    return json.loads(text[len(frame_phase_probe.REPORT_MARKER) :])


def page_problem(*, event: dict[str, Any]) -> str | None:
    """Return the page error a DevTools event reports, or None for any other event.

    A page error is an uncaught exception (``Runtime.exceptionThrown``), a browser log entry at
    error level (``Log.entryAdded``: a file it could not fetch, as offline or with a CDN down,
    names its address), a console message of type error, or a Python log line at ERROR level
    (``LOGGED_ERROR_TEXT``).

    Returns:
        What went wrong, or None.

    """
    parameters = event.get('params', {})
    match event.get('method'):
        case 'Runtime.exceptionThrown':
            details = parameters['exceptionDetails']
            return f'The page threw: {details.get("exception", {}).get("description", details)}'
        case 'Log.entryAdded' if parameters['entry'].get('level') == 'error':
            entry = parameters['entry']
            where = f' ({entry["url"]})' if entry.get('url') else ''
            return f'The page logged a {entry.get("source")} error: {entry.get("text")}{where}'
        case 'Runtime.consoleAPICalled':
            text = console_text(event_parameters=parameters)
            if parameters.get('type') == 'error' or LOGGED_ERROR_TEXT in text:
                return f'The page logged an error: {text}'
        case _:
            pass
    return None


async def problem_with_detail(*, session: DevToolsSession, problem: str) -> str:
    """Return ``problem`` with the console lines that follow it (a Python traceback's).

    Gathers for ``ERROR_DETAIL_SECONDS`` or ``ERROR_DETAIL_LINES`` lines, whichever ends first.

    Returns:
        The problem and those lines, one a line.

    """
    lines = [problem]
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(ERROR_DETAIL_SECONDS):
            while len(lines) <= ERROR_DETAIL_LINES:
                event = await session.events.get()
                if event.get('method') == 'Runtime.consoleAPICalled':
                    lines.append(console_text(event_parameters=event['params']))
    return '\n'.join(lines)


def loader_screen_from_console(*, text: str) -> str | None:
    """Return the loader screen a console line announces (the probe's ``LOADER_SCREEN_MARKER``).

    Returns:
        The screen's name, or None for any other line.

    """
    if not text.startswith(frame_phase_probe.LOADER_SCREEN_MARKER):
        return None
    return text[len(frame_phase_probe.LOADER_SCREEN_MARKER) :]


def edition_from_arguments(*, game_arguments: Sequence[str]) -> str | None:
    """Return the edition the game command line names (``--game papyrus``), or None.

    Returns:
        The edition, as ``--game EDITION`` or ``--game=EDITION`` gives it.

    """
    for position, argument in enumerate(game_arguments):
        if argument == EDITION_OPTION and position + 1 < len(game_arguments):
            return game_arguments[position + 1]
        if argument.startswith(f'{EDITION_OPTION}='):
            return argument.removeprefix(f'{EDITION_OPTION}=')
    return None


def expected_scene(*, game: str, scene: str | None, game_arguments: Sequence[str]) -> str | None:
    """Return the scene class a measurement should land in, or None when nothing says.

    ``--scene`` wins, then the game's edition (``--game papyrus``), then the game's first scene
    (``DEFAULT_SCENES``).

    Returns:
        The scene class name, or None.

    """
    if scene is not None:
        return scene
    edition = edition_from_arguments(game_arguments=game_arguments)
    edition_scene = EDITION_SCENES.get(game, {}).get(edition) if edition is not None else None
    return edition_scene or DEFAULT_SCENES.get(game)


def measured_run(
    *,
    report_data: dict[str, Any],
    game: str,
    scene: str | None,
    game_arguments: Sequence[str],
    load_averages: tuple[LoadAverages | None, LoadAverages | None],
) -> dict[str, Any]:
    """Return what the run measured and how loaded the machine was, for the report JSON.

    ``load_averages`` is the (one, five, fifteen minute) load average before the run and after,
    each None where the platform has none (Windows: scripts/machine_load.py).
    ``scenes`` counts the measured frames by scene class. ``warnings`` is empty for a run that
    measured what was asked: with an expected scene (``expected_scene``), a frame of any other
    scene is a warning; with none, frames of more than one scene are (the rows then mix scenes,
    such as a title screen and the level).

    Returns:
        The ``measured_run`` entry: game, edition, expected scene, scene frame counts, the
        warnings, and the load averages (one, five and fifteen minutes) before and after.

    """
    scenes: dict[str, int] = {}
    for row in report_data.get('rows', []):
        scenes[row['scene']] = scenes.get(row['scene'], 0) + 1
    expected = expected_scene(game=game, scene=scene, game_arguments=game_arguments)
    warnings: list[str] = []
    if expected is not None:
        warnings.extend(
            f'measured {count} frames of {name}, not the expected {expected}'
            for name, count in scenes.items()
            if name != expected
        )
        if expected not in scenes:
            warnings.append(f'no frame of the expected scene {expected} was measured')
    elif len(scenes) > 1:
        warnings.append(f'the frames mix scenes: {", ".join(sorted(scenes))}')
    return {
        'game': game,
        'edition': edition_from_arguments(game_arguments=game_arguments),
        'expected_scene': expected,
        'scenes': scenes,
        'warnings': warnings,
        'load_average_before': None if load_averages[0] is None else list(load_averages[0]),
        'load_average_after': None if load_averages[1] is None else list(load_averages[1]),
    }


def milliseconds(seconds: float) -> str:
    """Return seconds as milliseconds with three decimals (the summary's unit).

    Returns:
        The text.

    """
    return f'{seconds * 1000:.3f}'


def summary_lines(*, report_data: dict[str, Any]) -> list[str]:
    """Return the report's summary as text lines: environment, loader screens, phases, hitches.

    Returns:
        The lines.

    """
    summary = report_data['summary']
    audit: dict[str, Any] = report_data.get('surface_audit') or {}
    loader_screens: list[str] = report_data.get('loader_screens') or []
    run_facts = report_data.get(MEASURED_RUN_KEY)
    measured_text = (
        [
            (
                f'Measured: {run_facts["game"]} edition {run_facts["edition"]}, '
                f'scenes {run_facts["scenes"]}; load average before '
                f'{run_facts["load_average_before"]} after {run_facts["load_average_after"]}'
            )
        ]
        if run_facts
        else []
    )
    lines = [
        f'Environment: {report_data["environment"]}',
        *measured_text,
        f'Font loader screens answered: {", ".join(loader_screens) or "none"}',
        f'Display: {audit.get("display")}',
        *(
            f'  sprite {sprite["name"]}: dirty={sprite["dirty"]} visible={sprite["visible"]} '
            f'size={sprite["format"]["size"]} bitsize={sprite["format"]["bitsize"]} '
            f'per_pixel_alpha={sprite["format"]["per_pixel_alpha"]} '
            f'matches_display={sprite["matches_display"]}'
            for sprite in audit.get('sprites', [])
        ),
        f'Frames measured: {summary["frames"]}',
        '                         median      p95      p99      max  (ms)',
    ]
    rows = [
        ('frame', summary['frame_seconds']),
        ('interval', summary['interval_seconds']),
        *summary['phase_seconds'].items(),
        ('gc pause', summary['gc_pause_seconds']),
    ]
    lines.extend(
        f'  {name:22} '
        + ' '.join(f'{milliseconds(values[key]):>8}' for key in ('median', 'p95', 'p99', 'max'))
        for name, values in rows
    )
    lines.append(
        f'Dirty rects per frame: median {summary["rects"]["count"]["median"]}, '
        f'area median {summary["rects"]["area"]["median"]} pixels; '
        f'sprites blitted per frame: median {summary["sprites_blitted"]["median"]}'
    )
    hitches = summary['hitches']
    lines.append(f'Hitches (interval > {frame_phase_probe.HITCH_FACTOR}x median): {len(hitches)}')
    lines.extend(
        f'  game_time={hitch["game_time"]:.3f} interval={milliseconds(hitch["interval"])} '
        f'frame={milliseconds(hitch["frame"])} slowest={hitch["slowest_phase"]} '
        f'({milliseconds(hitch["slowest_phase_seconds"])}) gc={milliseconds(hitch["gc_seconds"])}'
        for hitch in hitches
    )
    return lines


class DevToolsSession:
    """One DevTools protocol connection to a page: commands answered by id, events queued."""

    def __init__(self, *, connection: ClientConnection) -> None:
        """Wrap an open connection (``run`` reads it).

        Args:
            connection: The page target's WebSocket.

        """
        self.connection = connection
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._ids = itertools.count(1)

    async def run(self) -> None:
        """Read messages until the connection closes: answers to their commands, events queued."""
        async for raw_message in self.connection:
            message = json.loads(raw_message)
            pending = self._pending.pop(message.get('id', 0), None)
            if pending is not None:
                if 'error' in message:
                    pending.set_exception(RuntimeError(f'DevTools error: {message["error"]}'))
                else:
                    pending.set_result(message.get('result', {}))
            else:
                await self.events.put(message)

    async def send(self, method: str, **parameters: object) -> dict[str, Any]:
        """Send a command and wait for its answer.

        Returns:
            The command's result.

        """
        command_id = next(self._ids)
        answer: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[command_id] = answer
        await self.connection.send(
            json.dumps({'id': command_id, 'method': method, 'params': parameters})
        )
        return await answer

    async def evaluate(self, expression: str) -> object:
        """Evaluate JavaScript in the page.

        Returns:
            Its value (by value: JSON-ready values only).

        """
        result = await self.send('Runtime.evaluate', expression=expression, returnByValue=True)
        return result.get('result', {}).get('value')


async def keep_page_running(*, session: DevToolsSession) -> None:
    """Show the page and give it focus, as a player's tab is, before the game loads.

    Chrome's ``UNTHROTTLED_FLAGS`` stop it pausing a window it thinks is hidden; this also brings
    the tab to the front and makes the page believe it is focused (no ``blur`` pause, a document
    that ``hasFocus``). Every driver that loads a game in Chrome calls it before navigating.
    """
    await session.send('Page.bringToFront')
    await session.send('Emulation.setFocusEmulationEnabled', enabled=True)


async def click_start_overlay(*, session: DevToolsSession) -> None:
    """Click the middle of the page's start overlay (a real mouse click, as a player's).

    Called once the page says the game waits for a click (``READY_TEXT`` on the console):
    browser_boot.py shows the overlay and listens for the click before it next yields to the
    page.

    Raises:
        RuntimeError: When the overlay is not showing.

    """
    middle = await session.evaluate(OVERLAY_MIDDLE_EXPRESSION)
    match middle:
        case [int() | float() as x, int() | float() as y]:
            pass
        case _:
            message = f'The start overlay is not showing (the page answered {middle!r})'
            raise RuntimeError(message)
    for event_type in ('mousePressed', 'mouseReleased'):
        await session.send(
            'Input.dispatchMouseEvent', type=event_type, x=x, y=y, button='left', clickCount=1
        )


async def answer_loader_screen(*, session: DevToolsSession, screen: str) -> None:
    """Answer the font loader's download prompt with Download, as a player presses D.

    A first visit to a game whose faces are not bundled shows the prompt before the game's
    first frame; Download fetches them (from their CDN) as a player's yes does.

    Raises:
        RuntimeError: For any other screen (``UNANSWERED_LOADER_SCREENS``): it waits for an
            answer this tool does not give, or says a font is missing.

    """
    if screen != 'download_answer':
        reason = UNANSWERED_LOADER_SCREENS.get(screen, 'is a screen this tool does not know')
        message = f'The font loader {reason} ({screen})'
        raise RuntimeError(message)
    for event_type in ('keyDown', 'keyUp'):
        await session.send('Input.dispatchKeyEvent', type=event_type, **DOWNLOAD_KEY)


async def save_trace(*, session: DevToolsSession, path: Path) -> None:
    """End the trace started at the page load and write it to ``path`` (DevTools' JSON)."""
    await session.send('Tracing.end')
    while True:
        event = await session.events.get()
        if event.get('method') == 'Tracing.tracingComplete':
            stream = event['params']['stream']
            break
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8') as trace_file:
        while True:
            chunk = await session.send('IO.read', handle=stream)
            trace_file.write(chunk.get('data', ''))
            if chunk.get('eof'):
                break
    await session.send('IO.close', handle=stream)


async def measure_page(
    *,
    devtools_port: int,
    url: str,
    trace_path: Path | None,
    echo_console: bool,
) -> dict[str, Any]:
    """Load ``url`` in Chrome's page target, start the game, and wait for the probe's report.

    The caller bounds the wait (``asyncio.timeout``).

    Returns:
        The report.

    Raises:
        RuntimeError: When Chrome has no page target.

    """
    targets = await devtools_targets_when_answered(devtools_port=devtools_port)
    page = next((target for target in targets if target.get('type') == 'page'), None)
    if page is None:
        message = 'Chrome has no page target'
        raise RuntimeError(message)
    async with websockets.connect(page['webSocketDebuggerUrl'], max_size=None) as connection:
        session = DevToolsSession(connection=connection)
        reader = asyncio.create_task(session.run())
        try:
            await session.send('Runtime.enable')
            await session.send('Page.enable')
            await session.send('Log.enable')
            await keep_page_running(session=session)
            if trace_path is not None:
                await session.send(
                    'Tracing.start',
                    transferMode='ReturnAsStream',
                    traceConfig={'includedCategories': list(TRACE_CATEGORIES)},
                )
            await session.send('Page.navigate', url=url)
            report_data = await run_until_report(session=session, echo_console=echo_console)
            if trace_path is not None:
                await save_trace(session=session, path=trace_path)
            return report_data
        finally:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader


def devtools_targets(*, devtools_port: int) -> list[dict[str, Any]]:
    """Return Chrome's DevTools targets (its tabs and workers), from its local HTTP endpoint.

    Returns:
        The targets.

    """
    url = f'http://127.0.0.1:{devtools_port}/json/list'
    with urllib.request.urlopen(url, timeout=DEVTOOLS_REQUEST_SECONDS) as response:
        return json.loads(response.read())


async def run_until_report(
    *,
    session: DevToolsSession,
    echo_console: bool,
    on_start_click: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Read page events: click the start overlay when the game is ready, return the report.

    The font loader's download prompt, when the probe announces it, is answered with Download
    (``answer_loader_screen``).

    Args:
        session: The page's DevTools session.
        echo_console: Whether the page's console lines are printed as they come.
        on_start_click: Called once the start overlay has been clicked (the sprite cache
            measurement times a visit's loading from it).

    Returns:
        The report.

    Raises:
        RuntimeError: When the page reports an error first (``page_problem``), or the font
            loader shows a screen this tool does not answer.

    """
    while True:
        event = await session.events.get()
        method = event.get('method')
        problem = page_problem(event=event)
        if problem is not None:
            raise RuntimeError(await problem_with_detail(session=session, problem=problem))
        if method != 'Runtime.consoleAPICalled':
            continue
        text = console_text(event_parameters=event['params'])
        report_data = report_from_console(text=text)
        if report_data is not None:
            return report_data
        if echo_console:
            report(f'console: {text[:300]}')
        if text.endswith(READY_TEXT):
            await click_start_overlay(session=session)
            if on_start_click is not None:
                on_start_click()
        screen = loader_screen_from_console(text=text)
        if screen is not None:
            await answer_loader_screen(session=session, screen=screen)


def chrome_command(
    *,
    chrome: str,
    profile_directory: Path,
    headed: bool,
    in_container: bool = False,
    blocked_hosts: Sequence[str] = (),
) -> list[str]:
    """Return Chrome's command line: its own profile, DevTools on a port it picks, a blank page.

    Audio may start without a click (the measurement clicks anyway, as a player does).
    ``in_container=True`` (the load check in CircleCI's Docker image) adds ``--no-sandbox``, as
    Chrome's sandbox needs user namespaces a container run as a non-root user usually lacks, and
    ``--disable-dev-shm-usage``, as Docker gives /dev/shm 64 MB, which a WebAssembly tab can fill.
    Each of ``blocked_hosts`` (the load check's ``BLOCKED_HOSTS``: pyscript.net, cdn.jsdelivr.net,
    the package index) cannot be resolved by the page, so a request to it fails at once
    (``--host-resolver-rules``): the load check's proof that a page needs nothing from a host it
    no longer uses.

    Returns:
        The command.

    """
    return [
        chrome,
        *([] if headed else ['--headless=new']),
        *(['--no-sandbox', '--disable-dev-shm-usage'] if in_container else []),
        *(
            [
                '--host-resolver-rules='
                + ', '.join(f'MAP {host} ~NOTFOUND' for host in blocked_hosts)
            ]
            if blocked_hosts
            else []
        ),
        *UNTHROTTLED_FLAGS,
        '--remote-debugging-port=0',
        f'--user-data-dir={profile_directory}',
        '--no-first-run',
        '--no-default-browser-check',
        '--autoplay-policy=no-user-gesture-required',
        '--window-size=1024,768',
        'about:blank',
    ]


def devtools_port_from_line(*, line: str) -> int | None:
    """Return the port in Chrome's ``DevTools listening on ws://127.0.0.1:PORT/...`` line.

    Returns:
        The port, or None for any other line.

    """
    found = DEVTOOLS_LISTENING_PATTERN.search(line)
    return None if found is None else int(found.group('port'))


def read_devtools_port(*, chrome_errors: IO[str]) -> int:
    """Read Chrome's standard error until it says where DevTools listens; keep draining it.

    Chrome's standard error is a pipe: once the port is found, a daemon thread keeps reading
    it, so Chrome never blocks on a full pipe.

    Returns:
        The port.

    Raises:
        RuntimeError: When Chrome exits (its standard error ends) before saying.

    """
    for line in chrome_errors:
        port = devtools_port_from_line(line=line)
        if port is not None:
            threading.Thread(target=chrome_errors.read, daemon=True).start()
            return port
    message = 'Chrome exited before its DevTools listened'
    raise RuntimeError(message)


def resolve_wheel() -> Path:
    """Return the pygame-ce wheel for the submodule's commit, building it when none is current.

    Returns:
        The wheel's path.

    """
    commit = submodule_commit(pygame_ce_directory=PYGAME_CE_DIRECTORY)
    wheel = reusable_wheel(
        wheel_directory=PYGAME_CE_DIRECTORY / WHEEL_OUTPUT_DIRECTORY_NAME, commit=commit
    )
    if wheel is None:
        report(f'Building the pygame-ce wheel for {commit[:9]} (several minutes the first time)')
        wheel = build_wheel(pygame_ce_directory=PYGAME_CE_DIRECTORY)
    return wheel


def write_measurement_bundle(
    *,
    game: str,
    output_directory: Path,
    game_arguments: list[str],
    probe_settings: dict[str, object] | None,
) -> None:
    """Write the game's bundle with the probe beside boot.py and switched on in its config.

    The Pyodide every game shares is written beside the bundle (``pyodide/``), so serve the
    folder holding both. ``probe_settings=None`` writes the bundle without the probe, as a player
    gets it (scripts/browser_probe.py measures audio and main-thread load that way: the probe's
    own timing would be part of what it measures).
    """
    fetched = fetch_bundle_files()
    write_pyodide(
        directory=shared_pyodide_directory(bundle_directory=output_directory), fetched=fetched
    )
    write_bundle(
        game=game,
        output_directory=output_directory,
        wheel_path=resolve_wheel(),
        fetched=fetched,
        arguments=game_arguments,
    )
    if probe_settings is not None:
        add_frame_probe(bundle_directory=output_directory, probe_settings=probe_settings)


def add_frame_probe(*, bundle_directory: Path, probe_settings: dict[str, object]) -> None:
    """Copy the probe into a built game bundle and switch it on in its boot_config.json.

    Used by this measurement and by the load check (scripts/check_browser_games_load.py), which
    adds it to each game of a built site.

    Args:
        bundle_directory: One game's bundle (``write_bundle``'s output).
        probe_settings: The probe's ``frame_probe`` settings (``install_in_browser`` reads them).

    """
    shutil.copy2(Path(frame_phase_probe.__file__), bundle_directory / 'frame_phase_probe.py')
    config_path = bundle_directory / 'boot_config.json'
    config = json.loads(config_path.read_text(encoding='utf-8'))
    config['frame_probe'] = probe_settings
    config_path.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    add_probe_to_pyscript_files(pyscript_path=bundle_directory / 'pyscript.toml')


def add_probe_to_pyscript_files(*, pyscript_path: Path) -> None:
    """List the probe in pyscript.toml's ``[files]``, so PyScript fetches it beside boot.py.

    Raises:
        RuntimeError: When pyscript.toml has no ``[files]`` table (the bundle's format changed).

    """
    text = pyscript_path.read_text(encoding='utf-8')
    marker = '[files]\n'
    if marker not in text:
        message = f'{pyscript_path} has no [files] table to add the probe to'
        raise RuntimeError(message)
    entry = '"./frame_phase_probe.py" = "./frame_phase_probe.py"\n'
    pyscript_path.write_text(text.replace(marker, marker + entry, 1), encoding='utf-8')


class QuietBundleRequestHandler(BundleRequestHandler):
    """The bundle's handler without its access log; errors are still logged.

    One line per file fetched buried a run's own lines (a load check of every game: about 120).
    """

    @override
    def log_request(self, code: int | str = '-', size: int | str = '-') -> None:
        """Log nothing for a request that was answered (``log_error`` still logs)."""
        del code, size


@contextlib.contextmanager
def served(*, directory: Path) -> Generator[str]:
    """Serve a built bundle or site on a free localhost port while the block runs.

    Yields:
        Its address (``http://127.0.0.1:PORT/``).

    """
    server = bind_server(directory=directory, port=0, handler_class=QuietBundleRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_address[1]}/'
    report(f'Serving {directory} at {url}')
    try:
        yield url
    finally:
        server.shutdown()
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    """Build, serve and measure; print the summary and write the report.

    Returns:
        0 with a report; 1 when Chrome is missing, the measurement failed, or it landed in an
        unexpected scene (the report is still written, its ``measured_run`` says which).

    """
    parser = argparse.ArgumentParser(description="Measure a game's frames in Chrome.")
    parser.add_argument('game', choices=sorted(GAMES))
    parser.add_argument('--seconds', type=float, default=10.0, help='how long to measure')
    parser.add_argument('--warmup', type=float, default=2.0, help='scene seconds before measuring')
    parser.add_argument(
        '--scene', default=None, help="measure only this scene class (default: the game's first)"
    )
    parser.add_argument('--output', type=Path, default=None, help='the report JSON')
    parser.add_argument('--trace', type=Path, default=None, help='also save a Chrome trace here')
    parser.add_argument('--chrome', default=None, help='the Chrome or Chromium binary')
    parser.add_argument('--headed', action='store_true', help='use a visible browser window')
    parser.add_argument(
        '--timeout', type=float, default=240.0, help='seconds for the page to load and report'
    )
    parser.add_argument('--echo-console', action='store_true', help="print the page's console")
    parser.add_argument('game_arguments', nargs='*', help='after --: the game command line')
    arguments = parser.parse_args(argv)
    chrome = arguments.chrome or find_chrome()
    if chrome is None:
        report('No Chrome or Chromium found: pass --chrome')
        return 1
    measure_directory = REPOSITORY_DIRECTORY / 'build' / 'browser-measure' / arguments.game
    output_path = arguments.output or measure_directory / 'report.json'
    bundle_directory = measure_directory / 'site'
    write_measurement_bundle(
        game=arguments.game,
        output_directory=bundle_directory,
        game_arguments=arguments.game_arguments,
        probe_settings={
            'measure_seconds': arguments.seconds,
            'warmup_seconds': arguments.warmup,
            'scene_name': arguments.scene or DEFAULT_SCENES.get(arguments.game),
        },
    )
    load_average_before = machine_load.load_averages()
    try:
        with served(directory=measure_directory) as served_url:
            url = f'{served_url}{bundle_directory.name}/'
            report_data = run_chrome(
                run=ChromeRun(
                    chrome=chrome,
                    url=url,
                    headed=arguments.headed,
                    timeout_seconds=arguments.timeout,
                    trace_path=arguments.trace,
                    echo_console=arguments.echo_console,
                )
            )
    except (TimeoutError, RuntimeError) as error:
        report(f'Measurement failed: {error!r}')
        return 1
    run_facts = measured_run(
        report_data=report_data,
        game=arguments.game,
        scene=arguments.scene,
        game_arguments=arguments.game_arguments,
        load_averages=(load_average_before, machine_load.load_averages()),
    )
    report_data[MEASURED_RUN_KEY] = run_facts
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report_data, indent=2) + '\n', encoding='utf-8')
    for line in summary_lines(report_data=report_data):
        report(line)
    report(f'Report: {output_path}')
    if arguments.trace is not None:
        report(f'Chrome trace: {arguments.trace} (DevTools > Performance > Load profile)')
    for warning in run_facts['warnings']:
        report(f'WARNING: {warning}')
    return 1 if run_facts['warnings'] else 0


class ChromeRun(BaseModel):
    """One measurement in Chrome: the browser, the page, and how to watch it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # The Chrome or Chromium binary
    chrome: str
    # The served bundle's page
    url: str
    # True for a visible window; False runs headless
    headed: bool
    # The bound on starting Chrome, loading the page and the probe's report, in seconds
    timeout_seconds: float
    # Where to save a Chrome performance trace of the run (None: no trace)
    trace_path: Path | None
    # Whether the page's console lines are printed as they come
    echo_console: bool
    # True starts Chrome as a Docker container needs it (chrome_command): no sandbox, no /dev/shm
    in_container: bool = False
    # Hosts the page cannot reach (chrome_command): the load check blocks the ones it must not use
    blocked_hosts: tuple[str, ...] = ()
    # More Chrome flags (scripts/browser_probe.py's: keep a visible window's page unthrottled)
    extra_arguments: tuple[str, ...] = ()


def run_chrome(*, run: ChromeRun, drive: PageDriver | None = None) -> dict[str, Any]:
    """Start Chrome with a throwaway profile, measure the page, and stop Chrome's whole group.

    ``drive`` replaces the frame measurement with another way to drive the page (it takes
    DevTools' port and returns the run's report): scripts/browser_probe.py's.

    Returns:
        The probe's report.

    Raises:
        RuntimeError: When Chrome starts without a standard error pipe.

    """
    with (
        tempfile.TemporaryDirectory(prefix='measure-browser-chrome-') as profile,
        Path(os.devnull).open('w', encoding='utf-8') as discarded,
    ):
        # Chrome, with the arguments built here (no shell), in a group of its own so
        # stop_command ends its helper processes with it, and closes the pipe of its standard
        # error (where it prints its DevTools address) once it is reaped. It ends with this
        # process however that ends: nothing else would end it
        chrome_process = start_command(
            command=[
                *chrome_command(
                    chrome=run.chrome,
                    profile_directory=Path(profile),
                    headed=run.headed,
                    in_container=run.in_container,
                    blocked_hosts=run.blocked_hosts,
                ),
                # Chrome reads a switch wherever it stands on its command line
                *run.extra_arguments,
            ],
            environment=os.environ,
            output=discarded,
            errors=ErrorOutput.PIPED,
            options=StartOptions(ends_with_this_process=True),
        )
        try:
            if chrome_process.stderr is None:  # pragma: no cover - errors=PIPED always gives one
                message = 'Chrome was started without a standard error pipe'
                raise RuntimeError(message)
            return asyncio.run(
                measure_with_chrome(chrome_errors=chrome_process.stderr, run=run, drive=drive)
            )
        finally:
            stop_command(process=chrome_process)


async def in_daemon_thread[Result](function: Callable[[], Result]) -> Result:
    """Run a blocking ``function`` in a daemon thread of its own, and wait for it cancellably.

    Not asyncio's default executor: when the caller's bound ends the wait, ``asyncio.run`` would
    otherwise wait up to ``THREAD_JOIN_TIMEOUT`` (300 s) for the blocked call before Chrome could
    be stopped. The thread ends once Chrome is stopped (its pipe or connection closes).

    Returns:
        What ``function`` returned.

    """
    loop = asyncio.get_running_loop()
    answer: asyncio.Future[Result] = loop.create_future()

    def answer_result(result: Result) -> None:
        if not answer.done():  # done: the wait was given up (the bound ended)
            answer.set_result(result)

    def answer_error(error: BaseException) -> None:
        if not answer.done():
            answer.set_exception(error)

    def run() -> None:
        try:
            settle = functools.partial(answer_result, function())
        except (RuntimeError, OSError, ValueError) as error:  # the waiting coroutine raises it
            settle = functools.partial(answer_error, error)
        with contextlib.suppress(RuntimeError):  # the loop closed: nobody waits any more
            loop.call_soon_threadsafe(settle)

    threading.Thread(target=run, daemon=True).start()
    return await answer


async def devtools_port_when_listening(*, chrome_errors: IO[str]) -> int:
    """Wait for Chrome to say where its DevTools listen (``read_devtools_port``), cancellably.

    Returns:
        The port.

    """
    return await in_daemon_thread(
        functools.partial(read_devtools_port, chrome_errors=chrome_errors)
    )


async def devtools_targets_when_answered(*, devtools_port: int) -> list[dict[str, Any]]:
    """Ask Chrome for its DevTools targets (``devtools_targets``), cancellably.

    Returns:
        The targets.

    """
    return await in_daemon_thread(functools.partial(devtools_targets, devtools_port=devtools_port))


async def measure_with_chrome(
    *, chrome_errors: IO[str], run: ChromeRun, drive: PageDriver | None = None
) -> dict[str, Any]:
    """Wait for Chrome's DevTools, then measure the page, all within ``run.timeout_seconds``.

    ``drive`` (None: ``measure_page``) is given DevTools' port and returns the report.

    Returns:
        The probe's report.

    """
    async with asyncio.timeout(run.timeout_seconds):
        devtools_port = await devtools_port_when_listening(chrome_errors=chrome_errors)
        if drive is not None:
            return await drive(devtools_port)
        return await measure_page(
            devtools_port=devtools_port,
            url=run.url,
            trace_path=run.trace_path,
            echo_console=run.echo_console,
        )


if __name__ == '__main__':
    sys.exit(main())
