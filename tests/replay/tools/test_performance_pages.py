"""The ``performance-pages`` tool (replay/tools/performance_pages.py): the ledger's graph pages.

Moved from tests/test_generate_performance_graphs.py with the rendering half of
scripts/generate_performance_graphs.py and its source merge (Part 3, Stage D, Task D7), on
stand-ins: a stand-in project's settings (another ledger directory, published path and pending
ledger than ours) and a stand-in game's recordings and console script. The published ledger
comes from a throwaway repository whose ``origin`` has a ``gh-pages`` branch
(tests/ledger_repositories.py); nothing here touches this repository's remotes or the network.
The docs snippet our site includes stays the script's (tests/test_generate_performance_graphs.py).

Design: plans/2026-10-23-recording-metrics-1-frame-performance-history.md.
"""

from __future__ import annotations

import errno
import filecmp
import json
import os
import re
import shutil
import sys
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.__main__ import PYGAME_BANNER_VARIABLE
from glitchygames.code_tree import LandedHistoryError
from glitchygames.exit_codes import ExitCode
from glitchygames.machine_state import MachineState, PowerSource
from glitchygames.process import OutputCapture, run_command
from glitchygames.recording_history import FrameTimeSummary
from glitchygames.recording_metrics import (
    FrameProfile,
    LedgerOrigin,
    LedgerRow,
    PlacedRow,
    ledger_text,
    parse_ledger,
    performance_series,
    relabelled_row,
    write_row_files,
)
from glitchygames.replay.tools import command, performance_pages
from glitchygames.replay.tools.performance_pages import (
    DEFAULT_LEDGER_NAME,
    PLOTLY_JS_URL,
    FpsPoint,
    LedgerInputs,
    fps_point,
    graph_page_name,
    machine_name,
    merged_ledger,
    recording_charts,
    write_performance_pages,
)
from glitchygames.replay.tools.registry import tool_named
from glitchygames.replay.tools.settings import (
    GITIGNORE_FILE_NAME,
    LOCAL_DIRECTORY_NAME,
    ProjectSettings,
)
from tests.ledger_repositories import clone_with_published_ledger, git
from tests.replay.tools.test_report import hand_built_recording
from tests.stand_in_games import (
    RECORD_TIMEOUT_SECONDS,
    GameThatIsNeverBuilt,
    use_stand_in_game,
    write_stand_in_game,
)
from tests.test_recording_metrics import (
    NEWER_COMMIT,
    OLDER_COMMIT,
    ledger_row,
    run,
    with_uncommitted_changes,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.stand_in_games import StandInGame

# A stand-in game's console script and recordings (its golden, and a bundled demo)
STAND_IN_CONSOLE_SCRIPT = 'stand-in-rally'
GOLDEN = 'tests/fixtures/replays/stand-in-rally/golden.jsonl.gz'
DEMO = 'src/stand_in_rally/demos/serve.jsonl.gz'
# A stand-in project's settings, none of them ours: where it publishes its ledger, where its
# rows wait, where its row files are, and what its code tree holds
STAND_IN_PUBLISHED_LEDGER_PATH = 'site/numbers/ledger.jsonl'
STAND_IN_PUBLISHED_LEDGER = f'origin/gh-pages:{STAND_IN_PUBLISHED_LEDGER_PATH}'
STAND_IN_PENDING_LEDGER = 'waiting/pending.jsonl'
STAND_IN_LEDGER_DIRECTORY = 'measured-rows'
STAND_IN_SETTINGS = ProjectSettings(
    published_ledger=STAND_IN_PUBLISHED_LEDGER,
    pending_ledger=STAND_IN_PENDING_LEDGER,
    ledger_directory=STAND_IN_LEDGER_DIRECTORY,
    measured_paths=('src',),
)
STAND_IN_PYPROJECT = (
    '[tool.glitchygames]\n'
    f'published-ledger = {STAND_IN_PUBLISHED_LEDGER!r}\n'
    f'pending-ledger = {STAND_IN_PENDING_LEDGER!r}\n'
    f'ledger-directory = {STAND_IN_LEDGER_DIRECTORY!r}\n'
    "measured-paths = ['src']\n"
)
# The published ledger's file name, which the pages' directory holds
STAND_IN_LEDGER_NAME = 'ledger.jsonl'
OLDER_COMMITTED_AT = '2026-10-22T12:00:00-07:00'
OLDER_PROFILE = FrameProfile(
    frame_count=4, max_microseconds=(100, 200, None, 400), scene_runs=((0, 'Game'), (3, 'Pause'))
)
NEWER_PROFILE = FrameProfile(
    frame_count=4, max_microseconds=(150, 250, 350, 450), scene_runs=((0, 'Game'),)
)


def stand_in_row(**fields) -> LedgerRow:
    """Return a ledger row of the stand-in game (``ledger_row``'s, with its golden by default).

    Returns:
        The row.

    """
    fields.setdefault('recording', GOLDEN)
    return ledger_row(**fields).model_copy(update={'console_script': STAND_IN_CONSOLE_SCRIPT})


def page_charts(*, path: Path) -> dict:
    """Return the charts a graph page plots.

    Returns:
        The charts' JSON.

    """
    match = re.search(r'const charts = (.*);\n', path.read_text(encoding='utf-8'))
    assert match is not None
    return json.loads(match.group(1))


def live_row() -> LedgerRow:
    """Return a paced live run of the golden with its frame times.

    Returns:
        The row.

    """
    row = stand_in_row(commit=OLDER_COMMIT, committed_at=OLDER_COMMITTED_AT)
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

    The clone is a stand-in project: its pyproject.toml holds the stand-in settings.

    Returns:
        The clone (its origin/gh-pages publishes the ledger), the pending file and the rows.

    """
    older = stand_in_row(
        commit=OLDER_COMMIT,
        committed_at=OLDER_COMMITTED_AT,
        measured_at='2026-10-22T21:00:00+00:00',
        p50=0.001,
    ).model_copy(update={'profile': OLDER_PROFILE})
    newer = stand_in_row(p50=0.002).model_copy(
        update={
            'run': with_uncommitted_changes(run(commit=NEWER_COMMIT)),
            'profile': NEWER_PROFILE,
        }
    )
    demo = stand_in_row(recording=DEMO)
    clone = clone_with_published_ledger(
        tmp_path=tmp_path,
        ledger=ledger_text(rows=[older, live_row()]) + 'unreadable\n',
        published_path=STAND_IN_PUBLISHED_LEDGER_PATH,
    )
    (clone / 'pyproject.toml').write_text(STAND_IN_PYPROJECT, encoding='utf-8')
    pending = clone / STAND_IN_PENDING_LEDGER
    pending.parent.mkdir()
    pending.write_text(ledger_text(rows=[newer, older, demo]), encoding='utf-8')
    return clone, pending, [older, live_row(), newer, demo]


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_the_ledgers_merge_into_the_directory_with_a_page_per_recording(tmp_path, caplog):
    """The merged ledger (by the published one's name) and one graph page per recording."""
    clone, pending, rows = published_and_pending(tmp_path=tmp_path)
    pages = tmp_path / 'pages'

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
        ),
        include_uncommitted_changes=True,
    )
    written = write_performance_pages(
        rows=sources.rows, directory=pages, settings=STAND_IN_SETTINGS
    )

    assert (len(sources.rows), sources.published_rows, sources.pending_rows) == (4, 2, 3)
    assert (sources.repository_rows, sources.unreadable_lines) == (0, 1)
    assert 'Skipped 1 unreadable ledger lines' in caplog.text
    merged = parse_ledger(text=(pages / STAND_IN_LEDGER_NAME).read_text(encoding='utf-8')).rows
    assert {row.key for row in merged} == {row.key for row in rows}
    assert written.pages == {
        DEMO: 'stand-in-rally-serve.html',
        GOLDEN: 'stand-in-rally-golden.html',
    }
    assert set(written.written) == {STAND_IN_LEDGER_NAME, *written.pages.values()}
    assert [series.recording for series in written.series] == [DEMO, GOLDEN, GOLDEN]
    golden_page = (pages / 'stand-in-rally-golden.html').read_text(encoding='utf-8')
    assert PLOTLY_JS_URL in golden_page
    charts = page_charts(path=pages / 'stand-in-rally-golden.html')
    assert charts['commits'] == ['abc1234', 'def5678']
    assert [trace['name'] for trace in charts['frame_time']] == [
        'Apple M4 Max, paced live run: p50',
        'Apple M4 Max, paced live run: p99',
        'Apple M4 Max, paced live run: max',
    ]
    p50 = charts['processing'][0]
    assert (p50['x'], p50['y']) == (['abc1234', 'def5678'], [1.0, 2.0])
    assert 'uncommitted changes' in p50['customdata'][1]

    (heatmap,) = charts['heatmaps']
    assert heatmap['name'] == 'Apple M4 Max, unpaced replay'
    assert heatmap['y'] == ['abc1234', 'def5678']
    assert heatmap['x'] == [0, 1, 2, 3]
    assert heatmap['z'] == [[0.1, 0.2, None, 0.4], [0.15, 0.25, 0.35, 0.45]]
    assert heatmap['customdata'][0][3] == 'frames 3-3, scene Pause, max 0.400 ms'
    assert heatmap['customdata'][0][2] == 'frames 2-2, scene Game, not timed'
    assert 'whether the work changed' in golden_page
    # The behaviour-change map is the engine's report tool, not the script it was
    assert '<code>glitchygames report</code>' in golden_page

    again = write_performance_pages(rows=sources.rows, directory=pages, settings=STAND_IN_SETTINGS)
    assert again.written == ()


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_the_engines_published_build_leaves_out_rows_from_uncommitted_changes(tmp_path):
    """The merged ledger and every graph lose the trial; the rest is kept."""
    clone, pending, rows = published_and_pending(tmp_path=tmp_path)
    pages = tmp_path / 'pages'

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
        ),
        include_uncommitted_changes=False,
    )
    write_performance_pages(rows=sources.rows, directory=pages, settings=STAND_IN_SETTINGS)

    assert len(sources.rows) == 3
    merged = parse_ledger(text=(pages / STAND_IN_LEDGER_NAME).read_text(encoding='utf-8')).rows
    assert not any(row.from_uncommitted_changes for row in merged)
    assert len(merged) == len(rows) - 1
    charts = page_charts(path=pages / 'stand-in-rally-golden.html')
    assert charts['commits'] == ['abc1234']
    assert charts['heatmaps'][0]['y'] == ['abc1234']


