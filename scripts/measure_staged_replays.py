#!/usr/bin/env python3
"""Measure the golden replays on the staged code and upload the rows to the performance store.

Run by hand (``nox -s measure-staged``): no hook runs it, and nothing is staged any more (the
owner stopped committing replay-ledger rows on 2026-11-22; they live in S3,
plans/2026-12-12-performance-data-in-s3-3-store.md). When this machine has no rows yet for the
staged code tree (glitchygames/code_tree.py: only the paths that can change how the replays
run), it measures every golden replay and bundled demo on that code (``glitchygames measure``,
named by its code tree). What is unmeasured and the measuring itself are the engine's
(``glitchygames unmeasured`` and ``glitchygames measure``, glitchygames/replay/tools/measure.py),
run in this process through the command's ``main``.

The flow:

1. The known directory is this machine's prefix for the staged code tree inside the mirror
   (``.cache/performance-rows/<this_machine_prefix>``). It is created if missing: the engine
   refuses a missing one, so "nothing synced" is an empty directory. Only that directory is read,
   so an unreadable file of another tree or machine in the mirror cannot fail this run.
2. That prefix is synced from the bucket into the mirror (``performance_store.sync_down``). Not
   logged in, or offline: the sync is skipped with a notice, and only what the outbox and the
   directory already hold counts as measured. A bucket key that cannot be mirrored (it would
   leave the mirror) refuses the run, naming it, before anything is measured.
3. ``glitchygames measure`` writes the rows the known directory and the outbox lack into the
   outbox (``.cache/performance-outbox``), which is never inside the known directory.
4. The outbox is uploaded (``performance_store.upload_rows``). A failed upload (offline, logged
   out) leaves every row in the outbox, says so, names ``nox -s performance-upload`` (which
   uploads it later) and exits non-zero. ``--no-upload`` stops after step 3 (the Raspberry Pi
   clones, whose rows scripts/measure_on_raspberry_pi.py copies back).

Refused when measuring is needed and the result could not be told from the checkout: untracked
files under the measured paths (they would be measured though not committed). A missing
store target setting (``performance_store.target``) with an upload wanted fails before
measuring, naming the variable.

The repository's settings (``[tool.glitchygames]``: what a code tree holds) are read from the
repository given, never from a module-level read of this one's (the controller's note to Task D6).

Usage:
    nox -s measure-staged                # measure, then upload
    uv run python -m scripts.measure_staged_replays --no-upload
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from glitchygames.code_tree import staged_code_tree, untracked_measured_files
from glitchygames.exit_codes import ExitCode
from glitchygames.replay.tools import command
from glitchygames.replay.tools.settings import load_project_settings
from scripts import performance_store
from scripts.performance_store import (
    DEFAULT_MIRROR,
    DEFAULT_OUTBOX,
    ConflictingRowError,
    CredentialSource,
    CredentialsUnavailableError,
    MissingTargetSettingError,
    StoreRequestError,
    UnkeyableRowError,
    WrongAccountError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from scripts.performance_store import RowBucket, StoreTarget

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UPLOAD_SESSION_COMMAND: Final = 'nox -s performance-upload'
# What stops a sync or an upload without being a bug: the rows stay where they are
STORE_FAILURES: Final = (
    ConflictingRowError,
    CredentialsUnavailableError,
    StoreRequestError,
    WrongAccountError,
)


def glitchygames(*, arguments: list[str]) -> int:
    """Run a ``glitchygames`` subcommand in this process (glitchygames/replay/tools/command.py).

    Args:
        arguments: The command line after ``glitchygames``.

    Returns:
        Its exit status.

    """
    return command.main(arguments)


def unmeasured_arguments(
    *, repository: Path, outbox: Path, known_rows_directory: Path, code_tree: str
) -> list[str]:
    """Return the ``glitchygames unmeasured`` command line (after ``glitchygames``).

    Args:
        repository: The repository (the project).
        outbox: Where this machine's new row files are.
        known_rows_directory: The rows already held elsewhere (the synced mirror).
        code_tree: The staged code tree.

    Returns:
        The arguments.

    """
    return [
        'unmeasured',
        '--code-tree',
        code_tree,
        '--rows-directory',
        str(outbox),
        '--known-rows-directory',
        str(known_rows_directory),
        '--project-root',
        str(repository),
    ]


def measure_arguments(
    *, repository: Path, outbox: Path, known_rows_directory: Path, code_tree: str
) -> list[str]:
    """Return the ``glitchygames measure`` command line (after ``glitchygames``).

    ``--allow-dirty``: the staged code is measured before it is committed.

    Args:
        repository: The repository (the project).
        outbox: Where the row files go.
        known_rows_directory: The rows already held elsewhere (never written).
        code_tree: The staged code tree the rows name.

    Returns:
        The arguments.

    """
    return [
        'measure',
        '--allow-dirty',
        '--code-tree',
        code_tree,
        '--rows-directory',
        str(outbox),
        '--known-rows-directory',
        str(known_rows_directory),
        '--project-root',
        str(repository),
    ]


def _unmeasured(
    *, repository: Path, outbox: Path, known_rows_directory: Path, code_tree: str
) -> list[str] | None:
    """Return the recordings with no row for the code tree on this machine.

    ``glitchygames unmeasured``, its standard output (one ledger name per line) read here.

    Returns:
        The recordings (none when every one is measured), or None when the command failed (a
        game that isn't installed, settings that can't be read): measuring then says why.

    """
    listing = io.StringIO()
    with contextlib.redirect_stdout(listing):
        exit_code = glitchygames(
            arguments=unmeasured_arguments(
                repository=repository,
                outbox=outbox,
                known_rows_directory=known_rows_directory,
                code_tree=code_tree,
            )
        )
    if exit_code != ExitCode.SUCCESS:
        return None
    return [line for line in listing.getvalue().splitlines() if line]


def _open_store(
    *, bucket_opener: Callable[[], RowBucket] | None, store_target: StoreTarget
) -> RowBucket:
    """Open the bucket through the opener given, else the store's PROFILE credentials.

    Returns:
        The bucket.

    """
    if bucket_opener is not None:
        return bucket_opener()
    return performance_store.open_bucket(
        store_target=store_target, credentials=CredentialSource.PROFILE
    )


def _sync_known_rows(
    *,
    bucket_opener: Callable[[], RowBucket] | None,
    store_target: StoreTarget,
    mirror: Path,
    prefix: str,
) -> int:
    """Mirror this machine's rows for the code tree into the mirror, if the store answers.

    Not logged in or offline: a notice, and measuring goes on without them.

    Returns:
        ``SUCCESS``, or ``UNUSABLE_INPUT`` when a bucket key would leave the mirror (named).

    """
    try:
        bucket = _open_store(bucket_opener=bucket_opener, store_target=store_target)
        performance_store.sync_down(bucket=bucket, destination=mirror, prefix=prefix)
    except (CredentialsUnavailableError, StoreRequestError) as error:
        sys.stderr.write(
            f'measure-staged: the store was not synced ({error}); measuring what the outbox '
            'and the mirror lack\n'
        )
    except UnkeyableRowError as error:
        sys.stderr.write(
            f'measure-staged: the store holds a key that cannot be mirrored ({error})\n'
        )
        return ExitCode.UNUSABLE_INPUT
    return ExitCode.SUCCESS


def _upload(
    *,
    bucket_opener: Callable[[], RowBucket] | None,
    store_target: StoreTarget,
    outbox: Path,
) -> int:
    """Upload the outbox; on any failure the rows stay and the message names the session.

    Returns:
        ``SUCCESS``, or a failure code (the rows are still in the outbox).

    """
    try:
        bucket = _open_store(bucket_opener=bucket_opener, store_target=store_target)
        result = performance_store.upload_rows(
            outbox=outbox,
            bucket=bucket,
            store_target=store_target,
            credentials=CredentialSource.PROFILE,
        )
    except STORE_FAILURES as error:
        sys.stderr.write(
            f'measure-staged: the rows could not be uploaded ({error}); they stay in '
            f'{outbox}; upload them later with {UPLOAD_SESSION_COMMAND}\n'
        )
        return ExitCode.SERVICE_UNAVAILABLE
    sys.stdout.write(
        f'measure-staged: uploaded {len(result.uploaded)}, already there '
        f'{len(result.already_there)}, refused {len(result.refused)}\n'
    )
    if result.refused:
        for refusal in result.refused:
            sys.stderr.write(f'measure-staged: refused {refusal}\n')
        sys.stderr.write(
            f'measure-staged: refused rows stay in {outbox}; after fixing them, run '
            f'{UPLOAD_SESSION_COMMAND}\n'
        )
        return ExitCode.UNUSABLE_INPUT
    return ExitCode.SUCCESS


def measure_staged(
    *,
    repository: Path,
    outbox: Path,
    known_rows_directory: Path,
    upload: bool,
    bucket_opener: Callable[[], RowBucket] | None = None,
) -> int:
    """Measure the staged code tree unless measured on this machine, and upload the rows.

    This machine is the one the engine names (``measure.this_machine``), as ``glitchygames
    unmeasured`` and ``measure`` judge by it.

    Args:
        repository: The repository (its ``[tool.glitchygames]`` says what a code tree holds).
        outbox: Where the new row files go (never inside the known directory).
        known_rows_directory: The mirror's root. This machine's prefix for the staged code tree
            inside it is what ``measure`` reads as known (created when missing, as the engine
            refuses a missing one); the sync writes the bucket's keys under the root.
        upload: Sync before and upload after (False: measure into the outbox only, no bucket).
        bucket_opener: Opens the bucket; None opens the store's with PROFILE credentials.

    Returns:
        ``SUCCESS``; ``OPTIONS_REFUSED`` for untracked measured files or a missing store
        setting; the measurement's failure code; or the upload's failure code (the rows stay in
        the outbox).

    """
    store_target: StoreTarget | None = None
    if upload:
        try:
            store_target = performance_store.target()
        except MissingTargetSettingError as error:
            sys.stderr.write(f'measure-staged: {error}\n')
            return ExitCode.OPTIONS_REFUSED
    paths = load_project_settings(project_root=repository).code_tree_paths
    code_tree = staged_code_tree(repository=repository, paths=paths)
    try:
        prefix = performance_store.this_machine_prefix(code_tree=code_tree)
    except UnkeyableRowError as error:
        sys.stderr.write(f'measure-staged: this machine has no store prefix ({error})\n')
        return ExitCode.UNUSABLE_INPUT
    known = known_rows_directory / prefix.rstrip('/')
    known.mkdir(parents=True, exist_ok=True)
    if store_target is not None:
        sync_code = _sync_known_rows(
            bucket_opener=bucket_opener,
            store_target=store_target,
            mirror=known_rows_directory,
            prefix=prefix,
        )
        if sync_code != ExitCode.SUCCESS:
            return sync_code
    exit_code, refused_for_untracked_files = _measure_if_needed(
        repository=repository, outbox=outbox, known_rows_directory=known, code_tree=code_tree
    )
    if refused_for_untracked_files or store_target is None:
        return exit_code
    # Rows written before a failed measurement are valid ones, and so are an earlier run's: all
    # are uploaded
    upload_code = _upload(bucket_opener=bucket_opener, store_target=store_target, outbox=outbox)
    return exit_code if exit_code != ExitCode.SUCCESS else upload_code


def _measure_if_needed(
    *, repository: Path, outbox: Path, known_rows_directory: Path, code_tree: str
) -> tuple[int, bool]:
    """Measure the recordings that lack a row for the code tree, unless none do.

    Returns:
        The exit status (``SUCCESS`` also when nothing needed measuring, or the measurement's
        failure code), and whether the run was refused for untracked measured files (nothing
        was measured, and nothing is uploaded either).

    """
    unmeasured = _unmeasured(
        repository=repository,
        outbox=outbox,
        known_rows_directory=known_rows_directory,
        code_tree=code_tree,
    )
    if unmeasured == []:
        sys.stdout.write(f'measure-staged: code tree {code_tree[:12]} already measured here\n')
        return ExitCode.SUCCESS, False
    paths = load_project_settings(project_root=repository).code_tree_paths
    # Untracked files under the measured paths, less the unmeasured ones (a member's tests)
    untracked = untracked_measured_files(repository=repository, paths=paths)
    if untracked:
        sys.stderr.write(
            'measure-staged: untracked files would be measured though not committed; add them '
            'or move them away: ' + ', '.join(untracked) + '\n'
        )
        return ExitCode.OPTIONS_REFUSED, True
    outbox.mkdir(parents=True, exist_ok=True)
    exit_code = glitchygames(
        arguments=measure_arguments(
            repository=repository,
            outbox=outbox,
            known_rows_directory=known_rows_directory,
            code_tree=code_tree,
        )
    )
    if exit_code != ExitCode.SUCCESS:
        sys.stderr.write(
            'measure-staged: measuring the staged code failed (above); the rows measured so '
            'far are kept (uploaded next when an upload is wanted), and a retry measures the '
            'rest\n'
        )
    return exit_code, False


def main(arguments: list[str] | None = None) -> int:
    """Run the measuring step on this repository, its rows in the outbox and the mirror.

    Args:
        arguments: The command line (default ``sys.argv``): ``--no-upload`` measures into the
            outbox only.

    Returns:
        ``measure_staged``'s exit code.

    """
    parser = argparse.ArgumentParser(prog='python -m scripts.measure_staged_replays')
    parser.add_argument(
        '--no-upload',
        action='store_true',
        help='measure into the outbox only: no sync, no upload, no bucket',
    )
    parsed = parser.parse_args(arguments)
    return measure_staged(
        repository=PROJECT_ROOT,
        outbox=PROJECT_ROOT / DEFAULT_OUTBOX,
        known_rows_directory=PROJECT_ROOT / DEFAULT_MIRROR,
        upload=not parsed.no_upload,
    )


if __name__ == '__main__':
    sys.exit(main())
