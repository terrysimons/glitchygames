#!/usr/bin/env python3
"""Measure the replays on the Raspberry Pis and upload their rows from here (by hand only).

Until 2026-11-22 the pre-push hook ``raspberry-pi-replay-metrics``; the owner then stopped
committing replay-ledger rows (too many files in git; they live in S3,
plans/2026-12-12-performance-data-in-s3-3-store.md), so no hook runs it and "the hook" below means
this script run by hand (``nox -s measure-on-raspberry-pi``). It works in addition to what this
machine measures (``scripts/measure_staged_replays.py``, which each Pi's clone runs too, so the
rules are the same: once per code tree per machine). It sends the commit being pushed to a clone
on each Pi that only this uses (``ansible/raspberry_pi_runner.yml`` makes it), measures there with
``--no-upload`` (``MEASURE_COMMAND``: a Pi never holds a credential and never uploads), copies the
row files of the pushed commit's code tree from the Pi's outbox into this machine's outbox, and
uploads that outbox once, after every Pi (``performance_store.upload_rows``). The store target
must be set (``performance_store.target``): without it nothing is sent to any Pi.

The Pis (``RASPBERRY_PIS``, the hosts of ``ansible/inventory.yml``'s ``raspberry_pis``) work at
the same time, each in its own thread: the push to its clone, the measurement and fetching its
rows. Their row files never collide (each row file is named for its machine), so fetching needs no
lock here. The upload runs once, after every Pi is done, for every Pi's rows (the owner,
2026-11-08: the row copying runs in parallel). Each line a Pi prints is prefixed with its name.
Any Pi that cannot be reached stops the push before anything is measured.

One push at a time on each Pi (BUGS.md #273). Each Pi has one clone, and two pushes made at once
(two sessions, two branches) used to check their commits out into it in the middle of each
other's measurement: rows labelled with one push's code tree measured the other's code, replays
missed their recordings, and each push copied back the other's rows. Now one script, run in one
ssh session (``measure_script``), does a Pi's whole part under an exclusive ``flock`` on
``RASPBERRY_PI_LOCK``, beside the clone: the checkout, the measurement, a check that the clone's
HEAD is still the pushed commit, and the archive of its rows, sent back on standard output
(everything else the Pi prints goes to standard error, which the hook shows). Nothing can change
the clone between measuring and archiving, because they are the same locked run; the lock is the
kernel's, released when the script (and anything it started that still holds the descriptor)
exits, so a run killed part way leaves no stale lock. A run that finds the lock taken says once
that it is waiting, and gives up after ``LOCK_TIMEOUT_SECONDS``, failing the push (it never
measures without the lock). A clone per push would also keep pushes apart, but each would need
its own ``uv`` environment and checkout on the Pi's SD card, and two pushes would then measure at
once on the same small machine, skewing both measurements; one clone, taken in turn, measures
each push alone. ``flock`` is util-linux's, part of every Debian and Ubuntu install (the playbook
names it). The ``git push`` to the clone happens before the lock: it only moves the
``MEASURED_BRANCH`` ref, and the script checks the commit out by its hash, whose objects stay
(the ref's reflog holds them) whatever a later push does to the ref.

Only the pushed tree's rows come back. The archive holds only the outbox's row files whose names
lead with the pushed commit's code tree (``recording_metrics.row_file_name``), plus the history
rows the measurement wrote (``history-...``: a recording's earlier runs that landed, which name no
code tree). Here every fetched row is checked again, by its name and by the ``code_tree`` inside
it (the code tree this repository computes for the commit, as ``measure`` does:
``code_tree.commit_code_tree`` with the commit's own measured paths), and a Pi that sends any
other row has none of its rows copied (and so none uploaded): the hook fails naming them. A row
file that is not JSON (a write stopped part way, before rows were written whole) is skipped and
named instead, so it costs only itself; it stays in the Pi's clone until someone deletes it there
(bugs/2026-11-20-ledger-row-writes-are-not-atomic.md).

A failed upload (logged out, offline) leaves every row in this machine's outbox, names ``nox -s
performance-upload`` (which uploads it later) and fails the run. Rows a Pi measured stay in its
outbox too, untracked and ignored (``.cache``): the next measurement of the same tree counts them
as measured rather than measuring twice, and sends them again, which the store answers with
"already there".

Measuring on the Pis is optional and by hand: a push never runs it.

Usage (the framework runs it through nox):
    nox -s measure-on-raspberry-pi
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shlex
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs ssh with fixed arguments
import sys
import tarfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from pathlib import Path, PurePosixPath
from typing import IO, cast

from pydantic import BaseModel, ConfigDict

from glitchygames.code_tree import (
    CodeTreePaths,
    commit_code_tree,
    commit_code_tree_paths,
    run_git,
)
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import (
    ROW_FILE_HISTORY_PREFIX,
    ROW_FILE_SUFFIX,
    ROW_FILE_TREE_CHARACTERS,
)
from glitchygames.replay.tools.settings import load_project_settings
from scripts import performance_store
from scripts.measure_staged_replays import STORE_FAILURES, UPLOAD_SESSION_COMMAND
from scripts.performance_store import (
    DEFAULT_OUTBOX,
    CredentialSource,
    MissingTargetSettingError,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The login each Pi is reached with (ansible/inventory.yml's raspberry_pis ansible_user)
RASPBERRY_PI_USER = 'terry'
# The clone ansible/raspberry_pi_runner.yml makes in each Pi's home
RASPBERRY_PI_CLONE = 'glitchygames-measure'
# The file each run locks, beside the clone (BUGS.md #273: one push at a time per Pi)
RASPBERRY_PI_LOCK = f'{RASPBERRY_PI_CLONE}.lock'
# How long a run waits for another push's run to let go of the lock before failing the push: a
# whole measurement on the Pi 4 (the slower) with room to spare
LOCK_TIMEOUT_SECONDS = 30 * 60
# The local AI service's control script (ansible/roles/ai_package): the measurement stops the
# models first, as models running beside it give wrong timings (plans/lucid-circuit-linux.md 8.4)
AI_SERVICE_CONTROL_SCRIPT = '/opt/glitchygames/ai/bin/ai-service.sh'
# The branch in that clone that holds what is measured; its checkout is detached from it, as git
# refuses a push to a checked out branch
MEASURED_BRANCH = 'refs/heads/to-measure'
# How each Pi measures the checked out code: into its own outbox, never to the store (a Pi holds
# no credential)
MEASURE_COMMAND = 'uv run --locked --extra dev nox -s measure-staged -- --no-upload'
# The measuring script's exit status when another push held the lock for the whole wait
LOCK_TIMED_OUT_STATUS = ExitCode.SERVICE_UNAVAILABLE
# Its exit status when the clone's HEAD was no longer the pushed commit after measuring
CHECKOUT_MOVED_STATUS = ExitCode.INTERNAL_ERROR
# Leads the script's standard output once it has measured: the line ``measured <status>``, then
# the archive of the rows
MEASURED_HEADER = b'measured '
# How much of a stray first line of the script's standard output the hook's message shows
SHOWN_STRAY_OUTPUT_BYTES = 200
# One writer at a time, so two Pis' lines never interleave mid-line
_OUTPUT_LOCK = threading.Lock()


@dataclass(frozen=True)
class RaspberryPi:
    """How to reach a Pi and what to run there.

    Attributes:
        name: Its host in ansible/inventory.yml (``raspberry-pi-4-4gb-ubuntu``), which prefixes
            its output.
        script_runner: The command that runs a script given on standard input on the Pi.
        clone_url: Where git pushes the commit to measure.
        clone_directory: The same clone, as the script runner sees it.
        measure_command: Measures the checked out code into the Pi's outbox, never uploading.
        lock_file: The file a run locks for its whole part, as the script runner sees it.
        lock_timeout_seconds: How long a run waits for that lock before failing.

    """

    name: str
    script_runner: tuple[str, ...]
    clone_url: str
    clone_directory: str
    measure_command: str
    lock_file: str
    lock_timeout_seconds: int


def raspberry_pi(*, name: str, address: str) -> RaspberryPi:
    """Return the Pi at an address, reached over ssh as RASPBERRY_PI_USER.

    Args:
        name: Its host in ansible/inventory.yml.
        address: Its ansible_host there.

    Returns:
        The Pi.

    """
    login = f'{RASPBERRY_PI_USER}@{address}'
    return RaspberryPi(
        name=name,
        # BatchMode: an unreachable or unknown Pi fails the hook, never waiting at a password
        # prompt. ServerAlive: a Pi that drops off mid-run (waiting for the lock, measuring)
        # fails the hook after two minutes rather than hanging it
        script_runner=(
            'ssh',
            '-o',
            'BatchMode=yes',
            '-o',
            'ConnectTimeout=10',
            '-o',
            'ServerAliveInterval=30',
            '-o',
            'ServerAliveCountMax=4',
            login,
            'bash -s',
        ),
        clone_url=f'{login}:{RASPBERRY_PI_CLONE}',
        clone_directory=RASPBERRY_PI_CLONE,
        measure_command=MEASURE_COMMAND,
        lock_file=RASPBERRY_PI_LOCK,
        lock_timeout_seconds=LOCK_TIMEOUT_SECONDS,
    )


# ansible/inventory.yml's raspberry_pis, host by host and in its order: group by group, each
# group's Pis in natural order (4gb, 8gb, 16gb; tests/test_measure_on_raspberry_pi.py)
RASPBERRY_PIS = (
    raspberry_pi(name='raspberry-pi-4-4gb-ubuntu', address='172.23.23.155'),
    raspberry_pi(name='raspberry-pi-5-8gb-ubuntu', address='172.23.23.140'),
    # Reached by its mDNS name: its address is a DHCP lease (the inventory's ansible_host)
    raspberry_pi(name='raspberry-pi-5-16gb-ubuntu', address='rpi5-ubuntu-2604.local'),
    # Reached by its mDNS name: its address is a DHCP lease (the inventory's ansible_host)
    raspberry_pi(
        name='raspberry-pi-5-8gb-raspberry-pi-os',
        address='glitchygames-pi5-8gb-raspberry-pi-os.local',
    ),
    # Reached by its mDNS name: its address is a DHCP lease (the inventory's ansible_host)
    raspberry_pi(
        name='raspberry-pi-5-16gb-raspberry-pi-os',
        address='glitchygames-pi5-16gb-raspberrypios.local',
    ),
)


class PiOutcome(BaseModel):
    """How one Pi's measurement went, before its rows are uploaded.

    Attributes:
        raspberry_pi: The Pi.
        measure_status: The measurement's exit status (0: measured), or the script's own when it
            stopped before measuring or before sending rows.
        fetched: The row files fetched from it, relative to the repository (in the outbox).
        fetch_error: Why its rows could not be fetched, or None.
        refusal: Why the Pi measured nothing or sent no rows, for the hook's message (the lock
            not taken in time, the checkout moved), or None.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    raspberry_pi: RaspberryPi
    measure_status: int
    fetched: tuple[str, ...] = ()
    fetch_error: RuntimeError | None = None
    refusal: str | None = None


