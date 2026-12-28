"""scripts/measure_on_raspberry_pi.py: the pre-push hook that also measures on the Raspberry Pis.

Driven against real git repositories in tmp_path (a real push, a real tar, a real outbox); only
ssh is replaced, by bash running the same scripts here, the measurement, by a stand-in that writes
a row file into the clone's outbox the way ``scripts/measure_staged_replays.py --no-upload`` does
(named for the checkout's code tree and holding it), util-linux's ``flock``, which macOS lacks, by
a stand-in locking the same inherited descriptor with the same system call, and the bucket, by
``RowBucketFake`` (no test reaches AWS). Two stand-in Pis are two clones, each writing a row file
named for itself, as each machine's rows are.

Local only (the owner, 2026-11-09): the hook runs only on the owner's machine, at ``git push``, so
its tests run there (``uv run pytest``, the push hooks' shuffled suite) and never in CI, on any
platform.
"""

from __future__ import annotations

import dataclasses
import io
import json
import os
import re
import shlex
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs the rendered script's prefix
import sys
import tarfile
import threading
from pathlib import Path, PurePosixPath

import pytest
from scripts import measure_on_raspberry_pi, performance_store
from scripts.measure_on_raspberry_pi import RaspberryPi
from scripts.performance_store import CredentialsUnavailableError

from glitchygames.code_tree import CodeTreePaths, commit_code_tree
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import ledger_text
from glitchygames.replay.tools.settings import load_project_settings
from tests.ansible_inventory import raspberry_pi_hosts
from tests.s3_bucket_fake import RowBucketFake
from tests.test_code_tree import git, write
from tests.test_recording_metrics import ledger_row
from tests.wait_for_work import WAIT_SECONDS, wait_at_barrier, wait_until

# The hook and its Pis are POSIX (flock): a platform without fcntl (Windows) skips this module
# at collection, where an import of fcntl would be a collection error before pytestmark applies
fcntl = pytest.importorskip('fcntl')

pytestmark = [
    pytest.mark.usefixtures('declared_warnings_only'),
    pytest.mark.skipif(
        os.environ.get('CI') == 'true',
        reason=(
            "The Raspberry Pi pre-push hook runs only on the owner's machine; "
            'its tests run there, not in CI'
        ),
    ),
]

OUTBOX = '.cache/performance-outbox'
# Stands for the checkout's code tree in a stand-in row's text: the stand-in measurement swaps in
# the tree it computes from its own checkout
TREE_PLACEHOLDER = '0' * 40
# The stand-in repositories' code tree holds src/ only
CODE_TREE_PATHS = CodeTreePaths(measured=('src',))
# The same code tree, computed by the stand-in measurement on the Pi from its checkout: a tree
# holding only src/, as git write-tree makes of an index holding only src/'s files
SHELL_CODE_TREE = 'printf \'040000 tree %s\\tsrc\\n\' "$(git rev-parse HEAD:src)" | git mktree'
# A code tree no stand-in repository has
FOREIGN_TREE = 'a' * 40
FAILED_MEASUREMENT_STATUS = 70
# How long a stand-in waits for the other Pi (or run) to reach the same point: a hang backstop,
# as the other one is waited for by its marker file, not by time
BOTH_AT_ONCE_SECONDS = int(WAIT_SECONDS)
# More than a pipe's buffer holds (64 KiB on macOS and Linux), so writing it to a runner that
# never reads always fails on the closed pipe
LARGER_THAN_A_PIPE_BYTES = 1024 * 1024
# How long a stand-in Pi waits for its lock (long enough for a whole stand-in run)
STAND_IN_LOCK_TIMEOUT_SECONDS = 60
# The variable naming the file the stand-in flock touches when it finds the lock taken
WAITING_MARKER_VARIABLE = 'STAND_IN_FLOCK_WAITING_MARKER'
# util-linux's flock(1), as the measuring script uses it: ``--nonblock FD`` and ``--wait
# SECONDS FD`` on a descriptor the script opened. The lock belongs to the open file, so it outlives
# this process, held until the script closes the file (when it exits), as flock(1)'s is
STAND_IN_FLOCK = """
import fcntl
import os
import pathlib
import sys
import time

if sys.argv[1] == '--nonblock':
    deadline = None
    descriptor = int(sys.argv[2])
else:
    deadline = time.monotonic() + float(sys.argv[2])
    descriptor = int(sys.argv[3])
while True:
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if deadline is None:
            marker = os.environ.get('STAND_IN_FLOCK_WAITING_MARKER')
            if marker:
                pathlib.Path(marker).touch()
            sys.exit(1)
        if time.monotonic() >= deadline:
            sys.exit(1)
        time.sleep(0.05)
    else:
        sys.exit(0)
"""


def code_tree_of(*, repository: Path, commit: str = 'HEAD') -> str:
    """Return a stand-in repository's code tree for a commit.

    Returns:
        The tree hash.

    """
    return commit_code_tree(repository=repository, commit=commit, paths=CODE_TREE_PATHS)


def row_text(*, code_tree: str | None, recording: str) -> str:
    """Return the text of a real ledger row file holding a code tree (None: a history row).

    Returns:
        The text, as ``write_row_files`` writes it.

    """
    row = ledger_row(recording=f'{recording}.jsonl.gz').model_copy(update={'code_tree': code_tree})
    return ledger_text(rows=[row])


def key_of(*, code_tree: str | None, recording: str) -> str:
    """Return the store key of the row ``row_text`` makes.

    Returns:
        The key.

    """
    row = ledger_row(recording=f'{recording}.jsonl.gz').model_copy(update={'code_tree': code_tree})
    return performance_store.row_key(row=row)


def row_of(*, code_tree: str, machine: str) -> str:
    """Return the row file a stand-in measurement of a code tree on a machine writes.

    Returns:
        Its path, relative to the repository.

    """
    return f'{OUTBOX}/{code_tree[:12]}-{machine}-row.json'


def measure_command(*, machine: str) -> str:
    """Return a stand-in measurement: write the checkout's row into the outbox.

    As ``measure-staged --no-upload`` does for an unmeasured tree: the row is a real ledger row,
    named for the code tree of what is checked out, and holding it.

    Returns:
        The shell command.

    """
    contents = shlex.quote(row_text(code_tree=TREE_PLACEHOLDER, recording=machine))
    return (
        f'tree=$({SHELL_CODE_TREE}); row={OUTBOX}/${{tree:0:12}}-{machine}-row.json; '
        f'mkdir -p {OUTBOX} && printf %s {contents} | sed "s/{TREE_PLACEHOLDER}/$tree/g" > "$row"'
    )


def stage_row_command(*, path: str, code_tree: str | None) -> str:
    """Return a command the stand-in Pi runs to write a row file holding a code tree.

    Returns:
        The shell command.

    """
    contents = shlex.quote(row_text(code_tree=code_tree, recording=PurePosixPath(path).stem))
    return f'mkdir -p {OUTBOX} && printf %s {contents} > {path}'


