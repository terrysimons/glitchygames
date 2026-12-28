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
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mkdocs.exceptions import PluginError
from scripts import generate_performance_graphs, mkdocs_hooks, performance_store
from scripts.generate_performance_graphs import (
    EXPLORER_DATA_NAME,
    LEDGER_NAME,
    MIRROR_DIRECTORY,
    PLACEMENT_MANIFEST_MODULE_NAME,
    PROJECT_ROOT,
    PROJECT_SETTINGS,
    ROW_SOURCE,
    SNIPPET_NAME,
    PageRequest,
    PlacementManifestError,
    RowLocation,
    RowSource,
    bucket_placed_rows,
    explorer_data,
    games_with_graphs,
    generate_pages_from,
    generate_performance_page,
    latest_table,
    machine_coverage,
    published_ledger_path,
    read_manifest,
)
from scripts.migrate_performance_rows import migrate
from scripts.placement_manifest import NO_COMMIT

from glitchygames.code_tree import commit_code_tree, staged_code_tree
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_history import FrameTimeSummary
from glitchygames.recording_metrics import (
    FrameProfile,
    LedgerOrigin,
    LedgerRow,
    PerformanceSeries,
    PlacedRow,
    ledger_text,
    parse_ledger,
    performance_series,
    write_row_files,
)
from glitchygames.replay.tools import command
from glitchygames.replay.tools.performance_pages import (
    PLOTLY_JS_URL,
    UnreadableLedgerError,
    ledger_file_name,
)
from glitchygames.replay.tools.settings import ProjectSettings, load_project_settings
from tests.explorer_site import make_explorer_site
from tests.ledger_repositories import clone_with_published_ledger, git
from tests.s3_bucket_fake import RowBucketFake
from tests.test_code_tree import LEDGER_DIRECTORY, PATHS
from tests.test_migrate_performance_rows import (
    MigrationFixture,
    add_every_kind_of_row,
    build_migration_history,
)
from tests.test_recording_metrics import (
    NEWER_COMMIT,
    OLDER_COMMIT,
    ledger_row,
    run,
    with_uncommitted_changes,
)

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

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


def test_the_git_history_page_needs_no_boto3(tmp_path, mocker):
    """The docs build before the cutover has no boto3: the script must not import the store.

    The script is loaded afresh by path (as the hook loads it) with boto3, botocore and the
    scripts that import them unimportable, then builds its default page.
    """
    mocker.patch.dict(sys.modules)
    for name in ('scripts.performance_store', 'scripts.migrate_performance_rows'):
        sys.modules.pop(name, None)
    mocker.patch.dict(sys.modules, {'boto3': None, 'botocore': None})
    fresh = mkdocs_hooks.load_script(
        path=Path(generate_performance_graphs.__file__),
        module_name='generate_performance_graphs_without_boto3',
    )
    metrics = tmp_path / 'metrics'

    page = fresh.generate_performance_page(
        project_root=tmp_path,
        settings=PROJECT_SETTINGS,
        metrics_directory=metrics,
        pending_path=tmp_path / 'none.jsonl',
        include_uncommitted_changes=False,
    )

    assert page.source is fresh.RowSource.GIT_HISTORY
    assert 'No measurements yet' in (metrics / SNIPPET_NAME).read_text(encoding='utf-8')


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


