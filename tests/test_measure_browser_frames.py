"""The browser frame measurement's own parts (scripts/measure_browser_frames.py).

The measurement itself needs Chrome and the pygame-ce WebAssembly wheel, so it runs by hand
(``uv run python -m scripts.measure_browser_frames <game>``); these test what it parses and
writes.
"""

from __future__ import annotations

import asyncio
import asyncio.constants
import contextlib
import io
import json
import socket
import sys
import threading
from typing import TYPE_CHECKING, Any

import httpx2
import pygame
import pytest
from scripts import measure_browser_frames, measure_browser_sprite_cache
from scripts.build_browser_bundle import boot_config, pyscript_config
from scripts.frame_phase_probe import LOADER_SCREEN_MARKER, LOADER_SCREENS, REPORT_MARKER
from scripts.measure_browser_frames import (
    DOWNLOAD_KEY,
    ERROR_DETAIL_LINES,
    READY_TEXT,
    UNANSWERED_LOADER_SCREENS,
    DevToolsSession,
    add_frame_probe,
    add_probe_to_pyscript_files,
    answer_loader_screen,
    chrome_command,
    console_text,
    devtools_port_from_line,
    edition_from_arguments,
    expected_scene,
    find_chrome,
    loader_screen_from_console,
    measured_run,
    page_problem,
    problem_with_detail,
    read_devtools_port,
    report_from_console,
    run_until_report,
    served,
    summary_lines,
)
from scripts.measure_browser_sprite_cache import (
    VARIANTS,
    largest_gaps,
    load_seconds,
    measure_visit,
    medians,
    visit_figures,
)
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.fonts.font_loading_screen import DOWNLOAD_CHOICE_KEYS
from tests.connected_child import PLAIN_PYTHON, connected_child, running_program

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


class TestDevToolsPort:
    """Where Chrome's DevTools listen, from its standard error."""

    def test_the_listening_line_gives_the_port(self):
        line = 'DevTools listening on ws://127.0.0.1:53817/devtools/browser/0b7c-uuid\n'

        assert devtools_port_from_line(line=line) == 53817

    def test_other_lines_give_none(self):
        assert devtools_port_from_line(line='[1120/0912:ERROR:gpu_init.cc] something\n') is None

    def test_reading_standard_error_skips_to_the_listening_line(self):
        errors = io.StringIO(
            'warning one\nDevTools listening on ws://127.0.0.1:9222/devtools/browser/x\nlater\n'
        )

        assert read_devtools_port(chrome_errors=errors) == 9222

    def test_chrome_ending_before_listening_is_an_error(self):
        with pytest.raises(RuntimeError, match='exited before'):
            read_devtools_port(chrome_errors=io.StringIO('crash\n'))


class TestConsole:
    """The page's console lines: their text, the report line and the ready line."""

    def test_console_text_joins_values_and_descriptions(self):
        parameters = {'args': [{'type': 'string', 'value': 'a'}, {'description': 'Object'}]}

        assert console_text(event_parameters=parameters) == 'a Object'

    def test_the_report_line_parses(self):
        assert report_from_console(text=REPORT_MARKER + '{"summary": {"frames": 3}}') == {
            'summary': {'frames': 3}
        }

    def test_any_other_line_is_not_a_report(self):
        assert report_from_console(text='game.browser - INFO - Loading') is None

    def test_the_ready_text_is_what_boot_py_says_before_the_click(self):
        """boot.py's status: f'{config["title"]}: click to play' (browser/browser_boot.py, main)."""
        boot_source = (
            measure_browser_frames.REPOSITORY_DIRECTORY / 'browser' / 'browser_boot.py'
        ).read_text(encoding='utf-8')

        assert f'set_status(f\'{{config["title"]}}{READY_TEXT}\')' in boot_source


class TestBundle:
    """The measurement bundle's additions to the browser bundle."""

    def test_the_probe_joins_pyscripts_files(self, tmp_path: Path):
        pyscript_path = tmp_path / 'pyscript.toml'
        pyscript_path.write_text(pyscript_config(wheel_name='pygame.whl'), encoding='utf-8')

        add_probe_to_pyscript_files(pyscript_path=pyscript_path)

        text = pyscript_path.read_text(encoding='utf-8')
        assert '"./frame_phase_probe.py" = "./frame_phase_probe.py"' in text
        assert text.count('[files]') == 1

    def test_a_pyscript_toml_without_files_is_refused(self, tmp_path: Path):
        pyscript_path = tmp_path / 'pyscript.toml'
        pyscript_path.write_text('packages = []\n', encoding='utf-8')

        with pytest.raises(RuntimeError, match=r'no \[files\] table'):
            add_probe_to_pyscript_files(pyscript_path=pyscript_path)


class TestMeasurementBundle:
    """The measured bundle is written as a site's game is: with the shared Pyodide beside it."""

    def test_the_bundle_and_the_pyodide_it_names_are_written_side_by_side(self, tmp_path, mocker):
        events: list[tuple[str, Path]] = []
        fetched = mocker.Mock()
        mocker.patch.object(measure_browser_frames, 'fetch_bundle_files', return_value=fetched)
        mocker.patch.object(
            measure_browser_frames, 'resolve_wheel', return_value=tmp_path / 'x.whl'
        )
        mocker.patch.object(
            measure_browser_frames,
            'write_pyodide',
            side_effect=lambda **arguments: events.append(('pyodide', arguments['directory'])),
        )
        mocker.patch.object(
            measure_browser_frames,
            'write_bundle',
            side_effect=lambda **arguments: events.append((
                'bundle',
                arguments['output_directory'],
            )),
        )
        mocker.patch.object(measure_browser_frames, 'add_frame_probe')

        measure_browser_frames.write_measurement_bundle(
            game='paddleslap',
            output_directory=tmp_path / 'site',
            game_arguments=[],
            probe_settings={},
        )

        assert events == [('pyodide', tmp_path / 'pyodide'), ('bundle', tmp_path / 'site')]

    def test_without_probe_settings_the_bundle_is_a_players(self, tmp_path, mocker):
        """scripts/browser_probe.py measures the page as a player gets it: no probe in it."""
        mocker.patch.object(measure_browser_frames, 'fetch_bundle_files')
        mocker.patch.object(
            measure_browser_frames, 'resolve_wheel', return_value=tmp_path / 'x.whl'
        )
        mocker.patch.object(measure_browser_frames, 'write_pyodide')
        mocker.patch.object(measure_browser_frames, 'write_bundle')
        add_probe = mocker.patch.object(measure_browser_frames, 'add_frame_probe')

        measure_browser_frames.write_measurement_bundle(
            game='paddleslap',
            output_directory=tmp_path / 'site',
            game_arguments=[],
            probe_settings=None,
        )

        add_probe.assert_not_called()