def test_an_unlanded_rows_hover_says_it_never_landed():
    """A local build's unlanded row names the commit it was measured on top of (#220.2)."""
    row = stand_in_row().model_copy(
        update={'run': with_uncommitted_changes(stand_in_row().run), 'unlanded': True}
    )

    detail = performance_pages._hover_detail(row=row)

    assert 'not landed on main: measured on top of ' in detail
    # Said once: its uncommitted changes are the branch's code, not a second finding
    assert 'uncommitted changes' not in detail


def test_pages_of_recordings_that_left_the_ledger_are_removed(tmp_path):
    """A stale graph page is removed; a project that publishes nothing names its ledger file."""
    pages = tmp_path / 'pages'
    pages.mkdir()
    (pages / 'gone-golden.html').write_text('old', encoding='utf-8')
    (pages / 'notes.md').write_text('kept', encoding='utf-8')

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=tmp_path,
            settings=ProjectSettings(),
            pending_path=tmp_path / 'none.jsonl',
        ),
        include_uncommitted_changes=False,
    )
    written = write_performance_pages(
        rows=sources.rows, directory=pages, settings=ProjectSettings()
    )

    assert written.removed == ('gone-golden.html',)
    assert not (pages / 'gone-golden.html').exists()
    assert (pages / 'notes.md').is_file()
    assert written.pages == {}
    assert not (pages / DEFAULT_LEDGER_NAME).read_text(encoding='utf-8')


def test_a_series_without_a_budget_has_no_over_budget_trace():
    """Uncapped recordings have no frame budget: nothing to count."""
    row = stand_in_row()
    assert row.summary is not None
    uncapped = row.model_copy(
        update={'summary': row.summary.model_copy(update={'frames_over_budget': None})}
    )
    charts = recording_charts(series_list=performance_series(rows=[uncapped], recording_renames={}))
    assert charts['over_budget'] == []
    assert charts['frame_time'] == []
    # Rows without a profile have no heatmap line
    assert charts['heatmaps'] == []