def clone_with_measured_rows(*, tmp_path: Path) -> tuple[Path, LedgerRow, LedgerRow, str]:
    """Commit a code change carrying two row files: one of its own code tree, one of another.

    The first landed (its tree is the commit's code tree); the second names a tree no commit
    has (an intermediate commit's, or a branch's that was behind main).

    Returns:
        The clone, the landed row, the unlanded row and the commit the first landed in.

    """
    clone = clone_with_published_ledger(tmp_path=tmp_path, ledger='')
    code = clone / 'src' / 'glitchygames' / 'world.py'
    code.parent.mkdir(parents=True, exist_ok=True)
    code.write_text('gravity = 9.8\n', encoding='utf-8')
    git(repository=clone, arguments=['add', 'src/glitchygames/world.py'])
    tree = staged_code_tree(repository=clone, paths=PATHS)
    landed = ledger_row(measured_at='2026-10-25T10:00:00+00:00').model_copy(
        update={'code_tree': tree, 'allowed_uncommitted_changes': True}
    )
    unlanded = ledger_row(measured_at='2026-10-25T09:00:00+00:00').model_copy(
        update={'code_tree': '2' * 40, 'allowed_uncommitted_changes': True}
    )
    write_row_files(rows=[landed, unlanded], directory=clone / LEDGER_DIRECTORY)
    git(repository=clone, arguments=['add', LEDGER_DIRECTORY])
    git(repository=clone, arguments=['commit', '--quiet', '-m', 'Gravity, measured'])
    commit = git(repository=clone, arguments=['rev-parse', 'HEAD']).strip()
    return clone, landed, unlanded, commit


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
    assert [row.code_tree for row in merged] == [landed.code_tree]
    assert merged[0].commit == commit
    assert 'Generated from 1 ledger rows (2 in the repository, 0 published, 0 pending)' in (
        (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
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


MAIN_COMMITS = {
    NEWER_COMMIT: '2026-10-23T12:00:00-07:00',
    OLDER_COMMIT: OLDER_COMMITTED_AT,
}


def write_mirror(
    *,
    mirror: Path,
    rows: list[LedgerRow],
    manifest: dict[str, str] | None = None,
    without_manifest: bool = False,
) -> dict[str, LedgerRow]:
    """Fill a mirror the way ``performance_store.sync_down`` does: each row at its key.

    Args:
        mirror: The mirror's root.
        rows: The rows to hold, each under ``performance_store.row_key``.
        manifest: Object key -> main commit lines of ``history/v1/placements.jsonl`` (none: an
            empty manifest file, as the migration leaves for a mirror with no placed rows).
        without_manifest: Write no manifest file at all (a sync without ``--include-placements``).

    Returns:
        Each row, by its object key.

    """
    by_key = {performance_store.row_key(row=row): row for row in rows}
    for key, row in by_key.items():
        path = mirror / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ledger_text(rows=[row]), encoding='utf-8')
    if manifest is None and not without_manifest:
        manifest = {}
    if manifest is not None:
        path = mirror / performance_store.PLACEMENTS_KEY
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            ''.join(
                json.dumps({'commit': commit, 'key': key}, sort_keys=True) + '\n'
                for key, commit in sorted(manifest.items())
            ),
            encoding='utf-8',
        )
    return by_key


def test_the_mirror_layout_is_the_stores():
    """The script can't import the store (mkdocs loads it by path): its copies must agree."""
    assert MIRROR_DIRECTORY == PROJECT_ROOT / performance_store.DEFAULT_MIRROR
    assert performance_store.PLACEMENTS_KEY.startswith('history/')


def test_git_history_is_still_the_default_source():
    """The cutover (sub-plan 5, Task 6) flips this, in its own pull request."""
    assert ROW_SOURCE is RowSource.GIT_HISTORY


def test_a_main_commits_row_is_shown_at_that_commit(tmp_path):
    """A row recording a commit on main is placed at it, dated by main's history."""
    row = ledger_row(commit=OLDER_COMMIT, committed_at='2020-01-01T00:00:00+00:00')
    write_mirror(mirror=tmp_path, rows=[row])

    placement = bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)

    (placed,) = placement.rows
    assert (placed.commit, placed.committed_at) == (OLDER_COMMIT, OLDER_COMMITTED_AT)
    assert placed.row.key == row.key
    assert (placement.commit_placed, placement.manifest_placed) == (1, 0)


def test_a_branch_commits_row_is_not_shown(tmp_path):
    """A squash merge discards a branch's commits, so a row recording one has no place on main."""
    write_mirror(mirror=tmp_path, rows=[ledger_row(commit='f' * 40)])

    placement = bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)

    assert placement.rows == ()
    assert placement.counts.dropped_off_main == 1


def test_a_row_with_uncommitted_changes_is_not_shown(tmp_path):
    """A trial on a main commit measured other code than that commit's."""
    trial = ledger_row(commit=NEWER_COMMIT).model_copy(
        update={'run': with_uncommitted_changes(run(commit=NEWER_COMMIT))}
    )
    write_mirror(mirror=tmp_path, rows=[trial])

    placement = bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)

    assert placement.rows == ()
    assert placement.counts.dropped_uncommitted == 1