def _row_file_names(*, code_tree: str) -> tuple[str, str]:
    """Return the ``find -name`` patterns of a code tree's row files and of history rows.

    Returns:
        The two patterns.

    """
    tree_prefix = code_tree[:ROW_FILE_TREE_CHARACTERS]
    return (
        f'{tree_prefix}-*{ROW_FILE_SUFFIX}',
        f'{ROW_FILE_HISTORY_PREFIX}-*{ROW_FILE_SUFFIX}',
    )


def measure_script(
    *, raspberry_pi: RaspberryPi, commit: str, outbox_directory: str, code_tree: str
) -> str:
    """Return the script that does a Pi's whole part, under its lock (the module docstring).

    Everything it prints goes to standard error; standard output (descriptor 3 once redirected)
    carries only ``measured <status>`` and then the tar of the outbox's row files of ``code_tree``
    and history rows, written only when the measurement ran and the clone's HEAD is still
    ``commit``. Once the lock is held, the local AI models are stopped when the Pi has them (a
    failing stop never blocks the measurement). Rows an earlier run left in the outbox stay there
    (untracked and ignored, which a forced checkout leaves alone). Fetching
    ``origin/main`` keeps the history rows (``measure.rows_to_write``) those of what really
    landed. The measurement runs in a subshell, so a failure (or an ``exit`` in the command)
    still sends the rows it wrote: they are valid measurements.

    Args:
        raspberry_pi: The Pi.
        commit: The commit, already pushed to the clone (its full hash).
        outbox_directory: The outbox, relative to the repository (the clone has the same).
        code_tree: The commit's code tree, whose rows are sent.

    Returns:
        The script.

    """
    lock = shlex.quote(raspberry_pi.lock_file)
    quoted_commit = shlex.quote(commit)
    timeout = raspberry_pi.lock_timeout_seconds
    tree_name, history_name = (shlex.quote(name) for name in _row_file_names(code_tree=code_tree))
    outbox = shlex.quote(outbox_directory)
    return f"""set -euo pipefail
exec 3>&1 1>&2
export PATH="$HOME/.local/bin:$PATH"
if ! command -v flock >/dev/null; then
  echo "flock (util-linux) is not installed here, so nothing was measured"
  exit 127
fi
exec 9>>{lock}
if ! flock --nonblock 9; then
  echo "waiting for the lock {raspberry_pi.lock_file}: another push is measuring here"
  if ! flock --wait {timeout} 9; then
    echo "gave up waiting for the lock {raspberry_pi.lock_file} after {timeout} seconds: \\
another push is still measuring here; nothing was measured"
    exit {int(LOCK_TIMED_OUT_STATUS)}
  fi
fi
if [ -x {AI_SERVICE_CONTROL_SCRIPT} ]; then
  echo "stopping the local AI models before measuring"
  {AI_SERVICE_CONTROL_SCRIPT} stop || true
fi
cd {shlex.quote(raspberry_pi.clone_directory)}
git fetch --quiet origin main
git checkout --quiet --detach --force {quoted_commit}
set +e
# 3>&- 9>&-: only this shell holds the rows channel and the lock; a measurement child that
# outlived it would otherwise keep the hook reading, and the lock held, until that child ended
(
  set -e
  {raspberry_pi.measure_command}
) 3>&- 9>&-
measure_status=$?
set -e
measured_head=$(git rev-parse HEAD)
if [ "$measured_head" != {quoted_commit} ]; then
  echo "the clone's HEAD is $measured_head after measuring, not the pushed {commit}: \\
something moved the checkout during the measurement, so no rows are sent"
  exit {int(CHECKOUT_MOVED_STATUS)}
fi
printf '{MEASURED_HEADER.decode('ascii')}%d\\n' "$measure_status" >&3
if [ -d {outbox} ]; then
  find {outbox} -maxdepth 1 -type f \\( -name {tree_name} -o -name {history_name} \\) -print0 \\
    | tar -cf - --null -T - >&3
fi
"""