def test_graph_page_names():
    """The console script and the recording's name, without the suffix."""
    assert graph_page_name(recording=GOLDEN, console_script='stand-in-maze') == (
        'stand-in-maze-golden.html'
    )


def test_a_moved_recording_is_one_page_under_its_new_path(tmp_path):
    """The project's recording-renames join a moved recording's rows on its new path's page."""
    old_path = 'tests/fixtures/replays/old-golden.jsonl.gz'
    settings = ProjectSettings(recording_renames={old_path: GOLDEN})
    rows = [
        stand_in_row(recording=old_path, commit=OLDER_COMMIT, committed_at=OLDER_COMMITTED_AT),
        stand_in_row(),
    ]

    written = write_performance_pages(rows=rows, directory=tmp_path, settings=settings)

    assert written.pages == {GOLDEN: 'stand-in-rally-golden.html'}
    charts = page_charts(path=tmp_path / 'stand-in-rally-golden.html')
    assert charts['commits'] == ['abc1234', 'def5678']


def placed_older_row() -> PlacedRow:
    """Return the older stand-in measurement placed at the newer commit.

    Returns:
        The placed row.

    """
    return PlacedRow(
        row=stand_in_row(
            commit=OLDER_COMMIT,
            committed_at=OLDER_COMMITTED_AT,
            measured_at='2026-10-22T21:00:00+00:00',
            p50=0.001,
        ),
        commit=NEWER_COMMIT,
        committed_at='2026-10-23T09:00:00+00:00',
    )


def test_placed_rows_are_the_published_builds_only_rows(tmp_path):
    """Given placed rows, neither the row files nor the published ledger is read."""
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)
    placed = placed_older_row()

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
            placed_rows=(placed,),
        ),
        include_uncommitted_changes=False,
    )

    assert sources.rows == (relabelled_row(placed=placed),)
    assert sources.rows[0].commit == NEWER_COMMIT
    assert (sources.repository_rows, sources.published_rows, sources.placed_rows) == (0, 0, 1)
    assert sources.unreadable_lines == 0


def test_the_same_row_placed_twice_is_shown_and_counted_once(tmp_path):
    """The count is of distinct rows, as many as the page shows."""
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)
    placed = placed_older_row()

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
            placed_rows=(placed, placed),
        ),
        include_uncommitted_changes=False,
    )

    assert sources.rows == (relabelled_row(placed=placed),)
    assert sources.placed_rows == 1


def test_a_local_build_from_placed_rows_adds_the_pending_rows(tmp_path):
    """Pending rows (trials too) join the placed ones, labelled as in any local build."""
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)
    placed = placed_older_row()

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
            placed_rows=(placed,),
        ),
        include_uncommitted_changes=True,
    )

    assert (sources.published_rows, sources.pending_rows, sources.placed_rows) == (0, 3, 1)
    assert relabelled_row(placed=placed) in sources.rows
    assert any(row.from_uncommitted_changes for row in sources.rows)
    assert len(sources.rows) == 3


def test_a_published_build_from_placed_rows_ignores_the_pending_file(tmp_path):
    """A published build's rows are the placed ones alone: pending rows never reach a deploy."""
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
            placed_rows=(placed_older_row(),),
        ),
        include_uncommitted_changes=False,
    )

    assert (sources.pending_rows, len(sources.rows)) == (0, 1)


def test_a_published_build_from_placed_rows_drops_trial_rows_as_the_git_path_does(tmp_path):
    """A placed trial row (measured other code than its commit) stays out of a deploy.

    The git path leaves trials out of a published build (``publishable_rows``); the placed path
    holds the same line, and a local build still shows the trial.
    """
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)
    trial = PlacedRow(
        row=stand_in_row(
            commit=OLDER_COMMIT,
            committed_at=OLDER_COMMITTED_AT,
            measured_at='2026-10-22T22:00:00+00:00',
        ).model_copy(update={'allowed_uncommitted_changes': True}),
        commit=NEWER_COMMIT,
        committed_at='2026-10-23T09:00:00+00:00',
    )
    ledger = LedgerInputs(
        project_root=clone,
        settings=STAND_IN_SETTINGS,
        pending_path=pending,
        placed_rows=(placed_older_row(), trial),
    )

    published = merged_ledger(ledger=ledger, include_uncommitted_changes=False)
    local = merged_ledger(ledger=ledger, include_uncommitted_changes=True)

    assert trial.row.from_uncommitted_changes
    assert [row.key for row in published.rows] == [placed_older_row().row.key]
    assert published.placed_rows == 2
    assert trial.row.key in {row.key for row in local.rows}


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_empty_placed_rows_build_from_no_rows_unlike_none(tmp_path):
    """An empty tuple is the placed path with nothing placed: no row file, no published ledger.

    None (the default) is the git path and would read both, so the two must differ.
    """
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)
    write_row_files(rows=[stand_in_row()], directory=clone / STAND_IN_LEDGER_DIRECTORY)
    settings = STAND_IN_SETTINGS

    empty = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone, settings=settings, pending_path=pending, placed_rows=()
        ),
        include_uncommitted_changes=False,
    )
    git_path = merged_ledger(
        ledger=LedgerInputs(project_root=clone, settings=settings, pending_path=pending),
        include_uncommitted_changes=False,
    )

    assert empty.rows == ()
    assert (empty.repository_rows, empty.published_rows, empty.placed_rows) == (0, 0, 0)
    assert (empty.pending_rows, empty.unreadable_lines) == (0, 0)
    assert (git_path.repository_rows, git_path.published_rows) == (1, 2)


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_without_placed_rows_the_build_is_unchanged(tmp_path):
    """The default (none) and an explicit None read the ledgers as before."""
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
            placed_rows=None,
        ),
        include_uncommitted_changes=False,
    )

    assert (sources.published_rows, sources.pending_rows, sources.placed_rows) == (2, 3, 0)


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_unreadable_pending_lines_of_a_local_placed_build_are_counted(tmp_path):
    """A local build from placed rows skips and counts pending lines that are not rows."""
    pending = tmp_path / 'pending.jsonl'
    pending.write_text('not a row\n', encoding='utf-8')

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=tmp_path,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
            placed_rows=(placed_older_row(),),
        ),
        include_uncommitted_changes=True,
    )

    assert (sources.unreadable_lines, sources.pending_rows, len(sources.rows)) == (1, 0, 1)


