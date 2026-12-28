"""The performance-data migration (scripts/migrate_performance_rows.py).

Plan: plans/2026-12-12-performance-data-in-s3-4-migration.md. Nothing here touches AWS: the
bucket is ``tests/s3_bucket_fake.py``'s, and the repositories are throwaway ones on disk (an
origin that publishes a ledger on gh-pages and lands row files on main, and a clone of it).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from pydantic import ValidationError
from scripts import migrate_performance_rows
from scripts.migrate_performance_rows import (
    ARCHIVE_DIRECTORY_KEY,
    CheckoutNotOnMainError,
    ManifestMismatchError,
    MigrationReport,
    NotACheckoutError,
    gather_rows,
    manifest_text,
    migrate,
    placements,
    verify,
)
from scripts.performance_store import (
    PLACEMENTS_KEY,
    ROWS_PREFIX,
    WrongAccountError,
    row_key,
)
from scripts.placement_manifest import NO_COMMIT, PlacementLine, parse_manifest

from glitchygames.code_tree import commit_code_tree, landed_row_files
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import (
    LedgerRow,
    ledger_text,
    parse_ledger,
    performance_series,
    published_ledger_text,
)
from glitchygames.replay.tools.performance_pages import LedgerInputs, merged_ledger
from glitchygames.replay.tools.settings import load_project_settings
from tests.ledger_repositories import OUR_PUBLISHED_LEDGER_PATH, git
from tests.s3_bucket_fake import LIST_PAGE_SIZE, RowBucketFake
from tests.test_performance_store import BUCKET_NAME, FAKE_ENVIRONMENT, STORE_ACCOUNT
from tests.test_recording_metrics import ledger_row

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# This repository's settings: where the row files are, what a code tree holds, what landed
OUR_SETTINGS = load_project_settings(project_root=PROJECT_ROOT)
LEDGER_DIRECTORY = OUR_SETTINGS.ledger_directory
CODE_FILE = 'src/glitchygames/game.py'
# The commit a row recorded: a branch's, which a squash merge discards (it is in no repository here)
BRANCH_COMMIT = 'b' * 40


class LandedRowFile(NamedTuple):
    """A row file a squash merge put on main.

    Attributes:
        file_name: The row file's name in the ledger directory.
        landing_commit: The squash commit on main that added the file.

    """

    file_name: str
    landing_commit: str


def write_fixture(*, path: Path, text: str) -> None:
    """Write a fixture file (parent directories made) with exactly these bytes.

    The migration copies bytes faithfully and the tests compare them as bytes, so a fixture is
    never written in text mode, which turns a line feed into CR LF on Windows.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


def make_origin(*, tmp_path: Path) -> Path:
    """Return a repository whose main holds one commit of measured code.

    Returns:
        Its directory.

    """
    origin = tmp_path / 'origin'
    origin.mkdir()
    git(repository=origin, arguments=['init', '--quiet', '--initial-branch', 'main'])
    write_fixture(path=origin / CODE_FILE, text='speed = 1\n')
    write_fixture(
        path=origin / 'pyproject.toml',
        text=(
            '[tool.glitchygames]\n'
            f'ledger-directory = "{LEDGER_DIRECTORY}"\n'
            f'published-ledger = "origin/gh-pages:{OUR_PUBLISHED_LEDGER_PATH}"\n'
            'measured-paths = ["src", "pyproject.toml"]\n'
        ),
    )
    git(repository=origin, arguments=['add', CODE_FILE, 'pyproject.toml'])
    git(repository=origin, arguments=['commit', '--quiet', '-m', 'code'])
    return origin


def code_tree_of_main(*, origin: Path) -> str:
    """Return the code tree of the origin's main, taken with this repository's measured paths."""
    return commit_code_tree(
        repository=origin,
        commit='main',
        paths=load_project_settings(project_root=origin).code_tree_paths,
    )


def row_measured_on_branch(*, origin: Path, measured_at: str) -> LedgerRow:
    """Return a row that measured main's code tree on a branch commit.

    Returns:
        The row (a code tree, and ``BRANCH_COMMIT`` as its recorded commit).

    """
    return ledger_row(commit=BRANCH_COMMIT, measured_at=measured_at).model_copy(
        update={'code_tree': code_tree_of_main(origin=origin)}
    )


def land_by_squash(*, origin: Path, file_name: str, rows_text: str) -> LandedRowFile:
    """Add a row file on a branch commit and squash it onto main (the branch commit is gone).

    Returns:
        The file and the squash commit.

    """
    branch = f'branch-{file_name}'
    git(repository=origin, arguments=['checkout', '--quiet', '-b', branch])
    write_fixture(path=origin / LEDGER_DIRECTORY / file_name, text=rows_text)
    git(repository=origin, arguments=['add', LEDGER_DIRECTORY])
    git(repository=origin, arguments=['commit', '--quiet', '-m', f'measured {file_name}'])
    git(repository=origin, arguments=['checkout', '--quiet', 'main'])
    git(repository=origin, arguments=['merge', '--quiet', '--squash', branch])
    git(repository=origin, arguments=['commit', '--quiet', '-m', f'squash {file_name}'])
    landing_commit = git(repository=origin, arguments=['rev-parse', 'HEAD']).strip()
    return LandedRowFile(file_name=file_name, landing_commit=landing_commit)


def publish_ledger(*, origin: Path, rows: tuple[LedgerRow, ...]) -> None:
    """Publish a ledger on the origin's gh-pages (the branch made on the first call)."""
    exists = git(repository=origin, arguments=['branch', '--list', 'gh-pages']).strip()
    if exists:
        git(repository=origin, arguments=['checkout', '--quiet', 'gh-pages'])
    else:
        git(repository=origin, arguments=['checkout', '--quiet', '--orphan', 'gh-pages'])
        git(repository=origin, arguments=['rm', '--quiet', '-r', '-f', '.'])
    write_fixture(path=origin / OUR_PUBLISHED_LEDGER_PATH, text=ledger_text(rows=rows))
    git(repository=origin, arguments=['add', OUR_PUBLISHED_LEDGER_PATH])
    git(repository=origin, arguments=['commit', '--quiet', '--allow-empty', '-m', 'site'])
    git(repository=origin, arguments=['checkout', '--quiet', 'main'])