def _write_prefixed(*, raspberry_pi: RaspberryPi, line: bytes) -> None:
    """Write one line the Pi printed, prefixed with its name, whole."""
    text = line.decode('utf-8', errors='replace').rstrip('\n')
    with _OUTPUT_LOCK:
        sys.stdout.write(f'{raspberry_pi.name}: {text}\n')
        sys.stdout.flush()


def _write_each_line_prefixed(*, raspberry_pi: RaspberryPi, stream: IO[bytes]) -> None:
    """Write every line of a stream as the Pi prints it, prefixed with its name."""
    for line in stream:
        _write_prefixed(raspberry_pi=raspberry_pi, line=line)


def _run_on_raspberry_pi(
    *, raspberry_pi: RaspberryPi, script: str
) -> subprocess.CompletedProcess[bytes]:
    """Run a script on the Pi: its standard output returned, its standard error shown.

    Each line of standard error shows in the hook as the Pi prints it, prefixed with the Pi's
    name (read on a thread of its own, so neither pipe can fill while the other is read).

    Returns:
        The finished process, with its standard output.

    Raises:
        RuntimeError: If the script runner gave no pipes (never, for a Popen given PIPE).

    """
    with subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true] - see the import
        raspberry_pi.script_runner,
        # Unbuffered, so closing standard input has nothing left to flush into a closed pipe
        bufsize=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        # Popen given PIPE always has all three: the check is for the type checkers
        if process.stdin is None or process.stdout is None or process.stderr is None:
            message = f'no pipes to {raspberry_pi.name}'
            raise RuntimeError(message)
        printer = threading.Thread(
            target=_write_each_line_prefixed,
            kwargs={'raspberry_pi': raspberry_pi, 'stream': process.stderr},
        )
        printer.start()
        # A runner that exits without reading the script (ssh that could not connect) closes
        # the pipe: its exit status then reports the failure, as subprocess.run(input=...) does
        with contextlib.suppress(BrokenPipeError):
            process.stdin.write(script.encode('utf-8'))
        with contextlib.suppress(BrokenPipeError):
            process.stdin.close()
        output = process.stdout.read()
        returncode = process.wait()
        printer.join()
    return subprocess.CompletedProcess(
        args=raspberry_pi.script_runner, returncode=returncode, stdout=output
    )


