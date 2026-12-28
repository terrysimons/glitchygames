"""The performance-data migration (scripts/migrate_performance_rows.py).

Plan: plans/2026-12-12-performance-data-in-s3-4-migration.md. Nothing here touches AWS: the
bucket is ``tests/s3_bucket_fake.py``'s, and the repositories are throwaway ones on disk (an
origin that publishes a ledger on gh-pages and lands row files on main, and a clone of it).
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from glitchygames.code_tree import commit_code_tree, landed_row_files
from glitchygames.recording_metrics import (
    LedgerRow,
    ledger_text,
    parse_ledger,
    published_ledger_text,
)
from glitchygames.replay.tools.performance_pages import LedgerInputs, merged_ledger
from glitchygames.replay.tools.settings import load_project_settings
from tests.ledger_repositories import OUR_PUBLISHED_LEDGER_PATH, git
from tests.test_recording_metrics import ledger_row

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


def write_text(*, path: Path, text: str) -> None:
    """Write a file (parent directories made), as the tests need them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def make_origin(*, tmp_path: Path) -> Path:
    """Return a repository whose main holds one commit of measured code.

    Returns:
        Its directory.

    """
    origin = tmp_path / 'origin'
    origin.mkdir()
    git(repository=origin, arguments=['init', '--quiet', '--initial-branch', 'main'])
    write_text(path=origin / CODE_FILE, text='speed = 1\n')
    write_text(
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
    write_text(path=origin / LEDGER_DIRECTORY / file_name, text=rows_text)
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
    write_text(path=origin / OUR_PUBLISHED_LEDGER_PATH, text=ledger_text(rows=rows))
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
