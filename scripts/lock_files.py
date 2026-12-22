"""Find every lock file the repository tracks, so the license check covers each one.

The license check (``nox -s security-scan``: scripts/generate_sbom.py, then
scripts/check_licenses.py) runs once per lock file this module lists, found from ``git ls-files``
rather than from a list kept by hand: a new lock file of a supported kind is checked from the
commit that adds it (the owner, 2026-12-19: "the license check covers infra/uv.lock and every
lock file"; until then only the root uv.lock was checked).

What "a lock file" is, is defined once, here (``LOCK_FILE_NAME``, a pattern over file names: any
``*.lock``, ``*.lockb``, ``*.lockfile``, ``*lock.json``, ``*lock.yaml``, ``*lock.hcl``,
``*.resolved``, ``*shrinkwrap.json``, ``go.sum`` or ``pylock*.toml``), and used by the scan and by
its invariant test alike: a tracked file it matches that is not of a supported kind fails the
listing, naming it, so no lock is skipped quietly.

Each lock's packages are listed from the lock itself (``locked_packages``), so the license check
can hold the SBOM syft wrote to them: a lock syft reads as empty, or partly, fails rather than
passing as "0 libraries" (bugs/2026-12-19-an-unread-lock-passed-the-license-check.md).

Not seen: lock files inside a git submodule (third_party/pygame-ce), which ``git ls-files`` does
not descend into; the submodule is its own project (plans/future-work.md).

Supported kinds (``LockKind``), each with the syft cataloger that reads it:

- ``uv.lock`` (the root workspace, infra/, services/ai-service/): syft's Python catalogers; each
  package's license from scripts/check_licenses.py's overrides or the lock's own installed
  environment.
- ``Package.resolved`` (SwiftPM; src/quicklook/): syft's Swift cataloger; the file records no
  licenses and nothing is installed to read one from, so every package needs an override.

Usage:
    python -m scripts.lock_files    # a JSON array: each tracked lock's path, and the uv project
                                    # to sync for it (null for other kinds); exit 1 on an
                                    # unsupported lock file or when git fails
"""

from __future__ import annotations

import argparse
import enum
import json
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

LOCK_FILE_NAME = re.compile(
    r'(\.lock|\.lockb|\.lockfile|lock\.json|lock\.ya?ml|lock\.hcl|\.resolved|shrinkwrap\.json'
    r'|^go\.sum|^pylock(\.[^.]+)?\.toml)$'
)
"""What names a lock file, of any ecosystem (searched in a file name): the one definition."""


class UnsupportedLockFileError(RuntimeError):
    """The repository tracks a lock file of a kind the license check cannot read."""


class LockFileFormatError(RuntimeError):
    """A lock file is not in the format its kind has, so its packages cannot be listed."""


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


def is_lock_file(path: PurePosixPath | Path) -> bool:
    """Return whether a path names a lock file, of any kind (``LOCK_FILE_NAME``).

    Returns:
        True when its file name is a lock file's.

    """
    return LOCK_FILE_NAME.search(path.name) is not None


def is_unsupported_lock_file(path: PurePosixPath | Path) -> bool:
    """Return whether a path names a lock file of a kind the check cannot read.

    Returns:
        True for a lock file (``is_lock_file``) of no supported ``LockKind``.

    """
    return is_lock_file(path) and lock_kind(path) is None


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


def _uv_lock_packages(*, lock: Path) -> list[dict[str, Any]]:
    """Return a uv lock's ``[[package]]`` tables.

    Returns:
        The tables, in order.

    Raises:
        LockFileFormatError: When it is not TOML, or holds no ``package`` array of tables.

    """
    try:
        document = tomllib.loads(lock.read_text(encoding='utf-8'))
    except tomllib.TOMLDecodeError as error:
        message = f'{lock} is not TOML: {error}'
        raise LockFileFormatError(message) from error
    packages = document.get('package')
    if not isinstance(packages, list) or not all(
        isinstance(package, dict) for package in cast('list[object]', packages)
    ):
        message = f'{lock} holds no [[package]] tables: not a uv lock this can read'
        raise LockFileFormatError(message)
    return cast('list[dict[str, Any]]', packages)


def _is_own_project(package: dict[str, Any]) -> bool:
    """Return whether a uv lock's package is one of the lock's own (editable or virtual source).

    Returns:
        True for the project and its workspace members.

    """
    source = package.get('source')
    return isinstance(source, dict) and bool(
        {'editable', 'virtual'} & set(cast('dict[str, Any]', source))
    )