class _RowFileStatus(StrEnum):
    """What the hook does with a file a Pi sent."""

    # A row of the pushed code tree, or a history row: copied
    ROW = 'row'
    # A row file by its place and name that is not JSON, as a stopped write leaves it: skipped
    # and named, so it costs only itself (bugs/2026-11-20-ledger-row-writes-are-not-atomic.md)
    CUT_SHORT = 'cut short'
    # Anything else (outside the outbox, named or holding another tree): none of the Pi's rows
    # are copied
    REFUSED = 'refused'


def _row_file_status(
    *, archive: tarfile.TarFile, member: tarfile.TarInfo, outbox_directory: str, code_tree: str
) -> _RowFileStatus:
    """Return what an archived file is: a row of the code tree or a history row, or not.

    By its place, its name and the ``code_tree`` it holds: a row named for the tree must hold
    the tree, and a history row must hold none. A row file that is not JSON was cut short.

    Returns:
        Its status.

    """
    path = PurePosixPath(member.name)
    is_tree_row = path.name.startswith(f'{code_tree[:ROW_FILE_TREE_CHARACTERS]}-')
    is_history_row = path.name.startswith(f'{ROW_FILE_HISTORY_PREFIX}-')
    is_row_file = (
        member.isfile()
        and path.parent == PurePosixPath(outbox_directory)
        and path.name.endswith(ROW_FILE_SUFFIX)
        and (is_tree_row or is_history_row)
    )
    # A regular file always has contents (extractfile gives None only for other members)
    contents = archive.extractfile(member) if is_row_file else None
    if contents is None:
        return _RowFileStatus.REFUSED
    try:
        row: object = json.loads(contents.read())
    except ValueError:
        return _RowFileStatus.CUT_SHORT
    expected_tree = code_tree if is_tree_row else None
    is_row = (
        isinstance(row, dict) and cast('dict[str, object]', row).get('code_tree') == expected_tree
    )
    return _RowFileStatus.ROW if is_row else _RowFileStatus.REFUSED