@pytest.fixture(autouse=True)
def bucket(monkeypatch, mocker) -> RowBucketFake:
    """Return the bucket fake the hook uploads to, with the store's target and account check set.

    The target is made up and the account check (an STS request) replaced, so no test reaches AWS.

    Returns:
        The fake.

    """
    monkeypatch.setenv(performance_store.ACCOUNT_VARIABLE, '123456789012')
    monkeypatch.setenv(performance_store.BUCKET_VARIABLE, 'stand-in-bucket')
    mocker.patch.object(performance_store, 'check_account')
    fake = RowBucketFake()
    mocker.patch.object(performance_store, 'open_bucket', return_value=fake)
    return fake


@pytest.fixture
def stand_in_bin(tmp_path: Path) -> Path:
    """Return a directory holding the stand-in flock.

    Returns:
        The directory.

    """
    directory = tmp_path / 'bin'
    directory.mkdir()
    flock = directory / 'flock'
    flock.write_text(f'#!{sys.executable} -I\n{STAND_IN_FLOCK}', encoding='utf-8')
    flock.chmod(0o755)
    return directory


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """Return this machine's repository, with a commit.

    Returns:
        Its path.

    """
    path = tmp_path / 'here'
    path.mkdir()
    git(repository=path, arguments=['init', '--quiet', '--initial-branch=main'])
    write(repository=path, relative_path='src/code.py', text='code\n')
    git(repository=path, arguments=['commit', '--quiet', '--message', 'code'])
    return path


def waiting_marker(*, tmp_path: Path, name: str) -> Path:
    """Return the file a stand-in Pi's flock touches when a run finds the lock taken.

    Returns:
        Its path.

    """
    return tmp_path / f'{name}-waiting'


def stand_in_pi(
    *, repository: Path, tmp_path: Path, stand_in_bin: Path, name: str, lock_timeout_seconds: int
) -> RaspberryPi:
    """Return a Pi whose clone is local, its origin holding main, measuring with the stand-in.

    Returns:
        The Pi.

    """
    origin = tmp_path / f'{name}-origin.git'
    clone = tmp_path / f'{name}-clone'
    git(repository=tmp_path, arguments=['clone', '--quiet', '--bare', str(repository), str(origin)])
    git(repository=tmp_path, arguments=['clone', '--quiet', str(origin), str(clone)])
    return RaspberryPi(
        name=name,
        script_runner=(
            'env',
            f'PATH={stand_in_bin}{os.pathsep}{os.environ["PATH"]}',
            f'{WAITING_MARKER_VARIABLE}={waiting_marker(tmp_path=tmp_path, name=name)}',
            'bash',
            '-s',
        ),
        clone_url=str(clone),
        clone_directory=str(clone),
        measure_command=measure_command(machine=name),
        lock_file=f'{clone}.lock',
        lock_timeout_seconds=lock_timeout_seconds,
    )


@pytest.fixture
def raspberry_pi(repository: Path, tmp_path: Path, stand_in_bin: Path) -> RaspberryPi:
    """Return one stand-in Pi.

    Returns:
        The Pi.

    """
    return stand_in_pi(
        repository=repository,
        tmp_path=tmp_path,
        stand_in_bin=stand_in_bin,
        name='raspberry-pi-4-4gb-ubuntu',
        lock_timeout_seconds=STAND_IN_LOCK_TIMEOUT_SECONDS,
    )


@pytest.fixture
def other_raspberry_pi(repository: Path, tmp_path: Path, stand_in_bin: Path) -> RaspberryPi:
    """Return a second stand-in Pi, staging its own row.

    Returns:
        The Pi.

    """
    return stand_in_pi(
        repository=repository,
        tmp_path=tmp_path,
        stand_in_bin=stand_in_bin,
        name='raspberry-pi-5-16gb-ubuntu',
        lock_timeout_seconds=STAND_IN_LOCK_TIMEOUT_SECONDS,
    )


@pytest.fixture
def row(repository: Path) -> str:
    """Return the row file the first stand-in Pi writes for HEAD.

    Returns:
        Its path, relative to the repository.

    """
    return row_of(
        code_tree=code_tree_of(repository=repository), machine='raspberry-pi-4-4gb-ubuntu'
    )


@pytest.fixture
def other_pi_row(repository: Path) -> str:
    """Return the row file the second stand-in Pi writes for HEAD.

    Returns:
        Its path, relative to the repository.

    """
    return row_of(
        code_tree=code_tree_of(repository=repository), machine='raspberry-pi-5-16gb-ubuntu'
    )


@pytest.fixture
def both_rows(row: str, other_pi_row: str) -> list[str]:
    """Return the row files both stand-in Pis write for HEAD.

    Returns:
        Their paths, relative to the repository, sorted.

    """
    return sorted([row, other_pi_row])


@pytest.fixture
def both_pis(raspberry_pi: RaspberryPi, other_raspberry_pi: RaspberryPi) -> tuple[RaspberryPi, ...]:
    """Return both stand-in Pis.

    Returns:
        The two Pis.

    """
    return (raspberry_pi, other_raspberry_pi)


@pytest.fixture
def key(repository: Path) -> str:
    """Return the store key of the first stand-in Pi's row for HEAD.

    Returns:
        The key.

    """
    return key_of(
        code_tree=code_tree_of(repository=repository), recording='raspberry-pi-4-4gb-ubuntu'
    )


@pytest.fixture
def other_pi_key(repository: Path) -> str:
    """Return the store key of the second stand-in Pi's row for HEAD.

    Returns:
        The key.

    """
    return key_of(
        code_tree=code_tree_of(repository=repository), recording='raspberry-pi-5-16gb-ubuntu'
    )


@pytest.fixture
def both_keys(key: str, other_pi_key: str) -> list[str]:
    """Return the store keys of both stand-in Pis' rows for HEAD.

    Returns:
        The keys, sorted.

    """
    return sorted([key, other_pi_key])


def with_measurement(*, raspberry_pi: RaspberryPi, command: str) -> RaspberryPi:
    """Return the Pi measuring with another command.

    Returns:
        The Pi.

    """
    return dataclasses.replace(raspberry_pi, measure_command=command)


def unreachable_pi(*, script_runner: tuple[str, ...]) -> RaspberryPi:
    """Return a Pi that runs nothing it is given.

    Returns:
        The Pi.

    """
    return RaspberryPi(
        name='raspberry-pi-4-4gb-ubuntu',
        script_runner=script_runner,
        clone_url='nowhere',
        clone_directory='nowhere',
        measure_command='true',
        lock_file='nowhere.lock',
        lock_timeout_seconds=STAND_IN_LOCK_TIMEOUT_SECONDS,
    )