def own_projects(*, lock: Path) -> frozenset[str]:
    """Return the projects a lock file locks for itself: their own license is the project's.

    For a uv lock, its ``editable`` and ``virtual`` packages (the project and its workspace
    members); a SwiftPM ``Package.resolved`` lists only dependencies.

    Args:
        lock: The lock file.

    Returns:
        The canonical project names (a uv lock that cannot be read raises
        ``LockFileFormatError``).

    """
    if lock_kind(lock) is not LockKind.UV:
        return frozenset()
    return frozenset(
        canonicalize_name(str(package.get('name', '')))
        for package in _uv_lock_packages(lock=lock)
        if _is_own_project(package)
    )


def locked_packages(*, lock: Path) -> frozenset[str]:
    """Return the packages a lock file pins besides its own projects: what must be checked.

    A uv lock: its ``[[package]]`` names, less its own projects. A ``Package.resolved``: its
    ``pins[].identity`` (SwiftPM's name for a package, which syft names it by).

    Args:
        lock: The lock file.

    Returns:
        The canonical package names.

    Raises:
        LockFileFormatError: When the lock is not in its kind's format, or of no supported kind.

    """
    kind = lock_kind(lock)
    if kind is LockKind.UV:
        return frozenset(
            canonicalize_name(str(package.get('name', '')))
            for package in _uv_lock_packages(lock=lock)
            if not _is_own_project(package)
        )
    if kind is LockKind.SWIFT_PACKAGE_MANAGER:
        identities: set[str] = set()
        for pin in _resolved_pins(lock=lock):
            identity = pin.get('identity')
            if not isinstance(identity, str) or not identity:
                message = f'{lock} has a pin without its identity: not readable here'
                raise LockFileFormatError(message)
            identities.add(canonicalize_name(identity))
        return frozenset(identities)
    message = f'{lock} is of no lock kind this can read'
    raise LockFileFormatError(message)


def _resolved_pins(*, lock: Path) -> list[dict[str, Any]]:
    """Return a ``Package.resolved``'s pins.

    Returns:
        The pin objects, in order.

    Raises:
        LockFileFormatError: When it is not JSON, or holds no ``pins`` array of objects.

    """
    try:
        document: object = json.loads(lock.read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        message = f'{lock} is not JSON: {error}'
        raise LockFileFormatError(message) from error
    pins = cast('dict[str, object]', document).get('pins') if isinstance(document, dict) else None
    if not isinstance(pins, list) or not all(
        isinstance(pin, dict) for pin in cast('list[object]', pins)
    ):
        message = f'{lock} holds no pins list: not a Package.resolved this can read'
        raise LockFileFormatError(message)
    return cast('list[dict[str, Any]]', pins)


def swift_package_key(location: str) -> str:
    """Return the key a SwiftPM package goes by: its location without scheme, ``.git`` or case.

    ``https://github.com/dduan/TOMLDecoder`` gives ``github.com/dduan/tomldecoder``, which is
    also the path of the purl syft writes for it (``pkg:swift/github.com/dduan/tomldecoder@...``).

    Returns:
        The key.

    """
    without_scheme = location.partition('://')[2] or location
    return without_scheme.removesuffix('.git').strip('/').lower()


def swift_pins(*, lock: Path) -> dict[str, tuple[str, str]]:
    """Return a ``Package.resolved``'s pins: package key to (version, revision).

    Args:
        lock: The lock file.

    Returns:
        The pins (version empty for a pin on a branch or a revision alone).

    Raises:
        LockFileFormatError: When a pin lacks its location or revision.

    """
    found: dict[str, tuple[str, str]] = {}
    for pin in _resolved_pins(lock=lock):
        raw_state: object = pin.get('state')
        state = cast('dict[str, Any]', raw_state) if isinstance(raw_state, dict) else {}
        location, revision = pin.get('location'), state.get('revision')
        if not isinstance(location, str) or not isinstance(revision, str):
            message = f'{lock} has a pin without its location and revision: not readable here'
            raise LockFileFormatError(message)
        found[swift_package_key(location)] = (str(state.get('version') or ''), revision)
    return found


def uv_project_to_sync(lock_file: str) -> str | None:
    """Return the uv project folder to sync for a listed lock file, or None for another kind.

    Args:
        lock_file: A repository-relative lock file path.

    Returns:
        The lock's folder (``.`` for the root) for a uv lock, else None.

    """
    path = PurePosixPath(lock_file)
    return str(path.parent) if lock_kind(path) is LockKind.UV else None


def main(arguments: Sequence[str] | None = None) -> int:
    """Print every tracked lock file, with the uv project to sync for it, as a JSON array.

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
    listing = [
        {'lock': lock_file, 'uv_project': uv_project_to_sync(lock_file)} for lock_file in lock_files
    ]
    sys.stdout.write(json.dumps(listing) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