class TestFrameProbeInABuiltBundle:
    """add_frame_probe: the probe beside boot.py, switched on, and fetched by PyScript."""

    def test_the_probe_is_copied_switched_on_and_listed(self, tmp_path: Path):
        (tmp_path / 'pyscript.toml').write_text(
            pyscript_config(wheel_name='pygame.whl'), encoding='utf-8'
        )
        (tmp_path / 'boot_config.json').write_text(
            json.dumps(boot_config(game='paddleslap', arguments=[], font_download_wheels=[])),
            encoding='utf-8',
        )
        settings: dict[str, object] = {
            'measure_seconds': 0.0,
            'warmup_seconds': 0.0,
            'scene_name': None,
        }

        add_frame_probe(bundle_directory=tmp_path, probe_settings=settings)

        config = json.loads((tmp_path / 'boot_config.json').read_text(encoding='utf-8'))
        assert config['frame_probe'] == settings
        assert config['game'] == 'paddleslap'
        assert (tmp_path / 'frame_phase_probe.py').read_bytes() == (
            measure_browser_frames.REPOSITORY_DIRECTORY / 'scripts' / 'frame_phase_probe.py'
        ).read_bytes()
        assert '"./frame_phase_probe.py"' in (tmp_path / 'pyscript.toml').read_text(
            encoding='utf-8'
        )


def test_served_logs_no_request_but_keeps_errors(tmp_path: Path, capsys):
    """The access log stays out of the output (a load check's 119 GETs); errors stay."""
    (tmp_path / 'page.txt').write_text('the page', encoding='utf-8')

    with served(directory=tmp_path) as url, httpx2.Client() as client:
        client.get(f'{url}page.txt')
        client.get(f'{url}missing.txt')

    errors = capsys.readouterr().err
    assert 'GET /page.txt' not in errors
    assert '404' in errors


class SilentChromeErrors(io.StringIO):
    """A Chrome standard error that says nothing until released, then ends (a hung Chrome)."""

    def __init__(self) -> None:
        """Start held."""
        super().__init__()
        self.released = threading.Event()

    def __next__(self) -> str:
        """Wait for the release, then end, as the pipe of a Chrome stopped by then does.

        Raises:
            StopIteration: Once released.

        """
        self.released.wait()
        raise StopIteration


def test_a_chrome_that_never_says_where_devtools_listen_ends_at_the_bound(mocker):
    """The wait for Chrome's DevTools line holds the run's bound, with no thread left to join.

    Before, the read ran in asyncio's default executor: at the bound, asyncio.run waited up to
    THREAD_JOIN_TIMEOUT (300 s) for the blocked read, warning, before Chrome could be stopped.
    """
    mocker.patch.object(asyncio.constants, 'THREAD_JOIN_TIMEOUT', 0.01)
    chrome_errors = SilentChromeErrors()
    run = measure_browser_frames.ChromeRun(
        chrome='chrome',
        url='',
        headed=False,
        timeout_seconds=0.0,
        trace_path=None,
        echo_console=False,
    )
    try:
        with pytest.raises(TimeoutError):
            asyncio.run(
                measure_browser_frames.measure_with_chrome(chrome_errors=chrome_errors, run=run)
            )
    finally:
        chrome_errors.released.set()


class UnansweringDevToolsServer:
    """A localhost listener that accepts a connection and never answers (a hung DevTools)."""

    def __init__(self) -> None:
        """Listen on a free port; ``release`` ends every held connection."""
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()
        self.port: int = self.listener.getsockname()[1]
        self.released = threading.Event()
        self.thread = threading.Thread(target=self.accept_and_hold, daemon=True)
        self.thread.start()

    def accept_and_hold(self) -> None:
        """Accept one connection, say nothing, and hold it until released."""
        try:
            connection, _address = self.listener.accept()
        except OSError:  # released before anyone connected: the listener was closed
            return
        self.released.wait()
        connection.close()

    def release(self) -> None:
        """End the held connection and the listener."""
        self.released.set()
        self.listener.close()
        self.thread.join()


def test_a_chrome_that_never_answers_its_target_list_ends_at_the_bound(mocker):
    """The DevTools target lookup holds the run's bound, with no executor thread left to join.

    Before, the lookup ran in asyncio's default executor: at the bound, asyncio.run waited up to
    THREAD_JOIN_TIMEOUT (300 s) for the blocked HTTP read, warning, before Chrome could be stopped.
    """
    mocker.patch.object(asyncio.constants, 'THREAD_JOIN_TIMEOUT', 0.01)
    server = UnansweringDevToolsServer()

    async def lookup_until_the_bound() -> None:
        async with asyncio.timeout(0):
            await measure_browser_frames.measure_page(
                devtools_port=server.port, url='', trace_path=None, echo_console=False
            )

    try:
        with pytest.raises(TimeoutError):
            asyncio.run(lookup_until_the_bound())
    finally:
        server.release()