def test_a_historical_row_is_shown_at_its_manifest_commit_whatever_it_recorded(tmp_path):
    """The manifest wins: a row recording a branch commit, and one marked uncommitted."""
    on_a_branch = ledger_row(commit='f' * 40, measured_at='2026-10-22T08:00:00+00:00')
    uncommitted = ledger_row(commit=NEWER_COMMIT, measured_at='2026-10-22T09:00:00+00:00')
    uncommitted = uncommitted.model_copy(
        update={'run': with_uncommitted_changes(run(commit=NEWER_COMMIT))}
    )
    keyed = write_mirror(mirror=tmp_path, rows=[on_a_branch, uncommitted])
    by_row = {row.key: key for key, row in keyed.items()}
    write_mirror(
        mirror=tmp_path,
        rows=[],
        manifest={by_row[on_a_branch.key]: OLDER_COMMIT, by_row[uncommitted.key]: OLDER_COMMIT},
    )

    placement = bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)

    assert {(placed.row.key, placed.commit) for placed in placement.rows} == {
        (on_a_branch.key, OLDER_COMMIT),
        (uncommitted.key, OLDER_COMMIT),
    }
    assert {placed.committed_at for placed in placement.rows} == {OLDER_COMMITTED_AT}
    assert (placement.manifest_placed, placement.commit_placed) == (2, 0)


def test_a_manifest_commit_not_on_main_shows_the_row_as_recorded(tmp_path):
    """A manifest naming a commit main lacks: the row stays as today's page shows it.

    Owner, 2026-12-28: the page from the bucket matches today's page, which shows a published row
    whose commit never landed on main (the migration's rehearsal: 34 rows) as it was recorded.
    """
    row = ledger_row(commit=NEWER_COMMIT)
    keyed = write_mirror(mirror=tmp_path, rows=[row])
    (key,) = keyed
    write_mirror(mirror=tmp_path, rows=[], manifest={key: 'e' * 40})

    placement = bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)

    assert placement.rows == (PlacedRow(row=row, commit=None, committed_at=None),)
    assert placement.counts.placed == placement.manifest_placed == 1
    assert placement.counts.dropped_off_main == 0


@pytest.mark.expected_log(
    'WARNING', 'scripts.generate_performance_graphs', 'placements manifest names'
)
def test_a_manifest_key_the_mirror_lacks_is_counted_not_shown(tmp_path):
    """A line naming a key the sync did not bring: logged and counted, the build goes on."""
    row = ledger_row(commit=NEWER_COMMIT)
    write_mirror(mirror=tmp_path, rows=[row])
    missing = f'{performance_store.ROWS_PREFIX}macos-arm64/apple-m4-max/{"a" * 40}/x/1.json'
    write_mirror(mirror=tmp_path, rows=[], manifest={missing: OLDER_COMMIT})

    placement = bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)

    assert placement.manifest_missing == 1
    assert [placed.row.key for placed in placement.rows] == [row.key]


def test_without_a_manifest_no_row_objects_is_an_empty_placement(tmp_path):
    """A mirror with neither rows nor a manifest has nothing to place: not an error."""
    assert read_manifest(mirror=tmp_path) == {}
    assert bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS).rows == ()


def test_row_objects_without_a_manifest_are_refused_naming_it(tmp_path):
    """Review of 2026-12-28: no manifest would silently drop every off-main and no-commit row."""
    write_mirror(mirror=tmp_path, rows=[ledger_row(commit=NEWER_COMMIT)], without_manifest=True)

    assert read_manifest(mirror=tmp_path) == {}
    with pytest.raises(PlacementManifestError, match=r'no placements manifest.*placements\.jsonl'):
        bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)


def write_manifest_lines(*, mirror: Path, lines: list[str]) -> None:
    """Write the mirror's manifest from these lines."""
    path = mirror / performance_store.PLACEMENTS_KEY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(f'{line}\n' for line in lines), encoding='utf-8')


@pytest.mark.parametrize(
    'bad_line',
    ['not json', '{"key": "a"}', json.dumps({'commit': 'b', 'key': 'k'})],
    ids=['not-json', 'no-commit-field', 'commit-is-no-hash'],
)
def test_a_manifest_line_that_is_not_a_placement_line_is_refused(tmp_path, bad_line):
    """An invalid line is a refusal naming its number, not a warning with a fallback."""
    good = json.dumps({'commit': 'b' * 40, 'key': 'k'})
    write_manifest_lines(mirror=tmp_path, lines=[good, '', bad_line])

    with pytest.raises(PlacementManifestError, match=r'line 3 of the placements manifest'):
        read_manifest(mirror=tmp_path)