def clone_of(*, tmp_path: Path, origin: Path, name: str = 'clone') -> Path:
    """Clone the origin (its main and gh-pages become ``origin/main`` and ``origin/gh-pages``).

    Returns:
        The clone's directory.

    """
    clone = tmp_path / name
    git(repository=tmp_path, arguments=['clone', '--quiet', str(origin), str(clone)])
    return clone


def todays_build(*, clone: Path, tmp_path: Path) -> tuple[LedgerRow, ...]:
    """Return the rows today's build publishes for a clone (``merged_ledger``, nothing pending).

    Returns:
        The published rows.

    """
    return merged_ledger(
        ledger=LedgerInputs(
            project_root=clone,
            settings=load_project_settings(project_root=clone),
            pending_path=tmp_path / 'no-pending.jsonl',
        ),
        include_uncommitted_changes=False,
    ).rows


def test_every_published_row_with_a_row_file_names_its_landing_commit(tmp_path):
    """Today's build publishes each landed row at its landing commit, not its recorded one.

    The row file landed by a squash merge: its rows recorded the branch commit, which the squash
    discarded. The ledger today's build publishes (``merged_ledger``, ``include_uncommitted_
    changes=False``) names the landing commit, so the migration can place a row only on
    gh-pages by its published commit (the plan's Task 1 assumption).
    """
    origin = make_origin(tmp_path=tmp_path)
    row = row_measured_on_branch(origin=origin, measured_at='2026-12-01T10:00:00+00:00')
    landed = land_by_squash(origin=origin, file_name='row.json', rows_text=ledger_text(rows=[row]))
    first_clone = clone_of(tmp_path=tmp_path, origin=origin)
    built = todays_build(clone=first_clone, tmp_path=tmp_path)
    publish_ledger(origin=origin, rows=built)
    git(repository=first_clone, arguments=['fetch', '--quiet', 'origin'])

    settings = load_project_settings(project_root=first_clone)
    published = parse_ledger(
        text=published_ledger_text(
            project_root=first_clone, published_ledger=settings.published_ledger
        )
    ).rows
    landing = landed_row_files(
        repository=first_clone,
        ledger_directory=LEDGER_DIRECTORY,
        paths=settings.code_tree_paths,
        revision=settings.landed_ref,
    )

    assert [published_row.key for published_row in published] == [row.key]
    assert landing[landed.file_name].commit == landed.landing_commit
    assert published[0].commit == landing[landed.file_name].commit
    # The assertion means something: the row recorded another commit
    assert row.commit == BRANCH_COMMIT != landed.landing_commit


class MigrationFixture(NamedTuple):
    """A clone whose history holds every kind of row the migration places.

    Attributes:
        clone: The checkout the migration runs in (``origin/main`` and ``origin/gh-pages`` set).
        origin: The repository it was cloned from.
        landed_row: A row of a row file a squash merge landed (published, relabelled, too).
        history_row: A row with no code tree, recorded on a main commit (a landed row file).
        gh_pages_only_row: A row with no row file, only in the published ledger.
        landing_commit: The squash commit that landed ``landed_row``'s file.
        first_commit: Main's first commit (``history_row``'s and ``gh_pages_only_row``'s).
        first_committed_at: Its date.

    """

    clone: Path
    origin: Path
    landed_row: LedgerRow
    history_row: LedgerRow
    gh_pages_only_row: LedgerRow
    landing_commit: str
    first_commit: str
    first_committed_at: str


def build_migration_history(*, tmp_path: Path) -> MigrationFixture:
    """Return a clone with a landed row, a history row and a row only on gh-pages.

    A plain function, so the tests of the page built from the bucket
    (tests/test_generate_performance_graphs.py) start from the same repository.

    Returns:
        The clone and its rows.

    """
    origin = make_origin(tmp_path=tmp_path)
    first_commit = git(repository=origin, arguments=['rev-parse', 'HEAD']).strip()
    landed_row = row_measured_on_branch(origin=origin, measured_at='2026-12-01T10:00:00+00:00')
    # A commit's hash fixes its date: a row recorded at a main commit records that commit's date
    first_committed_at = git(
        repository=origin, arguments=['show', '-s', '--format=%cI', first_commit]
    ).strip()
    history_row = ledger_row(
        commit=first_commit,
        committed_at=first_committed_at,
        measured_at='2026-12-01T11:00:00+00:00',
    )
    landed = land_by_squash(
        origin=origin,
        file_name='landed.json',
        rows_text=ledger_text(rows=[landed_row, history_row]),
    )
    gh_pages_only_row = ledger_row(
        commit=first_commit,
        committed_at=first_committed_at,
        measured_at='2026-12-01T12:00:00+00:00',
    )
    builder_clone = clone_of(tmp_path=tmp_path, origin=origin, name='builder')
    publish_ledger(
        origin=origin,
        rows=(*todays_build(clone=builder_clone, tmp_path=tmp_path), gh_pages_only_row),
    )
    return MigrationFixture(
        clone=clone_of(tmp_path=tmp_path, origin=origin),
        origin=origin,
        landed_row=landed_row,
        history_row=history_row,
        gh_pages_only_row=gh_pages_only_row,
        landing_commit=landed.landing_commit,
        first_commit=first_commit,
        first_committed_at=first_committed_at,
    )


@pytest.fixture
def history(tmp_path: Path) -> MigrationFixture:
    """Return ``build_migration_history``'s clone.

    Returns:
        The clone and its rows.

    """
    return build_migration_history(tmp_path=tmp_path)


def gathered_by_key(*, clone: Path, worktrees: tuple[Path, ...] = ()):
    """Gather the clone's rows with its own settings.

    Returns:
        ``GatheredRows``' rows by ``LedgerRow.key``, and the whole result.

    """
    gathered = gather_rows(
        repository=clone, worktrees=worktrees, settings=load_project_settings(project_root=clone)
    )
    return {item.row.key: item for item in gathered.rows}, gathered