def test_devtools_targets_gives_up_on_a_chrome_that_never_answers(mocker):
    """The HTTP read has its own socket timeout, so the lookup's thread ends without Chrome."""
    mocker.patch.object(measure_browser_frames, 'DEVTOOLS_REQUEST_SECONDS', 0.05)
    server = UnansweringDevToolsServer()
    try:
        with pytest.raises(OSError, match='timed out'):
            measure_browser_frames.devtools_targets(devtools_port=server.port)
    finally:
        server.release()


def test_served_serves_the_directory_until_the_block_ends(tmp_path: Path):
    """The block gets a localhost server's address for the directory, closed afterwards."""
    (tmp_path / 'page.txt').write_text('the page', encoding='utf-8')

    with served(directory=tmp_path) as url, httpx2.Client() as client:
        served_text = client.get(f'{url}page.txt').text

    assert url.startswith('http://127.0.0.1:')
    assert served_text == 'the page'
    with httpx2.Client() as client, pytest.raises(httpx2.ConnectError):
        client.get(f'{url}page.txt')


def console_event(text: str, *, console_type: str = 'log') -> dict[str, Any]:
    """Return a ``Runtime.consoleAPICalled`` event as DevTools sends one: a string argument.

    Returns:
        The event.

    """
    return {
        'method': 'Runtime.consoleAPICalled',
        'params': {'type': console_type, 'args': [{'type': 'string', 'value': text}]},
    }


def log_entry_event(*, level: str, source: str, text: str, url: str = '') -> dict[str, Any]:
    """Return a ``Log.entryAdded`` event as DevTools sends one (``url`` only when given).

    Returns:
        The event.

    """
    entry = {'source': source, 'level': level, 'text': text, 'timestamp': 1.0}
    if url:
        entry['url'] = url
    return {'method': 'Log.entryAdded', 'params': {'entry': entry}}


class TestPageProblems:
    """page_problem: which DevTools events are page errors (seen in Chrome 159, 2026-12-19)."""

    def test_an_uncaught_exception_is_one(self):
        event = {
            'method': 'Runtime.exceptionThrown',
            'params': {'exceptionDetails': {'exception': {'description': 'TypeError: x'}}},
        }

        assert page_problem(event=event) == 'The page threw: TypeError: x'

    def test_a_file_the_page_could_not_fetch_is_one_naming_its_address(self):
        """Offline, or a CDN down: Chrome logs each failed fetch, and the page throws nothing."""
        event = log_entry_event(
            level='error',
            source='network',
            text='Failed to load resource: net::ERR_NAME_NOT_RESOLVED',
            url='https://pyscript.net/releases/2026.7.3/core.js',
        )

        assert page_problem(event=event) == (
            'The page logged a network error: Failed to load resource: '
            'net::ERR_NAME_NOT_RESOLVED (https://pyscript.net/releases/2026.7.3/core.js)'
        )

    def test_an_error_entry_without_an_address_is_one(self):
        event = log_entry_event(level='error', source='javascript', text='broken')

        assert page_problem(event=event) == 'The page logged a javascript error: broken'

    def test_a_warning_entry_is_not_one(self):
        """Every game logs ScriptProcessorNode's deprecation warning (Pyodide's audio)."""
        event = log_entry_event(
            level='warning', source='deprecation', text='The ScriptProcessorNode is deprecated.'
        )

        assert page_problem(event=event) is None

    def test_a_console_error_is_one(self):
        event = console_event('Uncaught (in promise)', console_type='error')

        assert page_problem(event=event) == 'The page logged an error: Uncaught (in promise)'

    def test_a_python_error_log_line_is_one(self):
        """The engine logs a crashed game's error to standard output: a plain console line."""
        line = "game.engine - ERROR - Runtime error during game execution @ scene 'None'"

        assert page_problem(event=console_event(line)) == f'The page logged an error: {line}'

    def test_other_console_lines_are_not(self):
        """The options block every start logs is at CRITICAL, and is no error."""
        for line in (
            'game.engine - CRITICAL - Options for Paddle Slap (secrets redacted):',
            'game.browser - INFO - Loading Paddle Slap...',
        ):
            assert page_problem(event=console_event(line)) is None

    def test_other_events_are_not(self):
        assert page_problem(event={'method': 'Page.loadEventFired', 'params': {}}) is None


class StandInSession(DevToolsSession):
    """A DevTools session over queued events: what it was sent, and the overlay's middle."""

    def __init__(self, *, events: list[dict[str, Any]]) -> None:
        """Queue the events the page sends, in order."""
        self.events = asyncio.Queue()
        for event in events:
            self.events.put_nowait(event)
        self.sent: list[tuple[str, dict[str, object]]] = []

    async def send(self, method: str, **parameters: object) -> dict[str, Any]:
        """Record the command; DevTools answers input commands with an empty result.

        Returns:
            An empty result.

        """
        self.sent.append((method, parameters))
        return {}

    async def evaluate(self, expression: str) -> object:
        """Answer the overlay's middle (OVERLAY_MIDDLE_EXPRESSION), as a showing overlay does.

        Returns:
            Its middle.

        """
        del expression
        return [512.0, 300.0]


class TestErrorDetail:
    """problem_with_detail: the console lines after an error (a Python traceback) join it."""

    def test_the_following_console_lines_join_the_problem(self, mocker):
        mocker.patch.object(measure_browser_frames, 'ERROR_DETAIL_SECONDS', 0.0)
        session = StandInSession(
            events=[
                console_event('Traceback (most recent call last):'),
                {'method': 'Page.frameNavigated', 'params': {}},
                console_event('RuntimeError: planted'),
            ]
        )

        detail = asyncio.run(problem_with_detail(session=session, problem='The page broke'))

        assert detail == 'The page broke\nTraceback (most recent call last):\nRuntimeError: planted'

    def test_the_lines_are_capped(self):
        session = StandInSession(
            events=[console_event(f'line {index}') for index in range(ERROR_DETAIL_LINES + 5)]
        )

        detail = asyncio.run(problem_with_detail(session=session, problem='The page broke'))

        lines = detail.splitlines()
        assert lines[0] == 'The page broke'
        assert lines[1:] == [f'line {index}' for index in range(ERROR_DETAIL_LINES)]