def test_an_unreadable_pending_ledger_stops_a_local_placed_build(tmp_path):
    """A pending file that can't be read raises, as on the git path."""
    pending = tmp_path / 'pending.jsonl'
    pending.write_bytes(b'\xff\xfe not a ledger\n')
    with pytest.raises(performance_pages.UnreadableLedgerError):
        merged_ledger(
            ledger=LedgerInputs(
                project_root=tmp_path,
                settings=STAND_IN_SETTINGS,
                pending_path=pending,
                placed_rows=(),
            ),
            include_uncommitted_changes=True,
        )


def test_an_unreadable_row_file_stops_a_repository_build_naming_it(tmp_path):
    """A row file that can't be read raises UnreadableLedgerError (not a bare reader error)."""
    ledger_directory = tmp_path / STAND_IN_SETTINGS.ledger_directory
    ledger_directory.mkdir(parents=True)
    corrupt = ledger_directory / 'corrupt.json'
    corrupt.write_bytes(b'\xff\xfe not a row\n')

    with pytest.raises(performance_pages.UnreadableLedgerError, match=r'corrupt\.json'):
        merged_ledger(
            ledger=LedgerInputs(
                project_root=tmp_path,
                settings=STAND_IN_SETTINGS,
                pending_path=tmp_path / 'pending.jsonl',
            ),
            include_uncommitted_changes=True,
        )


def test_a_build_from_placed_rows_writes_pages(tmp_path):
    """build_performance_pages passes placed rows through to the merge."""
    clone, pending, _rows = published_and_pending(tmp_path=tmp_path)

    build = performance_pages.build_performance_pages(
        ledger=LedgerInputs(
            project_root=clone,
            settings=STAND_IN_SETTINGS,
            pending_path=pending,
            placed_rows=(placed_older_row(),),
        ),
        directory=tmp_path / 'pages',
        published=True,
    )

    assert build.sources.placed_rows == 1
    charts = page_charts(path=tmp_path / 'pages' / 'stand-in-rally-golden.html')
    assert charts['commits'] == [NEWER_COMMIT[:7]]


def clone_with_measured_rows(*, tmp_path: Path) -> tuple[Path, LedgerRow, LedgerRow, str]:
    """Commit a code change carrying two row files: one of a main commit, one of a branch's.

    The first row names the commit origin/main is at (the stand-in project's ``landed-ref``
    default); the second names the clone's own new commit, which main does not have. The rows
    are in the stand-in project's ledger directory.

    Returns:
        The clone, the row of a main commit, the row of a branch commit and the main commit.

    """
    clone = clone_with_published_ledger(
        tmp_path=tmp_path, ledger='', published_path=STAND_IN_PUBLISHED_LEDGER_PATH
    )
    main_commit = git(repository=clone, arguments=['rev-parse', 'origin/main']).strip()
    code = clone / 'src' / 'stand_in_rally' / 'world.py'
    code.parent.mkdir(parents=True, exist_ok=True)
    code.write_text('gravity = 9.8\n', encoding='utf-8')
    git(repository=clone, arguments=['add', 'src/stand_in_rally/world.py'])
    git(repository=clone, arguments=['commit', '--quiet', '-m', 'Gravity'])
    branch_commit = git(repository=clone, arguments=['rev-parse', 'HEAD']).strip()
    landed = stand_in_row(measured_at='2026-10-25T10:00:00+00:00', commit=main_commit)
    unlanded = stand_in_row(measured_at='2026-10-25T09:00:00+00:00', commit=branch_commit)
    write_row_files(rows=[landed, unlanded], directory=clone / STAND_IN_LEDGER_DIRECTORY)
    git(repository=clone, arguments=['add', STAND_IN_LEDGER_DIRECTORY])
    git(repository=clone, arguments=['commit', '--quiet', '-m', 'Measured'])
    return clone, landed, unlanded, main_commit


def ledger_inputs_of(*, project: Path, tmp_path: Path) -> LedgerInputs:
    """Return the stand-in project's inputs with no pending ledger and no placed rows.

    Returns:
        The inputs.

    """
    return LedgerInputs(
        project_root=project, settings=STAND_IN_SETTINGS, pending_path=tmp_path / 'no-pending.jsonl'
    )


def test_the_tool_places_row_files_by_their_recorded_commit(tmp_path):
    """A row file of a main commit is shown at it; a branch commit's is left out when published."""
    clone, landed, _unlanded, commit = clone_with_measured_rows(tmp_path=tmp_path)

    sources = merged_ledger(
        ledger=ledger_inputs_of(project=clone, tmp_path=tmp_path), include_uncommitted_changes=False
    )

    assert sources.repository_rows == 2
    assert [row.key for row in sources.rows] == [landed.key]
    assert sources.rows[0].commit == commit
    main_date = git(repository=clone, arguments=['log', '-1', '--format=%cI', commit]).strip()
    revision = sources.rows[0].run.game_or_engine_revision
    assert revision is not None
    assert revision.committed_at == main_date


@pytest.mark.parametrize('include_uncommitted_changes', [False, True], ids=['published', 'local'])
def test_a_missing_landed_ref_is_refused_naming_it_never_every_row_dropped(
    tmp_path, include_uncommitted_changes
):
    """A fresh clone without ``origin/main``: no row is placed, so say so (any build kind)."""
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    settings = STAND_IN_SETTINGS.model_copy(update={'landed_ref': 'origin/no-such-branch'})
    inputs = LedgerInputs(
        project_root=clone, settings=settings, pending_path=tmp_path / 'no-pending.jsonl'
    )

    with pytest.raises(LandedHistoryError, match='origin/no-such-branch') as refusal:
        merged_ledger(ledger=inputs, include_uncommitted_changes=include_uncommitted_changes)

    assert 'git fetch' in str(refusal.value)


def test_a_missing_landed_ref_is_unusable_input_on_the_command(tmp_path, capsys):
    """The command prints the refusal and exits UNUSABLE_INPUT, writing no pages."""
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    (clone / 'pyproject.toml').write_text(
        STAND_IN_PYPROJECT + "landed-ref = 'origin/no-such-branch'\n", encoding='utf-8'
    )

    status = command.main([
        'performance-pages',
        str(tmp_path / 'pages'),
        '--published',
        '--project-root',
        str(clone),
    ])

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'origin/no-such-branch' in capsys.readouterr().err
    assert not (tmp_path / 'pages').exists()