def _fetch_rows(
    *,
    repository: Path,
    raspberry_pi: RaspberryPi,
    archive: bytes,
    outbox_directory: str,
    code_tree: str,
) -> list[str]:
    """Copy the row files a Pi sent into this machine's outbox (inside the repository).

    Every file must be a row of the pushed code tree (or a history row); otherwise none of the
    Pi's rows are copied. A row file that is not JSON (a write stopped part way left it) is
    skipped and named instead: it stays in the Pi's clone until someone deletes it there. Safe
    beside other Pis' fetches: their row files are named for their machines, so no two write the
    same file (``extractall`` makes the outbox if it is missing).

    Returns:
        The files written, relative to the repository.

    Raises:
        RuntimeError: If the Pi sent any file that is not a row of the pushed code tree.

    """
    # tar writes nothing at all for no files on some platforms, which tarfile refuses to read
    if not archive:
        return []
    with tarfile.open(fileobj=io.BytesIO(archive)) as opened:
        # Pairs, not a mapping by name: an archive may hold two members of one name
        statuses = [
            (
                member,
                _row_file_status(
                    archive=opened,
                    member=member,
                    outbox_directory=outbox_directory,
                    code_tree=code_tree,
                ),
            )
            for member in opened.getmembers()
        ]
        refused = [member.name for member, status in statuses if status is _RowFileStatus.REFUSED]
        if refused:
            message = (
                f'{raspberry_pi.name} sent rows that are not of the pushed code tree '
                f'{code_tree[:ROW_FILE_TREE_CHARACTERS]}, so none of its rows were copied: '
                + ', '.join(refused)
            )
            raise RuntimeError(message)
        for member, status in statuses:
            if status is _RowFileStatus.CUT_SHORT:
                _write_prefixed(
                    raspberry_pi=raspberry_pi,
                    line=(
                        f'skipped {member.name}: not JSON, so a write was stopped part way; '
                        "delete it in the Pi's clone"
                    ).encode(),
                )
        rows = [member for member, status in statuses if status is _RowFileStatus.ROW]
        # filter='data' refuses a member that would land outside the repository
        opened.extractall(path=repository, members=rows, filter='data')
    return [member.name for member in rows]