def measure(*, repository: Path, raspberry_pis: tuple[RaspberryPi, ...]) -> int:
    """Run the hook on HEAD.

    Returns:
        Its exit code.

    """
    return measure_on_raspberry_pi.measure_on_raspberry_pis(
        repository=repository,
        raspberry_pis=raspberry_pis,
        outbox_directory=OUTBOX,
        code_tree_paths=CODE_TREE_PATHS,
        commit_name='HEAD',
    )


def outbox_files(*, repository: Path) -> list[str]:
    """Return the files in this machine's outbox.

    Returns:
        Their paths, relative to the repository, sorted.

    """
    directory = repository / OUTBOX
    if not directory.is_dir():
        return []
    return sorted(f'{OUTBOX}/{each.name}' for each in directory.iterdir())


def stored_keys(*, bucket: RowBucketFake) -> list[str]:
    """Return the keys the bucket fake holds.

    Returns:
        The keys, sorted.

    """
    return sorted(bucket.objects)


def archive_of(files: dict[str, bytes]) -> bytes:
    """Return a tar holding files, as a Pi sends its rows.

    Returns:
        The archive.

    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as archive:
        for name, contents in files.items():
            member = tarfile.TarInfo(name=name)
            member.size = len(contents)
            archive.addfile(member, io.BytesIO(contents))
    return buffer.getvalue()


def test_the_pis_measure_never_uploads():
    """A Pi holds no credential: its measurement is told not to upload, whatever else it runs."""
    assert measure_on_raspberry_pi.MEASURE_COMMAND.endswith(' -- --no-upload')
    for each in measure_on_raspberry_pi.RASPBERRY_PIS:
        assert each.measure_command == measure_on_raspberry_pi.MEASURE_COMMAND
        assert '--no-upload' in each.measure_command.split()


def test_rows_from_the_pi_are_uploaded_and_leave_the_outbox(
    repository, raspberry_pi, bucket, key, capsys
):
    """The Pi's row goes through this machine's outbox to the store; nothing waits for a commit."""
    exit_code = measure(repository=repository, raspberry_pis=(raspberry_pi,))

    assert exit_code == ExitCode.SUCCESS
    assert stored_keys(bucket=bucket) == [key]
    assert outbox_files(repository=repository) == []
    assert 'uploaded 1' in capsys.readouterr().out


def test_the_upload_reports_through_the_stores_shared_path(repository, raspberry_pi, mocker):
    """One upload-and-report path for every uploader: labelled, PROFILE, the repository's outbox."""
    shared = mocker.spy(performance_store, 'upload_and_report')

    assert measure(repository=repository, raspberry_pis=(raspberry_pi,)) == ExitCode.SUCCESS

    shared.assert_called_once()
    assert shared.call_args.kwargs['label'] == 'raspberry-pi-replay-metrics'
    assert shared.call_args.kwargs['outbox'] == repository / OUTBOX
    assert shared.call_args.kwargs['credentials'] == performance_store.CredentialSource.PROFILE


def test_fetched_rows_go_to_the_outbox_and_are_uploaded_once(
    repository, both_pis, bucket, mocker, both_keys
):
    """Every Pi's rows are written into the outbox first, and the outbox goes up in one upload."""
    in_the_outbox_at_upload: list[list[str]] = []
    real_upload = performance_store.upload_rows

    def upload_and_note(**arguments):
        in_the_outbox_at_upload.append(outbox_files(repository=repository))
        return real_upload(**arguments)

    upload = mocker.patch.object(performance_store, 'upload_rows', side_effect=upload_and_note)

    exit_code = measure(repository=repository, raspberry_pis=both_pis)

    assert exit_code == ExitCode.SUCCESS
    assert upload.call_count == 1
    assert upload.call_args.kwargs['outbox'] == repository / OUTBOX
    assert len(in_the_outbox_at_upload) == 1
    assert len(in_the_outbox_at_upload[0]) == len(both_pis)
    assert all(name.endswith('-row.json') for name in in_the_outbox_at_upload[0])
    assert stored_keys(bucket=bucket) == both_keys
    assert outbox_files(repository=repository) == []


def test_the_pis_measure_at_the_same_time(repository, both_pis, bucket, both_keys, tmp_path):
    """Each stand-in waits for the other to start: one after the other, the first would give up.

    Each Pi has its own lock: the lock keeps pushes apart on one Pi, never the Pis apart.
    """
    started_directory = tmp_path / 'started'
    started_directory.mkdir()
    # Forward slashes and quoted: bash on Windows reads backslashes as escapes
    started = shlex.quote(started_directory.as_posix())

    def waiting_for_the_other(*, raspberry_pi: RaspberryPi, other: str) -> RaspberryPi:
        mine = f'{started}/{raspberry_pi.name}'
        theirs = f'{started}/{other}'
        return with_measurement(
            raspberry_pi=raspberry_pi,
            command=(
                f'touch {mine}; '
                f'for _ in $(seq {BOTH_AT_ONCE_SECONDS * 10}); do '
                f'[ -e {theirs} ] && break; sleep 0.1; done; '
                f'[ -e {theirs} ] || {{ echo "hung: the other Pi never started" >&2; '
                f'exit {FAILED_MEASUREMENT_STATUS}; }}; '
                f'{raspberry_pi.measure_command}'
            ),
        )

    exit_code = measure(
        repository=repository,
        raspberry_pis=(
            waiting_for_the_other(raspberry_pi=both_pis[0], other=both_pis[1].name),
            waiting_for_the_other(raspberry_pi=both_pis[1], other=both_pis[0].name),
        ),
    )

    assert exit_code == ExitCode.SUCCESS
    assert stored_keys(bucket=bucket) == both_keys


def test_the_pis_rows_are_fetched_at_the_same_time_and_uploaded_once(
    repository, both_pis, bucket, mocker, both_keys
):
    """Both fetches are under way together; the upload happens once, after both."""
    both_fetching = threading.Barrier(parties=2)
    hung: list[str] = []
    real_fetch = measure_on_raspberry_pi._fetch_rows

    def fetch_once_both_are_fetching(**arguments):
        wait_at_barrier(barrier=both_fetching, what="the other Pi's fetch starting", failures=hung)
        return real_fetch(**arguments)

    mocker.patch.object(measure_on_raspberry_pi, '_fetch_rows', fetch_once_both_are_fetching)
    upload = mocker.spy(performance_store, 'upload_rows')

    exit_code = measure(repository=repository, raspberry_pis=both_pis)

    assert hung == []
    assert exit_code == ExitCode.SUCCESS
    assert upload.call_count == 1
    assert stored_keys(bucket=bucket) == both_keys