def test_a_key_named_twice_in_the_manifest_is_refused(tmp_path):
    """Two lines for one row would place it by whichever came last."""
    lines = [
        json.dumps({'commit': 'b' * 40, 'key': 'k'}),
        json.dumps({'commit': 'c' * 40, 'key': 'k'}),
    ]
    write_manifest_lines(mirror=tmp_path, lines=lines)

    with pytest.raises(PlacementManifestError, match=r'line 2 .* names k a second time'):
        read_manifest(mirror=tmp_path)


def test_the_hook_stops_a_bucket_build_whose_manifest_is_missing(tmp_path, mocker):
    """The build says what is missing: mkdocs's PluginError, nothing written."""
    performance_script = mkdocs_hooks.load_performance_script()
    mirror = tmp_path / 'mirror'
    write_mirror(mirror=mirror, rows=[ledger_row(commit=NEWER_COMMIT)], without_manifest=True)
    mocker.patch.object(performance_script, 'ROW_SOURCE', RowSource.BUCKET)
    mocker.patch.object(performance_script, 'MIRROR_DIRECTORY', mirror)
    mocker.patch.object(performance_script, 'METRICS_DIR', tmp_path / 'metrics')
    mocker.patch.object(performance_script, 'PENDING_LEDGER_PATH', tmp_path / 'none.jsonl')
    mocker.patch.object(performance_script, 'landed_commits', return_value=MAIN_COMMITS)

    with pytest.raises(PluginError, match=r'Could not generate.*no placements manifest'):
        mkdocs_hooks.generate_performance_graphs()
    assert not (tmp_path / 'metrics').exists()


PI_CPU_MODEL = 'Raspberry Pi 4'


class MainHistory:
    """A clone whose ``origin/main`` holds a code commit, then a docs-only one (the tip).

    Attributes:
        clone: The repository.
        code_commit: The commit that changed the code.
        tip_commit: The docs-only commit after it: main's tip.
        code_tree: The code tree of both (a docs-only commit leaves it alone).
        earlier_code_tree: The code tree before the code commit.

    """

    def __init__(self, *, tmp_path: Path) -> None:
        """Commit a code change, then a README change, and call that main."""
        self.clone = clone_with_published_ledger(tmp_path=tmp_path, ledger='')
        paths = PROJECT_SETTINGS.code_tree_paths
        self.earlier_code_tree = commit_code_tree(
            repository=self.clone, commit='origin/main', paths=paths
        )
        code = self.clone / 'src' / 'glitchygames' / 'world.py'
        code.parent.mkdir(parents=True, exist_ok=True)
        code.write_text('gravity = 9.8\n', encoding='utf-8')
        git(repository=self.clone, arguments=['add', 'src/glitchygames/world.py'])
        git(repository=self.clone, arguments=['commit', '--quiet', '-m', 'Gravity'])
        self.code_commit = git(repository=self.clone, arguments=['rev-parse', 'HEAD']).strip()
        (self.clone / 'README').write_text('docs only\n', encoding='utf-8')
        git(repository=self.clone, arguments=['commit', '--quiet', '-am', 'Docs'])
        self.tip_commit = git(repository=self.clone, arguments=['rev-parse', 'HEAD']).strip()
        git(repository=self.clone, arguments=['update-ref', 'refs/remotes/origin/main', 'HEAD'])
        self.code_tree = commit_code_tree(repository=self.clone, commit='HEAD', paths=paths)
        assert self.code_tree != self.earlier_code_tree

    def row(self, *, cpu_model: str, measured_at: str, code_tree: str | None = None) -> LedgerRow:
        """Return a row of a machine measured clean at the code commit.

        Returns:
            The row, naming ``code_tree`` (this history's current one unless given).

        """
        row = ledger_row(commit=self.code_commit, measured_at=measured_at)
        return row.model_copy(
            update={
                'run': run(commit=self.code_commit, measured_at=measured_at, cpu_model=cpu_model),
                'code_tree': self.code_tree if code_tree is None else code_tree,
            }
        )

    def request(self, *, tmp_path: Path, include_uncommitted_changes: bool = False) -> PageRequest:
        """Return a build of this clone into tmp_path.

        Returns:
            The request.

        """
        return PageRequest(
            project_root=self.clone,
            settings=PROJECT_SETTINGS,
            metrics_directory=tmp_path / 'metrics',
            pending_path=tmp_path / 'no-pending.jsonl',
            include_uncommitted_changes=include_uncommitted_changes,
        )


