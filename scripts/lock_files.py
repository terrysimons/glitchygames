"""Find every lock file the repository tracks, so the license check covers each one.

The license check (``nox -s security-scan``: scripts/generate_sbom.py, then
scripts/check_licenses.py) runs once per lock file this module lists, found from ``git ls-files``
rather than from a list kept by hand: a new lock file of a supported kind is checked from the
commit that adds it (the owner, 2026-12-19: "the license check covers infra/uv.lock and every
lock file"; until then only the root uv.lock was checked). A tracked file named as a lock file
of a kind the check cannot read yet fails the listing, naming it, so no lock is skipped quietly.

Supported kinds (``LockKind``), each with the syft cataloger that reads it:

- ``uv.lock`` (the root workspace, infra/, services/ai-service/): syft's Python catalogers; each
  package's license from scripts/check_licenses.py's overrides or the lock's own installed
  environment.
- ``Package.resolved`` (SwiftPM; src/quicklook/): syft's Swift cataloger; the file records no
  licenses and nothing is installed to read one from, so every package needs an override.

Usage:
    python -m scripts.lock_files    # one repository-relative path per line; exit 1 on an
                                    # unsupported lock file or when git fails
"""

from __future__ import annotations

import argparse
import enum
import re
import sys
import tomllib
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

from packaging.utils import canonicalize_name

from scripts.git_checkout import run_git

if TYPE_CHECKING:
    from collections.abc import Sequence

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class LockKind(enum.StrEnum):
    """A kind of lock file the license check reads, by its file name."""

    UV = 'uv.lock'
    SWIFT_PACKAGE_MANAGER = 'Package.resolved'


SYFT_CATALOGERS: dict[LockKind, str] = {
    LockKind.UV: 'python',
    LockKind.SWIFT_PACKAGE_MANAGER: 'swift',
}
"""The syft cataloger (``--override-default-catalogers``) that reads each kind."""

UNSUPPORTED_LOCK_FILE_NAMES: frozenset[str] = frozenset({
    # JavaScript
    'package-lock.json',
    'npm-shrinkwrap.json',
    'yarn.lock',
    'pnpm-lock.yaml',
    'bun.lock',
    'bun.lockb',
    'deno.lock',
    # Python, other than uv
    'poetry.lock',
    'pdm.lock',
    'Pipfile.lock',
    'pylock.toml',
    # Rust, Go, Ruby, PHP, Elixir, Dart, .NET, Gradle, Terraform, Nix, C++
    'Cargo.lock',
    'go.sum',
    'Gemfile.lock',
    'composer.lock',
    'mix.lock',
    'pubspec.lock',
    'packages.lock.json',
    'gradle.lockfile',
    '.terraform.lock.hcl',
    'flake.lock',
    'conan.lock',
    # Apple, other than SwiftPM
    'Podfile.lock',
    'Cartfile.resolved',
})
"""Lock file names the check cannot read yet: tracking one fails the listing, naming it."""

# PEP 751's named lock files (pylock.<name>.toml), unsupported like pylock.toml
_NAMED_PYLOCK = re.compile(r'^pylock\.[^.]+\.toml$')


class UnsupportedLockFileError(RuntimeError):
    """The repository tracks a lock file of a kind the license check cannot read."""


def lock_kind(path: PurePosixPath | Path) -> LockKind | None:
    """Return the kind of lock file a path names, or None when it names no supported kind.

    Args:
        path: A file path.

    Returns:
        Its kind, by its file name.

    """
    try:
        return LockKind(path.name)
    except ValueError:
        return None


def is_unsupported_lock_file(path: PurePosixPath | Path) -> bool:
    """Return whether a path names a lock file of a kind the check cannot read.

    Returns:
        True for a name in ``UNSUPPORTED_LOCK_FILE_NAMES`` or a named ``pylock.<name>.toml``.

    """
    return path.name in UNSUPPORTED_LOCK_FILE_NAMES or bool(_NAMED_PYLOCK.match(path.name))


def tracked_lock_files(*, project_root: Path) -> list[str]:
    """Return every supported lock file git tracks in the repository, sorted.

    Args:
        project_root: The repository.

    Returns:
        Their repository-relative paths, POSIX style (``infra/uv.lock``).

    Raises:
        UnsupportedLockFileError: Naming every tracked lock file of an unsupported kind.
        RuntimeError: When git fails.

    """
    returncode, output = run_git(arguments=['ls-files', '-z'], directory=project_root)
    if returncode != 0:
        message = f'git ls-files failed ({returncode}): {output.strip()}'
        raise RuntimeError(message)
    tracked = [PurePosixPath(entry) for entry in output.split('\0') if entry]
    unsupported = sorted(str(path) for path in tracked if is_unsupported_lock_file(path))
    if unsupported:
        message = (
            'Lock files of a kind the license check cannot read yet (scripts/lock_files.py): '
            + ', '.join(unsupported)
        )
        raise UnsupportedLockFileError(message)
    return sorted(str(path) for path in tracked if lock_kind(path) is not None)


def own_projects(*, lock: Path) -> frozenset[str]:
    """Return the projects a lock file locks for itself: their own license is the project's.

    For a uv lock, its ``editable`` and ``virtual`` packages (the project and its workspace
    members); a SwiftPM ``Package.resolved`` lists only dependencies.

    Args:
        lock: The lock file.

    Returns:
        The canonical project names.

    """
    if lock_kind(lock) is not LockKind.UV:
        return frozenset()
    document = tomllib.loads(lock.read_text(encoding='utf-8'))
    packages = cast('list[object]', document.get('package', []))
    names: set[str] = set()
    for entry in packages:
        if not isinstance(entry, dict):
            continue
        package = cast('dict[str, Any]', entry)
        source = package.get('source')
        if isinstance(source, dict) and {'editable', 'virtual'} & set(
            cast('dict[str, Any]', source)
        ):
            names.add(canonicalize_name(str(package.get('name', ''))))
    return frozenset(names)


def main(arguments: Sequence[str] | None = None) -> int:
    """Print every tracked lock file, one per line.

    Args:
        arguments: The command line (None: ``sys.argv[1:]``); it takes no options.

    Returns:
        The exit status: 0 listed, 1 on an unsupported lock file or a git failure.

    """
    argparse.ArgumentParser(
        description='List every lock file git tracks, for the license check.'
    ).parse_args(arguments)
    try:
        lock_files = tracked_lock_files(project_root=PROJECT_ROOT)
    except RuntimeError as error:
        sys.stderr.write(f'{error}\n')
        return 1
    sys.stdout.write(''.join(f'{lock_file}\n' for lock_file in lock_files))
    return 0


if __name__ == '__main__':
    sys.exit(main())