def test_each_line_a_pi_prints_names_the_pi(repository, raspberry_pi, other_raspberry_pi, capsys):
    """Two Pis printing at once stay readable: every line says which Pi it came from."""
    exit_code = measure(
        repository=repository,
        raspberry_pis=tuple(
            with_measurement(
                raspberry_pi=each, command=f'echo measuring here; {each.measure_command}'
            )
            for each in (raspberry_pi, other_raspberry_pi)
        ),
    )

    output = capsys.readouterr().out

    assert exit_code == ExitCode.SUCCESS
    assert 'raspberry-pi-4-4gb-ubuntu: measuring here\n' in output
    assert 'raspberry-pi-5-16gb-ubuntu: measuring here\n' in output


def test_a_second_run_sends_the_rows_again_and_the_store_already_has_them(
    repository, raspberry_pi, bucket, key, capsys
):
    """The Pi keeps its outbox, so it sends the rows again: the same bytes are already there."""
    measure(repository=repository, raspberry_pis=(raspberry_pi,))
    stored = dict(bucket.objects)

    exit_code = measure(repository=repository, raspberry_pis=(raspberry_pi,))

    assert exit_code == ExitCode.SUCCESS
    assert bucket.objects == stored
    assert outbox_files(repository=repository) == []
    assert 'already there 1' in capsys.readouterr().out


def test_rows_that_could_not_be_uploaded_stay_in_the_outbox_and_name_the_session(
    repository, raspberry_pi, row, mocker, capsys
):
    """Logged out or offline: the rows wait in the outbox, and the push fails."""
    mocker.patch.object(
        performance_store, 'upload_rows', side_effect=CredentialsUnavailableError('logged out')
    )

    exit_code = measure(repository=repository, raspberry_pis=(raspberry_pi,))

    errors = capsys.readouterr().err
    assert exit_code == ExitCode.SERVICE_UNAVAILABLE
    assert outbox_files(repository=repository) == [row]
    assert 'nox -s performance-upload' in errors
    assert 'logged out' in errors


def test_a_refused_row_file_stays_in_the_outbox_and_fails_the_run(
    repository, raspberry_pi, bucket, key, capsys
):
    """A file in the outbox the upload refuses (an earlier run's cut-short write) stays, named."""
    write(repository=repository, relative_path=f'{OUTBOX}/earlier-row.json', text='{cut')

    exit_code = measure(repository=repository, raspberry_pis=(raspberry_pi,))

    errors = capsys.readouterr().err
    assert exit_code == ExitCode.UNUSABLE_INPUT
    assert outbox_files(repository=repository) == [f'{OUTBOX}/earlier-row.json']
    assert stored_keys(bucket=bucket) == [key]
    assert 'earlier-row.json' in errors


def test_a_missing_store_setting_stops_before_any_pi_is_reached(
    repository, other_raspberry_pi, bucket, monkeypatch, capsys
):
    """No target means nowhere to upload: nothing goes to a Pi, and the variable is named."""
    monkeypatch.delenv(performance_store.BUCKET_VARIABLE)

    exit_code = measure(repository=repository, raspberry_pis=(other_raspberry_pi,))

    assert exit_code == ExitCode.OPTIONS_REFUSED
    assert performance_store.BUCKET_VARIABLE in capsys.readouterr().err
    assert 'to-measure' not in git(
        repository=other_raspberry_pi.clone_directory, arguments=['branch', '--all']
    )


def test_rows_left_in_the_clone_survive_the_checkout_of_another_commit(
    repository, raspberry_pi, row, bucket, key
):
    """A later run does not delete the outbox rows an earlier one left in the clone."""
    measure(repository=repository, raspberry_pis=(raspberry_pi,))
    write(repository=repository, relative_path='README', text='docs\n')
    git(repository=repository, arguments=['commit', '--quiet', '--message', 'docs'])
    measures_nothing = with_measurement(raspberry_pi=raspberry_pi, command='true')

    exit_code = measure(repository=repository, raspberry_pis=(measures_nothing,))

    assert exit_code == ExitCode.SUCCESS
    assert (Path(raspberry_pi.clone_directory) / row).is_file()
    assert stored_keys(bucket=bucket) == [key]


def test_a_failed_measurement_keeps_its_rows_and_fails_with_its_status(
    repository, raspberry_pi, bucket, key, capsys
):
    """The rows written before the failure are valid; the push stops with the failure's status."""
    failing = with_measurement(
        raspberry_pi=raspberry_pi,
        command=f'{raspberry_pi.measure_command}; exit {FAILED_MEASUREMENT_STATUS}',
    )

    exit_code = measure(repository=repository, raspberry_pis=(failing,))

    assert exit_code == FAILED_MEASUREMENT_STATUS
    assert stored_keys(bucket=bucket) == [key]
    assert 'measuring on raspberry-pi-4-4gb-ubuntu failed (1 rows copied' in capsys.readouterr().err


def test_one_pis_failed_measurement_keeps_the_other_pis_rows(
    repository, both_pis, bucket, other_pi_key, capsys
):
    """The Pi that measured still brings its rows; the push stops with the failure's status."""
    failing = with_measurement(
        raspberry_pi=both_pis[0], command=f'exit {FAILED_MEASUREMENT_STATUS}'
    )

    exit_code = measure(repository=repository, raspberry_pis=(failing, both_pis[1]))

    errors = capsys.readouterr().err
    assert exit_code == FAILED_MEASUREMENT_STATUS
    assert stored_keys(bucket=bucket) == [other_pi_key]
    assert 'measuring on raspberry-pi-4-4gb-ubuntu failed (0 rows copied' in errors
    assert 'raspberry-pi-5-16gb-ubuntu failed' not in errors


def test_a_pi_that_cannot_be_reached_stops_the_measurement_and_says_how_to_retry(
    repository, capsys
):
    """Nothing is sent, and the message says how to measure again."""
    exit_code = measure(
        repository=repository, raspberry_pis=(unreachable_pi(script_runner=('false',)),)
    )

    errors = capsys.readouterr().err
    assert exit_code == ExitCode.OPTIONS_REFUSED
    assert 'could not reach raspberry-pi-4-4gb-ubuntu' in errors
    assert 'nox -s measure-on-raspberry-pi' in errors
    assert 'SKIP=' not in errors


def test_one_unreachable_pi_stops_the_push_before_any_pi_measures(
    repository, other_raspberry_pi, bucket, capsys
):
    """The reachable Pi is sent nothing either, so no push is left half measured."""
    unreachable = unreachable_pi(script_runner=('false',))

    exit_code = measure(repository=repository, raspberry_pis=(unreachable, other_raspberry_pi))

    errors = capsys.readouterr().err
    assert exit_code == ExitCode.OPTIONS_REFUSED
    assert 'could not reach raspberry-pi-4-4gb-ubuntu;' in errors
    assert bucket.objects == {}
    # Nothing was pushed to the reachable Pi's clone
    branches = git(repository=other_raspberry_pi.clone_directory, arguments=['branch', '--all'])
    assert 'to-measure' not in branches


