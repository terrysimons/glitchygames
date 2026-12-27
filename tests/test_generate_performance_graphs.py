"""scripts/generate_performance_graphs.py: our docs site's performance pages and their snippet.

Design: plans/2026-10-23-recording-metrics-1-frame-performance-history.md. The pages are the
engine's (glitchygames/replay/tools/performance_pages.py, tested in
tests/replay/tools/test_performance_pages.py since Part 3, Stage D, Task D7); what is tested here
is the script's: the snippet docs/quality/performance.md includes, the settings it is given, and
the mkdocs hook that runs it. The published ledger comes from a throwaway repository whose
``origin`` has a ``gh-pages`` branch (tests/ledger_repositories.py); the pending rows are a file
in tmp_path.
"""

from __future__ import annotations

import filecmp
import json
import re
import shutil
from typing import TYPE_CHECKING

import pytest
from mkdocs.exceptions import PluginError
from scripts import mkdocs_hooks
from scripts.generate_performance_graphs import (
    EXPLORER_DATA_NAME,
    LEDGER_NAME,
    PROJECT_ROOT,
    PROJECT_SETTINGS,
    SNIPPET_NAME,
    explorer_data,
    games_with_graphs,
    generate_performance_page,
    latest_table,
    published_ledger_path,
)

from glitchygames.code_tree import LandedHistoryError
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_history import FrameTimeSummary
from glitchygames.recording_metrics import (
    FrameProfile,
    LedgerOrigin,
    LedgerRow,
    PerformanceSeries,
    ledger_text,
    parse_ledger,
    write_row_files,
)
from glitchygames.replay.tools import command
from glitchygames.replay.tools.performance_pages import PLOTLY_JS_URL
from glitchygames.replay.tools.settings import ProjectSettings
from tests.ledger_repositories import clone_with_published_ledger, git
from tests.test_code_tree import LEDGER_DIRECTORY
from tests.test_recording_metrics import (
    NEWER_COMMIT,
    OLDER_COMMIT,
    ledger_row,
    run,
    with_uncommitted_changes,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

GOLDEN = 'src/games/paddleslap/tests/fixtures/replays/golden.jsonl.gz'
DEMO = 'src/games/paddleslap/src/paddleslap/demos/rally.jsonl.gz'
OLDER_COMMITTED_AT = '2026-10-22T12:00:00-07:00'
OLDER_PROFILE = FrameProfile(
    frame_count=4, max_microseconds=(100, 200, None, 400), scene_runs=((0, 'Game'), (3, 'Pause'))
)
NEWER_PROFILE = FrameProfile(
    frame_count=4, max_microseconds=(150, 250, 350, 450), scene_runs=((0, 'Game'),)
)


def page_charts(*, path: Path) -> dict:
    """Return the charts a graph page plots.

    Returns:
        The charts' JSON.

    """
    match = re.search(r'const charts = (.*);\n', path.read_text(encoding='utf-8'))
    assert match is not None
    return json.loads(match.group(1))


def live_row() -> LedgerRow:
    """Return a paced live run of the golden replay with its frame times.

    Returns:
        The row.

    """
    row = ledger_row(commit=OLDER_COMMIT, committed_at=OLDER_COMMITTED_AT)
    assert row.summary is not None
    frame_time = FrameTimeSummary(
        p50_seconds=0.0166, p99_seconds=0.0168, max_seconds=0.018, late_frames=0
    )
    return row.model_copy(
        update={
            'origin': LedgerOrigin.RECORDING,
            'run': run(
                commit=OLDER_COMMIT,
                committed_at=OLDER_COMMITTED_AT,
                measured_at='2026-10-22T20:00:00+00:00',
                processing_paced=True,
                rebaselined_from=None,
            ),
            'summary': row.summary.model_copy(update={'frame_time': frame_time}),
        }
    )


def published_and_pending(*, tmp_path: Path) -> tuple[Path, Path, list[LedgerRow]]:
    """Publish an older measurement and a live run; leave newer ones (and a copy) pending.

    Returns:
        The clone (its origin/gh-pages publishes the ledger), the pending file and the rows.

    """
    older = ledger_row(
        commit=OLDER_COMMIT,
        committed_at=OLDER_COMMITTED_AT,
        measured_at='2026-10-22T21:00:00+00:00',
        p50=0.001,
    ).model_copy(update={'profile': OLDER_PROFILE})
    newer = ledger_row(p50=0.002).model_copy(
        update={
            'run': with_uncommitted_changes(run(commit=NEWER_COMMIT)),
            'profile': NEWER_PROFILE,
        }
    )
    demo = ledger_row(recording=DEMO)
    clone = clone_with_published_ledger(
        tmp_path=tmp_path, ledger=ledger_text(rows=[older, live_row()]) + 'unreadable\n'
    )
    pending = tmp_path / 'pending.jsonl'
    pending.write_text(ledger_text(rows=[newer, older, demo]), encoding='utf-8')
    return clone, pending, [older, live_row(), newer, demo]


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines', count=2
)
def test_the_snippet_follows_the_pages_in_the_docs_tree(tmp_path):
    """The engine's ledger and pages, then the snippet that frames them; nothing again unchanged."""
    clone, pending, rows = published_and_pending(tmp_path=tmp_path)
    metrics = tmp_path / 'docs' / 'quality' / 'metrics'

    page = generate_performance_page(
        project_root=clone,
        settings=PROJECT_SETTINGS,
        metrics_directory=metrics,
        pending_path=pending,
        include_uncommitted_changes=True,
    )

    assert (page.rows, page.published_rows, page.pending_rows) == (4, 2, 3)
    assert page.unreadable_lines == 1
    merged = parse_ledger(text=(metrics / LEDGER_NAME).read_text(encoding='utf-8')).rows
    assert {row.key for row in merged} == {row.key for row in rows}
    assert page.graph_pages == ('paddleslap-rally.html', 'paddleslap-golden.html')
    assert page.written == (LEDGER_NAME, *page.graph_pages, EXPLORER_DATA_NAME, SNIPPET_NAME)
    charts = page_charts(path=metrics / 'paddleslap-golden.html')
    assert charts['commits'] == ['abc1234', 'def5678']
    snippet = (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
    assert 'Generated from 4 ledger rows (0 in the repository, 2 published, 3 pending)' in snippet
    assert '`def5678 (uncommitted changes)`' in snippet
    # The newer golden row: a 2 ms mean processing time is 500 FPS of headroom (no 5% slices)
    assert '`def5678 (uncommitted changes)` | 10 | 2.000 | 4.000 | 6.000 | 0 | 500 |' in snippet
    assert (
        '<div class="performance-explorer" data-source="../metrics/performance-explorer.json" '
        'data-pages="../metrics/"></div>'
    ) in snippet
    # The clone's games have no pyproject.toml to name them: each is named by its directory
    assert f'- paddleslap: [`{GOLDEN}`](metrics/paddleslap-golden.html)' in snippet
    assert '<iframe' not in snippet
    assert f'[{LEDGER_NAME}](metrics/{LEDGER_NAME})' in snippet
    assert snippet.index('paddleslap/demos/rally.jsonl.gz`') < snippet.index(
        'replays/golden.jsonl.gz`'
    )
    explorer = json.loads((metrics / EXPLORER_DATA_NAME).read_text(encoding='utf-8'))
    assert explorer['plotly'] == PLOTLY_JS_URL
    assert [entry['page'] for entry in explorer['recordings']] == list(page.graph_pages)
    golden = explorer['recordings'][1]
    assert golden['recording'] == GOLDEN
    assert (golden['game'], golden['game_name']) == ('paddleslap', 'paddleslap')
    # The golden graph page's charts, less the heatmaps (they stay on its own page)
    assert golden['charts']['commits'] == charts['commits']
    assert 'heatmaps' not in golden['charts']
    # Every trace's slot names one of the recording's series
    assert {trace['meta'] for trace in golden['charts']['processing']} == set(
        range(len(golden['series']))
    )

    again = generate_performance_page(
        project_root=clone,
        settings=PROJECT_SETTINGS,
        metrics_directory=metrics,
        pending_path=pending,
        include_uncommitted_changes=True,
    )
    assert again.written == ()


def test_the_latest_table_leaves_the_fps_empty_when_no_frame_was_measured():
    """No measured frame, no mean: the FPS cell is empty, never a division by zero."""
    row = ledger_row()
    assert row.summary is not None
    unmeasured = row.model_copy(
        update={
            'summary': row.summary.model_copy(
                update={'measured_frames': 0, 'total_processing_seconds': 0.0}
            )
        }
    )

    assert not latest_fps_cell(row=unmeasured, paced=False)


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_the_docs_trees_published_build_leaves_out_rows_from_uncommitted_changes(tmp_path):
    """The merged ledger and the table lose the trial; the rest is kept."""
    clone, pending, rows = published_and_pending(tmp_path=tmp_path)
    metrics = tmp_path / 'metrics'

    page = generate_performance_page(
        project_root=clone,
        settings=PROJECT_SETTINGS,
        metrics_directory=metrics,
        pending_path=pending,
        include_uncommitted_changes=False,
    )

    assert page.rows == 3
    merged = parse_ledger(text=(metrics / LEDGER_NAME).read_text(encoding='utf-8')).rows
    assert not any(row.from_uncommitted_changes for row in merged)
    assert len(merged) == len(rows) - 1
    snippet = (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
    assert 'uncommitted changes' not in snippet
    assert 'Generated from 3 ledger rows' in snippet


def test_recordings_are_grouped_under_their_game_by_name(tmp_path):
    """A game names itself; one with no description to read, or no game at all, is still listed."""
    game_directory = tmp_path / 'src' / 'games' / 'zebra-chase'
    game_directory.mkdir(parents=True)
    (game_directory / 'pyproject.toml').write_text(
        '[project]\ndescription = "A Zebra Chase: stripes, built on GlitchyGames"\n',
        encoding='utf-8',
    )
    pages = {
        'src/games/zebra-chase/tests/golden-one.jsonl.gz': 'zebra-one.html',
        'src/games/no-package/tests/golden.jsonl.gz': 'no-package.html',
        'src/games/zebra-chase/tests/golden-two.jsonl.gz': 'zebra-two.html',
        'tests/fixtures/replays/loose.jsonl.gz': 'loose.html',
    }

    games = games_with_graphs(pages=pages, project_root=tmp_path)

    assert [(game.slug, game.name) for game in games] == [
        ('zebra-chase', 'A Zebra Chase'),
        ('no-package', 'no-package'),
        ('other-recordings', 'Other recordings'),
    ]
    assert tuple(games[0].pages.values()) == ('zebra-one.html', 'zebra-two.html')


def test_the_explorer_offers_the_recordings_game_by_game(tmp_path):
    """Each recording names its game, and the games come in the order the picker groups them."""
    pages = {
        'src/games/beta/tests/classic.jsonl.gz': 'beta-classic.html',
        'src/games/alpha/tests/golden.jsonl.gz': 'alpha.html',
        'src/games/beta/tests/papyrus.jsonl.gz': 'beta-papyrus.html',
    }

    data = explorer_data(
        series_list=[], games=games_with_graphs(pages=pages, project_root=tmp_path)
    )

    assert [(entry['game'], entry['page']) for entry in data['recordings']] == [
        ('alpha', 'alpha.html'),
        ('beta', 'beta-classic.html'),
        ('beta', 'beta-papyrus.html'),
    ]


def test_the_page_loads_the_script_that_draws_the_explorer():
    """Without the script in zensical.yml the explorer would stay empty."""
    script = 'js/performance.js'
    assert script in (PROJECT_ROOT / 'zensical.yml').read_text(encoding='utf-8')
    assert (PROJECT_ROOT / 'docs' / script).is_file()


def test_an_empty_ledger_says_how_to_measure(tmp_path):
    """A stale graph page is removed (the engine's rule), and the snippet says how to measure."""
    metrics = tmp_path / 'metrics'
    metrics.mkdir()
    (metrics / 'gone-golden.html').write_text('old', encoding='utf-8')

    page = generate_performance_page(
        project_root=tmp_path,
        settings=PROJECT_SETTINGS,
        metrics_directory=metrics,
        pending_path=tmp_path / 'none.jsonl',
        include_uncommitted_changes=False,
    )

    assert page.removed == ('gone-golden.html',)
    assert not (metrics / 'gone-golden.html').exists()
    assert 'No measurements yet' in (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
    assert not (metrics / LEDGER_NAME).read_text(encoding='utf-8')


@pytest.mark.parametrize(
    ('command', 'shows_uncommitted_changes'),
    [('gh-deploy', False), ('build', True), ('serve', True), (None, False)],
)
@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_the_mkdocs_hook_shows_trials_only_in_a_local_build(
    tmp_path, mocker, command, shows_uncommitted_changes
):
    """gh-deploy (or no startup event) publishes without them; build and serve show them."""
    clone, pending, _ = published_and_pending(tmp_path=tmp_path)
    performance_script = mkdocs_hooks.load_performance_script()
    metrics = tmp_path / 'metrics'
    mocker.patch.object(performance_script, 'PROJECT_ROOT', clone)
    mocker.patch.object(performance_script, 'METRICS_DIR', metrics)
    mocker.patch.object(performance_script, 'PENDING_LEDGER_PATH', pending)
    # Restored after the test: on_startup sets it for the whole mkdocs invocation
    mocker.patch.object(mkdocs_hooks.BUILD_STATE, 'command', None)
    if command is not None:
        mkdocs_hooks.on_startup(command=command, dirty=False)

    mkdocs_hooks.generate_performance_graphs()

    snippet = (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
    assert ('uncommitted changes' in snippet) is shows_uncommitted_changes
    assert mkdocs_hooks.load_performance_script() is performance_script


def test_the_mkdocs_hook_stops_the_build_when_a_file_cannot_be_written(tmp_path, mocker):
    """An unwritable metrics directory becomes mkdocs's PluginError."""
    performance_script = mkdocs_hooks.load_performance_script()
    blocking_file = tmp_path / 'metrics'
    blocking_file.write_text('a file, not a directory', encoding='utf-8')
    mocker.patch.object(performance_script, 'PROJECT_ROOT', tmp_path)
    mocker.patch.object(performance_script, 'METRICS_DIR', blocking_file)
    mocker.patch.object(performance_script, 'PENDING_LEDGER_PATH', tmp_path / 'none.jsonl')

    with pytest.raises(PluginError, match='Could not generate the performance graphs'):
        mkdocs_hooks.generate_performance_graphs()


def hook_in(*, project: Path, tmp_path: Path, mocker, settings=None) -> None:
    """Point the docs script the mkdocs hook loads at a project (published, as a deploy)."""
    performance_script = mkdocs_hooks.load_performance_script()
    mocker.patch.object(performance_script, 'PROJECT_ROOT', project)
    mocker.patch.object(performance_script, 'METRICS_DIR', tmp_path / 'metrics')
    mocker.patch.object(performance_script, 'PENDING_LEDGER_PATH', tmp_path / 'none.jsonl')
    if settings is not None:
        mocker.patch.object(performance_script, 'PROJECT_SETTINGS', settings)
    mocker.patch.object(mkdocs_hooks.BUILD_STATE, 'command', None)


def test_the_mkdocs_hook_stops_the_build_without_the_landed_ref(tmp_path, mocker):
    """No origin/main: a PluginError naming it, not a traceback."""
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    settings = PROJECT_SETTINGS.model_copy(update={'landed_ref': 'origin/no-such-branch'})
    hook_in(project=clone, tmp_path=tmp_path, mocker=mocker, settings=settings)

    with pytest.raises(PluginError, match='origin/no-such-branch'):
        mkdocs_hooks.generate_performance_graphs()


def test_the_mkdocs_hook_stops_the_build_on_a_shallow_clone(tmp_path, mocker):
    """A shallow checkout: a PluginError naming git fetch --unshallow, not a traceback."""
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    shallow = tmp_path / 'shallow'
    git(
        repository=tmp_path,
        arguments=['clone', '--quiet', '--depth', '1', clone.as_uri(), str(shallow)],
    )
    hook_in(project=shallow, tmp_path=tmp_path, mocker=mocker)

    with pytest.raises(PluginError, match='--unshallow'):
        mkdocs_hooks.generate_performance_graphs()


def clone_with_measured_rows(*, tmp_path: Path) -> tuple[Path, LedgerRow, LedgerRow, str]:
    """Commit a code change carrying two row files: one of a main commit, one of a branch's.

    The first row names the commit origin/main is at; the second names the clone's own new
    commit, which main does not have.

    Returns:
        The clone, the row of a main commit, the row of a branch commit and the main commit.

    """
    clone = clone_with_published_ledger(tmp_path=tmp_path, ledger='')
    main_commit = git(repository=clone, arguments=['rev-parse', 'origin/main']).strip()
    code = clone / 'src' / 'glitchygames' / 'world.py'
    code.parent.mkdir(parents=True, exist_ok=True)
    code.write_text('gravity = 9.8\n', encoding='utf-8')
    git(repository=clone, arguments=['add', 'src/glitchygames/world.py'])
    git(repository=clone, arguments=['commit', '--quiet', '-m', 'Gravity'])
    branch_commit = git(repository=clone, arguments=['rev-parse', 'HEAD']).strip()
    landed = ledger_row(measured_at='2026-10-25T10:00:00+00:00', commit=main_commit)
    unlanded = ledger_row(measured_at='2026-10-25T09:00:00+00:00', commit=branch_commit)
    write_row_files(rows=[landed, unlanded], directory=clone / LEDGER_DIRECTORY)
    git(repository=clone, arguments=['add', LEDGER_DIRECTORY])
    git(repository=clone, arguments=['commit', '--quiet', '-m', 'Measured'])
    return clone, landed, unlanded, main_commit


def test_the_docs_trees_published_build_counts_the_rows_whose_code_landed(tmp_path):
    """The repository's row files: the landed one labelled with its commit, the other left out."""
    clone, landed, _unlanded, commit = clone_with_measured_rows(tmp_path=tmp_path)
    metrics = tmp_path / 'metrics'

    page = generate_performance_page(
        project_root=clone,
        settings=PROJECT_SETTINGS,
        metrics_directory=metrics,
        pending_path=tmp_path / 'no-pending.jsonl',
        include_uncommitted_changes=False,
    )

    merged = parse_ledger(text=(metrics / LEDGER_NAME).read_text(encoding='utf-8')).rows
    assert page.repository_rows == 2
    assert [row.key for row in merged] == [landed.key]
    assert merged[0].commit == commit
    assert 'Generated from 1 ledger rows (2 in the repository, 0 published, 0 pending)' in (
        (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
    )


@pytest.mark.parametrize('include_uncommitted_changes', [False, True], ids=['published', 'local'])
def test_the_docs_tree_refuses_a_missing_landed_ref_naming_it(
    tmp_path, include_uncommitted_changes
):
    """Our deploy path (this script) takes the engine's refusal: no row silently dropped."""
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    settings = PROJECT_SETTINGS.model_copy(update={'landed_ref': 'origin/no-such-branch'})

    with pytest.raises(LandedHistoryError, match='origin/no-such-branch'):
        generate_performance_page(
            project_root=clone,
            settings=settings,
            metrics_directory=tmp_path / 'metrics',
            pending_path=tmp_path / 'no-pending.jsonl',
            include_uncommitted_changes=include_uncommitted_changes,
        )


def test_the_docs_trees_local_build_also_counts_rows_whose_code_has_not_landed(tmp_path):
    """A branch's rows show locally before it merges."""
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)

    page = generate_performance_page(
        project_root=clone,
        settings=PROJECT_SETTINGS,
        metrics_directory=tmp_path / 'metrics',
        pending_path=tmp_path / 'no-pending.jsonl',
        include_uncommitted_changes=True,
    )

    assert page.rows == 2


def test_the_published_ledger_path_is_the_settings_path():
    """Ours is published on gh-pages at quality/metrics/; the pages are generated beside it."""
    settings = ProjectSettings(published_ledger='origin/gh-pages:quality/metrics/ledger.jsonl')

    assert published_ledger_path(settings=settings) == 'quality/metrics/ledger.jsonl'


def test_a_project_that_publishes_no_ledger_is_refused_naming_the_setting():
    """The docs pages need a published ledger: without published-ledger, an error, not a crash."""
    with pytest.raises(ValueError, match='published-ledger'):
        published_ledger_path(settings=ProjectSettings())


def test_the_settings_given_are_the_ones_read(tmp_path):
    """Another project's settings: its ledger directory and published path, never ours."""
    published = ledger_row(commit=OLDER_COMMIT, committed_at=OLDER_COMMITTED_AT)
    clone = clone_with_published_ledger(
        tmp_path=tmp_path,
        ledger=ledger_text(rows=[published]),
        published_path='elsewhere/ledger.jsonl',
    )
    settings = ProjectSettings(
        published_ledger='origin/gh-pages:elsewhere/ledger.jsonl', ledger_directory='rows'
    )
    # Our ledger directory's row files would be read by our settings: not by these
    write_row_files(rows=[ledger_row()], directory=clone / LEDGER_DIRECTORY)

    theirs = generate_performance_page(
        project_root=clone,
        settings=settings,
        metrics_directory=tmp_path / 'theirs',
        pending_path=tmp_path / 'no-pending.jsonl',
        include_uncommitted_changes=True,
    )
    ours = generate_performance_page(
        project_root=clone,
        settings=PROJECT_SETTINGS,
        metrics_directory=tmp_path / 'ours',
        pending_path=tmp_path / 'no-pending.jsonl',
        include_uncommitted_changes=True,
    )

    assert (theirs.published_rows, theirs.repository_rows) == (1, 0)
    assert (ours.published_rows, ours.repository_rows) == (0, 1)


def test_a_deploys_pages_are_the_engines_published_build(tmp_path, mocker):
    """The hook's gh-deploy build writes what ``glitchygames performance-pages --published`` does.

    The same project (our settings: this repository's pyproject.toml), the same rows: a landed
    and an unlanded row file, a clean and a trial pending row. Only the snippet and the
    explorer's data are the script's.
    """
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    shutil.copy(PROJECT_ROOT / 'pyproject.toml', clone / 'pyproject.toml')
    pending = clone / PROJECT_SETTINGS.pending_ledger
    pending.parent.mkdir(parents=True)
    trial = ledger_row(measured_at='2026-10-26T09:00:00+00:00').model_copy(
        update={'run': with_uncommitted_changes(run(commit=NEWER_COMMIT))}
    )
    pending.write_text(ledger_text(rows=[ledger_row(), trial]), encoding='utf-8')
    performance_script = mkdocs_hooks.load_performance_script()
    mocker.patch.object(performance_script, 'PROJECT_ROOT', clone)
    mocker.patch.object(performance_script, 'METRICS_DIR', tmp_path / 'deployed')
    mocker.patch.object(performance_script, 'PENDING_LEDGER_PATH', pending)
    mocker.patch.object(mkdocs_hooks.BUILD_STATE, 'command', None)
    mkdocs_hooks.on_startup(command='gh-deploy', dirty=False)

    mkdocs_hooks.generate_performance_graphs()
    status = command.main([
        'performance-pages',
        str(tmp_path / 'tool'),
        '--published',
        '--project-root',
        str(clone),
    ])

    assert status == ExitCode.SUCCESS
    comparison = filecmp.dircmp(
        tmp_path / 'deployed', tmp_path / 'tool', ignore=[SNIPPET_NAME, EXPLORER_DATA_NAME]
    )
    assert (comparison.left_only, comparison.right_only, comparison.diff_files) == ([], [], [])
    assert len(comparison.same_files) == 2
    deployed = parse_ledger(text=(tmp_path / 'deployed' / LEDGER_NAME).read_text(encoding='utf-8'))
    assert not any(row.from_uncommitted_changes for row in deployed.rows)


def test_the_mkdocs_hook_stops_the_build_when_the_pending_ledger_cannot_be_read(tmp_path, mocker):
    """A pending ledger that is not UTF-8 becomes mkdocs's PluginError, naming the file."""
    pending = tmp_path / 'pending.jsonl'
    pending.write_bytes(b'\xff\xfe not a ledger\n')
    performance_script = mkdocs_hooks.load_performance_script()
    mocker.patch.object(performance_script, 'PROJECT_ROOT', tmp_path)
    mocker.patch.object(performance_script, 'METRICS_DIR', tmp_path / 'metrics')
    mocker.patch.object(performance_script, 'PENDING_LEDGER_PATH', pending)

    with pytest.raises(PluginError, match=f'{re.escape(str(pending))}: the ledger cannot be read'):
        mkdocs_hooks.generate_performance_graphs()


def latest_fps_cell(*, row: LedgerRow, paced: bool) -> str:
    """Return the FPS cell of a one-row series' line in the latest measurements table.

    Returns:
        The last cell, stripped.

    """
    series = PerformanceSeries(
        recording=row.recording,
        console_script=row.console_script,
        machine='Apple M4 Pro',
        paced=paced,
        rows=(row,),
    )
    header, _alignment, line = latest_table(series_list=[series])
    assert header.endswith('| FPS (5% low-high) |')
    return line.split('|')[-2].strip()


def test_a_replays_fps_is_its_headroom_with_its_5_percent_low_and_high():
    """1 / the mean processing time, then 1 / the slowest and fastest 5% means."""
    row = ledger_row(p50=0.002)
    assert row.summary is not None
    summary = row.summary.model_copy(
        update={
            'total_processing_seconds': 0.025,
            'slowest_5_percent_mean_processing_seconds': 0.004,
            'fastest_5_percent_mean_processing_seconds': 0.001,
        }
    )

    cell = latest_fps_cell(row=row.model_copy(update={'summary': summary}), paced=False)

    assert cell == '400 (250-1000)'


def test_a_replay_from_before_the_5_percent_means_shows_its_average_alone():
    """Summaries from before 2026-10-28 have no slices: the mean still gives the average."""
    cell = latest_fps_cell(row=ledger_row(p50=0.002), paced=False)

    assert cell == '500'


def test_a_live_runs_fps_is_what_it_achieved_from_its_frame_times():
    """A paced run's FPS is 1 / its frame times, not its processing times (as in the graphs)."""
    row = live_row()
    assert row.summary is not None
    assert row.summary.frame_time is not None
    frame_time = row.summary.frame_time.model_copy(
        update={
            'mean_seconds': 0.02,
            'slowest_5_percent_mean_seconds': 0.025,
            'fastest_5_percent_mean_seconds': 0.0125,
        }
    )
    summary = row.summary.model_copy(update={'frame_time': frame_time})

    cell = latest_fps_cell(row=row.model_copy(update={'summary': summary}), paced=True)

    assert cell == '50 (40-80)'


def test_a_live_run_without_a_mean_frame_time_has_an_empty_fps_cell():
    """Frame times from before their mean give no FPS; processing times are not substituted."""
    assert not latest_fps_cell(row=live_row(), paced=True)
    row = live_row()
    assert row.summary is not None
    without_frame_times = row.summary.model_copy(update={'frame_time': None})

    cell = latest_fps_cell(row=row.model_copy(update={'summary': without_frame_times}), paced=True)

    assert not cell
