"""The browser games' load check (scripts/check_browser_games_load.py).

Loading a game needs Chrome, the pygame-ce WebAssembly wheel and the network, so the check
itself runs by hand and in CircleCI's deploy-docs (``nox -s browser-load-check``); these test
what it decides from a built site and from each page's outcome, with Chrome's run stood in for.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from scripts import build_browser_bundle, check_browser_games_load
from scripts.build_browser_bundle import SITE_STAMP_NAME, boot_config, pyscript_config
from scripts.check_browser_games_load import (
    FIRST_FRAME_PROBE,
    GameLoad,
    check_site,
    first_frame_problem,
    load_problem,
    main,
    site_games,
    summary_lines,
)
from scripts.measure_browser_frames import ChromeRun

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# A probe report that saw one frame, and one that saw none (frame_phase_probe's ``summarize``)
ONE_FRAME_REPORT: dict[str, Any] = {'summary': {'frames': 1}}
NO_FRAME_REPORT: dict[str, Any] = {'summary': {'frames': 0}}


def chrome_run(*, url: str = '') -> ChromeRun:
    """Return a headless run as the check makes one.

    Returns:
        The run.

    """
    return ChromeRun(
        chrome='chrome',
        url=url,
        headed=False,
        timeout_seconds=30.0,
        trace_path=None,
        echo_console=False,
    )


def write_site(*, site_directory: Path, games: list[str]) -> None:
    """Write a games site as the builder lays one out: each game's config files and the stamp."""
    site_directory.mkdir(parents=True, exist_ok=True)
    for game in games:
        game_directory = site_directory / game
        game_directory.mkdir()
        (game_directory / 'pyscript.toml').write_text(
            pyscript_config(wheel_name='pygame.whl'), encoding='utf-8'
        )
        (game_directory / 'boot_config.json').write_text(
            json.dumps(boot_config(game=game, arguments=[], font_download_wheels=[])),
            encoding='utf-8',
        )
    (site_directory / SITE_STAMP_NAME).write_text(
        json.dumps({'commit': 'abc', 'games': games}), encoding='utf-8'
    )


class TestSiteGames:
    """The games a built site lists: its stamp's, in its order."""

    def test_the_stamps_games_in_order(self, tmp_path: Path):
        write_site(site_directory=tmp_path, games=['paddleslap', 'bitmappy'])

        assert site_games(site_directory=tmp_path) == ['paddleslap', 'bitmappy']

    def test_a_site_without_a_stamp_is_refused(self, tmp_path: Path):
        with pytest.raises(RuntimeError, match='not a built games site'):
            site_games(site_directory=tmp_path)

    def test_a_stamp_listing_no_games_is_refused(self, tmp_path: Path):
        write_site(site_directory=tmp_path, games=[])

        with pytest.raises(RuntimeError, match='lists no games'):
            site_games(site_directory=tmp_path)


class TestFirstFrame:
    """A game passes when the probe's report shows a frame."""

    def test_one_frame_passes(self):
        assert first_frame_problem(report_data=ONE_FRAME_REPORT) is None

    def test_no_frame_fails(self):
        assert first_frame_problem(report_data=NO_FRAME_REPORT) == 'the probe reported 0 frames'

    def test_a_report_without_a_summary_fails(self):
        assert first_frame_problem(report_data={}) == 'the probe reported 0 frames'


class TestLoadProblem:
    """One game's outcome in Chrome, as a reason or None."""

    def test_a_drawn_frame_is_no_problem(self, mocker):
        mocker.patch.object(check_browser_games_load, 'run_chrome', return_value=ONE_FRAME_REPORT)

        assert load_problem(run=chrome_run()) is None

    def test_a_page_error_is_its_message(self, mocker):
        mocker.patch.object(
            check_browser_games_load,
            'run_chrome',
            side_effect=RuntimeError('The page logged a network error: offline'),
        )

        assert load_problem(run=chrome_run()) == 'The page logged a network error: offline'

    def test_a_timeout_says_no_frame_came_in_time(self, mocker):
        mocker.patch.object(check_browser_games_load, 'run_chrome', side_effect=TimeoutError)

        problem = load_problem(run=chrome_run())

        assert problem is not None
        assert problem.startswith('no first frame within 30 s')

    def test_a_report_without_frames_fails(self, mocker):
        mocker.patch.object(check_browser_games_load, 'run_chrome', return_value=NO_FRAME_REPORT)

        assert load_problem(run=chrome_run()) == 'the probe reported 0 frames'


