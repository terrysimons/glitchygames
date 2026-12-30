"""The browser probe's driver and command line (scripts/browser_probe.py).

Chrome itself is the one thing these do not start: the driver talks DevTools over a WebSocket, so
a stand-in DevTools server, built from the protocol's contract (every command answered by its id
with a result; ``Page.navigate`` followed by the console lines a booting game prints), plays the
page and the browser. The probe's page hooks (scripts/browser_probe_hooks.js) run only in a real
page: a test checks that the names the driver calls are the ones the file defines.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import http.server
import json
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pygame
import pytest
from scripts import browser_probe
from scripts.browser_probe import (
    KEYS,
    ProbeOptions,
    browser_websocket_address,
    build_parser,
    frame_probe_settings,
    hold_key,
    main,
    options_from,
    page_address,
    space_follows,
    steps_seconds,
)
from scripts.browser_probe_report import CONTRACT_VERSION, load_report
from scripts.frame_phase_probe import LOADER_SCREEN_MARKER, REPORT_MARKER
from scripts.measure_browser_frames import DOWNLOAD_KEY, READY_TEXT
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Generator

    from websockets.asyncio.server import ServerConnection

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

FIXTURE = PROJECT_ROOT / 'tests' / 'fixtures' / 'browser_probe' / 'brave_adventurer_before.json'
HOOKS = PROJECT_ROOT / 'scripts' / 'browser_probe_hooks.js'


def options_for(*, tmp_path: Path, **changes: Any) -> ProbeOptions:
    """Return run options that finish quickly.

    Returns:
        The options, with ``changes`` laid over them.

    """
    values: dict[str, Any] = {
        'game': 'paddleslap',
        'seconds': 0.2,
        'settle_seconds': 0.0,
        'output': tmp_path / 'report.json',
        'timeout_seconds': 30.0,
    }
    values.update(changes)
    return ProbeOptions(**values)


class TestKeys:
    """What the probe presses."""

    def test_the_wiggle_alternates_up_and_down_from_up(self):
        assert [hold_key(hold_number=number) for number in range(1, 6)] == [
            'up',
            'down',
            'up',
            'down',
            'up',
        ]

    def test_space_follows_every_tenth_hold_only(self):
        assert [number for number in range(1, 31) if space_follows(hold_number=number)] == [
            10,
            20,
            30,
        ]

    def test_every_key_is_one_devtools_takes(self):
        for name, key in KEYS.items():
            assert set(key) == {'key', 'code', 'windowsVirtualKeyCode'}, name

    def test_the_keys_that_start_a_game_are_the_codes_sdl_reads(self):
        assert KEYS['space']['windowsVirtualKeyCode'] == pygame.K_SPACE
        assert KEYS['enter']['windowsVirtualKeyCode'] == pygame.K_RETURN
        assert KEYS['download'] == DOWNLOAD_KEY

    def test_the_overlay_keys_are_the_debug_overlays(self):
        assert str(KEYS['overlay']['key']).lower() == pygame.key.name(pygame.K_F3)
        assert str(KEYS['next_panel']['key']).lower() == pygame.key.name(pygame.K_F4)


class TestHooksFile:
    """The page-side calls the driver makes are defined by the hooks file."""

    def test_the_hooks_define_what_the_driver_calls_and_what_the_report_holds(self):
        source = HOOKS.read_text(encoding='utf-8')

        assert browser_probe.MARK_CALL.removeprefix('window.') in source
        assert (
            browser_probe.SNAPSHOT_EXPRESSION.removeprefix('window.').removesuffix('()') in source
        )
        for field in (
            'contexts',
            'nodes',
            'audio',
            'frames',
            'presents',
            'longtasks',
            'loaf',
            'marks',
            'user_agent',
            'device_pixel_ratio',
            'hardware_concurrency',
            'page',
        ):
            assert f'{field}:' in source, field
        calibrate = browser_probe.CALIBRATE_EXPRESSION.removeprefix('window.__').removesuffix('()')
        assert f'{calibrate} = ' in source

    def test_the_snapshot_fields_are_the_reports(self):
        from scripts.browser_probe_report import ProbeReport

        source = HOOKS.read_text(encoding='utf-8')
        snapshot = source[source.index('probe.snapshot') : source.index('const peakOf')]
        page_fields = {
            field
            for field in ProbeReport.model_fields
            if f'{field}:' in snapshot or f'      {field},' in snapshot
        }

        assert page_fields == {
            'contexts',
            'nodes',
            'audio',
            'frames',
            'presents',
            'longtasks',
            'loaf',
            'marks',
            'user_agent',
            'device_pixel_ratio',
            'hardware_concurrency',
            'page',
        }


class TestPlanning:
    """Where the page is, how long a run takes, what a bundle built here holds."""

    def test_a_deployed_sites_games_are_under_its_address(self, tmp_path: Path):
        options = options_for(tmp_path=tmp_path, site='https://play.example/games/', query='?a=1')

        assert page_address(options=options, served_url=None) == (
            'https://play.example/games/paddleslap/?a=1'
        )

    def test_a_served_folders_games_are_under_the_servers_address(self, tmp_path: Path):
        options = options_for(tmp_path=tmp_path)

        assert page_address(options=options, served_url='http://127.0.0.1:9/') == (
            'http://127.0.0.1:9/paddleslap/'
        )

    def test_the_steps_are_the_settling_the_start_wait_and_every_phase(self, tmp_path: Path):
        options = options_for(tmp_path=tmp_path, seconds=12.0, settle_seconds=10.0, debug_panels=2)

        assert (
            steps_seconds(options=options) == 10.0 + browser_probe.AFTER_START_KEYS_SECONDS + 36.0
        )

    def test_the_frame_probe_is_switched_on_only_when_asked(self, tmp_path: Path):
        assert frame_probe_settings(options=options_for(tmp_path=tmp_path)) is None

        settings = frame_probe_settings(
            options=options_for(
                tmp_path=tmp_path,
                game='zombies-aint-my-neighbors',
                frame_probe=True,
                blit_timing=True,
            )
        )

        assert settings is not None
        assert settings['time_blits'] is True
        assert settings['scene_name'] == 'TitleScene'
        assert {'measure_seconds', 'warmup_seconds'} <= set(settings)

    def test_brave_adventurer_is_measured_in_its_play_scene_not_its_launcher(self, tmp_path: Path):
        # Seen in the first real run: with no scene named, the probe measured the launcher's
        # title screen, ended before the play phase and timed no blit
        settings = frame_probe_settings(
            options=options_for(tmp_path=tmp_path, game='brave-adventurer', frame_probe=True)
        )

        assert settings is not None
        assert settings['scene_name'] == 'BraveAdventurerScene'

    def test_a_scene_named_on_the_command_line_wins(self, tmp_path: Path):
        settings = frame_probe_settings(
            options=options_for(
                tmp_path=tmp_path,
                game='brave-adventurer',
                frame_probe=True,
                scene='PapyrusBraveAdventurerScene',
            )
        )

        assert settings is not None
        assert settings['scene_name'] == 'PapyrusBraveAdventurerScene'


class TestCommandLine:
    """The options surface."""

    def test_the_defaults_build_a_bundle_and_play_twelve_seconds(self):
        arguments = build_parser().parse_args(['run', 'paddleslap'])

        options = options_from(arguments=arguments)

        assert (options.site, options.serve_directory) == (None, None)
        assert options.seconds == 12.0
        assert options.settle_seconds == 10.0
        assert options.debug_panels == 0
        assert (options.start_keys, options.press_download_key) == (True, False)
        assert (options.input_mode, options.frame_probe, options.headed) == ('wiggle', False, False)
        assert options.output.name == 'paddleslap-run.json'
        assert options.output.parent.name == 'browser-probe'

    def test_every_option_reaches_the_run(self, tmp_path: Path):
        arguments = build_parser().parse_args([
            'run',
            'brave-adventurer',
            '--site',
            'https://x/games',
            '--query',
            '?opaque=1',
            '--label',
            'live',
            '--seconds',
            '5',
            '--settle',
            '3',
            '--debug-panels',
            '7',
            '--press-download-key',
            '--screenshots',
            '--no-start-keys',
            '--input',
            'none',
            '--trace',
            str(tmp_path / 't.json'),
            '--chrome',
            'chrome',
            '--headed',
            '--timeout',
            '9',
            '--',
            '--game',
            'classic',
        ])

        options = options_from(arguments=arguments)

        assert options.site == 'https://x/games'
        assert options.query == '?opaque=1'
        assert options.output.name == 'brave-adventurer-live.json'
        assert (options.seconds, options.settle_seconds, options.debug_panels) == (5.0, 3.0, 7)
        assert (options.press_download_key, options.start_keys, options.input_mode) == (
            True,
            False,
            'none',
        )
        assert options.screenshots is True
        assert options.trace_path == tmp_path / 't.json'
        assert (options.chrome, options.headed, options.timeout_seconds) == ('chrome', True, 9.0)
        assert options.game_arguments == ('--game', 'classic')

    def test_an_explicit_output_wins_over_the_label(self, tmp_path: Path):
        arguments = build_parser().parse_args([
            'run',
            'paddleslap',
            '--label',
            'ignored',
            '--output',
            str(tmp_path / 'mine.json'),
        ])

        assert options_from(arguments=arguments).output == tmp_path / 'mine.json'

    def test_a_deployed_site_and_a_served_folder_are_exclusive(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args(['run', 'paddleslap', '--site', 'x', '--serve', 'y'])

    def test_an_unknown_game_is_refused(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args(['run', 'no-such-game'])

    def test_the_reading_commands_take_the_threshold(self, tmp_path: Path):
        parser = build_parser()

        assert parser.parse_args(['summary', 'a.json']).threshold == 24.0
        assert (
            parser.parse_args(['startup', 'a.json', 'b.json', '--threshold', '30']).threshold
            == 30.0
        )
        assert parser.parse_args(['compare', 'a.json', 'b.json']).after == Path('b.json')
        assert parser.parse_args(['trace', 't.json', '--buffer', '5']).buffer == 5.0

    def test_a_command_is_required(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args([])


class TestReadingCommands:
    """``summary``, ``startup``, ``compare`` and ``trace`` read files, with no browser."""

    def test_each_prints_its_report_and_succeeds(self, capsys):
        for command in (
            ['summary', str(FIXTURE)],
            ['startup', str(FIXTURE)],
            ['compare', str(FIXTURE), str(FIXTURE)],
        ):
            assert main(command) == 0

        captured = capsys.readouterr()
        assert captured.out + captured.err

    def test_the_output_names_the_run(self, capsys):
        assert main(['summary', str(FIXTURE)]) == 0

        captured = capsys.readouterr()
        assert 'Run: brave-adventurer' in captured.out + captured.err

    def test_a_trace_is_read(self, tmp_path: Path, capsys):
        path = tmp_path / 'trace.json'
        path.write_text(
            json.dumps([
                {'ph': 'X', 'name': 'RunTask', 'pid': 1, 'tid': 1, 'ts': 0, 'dur': 25_000}
            ]),
            encoding='utf-8',
        )

        assert main(['trace', str(path)]) == 0
        captured = capsys.readouterr()
        assert 'Main thread' in captured.out + captured.err

    @pytest.mark.parametrize('content', ['not json', '{"contract_version": 2}'])
    def test_a_file_that_is_no_report_fails_with_a_reason(self, tmp_path: Path, capsys, content):
        path = tmp_path / 'bad.json'
        path.write_text(content, encoding='utf-8')

        assert main(['summary', str(path)]) == 1
        captured = capsys.readouterr()
        assert 'Cannot read' in captured.out + captured.err

    def test_a_missing_file_fails(self, tmp_path: Path):
        assert main(['summary', str(tmp_path / 'nothing.json')]) == 1


class TestRunCommand:
    """``run`` writes the report, prints its summary, and fails with a reason."""

    def test_a_probe_writes_its_report_and_prints_the_summary(self, tmp_path: Path, mocker, capsys):
        report_data = json.loads(FIXTURE.read_text(encoding='utf-8'))
        mocker.patch.object(browser_probe, 'run_probe', return_value=report_data)
        output = tmp_path / 'out' / 'report.json'

        status = main([
            'run',
            'brave-adventurer',
            '--output',
            str(output),
            '--trace',
            str(tmp_path / 'trace.json'),
        ])

        captured = capsys.readouterr()
        assert status == 0
        assert load_report(path=output).run.game == 'brave-adventurer'
        assert f'Report: {output}' in captured.out + captured.err
        assert 'Chrome trace:' in captured.out + captured.err
        assert 'Phase overlay_off' in captured.out + captured.err

    def test_without_a_trace_no_trace_line_is_printed(self, tmp_path: Path, mocker, capsys):
        report_data = json.loads(FIXTURE.read_text(encoding='utf-8'))
        mocker.patch.object(browser_probe, 'run_probe', return_value=report_data)

        assert main(['run', 'paddleslap', '--output', str(tmp_path / 'r.json')]) == 0

        captured = capsys.readouterr()
        assert 'Report:' in captured.out + captured.err
        assert 'Chrome trace' not in captured.out + captured.err

    @pytest.mark.parametrize('error', [RuntimeError('no chrome'), TimeoutError(), OSError('boom')])
    def test_a_failed_probe_exits_one_and_writes_nothing(self, tmp_path: Path, mocker, error):
        mocker.patch.object(browser_probe, 'run_probe', side_effect=error)
        output = tmp_path / 'report.json'

        assert main(['run', 'paddleslap', '--output', str(output)]) == 1
        assert not output.exists()


@contextlib.contextmanager
def stand_in_served(*, directory: Path) -> Generator[str]:
    """Stand in for ``served``: an address, no server.

    Yields:
        The address.

    """
    del directory
    yield 'http://127.0.0.1:1/'


class TestRunProbe:
    """Where the page comes from, and the Chrome run's flags and bound."""

    def prepare(self, mocker) -> tuple[Any, Any]:
        """Stand in for the bundle, the server and Chrome.

        Returns:
            The bundle writer's mock and the Chrome runner's.
        """
        writer = mocker.patch.object(browser_probe, 'write_measurement_bundle')
        mocker.patch.object(browser_probe, 'served', stand_in_served)
        runner = mocker.patch.object(browser_probe, 'run_chrome', return_value={'ok': True})
        return writer, runner

    def test_a_bundle_is_built_without_the_probe_by_default(self, tmp_path: Path, mocker):
        writer, runner = self.prepare(mocker)

        result = browser_probe.run_probe(options=options_for(tmp_path=tmp_path, chrome='chrome'))

        assert result == {'ok': True}
        assert writer.call_args.kwargs['probe_settings'] is None
        assert writer.call_args.kwargs['game'] == 'paddleslap'
        run = runner.call_args.kwargs['run']
        assert run.extra_arguments == browser_probe.PROBE_WINDOW_FLAGS
        assert run.url == 'http://127.0.0.1:1/paddleslap/'
        assert run.timeout_seconds == 30.0 + steps_seconds(options=options_for(tmp_path=tmp_path))

    def test_the_frame_probe_is_built_into_the_bundle_when_asked(self, tmp_path: Path, mocker):
        writer, _runner = self.prepare(mocker)

        browser_probe.run_probe(
            options=options_for(tmp_path=tmp_path, chrome='chrome', frame_probe=True)
        )

        assert writer.call_args.kwargs['probe_settings']['time_blits'] is False

    def test_a_served_folder_is_not_built(self, tmp_path: Path, mocker):
        writer, runner = self.prepare(mocker)

        browser_probe.run_probe(
            options=options_for(tmp_path=tmp_path, chrome='chrome', serve_directory=tmp_path)
        )

        writer.assert_not_called()
        assert runner.call_args.kwargs['run'].url == 'http://127.0.0.1:1/paddleslap/'

    def test_a_deployed_site_is_neither_built_nor_served(self, tmp_path: Path, mocker):
        writer, runner = self.prepare(mocker)
        serving = mocker.patch.object(browser_probe, 'served')

        browser_probe.run_probe(
            options=options_for(tmp_path=tmp_path, chrome='chrome', site='https://x/games')
        )

        writer.assert_not_called()
        serving.assert_not_called()
        assert runner.call_args.kwargs['run'].url == 'https://x/games/paddleslap/'

    @pytest.mark.parametrize('changes', [{'site': 'https://x'}, {'serve_directory': Path()}])
    def test_the_frame_probe_needs_a_bundle_built_here(self, tmp_path: Path, mocker, changes):
        self.prepare(mocker)

        with pytest.raises(RuntimeError, match='needs a bundle built here'):
            browser_probe.run_probe(
                options=options_for(tmp_path=tmp_path, chrome='chrome', frame_probe=True, **changes)
            )

    def test_no_chrome_is_a_reason_not_a_crash(self, tmp_path: Path, mocker):
        self.prepare(mocker)
        mocker.patch.object(browser_probe, 'find_chrome', return_value=None)

        with pytest.raises(RuntimeError, match='No Chrome or Chromium found'):
            browser_probe.run_probe(options=options_for(tmp_path=tmp_path))

    def test_the_chrome_found_is_the_one_run(self, tmp_path: Path, mocker):
        _writer, runner = self.prepare(mocker)
        mocker.patch.object(browser_probe, 'find_chrome', return_value='/found/chrome')

        browser_probe.run_probe(options=options_for(tmp_path=tmp_path))

        assert runner.call_args.kwargs['run'].chrome == '/found/chrome'

    def test_the_driver_it_hands_chrome_probes_the_page(self, tmp_path: Path, mocker):
        _writer, runner = self.prepare(mocker)
        probed = mocker.patch.object(browser_probe, 'probe_page', return_value={'page': 1})
        browser_probe.run_probe(options=options_for(tmp_path=tmp_path, chrome='chrome'))

        answer = asyncio.run(runner.call_args.kwargs['drive'](4242))

        assert answer == {'page': 1}
        assert probed.call_args.kwargs['devtools_port'] == 4242
        assert probed.call_args.kwargs['url'] == 'http://127.0.0.1:1/paddleslap/'