def test_a_runner_that_exits_without_reading_the_script_reports_its_status():
    """An ssh that could not connect closes the pipe: its status says so, nothing raises.

    The script is larger than a pipe's buffer, so the write always meets the closed pipe.
    """
    exits_at_once = unreachable_pi(script_runner=('sh', '-c', f'exit {FAILED_MEASUREMENT_STATUS}'))

    completed = measure_on_raspberry_pi._run_on_raspberry_pi(
        raspberry_pi=exits_at_once, script='#' * LARGER_THAN_A_PIPE_BYTES
    )

    assert completed.returncode == FAILED_MEASUREMENT_STATUS


def test_a_failed_copy_is_reported_not_taken_for_no_rows(repository, raspberry_pi, bucket):
    """The Pi failing to send the rows raises, so the push cannot go on without them.

    The stand-in leaves its row unreadable, so the archive's tar fails.
    """
    loses_its_row = with_measurement(
        raspberry_pi=raspberry_pi,
        command=f'{raspberry_pi.measure_command}; chmod 000 {OUTBOX}/*-row.json',
    )

    with pytest.raises(
        RuntimeError, match='copying the rows from raspberry-pi-4-4gb-ubuntu failed'
    ):
        measure(repository=repository, raspberry_pis=(loses_its_row,))
    assert bucket.objects == {}


def test_one_pis_failed_copy_still_uploads_the_other_pis_rows(
    repository, raspberry_pi, other_raspberry_pi, bucket, other_pi_key
):
    """The other Pi's rows are uploaded before the failure is raised, so they are not lost."""
    loses_its_row = with_measurement(
        raspberry_pi=raspberry_pi,
        command=f'{raspberry_pi.measure_command}; chmod 000 {OUTBOX}/*-row.json',
    )

    with pytest.raises(
        RuntimeError, match='copying the rows from raspberry-pi-4-4gb-ubuntu failed'
    ):
        measure(repository=repository, raspberry_pis=(loses_its_row, other_raspberry_pi))
    assert stored_keys(bucket=bucket) == [other_pi_key]


def test_a_measurement_that_writes_nothing_brings_no_rows(
    repository, raspberry_pi, bucket, mocker, capsys
):
    """An archive of no files is no rows: nothing is uploaded, and the push goes on."""
    measures_nothing = with_measurement(raspberry_pi=raspberry_pi, command='true')
    upload = mocker.patch.object(performance_store, 'upload_rows')

    assert measure(repository=repository, raspberry_pis=(measures_nothing,)) == ExitCode.SUCCESS
    assert upload.call_count == 0
    assert bucket.objects == {}
    assert 'needs no new rows' in capsys.readouterr().out


def test_an_empty_answer_from_the_pi_is_no_rows(repository, raspberry_pi):
    """Some tar writes nothing at all for no files, which is not an archive to open."""
    fetched = measure_on_raspberry_pi._fetch_rows(
        repository=repository,
        raspberry_pi=raspberry_pi,
        archive=b'',
        outbox_directory=OUTBOX,
        code_tree=code_tree_of(repository=repository),
    )

    assert fetched == []


def test_rows_an_earlier_run_left_in_the_outbox_go_up_with_the_pis(
    repository, raspberry_pi, bucket, key
):
    """The outbox is uploaded whole: an earlier run's rows (a failed upload) are not left behind."""
    earlier = row_text(code_tree=FOREIGN_TREE, recording='earlier')
    write(repository=repository, relative_path=f'{OUTBOX}/earlier-row.json', text=earlier)

    exit_code = measure(repository=repository, raspberry_pis=(raspberry_pi,))

    assert exit_code == ExitCode.SUCCESS
    assert stored_keys(bucket=bucket) == sorted([
        key,
        key_of(code_tree=FOREIGN_TREE, recording='earlier'),
    ])
    assert outbox_files(repository=repository) == []


def test_only_the_pushed_trees_rows_and_history_rows_leave_the_pi(
    repository, raspberry_pi, bucket, key
):
    """Rows of another code tree in the clone's outbox stay there (BUGS.md #273).

    History rows (``history-...``, a recording's earlier runs that landed) name no code tree, and
    the measurement of this tree wrote them: they come back.
    """
    foreign_row = row_of(code_tree=FOREIGN_TREE, machine='raspberry-pi-4-4gb-ubuntu')
    history_row = f'{OUTBOX}/history-raspberry-pi-4-row.json'
    stages_others_too = with_measurement(
        raspberry_pi=raspberry_pi,
        command=(
            f'{raspberry_pi.measure_command}; '
            f'{stage_row_command(path=foreign_row, code_tree=FOREIGN_TREE)}; '
            f'{stage_row_command(path=history_row, code_tree=None)}'
        ),
    )

    exit_code = measure(repository=repository, raspberry_pis=(stages_others_too,))

    assert exit_code == ExitCode.SUCCESS
    assert stored_keys(bucket=bucket) == sorted([
        key,
        key_of(code_tree=None, recording='history-raspberry-pi-4-row'),
    ])
    assert not (repository / foreign_row).exists()
    assert (Path(raspberry_pi.clone_directory) / foreign_row).is_file()


def test_a_pi_sending_another_trees_row_has_none_uploaded(repository, raspberry_pi, row, bucket):
    """A row whose ``code_tree`` is not the pushed tree's is refused and never uploaded.

    As in BUGS.md #273, where a measurement of the other push's checkout carried this push's name.
    The bucket fake holds nothing for it, and nothing was asked of it (no upload, no check).
    """
    mislabelled = with_measurement(
        raspberry_pi=raspberry_pi, command=stage_row_command(path=row, code_tree=FOREIGN_TREE)
    )

    with pytest.raises(RuntimeError, match=f'not of the pushed code tree.*{row}'):
        measure(repository=repository, raspberry_pis=(mislabelled,))
    assert bucket.objects == {}
    assert bucket.calls == []
    assert outbox_files(repository=repository) == []


@pytest.mark.parametrize(
    ('name', 'contents'),
    [
        ('{tree}-raspberry-pi-4-row.json', json.dumps({'code_tree': FOREIGN_TREE})),
        (f'{FOREIGN_TREE[:12]}-raspberry-pi-4-row.json', json.dumps({'code_tree': FOREIGN_TREE})),
        ('history-raspberry-pi-4-row.json', json.dumps({'code_tree': FOREIGN_TREE})),
        ('{tree}-raspberry-pi-4-row.json', json.dumps(['a', 'list'])),
        ('{tree}-raspberry-pi-4-row.txt', json.dumps({'code_tree': '{full_tree}'})),
    ],
    ids=[
        'named-for-the-tree-holding-another',
        'named-for-another-tree',
        'history-holding-a-tree',
        'not-a-row',
        'not-a-row-file',
    ],
)
def test_fetching_refuses_any_file_that_is_not_a_row_of_the_pushed_tree(
    repository, raspberry_pi, name, contents
):
    """A Pi sending one file that is not this push's row has none of its rows copied."""
    code_tree = code_tree_of(repository=repository)
    good_row = row_of(code_tree=code_tree, machine='raspberry-pi-4-4gb-ubuntu')
    bad_file = f'{OUTBOX}/{name.format(tree=code_tree[:12])}'
    archive = archive_of({
        good_row: json.dumps({'code_tree': code_tree}).encode(),
        bad_file: contents.replace('{full_tree}', code_tree).encode(),
    })

    with pytest.raises(
        RuntimeError,
        match=f'raspberry-pi-4-4gb-ubuntu sent rows that are not .*{re.escape(bad_file)}',
    ):
        measure_on_raspberry_pi._fetch_rows(
            repository=repository,
            raspberry_pi=raspberry_pi,
            archive=archive,
            outbox_directory=OUTBOX,
            code_tree=code_tree,
        )
    assert not (repository / good_row).exists()
    assert not (repository / bad_file).exists()