def _refusal(*, raspberry_pi: RaspberryPi, status: int) -> str | None:
    """Return the hook's message for a run that stopped on its own before sending rows.

    Returns:
        The message, or None for any other failure (its own output says why).

    """
    if status == LOCK_TIMED_OUT_STATUS:
        return (
            f'another push is measuring on {raspberry_pi.name}: gave up waiting for its lock '
            f'{raspberry_pi.lock_file} after {raspberry_pi.lock_timeout_seconds} seconds, and '
            'measured nothing; push again once it is done'
        )
    if status == CHECKOUT_MOVED_STATUS:
        return (
            f'the checkout on {raspberry_pi.name} moved away from the pushed commit while it was '
            'measured, so none of its rows were copied; push again'
        )
    return None


def _measure_and_fetch(
    *,
    repository: Path,
    raspberry_pi: RaspberryPi,
    outbox_directory: str,
    commit: str,
    code_tree: str,
) -> PiOutcome:
    """Measure a commit on one Pi and fetch its rows: one Pi's whole part, run in its own thread.

    Returns:
        How it went. What a failed measurement wrote is still valid: fetched all the same.

    """
    # --no-verify: this push goes to the Pi's clone, and must not start this hook again. Pushes to
    # different clones read this repository only, so the Pis' pushes may run together
    run_git(
        repository=repository,
        arguments=[
            'push',
            '--no-verify',
            '--force',
            '--quiet',
            raspberry_pi.clone_url,
            f'{commit}:{MEASURED_BRANCH}',
        ],
    )
    completed = _run_on_raspberry_pi(
        raspberry_pi=raspberry_pi,
        script=measure_script(
            raspberry_pi=raspberry_pi,
            commit=commit,
            outbox_directory=outbox_directory,
            code_tree=code_tree,
        ),
    )
    return _outcome(
        repository=repository,
        raspberry_pi=raspberry_pi,
        completed=completed,
        outbox_directory=outbox_directory,
        code_tree=code_tree,
    )


def _outcome(
    *,
    repository: Path,
    raspberry_pi: RaspberryPi,
    completed: subprocess.CompletedProcess[bytes],
    outbox_directory: str,
    code_tree: str,
) -> PiOutcome:
    """Read what the measuring script answered, and fetch its rows when it sent them.

    Returns:
        How it went.

    """
    header, _, archive = completed.stdout.partition(b'\n')
    if not header.startswith(MEASURED_HEADER) and completed.returncode == 0:
        # The script never exits 0 without its header: something else wrote to standard output
        # (a line from the Pi's ~/.bashrc), so its rows cannot be read: fail, never pass
        printed = header[:SHOWN_STRAY_OUTPUT_BYTES].decode('utf-8', errors='replace')
        error = RuntimeError(
            f'{raspberry_pi.name} exited 0 without sending its rows: its output began with '
            f'{printed!r}, not "{MEASURED_HEADER.decode("ascii")}<status>" (does something on '
            'the Pi, such as ~/.bashrc, print to standard output?)'
        )
        return PiOutcome(raspberry_pi=raspberry_pi, measure_status=0, fetch_error=error)
    if not header.startswith(MEASURED_HEADER):
        # It stopped before measuring, or before sending rows: nothing to fetch
        return PiOutcome(
            raspberry_pi=raspberry_pi,
            measure_status=completed.returncode,
            refusal=_refusal(raspberry_pi=raspberry_pi, status=completed.returncode),
        )
    try:
        measure_status = int(header.removeprefix(MEASURED_HEADER))
    except ValueError:
        error = RuntimeError(f'{raspberry_pi.name} sent a malformed header: {header!r}')
        return PiOutcome(
            raspberry_pi=raspberry_pi, measure_status=completed.returncode, fetch_error=error
        )
    if completed.returncode != 0:
        error = RuntimeError(
            f'copying the rows from {raspberry_pi.name} failed with status {completed.returncode}'
        )
        return PiOutcome(
            raspberry_pi=raspberry_pi, measure_status=measure_status, fetch_error=error
        )
    try:
        fetched = _fetch_rows(
            repository=repository,
            raspberry_pi=raspberry_pi,
            archive=archive,
            outbox_directory=outbox_directory,
            code_tree=code_tree,
        )
    except (RuntimeError, tarfile.TarError) as error:
        fetch_error = (
            error
            if isinstance(error, RuntimeError)
            else RuntimeError(
                f'{raspberry_pi.name} sent rows that are not a readable archive: {error}'
            )
        )
        return PiOutcome(
            raspberry_pi=raspberry_pi, measure_status=measure_status, fetch_error=fetch_error
        )
    return PiOutcome(
        raspberry_pi=raspberry_pi, measure_status=measure_status, fetched=tuple(fetched)
    )