def test_a_shallow_clone_is_unusable_input_naming_the_fix(tmp_path, capsys):
    """Row files in a shallow clone: the command says how to fetch the history, writes no pages."""
    clone, _landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    shallow = tmp_path / 'shallow'
    git(
        repository=tmp_path,
        arguments=['clone', '--quiet', '--depth', '1', clone.as_uri(), str(shallow)],
    )
    (shallow / 'pyproject.toml').write_text(STAND_IN_PYPROJECT, encoding='utf-8')

    status = command.main([
        'performance-pages',
        str(tmp_path / 'pages'),
        '--published',
        '--project-root',
        str(shallow),
    ])

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'git fetch --unshallow' in capsys.readouterr().err
    assert not (tmp_path / 'pages').exists()


def test_a_project_without_row_files_needs_no_landed_ref(tmp_path):
    """No row files, no git: a missing ref is no refusal."""
    settings = STAND_IN_SETTINGS.model_copy(update={'landed_ref': 'origin/no-such-branch'})

    sources = merged_ledger(
        ledger=LedgerInputs(
            project_root=tmp_path, settings=settings, pending_path=tmp_path / 'no-pending.jsonl'
        ),
        include_uncommitted_changes=False,
    )

    assert sources.rows == ()


def test_the_engines_local_build_also_shows_rows_whose_commit_is_not_on_main(tmp_path):
    """A branch's rows show locally before it merges, marked unlanded."""
    clone, landed, unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)

    sources = merged_ledger(
        ledger=ledger_inputs_of(project=clone, tmp_path=tmp_path), include_uncommitted_changes=True
    )

    assert {row.key: row.unlanded for row in sources.rows} == {
        landed.key: False,
        unlanded.key: True,
    }
    (kept,) = (row for row in sources.rows if row.unlanded)
    # As recorded: its own commit and label, only the mark added
    assert kept.model_copy(update={'unlanded': False}) == unlanded


def test_rows_without_a_code_tree_are_placed_like_any_other_row(tmp_path):
    """History rows (no code tree) are placed by their commit, left out when off main."""
    clone, _landed, _unlanded, main_commit = clone_with_measured_rows(tmp_path=tmp_path)
    on_main = stand_in_row(measured_at='2026-10-20T10:00:00+00:00', commit=main_commit)
    off_main = stand_in_row(measured_at='2026-10-20T09:00:00+00:00', commit=OLDER_COMMIT)
    assert on_main.code_tree is None
    assert off_main.code_tree is None
    directory = clone / STAND_IN_LEDGER_DIRECTORY
    shutil.rmtree(directory)
    write_row_files(rows=[on_main, off_main], directory=directory)
    inputs = ledger_inputs_of(project=clone, tmp_path=tmp_path)

    published = merged_ledger(ledger=inputs, include_uncommitted_changes=False)
    local = merged_ledger(ledger=inputs, include_uncommitted_changes=True)

    assert [row.key for row in published.rows] == [on_main.key]
    assert {row.key: row.unlanded for row in local.rows} == {
        on_main.key: False,
        off_main.key: True,
    }


def test_a_row_file_of_a_main_commit_measured_with_uncommitted_changes_is_not_published(tmp_path):
    """A Mac that measured main's tip with edits: shown by a local build only, as unlanded."""
    clone, landed, _unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    trial = landed.model_copy(
        update={
            'run': with_uncommitted_changes(landed.run),
        }
    )
    directory = clone / STAND_IN_LEDGER_DIRECTORY
    shutil.rmtree(directory)
    write_row_files(rows=[trial], directory=directory)

    published = merged_ledger(
        ledger=ledger_inputs_of(project=clone, tmp_path=tmp_path), include_uncommitted_changes=False
    )
    local = merged_ledger(
        ledger=ledger_inputs_of(project=clone, tmp_path=tmp_path), include_uncommitted_changes=True
    )

    assert published.rows == ()
    assert [(row.key, row.unlanded) for row in local.rows] == [(trial.key, True)]


def run_stand_in_game(
    *, game: StandInGame, arguments: list[str], working_directory: Path
) -> tuple[int, str, str]:
    """Run the stand-in game in a child with a tool flag (pygame's banner hidden).

    Returns:
        The child's exit status, standard output and standard error.

    """
    completed = run_command(
        command=[sys.executable, '-c', f'import {game.package}; {game.package}.main()', *arguments],
        environment={**os.environ, PYGAME_BANNER_VARIABLE: '1'},
        timeout_seconds=RECORD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
        working_directory=working_directory,
    )
    return completed.returncode, completed.stdout or '', completed.stderr or ''


@pytest.fixture
def stand_in_game(tmp_path_factory, monkeypatch) -> StandInGame:
    """Install the stand-in game (tests/stand_in_games.py) for this test and its children.

    Returns:
        The stand-in game.

    """
    install_directory = tmp_path_factory.mktemp('site-packages')
    game = write_stand_in_game(directory=install_directory)
    use_stand_in_game(install_directory=install_directory, monkeypatch=monkeypatch)
    return game