@pytest.mark.parametrize(
    'cut_at', [0, 1, 20, -1], ids=['empty', 'one-character', 'part-way', 'all-but-the-brace']
)
def test_fetching_skips_and_names_a_row_file_cut_short(repository, raspberry_pi, capsys, cut_at):
    """A row file a stopped write left part written is skipped, named, and blocks no other row.

    Before, it refused every row the Pi sent, on every push of that tree, until someone deleted
    the file in the Pi's clone (bugs/2026-11-20-ledger-row-writes-are-not-atomic.md). A row file
    that reads but holds another tree is still refused: that check guards what is uploaded.
    """
    code_tree = code_tree_of(repository=repository)
    good_row = row_of(code_tree=code_tree, machine='raspberry-pi-4-4gb-ubuntu')
    cut_row = f'{OUTBOX}/{code_tree[:12]}-raspberry-pi-4-cut-row.json'
    whole = json.dumps({'code_tree': code_tree, 'recording': 'golden.jsonl.gz'})
    archive = archive_of({
        good_row: json.dumps({'code_tree': code_tree}).encode(),
        cut_row: whole[:cut_at].encode(),
    })

    fetched = measure_on_raspberry_pi._fetch_rows(
        repository=repository,
        raspberry_pi=raspberry_pi,
        archive=archive,
        outbox_directory=OUTBOX,
        code_tree=code_tree,
    )

    assert fetched == [good_row]
    assert (repository / good_row).exists()
    assert not (repository / cut_row).exists()
    output = capsys.readouterr().out
    assert f'raspberry-pi-4-4gb-ubuntu: skipped {cut_row}' in output


def test_fetching_refuses_a_file_outside_the_outbox(repository, raspberry_pi):
    """Only the outbox's rows: a file anywhere else is refused."""
    code_tree = code_tree_of(repository=repository)
    outside = f'src/{code_tree[:12]}-raspberry-pi-4-row.json'
    archive = archive_of({outside: json.dumps({'code_tree': code_tree}).encode()})

    with pytest.raises(RuntimeError, match=outside):
        measure_on_raspberry_pi._fetch_rows(
            repository=repository,
            raspberry_pi=raspberry_pi,
            archive=archive,
            outbox_directory=OUTBOX,
            code_tree=code_tree,
        )
    assert not (repository / outside).exists()


def test_a_pi_printing_before_the_script_fails_the_hook_rather_than_passing(
    repository, raspberry_pi, bucket
):
    """A line on standard output before the script's (a ~/.bashrc's) hides the header: fail.

    The script never exits 0 without its header, so its rows could not be read; passing would
    lose them silently.
    """
    chatty = dataclasses.replace(
        raspberry_pi,
        script_runner=(
            'sh',
            '-c',
            'echo "Welcome to the Pi"; exec "$@"',
            'sh',
            *raspberry_pi.script_runner,
        ),
    )

    with pytest.raises(
        RuntimeError,
        match=(
            'raspberry-pi-4-4gb-ubuntu exited 0 without sending its rows: '
            "its output began with 'Welcome"
        ),
    ):
        measure(repository=repository, raspberry_pis=(chatty,))
    assert bucket.objects == {}


@pytest.mark.parametrize(
    ('output', 'expected'),
    [
        (b'measured soon\n', "raspberry-pi-4-4gb-ubuntu sent a malformed header: b'measured soon'"),
        (
            b'measured 0\nnot a tar archive',
            'raspberry-pi-4-4gb-ubuntu sent rows that are not a readable',
        ),
    ],
    ids=['malformed-header', 'unreadable-archive'],
)
def test_an_unreadable_answer_from_the_pi_is_a_copy_failure(
    repository, raspberry_pi, mocker, output, expected
):
    """What the measuring script never sends: reported as the Pi's, never a traceback.

    The Pi runs a script printing that answer in place of the measuring script.
    """
    real_run = measure_on_raspberry_pi._run_on_raspberry_pi
    prints_the_answer = f'printf %s {shlex.quote(output.decode("ascii"))}\n'

    def answer(*, raspberry_pi, script):
        if script == 'true\n':
            return real_run(raspberry_pi=raspberry_pi, script=script)
        return real_run(raspberry_pi=raspberry_pi, script=prints_the_answer)

    mocker.patch.object(measure_on_raspberry_pi, '_run_on_raspberry_pi', answer)
    upload = mocker.spy(performance_store, 'upload_rows')

    with pytest.raises(RuntimeError, match=re.escape(expected)):
        measure(repository=repository, raspberry_pis=(raspberry_pi,))
    assert upload.call_count == 0


def test_the_measurement_holds_neither_the_rows_channel_nor_the_lock(
    repository, raspberry_pi, bucket, key
):
    """Only the script's own shell holds descriptors 3 and 9.

    A measurement child that outlived the script would otherwise keep the hook reading the rows
    channel and keep the lock held until it ended.
    """
    checks_its_descriptors = with_measurement(
        raspberry_pi=raspberry_pi,
        command=(
            'if [ -e /dev/fd/3 ] || [ -e /dev/fd/9 ]; then '
            f'echo "a descriptor leaked"; exit {FAILED_MEASUREMENT_STATUS}; fi; '
            f'{raspberry_pi.measure_command}'
        ),
    )

    exit_code = measure(repository=repository, raspberry_pis=(checks_its_descriptors,))

    assert exit_code == ExitCode.SUCCESS
    assert stored_keys(bucket=bucket) == [key]


def test_a_checkout_moved_during_the_measurement_sends_no_rows(
    repository, raspberry_pi, bucket, capsys
):
    """After measuring, the clone's HEAD must still be the pushed commit, or no rows come back."""
    write(repository=repository, relative_path='src/more.py', text='more\n')
    git(repository=repository, arguments=['commit', '--quiet', '--message', 'more'])
    moves_the_checkout = with_measurement(
        raspberry_pi=raspberry_pi,
        command=f'{raspberry_pi.measure_command}; git checkout --quiet --detach HEAD~1',
    )

    exit_code = measure(repository=repository, raspberry_pis=(moves_the_checkout,))

    captured = capsys.readouterr()
    pushed = git(repository=repository, arguments=['rev-parse', 'HEAD'])
    assert exit_code == measure_on_raspberry_pi.CHECKOUT_MOVED_STATUS
    assert bucket.objects == {}
    assert "raspberry-pi-4-4gb-ubuntu: the clone's HEAD is " in captured.out
    assert f'not the pushed {pushed}' in captured.out
    assert (
        'the checkout on raspberry-pi-4-4gb-ubuntu moved away from the pushed commit'
        in captured.err
    )