def _reach(raspberry_pi: RaspberryPi, *, script: str) -> subprocess.CompletedProcess[bytes]:
    """Run a script on a Pi, given positionally for ``ThreadPoolExecutor.map``.

    Returns:
        The finished process.

    """
    return _run_on_raspberry_pi(raspberry_pi=raspberry_pi, script=script)


def _measure_and_fetch_on(
    raspberry_pi: RaspberryPi,
    *,
    repository: Path,
    outbox_directory: str,
    commit: str,
    code_tree: str,
) -> PiOutcome:
    """``_measure_and_fetch``, the Pi given positionally for ``ThreadPoolExecutor.map``.

    Returns:
        How it went.

    """
    return _measure_and_fetch(
        repository=repository,
        raspberry_pi=raspberry_pi,
        outbox_directory=outbox_directory,
        commit=commit,
        code_tree=code_tree,
    )


def _unreachable(*, raspberry_pis: tuple[RaspberryPi, ...]) -> list[RaspberryPi]:
    """Return the Pis that cannot be reached, asking them all at once.

    Returns:
        Those Pis, in the order given.

    """
    reach = partial(_reach, script='true\n')
    with ThreadPoolExecutor(max_workers=len(raspberry_pis)) as pool:
        answers = list(pool.map(reach, raspberry_pis))
    return [
        each for each, answer in zip(raspberry_pis, answers, strict=True) if answer.returncode != 0
    ]


def _upload_outbox(*, store_target: performance_store.StoreTarget, outbox: Path) -> int:
    """Upload this machine's outbox once; on any failure the rows stay and the message says how.

    Returns:
        ``SUCCESS``, or a failure code (the rows are still in the outbox).

    """
    try:
        bucket = performance_store.open_bucket(
            store_target=store_target, credentials=CredentialSource.PROFILE
        )
        result = performance_store.upload_rows(
            outbox=outbox,
            bucket=bucket,
            store_target=store_target,
            credentials=CredentialSource.PROFILE,
        )
    except STORE_FAILURES as error:
        sys.stderr.write(
            f'raspberry-pi-replay-metrics: the rows could not be uploaded ({error}); they stay '
            f'in {outbox}; upload them later with {UPLOAD_SESSION_COMMAND}\n'
        )
        return ExitCode.SERVICE_UNAVAILABLE
    sys.stdout.write(
        f'raspberry-pi-replay-metrics: uploaded {len(result.uploaded)}, already there '
        f'{len(result.already_there)}, refused {len(result.refused)}\n'
    )
    for refusal in result.refused:
        sys.stderr.write(f'raspberry-pi-replay-metrics: refused {refusal}\n')
    if result.refused:
        sys.stderr.write(
            f'raspberry-pi-replay-metrics: refused rows stay in {outbox}; after fixing them, run '
            f'{UPLOAD_SESSION_COMMAND}\n'
        )
        return ExitCode.UNUSABLE_INPUT
    return ExitCode.SUCCESS