def test_the_pull_request_placeholder_passes_the_explorer_check(tmp_path):
    """A bucket build with no synced copy writes no AWS-backed page, and the hook accepts it."""
    metrics = tmp_path / 'metrics'
    metrics.mkdir()
    (metrics / 'gone-golden.html').write_text('old', encoding='utf-8')
    request = PageRequest(
        project_root=tmp_path,
        settings=PROJECT_SETTINGS,
        metrics_directory=metrics,
        pending_path=tmp_path / 'no-pending.jsonl',
        include_uncommitted_changes=False,
    )

    page = generate_pages_from(
        request=request,
        rows_from=RowLocation(source=RowSource.BUCKET, mirror=tmp_path / 'never-synced'),
    )

    assert (page.synced, page.rows) == (False, 0)
    assert page.removed == ('gone-golden.html',)
    snippet = (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
    assert 'not in this build' in snippet
    data = json.loads((metrics / EXPLORER_DATA_NAME).read_text(encoding='utf-8'))
    assert data['recordings'] == []
    assert 'No synced measurements' in data['placeholder']
    site = make_explorer_site(tmp_path / 'site')
    (site / 'quality' / 'performance' / 'index.html').write_text(
        f'<div class="md-content">{snippet}</div>', encoding='utf-8'
    )
    (site / 'quality' / 'metrics' / EXPLORER_DATA_NAME).write_bytes(
        (metrics / EXPLORER_DATA_NAME).read_bytes()
    )
    assert mkdocs_hooks.missing_explorer_files(site_directory=site) == []


def test_the_script_shows_a_placeholders_notice_in_the_explorers_place():
    """Without this the explorer would say "No measurements yet." for a build that read none."""
    script = (PROJECT_ROOT / 'docs' / 'js' / 'performance.js').read_text(encoding='utf-8')

    assert re.search(
        r'if \(data\.placeholder\) \{\s*root\.textContent = data\.placeholder;\s*return null;',
        script,
    )


def test_the_page_says_what_it_was_built_from(tmp_path, monkeypatch):
    """The row count and the newest row's time; never the bucket's name or the account."""
    monkeypatch.setenv(performance_store.ACCOUNT_VARIABLE, '123456789012')
    monkeypatch.setenv(performance_store.BUCKET_VARIABLE, 'a-stand-in-bucket-name')
    history = MainHistory(tmp_path=tmp_path)
    mirror = tmp_path / 'mirror'
    write_mirror(
        mirror=mirror,
        rows=[
            history.row(cpu_model='Apple M4 Max', measured_at='2026-10-23T20:00:00+00:00'),
            history.row(cpu_model=PI_CPU_MODEL, measured_at='2026-10-24T01:30:00+00:00'),
        ],
    )

    page = generate_pages_from(
        request=history.request(tmp_path=tmp_path),
        rows_from=RowLocation(source=RowSource.BUCKET, mirror=mirror),
    )

    assert (page.source, page.rows, page.placed_rows) == (RowSource.BUCKET, 2, 2)
    assert page.newest_measured_at == '2026-10-24T01:30:00+00:00'
    metrics = tmp_path / 'metrics'
    snippet = (metrics / SNIPPET_NAME).read_text(encoding='utf-8')
    assert (
        'Built from 2 measurements in the performance store, the newest measured at '
        '2026-10-24T01:30:00+00:00.'
    ) in snippet
    for path in metrics.iterdir():
        text = path.read_text(encoding='utf-8')
        assert '123456789012' not in text, path.name
        assert 'a-stand-in-bucket-name' not in text, path.name


def test_a_machine_without_the_tips_rows_is_named_behind_main(tmp_path):
    """The Pi measured before the code changed: "no measurement for <tip> yet", and its newest."""
    history = MainHistory(tmp_path=tmp_path)
    mirror = tmp_path / 'mirror'
    write_mirror(
        mirror=mirror,
        rows=[
            history.row(cpu_model='Apple M4 Max', measured_at='2026-10-23T20:00:00+00:00'),
            history.row(
                cpu_model=PI_CPU_MODEL,
                measured_at='2026-10-23T21:00:00+00:00',
                code_tree=history.earlier_code_tree,
            ),
        ],
    )

    page = generate_pages_from(
        request=history.request(tmp_path=tmp_path),
        rows_from=RowLocation(source=RowSource.BUCKET, mirror=mirror),
    )

    assert [(machine.machine, machine.has_tip_code_tree) for machine in page.behind_main] == [
        (PI_CPU_MODEL, False)
    ]
    snippet = (tmp_path / 'metrics' / SNIPPET_NAME).read_text(encoding='utf-8')
    assert (
        f'- {PI_CPU_MODEL}: no measurement for `{history.tip_commit[:7]}` yet '
        f'(newest: `{history.code_commit[:7]}`)'
    ) in snippet
    assert 'Apple M4 Max: no measurement' not in snippet


def test_a_machine_with_the_tips_code_tree_is_not_behind_after_a_docs_only_merge(tmp_path):
    """Its rows are at the code commit; the tip only changed the README: same tree, current."""
    history = MainHistory(tmp_path=tmp_path)
    mirror = tmp_path / 'mirror'
    write_mirror(
        mirror=mirror,
        rows=[history.row(cpu_model=PI_CPU_MODEL, measured_at='2026-10-23T21:00:00+00:00')],
    )

    page = generate_pages_from(
        request=history.request(tmp_path=tmp_path),
        rows_from=RowLocation(source=RowSource.BUCKET, mirror=mirror),
    )

    assert page.behind_main == ()
    assert 'no measurement for' not in (tmp_path / 'metrics' / SNIPPET_NAME).read_text(
        encoding='utf-8'
    )


def place_one(*, row: LedgerRow, commit: str) -> PlacedRow:
    """Return the row placed at a commit dated 2026-10-24.

    Returns:
        The placed row.

    """
    return PlacedRow(row=row, commit=commit, committed_at='2026-10-24T00:00:00+00:00')


def test_a_machine_with_rows_at_the_tip_commit_itself_is_not_behind():
    """Placed at the tip: current, whatever code tree its row names."""
    tip = 'c' * 40
    row = ledger_row(commit=tip).model_copy(update={'code_tree': '4' * 40})

    (coverage,) = machine_coverage(
        rows=[place_one(row=row, commit=tip)], tip_commit=tip, tip_code_tree='5' * 40
    )

    assert coverage.has_tip_code_tree
    assert coverage.newest_commit == tip


def test_a_row_shown_as_recorded_with_no_commit_reaches_no_commit():
    """A row placed at no commit says nothing of how far its machine has measured."""
    tip_tree = '5' * 40
    row = ledger_row(commit=None).model_copy(update={'code_tree': tip_tree})
    unplaced = PlacedRow(row=row, commit=None, committed_at=None)
    placed = place_one(row=ledger_row(commit=OLDER_COMMIT), commit=OLDER_COMMIT)

    (coverage,) = machine_coverage(
        rows=[unplaced, placed], tip_commit='9' * 40, tip_code_tree=tip_tree
    )

    assert coverage.newest_commit == OLDER_COMMIT
    assert not coverage.has_tip_code_tree
    assert machine_coverage(rows=[unplaced], tip_commit='9' * 40, tip_code_tree=tip_tree) == []


def test_the_newest_commit_of_a_machine_is_the_latest_by_date_not_by_order():
    """Rows come in any order, and dates carry offsets: the newest instant wins."""
    row = ledger_row(commit=NEWER_COMMIT)
    earlier = place_one(row=row, commit=OLDER_COMMIT)
    later = earlier.model_copy(
        update={'commit': NEWER_COMMIT, 'committed_at': '2026-10-24T00:00:00+08:00'}
    )
    # 2026-10-24T00:00+08:00 is 2026-10-23T16:00Z: before the earlier row's 2026-10-24T00:00Z
    (coverage,) = machine_coverage(
        rows=[earlier, later], tip_commit='9' * 40, tip_code_tree='8' * 40
    )

    assert coverage.newest_commit == OLDER_COMMIT


def test_the_git_history_source_places_no_rows_and_notes_no_machine(tmp_path):
    """The two sources share the engine's pages; only the bucket's counts say placed rows."""
    history = MainHistory(tmp_path=tmp_path)
    git_page = generate_pages_from(
        request=history.request(tmp_path=tmp_path),
        rows_from=RowLocation(source=RowSource.GIT_HISTORY, mirror=tmp_path / 'ignored'),
    )

    assert (git_page.source, git_page.placed_rows, git_page.behind_main) == (
        RowSource.GIT_HISTORY,
        0,
        (),
    )
    assert 'Generated from 0 ledger rows' in (tmp_path / 'metrics' / SNIPPET_NAME).read_text(
        encoding='utf-8'
    )


def test_a_row_object_that_cannot_be_read_stops_the_build(tmp_path):
    """A skipped object would read as a measurement that never happened."""
    mirror = tmp_path / 'mirror'
    object_path = mirror / performance_store.ROWS_PREFIX / 'macos-arm64' / 'm' / 'history' / 'r'
    object_path.mkdir(parents=True)
    (object_path / '1.json').write_bytes(b'\xff\xfe')

    with pytest.raises(UnreadableLedgerError, match=r'1\.json'):
        bucket_placed_rows(mirror=mirror, main_commits={})


@pytest.mark.expected_log('WARNING', 'scripts.generate_performance_graphs', 'synced rows')
def test_an_unreadable_line_in_a_row_object_is_skipped_and_counted(tmp_path):
    """The object's readable rows are still shown; the line that is no row is logged."""
    row = ledger_row(commit=NEWER_COMMIT)
    (key,) = write_mirror(mirror=tmp_path, rows=[row])
    path = tmp_path / key
    path.write_text(path.read_text(encoding='utf-8') + 'not a row\n', encoding='utf-8')

    placement = bucket_placed_rows(mirror=tmp_path, main_commits=MAIN_COMMITS)

    assert [placed.row.key for placed in placement.rows] == [row.key]


def migrated_mirror(*, history: MigrationFixture, mirror: Path, tmp_path: Path) -> None:
    """Migrate a history into the bucket's fake and sync it down, as ``sync_down`` would.

    Args:
        history: The repository whose rows are migrated.
        mirror: Where the synced copy goes.
        tmp_path: A folder for the migration's archive.

    """
    bucket = RowBucketFake()
    migrate(
        repository=history.clone,
        worktrees=(),
        bucket=bucket,
        benchmarks_directory=tmp_path / 'no-benchmarks',
        account_check=lambda: None,
    )
    for key, body in bucket.objects.items():
        path = mirror / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)