def test_checking_a_site_probes_and_loads_each_game_from_its_server(tmp_path: Path, mocker):
    """Each game gets the first-frame probe and is loaded at its own page of the served site."""
    write_site(site_directory=tmp_path, games=['paddleslap', 'bitmappy'])
    loaded: list[str] = []

    def run_chrome(*, run: ChromeRun) -> dict[str, Any]:
        loaded.append(run.url)
        if run.url.endswith('/bitmappy/'):
            message = 'The page threw: TypeError'
            raise RuntimeError(message)
        return ONE_FRAME_REPORT

    mocker.patch.object(check_browser_games_load, 'run_chrome', side_effect=run_chrome)

    loads = check_site(
        site_directory=tmp_path, games=['paddleslap', 'bitmappy'], run_template=chrome_run()
    )

    assert loads == [
        GameLoad(game='paddleslap', problem=None),
        GameLoad(game='bitmappy', problem='The page threw: TypeError'),
    ]
    assert [url.rsplit('/', 2)[-2] for url in loaded] == ['paddleslap', 'bitmappy']
    assert all(url.startswith('http://127.0.0.1:') for url in loaded)
    for game in ('paddleslap', 'bitmappy'):
        config = json.loads((tmp_path / game / 'boot_config.json').read_text(encoding='utf-8'))
        assert config['frame_probe'] == FIRST_FRAME_PROBE
        assert (tmp_path / game / 'frame_phase_probe.py').is_file()


def test_the_summary_names_each_game_and_counts_the_failures():
    """One line per game, its result or its reason, then the count."""
    lines = summary_lines(
        loads=[
            GameLoad(game='paddleslap', problem=None),
            GameLoad(game='bitmappy', problem='The page threw: TypeError'),
        ]
    )

    assert lines == [
        '  paddleslap: first frame drawn',
        '  bitmappy: The page threw: TypeError',
        '1 of 2 browser games reached their first frame; 1 failed',
    ]


def test_the_summary_of_a_clean_run_counts_no_failures():
    """A clean run's last line names no failures."""
    lines = summary_lines(loads=[GameLoad(game='paddleslap', problem=None)])

    assert lines[-1] == '1 of 1 browser games reached their first frame'


class TestMain:
    """The command: build, check, and an exit status that is 0 only when every game drew."""

    @pytest.fixture
    def built_site(self, tmp_path: Path, mocker) -> list[list[str]]:
        """Stand in for the builder: it writes a two-game site where it is told to.

        Returns:
            Each build's arguments, as the builder was called.

        """
        builds: list[list[str]] = []

        def build(argv: list[str]) -> int:
            builds.append(argv)
            output = argv[argv.index('--output') + 1]
            write_site(site_directory=tmp_path.joinpath(output), games=['paddleslap', 'bitmappy'])
            return 0

        mocker.patch.object(build_browser_bundle, 'main', side_effect=build)
        mocker.patch.object(check_browser_games_load, 'find_chrome', return_value='chrome')
        return builds

    def test_every_game_drawing_exits_zero(self, tmp_path: Path, mocker, built_site):
        runs: list[ChromeRun] = []
        mocker.patch.object(
            check_browser_games_load,
            'run_chrome',
            side_effect=lambda *, run: runs.append(run) or ONE_FRAME_REPORT,
        )

        status = main(['--output', str(tmp_path / 'site'), '--wheel', 'pygame.whl'])

        assert status == 0
        assert built_site == [['all', '--output', str(tmp_path / 'site'), '--wheel', 'pygame.whl']]
        assert len(runs) == 2
        assert all(run.sandboxed and not run.headed for run in runs)

    def test_one_failing_game_exits_one(self, tmp_path: Path, mocker, built_site):
        del built_site
        mocker.patch.object(
            check_browser_games_load,
            'run_chrome',
            side_effect=[ONE_FRAME_REPORT, RuntimeError('The page threw: TypeError')],
        )

        assert main(['--output', str(tmp_path / 'site')]) == 1

    def test_game_and_no_sandbox_choose_the_games_and_chromes_sandbox(
        self, tmp_path: Path, mocker, built_site
    ):
        runs: list[ChromeRun] = []
        mocker.patch.object(
            check_browser_games_load,
            'run_chrome',
            side_effect=lambda *, run: runs.append(run) or ONE_FRAME_REPORT,
        )

        status = main(['--output', str(tmp_path / 'site'), '--game', 'bitmappy', '--no-sandbox'])

        assert status == 0
        assert built_site == [['all', '--output', str(tmp_path / 'site')]]
        assert [run.url.rsplit('/', 2)[-2] for run in runs] == ['bitmappy']
        assert not runs[0].sandboxed

    def test_a_failed_build_exits_one_loading_nothing(self, tmp_path: Path, mocker):
        mocker.patch.object(check_browser_games_load, 'find_chrome', return_value='chrome')
        mocker.patch.object(build_browser_bundle, 'main', return_value=1)
        run_chrome = mocker.patch.object(check_browser_games_load, 'run_chrome')

        assert main(['--output', str(tmp_path / 'site')]) == 1
        run_chrome.assert_not_called()

    def test_no_chrome_exits_one_building_nothing(self, tmp_path: Path, mocker):
        mocker.patch.object(check_browser_games_load, 'find_chrome', return_value=None)
        build = mocker.patch.object(build_browser_bundle, 'main')

        assert main(['--output', str(tmp_path / 'site')]) == 1
        build.assert_not_called()