class TestLoaderScreens:
    """The font loader's waiting screens, as the probe announces them, and their answers."""

    def test_an_announcement_names_its_screen(self):
        assert loader_screen_from_console(text=f'{LOADER_SCREEN_MARKER}download_answer') == (
            'download_answer'
        )

    def test_other_lines_announce_nothing(self):
        assert loader_screen_from_console(text='game.browser - INFO - Loading') is None

    def test_the_download_prompt_is_answered_with_a_press_and_release_of_d(self):
        session = StandInSession(events=[])

        asyncio.run(answer_loader_screen(session=session, screen='download_answer'))

        assert session.sent == [
            ('Input.dispatchKeyEvent', {'type': 'keyDown', **DOWNLOAD_KEY}),
            ('Input.dispatchKeyEvent', {'type': 'keyUp', **DOWNLOAD_KEY}),
        ]

    def test_the_download_key_is_one_the_prompt_answers_download_to(self):
        """loading_screen.DOWNLOAD_CHOICE_KEYS: D (by its key code, as Emscripten gives SDL)."""
        assert DOWNLOAD_KEY['key'] == pygame.key.name(pygame.K_d)
        assert DOWNLOAD_CHOICE_KEYS[pygame.K_d] == 'download'
        assert DOWNLOAD_KEY['windowsVirtualKeyCode'] == ord('D')

    @pytest.mark.parametrize('screen', sorted(UNANSWERED_LOADER_SCREENS))
    def test_every_other_screen_fails_naming_why(self, screen: str):
        session = StandInSession(events=[])

        with pytest.raises(RuntimeError, match=f'The font loader .*\\({screen}\\)'):
            asyncio.run(answer_loader_screen(session=session, screen=screen))
        assert session.sent == []

    def test_every_screen_the_probe_announces_has_an_answer_or_a_reason(self):
        assert set(LOADER_SCREENS) == {'download_answer', *UNANSWERED_LOADER_SCREENS}

    def test_an_unknown_screen_fails(self):
        with pytest.raises(RuntimeError, match='does not know'):
            asyncio.run(answer_loader_screen(session=StandInSession(events=[]), screen='new'))


class TestThePageLoop:
    """run_until_report: start the game, answer the download prompt, stop at the first error."""

    def test_the_ready_game_is_clicked_the_prompt_answered_and_the_report_returned(self):
        session = StandInSession(
            events=[
                {'method': 'Page.loadEventFired', 'params': {}},
                console_event(f'Brave Adventurer{READY_TEXT}'),
                console_event(f'{LOADER_SCREEN_MARKER}download_answer'),
                console_event(REPORT_MARKER + '{"summary": {"frames": 1}}'),
            ]
        )

        report_data = asyncio.run(run_until_report(session=session, echo_console=True))

        assert report_data == {'summary': {'frames': 1}}
        assert [method for method, _ in session.sent] == [
            'Input.dispatchMouseEvent',
            'Input.dispatchMouseEvent',
            'Input.dispatchKeyEvent',
            'Input.dispatchKeyEvent',
        ]

    def test_the_start_click_is_reported_to_the_caller_once(self):
        session = StandInSession(
            events=[
                console_event(f'Brave Adventurer{READY_TEXT}'),
                console_event(REPORT_MARKER + '{"summary": {"frames": 1}}'),
            ]
        )
        clicks: list[str] = []

        asyncio.run(
            run_until_report(
                session=session, echo_console=False, on_start_click=lambda: clicks.append('click')
            )
        )

        assert clicks == ['click']

    def test_a_page_error_ends_it_with_what_followed(self, mocker):
        mocker.patch.object(measure_browser_frames, 'ERROR_DETAIL_SECONDS', 0.0)
        session = StandInSession(
            events=[
                console_event('game.engine - ERROR - Runtime error during game execution'),
                console_event('RuntimeError: planted'),
                console_event(REPORT_MARKER + '{"summary": {"frames": 1}}'),
            ]
        )

        with pytest.raises(RuntimeError, match=r'(?s)Runtime error during.*RuntimeError: planted'):
            asyncio.run(run_until_report(session=session, echo_console=False))