def test_a_row_in_a_row_file_and_on_gh_pages_is_gathered_once_from_the_file(history):
    """The row file's bytes win over its relabelled gh-pages copy: never a conflict."""
    by_key, gathered = gathered_by_key(clone=history.clone)
    landed = by_key[history.landed_row.key]
    assert landed.source.endswith('landed.json')
    assert landed.body == ledger_text(rows=[history.landed_row]).encode('utf-8')
    assert len(gathered.rows) == 3
    assert not gathered.conflicts


def test_a_row_only_on_gh_pages_is_gathered_with_its_published_commit(history):
    """A row with no file is gathered from gh-pages, placed at the commit published for it."""
    by_key, _ = gathered_by_key(clone=history.clone)
    only = by_key[history.gh_pages_only_row.key]
    assert only.source == 'gh-pages'
    assert only.placement == history.first_commit


def test_a_file_row_that_did_not_land_but_is_published_takes_the_published_commit(history):
    """A row whose file did not land takes its gh-pages copy's commit, as today's build shows it."""
    measured_at = '2026-12-02T10:00:00+00:00'
    unlanded = ledger_row(commit=BRANCH_COMMIT, measured_at=measured_at).model_copy(
        update={'code_tree': 'c' * 40}
    )
    published_copy = ledger_row(
        commit=history.first_commit,
        committed_at=history.first_committed_at,
        measured_at=measured_at,
    ).model_copy(update={'code_tree': 'c' * 40})
    publish_ledger(origin=history.origin, rows=(history.gh_pages_only_row, published_copy))
    git(repository=history.clone, arguments=['fetch', '--quiet', 'origin'])
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'untracked.json', text=ledger_text(rows=[unlanded])
    )

    by_key, _ = gathered_by_key(clone=history.clone)

    assert by_key[unlanded.key].source.endswith('untracked.json')
    assert by_key[unlanded.key].body == ledger_text(rows=[unlanded]).encode('utf-8')
    assert by_key[unlanded.key].placement == history.first_commit


def test_a_row_file_that_did_not_land_and_is_not_published_is_gathered_unplaced(history):
    """Its rows are uploaded (the data is kept) but have no place in the manifest."""
    unlanded = ledger_row(commit=BRANCH_COMMIT, measured_at='2026-12-02T11:00:00+00:00')
    unlanded = unlanded.model_copy(update={'code_tree': 'c' * 40})
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'untracked.json', text=ledger_text(rows=[unlanded])
    )
    by_key, _ = gathered_by_key(clone=history.clone)
    assert by_key[unlanded.key].placement is None


def test_uncommitted_row_files_of_named_worktrees_are_gathered(history, tmp_path):
    """A row file only in another checkout's ledger directory is gathered (and not placed)."""
    worktree = tmp_path / 'worktree'
    git(
        repository=history.clone,
        arguments=['worktree', 'add', '--quiet', '--detach', str(worktree)],
    )
    extra = ledger_row(
        commit=history.first_commit, measured_at='2026-12-03T10:00:00+00:00'
    ).model_copy(update={'code_tree': 'd' * 40})
    write_fixture(path=worktree / LEDGER_DIRECTORY / 'extra.json', text=ledger_text(rows=[extra]))

    by_key, _ = gathered_by_key(clone=history.clone, worktrees=(worktree,))

    assert by_key[extra.key].source == str(worktree / LEDGER_DIRECTORY / 'extra.json')
    assert by_key[extra.key].placement is None


def test_a_path_that_is_not_a_checkout_is_refused_by_name(history, tmp_path):
    """Another repository, a plain folder, a missing path and a checkout with no ledger: refused."""
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    other_repository = make_origin(tmp_path=elsewhere)
    plain = tmp_path / 'plain'
    plain.mkdir()
    without_ledger = tmp_path / 'without-ledger'
    # main's first commit predates the ledger directory
    git(
        repository=history.clone,
        arguments=[
            'worktree',
            'add',
            '--quiet',
            '--detach',
            str(without_ledger),
            history.first_commit,
        ],
    )

    for refused in (other_repository, plain, without_ledger, tmp_path / 'missing'):
        with pytest.raises(NotACheckoutError, match=re.escape(str(refused))):
            gathered_by_key(clone=history.clone, worktrees=(refused,))


def test_an_unreadable_row_file_is_skipped_and_named(history):
    """A truncated row file is left out with its path; the other rows are still gathered."""
    broken = history.clone / LEDGER_DIRECTORY / 'broken.json'
    write_fixture(path=broken, text='{"recording": "trunc')
    by_key, gathered = gathered_by_key(clone=history.clone)
    assert [entry for entry in gathered.skipped if str(broken) in entry]
    assert history.landed_row.key in by_key
    assert len(gathered.rows) == 3


def test_a_row_file_that_is_not_text_is_skipped_and_named(history):
    """Bytes that are not UTF-8 are as unreadable as a truncated write."""
    broken = history.clone / LEDGER_DIRECTORY / 'binary.json'
    broken.write_bytes(b'\xff\xfe\x00')
    by_key, gathered = gathered_by_key(clone=history.clone)
    assert [entry for entry in gathered.skipped if str(broken) in entry]
    assert len(by_key) == 3


def test_a_history_row_is_placed_at_its_recorded_commit_on_main_or_not(history):
    """A row with no code tree is shown at its recorded commit, as today's page shows it."""
    off_main = ledger_row(commit=BRANCH_COMMIT, measured_at='2026-12-04T10:00:00+00:00')
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'zz-history.json', text=ledger_text(rows=[off_main])
    )

    by_key, _ = gathered_by_key(clone=history.clone)

    assert by_key[history.history_row.key].placement == history.first_commit
    assert by_key[off_main.key].placement == BRANCH_COMMIT


def test_a_history_row_with_uncommitted_changes_has_no_place(history):
    """Today's page leaves a row that measured uncommitted changes out."""
    dirty = ledger_row(
        commit=history.first_commit, measured_at='2026-12-04T11:00:00+00:00'
    ).model_copy(update={'allowed_uncommitted_changes': True})
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'zz-history.json', text=ledger_text(rows=[dirty])
    )

    by_key, _ = gathered_by_key(clone=history.clone)

    assert dirty.key in by_key
    assert by_key[dirty.key].placement is None