def assert_the_report_flag_prints_what_the_command_prints(
    *, game: StandInGame, project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--report`` on the game (a child, in the project) prints what the command prints."""
    recording = tmp_path / 'changed.jsonl.gz'
    hand_built_recording(path=recording)
    options = ['--threshold', '50', '--minimum-ms', '0.5', '--spans', '1']

    flag_status, flag_output, flag_errors = run_stand_in_game(
        game=game, arguments=['--report', str(recording), *options], working_directory=project
    )
    capsys.readouterr()
    command_status = command.main(['report', str(recording), *options])

    assert flag_status == ExitCode.SUCCESS, flag_errors
    assert command_status == ExitCode.SUCCESS
    assert flag_output == capsys.readouterr().out
    assert 'frames 4-8 (scene Game): slower' in flag_output


def assert_the_pages_flag_writes_what_the_command_writes(
    *, game: StandInGame, project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--performance-pages`` on the game and ``glitchygames performance-pages`` write alike.

    The game finds the project from the directory it runs in; the command is given it with
    ``--project-root`` and a DIRECTORY relative to where it runs.
    """
    flag_status, flag_output, flag_errors = run_stand_in_game(
        game=game,
        arguments=['--performance-pages', str(tmp_path / 'flag-pages')],
        working_directory=project,
    )
    capsys.readouterr()
    command_status = command.main([
        'performance-pages',
        'command-pages',
        '--project-root',
        str(project),
    ])

    assert flag_status == ExitCode.SUCCESS, flag_errors
    assert command_status == ExitCode.SUCCESS
    expected = [STAND_IN_LEDGER_NAME, 'stand-in-rally-golden.html', 'stand-in-rally-serve.html']
    assert sorted(path.name for path in (tmp_path / 'flag-pages').iterdir()) == sorted(expected)
    comparison = filecmp.dircmp(tmp_path / 'flag-pages', tmp_path / 'command-pages')
    assert (comparison.left_only, comparison.right_only) == ([], [])
    assert filecmp.cmpfiles(
        tmp_path / 'flag-pages', tmp_path / 'command-pages', expected, shallow=False
    ) == (expected, [], [])
    summary = (
        'Graphed 2 recordings from 4 ledger rows (0 in the repository, 2 published, 3 pending)'
    )
    assert summary in flag_output
    assert f'{summary} into command-pages' in capsys.readouterr().out


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_report_and_performance_pages_as_a_flag_and_a_command(
    tmp_path, capsys, monkeypatch, stand_in_game
):
    """Each tool, as the stand-in game's flag (in a child) and as the command, does the same.

    ``report`` prints the same report. ``performance-pages`` writes the same pages from the
    stand-in project's settings: its published ledger, its pending rows, its ledger file's name.
    """
    project, _pending, _rows = published_and_pending(tmp_path=tmp_path)
    monkeypatch.chdir(tmp_path)

    assert_the_report_flag_prints_what_the_command_prints(
        game=stand_in_game, project=project, tmp_path=tmp_path, capsys=capsys
    )
    assert_the_pages_flag_writes_what_the_command_writes(
        game=stand_in_game, project=project, tmp_path=tmp_path, capsys=capsys
    )


@pytest.mark.expected_log(
    'WARNING', 'glitchygames.replay.tools.performance_pages', 'unreadable ledger lines'
)
def test_performance_pages_never_builds_the_game(mocker, tmp_path, monkeypatch, capsys):
    """``--performance-pages`` on a game runs while the engine is built: no pygame, no scene."""
    from glitchygames.replay.tools.golden_traces import GoldenTraceEngine

    clone, _pending, _rows = published_and_pending(tmp_path=tmp_path)
    monkeypatch.chdir(clone)
    pygame_started = mocker.spy(pygame, 'init')
    mocker.patch.object(sys, 'argv', ['the-game', '--performance-pages', 'pages'])

    with pytest.raises(SystemExit) as exit_information:
        GoldenTraceEngine(game=GameThatIsNeverBuilt)

    assert exit_information.value.code == ExitCode.SUCCESS
    pygame_started.assert_not_called()
    assert (clone / 'pages' / 'stand-in-rally-golden.html').is_file()
    assert 'Graphed 2 recordings from 4 ledger rows' in capsys.readouterr().out


def test_a_project_without_settings_gets_its_pages_from_the_defaults(tmp_path, capsys):
    """No pyproject.toml: the defaults, said; no rows yet; the local directory is out of git."""
    project = tmp_path / 'project'
    project.mkdir()
    pages = project / LOCAL_DIRECTORY_NAME / 'pages'

    status = command.main(['performance-pages', str(pages), '--project-root', str(project)])

    assert status == ExitCode.SUCCESS
    output = capsys.readouterr()
    assert 'using the default settings' in output.err
    assert 'Graphed 0 recordings from 0 ledger rows' in output.out
    assert not (pages / DEFAULT_LEDGER_NAME).read_text(encoding='utf-8')
    assert (project / LOCAL_DIRECTORY_NAME / GITIGNORE_FILE_NAME).is_file()


def test_settings_that_cannot_be_read_are_unusable_input(tmp_path, capsys):
    """An unknown setting: the tool says which and writes nothing."""
    (tmp_path / 'pyproject.toml').write_text(
        '[tool.glitchygames]\nno-such-setting = 1\n', encoding='utf-8'
    )

    status = command.main(['performance-pages', 'pages', '--project-root', str(tmp_path)])

    assert status == ExitCode.UNUSABLE_INPUT
    assert "unknown setting 'no-such-setting'" in capsys.readouterr().err
    assert not (tmp_path / 'pages').exists()


def test_row_files_outside_a_git_repository_are_unusable_input(tmp_path, capsys, monkeypatch):
    """Row files git cannot date (no repository): said, not a traceback."""
    (tmp_path / 'pyproject.toml').write_text(STAND_IN_PYPROJECT, encoding='utf-8')
    write_row_files(rows=[stand_in_row()], directory=tmp_path / STAND_IN_LEDGER_DIRECTORY)
    # No repository above it either: git would search the parent directories
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path.parent))

    status = command.main(['performance-pages', 'pages', '--project-root', str(tmp_path)])

    assert status == ExitCode.UNUSABLE_INPUT
    # git's own reason, whichever command meets it first (the shallow-clone check, BUGS.md #220.8)
    assert 'not a git repository' in capsys.readouterr().err


def test_a_directory_that_cannot_be_written_is_cannot_write_output(tmp_path, capsys):
    """DIRECTORY is a file: said, and the tool exits CANNOT_WRITE_OUTPUT."""
    blocking_file = tmp_path / 'pages'
    blocking_file.write_text('a file, not a directory', encoding='utf-8')

    status = command.main([
        'performance-pages',
        str(blocking_file),
        '--project-root',
        str(tmp_path),
    ])

    assert status == ExitCode.CANNOT_WRITE_OUTPUT
    assert 'could not write the performance pages' in capsys.readouterr().err