class TestChrome:
    """Finding and starting Chrome."""

    def test_a_driver_takes_the_page_and_the_extra_flags_join_chromes_command(self, mocker):
        """run_chrome's ``drive`` gets DevTools' port; ``extra_arguments`` reach Chrome."""
        listening = io.StringIO('DevTools listening on ws://127.0.0.1:4242/devtools/browser/x\n')
        started = mocker.patch.object(
            measure_browser_frames, 'start_command', return_value=mocker.Mock(stderr=listening)
        )
        stopped = mocker.patch.object(measure_browser_frames, 'stop_command')
        ports: list[int] = []

        async def drive(devtools_port: int) -> dict[str, Any]:
            await asyncio.sleep(0)
            ports.append(devtools_port)
            return {'driven': True}

        report_data = measure_browser_frames.run_chrome(
            run=measure_browser_frames.ChromeRun(
                chrome='chrome',
                url='',
                headed=True,
                timeout_seconds=5.0,
                trace_path=None,
                echo_console=False,
                extra_arguments=('--disable-renderer-backgrounding',),
            ),
            drive=drive,
        )

        assert report_data == {'driven': True}
        assert ports == [4242]
        command = started.call_args.kwargs['command']
        assert '--disable-renderer-backgrounding' in command
        assert '--remote-debugging-port=0' in command
        stopped.assert_called_once()

    def test_headless_unless_headed(self, tmp_path: Path):
        headless = chrome_command(chrome='chrome', profile_directory=tmp_path, headed=False)
        headed = chrome_command(chrome='chrome', profile_directory=tmp_path, headed=True)

        assert '--headless=new' in headless
        assert '--headless=new' not in headed
        assert f'--user-data-dir={tmp_path}' in headed
        assert '--remote-debugging-port=0' in headed

    def test_a_container_run_drops_the_sandbox_and_dev_shm_only_when_asked(self, tmp_path: Path):
        """In a Docker container Chrome runs unsandboxed and off /dev/shm; elsewhere it keeps both.

        The sandbox needs user namespaces a non-root container lacks; Docker's /dev/shm is 64 MB
        by default, which a WebAssembly tab can fill.
        """
        default = chrome_command(chrome='chrome', profile_directory=tmp_path, headed=False)
        in_container = chrome_command(
            chrome='chrome', profile_directory=tmp_path, headed=False, in_container=True
        )

        assert '--no-sandbox' not in default
        assert '--disable-dev-shm-usage' not in default
        assert '--no-sandbox' in in_container
        assert '--disable-dev-shm-usage' in in_container

    def test_blocked_hosts_cannot_be_resolved_by_the_page(self, tmp_path: Path):
        """The load check's proof a page needs nothing from pyscript.net: Chrome cannot reach it."""
        blocked = chrome_command(
            chrome='chrome',
            profile_directory=tmp_path,
            headed=False,
            blocked_hosts=('pyscript.net', '*.pyscript.net'),
        )
        default = chrome_command(chrome='chrome', profile_directory=tmp_path, headed=False)

        assert (
            '--host-resolver-rules=MAP pyscript.net ~NOTFOUND, MAP *.pyscript.net ~NOTFOUND'
            in blocked
        )
        assert not [argument for argument in default if 'host-resolver' in argument]

    def test_find_chrome_takes_the_first_existing_path(self, tmp_path: Path):
        chrome = tmp_path / 'chrome'
        chrome.write_text('', encoding='utf-8')

        assert find_chrome(candidates=(str(tmp_path / 'missing'), str(chrome))) == str(chrome)

    def test_find_chrome_gives_none_when_nothing_is_installed(self, tmp_path: Path):
        assert find_chrome(candidates=(str(tmp_path / 'missing'),)) is None


def test_summary_lines_name_every_sprite_and_hitch():
    """The printed summary names each audited sprite and each hitch."""
    report_data = json.loads(
        json.dumps({
            'environment': {'platform': BROWSER_PLATFORM},
            'surface_audit': {
                'display': {'bitsize': 32},
                'sprites': [
                    {
                        'name': 'Slot P1',
                        'dirty': 2,
                        'visible': 1,
                        'format': {'size': [164, 56], 'bitsize': 32, 'per_pixel_alpha': True},
                        'matches_display': True,
                    }
                ],
            },
            'summary': {
                'frames': 2,
                'frame_seconds': {'median': 0.001, 'p95': 0.001, 'p99': 0.001, 'max': 0.001},
                'interval_seconds': {'median': 0.016, 'p95': 0.025, 'p99': 0.025, 'max': 0.025},
                'phase_seconds': {},
                'gc_pause_seconds': {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0},
                'rects': {'count': {'median': 5}, 'area': {'median': 66616}},
                'sprites_blitted': {'median': 5},
                'hitches': [
                    {
                        'game_time': 1.5,
                        'interval': 0.025,
                        'frame': 0.001,
                        'slowest_phase': 'sprites_draw',
                        'slowest_phase_seconds': 0.0005,
                        'gc_seconds': 0.0,
                    }
                ],
            },
        })
    )

    text = '\n'.join(summary_lines(report_data=report_data))

    assert 'sprite Slot P1: dirty=2' in text
    assert 'Font loader screens answered: none' in text
    assert 'Hitches (interval > 1.5x median): 1' in text
    assert 'game_time=1.500 interval=25.000' in text


def test_summary_lines_name_the_font_loader_screens_answered():
    """A first visit's download prompt, answered before the first frame, is in the summary."""
    report_data = {
        'environment': {},
        'loader_screens': ['download_answer'],
        'summary': {
            'frames': 1,
            'frame_seconds': {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0},
            'interval_seconds': {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0},
            'phase_seconds': {},
            'gc_pause_seconds': {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0},
            'rects': {'count': {'median': 0}, 'area': {'median': 0}},
            'sprites_blitted': {'median': 0},
            'hitches': [],
        },
    }

    assert 'Font loader screens answered: download_answer' in summary_lines(report_data=report_data)


# The measurement with a stand-in Chrome that never says where its DevTools are
MEASURING = """\
import sys
from scripts import measure_browser_frames
measure_browser_frames.chrome_command = lambda **_arguments: [{python!r}, '-c', {program!r}]
measure_browser_frames.run_chrome(
    run=measure_browser_frames.ChromeRun(
        chrome='chrome', url='', headed=False, timeout_seconds=60, trace_path=None,
        echo_console=False,
    )
)
"""


def test_a_killed_measurement_leaves_no_chrome():
    """bugs/2026-12-16-hand-run-tools-leave-their-children-running.md."""
    with connected_child() as chrome:
        source = MEASURING.format(python=PLAIN_PYTHON, program=chrome.program())
        with running_program(command=[sys.executable, '-c', source]) as measurement:
            chrome.wait_for_its_start()
            measurement.kill()

            chrome.wait_for_its_end()


LOAD_BEFORE = (155.5, 150.25, 120.0)
LOAD_AFTER = (160.0, 152.0, 121.0)


def _rows(**frames_by_scene: int) -> dict[str, Any]:
    """Return a report holding that many frame rows of each scene, as the probe writes them."""
    return {
        'rows': [{'scene': name} for name, count in frames_by_scene.items() for _ in range(count)]
    }