def pages_directory(*, source: RowSource, tmp_path: Path) -> Path:
    """Return the folder a source's pages are built in.

    Returns:
        The folder.

    """
    return tmp_path / f'{source}-pages'


def pages_built_from(
    *,
    history: MigrationFixture,
    source: RowSource,
    mirror: Path,
    tmp_path: Path,
    mocker: MockerFixture,
) -> tuple[LedgerRow, ...]:
    """Build a history's published pages from one row source, through the hook's own call.

    ``generate_performance_page`` is what the mkdocs hook calls; it reads ``ROW_SOURCE`` and
    ``MIRROR_DIRECTORY`` from the script's module, so they are set here as the hook finds them.

    Returns:
        The rows of the ledger file it wrote, in the source's own folder (``pages_directory``).

    """
    settings = load_project_settings(project_root=history.clone)
    mocker.patch.object(generate_performance_graphs, 'ROW_SOURCE', source)
    mocker.patch.object(generate_performance_graphs, 'MIRROR_DIRECTORY', mirror)
    directory = pages_directory(source=source, tmp_path=tmp_path)
    generate_performance_page(
        project_root=history.clone,
        settings=settings,
        metrics_directory=directory,
        pending_path=tmp_path / 'no-pending.jsonl',
        include_uncommitted_changes=False,
    )
    ledger_file = directory / ledger_file_name(settings=settings)
    return parse_ledger(text=ledger_file.read_text(encoding='utf-8')).rows