def test_a_row_without_a_frame_count_and_profiles_of_different_lengths():
    """The hover omits an unknown frame count; a shorter profile's missing buckets are gaps.

    A bucket whose scene is unknown is hovered without one.
    """
    longer = stand_in_row(commit=OLDER_COMMIT, committed_at=OLDER_COMMITTED_AT).model_copy(
        update={
            'profile': FrameProfile(frame_count=3, max_microseconds=(100, 200, 300), scene_runs=())
        }
    )
    shorter = stand_in_row().model_copy(
        update={
            'frame_count': None,
            'profile': FrameProfile(frame_count=2, max_microseconds=(150, 250), scene_runs=()),
        }
    )

    charts = recording_charts(
        series_list=performance_series(rows=[longer, shorter], recording_renames={})
    )

    hovers = charts['processing'][0]['customdata']
    assert 'frames' in hovers[0]
    assert 'frames' not in hovers[1]
    (heatmap,) = charts['heatmaps']
    assert heatmap['z'] == [[0.1, 0.2, 0.3], [0.15, 0.25, None]]
    assert heatmap['customdata'][0][0] == 'frames 0-0, max 0.100 ms'
    assert not heatmap['customdata'][1][2]


def project_with_trials_and_unlanded_rows(*, tmp_path: Path) -> tuple[Path, set[str], set[str]]:
    """A stand-in project whose sources hold rows only a local build shows.

    Its row files: one landed, one whose code never landed. Its pending ledger: a clean row and
    a trial (measured on uncommitted changes).

    Returns:
        The project, the keys of the rows both builds show, and of those only a local one does.

    """
    project, landed, unlanded, _commit = clone_with_measured_rows(tmp_path=tmp_path)
    (project / 'pyproject.toml').write_text(STAND_IN_PYPROJECT, encoding='utf-8')
    clean = stand_in_row(recording=DEMO)
    trial = stand_in_row(measured_at='2026-10-26T09:00:00+00:00').model_copy(
        update={'run': with_uncommitted_changes(run(commit=NEWER_COMMIT))}
    )
    pending = project / STAND_IN_PENDING_LEDGER
    pending.parent.mkdir()
    pending.write_text(ledger_text(rows=[clean, trial]), encoding='utf-8')
    return project, {landed.key, clean.key}, {unlanded.key, trial.key}


def ledger_keys(*, directory: Path) -> set[str]:
    """Return the keys of the rows of the ledger file a build wrote.

    Returns:
        The keys.

    """
    text = (directory / STAND_IN_LEDGER_NAME).read_text(encoding='utf-8')
    return {row.key for row in parse_ledger(text=text).rows}


def test_the_published_switch_builds_what_a_deploy_publishes(
    tmp_path, capsys, monkeypatch, stand_in_game
):
    """``--published`` leaves out exactly the trials and the unlanded rows, on both front ends.

    Without it the build is local (both kinds shown); with it, as the game's flag or the
    command's option, the same published pages.
    """
    project, both, local_only = project_with_trials_and_unlanded_rows(tmp_path=tmp_path)
    monkeypatch.chdir(tmp_path)

    local = command.main(['performance-pages', 'local', '--project-root', str(project)])
    published = command.main([
        'performance-pages',
        'published',
        '--published',
        '--project-root',
        str(project),
    ])
    flag_status, _flag_output, flag_errors = run_stand_in_game(
        game=stand_in_game,
        arguments=['--performance-pages', str(tmp_path / 'flag-published'), '--published'],
        working_directory=project,
    )

    assert (local, published, flag_status) == (ExitCode.SUCCESS,) * 3, flag_errors
    assert ledger_keys(directory=tmp_path / 'local') == both | local_only
    assert ledger_keys(directory=tmp_path / 'published') == both
    comparison = filecmp.dircmp(tmp_path / 'published', tmp_path / 'flag-published')
    assert (comparison.left_only, comparison.right_only, comparison.diff_files) == ([], [], [])
    assert 'Graphed 2 recordings from 2 ledger rows' in capsys.readouterr().out
    published_switch = [option.flag for option in tool_named(name='performance-pages').options]
    assert published_switch == ['--published']


@pytest.mark.parametrize('unreadable', ['not permitted', 'not utf-8'])
def test_an_unreadable_pending_ledger_is_unusable_input_naming_it(
    tmp_path, capsys, mocker, unreadable
):
    """A pending ledger that can't be read (no permission, not UTF-8): said, never a traceback.

    The missing permission is injected at the read: ``chmod(0)`` blocks no read on Windows or
    for root, so a real one would not fail everywhere this runs.
    """
    (tmp_path / 'pyproject.toml').write_text(STAND_IN_PYPROJECT, encoding='utf-8')
    pending = tmp_path / STAND_IN_PENDING_LEDGER
    pending.parent.mkdir()
    if unreadable == 'not permitted':
        pending.write_text(ledger_text(rows=[stand_in_row()]), encoding='utf-8')
        mocker.patch.object(
            performance_pages,
            'read_ledger_file',
            side_effect=PermissionError(errno.EACCES, 'Permission denied', str(pending)),
        )
    else:
        pending.write_bytes(b'\xff\xfe not a ledger\n')

    status = command.main(['performance-pages', 'pages', '--project-root', str(tmp_path)])

    assert status == ExitCode.UNUSABLE_INPUT
    errors = capsys.readouterr().err
    assert f'{pending}: the ledger cannot be read' in errors
    assert not (tmp_path / 'pages').exists()


def with_slices(row: LedgerRow, *, slowest: float = 0.0002, fastest: float = 0.00005) -> LedgerRow:
    """Return a replay row whose summary has its slice means (stand_in_row's mean: 0.1 ms).

    Returns:
        The row.

    """
    assert row.summary is not None
    return row.model_copy(
        update={
            'summary': row.summary.model_copy(
                update={
                    'slowest_5_percent_mean_processing_seconds': slowest,
                    'fastest_5_percent_mean_processing_seconds': fastest,
                }
            )
        }
    )


def live_row_with_slices() -> LedgerRow:
    """Return live_row's paced run with its frame times' mean and slices.

    Returns:
        The row.

    """
    row = live_row()
    assert row.summary is not None
    assert row.summary.frame_time is not None
    frame_time = row.summary.frame_time.model_copy(
        update={
            'mean_seconds': 0.0166,
            'slowest_5_percent_mean_seconds': 0.02,
            'fastest_5_percent_mean_seconds': 0.016,
        }
    )
    return row.model_copy(
        update={'summary': row.summary.model_copy(update={'frame_time': frame_time})}
    )