def test_a_run_gives_up_on_a_lock_held_too_long_and_measures_nothing(
    repository, raspberry_pi, bucket, tmp_path, capsys
):
    """Another push holding the Pi's lock throughout fails this push, naming the lock.

    It says once that it is waiting, and never measures without the lock.
    """
    measured = tmp_path / 'measured'
    impatient = dataclasses.replace(
        raspberry_pi,
        lock_timeout_seconds=1,
        measure_command=f'touch {shlex.quote(str(measured))}; {raspberry_pi.measure_command}',
    )

    with Path(impatient.lock_file).open('a', encoding='utf-8') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        exit_code = measure(repository=repository, raspberry_pis=(impatient,))

    captured = capsys.readouterr()
    assert exit_code == measure_on_raspberry_pi.LOCK_TIMED_OUT_STATUS
    assert not measured.exists()
    assert bucket.objects == {}
    assert captured.out.count('raspberry-pi-4-4gb-ubuntu: waiting for the lock') == 1
    assert (
        f'raspberry-pi-4-4gb-ubuntu: gave up waiting for the lock {impatient.lock_file}'
        in captured.out
    )
    assert (
        f'another push is measuring on raspberry-pi-4-4gb-ubuntu: gave up waiting for its lock '
        f'{impatient.lock_file} after 1 seconds, and measured nothing'
    ) in captured.err


def test_two_pushes_at_once_take_turns_on_a_pi_and_each_gets_only_its_own_rows(
    repository, raspberry_pi, bucket, tmp_path, capsys
):
    """BUGS.md #273: a second push's run waits for the first's whole run on the same Pi.

    Two repositories (two branches) push different code trees to one stand-in Pi. The first's
    measurement goes on only once the second's run has found the lock taken (the stand-in flock
    marks it), so without the lock the first would give up waiting; each measurement checks the
    clone's HEAD is unchanged across it. Each push gets its own tree's row and nothing else.
    """
    second_repository = tmp_path / 'there'
    git(
        repository=tmp_path, arguments=['clone', '--quiet', str(repository), str(second_repository)]
    )
    write(repository=second_repository, relative_path='src/more.py', text='more\n')
    git(repository=second_repository, arguments=['commit', '--quiet', '--message', 'more'])
    log = shlex.quote(str(tmp_path / 'measurements.log'))
    marker = shlex.quote(str(waiting_marker(tmp_path=tmp_path, name=raspberry_pi.name)))
    taking_turns = with_measurement(
        raspberry_pi=raspberry_pi,
        command=(
            f'head=$(git rev-parse HEAD); echo "begin $head" >> {log}; '
            f'for _ in $(seq {BOTH_AT_ONCE_SECONDS * 10}); do '
            f'[ -e {marker} ] && break; sleep 0.1; done; '
            f'[ -e {marker} ] || {{ echo "hung: the second run never found the lock" >&2; '
            f'exit {FAILED_MEASUREMENT_STATUS}; }}; '
            f'[ "$(git rev-parse HEAD)" = "$head" ] || exit {FAILED_MEASUREMENT_STATUS}; '
            f'{raspberry_pi.measure_command}; echo "end $head" >> {log}'
        ),
    )
    first_exit_codes: list[int] = []
    first = threading.Thread(
        target=lambda: first_exit_codes.append(
            measure(repository=repository, raspberry_pis=(taking_turns,))
        )
    )
    first.start()
    log_path = tmp_path / 'measurements.log'
    wait_until(
        lambda: log_path.exists() and log_path.read_text(encoding='utf-8'),
        what="the first push's measurement to begin",
    )

    second_exit_code = measure(repository=second_repository, raspberry_pis=(taking_turns,))
    first.join()

    first_commit = git(repository=repository, arguments=['rev-parse', 'HEAD'])
    second_commit = git(repository=second_repository, arguments=['rev-parse', 'HEAD'])
    assert log_path.read_text(encoding='utf-8').splitlines() == [
        f'begin {first_commit}',
        f'end {first_commit}',
        f'begin {second_commit}',
        f'end {second_commit}',
    ]
    assert first_exit_codes == [ExitCode.SUCCESS]
    assert second_exit_code == ExitCode.SUCCESS
    first_tree = code_tree_of(repository=repository)
    second_tree = code_tree_of(repository=second_repository)
    assert first_tree != second_tree
    # Each push uploaded its own tree's row and nothing of the other's: one key per tree
    assert stored_keys(bucket=bucket) == sorted([
        key_of(code_tree=first_tree, recording='raspberry-pi-4-4gb-ubuntu'),
        key_of(code_tree=second_tree, recording='raspberry-pi-4-4gb-ubuntu'),
    ])
    assert outbox_files(repository=repository) == []
    assert outbox_files(repository=second_repository) == []
    assert capsys.readouterr().out.count('raspberry-pi-4-4gb-ubuntu: waiting for the lock') == 1


def test_the_hook_measures_on_every_pi_in_the_inventory():
    """The hook's Pis are the inventory's raspberry_pis, by name, address and login."""
    hosts = raspberry_pi_hosts()

    # In the inventory's order: group by group, each group's Pis in natural order (4gb, 8gb,
    # 16gb; tests/test_ansible_raspberry_pis.py checks each group's)
    assert [each.name for each in measure_on_raspberry_pi.RASPBERRY_PIS] == list(hosts)
    for each in measure_on_raspberry_pi.RASPBERRY_PIS:
        variables = hosts[each.name]
        login = f'{variables["ansible_user"]}@{variables["ansible_host"]}'
        assert login in each.script_runner
        assert each.clone_url == f'{login}:{measure_on_raspberry_pi.RASPBERRY_PI_CLONE}'


def test_each_pis_clone_is_the_one_ansible_makes():
    """The script's clone is the playbook's, measured with the commit hook's own session."""
    playbook_path = measure_on_raspberry_pi.PROJECT_ROOT / 'ansible' / 'raspberry_pi_runner.yml'
    playbook = playbook_path.read_text(encoding='utf-8')

    assert f'/{measure_on_raspberry_pi.RASPBERRY_PI_CLONE}"\n' in playbook
    for each in measure_on_raspberry_pi.RASPBERRY_PIS:
        assert each.clone_directory == measure_on_raspberry_pi.RASPBERRY_PI_CLONE
        assert each.measure_command == (
            'uv run --locked --extra dev nox -s measure-staged -- --no-upload'
        )
        # An unreachable Pi fails at once, never waiting at a password prompt
        assert 'BatchMode=yes' in each.script_runner
        # A Pi that drops off mid-run fails the hook rather than hanging it
        assert 'ServerAliveInterval=30' in each.script_runner
        assert 'ServerAliveCountMax=4' in each.script_runner