def written_files(*, directory: Path) -> dict[str, bytes]:
    """Return every file under a directory, by its path inside it.

    Returns:
        Relative path -> bytes.

    """
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in sorted(directory.rglob('*'))
        if path.is_file()
    }


def shown_at(*, row: LedgerRow) -> tuple[str | None, str | None]:
    """Return the commit and commit date a row is drawn at.

    Returns:
        The commit and its date, None for each the row lacks.

    """
    revision = row.run.game_or_engine_revision
    return row.commit, None if revision is None else revision.committed_at


def test_the_page_from_the_bucket_places_every_row_where_the_page_from_git_does(tmp_path, mocker):
    """Both sources give one row per ``LedgerRow.key``, at the same commit and date.

    The set: a landed row, a history row, a gh-pages-only row, a row file that did not land but
    is published, history rows off main, a row file that did not land and is not published, a
    dirty history row, and a commitless row. Both pages are built through the hook's own call
    (``generate_performance_page``, the row source set as the hook finds it) and everything
    written must be the same bytes: the ledger file, every graph page, the explorer data and the
    snippet. Neither page draws the commitless row on a graph.
    """
    history = build_migration_history(tmp_path=tmp_path)
    extra = add_every_kind_of_row(history=history)
    mirror = tmp_path / 'mirror'
    migrated_mirror(history=history, mirror=mirror, tmp_path=tmp_path)

    git_rows = pages_built_from(
        history=history,
        source=RowSource.GIT_HISTORY,
        mirror=mirror,
        tmp_path=tmp_path,
        mocker=mocker,
    )
    bucket_rows = pages_built_from(
        history=history,
        source=RowSource.BUCKET,
        mirror=mirror,
        tmp_path=tmp_path,
        mocker=mocker,
    )

    by_key_git = {row.key: row for row in git_rows}
    by_key_bucket = {row.key: row for row in bucket_rows}
    assert by_key_git.keys() == by_key_bucket.keys()
    assert len(git_rows) == len(bucket_rows)
    for key, row in by_key_git.items():
        assert shown_at(row=by_key_bucket[key]) == shown_at(row=row), key
    assert extra.no_commit.key in by_key_bucket
    assert extra.no_commit.key not in {
        point.key
        for series in performance_series(rows=bucket_rows, recording_renames={})
        for point in series.rows
    }
    git_files = written_files(
        directory=pages_directory(source=RowSource.GIT_HISTORY, tmp_path=tmp_path)
    )
    bucket_files = written_files(
        directory=pages_directory(source=RowSource.BUCKET, tmp_path=tmp_path)
    )
    # Only the snippet's first line, where the rows came from, may differ
    git_lines = git_files.pop(SNIPPET_NAME).decode().splitlines(keepends=True)
    bucket_lines = bucket_files.pop(SNIPPET_NAME).decode().splitlines(keepends=True)
    assert git_files == bucket_files
    assert git_lines[1:] == bucket_lines[1:]
    assert git_lines[0].startswith('Generated from 7 ledger rows')
    assert bucket_lines[0].startswith('Built from 7 measurements')