def in_continuous_integration(row: LedgerRow, *, cpu_model: str) -> LedgerRow:
    """Return the row as measured on a CI runner with another CPU.

    Returns:
        The row.

    """
    state = MachineState(
        cpu_model=cpu_model,
        logical_cpu_count=4,
        memory_bytes=1 << 30,
        power_source=PowerSource.MAINS,
        thermal_report=None,
        continuous_integration=True,
    )
    return row.model_copy(
        update={
            'run': row.run.model_copy(
                update={'machine_state': state, 'measured_at': '2026-10-23T21:00:00+00:00'}
            )
        }
    )


class TestFpsCharts:
    """FPS by commit and the machines view: read from the rows' seconds (fps_from_seconds)."""

    def test_a_replay_row_gives_its_headroom_fps(self):
        # 0.1 ms a frame on average; slowest 5% 0.2 ms, fastest 0.05 ms
        assert fps_point(row=with_slices(stand_in_row()), paced=False) == FpsPoint(
            average=10000.0, low=5000.0, high=20000.0
        )

    def test_a_paced_row_gives_its_achieved_fps_from_its_frame_times(self):
        assert fps_point(row=live_row_with_slices(), paced=True) == FpsPoint(
            average=60.2, low=50.0, high=62.5
        )

    def test_rows_without_the_figures_have_no_point(self):
        assert fps_point(row=stand_in_row(), paced=False) is None
        assert fps_point(row=live_row(), paced=True) is None
        assert fps_point(row=with_slices(stand_in_row()), paced=True) is None
        no_summary = stand_in_row().model_copy(update={'summary': None})
        assert fps_point(row=no_summary, paced=False) is None
        zero = with_slices(stand_in_row(), fastest=0.0)
        assert fps_point(row=zero, paced=False) is None

    def test_live_runs_are_solid_replays_dashed_each_point_with_its_slices(self):
        older_replay = with_slices(
            stand_in_row(
                commit=OLDER_COMMIT,
                committed_at=OLDER_COMMITTED_AT,
                measured_at='2026-10-22T21:00:00+00:00',
            )
        )
        newer_replay = with_slices(stand_in_row(p50=0.0002), slowest=0.0004, fastest=0.0001)
        rows = [live_row_with_slices(), older_replay, newer_replay]

        charts = recording_charts(series_list=performance_series(rows=rows, recording_renames={}))

        # Series sort by recording, machine, then pacing: the replay first
        replay, live = charts['fps']
        assert live['name'] == 'Apple M4 Max, paced live run: achieved FPS'
        assert live['line']['dash'] == 'solid'
        assert live['x'] == ['abc1234']
        assert live['y'] == [60.2]
        assert replay['name'] == 'Apple M4 Max, unpaced replay: headroom FPS'
        assert replay['line']['dash'] == 'dash'
        assert replay['x'] == ['abc1234', 'def5678']
        assert replay['y'] == [10000.0, 5000.0]
        # Error bars from the 5% low up to the 5% high
        assert replay['error_y']['arrayminus'] == [5000.0, 2500.0]
        assert replay['error_y']['array'] == [10000.0, 5000.0]
        assert replay['customdata'][1].startswith('5% low 2500, 5% high 10000 fps<br>committed')
        # The target is the latest row's budget: 60 FPS
        assert charts['target_fps'] == 60.0

    def test_rows_without_the_figures_do_not_appear_on_the_new_lines(self):
        """Older rows keep their place on the millisecond charts only."""
        rows = [stand_in_row(commit=OLDER_COMMIT, committed_at=OLDER_COMMITTED_AT), live_row()]

        charts = recording_charts(series_list=performance_series(rows=rows, recording_renames={}))

        assert charts['fps'] == []
        assert charts['machines'] is None
        assert charts['processing']

    def test_an_uncapped_recording_has_no_target(self):
        row = stand_in_row()
        assert row.summary is not None
        uncapped = row.model_copy(
            update={'summary': row.summary.model_copy(update={'budget_seconds': None})}
        )

        charts = recording_charts(
            series_list=performance_series(rows=[uncapped], recording_renames={})
        )

        assert charts['target_fps'] is None

    def test_the_machines_view_is_each_machines_latest_replay_ci_marked(self):
        older = with_slices(
            stand_in_row(
                commit=OLDER_COMMIT,
                committed_at=OLDER_COMMITTED_AT,
                measured_at='2026-10-22T21:00:00+00:00',
            ),
            slowest=0.001,
        )
        newer = with_slices(stand_in_row())
        # The newest row of a third machine lacks the figures: its older row stands for it
        runner_older = in_continuous_integration(
            with_slices(stand_in_row(commit=OLDER_COMMIT, committed_at=OLDER_COMMITTED_AT)),
            cpu_model='EPYC',
        )
        runner_newer = in_continuous_integration(stand_in_row(), cpu_model='EPYC')
        rows = [live_row_with_slices(), older, newer, runner_older, runner_newer]

        charts = recording_charts(series_list=performance_series(rows=rows, recording_renames={}))

        machines = charts['machines']
        assert machines is not None
        assert machines['type'] == 'bar'
        # Never the paced live run; the CI machine marked
        assert machines['x'] == ['Apple M4 Max', 'EPYC (CI)']
        assert machines['y'] == [10000.0, 10000.0]
        assert machines['error_y']['arrayminus'] == [5000.0, 5000.0]
        assert machines['customdata'][0].startswith(
            '5% low 5000, 5% high 20000 fps<br>commit def5678'
        )
        assert machines['customdata'][1].startswith(
            '5% low 5000, 5% high 20000 fps<br>commit abc1234'
        )
        # Each bar keeps its series' color slot (the M4's live run is slot 1)
        assert machines['meta'] == [0, 2]

    def test_a_machine_without_a_state_is_named_by_its_platform(self):
        row = stand_in_row()
        bare = row.model_copy(update={'run': row.run.model_copy(update={'machine_state': None})})

        assert machine_name(row=bare) == 'macOS-27.0-arm64-arm-64bit'

    def test_the_page_draws_both_new_charts(self, tmp_path):
        rows = [live_row_with_slices(), with_slices(stand_in_row())]

        written = write_performance_pages(rows=rows, directory=tmp_path, settings=STAND_IN_SETTINGS)

        page = tmp_path / written.pages[GOLDEN]
        charts = page_charts(path=page)
        assert len(charts['fps']) == 2
        assert charts['machines']['x'] == ['Apple M4 Max']
        html = page.read_text(encoding='utf-8')
        assert 'id="fps"' in html
        assert 'id="machines"' in html