def test_a_commitless_row_is_placed_as_shown_with_no_commit(history, tmp_path):
    """The page shows a commitless row in its ledger file and draws it on no graph: so say so."""
    no_commit = ledger_row(commit=None, measured_at='2026-12-04T12:00:00+00:00')
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'zz-history.json',
        text=ledger_text(rows=[no_commit]),
    )

    by_key, gathered = gathered_by_key(clone=history.clone)
    build = todays_build(clone=history.clone, tmp_path=tmp_path)

    assert by_key[no_commit.key].placement == NO_COMMIT
    assert no_commit.key in {row.key for row in build}
    # Today's graphs hold no point for it
    assert not [
        point
        for series in performance_series(rows=build, recording_renames={})
        for point in series.rows
        if point.key == no_commit.key
    ]
    assert PlacementLine(key=row_key(row=no_commit), commit=NO_COMMIT) in placements(
        rows=gathered.rows
    )


def test_a_row_only_on_gh_pages_is_placed_at_its_published_commit_on_main_or_not(history):
    """Today's page shows a published row at its commit even when that is no main commit."""
    off_main = ledger_row(commit=BRANCH_COMMIT, measured_at='2026-12-05T10:00:00+00:00')
    publish_ledger(origin=history.origin, rows=(history.gh_pages_only_row, off_main))
    git(repository=history.clone, arguments=['fetch', '--quiet', 'origin'])

    by_key, _ = gathered_by_key(clone=history.clone)

    assert by_key[off_main.key].source == 'gh-pages'
    assert by_key[off_main.key].placement == BRANCH_COMMIT


class EveryKindOfRow(NamedTuple):
    """The rows ``add_every_kind_of_row`` added to a history, by what they are.

    Attributes:
        unlanded_published: A row file that did not land, whose row is published.
        unlanded_hidden: A row file that did not land and is not published.
        off_main_gh_pages: A row only on gh-pages, at a commit that is not on main.
        off_main_history: A history row at a commit that is not on main.
        dirty: A history row measured on uncommitted changes.
        no_commit: A history row that names no commit.

    """

    unlanded_published: LedgerRow
    unlanded_hidden: LedgerRow
    off_main_gh_pages: LedgerRow
    off_main_history: LedgerRow
    dirty: LedgerRow
    no_commit: LedgerRow


def add_every_kind_of_row(*, history: MigrationFixture) -> EveryKindOfRow:
    """Add the other kinds of row the migration places to a history (and fetch gh-pages).

    Returns:
        The rows added.

    """
    measured_at = '2026-12-02T11:00:00+00:00'
    unlanded_published = ledger_row(commit=BRANCH_COMMIT, measured_at=measured_at).model_copy(
        update={'code_tree': 'c' * 40}
    )
    published_copy = ledger_row(
        commit=history.first_commit,
        committed_at=history.first_committed_at,
        measured_at=measured_at,
    ).model_copy(update={'code_tree': 'c' * 40})
    off_main_gh_pages = ledger_row(commit=BRANCH_COMMIT, measured_at='2026-12-05T10:00:00+00:00')
    publish_ledger(
        origin=history.origin,
        rows=(history.gh_pages_only_row, published_copy, off_main_gh_pages),
    )
    git(repository=history.clone, arguments=['fetch', '--quiet', 'origin'])
    unlanded_hidden = ledger_row(commit=BRANCH_COMMIT, measured_at='2026-12-02T12:00:00+00:00')
    unlanded_hidden = unlanded_hidden.model_copy(update={'code_tree': 'e' * 40})
    off_main_history = ledger_row(commit=BRANCH_COMMIT, measured_at='2026-12-04T10:00:00+00:00')
    dirty = ledger_row(
        commit=history.first_commit, measured_at='2026-12-04T11:00:00+00:00'
    ).model_copy(update={'allowed_uncommitted_changes': True})
    no_commit = ledger_row(commit=None, measured_at='2026-12-04T12:00:00+00:00')
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'untracked.json',
        text=ledger_text(
            rows=[unlanded_published, unlanded_hidden, off_main_history, dirty, no_commit]
        ),
    )
    return EveryKindOfRow(
        unlanded_published=unlanded_published,
        unlanded_hidden=unlanded_hidden,
        off_main_gh_pages=off_main_gh_pages,
        off_main_history=off_main_history,
        dirty=dirty,
        no_commit=no_commit,
    )


def test_the_manifest_places_each_row_where_todays_build_does(history, tmp_path):
    """The manifest's commits are the ones today's build shows, row for row, of every kind.

    A landed row, a history row, a gh-pages-only row, a row file that did not land but is
    published, and history rows off main; a row file that did not land and is not published, a
    dirty history row is in neither the build nor the manifest; a commitless row is in both.
    """
    extra = add_every_kind_of_row(history=history)
    build = todays_build(clone=history.clone, tmp_path=tmp_path)
    today = {row_key(row=row): row.commit or NO_COMMIT for row in build}
    _, gathered = gathered_by_key(clone=history.clone)

    manifest = {line.key: line.commit for line in placements(rows=gathered.rows)}

    assert manifest == today
    assert manifest[row_key(row=history.landed_row)] == history.landing_commit
    assert manifest[row_key(row=extra.unlanded_published)] == history.first_commit
    assert manifest[row_key(row=extra.off_main_gh_pages)] == BRANCH_COMMIT
    assert manifest[row_key(row=extra.off_main_history)] == BRANCH_COMMIT
    assert manifest[row_key(row=extra.no_commit)] == NO_COMMIT
    for hidden in (extra.unlanded_hidden, extra.dirty):
        assert row_key(row=hidden) not in manifest
    assert row_key(row=extra.dirty) not in today


def test_the_manifest_is_one_sorted_json_object_per_line():
    """Keys sorted inside each line, lines sorted by object key."""
    lines = [
        PlacementLine(key='a/key', commit='1' * 40),
        PlacementLine(key='b/key', commit=NO_COMMIT),
    ]
    text = manifest_text(placements=lines)
    assert text == (
        f'{{"commit":"{"1" * 40}","key":"a/key"}}\n{{"commit":"no-commit","key":"b/key"}}\n'
    )
    assert parse_manifest(text=text) == lines