def _measured(*, report_data, game='brave-adventurer', scene=None, game_arguments=()):
    return measured_run(
        report_data=report_data,
        game=game,
        scene=scene,
        game_arguments=game_arguments,
        load_averages=(LOAD_BEFORE, LOAD_AFTER),
    )


class TestMeasuredRun:
    """The report names the scene and edition it measured and the machine's load around it."""

    @pytest.mark.parametrize(
        ('game_arguments', 'edition'),
        [
            (['--game', 'papyrus'], 'papyrus'),
            (['--game=classic'], 'classic'),
            (['--log-level', 'info'], None),
            (['--game'], None),
            ([], None),
        ],
    )
    def test_the_edition_is_what_game_names(self, game_arguments: list[str], edition):
        assert edition_from_arguments(game_arguments=game_arguments) == edition

    @pytest.mark.parametrize(
        ('game', 'scene', 'game_arguments', 'expected'),
        [
            ('brave-adventurer', 'Custom', ['--game', 'papyrus'], 'Custom'),
            ('brave-adventurer', None, ['--game', 'papyrus'], 'PapyrusBraveAdventurerScene'),
            ('brave-adventurer', None, ['--game', 'classic'], 'BraveAdventurerScene'),
            ('brave-adventurer', None, ['--game', 'unknown'], None),
            ('brave-adventurer', None, [], None),
            ('zombies-aint-my-neighbors', None, [], 'TitleScene'),
        ],
    )
    def test_the_expected_scene_is_the_scene_asked_for_then_the_edition_then_the_default(
        self, game, scene, game_arguments, expected
    ):
        assert expected_scene(game=game, scene=scene, game_arguments=game_arguments) == expected

    def test_the_load_averages_edition_and_scene_counts_are_recorded(self):
        facts = _measured(
            report_data=_rows(PapyrusBraveAdventurerScene=3),
            game_arguments=['--game', 'papyrus'],
        )

        assert facts == {
            'game': 'brave-adventurer',
            'edition': 'papyrus',
            'expected_scene': 'PapyrusBraveAdventurerScene',
            'scenes': {'PapyrusBraveAdventurerScene': 3},
            'warnings': [],
            'load_average_before': list(LOAD_BEFORE),
            'load_average_after': list(LOAD_AFTER),
        }

    def test_a_run_in_the_wrong_scene_is_flagged(self):
        facts = _measured(
            report_data=_rows(TitleScene=40),
            game_arguments=['--game', 'classic'],
        )

        assert facts['warnings'] == [
            'measured 40 frames of TitleScene, not the expected BraveAdventurerScene',
            'no frame of the expected scene BraveAdventurerScene was measured',
        ]

    def test_frames_of_another_scene_among_the_expected_ones_are_flagged(self):
        facts = _measured(
            report_data=_rows(BraveAdventurerScene=30, PauseScene=5),
            game_arguments=['--game', 'classic'],
        )

        assert facts['warnings'] == [
            'measured 5 frames of PauseScene, not the expected BraveAdventurerScene'
        ]

    def test_without_an_expectation_one_scene_is_fine_and_mixed_scenes_are_flagged(self):
        assert _measured(report_data=_rows(TitleScene=9))['warnings'] == []
        assert _measured(report_data=_rows(TitleScene=9, BraveAdventurerScene=3))['warnings'] == [
            'the frames mix scenes: BraveAdventurerScene, TitleScene'
        ]

    def test_the_summary_names_the_measured_run(self):
        report_data = {
            'environment': {},
            'summary': {
                'frames': 1,
                'frame_seconds': {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0},
                'interval_seconds': {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0},
                'phase_seconds': {},
                'gc_pause_seconds': {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0},
                'rects': {'count': {'median': 0}, 'area': {'median': 0}},
                'sprites_blitted': {'median': 0},
                'hitches': [],
            },
            'measured_run': _measured(
                report_data=_rows(BraveAdventurerScene=2), game_arguments=['--game', 'classic']
            ),
        }

        text = '\n'.join(summary_lines(report_data=report_data))

        assert 'Measured: brave-adventurer edition classic' in text
        assert "scenes {'BraveAdventurerScene': 2}" in text
        assert 'load average before [155.5, 150.25, 120.0] after [160.0, 152.0, 121.0]' in text


class TestMainRecordsTheMeasuredRun:
    """main() writes the measured_run into the report and fails a run in an unexpected scene."""

    @staticmethod
    def run_main(
        *, mocker, tmp_path: Path, rows: dict[str, Any], extra: list[str]
    ) -> tuple[int, dict]:
        probe_report = {
            'environment': {},
            'loader_screens': [],
            'surface_audit': None,
            'summary': _summary_for_main(),
            **rows,
        }
        mocker.patch.object(measure_browser_frames, 'find_chrome', return_value='chrome')
        mocker.patch.object(measure_browser_frames, 'write_measurement_bundle')
        mocker.patch.object(measure_browser_frames, 'run_chrome', return_value=probe_report)
        mocker.patch.object(measure_browser_frames, 'report')
        mocker.patch.object(
            measure_browser_frames.machine_load,
            'load_averages',
            side_effect=[LOAD_BEFORE, LOAD_AFTER],
        )
        output = tmp_path / 'report.json'
        status = measure_browser_frames.main(['brave-adventurer', '--output', str(output), *extra])
        return status, json.loads(output.read_text(encoding='utf-8'))

    def test_a_run_in_the_expected_scene_succeeds_with_the_run_in_its_report(
        self, mocker, tmp_path: Path
    ):
        status, written = self.run_main(
            mocker=mocker,
            tmp_path=tmp_path,
            rows=_rows(PapyrusBraveAdventurerScene=2),
            extra=['--', '--game', 'papyrus'],
        )

        assert status == 0
        assert written['measured_run']['edition'] == 'papyrus'
        assert written['measured_run']['load_average_before'] == list(LOAD_BEFORE)
        assert written['measured_run']['load_average_after'] == list(LOAD_AFTER)

    def test_a_run_in_an_unexpected_scene_fails_but_still_writes_its_report(
        self, mocker, tmp_path: Path
    ):
        status, written = self.run_main(
            mocker=mocker,
            tmp_path=tmp_path,
            rows=_rows(TitleScene=2),
            extra=['--', '--game', 'papyrus'],
        )

        assert status == 1
        assert written['measured_run']['warnings']


