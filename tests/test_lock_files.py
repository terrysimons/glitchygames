"""Tests for scripts/lock_files.py: every lock file git tracks is listed for the license check.

The trees are throwaway git repositories made in ``tmp_path`` with real git; what counts as a
lock file is what ``git ls-files`` tracks, never what is merely on disk.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

import pytest
from scripts import lock_files

from tests.ledger_repositories import git


def planted_tree(*, repository: Path, tracked: list[str], untracked: tuple[str, ...] = ()) -> Path:
    """Make a git repository tracking ``tracked`` and holding ``untracked`` on disk only.

    Returns:
        The repository.

    """
    git(repository=repository, arguments=['init', '--quiet'])
    for relative_path in (*tracked, *untracked):
        path = repository / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('', encoding='utf-8')
    if tracked:
        git(repository=repository, arguments=['add', '--', *tracked])
    return repository


def test_every_supported_lock_file_git_tracks_is_listed_sorted(tmp_path: Path):
    """uv.lock and Package.resolved anywhere, tracked: listed; untracked or look-alikes: not."""
    repository = planted_tree(
        repository=tmp_path,
        tracked=[
            'uv.lock',
            'tools/new-project/uv.lock',
            'apple/Package.resolved',
            'src/clockwork/clock.py',
            'docs/uv.lock.example',
        ],
        untracked=('scratch/uv.lock',),
    )

    assert lock_files.tracked_lock_files(project_root=repository) == [
        'apple/Package.resolved',
        'tools/new-project/uv.lock',
        'uv.lock',
    ]


@pytest.mark.parametrize(
    'unsupported',
    ['web/package-lock.json', 'pylock.toml', 'tools/pylock.development.toml', 'rust/Cargo.lock'],
)
def test_a_tracked_lock_file_of_an_unsupported_kind_fails_naming_it(
    tmp_path: Path, unsupported: str
):
    """A lock the check cannot read is never skipped quietly."""
    repository = planted_tree(repository=tmp_path, tracked=['uv.lock', unsupported])

    with pytest.raises(lock_files.UnsupportedLockFileError, match=unsupported):
        lock_files.tracked_lock_files(project_root=repository)


def test_an_untracked_lock_file_of_an_unsupported_kind_is_not_listed(tmp_path: Path):
    """Only what git tracks counts: a stray package-lock.json on disk does not fail."""
    repository = planted_tree(
        repository=tmp_path, tracked=['uv.lock'], untracked=('web/package-lock.json',)
    )

    assert lock_files.tracked_lock_files(project_root=repository) == ['uv.lock']


def test_outside_a_git_checkout_the_listing_fails(tmp_path: Path):
    """A failed git is an error, never an empty listing."""
    with pytest.raises(RuntimeError, match='git ls-files failed'):
        lock_files.tracked_lock_files(project_root=tmp_path)


@pytest.mark.parametrize(
    ('path', 'kind'),
    [
        ('uv.lock', lock_files.LockKind.UV),
        ('infra/uv.lock', lock_files.LockKind.UV),
        ('src/quicklook/Package.resolved', lock_files.LockKind.SWIFT_PACKAGE_MANAGER),
        ('package-lock.json', None),
        ('uv.lock.example', None),
    ],
)
def test_the_kind_is_read_from_the_file_name(path: str, kind: lock_files.LockKind | None):
    """The file name alone names the kind."""
    assert lock_files.lock_kind(PurePosixPath(path)) is kind


def test_every_kind_has_a_syft_cataloger_and_no_kind_is_also_unsupported():
    """Each supported kind is scanned by a cataloger, and no name is both kinds of list."""
    assert set(lock_files.SYFT_CATALOGERS) == set(lock_files.LockKind)
    assert not {kind.value for kind in lock_files.LockKind} & lock_files.UNSUPPORTED_LOCK_FILE_NAMES


def test_a_uv_locks_own_projects_are_its_editable_and_virtual_packages(tmp_path: Path):
    """Editable and virtual sources are the lock's own; registry packages and stray entries not."""
    lock = tmp_path / 'uv.lock'
    lock.write_text(
        'version = 1\npackage = [\n'
        '  { name = "Glitchy_Site", source = { editable = "." } },\n'
        '  { name = "workspace-root", source = { virtual = "." } },\n'
        '  { name = "boto3", source = { registry = "https://pypi.org/simple" } },\n'
        '  { name = "no-source" },\n'
        '  "not a table",\n'
        ']\n',
        encoding='utf-8',
    )

    assert lock_files.own_projects(lock=lock) == frozenset({'glitchy-site', 'workspace-root'})


def test_a_swift_package_resolved_has_no_own_projects(tmp_path: Path):
    """Package.resolved lists only dependencies (and is JSON, never read as TOML)."""
    lock = tmp_path / 'Package.resolved'
    lock.write_text('{"pins": [], "version": 3}\n', encoding='utf-8')

    assert lock_files.own_projects(lock=lock) == frozenset()


def test_main_lists_this_repositorys_lock_files(capsys):
    """One path per line, exit 0: this repository's root lock among them."""
    assert lock_files.main([]) == 0

    listed = capsys.readouterr().out.splitlines()
    assert 'uv.lock' in listed
    assert listed == lock_files.tracked_lock_files(project_root=lock_files.PROJECT_ROOT)


def test_main_fails_on_an_unsupported_lock_file(mocker, tmp_path: Path, capsys):
    """Exit 1, naming the lock, and nothing listed."""
    repository = planted_tree(repository=tmp_path, tracked=['uv.lock', 'web/yarn.lock'])
    mocker.patch.object(lock_files, 'PROJECT_ROOT', repository)

    assert lock_files.main([]) == 1

    captured = capsys.readouterr()
    assert 'web/yarn.lock' in captured.err
    assert not captured.out