@pytest.mark.parametrize(
    'line',
    [
        '{"commit":"abc","key":"a"}',
        f'{{"commit":"{"A" * 40}","key":"a"}}',
        '{"commit":null,"key":"a"}',
        f'{{"commit":"{"1" * 40}","key":"a","extra":1}}',
        f'{{"commit":"{"1" * 40}"}}',
    ],
)
def test_a_manifest_line_that_is_not_a_commit_or_no_commit_is_refused(line):
    """One validated format: a full lower-case commit or the explicit no-commit, nothing else."""
    with pytest.raises(ValidationError):
        parse_manifest(text=line + '\n')


def run_migration(
    *,
    history: MigrationFixture,
    bucket: RowBucketFake,
    benchmarks_directory: Path,
    account_check=lambda: None,
):
    """Run ``migrate`` on the fixture's clone.

    Returns:
        The report.

    """
    return migrate(
        repository=history.clone,
        worktrees=(),
        bucket=bucket,
        benchmarks_directory=benchmarks_directory,
        account_check=account_check,
    )


class FailingOnThirdRowBucket(RowBucketFake):
    """A bucket whose third row put fails, as a dropped connection would."""

    def put_if_absent(self, *, key: str, body: bytes) -> bool:
        """Store the body, but fail the third row put.

        Returns:
            What ``RowBucketFake`` returns.

        Raises:
            ConnectionError: On the third put of a row.

        """
        if (
            key.startswith(ROWS_PREFIX)
            and sum(1 for name in self.objects if name.startswith(ROWS_PREFIX)) == 2
        ):
            message = 'connection dropped'
            raise ConnectionError(message)
        return super().put_if_absent(key=key, body=body)


def test_a_complete_migration_verifies_and_a_rerun_uploads_nothing(history, tmp_path):
    """Every row, the archive and the manifest are stored and verified; a second run is a no-op."""
    benchmarks = tmp_path / 'benchmarks'
    write_fixture(path=benchmarks / 'Darwin-CPython-3.13-64bit' / '0001_a.json', text='{"a": 1}\n')
    bucket = RowBucketFake()

    first = run_migration(history=history, bucket=bucket, benchmarks_directory=benchmarks)
    second = run_migration(history=history, bucket=bucket, benchmarks_directory=benchmarks)

    assert first.problems == ()
    assert first.conflicts == ()
    # Three rows, one archived benchmark, the manifest
    assert len(bucket.objects) == 5
    assert sum(first.uploaded.values()) == 5 - 1
    assert second.uploaded == {}
    assert sum(second.already_there.values()) == 4
    assert second.problems == ()
    assert (
        first.origin_main
        == git(repository=history.clone, arguments=['rev-parse', 'origin/main']).strip()
    )
    assert (
        first.origin_gh_pages
        == git(repository=history.clone, arguments=['rev-parse', 'origin/gh-pages']).strip()
    )
    assert first.placed == 3


def test_a_rerun_uploads_only_what_is_missing(history, tmp_path):
    """A stop part way leaves some rows up: the rerun puts the others and nothing twice."""
    bucket = RowBucketFake()
    run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')
    missing = row_key(row=history.history_row)
    del bucket.objects[missing]
    bucket.calls.clear()

    report = run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    assert sum(report.uploaded.values()) == 1
    stored_now = [call for call in bucket.calls if call[0] == 'put_if_absent']
    assert missing in {call[1]['key'] for call in stored_now}
    assert report.problems == ()


def test_the_manifest_is_written_after_every_row(history, tmp_path):
    """A put that fails part way leaves no manifest (a rerun writes it once all rows are up)."""
    bucket = FailingOnThirdRowBucket()

    with pytest.raises(ConnectionError):
        run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    assert PLACEMENTS_KEY not in bucket.objects
    assert len([key for key in bucket.objects if key.startswith(ROWS_PREFIX)]) == 2


def test_a_different_existing_manifest_is_refused_naming_the_line(history, tmp_path):
    """A stored manifest must be byte-equal to what this run would write."""
    bucket = RowBucketFake()
    run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')
    lines = bucket.objects[PLACEMENTS_KEY].decode('utf-8').splitlines()
    lines[1] = json.dumps({'commit': 'f' * 40, 'key': json.loads(lines[1])['key']}, sort_keys=True)
    bucket.objects[PLACEMENTS_KEY] = ('\n'.join(lines) + '\n').encode('utf-8')

    with pytest.raises(ManifestMismatchError, match='line 2'):
        run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')


def test_a_manifest_differing_only_in_a_missing_last_line_is_refused(history, tmp_path):
    """A shorter stored manifest differs at the first line it lacks."""
    bucket = RowBucketFake()
    run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')
    lines = bucket.objects[PLACEMENTS_KEY].decode('utf-8').splitlines()
    bucket.objects[PLACEMENTS_KEY] = ('\n'.join(lines[:-1]) + '\n').encode('utf-8')

    with pytest.raises(ManifestMismatchError, match=f'line {len(lines)}'):
        run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')


def test_benchmarks_are_archived_under_their_paths(history, tmp_path):
    """Each benchmark file lands at ``archive/benchmarks-2026/<path below it>``, byte for byte."""
    benchmarks = tmp_path / 'benchmarks'
    write_fixture(path=benchmarks / 'Linux-CPython-3.14-64bit' / '0002_b.json', text='{"b": 2}\n')
    write_fixture(path=benchmarks / '0003_c.json', text='{"c": 3}\n')
    bucket = RowBucketFake()

    report = run_migration(history=history, bucket=bucket, benchmarks_directory=benchmarks)

    assert bucket.objects[f'{ARCHIVE_DIRECTORY_KEY}Linux-CPython-3.14-64bit/0002_b.json'] == (
        b'{"b": 2}\n'
    )
    assert bucket.objects[f'{ARCHIVE_DIRECTORY_KEY}0003_c.json'] == b'{"c": 3}\n'
    assert report.uploaded['archive/'] == 2