def test_a_no_commit_line_keeps_the_row_in_the_ledger_file_and_off_every_graph(tmp_path, mocker):
    """A row the manifest places at ``NO_COMMIT`` is in the written ledger file, on no graph.

    As on today's page: ``performance_series`` leaves out a row with no commit, and the ledger
    file the page writes keeps it, as recorded: no invented commit and no invented date.
    """
    history = build_migration_history(tmp_path=tmp_path)
    extra = add_every_kind_of_row(history=history)
    mirror = tmp_path / 'mirror'
    migrated_mirror(history=history, mirror=mirror, tmp_path=tmp_path)
    manifest_text = (mirror / performance_store.PLACEMENTS_KEY).read_text(encoding='utf-8')
    assert f'"commit":"{NO_COMMIT}"' in manifest_text, 'the migration wrote the line'

    rows = pages_built_from(
        history=history,
        source=RowSource.BUCKET,
        mirror=mirror,
        tmp_path=tmp_path,
        mocker=mocker,
    )

    written = {row.key: row for row in rows}
    assert written[extra.no_commit.key] == extra.no_commit
    assert written[extra.no_commit.key].commit is None
    drawn = {
        point.key
        for series in performance_series(rows=rows, recording_renames={})
        for point in series.rows
    }
    assert extra.no_commit.key not in drawn
    assert drawn, 'the other rows are drawn'


def test_a_manifest_module_that_cannot_be_loaded_is_refused(mocker, tmp_path):
    """The manifest's format module is found beside the script; one that cannot load is named."""
    mocker.patch.dict(sys.modules)
    sys.modules.pop(PLACEMENT_MANIFEST_MODULE_NAME, None)
    write_mirror(mirror=tmp_path, rows=[], manifest={})
    mocker.patch.object(importlib.util, 'spec_from_file_location', return_value=None)

    with pytest.raises(ImportError, match=r'placement_manifest\.py'):
        read_manifest(mirror=tmp_path)