def _summary_for_main() -> dict[str, Any]:
    statistics = {'median': 0.0, 'p95': 0.0, 'p99': 0.0, 'max': 0.0}
    return {
        'frames': 2,
        'frame_seconds': statistics,
        'interval_seconds': statistics,
        'phase_seconds': {},
        'gc_pause_seconds': statistics,
        'rects': {'count': {'median': 0}, 'area': {'median': 0}},
        'sprites_blitted': {'median': 0},
        'hitches': [],
    }


# --- scripts/measure_browser_sprite_cache.py: how it turns a probe's report into figures


SPRITE_CACHE_ROWS: list[dict[str, Any]] = [
    {'start': 10.0, 'duration': 0.03, 'scene': 'LoadingScene'},
    {'start': 10.5, 'duration': 0.01, 'scene': 'LoadingScene'},
    {'start': 12.5, 'duration': 0.5, 'scene': 'TitleScene'},
]


def sprite_cache_probe_report(*, hitches: int = 1) -> dict[str, Any]:
    """Return a probe report with the fields the figures read.

    Returns:
        The report.
    """
    return {
        'rows': SPRITE_CACHE_ROWS,
        'summary': {
            'frames': 3,
            'interval_seconds': {'median': 0.0167, 'p99': 0.05, 'max': 0.2},
            'hitches': [{}] * hitches,
        },
    }


def test_the_load_time_is_the_click_to_report_wall_time_less_the_measured_span():
    """Click to report, less the frames measured: what the game spent before them."""
    assert load_seconds(clicked=100.0, reported=115.0, rows=SPRITE_CACHE_ROWS) == pytest.approx(
        12.5
    )


def test_a_report_with_one_frame_has_no_span_to_take_off():
    """One measured frame has no span."""
    assert load_seconds(clicked=1.0, reported=4.0, rows=SPRITE_CACHE_ROWS[:1]) == pytest.approx(3.0)


def test_the_figures_come_in_milliseconds_with_the_hitch_count():
    """The figures a visit is compared by."""
    assert visit_figures(probe_report=sprite_cache_probe_report(hitches=2), load=1.23456) == {
        'load_seconds': 1.235,
        'frames': 3,
        'interval_median_ms': 16.7,
        'interval_p99_ms': 50.0,
        'interval_max_ms': 200.0,
        'hitches': 2,
        'first_frames_mean_ms': 20.0,
        'first_frames_max_ms': 30.0,
        'busy_ms_by_scene': {'LoadingScene': 40.0, 'TitleScene': 500.0},
        'largest_gaps': [
            {
                'at_seconds': 0.5,
                'scene_before': 'LoadingScene',
                'scene_after': 'TitleScene',
                'gap_ms': 2000.0,
                'frame_ms': 10.0,
                'slowest_phase': None,
                'slowest_phase_ms': 0.0,
            },
            {
                'at_seconds': 0.0,
                'scene_before': 'LoadingScene',
                'scene_after': 'LoadingScene',
                'gap_ms': 500.0,
                'frame_ms': 30.0,
                'slowest_phase': None,
                'slowest_phase_ms': 0.0,
            },
        ],
    }


def test_the_largest_gaps_name_the_frame_before_each_with_its_scene_and_slowest_phase():
    """A maximum interval alone does not say what ran: the gap's frame and its slowest phase do.

    The 2026-12-29 warm visit's 97 ms was FeatureCardScene's ``update_scene`` phase.
    """
    rows = [
        {'start': 5.0, 'duration': 0.001, 'scene': 'A', 'phases': {'update_scene': 0.001}},
        {
            'start': 5.0167,
            'duration': 0.097,
            'scene': 'A',
            'phases': {'dt_tick': 0.0005, 'update_scene': 0.0965},
        },
        {'start': 5.1137, 'duration': 0.001, 'scene': 'B', 'phases': {}},
        {'start': 5.1304, 'duration': 0.001, 'scene': 'B', 'phases': {}},
    ]

    gaps = largest_gaps(rows=rows, count=2)

    assert [gap['gap_ms'] for gap in gaps] == [97.0, 16.7]
    assert gaps[0] == {
        'at_seconds': 0.02,
        'scene_before': 'A',
        'scene_after': 'B',
        'gap_ms': 97.0,
        'frame_ms': 97.0,
        'slowest_phase': 'update_scene',
        'slowest_phase_ms': 96.5,
    }


def test_the_medians_are_taken_per_figure_over_the_runs_and_skip_text():
    """Medians over the runs, numbers only."""
    visits = [
        {'load_seconds': 3.0, 'hitches': 0, 'window': '1024x768', 'busy_ms_by_scene': {'A': 9.0}},
        {'load_seconds': 1.0, 'hitches': 2, 'window': '1024x768', 'busy_ms_by_scene': {'B': 5.0}},
        {'load_seconds': 2.0, 'hitches': 1, 'window': '1024x768', 'busy_ms_by_scene': {'A': 3.0}},
    ]

    assert medians(visits=visits) == {
        'load_seconds': 2.0,
        'hitches': 1.0,
        'A busy_ms': 3.0,
        'B busy_ms': 0.0,
    }


