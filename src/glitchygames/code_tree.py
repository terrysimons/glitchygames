"""The code a replay measurement measured: a git tree of only what can change the replays.

A measured row (the project's ledger directory, plans/2026-10-25-measured-rows-in-the-repository.md)
names the code it measured by tree, not by commit: the measuring pre-commit hook runs before its
commit exists, an amend or a squash merge gives the same code another commit, but the tree of
the code stays the same. The tree holds only the project's measured paths (``CodeTreePaths``:
``[tool.glitchygames]`` ``measured-paths``; ours are ``src/``, the engine, games, demos and apps;
the recordings, the locked dependencies and the project configuration), less its unmeasured paths
(``unmeasured-paths``; ours are the workspace members' tests, ``src/<layer>/<member>/tests/``, but
for their recordings, ``tests/fixtures/replays/`` there, as at the root): a later docs, plans or
tests commit leaves it unchanged, so the last measured tree is still the one that lands on main,
and the ledger's own rows never change the tree they name.

Both are git pathspecs, read by git itself (``git ls-files``), so their magic (``:(glob)``,
``:(exclude)``) means what git says it means.

A tree is made from git's own records alone, never the working tree or a file's content
(``_measured_tree``): ``ls-files`` lists the entries to drop, ``update-index --force-remove``
drops them and ``write-tree --missing-ok`` writes the rest. In a blobless clone (CircleCI's
checkout) the old ``git rm --cached`` refreshed the index against the working tree and fetched
each missing file from the remote one at a time: a past commit's tree took over a minute and
timed out (#287's checks-linux, job 5174), once the docs build no longer ran wily first.

The tree functions work on a temporary index (``GIT_INDEX_FILE``), so the real one, and with it
whatever is staged, is never touched. A failing git command raises ``RuntimeError`` naming it.
Which commits count as landed is the project's ``landed-ref`` (ours: ``origin/main``).
"""

from __future__ import annotations

import os
import shutil
import tempfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, cast

from pydantic import BaseModel, ConfigDict

from glitchygames.process import OutputCapture, run_command

if TYPE_CHECKING:
    import subprocess

GIT_TIMEOUT_SECONDS = 60.0


class CodeTreePaths(BaseModel):
    """What a code tree holds: git pathspecs, relative to the repository.

    Attributes:
        measured: The paths a code tree holds (``[tool.glitchygames]`` ``measured-paths``).
        unmeasured: The paths left out of them (``unmeasured-paths``; none by default).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    measured: tuple[str, ...]
    unmeasured: tuple[str, ...] = ()


def _completed_git(
    *,
    repository: Path,
    arguments: list[str],
    index_file: Path | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run git in ``repository``, on ``index_file`` when given, whatever its exit code.

    ``input_text``, when given, is git's standard input (``--stdin``).

    Returns:
        The finished process (stdout and stderr together in ``stdout``).

    """
    environment = dict(os.environ)
    if index_file is not None:
        environment['GIT_INDEX_FILE'] = str(index_file)
    return run_command(
        command=['git', *arguments],
        environment=environment,
        timeout_seconds=GIT_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=repository,
        input_text=input_text,
    )


def run_git(
    *,
    repository: Path,
    arguments: list[str],
    index_file: Path | None = None,
    input_text: str | None = None,
) -> str:
    """Run git in ``repository``, on ``index_file`` when given, and return its output.

    ``input_text``, when given, is git's standard input (``--stdin``).

    Returns:
        Standard output, stripped.

    Raises:
        RuntimeError: If git fails (the command and its output in the message).

    """
    command = ['git', *arguments]
    completed = _completed_git(
        repository=repository, arguments=arguments, index_file=index_file, input_text=input_text
    )
    if completed.returncode != 0:
        message = f'{" ".join(command)} failed in {repository}: {completed.stdout.strip()}'
        raise RuntimeError(message)
    return completed.stdout.strip()


def untracked_measured_files(*, repository: Path, paths: CodeTreePaths) -> list[str]:
    """Return the untracked (not ignored) files a code tree of the working tree would hold.

    git lists the untracked files under the measured paths, and those under the unmeasured ones
    are left out, so the pathspecs mean exactly what they mean to the tree functions.

    Args:
        repository: The repository's working directory.
        paths: What a code tree holds.

    Returns:
        Their repository-relative paths, ``/``-separated, in git's order.

    """
    untracked = ['ls-files', '--others', '--exclude-standard', '--']
    measured = run_git(repository=repository, arguments=[*untracked, *paths.measured])
    unmeasured: set[str] = (
        set(run_git(repository=repository, arguments=[*untracked, *paths.unmeasured]).splitlines())
        if paths.unmeasured
        else set()
    )
    return [line for line in measured.splitlines() if line and line not in unmeasured]


