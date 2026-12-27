"""Tests for scripts/lock_files.py: every lock file git tracks is listed for the license check.

The trees are throwaway git repositories made in ``tmp_path`` with real git; what counts as a
lock file is what ``git ls-files`` tracks, never what is merely on disk.
"""

from __future__ import annotations

import json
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
    [
        'web/package-lock.json',
        'pylock.toml',
        'tools/pylock.development.toml',
        'rust/Cargo.lock',
        # The reviewer's plant (2026-12-19): a name no closed list held
        'deps/buildscript-gradle.lockfile',
        'web/npm-shrinkwrap.json',
        'apple/Cartfile.resolved',
    ],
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


def test_every_kind_has_a_syft_cataloger_and_is_a_lock_file_by_the_one_definition():
    """Each supported kind is scanned by a cataloger, and its name is a lock file's."""
    assert set(lock_files.SYFT_CATALOGERS) == set(lock_files.LockKind)
    for kind in lock_files.LockKind:
        assert lock_files.is_lock_file(PurePosixPath(kind.value)), kind
        assert not lock_files.is_unsupported_lock_file(PurePosixPath(kind.value)), kind


@pytest.mark.parametrize(
    'name',
    [
        'yarn.lock',
        'settings-gradle.lockfile',
        'pnpm-lock.yaml',
        '.terraform.lock.hcl',
        'go.sum',
        'pylock.toml',
        'bun.lockb',
    ],
)
def test_any_ecosystems_lock_is_a_lock_file(name: str):
    """The one definition names every ecosystem's lock files, not a closed list of them."""
    assert lock_files.is_lock_file(PurePosixPath(name))


@pytest.mark.parametrize('name', ['clock.py', 'uv.lock.example', 'checksum.txt', 'ago.sum'])
def test_a_name_that_merely_holds_lock_is_not_a_lock_file(name: str):
    """Clock, a lock's example copy, a checksum list: not lock files."""
    assert not lock_files.is_lock_file(PurePosixPath(name))


def test_a_uv_locks_own_projects_are_its_editable_and_virtual_packages(tmp_path: Path):
    """Editable and virtual sources are the lock's own; registry packages and stray entries not."""
    lock = tmp_path / 'uv.lock'
    lock.write_text(
        'version = 1\npackage = [\n'
        '  { name = "Glitchy_Site", source = { editable = "." } },\n'
        '  { name = "workspace-root", source = { virtual = "." } },\n'
        '  { name = "boto3", source = { registry = "https://pypi.org/simple" } },\n'
        '  { name = "no-source" },\n'
        ']\n',
        encoding='utf-8',
    )

    assert lock_files.own_projects(lock=lock) == frozenset({'glitchy-site', 'workspace-root'})


def test_a_swift_package_resolved_has_no_own_projects(tmp_path: Path):
    """Package.resolved lists only dependencies (and is JSON, never read as TOML)."""
    lock = tmp_path / 'Package.resolved'
    lock.write_text('{"pins": [], "version": 3}\n', encoding='utf-8')

    assert lock_files.own_projects(lock=lock) == frozenset()


def test_main_lists_this_repositorys_lock_files_with_the_uv_project_to_sync(capsys):
    """A JSON array, exit 0: every tracked lock, and for a uv lock its folder."""
    assert lock_files.main([]) == 0

    listed = json.loads(capsys.readouterr().out)
    assert [entry['lock'] for entry in listed] == lock_files.tracked_lock_files(
        project_root=lock_files.PROJECT_ROOT
    )
    assert {'lock': 'uv.lock', 'uv_project': '.'} in listed
    assert {'lock': 'infra/uv.lock', 'uv_project': 'infra'} in listed
    assert {'lock': 'src/quicklook/Package.resolved', 'uv_project': None} in listed


def test_main_fails_on_an_unsupported_lock_file(mocker, tmp_path: Path, capsys):
    """Exit 1, naming the lock, and nothing listed."""
    repository = planted_tree(repository=tmp_path, tracked=['uv.lock', 'web/yarn.lock'])
    mocker.patch.object(lock_files, 'PROJECT_ROOT', repository)

    assert lock_files.main([]) == 1

    captured = capsys.readouterr()
    assert 'web/yarn.lock' in captured.err
    assert not captured.out