def test_the_account_is_checked_before_anything(history, tmp_path):
    """A refused account stops the run before git is fetched or the bucket is touched."""
    git(repository=history.origin, arguments=['commit', '--quiet', '--allow-empty', '-m', 'later'])
    before = git(repository=history.clone, arguments=['rev-parse', 'origin/main']).strip()
    bucket = RowBucketFake()

    def refuse() -> None:
        message = 'the accounts differ'
        raise WrongAccountError(message)

    with pytest.raises(WrongAccountError):
        run_migration(
            history=history,
            bucket=bucket,
            benchmarks_directory=tmp_path / 'none',
            account_check=refuse,
        )

    assert bucket.calls == []
    assert git(repository=history.clone, arguments=['rev-parse', 'origin/main']).strip() == before


def test_a_head_behind_origin_main_is_refused_naming_both_commits(history, tmp_path):
    """The run fetches first, sees main moved on, and refuses before gathering or writing."""
    git(repository=history.origin, arguments=['commit', '--quiet', '--allow-empty', '-m', 'later'])
    newest = git(repository=history.origin, arguments=['rev-parse', 'main']).strip()
    head = git(repository=history.clone, arguments=['rev-parse', 'HEAD']).strip()
    bucket = RowBucketFake()

    with pytest.raises(CheckoutNotOnMainError) as refusal:
        run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    assert head in str(refusal.value)
    assert newest in str(refusal.value)
    assert bucket.calls == []


def test_a_head_ahead_of_origin_main_is_refused_naming_both_commits(history, tmp_path):
    """A local commit makes HEAD differ from origin/main: refused."""
    git(repository=history.clone, arguments=['commit', '--quiet', '--allow-empty', '-m', 'local'])
    head = git(repository=history.clone, arguments=['rev-parse', 'HEAD']).strip()
    origin_main = git(repository=history.clone, arguments=['rev-parse', 'origin/main']).strip()
    bucket = RowBucketFake()

    with pytest.raises(CheckoutNotOnMainError) as refusal:
        run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    assert head in str(refusal.value)
    assert origin_main in str(refusal.value)
    assert head != origin_main
    assert bucket.calls == []


def test_a_head_equal_to_origin_main_is_accepted_and_the_report_names_it(history, tmp_path):
    """HEAD equals origin/main (and the fetch brought nothing new): the run goes on."""
    report = run_migration(
        history=history, bucket=RowBucketFake(), benchmarks_directory=tmp_path / 'none'
    )
    expected = git(repository=history.clone, arguments=['rev-parse', 'HEAD']).strip()
    assert report.origin_main == expected
    assert report.verified


def test_a_changed_tracked_row_file_is_refused_but_an_untracked_one_is_not(history, tmp_path):
    """Tracked ledger files must match HEAD; the untracked ones are the data."""
    tracked = history.clone / LEDGER_DIRECTORY / 'landed.json'
    write_fixture(path=history.clone / LEDGER_DIRECTORY / 'untracked.json', text='')
    bucket = RowBucketFake()
    run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    tracked.write_bytes(tracked.read_bytes() + b'\n')
    with pytest.raises(CheckoutNotOnMainError, match=r'landed\.json'):
        run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')


def test_a_dry_run_and_the_command_refuse_a_checkout_that_is_not_main(
    history, mocker: MockerFixture, command_environment, capsys
):
    """Both stop with "not verified" and the two commits on standard error, writing nothing."""
    del command_environment
    git(repository=history.clone, arguments=['commit', '--quiet', '--allow-empty', '-m', 'local'])
    head = git(repository=history.clone, arguments=['rev-parse', 'HEAD']).strip()
    bucket = RowBucketFake()
    mocker.patch('scripts.migrate_performance_rows.open_bucket', return_value=bucket)
    mocker.patch('scripts.migrate_performance_rows.check_account')

    for arguments in ([], ['--dry-run']):
        assert migrate_performance_rows.main(arguments) == ExitCode.UNUSABLE_INPUT
        shown = capsys.readouterr()
        assert head in shown.err
        assert 'not verified' in shown.err
    assert bucket.calls == []


def test_a_different_row_already_stored_under_a_key_is_a_conflict_and_no_manifest(
    history, tmp_path
):
    """Rows are never replaced: the conflict is reported, the manifest is not written."""
    bucket = RowBucketFake()
    bucket.objects[row_key(row=history.landed_row)] = b'something else\n'

    report = run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    assert [entry for entry in report.conflicts if row_key(row=history.landed_row) in entry]
    assert PLACEMENTS_KEY not in bucket.objects
    assert report.placed == 0


def test_two_rows_for_one_object_key_are_a_conflict_and_the_first_wins(history):
    """Two row keys (differing in OS version) with one object key: the second is reported."""
    other_os = history.history_row.model_copy(
        update={
            'run': history.history_row.run.model_copy(
                update={'machine': 'macOS-27.1-arm64-arm-64bit'}
            )
        }
    )
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'zzz.json', text=ledger_text(rows=[other_os])
    )
    assert other_os.key != history.history_row.key
    assert row_key(row=other_os) == row_key(row=history.history_row)

    by_key, gathered = gathered_by_key(clone=history.clone)

    assert history.history_row.key in by_key
    assert other_os.key not in by_key
    assert [entry for entry in gathered.conflicts if row_key(row=other_os) in entry]


def prefix_sources(rows):
    """Return the objects a bucket must hold for rows (their keys and bytes)."""
    return {row_key(row=row): ledger_text(rows=[row]).encode('utf-8') for row in rows}


def test_a_missing_object_fails_verification(history):
    """A planted missing key: named, and the prefix count differs."""
    sources = prefix_sources([history.landed_row, history.history_row])
    bucket = RowBucketFake()
    for key, body in sources.items():
        bucket.objects[key] = body
    del bucket.objects[row_key(row=history.history_row)]

    problems = verify(sources=sources, bucket=bucket)

    assert any(
        row_key(row=history.history_row) in problem and 'missing' in problem for problem in problems
    )
    assert any(
        'holds 1 objects, sources 2' in problem
        and f'missing from it: {row_key(row=history.history_row)}' in problem
        for problem in problems
    )