def _drop_from_index(*, repository: Path, index_file: Path, pathspecs: list[str]) -> None:
    """Drop the index's entries that the pathspecs match, reading nothing but the index.

    ``ls-files`` lists them (NUL-separated, so any file name survives) and ``update-index
    --force-remove`` drops them: neither looks at the working tree or a file's content, unlike
    ``git rm --cached``, which refreshes the whole index first (module docstring).

    Args:
        repository: The repository's working directory.
        index_file: The temporary index.
        pathspecs: What to drop (git pathspecs, magic included).

    Raises:
        RuntimeError: If git fails (the command and its output in the message).

    """
    listing = ['ls-files', '-z', '--', *pathspecs]
    # Not run_git: its stripping could cut a file name's trailing space
    listed = _completed_git(repository=repository, arguments=listing, index_file=index_file)
    if listed.returncode != 0:
        message = f'git {" ".join(listing)} failed in {repository}: {listed.stdout.strip()}'
        raise RuntimeError(message)
    if listed.stdout:
        run_git(
            repository=repository,
            arguments=['update-index', '-z', '--force-remove', '--stdin'],
            index_file=index_file,
            input_text=listed.stdout,
        )


def _measured_tree(*, repository: Path, index_file: Path, paths: CodeTreePaths) -> str:
    """Drop all but the measured paths from a temporary index and return the index's tree.

    The measured paths are kept, then the unmeasured ones dropped (ours: the members' tests,
    but for their recordings). ``write-tree --missing-ok`` writes the tree from the entries'
    object names without reading the files, which a blobless clone may not hold.

    Returns:
        The tree hash.

    """
    kept = [f':(exclude){path}' for path in paths.measured]
    _drop_from_index(repository=repository, index_file=index_file, pathspecs=['.', *kept])
    if paths.unmeasured:
        _drop_from_index(
            repository=repository, index_file=index_file, pathspecs=list(paths.unmeasured)
        )
    return run_git(
        repository=repository, arguments=['write-tree', '--missing-ok'], index_file=index_file
    )


def staged_code_tree(*, repository: Path, paths: CodeTreePaths) -> str:
    """Return the code tree of what is staged (the measured paths the next commit will hold).

    Args:
        repository: The repository's working directory.
        paths: What a code tree holds.

    Returns:
        The tree hash.

    """
    real_index = Path(
        run_git(
            repository=repository,
            arguments=['rev-parse', '--path-format=absolute', '--git-path', 'index'],
        )
    )
    with tempfile.TemporaryDirectory(prefix='code-tree-') as directory_name:
        index_file = Path(directory_name) / 'index'
        if real_index.exists():
            shutil.copyfile(real_index, index_file)
        return _measured_tree(repository=repository, index_file=index_file, paths=paths)


def commit_code_tree(*, repository: Path, commit: str, paths: CodeTreePaths) -> str:
    """Return the code tree of a commit (its measured paths).

    Args:
        repository: The repository's working directory.
        commit: Any commit-ish (``HEAD``, a hash, ``origin/main``).
        paths: What a code tree holds.

    Returns:
        The tree hash.

    """
    with tempfile.TemporaryDirectory(prefix='code-tree-') as directory_name:
        index_file = Path(directory_name) / 'index'
        run_git(repository=repository, arguments=['read-tree', commit], index_file=index_file)
        return _measured_tree(repository=repository, index_file=index_file, paths=paths)


# The project's settings file and its keys for a code tree's paths, as
# glitchygames/replay/tools/settings.py reads them (not imported from there: it imports this
# module)
PYPROJECT_FILE_NAME = 'pyproject.toml'
MEASURED_PATHS_KEY = 'measured-paths'
UNMEASURED_PATHS_KEY = 'unmeasured-paths'


def commit_code_tree_paths(
    *, repository: Path, commit: str, fallback: CodeTreePaths
) -> CodeTreePaths:
    """Return what a commit's code tree held: the measured paths its own pyproject.toml names.

    A row's code tree was taken with the paths of its day, so its landing commit's tree is
    taken with that commit's (BUGS.md #220.5): adding a measured path later changes only the
    trees measured after it, and every earlier row still lands.

    Args:
        repository: The repository's working directory (the project root).
        commit: The commit.
        fallback: The paths when the commit's pyproject.toml names none (or is missing or not
            valid TOML): the project's current ones.

    Returns:
        The paths.

    """
    completed = _completed_git(
        repository=repository, arguments=['show', f'{commit}:./{PYPROJECT_FILE_NAME}']
    )
    if completed.returncode != 0:
        return fallback
    try:
        document = tomllib.loads(completed.stdout)
    except tomllib.TOMLDecodeError:
        return fallback
    tool: object = document.get('tool', {})
    if not isinstance(tool, dict):
        return fallback
    settings: object = cast('dict[str, object]', tool).get('glitchygames', {})
    if not isinstance(settings, dict):
        return fallback
    table = cast('dict[str, object]', settings)
    measured = table.get(MEASURED_PATHS_KEY)
    unmeasured = table.get(UNMEASURED_PATHS_KEY, [])
    if not _is_string_list(measured) or not _is_string_list(unmeasured):
        return fallback
    return CodeTreePaths(
        measured=tuple(cast('list[str]', measured)), unmeasured=tuple(cast('list[str]', unmeasured))
    )