def measure_on_raspberry_pis(
    *,
    repository: Path,
    raspberry_pis: tuple[RaspberryPi, ...],
    outbox_directory: str,
    code_tree_paths: CodeTreePaths,
    commit_name: str,
) -> int:
    """Measure a commit on every Pi at once and bring their rows of its code tree here.

    Args:
        repository: This repository.
        raspberry_pis: The Pis.
        outbox_directory: The outbox, relative to the repository (each Pi's clone has the same).
        code_tree_paths: What a code tree holds when the commit's own pyproject.toml names
            nothing (the project's settings).
        commit_name: The commit to measure, as git can name it here.

    Returns:
        ``SUCCESS`` when every Pi measured it and every row that came back is in the store;
        ``OPTIONS_REFUSED`` when a Pi could not be reached or the store target is not set (nothing
        is sent to any Pi then); the first failed measurement's own status
        (``LOCK_TIMED_OUT_STATUS`` when another push held a Pi's lock throughout,
        ``CHECKOUT_MOVED_STATUS`` when a Pi's checkout moved); or the upload's failure code
        (``SERVICE_UNAVAILABLE``: the rows stay in the outbox; ``UNUSABLE_INPUT``: the store
        refused some).

    Raises:
        RuntimeError: If a Pi could not send its rows, or sent a row of another code tree (after
            the other Pis' rows are uploaded; none of that Pi's rows are copied or uploaded).

    """
    try:
        store_target = performance_store.target()
    except MissingTargetSettingError as error:
        sys.stderr.write(f'raspberry-pi-replay-metrics: {error}\n')
        return ExitCode.OPTIONS_REFUSED
    unreachable = _unreachable(raspberry_pis=raspberry_pis)
    if unreachable:
        names = ', '.join(each.name for each in unreachable)
        sys.stderr.write(
            f'raspberry-pi-replay-metrics: could not reach {names}; start it and measure again '
            '(nox -s measure-on-raspberry-pi); nothing was sent to any Pi\n'
        )
        return ExitCode.OPTIONS_REFUSED
    commit = run_git(repository=repository, arguments=['rev-parse', f'{commit_name}^{{commit}}'])
    # The commit's own measured paths, as its measurement on the Pi reads them from its checkout
    code_tree = commit_code_tree(
        repository=repository,
        commit=commit,
        paths=commit_code_tree_paths(
            repository=repository, commit=commit, fallback=code_tree_paths
        ),
    )
    measure_one = partial(
        _measure_and_fetch_on,
        repository=repository,
        outbox_directory=outbox_directory,
        commit=commit,
        code_tree=code_tree,
    )
    with ThreadPoolExecutor(max_workers=len(raspberry_pis)) as pool:
        outcomes = list(pool.map(measure_one, raspberry_pis))
    copied = [name for outcome in outcomes for name in outcome.fetched]
    upload_code = (
        _upload_outbox(store_target=store_target, outbox=repository / outbox_directory)
        if copied
        else ExitCode.SUCCESS
    )
    for outcome in outcomes:
        if outcome.fetch_error is not None:
            raise RuntimeError(str(outcome.fetch_error)) from outcome.fetch_error
    failed = [outcome for outcome in outcomes if outcome.measure_status != 0]
    for outcome in failed:
        copied_here = [name for name in outcome.fetched if name in copied]
        reason = (
            outcome.refusal
            if outcome.refusal is not None
            else (
                f'measuring on {outcome.raspberry_pi.name} failed ({len(copied_here)} rows copied '
                'to the outbox); fix it and push again'
            )
        )
        sys.stderr.write(
            f'raspberry-pi-replay-metrics: {reason} (measuring on the Pis is by hand only: '
            'nox -s measure-on-raspberry-pi)\n'
        )
    if failed:
        return failed[0].measure_status
    if upload_code != ExitCode.SUCCESS:
        return upload_code
    if not copied:
        sys.stdout.write(
            f'raspberry-pi-replay-metrics: {commit[:12]} needs no new rows from the Pis\n'
        )
    return ExitCode.SUCCESS


def main() -> int:
    """Run the hook on what is being pushed (the framework names it), or on HEAD by hand.

    Returns:
        ``measure_on_raspberry_pis``'s exit code.

    """
    settings = load_project_settings(project_root=PROJECT_ROOT)
    return measure_on_raspberry_pis(
        repository=PROJECT_ROOT,
        raspberry_pis=RASPBERRY_PIS,
        outbox_directory=DEFAULT_OUTBOX,
        code_tree_paths=settings.code_tree_paths,
        commit_name=os.environ.get('PRE_COMMIT_TO_REF', 'HEAD'),
    )


if __name__ == '__main__':
    sys.exit(main())