def test_the_summary_names_each_variant_visit_and_the_conditions_of_its_runs():
    """Each variant and visit has a line, then its conditions."""
    visit = {
        'load_seconds': 1.0,
        'load_average': 80.5,
        'device_pixel_ratio': 2,
        'window': '1024x768',
        'inner_size': [1024, 700],
        'busy_ms_by_scene': {'TitleScene': 5.0},
    }
    results = {variant: [[visit, visit]] for variant in VARIANTS}

    lines = measure_browser_sprite_cache.summary_lines(results=results)

    assert len(lines) == len(VARIANTS) * 2 * 2
    assert [line.split(':')[0] for line in lines[::2]] == [
        f'{variant} visit {number}' for variant in VARIANTS for number in (1, 2)
    ]
    assert lines[1] == (
        '    load averages [80.5], device pixel ratio 2, window 1024x768 (inner [1024, 700])'
    )


def test_a_visit_is_timed_from_the_click_and_records_the_window_and_the_load(mocker):
    """A visit navigates, clicks, and records its load and window."""
    mocker.patch.object(measure_browser_sprite_cache, 'one_minute_load', return_value=80.54)
    report_line = REPORT_MARKER + json.dumps(sprite_cache_probe_report(hitches=0))
    session = StandInSession(
        events=[console_event(f'Zombies{READY_TEXT}'), console_event(report_line)]
    )

    record = asyncio.run(measure_visit(session=session, url='http://x/', echo_console=False))

    assert record['frames'] == 3
    assert record['load_seconds'] >= SPRITE_CACHE_ROWS[0]['start'] - SPRITE_CACHE_ROWS[-1]['start']
    assert record['window'] == '1024x768'
    assert record['load_average'] == 80.5
    assert session.sent[0] == ('Page.navigate', {'url': 'http://x/'})


# --- a headed Chrome's page runs: not hidden, not throttled (2026-12-29 triage)
#
# Evidence (a headed Chrome started as chrome_command did, three runs of a two-second
# requestAnimationFrame count on about:blank): without the flags and without Page.bringToFront the
# page's visibilityState was "hidden" and it ran 0 animation frames, so the game never ticked and
# the tool waited at the font download prompt until its bound; with the three flags it ran 241
# frames (120 Hz); bringToFront alone gave about 90, as the window was still treated as occluded.


UNTHROTTLING_FLAGS = (
    '--disable-backgrounding-occluded-windows',
    '--disable-renderer-backgrounding',
    '--disable-background-timer-throttling',
)


@pytest.mark.parametrize('headed', [True, False])
def test_chrome_is_started_with_the_flags_that_keep_its_page_running(
    tmp_path: Path, *, headed: bool
):
    """Both modes carry the flags: a window behind another (or the desktop's) must not pause."""
    command = chrome_command(chrome='chrome', profile_directory=tmp_path, headed=headed)

    for flag in UNTHROTTLING_FLAGS:
        assert flag in command


def test_keeping_a_page_running_brings_it_to_the_front_and_emulates_focus():
    """The page is shown and focused before the game loads, as it is for a player."""
    session = StandInSession(events=[])

    asyncio.run(measure_browser_frames.keep_page_running(session=session))

    assert session.sent == [
        ('Page.bringToFront', {}),
        ('Emulation.setFocusEmulationEnabled', {'enabled': True}),
    ]


class RecordingPageServer:
    """A DevTools page target over a real WebSocket: answers every command, records the methods."""

    def __init__(self) -> None:
        """Start with no commands seen."""
        self.methods: list[str] = []

    async def handle(self, connection: Any) -> None:
        """Answer each command with an empty result."""
        # The client's bound ends the run mid-conversation: it closes the connection with an error
        with contextlib.suppress(ConnectionClosed):
            async for raw_message in connection:
                message = json.loads(raw_message)
                self.methods.append(message['method'])
                await connection.send(json.dumps({'id': message['id'], 'result': {}}))


async def methods_sent_before_the_page_loads(*, drive: Any, server: RecordingPageServer) -> None:
    """Run ``drive(url)`` against the recording page target until its one-second bound."""
    async with serve(server.handle, '127.0.0.1', 0) as listener:
        port = listener.sockets[0].getsockname()[1]
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(1):
                await drive(f'ws://127.0.0.1:{port}')


def test_the_frame_measurement_shows_the_page_before_it_navigates(mocker):
    """measure_page keeps the page running before Page.navigate (the game's first frame)."""
    server = RecordingPageServer()

    async def drive(address: str) -> None:
        targets = mocker.AsyncMock(return_value=[{'type': 'page', 'webSocketDebuggerUrl': address}])
        mocker.patch.object(measure_browser_frames, 'devtools_targets_when_answered', targets)
        await measure_browser_frames.measure_page(
            devtools_port=1, url='http://x/', trace_path=None, echo_console=False
        )

    asyncio.run(methods_sent_before_the_page_loads(drive=drive, server=server))

    assert 'Page.bringToFront' in server.methods
    assert server.methods.index('Page.bringToFront') < server.methods.index('Page.navigate')
    assert 'Emulation.setFocusEmulationEnabled' in server.methods


def test_the_sprite_cache_measurement_shows_the_page_before_it_navigates(mocker):
    """measure_visits keeps the page running before the first visit's Page.navigate."""
    server = RecordingPageServer()

    async def drive(address: str) -> None:
        port = mocker.AsyncMock(return_value=1)
        targets = mocker.AsyncMock(return_value=[{'type': 'page', 'webSocketDebuggerUrl': address}])
        mocker.patch.object(measure_browser_sprite_cache, 'devtools_port_when_listening', port)
        mocker.patch.object(measure_browser_sprite_cache, 'devtools_targets_when_answered', targets)
        await measure_browser_sprite_cache.measure_visits(
            chrome_errors=io.StringIO(), visits=1, url='http://x/', echo_console=False, presses=()
        )

    asyncio.run(methods_sent_before_the_page_loads(drive=drive, server=server))

    assert 'Page.bringToFront' in server.methods
    assert server.methods.index('Page.bringToFront') < server.methods.index('Page.navigate')
    assert 'Emulation.setFocusEmulationEnabled' in server.methods