def test_each_pis_runs_lock_a_file_beside_its_clone_with_flock():
    """One push at a time per Pi (BUGS.md #273), with util-linux's flock, named by the playbook."""
    playbook_path = measure_on_raspberry_pi.PROJECT_ROOT / 'ansible' / 'raspberry_pi_runner.yml'
    playbook = playbook_path.read_text(encoding='utf-8')

    assert '          - util-linux\n' in playbook
    for each in measure_on_raspberry_pi.RASPBERRY_PIS:
        assert each.lock_file == f'{measure_on_raspberry_pi.RASPBERRY_PI_CLONE}.lock'
        assert each.lock_timeout_seconds == measure_on_raspberry_pi.LOCK_TIMEOUT_SECONDS


def test_the_measuring_script_locks_before_the_checkout_and_archives_under_the_lock(
    raspberry_pi,
):
    """The lock is taken before anything touches the clone, and the rows leave in the same run."""
    script = measure_on_raspberry_pi.measure_script(
        raspberry_pi=raspberry_pi,
        commit='c' * 40,
        outbox_directory=OUTBOX,
        code_tree='0123456789ab' + 'd' * 28,
    )

    lock_taken = script.index('flock --nonblock 9')
    assert lock_taken < script.index(f'cd {raspberry_pi.clone_directory}')
    assert script.index(f'cd {raspberry_pi.clone_directory}') < script.index('git checkout')
    assert script.index('git checkout') < script.index('measured_head=$(git rev-parse HEAD)')
    assert script.index('measured_head=') < script.index('tar -cf -')
    # Only the outbox's files of the pushed tree and history rows are listed for the archive
    assert "-name '0123456789ab-*.json' -o -name 'history-*.json'" in script
    assert f'find {OUTBOX} ' in script
    assert '--cached' not in script
    # Nothing in the script lets go of the lock before it exits: the script's shell opens it once
    # and never closes it (only the measurement's subshell goes without it)
    assert script.count('exec 9>>') == 1
    assert 'exec 9>&-' not in script
    assert 'flock --unlock' not in script
    assert 'flock -u' not in script
    assert '\n) 3>&- 9>&-\n' in script


AI_SERVICE_CONTROL_SCRIPT = '/opt/glitchygames/ai/bin/ai-service.sh'


def test_the_measurement_stops_the_ai_after_the_lock(raspberry_pi, stand_in_bin, tmp_path):
    """The local AI models stop once the lock is held and before the clone is touched.

    plans/lucid-circuit-linux.md 8.4: a measurement beside running models gives wrong timings.
    The script's prefix (up to the ``cd`` into the clone) runs in a real shell, with the control
    script's path pointed at a stand-in that records its arguments.
    """
    script = measure_on_raspberry_pi.measure_script(
        raspberry_pi=raspberry_pi,
        commit='c' * 40,
        outbox_directory=OUTBOX,
        code_tree='0123456789ab' + 'd' * 28,
    )

    stop = script.index(f'{AI_SERVICE_CONTROL_SCRIPT} stop || true')
    assert script.index('flock --wait') < stop
    assert stop < script.index(f'cd {raspberry_pi.clone_directory}')
    assert stop < script.index('\n(\n  set -e\n')
    assert f'if [ -x {AI_SERVICE_CONTROL_SCRIPT} ]; then\n' in script

    prefix = script[: script.index(f'cd {raspberry_pi.clone_directory}')]
    recording = tmp_path / 'ai-service-calls'
    stand_in = tmp_path / 'ai-service.sh'
    stand_in.write_text(f'#!/bin/sh\necho "$@" >> {shlex.quote(str(recording))}\n', 'utf-8')
    stand_in.chmod(0o755)
    environment = {**os.environ, 'PATH': f'{stand_in_bin}{os.pathsep}{os.environ["PATH"]}'}

    def run_prefix(*, control_script: Path) -> str:
        completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed bash
            ['bash', '-c', prefix.replace(AI_SERVICE_CONTROL_SCRIPT, str(control_script))],  # ruff: ignore[start-process-with-partial-path] - bash
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert completed.returncode == 0, completed.stderr
        return completed.stderr

    # Without the control script (a Pi without the AI service): nothing is run or logged
    shown = run_prefix(control_script=tmp_path / 'no-such-ai-service.sh')
    assert not recording.exists()
    assert 'stopping the local AI models' not in shown

    # With it: one stop, and the log line
    shown = run_prefix(control_script=stand_in)
    assert recording.read_text('utf-8').splitlines() == ['stop']
    assert 'stopping the local AI models before measuring' in shown

    # A stop that fails never blocks the measurement
    stand_in.write_text('#!/bin/sh\nexit 1\n', 'utf-8')
    run_prefix(control_script=stand_in)


def test_no_git_hook_measures_a_push_on_the_raspberry_pis():
    """It runs by hand only (nox -s measure-on-raspberry-pi), never as a pre-push hook.

    The owner, 2026-11-22, stopped committing replay-ledger rows, which a push that measured on
    the Pis had to commit.
    """
    configuration = (measure_on_raspberry_pi.PROJECT_ROOT / '.pre-commit-config.yaml').read_text(
        encoding='utf-8'
    )

    assert 'entry: uv run --locked --extra dev nox -s measure-on-raspberry-pi' not in configuration
    assert 'id: raspberry-pi-replay-metrics' not in configuration


@pytest.mark.parametrize(
    ('environment', 'expected'),
    [({'PRE_COMMIT_TO_REF': 'abc123'}, 'abc123'), ({}, 'HEAD')],
    ids=['what-the-framework-names', 'by-hand'],
)
def test_main_measures_what_is_being_pushed(mocker, monkeypatch, environment, expected):
    """The framework names the pushed commit; by hand, it is HEAD; every Pi measures it."""
    monkeypatch.delenv('PRE_COMMIT_TO_REF', raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    core = mocker.patch.object(measure_on_raspberry_pi, 'measure_on_raspberry_pis', return_value=0)

    assert measure_on_raspberry_pi.main() == 0

    settings = load_project_settings(project_root=measure_on_raspberry_pi.PROJECT_ROOT)
    assert core.call_args.kwargs['commit_name'] == expected
    assert core.call_args.kwargs['raspberry_pis'] is measure_on_raspberry_pi.RASPBERRY_PIS
    assert core.call_args.kwargs['outbox_directory'] == performance_store.DEFAULT_OUTBOX
    assert core.call_args.kwargs['code_tree_paths'] == settings.code_tree_paths