class StandInDevTools:
    """A DevTools server for a page and a browser: answers every command, plays a booting game.

    Every command is answered by its id with a result (``Runtime.evaluate``: the overlay's
    middle, the hooks' snapshot, or nothing; ``Performance.getMetrics`` and
    ``SystemInfo.getProcessInfo``: a growing clock and CPU time). ``Page.navigate`` is followed
    by the console lines ``console_lines`` and, as DevTools sends it, one event for each.
    """

    def __init__(self, *, console_lines: list[str]) -> None:
        """Say what the page prints once navigated.

        Args:
            console_lines: Console lines pushed after ``Page.navigate``.

        """
        self.console_lines = console_lines
        self.commands: list[dict[str, Any]] = []
        self.snapshot_calls = 0
        self.calibrations = 0
        self.clock = 100.0

    def result_for(self, *, message: dict[str, Any]) -> dict[str, Any]:
        """Answer a command as DevTools does.

        Returns:
            The result.

        """
        method = message['method']
        if method == 'Runtime.evaluate':
            return self.evaluated(expression=message['params']['expression'])
        if method == 'Performance.getMetrics':
            self.clock += 1.0
            return {
                'metrics': [
                    {'name': 'Timestamp', 'value': self.clock},
                    {'name': 'TaskDuration', 'value': self.clock / 4},
                ]
            }
        known: dict[str, dict[str, Any]] = {
            'Page.captureScreenshot': {'data': base64.b64encode(b'png-bytes').decode()},
            'SystemInfo.getProcessInfo': {
                'processInfo': [{'type': 'renderer', 'id': 7, 'cpuTime': self.clock / 2}]
            },
        }
        return known.get(method, {})

    def evaluated(self, *, expression: str) -> dict[str, Any]:
        """Answer ``Runtime.evaluate``: the hooks' snapshot, the overlay's middle, or nothing.

        Returns:
            The result.

        """
        if expression == browser_probe.CALIBRATE_EXPRESSION:
            self.calibrations += 1
            return {'result': {'value': 40.0 + self.calibrations}}
        if expression == browser_probe.SNAPSHOT_EXPRESSION:
            self.snapshot_calls += 1
            return {'result': {'value': self.snapshot()}}
        if 'start-overlay' in expression:
            return {'result': {'value': [10.0, 20.0]}}
        return {'result': {}}

    def snapshot(self) -> str:
        """Return what the hooks' ``snapshot`` returns: the page's data as a JSON string.

        Returns:
            The JSON.

        """
        marks = [
            {'name': command['params']['expression'].split('"')[1], 't': float(index), 'ps': None}
            for index, command in enumerate(self.commands)
            if command['method'] == 'Runtime.evaluate'
            and command['params']['expression'].startswith(browser_probe.MARK_CALL)
        ]
        return json.dumps({
            'contexts': [{'sampleRate': 48000, 'state': 'running'}],
            'nodes': [{'size': 512, 'sampleRate': 48000}],
            'audio': [[1.0, 0.1, 5.0, 24.0, 0.2]],
            'frames': [1.0, 17.0],
            'presents': [],
            'longtasks': [],
            'loaf': [],
            'marks': marks,
            'user_agent': 'Stand-in Chrome',
            'device_pixel_ratio': 1.0,
            'hardware_concurrency': 4,
            'page': {
                'viewport_width': 1100,
                'viewport_height': 900,
                'canvas_width': 800.0,
                'canvas_height': 480.0,
                'visibility': 'visible',
                'focused': True,
            },
        })

    async def handle(self, connection: ServerConnection) -> None:
        """Serve one connection until it closes (the driver ends it abruptly when it fails)."""
        with contextlib.suppress(ConnectionClosed):
            await self.serve_commands(connection=connection)

    async def serve_commands(self, *, connection: ServerConnection) -> None:
        """Answer each command that arrives."""
        async for raw in connection:
            message = json.loads(raw)
            self.commands.append(message)
            await connection.send(
                json.dumps({'id': message['id'], 'result': self.result_for(message=message)})
            )
            if message['method'] == 'Page.navigate':
                await connection.send(json.dumps({'method': 'Page.loadEventFired', 'params': {}}))
                for text in self.console_lines:
                    await connection.send(
                        json.dumps({
                            'method': 'Runtime.consoleAPICalled',
                            'params': {'type': 'log', 'args': [{'type': 'string', 'value': text}]},
                        })
                    )

    def pressed_keys(self, *, event_type: str = 'keyDown') -> list[str]:
        """Return the keys pressed so far, in order.

        Returns:
            The key names of the events of ``event_type``.

        """
        return [
            command['params']['key']
            for command in self.commands
            if command['method'] == 'Input.dispatchKeyEvent'
            and command['params']['type'] == event_type
        ]

    def methods(self) -> list[str]:
        """Return every command's method, in order.

        Returns:
            The methods.

        """
        return [command['method'] for command in self.commands]

    def marks(self) -> list[str]:
        """Return the names the probe marked, in order.

        Returns:
            The names.

        """
        return [
            command['params']['expression'].split('"')[1]
            for command in self.commands
            if command['method'] == 'Runtime.evaluate'
            and command['params']['expression'].startswith(browser_probe.MARK_CALL)
        ]