def test_a_uv_locks_packages_are_every_package_but_its_own(tmp_path: Path):
    """What the license check must see: registry packages, canonical; never the lock's own."""
    lock = tmp_path / 'uv.lock'
    lock.write_text(
        'version = 1\n\n[[package]]\nname = "glitchy-site"\nsource = { editable = "." }\n\n'
        '[[package]]\nname = "Typing_Extensions"\nsource = { registry = "https://pypi.org" }\n',
        encoding='utf-8',
    )

    assert lock_files.locked_packages(lock=lock) == frozenset({'typing-extensions'})


def test_a_package_resolveds_packages_are_its_pin_identities(tmp_path: Path):
    """SwiftPM's identities, which syft names its components by."""
    lock = tmp_path / 'Package.resolved'
    lock.write_text(
        json.dumps({
            'pins': [
                {
                    'identity': 'tomldecoder',
                    'location': 'https://github.com/dduan/TOMLDecoder.git',
                    'state': {'revision': 'a' * 40, 'version': '0.4.5'},
                },
                {
                    'identity': 'swift-collections',
                    'location': 'https://github.com/apple/swift-collections',
                    'state': {'revision': 'b' * 40, 'branch': 'main'},
                },
            ],
            'version': 3,
        }),
        encoding='utf-8',
    )

    assert lock_files.locked_packages(lock=lock) == frozenset({'tomldecoder', 'swift-collections'})
    assert lock_files.swift_pins(lock=lock) == {
        'github.com/dduan/tomldecoder': ('0.4.5', 'a' * 40),
        'github.com/apple/swift-collections': ('', 'b' * 40),
    }


@pytest.mark.parametrize(
    ('lock_name', 'text', 'message'),
    [
        ('uv.lock', 'version = [\n', 'is not TOML'),
        ('uv.lock', 'version = 1\n\n[[packages]]\nname = "boto3"\n', r'holds no \[\[package\]\]'),
        ('uv.lock', 'version = 1\npackage = ["not a table"]\n', r'holds no \[\[package\]\]'),
        ('Package.resolved', '{"pins": "broken"', 'is not JSON'),
        ('Package.resolved', '{"pins": "broken", "version": 9}', 'holds no pins list'),
        ('Package.resolved', '{"pins": ["not an object"]}', 'holds no pins list'),
        ('Package.resolved', '{"pins": [{"identity": ""}]}', 'without its identity'),
        ('Package.resolved', '[]', 'holds no pins list'),
        ('package-lock.json', '{}', 'of no lock kind'),
    ],
)
def test_a_lock_not_in_its_kinds_format_cannot_list_its_packages(
    tmp_path: Path, lock_name: str, text: str, message: str
):
    """A lock this cannot read is an error, never an empty list of packages."""
    lock = tmp_path / lock_name
    lock.write_text(text, encoding='utf-8')

    with pytest.raises(lock_files.LockFileFormatError, match=message):
        lock_files.locked_packages(lock=lock)


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('{"pins": "broken"', 'is not JSON'),
        ('{"pins": [{"location": "https://github.com/a/b"}]}', 'without its location'),
        ('{"pins": "broken"}', 'holds no pins list'),
        (
            '{"pins": [{"location": "https://github.com/a/b", "state": "x"}]}',
            'without its location',
        ),
    ],
)
def test_swift_pins_that_cannot_be_read_are_an_error(tmp_path: Path, text: str, message: str):
    """Every pin needs its location and revision, which pinned overrides are held to."""
    lock = tmp_path / 'Package.resolved'
    lock.write_text(text, encoding='utf-8')

    with pytest.raises(lock_files.LockFileFormatError, match=message):
        lock_files.swift_pins(lock=lock)


@pytest.mark.parametrize(
    ('location', 'key'),
    [
        ('https://github.com/dduan/TOMLDecoder', 'github.com/dduan/tomldecoder'),
        ('https://github.com/apple/swift-collections.git', 'github.com/apple/swift-collections'),
        ('github.com/owner/Package/', 'github.com/owner/package'),
    ],
)
def test_a_swift_packages_key_is_its_location_without_scheme_suffix_or_case(
    location: str, key: str
):
    """The key matches the path of the purl syft writes."""
    assert lock_files.swift_package_key(location) == key


@pytest.mark.parametrize(
    ('lock_file', 'project'),
    [('uv.lock', '.'), ('infra/uv.lock', 'infra'), ('src/quicklook/Package.resolved', None)],
)
def test_only_a_uv_lock_has_a_project_to_sync(lock_file: str, project: str | None):
    """The session syncs a uv lock's folder; another kind has nothing to sync."""
    assert lock_files.uv_project_to_sync(lock_file) == project