def _is_string_list(value: object) -> bool:
    """Return whether a TOML value is a list of strings.

    Returns:
        True for a list whose every item is a string.

    """
    return isinstance(value, list) and all(
        isinstance(item, str) for item in cast('list[object]', value)
    )


class LandedHistoryError(RuntimeError):
    """The landed history cannot be read as it is: a shallow clone, or no landed ref.

    Either would silently drop rows of commits main has, so the tools refuse and name the fix
    (``git fetch --unshallow``, or ``git fetch`` for the ref). A ``RuntimeError``, so a caller
    that catches git failures broadly still catches it; one that wants only these catches this.
    """


def _refuse_shallow_clone(*, repository: Path) -> None:
    """Refuse a shallow clone: its log stops at the clone's depth (BUGS.md #220.8).

    Raises:
        LandedHistoryError: If the repository is a shallow clone (the message names the fix).

    """
    if run_git(repository=repository, arguments=['rev-parse', '--is-shallow-repository']) == 'true':
        message = (
            f'{repository} is a shallow clone: its history stops short, so measured rows of older '
            f'commits would be left out. Fetch the full history first: git fetch --unshallow'
        )
        raise LandedHistoryError(message)


def _git_succeeds(*, repository: Path, arguments: list[str]) -> bool:
    """Return whether a git command exits 0 (any failure, an unknown commit included, is False).

    Returns:
        True when git exited 0.

    """
    return _completed_git(repository=repository, arguments=arguments).returncode == 0


def landed_ref_exists(*, repository: Path, landed_ref: str) -> bool:
    """Return whether the repository has the landed ref (a fresh clone may lack ``origin/main``).

    Args:
        repository: The repository's working directory.
        landed_ref: The ref whose commits count as landed (``[tool.glitchygames]`` ``landed-ref``).

    Returns:
        True when the ref resolves to a commit.

    """
    return _git_succeeds(
        repository=repository,
        arguments=['rev-parse', '--verify', '--quiet', f'{landed_ref}^{{commit}}'],
    )


def commit_has_landed(*, repository: Path, commit: str, landed_ref: str) -> bool:
    """Return whether a commit is the landed ref or one of its ancestors.

    ``git merge-base --is-ancestor`` exits 1 for "not an ancestor" and 128 for a commit or ref
    this repository does not have; neither has landed here, so both answer False.

    Args:
        repository: The repository's working directory.
        commit: The full commit hash.
        landed_ref: The ref whose commits count as landed (``[tool.glitchygames]`` ``landed-ref``).

    Returns:
        True when the commit is on the landed ref.

    """
    return _git_succeeds(
        repository=repository, arguments=['merge-base', '--is-ancestor', commit, landed_ref]
    )


def landed_commits(*, repository: Path, landed_ref: str) -> dict[str, str]:
    """Return every commit reachable from the landed ref, each with its committer date.

    Args:
        repository: The repository's working directory.
        landed_ref: The ref whose commits count as landed (``[tool.glitchygames]`` ``landed-ref``).

    Returns:
        Full commit hash -> committer date (ISO 8601 with offset, ``%cI``).

    Raises:
        LandedHistoryError: If the repository is a shallow clone (``_refuse_shallow_clone``,
            checked before the ref is looked up: its log stops at the clone's depth, so older
            commits would silently be missing; ``git fetch --unshallow`` fixes it), or lacks the
            ref (a fresh clone that never fetched it: with no main to place against every row
            would be dropped without a word, and a stale ref leaves out the latest commits).

    Any other git failure raises ``RuntimeError`` (``run_git``: the command and its output in
    the message).

    """
    _refuse_shallow_clone(repository=repository)
    if not landed_ref_exists(repository=repository, landed_ref=landed_ref):
        message = (
            f'{repository} has no {landed_ref} (the landed-ref setting), so its row files '
            f'cannot be placed on main. Fetch it first: git fetch origin main (a stale '
            f'{landed_ref} leaves out the latest merged commits)'
        )
        raise LandedHistoryError(message)
    # The trailing -- ends the revisions: a working-tree file named like the ref is no ambiguity
    output = run_git(repository=repository, arguments=['log', '--format=%H %cI', landed_ref, '--'])
    commits: dict[str, str] = {}
    for line in output.splitlines():
        commit, committed_at = line.split(' ', maxsplit=1)
        commits[commit] = committed_at
    return commits