def test_a_checksum_mismatch_fails_verification(history):
    """A planted changed body: named."""
    sources = prefix_sources([history.landed_row])
    bucket = RowBucketFake()
    key = row_key(row=history.landed_row)
    bucket.objects[key] = b'changed\n'

    problems = verify(sources=sources, bucket=bucket)

    assert [problem for problem in problems if key in problem and 'SHA-256' in problem]


def test_a_complete_set_verifies_even_without_stored_checksums(history):
    """A bucket whose objects hold no checksum is compared by bytes."""
    sources = prefix_sources([history.landed_row, history.history_row])
    bucket = RowBucketFake(without_checksum=True)
    bucket.objects.update(sources)
    assert verify(sources=sources, bucket=bucket) == []


def test_an_object_the_sources_lack_fails_the_prefix_count(history):
    """The bucket holding more than the sources is not verified (the count must be equal)."""
    sources = prefix_sources([history.landed_row])
    bucket = RowBucketFake()
    bucket.objects.update(sources)
    extra = row_key(row=history.history_row)
    bucket.objects[extra] = b'x\n'
    problems = verify(sources=sources, bucket=bucket)
    assert any(
        'holds 2 objects, sources 1' in problem
        and f'extra in the bucket: {extra};' in problem
        and 'missing from it: none' in problem
        for problem in problems
    )


def test_many_stray_keys_are_named_up_to_a_limit(history):
    """A message lists five stray keys and says how many more there are."""
    sources = prefix_sources([history.landed_row])
    bucket = RowBucketFake()
    bucket.objects.update(sources)
    prefix = row_key(row=history.landed_row).rpartition('/')[0].rpartition('/')[0]
    strays = [f'{prefix}/stray-{number}/1.json' for number in range(8)]
    bucket.objects.update(dict.fromkeys(strays, b'x\n'))

    problems = verify(sources=sources, bucket=bucket)

    assert [problem for problem in problems if strays[0] in problem and 'and 3 more' in problem]
    assert not [problem for problem in problems if strays[7] in problem]


def test_the_help_says_to_run_it_before_any_pi_uploads():
    """The command's help carries the ordering the verification needs."""
    description = migrate_performance_rows.build_parser().description or ''
    assert 'before any Raspberry Pi uploads' in description


@pytest.fixture
def command_environment(monkeypatch: pytest.MonkeyPatch, history: MigrationFixture) -> None:
    """Point the process at the fake target and the command at the fixture's clone."""
    for name, value in FAKE_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(migrate_performance_rows, 'PROJECT_ROOT', history.clone)


def test_the_command_exits_zero_and_prints_verified(
    mocker: MockerFixture, command_environment, capsys
):
    """A complete migration exits 0 and prints "verified"; no account or bucket is named."""
    del command_environment
    bucket = RowBucketFake()
    mocker.patch('scripts.migrate_performance_rows.open_bucket', return_value=bucket)
    mocker.patch('scripts.migrate_performance_rows.check_account')

    status = migrate_performance_rows.main([])

    shown = capsys.readouterr()
    assert status == ExitCode.SUCCESS
    assert shown.out.rstrip().endswith('verified')
    assert 'not verified' not in shown.out
    assert 'placements in the manifest: 3' in shown.out
    assert BUCKET_NAME not in shown.out + shown.err
    assert STORE_ACCOUNT not in shown.out + shown.err


def test_the_command_exits_non_zero_and_says_not_verified_on_a_mismatch(
    history, mocker: MockerFixture, command_environment, capsys
):
    """A stored body that differs is not verified: non-zero exit and the words on output."""
    del command_environment
    bucket = RowBucketFake()
    bucket.objects[row_key(row=history.landed_row)] = b'something else\n'
    mocker.patch('scripts.migrate_performance_rows.open_bucket', return_value=bucket)
    mocker.patch('scripts.migrate_performance_rows.check_account')

    status = migrate_performance_rows.main([])

    shown = capsys.readouterr()
    assert status != ExitCode.SUCCESS
    assert 'not verified' in shown.out


def test_the_command_refuses_a_wrong_account_and_a_bad_worktree(
    tmp_path, mocker: MockerFixture, command_environment, capsys
):
    """Both stop the run with a non-zero exit, "not verified" and the reason on standard error."""
    del command_environment
    mocker.patch('scripts.migrate_performance_rows.open_bucket', return_value=RowBucketFake())
    mocker.patch(
        'scripts.migrate_performance_rows.check_account',
        side_effect=WrongAccountError('the accounts differ'),
    )
    assert migrate_performance_rows.main([]) == ExitCode.UNUSABLE_INPUT
    assert 'the accounts differ' in capsys.readouterr().err

    mocker.patch('scripts.migrate_performance_rows.check_account')
    assert (
        migrate_performance_rows.main(['--worktree', str(tmp_path / 'missing')])
        == ExitCode.UNUSABLE_INPUT
    )
    assert 'not verified' in capsys.readouterr().err


def test_the_command_without_its_settings_is_refused(monkeypatch, capsys):
    """No target settings: refused naming them, before anything else."""
    for name in FAKE_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    assert migrate_performance_rows.main([]) == ExitCode.OPTIONS_REFUSED
    assert 'GLITCHYGAMES' in capsys.readouterr().err


def test_a_failing_request_stops_the_command(mocker: MockerFixture, command_environment, capsys):
    """A failing request is the service's: a distinct non-zero exit with "not verified"."""
    del command_environment
    mocker.patch(
        'scripts.migrate_performance_rows.open_bucket',
        side_effect=migrate_performance_rows.StoreRequestError(
            operation='put', subject='key', reason='boom'
        ),
    )
    mocker.patch('scripts.migrate_performance_rows.check_account')
    assert migrate_performance_rows.main([]) == ExitCode.SERVICE_UNAVAILABLE
    assert 'not verified' in capsys.readouterr().err