async def probe_against_async(
    *, devtools: StandInDevTools, options: ProbeOptions, mocker: Any
) -> dict[str, Any]:
    """Run ``probe_page`` against the stand-in DevTools server.

    Returns:
        The report dict.
    """
    async with serve(devtools.handle, '127.0.0.1', 0) as server:
        port = server.sockets[0].getsockname()[1]
        address = f'ws://127.0.0.1:{port}'
        mocker.patch.object(
            browser_probe,
            'devtools_targets_when_answered',
            return_value=[{'type': 'page', 'webSocketDebuggerUrl': address}],
        )
        mocker.patch.object(browser_probe, 'browser_websocket_address', return_value=address)
        return await browser_probe.probe_page(
            devtools_port=1, options=options, url='http://127.0.0.1:1/paddleslap/?q=1'
        )


def probe_against(
    *, devtools: StandInDevTools, options: ProbeOptions, mocker: Any
) -> dict[str, Any]:
    """Run ``probe_page`` against the stand-in server, to its end.

    Returns:
        The report dict.
    """
    return asyncio.run(probe_against_async(devtools=devtools, options=options, mocker=mocker))


READY = f'Paddle Slap{READY_TEXT}'


class TestProbingAPage:
    """The run's script, against a stand-in DevTools."""

    @pytest.fixture(autouse=True)
    def quick_waits(self, mocker):
        """Shorten the fixed waits."""
        mocker.patch.object(browser_probe, 'AFTER_START_KEYS_SECONDS', 0.0)
        mocker.patch.object(browser_probe, 'HOLD_SECONDS', 0.05)
        mocker.patch.object(browser_probe, 'READY_TIMEOUT_SECONDS', 5.0)

    def test_a_run_clicks_plays_and_measures_each_phase(self, tmp_path: Path, mocker):
        devtools = StandInDevTools(console_lines=[READY])
        options = options_for(tmp_path=tmp_path, debug_panels=2, query='?q=1')
        mocker.patch.object(browser_probe, 'load_averages', return_value=(3.5, 2.0, 1.0))

        data = probe_against(devtools=devtools, options=options, mocker=mocker)

        assert devtools.marks() == [
            'clicked',
            'play_start',
            'play_end',
            'panel0_start',
            'panel0_end',
            'panel1_start',
            'panel1_end',
        ]
        assert devtools.pressed_keys()[:2] == [' ', 'Enter']
        assert devtools.pressed_keys().count('F3') == 1
        assert devtools.pressed_keys().count('F4') == 2
        assert devtools.pressed_keys().index('F3') < devtools.pressed_keys().index('F4')
        assert {'ArrowUp', 'ArrowDown'} <= set(devtools.pressed_keys())
        assert devtools.pressed_keys() == devtools.pressed_keys(event_type='keyUp')
        methods = devtools.methods()
        assert methods.count('Input.dispatchMouseEvent') == 2
        assert methods.count('Performance.getMetrics') == 6
        assert 'Page.addScriptToEvaluateOnNewDocument' in methods
        assert 'Tracing.start' not in methods
        hooks = next(
            command
            for command in devtools.commands
            if command['method'] == 'Page.addScriptToEvaluateOnNewDocument'
        )
        assert hooks['params']['source'] == HOOKS.read_text(encoding='utf-8')
        assert methods.index('Page.addScriptToEvaluateOnNewDocument') < methods.index(
            'Page.navigate'
        )
        assert data['contract_version'] == CONTRACT_VERSION
        assert data['run']['url'] == 'http://127.0.0.1:1/paddleslap/'
        assert data['run']['query'] == '?q=1'
        assert data['run']['load_average_before'] == [3.5, 2.0, 1.0]
        assert data['run']['load_average_after'] == [3.5, 2.0, 1.0]
        assert data['user_agent'] == 'Stand-in Chrome'
        assert data['page']['canvas_width'] == 800.0
        # Once before the click, once after the last phase
        assert data['calibration_milliseconds'] == [41.0, 42.0]
        assert set(data['metrics']) == {
            'play_start',
            'play_end',
            'panel0_start',
            'panel0_end',
            'panel1_start',
            'panel1_end',
        }
        play_end = data['processes']['play_end'][0]
        assert (play_end['type'], play_end['id']) == ('renderer', 7)
        assert play_end['cpu_seconds'] > data['processes']['play_start'][0]['cpu_seconds']
        assert data['console_tail'] == [READY]
        assert data['trace_path'] is None

    def test_the_report_it_makes_is_one_the_reader_accepts(self, tmp_path: Path, mocker):
        devtools = StandInDevTools(console_lines=[READY])

        data = probe_against(
            devtools=devtools, options=options_for(tmp_path=tmp_path), mocker=mocker
        )
        path = tmp_path / 'written.json'
        path.write_text(json.dumps(data), encoding='utf-8')

        loaded = load_report(path=path)
        assert [mark.name for mark in loaded.marks] == [
            'clicked',
            'play_start',
            'play_end',
        ]

    def test_a_screenshot_of_each_phase_is_saved_beside_the_report_when_asked(
        self, tmp_path: Path, mocker
    ):
        devtools = StandInDevTools(console_lines=[READY])
        options = options_for(tmp_path=tmp_path, debug_panels=1, screenshots=True)

        probe_against(devtools=devtools, options=options, mocker=mocker)

        assert sorted(path.name for path in tmp_path.glob('*.png')) == [
            'report-panel0.png',
            'report-play.png',
        ]
        assert (tmp_path / 'report-play.png').read_bytes() == b'png-bytes'

    def test_no_screenshots_by_default(self, tmp_path: Path, mocker):
        devtools = StandInDevTools(console_lines=[READY])

        probe_against(devtools=devtools, options=options_for(tmp_path=tmp_path), mocker=mocker)

        assert 'Page.captureScreenshot' not in devtools.methods()
        assert list(tmp_path.glob('*.png')) == []

    def test_the_download_key_is_pressed_when_asked(self, tmp_path: Path, mocker):
        devtools = StandInDevTools(console_lines=[READY])

        probe_against(
            devtools=devtools,
            options=options_for(tmp_path=tmp_path, press_download_key=True),
            mocker=mocker,
        )

        assert devtools.pressed_keys()[:3] == ['d', ' ', 'Enter']

    def test_no_start_keys_and_no_input_press_nothing(self, tmp_path: Path, mocker):
        devtools = StandInDevTools(console_lines=[READY])

        probe_against(
            devtools=devtools,
            options=options_for(tmp_path=tmp_path, start_keys=False, input_mode='none'),
            mocker=mocker,
        )

        assert devtools.pressed_keys() == []

    def test_the_frame_probes_report_and_the_loader_prompt_are_handled(
        self, tmp_path: Path, mocker
    ):
        frame_report = {'summary': {'blits': {}}}
        devtools = StandInDevTools(
            console_lines=[
                f'{LOADER_SCREEN_MARKER}download_answer',
                READY,
                REPORT_MARKER + json.dumps(frame_report),
            ]
        )

        data = probe_against(
            devtools=devtools,
            options=options_for(tmp_path=tmp_path, start_keys=False, input_mode='none'),
            mocker=mocker,
        )

        assert data['frame_probe'] == frame_report
        assert devtools.pressed_keys() == ['d']
        assert data['console_tail'] == [f'{LOADER_SCREEN_MARKER}download_answer', READY]

    def test_a_page_error_is_recorded_and_the_run_goes_on(self, tmp_path: Path, mocker):
        devtools = StandInDevTools(console_lines=['game.engine - ERROR - boom', READY])

        data = probe_against(
            devtools=devtools, options=options_for(tmp_path=tmp_path), mocker=mocker
        )

        assert data['page_problems'] == ['The page logged an error: game.engine - ERROR - boom']
        assert 'play_end' in devtools.marks()

    def test_a_page_that_never_gets_ready_fails_naming_the_text(self, tmp_path: Path, mocker):
        mocker.patch.object(browser_probe, 'READY_TIMEOUT_SECONDS', 0.2)
        devtools = StandInDevTools(console_lines=['booting'])

        with pytest.raises(RuntimeError, match='ready for the click'):
            probe_against(devtools=devtools, options=options_for(tmp_path=tmp_path), mocker=mocker)

    def test_a_trace_is_started_before_the_load_and_saved_after_the_run(
        self, tmp_path: Path, mocker
    ):
        saved = mocker.patch.object(browser_probe, 'save_trace')
        devtools = StandInDevTools(console_lines=[READY])
        trace = tmp_path / 'trace.json'

        data = probe_against(
            devtools=devtools,
            options=options_for(tmp_path=tmp_path, trace_path=trace),
            mocker=mocker,
        )

        methods = devtools.methods()
        assert methods.index('Tracing.start') < methods.index('Page.navigate')
        assert saved.call_args.kwargs['path'] == trace
        assert data['trace_path'] == str(trace)

    def test_a_chrome_with_no_page_target_fails(self, tmp_path: Path, mocker):
        mocker.patch.object(
            browser_probe,
            'devtools_targets_when_answered',
            return_value=[{'type': 'service_worker'}],
        )

        with pytest.raises(RuntimeError, match='no page target'):
            asyncio.run(
                browser_probe.probe_page(
                    devtools_port=1, options=options_for(tmp_path=tmp_path), url='u'
                )
            )

    def test_a_wiggle_holds_each_key_for_its_hold_then_releases_it(self, tmp_path: Path, mocker):
        devtools = StandInDevTools(console_lines=[READY])

        probe_against(
            devtools=devtools,
            options=options_for(tmp_path=tmp_path, seconds=0.3, start_keys=False),
            mocker=mocker,
        )

        pressed = [key for key in devtools.pressed_keys() if key in {'ArrowUp', 'ArrowDown'}]
        released = [
            key
            for key in devtools.pressed_keys(event_type='keyUp')
            if key in {'ArrowUp', 'ArrowDown'}
        ]
        assert pressed == released
        assert pressed[:2] == ['ArrowUp', 'ArrowDown']

    def test_every_tenth_hold_is_followed_by_space(self, tmp_path: Path, mocker):
        mocker.patch.object(browser_probe, 'HOLD_SECONDS', 0.001)
        devtools = StandInDevTools(console_lines=[READY])

        probe_against(
            devtools=devtools,
            options=options_for(tmp_path=tmp_path, seconds=0.5, start_keys=False),
            mocker=mocker,
        )

        arrows = 0
        for key in devtools.pressed_keys():
            if key in {'ArrowUp', 'ArrowDown'}:
                arrows += 1
            elif key == ' ':
                assert arrows % browser_probe.SPACE_EVERY_HOLDS == 0


class TestBrowserAddress:
    """The browser-level DevTools address, from Chrome's ``/json/version``."""

    def test_the_address_is_the_one_the_version_page_names(self):
        class Version(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = json.dumps({'webSocketDebuggerUrl': 'ws://127.0.0.1:1/devtools/browser/x'})
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body.encode())
                assert self.path == '/json/version'

            def log_request(self, code: int | str = '-', size: int | str = '-') -> None:
                del code, size

        server = http.server.HTTPServer(('127.0.0.1', 0), Version)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            address = browser_websocket_address(devtools_port=server.server_address[1])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        assert address == 'ws://127.0.0.1:1/devtools/browser/x'