def test_a_skipped_row_file_stops_the_run_before_anything_is_written(history, tmp_path):
    """A truncated row file would be missing from a manifest that is written once: not verified."""
    broken = history.clone / LEDGER_DIRECTORY / 'broken.json'
    write_fixture(path=broken, text='{"recording": "trunc')
    bucket = RowBucketFake()

    report = run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    assert not report.verified
    assert [entry for entry in report.skipped if str(broken) in entry]
    assert report.problems
    assert bucket.objects == {}
    assert bucket.calls == []
    assert PLACEMENTS_KEY not in bucket.objects


def test_the_command_names_the_skipped_file_and_exits_non_zero(
    history, mocker: MockerFixture, command_environment, capsys
):
    """The command prints "not verified" with the skipped path and writes nothing."""
    del command_environment
    broken = history.clone / LEDGER_DIRECTORY / 'broken.json'
    write_fixture(path=broken, text='{"recording": "trunc')
    bucket = RowBucketFake()
    mocker.patch('scripts.migrate_performance_rows.open_bucket', return_value=bucket)
    mocker.patch('scripts.migrate_performance_rows.check_account')

    status = migrate_performance_rows.main([])

    shown = capsys.readouterr()
    assert status == ExitCode.UNUSABLE_INPUT
    assert 'not verified' in shown.out
    assert str(broken) in shown.out
    assert bucket.calls == []


def test_a_dry_run_writes_nothing_and_prints_the_counts(
    history, tmp_path, mocker: MockerFixture, command_environment, capsys
):
    """--dry-run: account check, fetch and gather only; counts, worktrees and commits printed."""
    del command_environment
    worktree = tmp_path / 'worktree'
    git(
        repository=history.clone,
        arguments=['worktree', 'add', '--quiet', '--detach', str(worktree)],
    )
    write_fixture(
        path=history.clone / LEDGER_DIRECTORY / 'unshown.json',
        text=ledger_text(
            rows=[ledger_row(commit=BRANCH_COMMIT, measured_at='2026-12-09T10:00:00+00:00')]
        ),
    )
    bucket = RowBucketFake()
    opened = mocker.patch('scripts.migrate_performance_rows.open_bucket', return_value=bucket)
    checked = mocker.patch('scripts.migrate_performance_rows.check_account')

    status = migrate_performance_rows.main(['--dry-run', '--worktree', str(worktree)])

    shown = capsys.readouterr().out
    assert status == ExitCode.SUCCESS
    checked.assert_called_once()
    opened.assert_not_called()
    assert bucket.calls == []
    assert bucket.objects == {}
    # The history row of 'unshown.json' is clean, so today's page shows it at its commit
    assert 'rows to upload: 4' in shown
    assert 'placed at a commit: 4' in shown
    assert 'placed with no commit: 0' in shown
    assert 'unplaced' in shown
    assert 'skipped: 0' in shown
    assert 'conflicts: 0' in shown
    assert f'worktree {worktree}' in shown
    for reference in ('origin/main', 'origin/gh-pages', 'HEAD'):
        expected = git(
            repository=history.clone,
            arguments=['rev-parse', reference.removeprefix('HEAD') or 'HEAD'],
        ).strip()
        assert f'{reference} {expected}' in shown
    assert shown.rstrip().endswith('dry run: nothing was written')
    assert BUCKET_NAME not in shown
    assert STORE_ACCOUNT not in shown


def test_a_dry_run_with_a_skipped_file_says_a_real_run_would_stop(
    history, mocker: MockerFixture, command_environment, capsys
):
    """The dry run lists the skipped file and exits non-zero."""
    del command_environment
    broken = history.clone / LEDGER_DIRECTORY / 'broken.json'
    write_fixture(path=broken, text='{"recording": "trunc')
    mocker.patch('scripts.migrate_performance_rows.check_account')

    status = migrate_performance_rows.main(['--dry-run'])

    shown = capsys.readouterr().out
    assert status == ExitCode.UNUSABLE_INPUT
    assert 'skipped: 1' in shown
    assert str(broken) in shown
    assert 'a real run would stop before writing anything' in shown


def test_the_help_says_to_dry_run_first():
    """The command's help carries the look-before-write step."""
    parser = migrate_performance_rows.build_parser()
    assert 'dry-run first' in (parser.description or '')
    assert '--dry-run' in parser.format_help()


def minute_of_january_2027(*, number: int) -> str:
    """Return the ``measured_at`` of the number-th minute of 2027-01-01."""
    day, minute_of_day = divmod(number, 24 * 60)
    hour, minute = divmod(minute_of_day, 60)
    return f'2027-01-{1 + day:02d}T{hour:02d}:{minute:02d}:00+00:00'


def test_a_prefix_of_more_than_one_page_verifies_through_the_fakes_paging(history, tmp_path):
    """1,001+ rows of one machine: verification lists every page and counts them all."""
    rows = [
        ledger_row(
            commit=history.first_commit,
            measured_at=minute_of_january_2027(number=number),
        )
        for number in range(LIST_PAGE_SIZE + 1)
    ]
    write_fixture(path=history.clone / LEDGER_DIRECTORY / 'many.json', text=ledger_text(rows=rows))
    bucket = RowBucketFake()

    report = run_migration(history=history, bucket=bucket, benchmarks_directory=tmp_path / 'none')

    assert report.verified
    machine_prefix_count = report.uploaded['replay-rows/v1/macos-arm64/apple-m4-max/']
    assert machine_prefix_count == LIST_PAGE_SIZE + 1 + 3
    pages = [call for call in bucket.calls if call[0] == 'list_page']
    assert len(pages) >= 2


@pytest.mark.parametrize(
    ('fields', 'verified'),
    [
        ({}, True),
        ({'skipped': ('a row file',)}, False),
        ({'conflicts': ('a key',)}, False),
        ({'problems': ('a mismatch',)}, False),
    ],
)
def test_a_report_is_verified_only_when_nothing_is_skipped_in_conflict_or_wrong(fields, verified):
    """Skipped rows, conflicts and problems each stop a run from being verified."""
    report = MigrationReport(
        uploaded={},
        already_there={},
        skipped=fields.get('skipped', ()),
        conflicts=fields.get('conflicts', ()),
        origin_main='a' * 40,
        origin_gh_pages='b' * 40,
        placed=0,
        problems=fields.get('problems', ()),
    )
    assert report.verified is verified
