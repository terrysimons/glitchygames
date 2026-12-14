"""scripts/measure_staged_replays.py: measure the staged code and upload the rows to the store.

Driven against a real git repository in tmp_path (real staging, real code trees, the engine's
real ``glitchygames unmeasured``); only the replay measurement itself is replaced
(``glitchygames measure``, through the hook's ``glitchygames``), by one that writes the row files
a real measurement would. The pre-commit framework's own part (stashing unstaged changes, then
restoring them; a file the hook stages joining the commit) was proven in a throwaway repository
before the hook was written (plans/2026-10-25-measured-rows-in-the-repository.md); the hook and
its staging are gone (plans/2026-12-12-performance-data-in-s3-3-store.md): rows go to an outbox,
then to the store, whose bucket here is ``RowBucketFake`` and whose account check is replaced
(tests never reach AWS).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml
from scripts import measure_staged_replays, performance_store
from scripts.measure_staged_replays import measure_staged
from scripts.performance_store import (
    ConflictingRowError,
    CredentialsUnavailableError,
    StoreRequestError,
)

from glitchygames.code_tree import staged_code_tree
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import (
    read_row_files,
    read_row_files_recursively,
    write_row_files,
)
from glitchygames.replay.tools import command
from glitchygames.replay.tools.identity import console_script_identity
from glitchygames.replay.tools.measure import ledger_names
from glitchygames.replay.tools.registry import build_command_parser
from glitchygames.replay.tools.settings import load_project_settings
from tests.s3_bucket_fake import RowBucketFake
from tests.stand_in_games import write_stand_in_distribution, write_stand_in_package
from tests.test_code_tree import LEDGER_DIRECTORY, PATHS, git, write
from tests.test_recording_metrics import ledger_row

if TYPE_CHECKING:
    from collections.abc import Callable

    from scripts.performance_store import RowBucket

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# The machine the stand-in rows were measured on (ledger_row's)
MACHINE = ledger_row().machine
# The goldens the stand-in measurement measures (the repository holds a file for each): their
# folders are stand-in console scripts, installed so the engine can tell whose they are, and the
# repository's games
RECORDING_NAMES = ('stand-in-rally', 'stand-in-tower')
# The bundled demos it measures: one stand-in package's, whose entry point is stand-in-rally's
STAND_IN_DEMO_PACKAGES = ('stand_in_rally',)
STAND_IN_DEMO_NAMES = ('rally.jsonl.gz',)
# What the hook measures: those goldens and the stand-in's bundled demo, never an installed
# member's (the repository's [tool.glitchygames] games are the stand-ins alone)
MEASURED_RECORDING_COUNT = len(RECORDING_NAMES) + len(STAND_IN_DEMO_NAMES)
# The repository's root project: its games, and what a code tree holds and where the rows are
# (this repository's, as the hook reads them from the repository it is given)
ROOT_PYPROJECT = (
    '[project]\nname = "stand-in"\n\n[tool.glitchygames]\n'
    f'games = {json.dumps(list(RECORDING_NAMES))}\n'
    f'ledger-directory = {json.dumps(LEDGER_DIRECTORY)}\n'
    f'measured-paths = {json.dumps(list(PATHS.measured))}\n'
    f'unmeasured-paths = {json.dumps(list(PATHS.unmeasured))}\n'
)


@pytest.fixture
def stand_in_games(tmp_path_factory, monkeypatch, mocker) -> None:
    """Install the stand-in console scripts and demo package, on a machine labelled MACHINE.

    One stand-in distribution holds a console script per golden folder (RECORDING_NAMES); the
    stand-in package ``stand_in_rally`` bundles a demo and holds stand-in-rally's entry point.
    The demo lies outside the repository, so it is named by its install name, as a built
    install's is. The engine labels this machine as the stand-in rows do (``ledger_row``'s).
    """
    installed = tmp_path_factory.mktemp('site-packages')
    write_stand_in_distribution(
        directory=installed,
        distribution='stand-in-games',
        console_scripts={
            'stand-in-rally': 'stand_in_rally:main',
            'stand-in-tower': 'stand_in_tower:main',
        },
    )
    write_stand_in_package(
        directory=installed, package='stand_in_rally', demo_names=STAND_IN_DEMO_NAMES
    )
    monkeypatch.syspath_prepend(installed)
    mocker.patch('glitchygames.replay.tools.measure.this_machine', return_value=MACHINE)


@pytest.fixture
def repository(tmp_path: Path, stand_in_games, monkeypatch) -> Path:
    """Return a repository with one commit of engine code, its goldens' games installed.

    Every ``GIT_*`` variable of the surrounding run is cleared first (a hook's run exports them,
    and ``GIT_INDEX_FILE`` changes which index the hook's code tree is made from).

    Returns:
        Its directory.

    """
    for name in [name for name in os.environ if name.startswith('GIT_')]:
        monkeypatch.delenv(name)
    git(repository=tmp_path, arguments=['init', '--quiet'])
    write(repository=tmp_path, relative_path='pyproject.toml', text=ROOT_PYPROJECT)
    write(repository=tmp_path, relative_path='src/glitchygames/game.py', text='speed = 1\n')
    for name in RECORDING_NAMES:
        write(
            repository=tmp_path,
            relative_path=f'tests/fixtures/replays/{name}/golden.jsonl.gz',
            text='recording\n',
        )
    git(repository=tmp_path, arguments=['commit', '--quiet', '-m', 'First'])
    return tmp_path


@pytest.fixture
def store(tmp_path_factory, monkeypatch, mocker):
    """Return the store's stand-ins: the bucket fake, the two directories, the account check.

    The target is set to made-up values; the account check (an STS request) is replaced, so no
    test reaches AWS. This machine's platform is the stand-in rows' (the row key names it).
    The directories lie outside the repository (a measured path would count them untracked).

    Returns:
        A ``StoreStandIns``.

    """
    monkeypatch.setenv(performance_store.ACCOUNT_VARIABLE, '123456789012')
    monkeypatch.setenv(performance_store.BUCKET_VARIABLE, 'stand-in-bucket')
    mocker.patch.object(performance_store, 'check_account')
    mocker.patch.object(
        performance_store.processing,
        'machine_description',
        return_value=ledger_row().run.machine,
    )
    root = tmp_path_factory.mktemp('store')
    return StoreStandIns(
        outbox=root / 'performance-outbox', known=root / 'performance-rows', bucket=RowBucketFake()
    )


class StoreStandIns:
    """The directories and the bucket of one test."""

    def __init__(self, *, outbox: Path, known: Path, bucket: RowBucketFake) -> None:
        """Hold the outbox, the known (mirror) directory and the bucket fake."""
        self.outbox = outbox
        self.known = known
        self.bucket = bucket

    def opener(self) -> Callable[[], RowBucket]:
        """Return an opener of the bucket fake.

        Returns:
            A callable returning it.

        """
        return lambda: self.bucket


def stand_in_measurement(
    mocker,
    *,
    repository: Path,
    outcome: ExitCode = ExitCode.SUCCESS,
    history_recording: str | None = None,
    fail_after: int | None = None,
):
    """Replace the replay measurement by one writing a row for the code tree it is given.

    The rows go to the command's ``--rows-directory``; a recording held there or in
    ``--known-rows-directory`` (read at any depth) is skipped, as the real one does, and the
    known directory must exist (the engine refuses a missing one). ``history_recording`` also
    writes a history row (a run the recording held, no code tree). The measurement fails
    (``outcome``) after writing ``fail_after`` recordings when that is given. Every other
    ``glitchygames`` subcommand (``unmeasured``) is the engine's own.

    Returns:
        A mock whose calls are the measurements.

    """
    measurements = mocker.MagicMock()

    def glitchygames(*, arguments: list[str]) -> int:
        if arguments[0] != 'measure':
            return command.main(arguments)
        measurements(arguments=arguments)
        return stand_in_measure(arguments=arguments)

    def stand_in_measure(*, arguments: list[str]) -> ExitCode:
        tree = arguments[arguments.index('--code-tree') + 1]
        outbox = Path(arguments[arguments.index('--rows-directory') + 1])
        known = Path(arguments[arguments.index('--known-rows-directory') + 1])
        assert known.is_dir()
        held = {
            row.recording
            for row in [
                *read_row_files(directory=outbox),
                *read_row_files_recursively(directory=known),
            ]
            if row.code_tree == tree
        }
        written = 0
        settings = load_project_settings(project_root=repository)
        recordings = [
            recording
            for console_script in RECORDING_NAMES
            for recording in ledger_names(
                identity=console_script_identity(console_script=console_script),
                settings=settings,
                project_root=repository,
            )
        ]
        for recording in recordings:
            if recording in held:
                continue
            if fail_after is not None and written == fail_after:
                return outcome
            row = ledger_row(
                recording=recording, measured_at=f'2026-10-25T12:00:0{written}+00:00'
            ).model_copy(update={'code_tree': tree})
            write_row_files(rows=[row], directory=outbox)
            written += 1
            if history_recording is not None and written == 1:
                history = ledger_row(
                    recording=history_recording, measured_at='2026-10-20T09:00:00+00:00'
                )
                write_row_files(rows=[history], directory=outbox)
        return outcome

    mocker.patch.object(measure_staged_replays, 'glitchygames', side_effect=glitchygames)
    return measurements


def outbox_files(*, store: StoreStandIns) -> list[str]:
    """Return the names of the row files waiting in the outbox.

    Returns:
        The names, sorted.

    """
    if not store.outbox.is_dir():
        return []
    return sorted(path.name for path in store.outbox.glob('*.json'))


def run_measuring(*, repository: Path, store: StoreStandIns, upload: bool = True) -> int:
    """Run the measuring step on the repository, uploading into the bucket fake.

    Returns:
        Its exit code.

    """
    return measure_staged(
        repository=repository,
        outbox=store.outbox,
        known_rows_directory=store.known,
        upload=upload,
        bucket_opener=store.opener(),
    )


def known_directory(*, repository: Path, store: StoreStandIns) -> Path:
    """Return the directory ``measure`` is given as known: this machine's prefix in the mirror.

    Returns:
        ``<mirror root>/<this machine's prefix for the staged code tree>``.

    """
    paths = load_project_settings(project_root=repository).code_tree_paths
    code_tree = staged_code_tree(repository=repository, paths=paths)
    prefix = performance_store.this_machine_prefix(code_tree=code_tree)
    return store.known / prefix.rstrip('/')


def change_code(*, repository: Path, speed: int) -> None:
    """Change the measured code (a new code tree, so recordings need measuring)."""
    write(
        repository=repository, relative_path='src/glitchygames/game.py', text=f'speed = {speed}\n'
    )


def test_measure_staged_uploads_its_rows_and_stages_nothing(mocker, repository, store):
    """The rows go to the bucket and the outbox empties; the index is untouched."""
    measure = stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=2)
    index_before = git(repository=repository, arguments=['diff', '--cached', '--name-only'])

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    measure.assert_called_once()
    assert git(repository=repository, arguments=['diff', '--cached', '--name-only']) == index_before
    assert index_before == 'src/glitchygames/game.py'
    assert len(store.bucket.objects) == MEASURED_RECORDING_COUNT
    assert all(key.startswith(performance_store.ROWS_PREFIX) for key in store.bucket.objects)
    assert outbox_files(store=store) == []


def test_the_measurement_gets_the_outbox_and_a_known_directory_apart_from_it(
    mocker, repository, store
):
    """The known directory exists (the engine refuses a missing one) and holds no outbox."""
    measure = stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=3)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    arguments = measure.call_args.kwargs['arguments']
    assert arguments[arguments.index('--rows-directory') + 1] == str(store.outbox)
    known = known_directory(repository=repository, store=store)
    assert arguments[arguments.index('--known-rows-directory') + 1] == str(known)
    assert '--allow-dirty' in arguments
    assert '--pending' not in arguments
    assert known.is_dir()
    assert store.known in known.parents
    assert store.outbox.resolve() not in known.resolve().parents
    assert known.resolve() not in store.outbox.resolve().parents


@pytest.mark.parametrize('skipped', [True, False], ids=['not-logged-in', 'empty-prefix'])
def test_a_skipped_or_empty_sync_still_measures(mocker, repository, store, capsys, skipped):
    """Not logged in, or nothing stored yet: the known directory is empty and measure runs."""
    measure = stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=4)
    # The sync's open fails when logged out; the upload then opens the bucket as usual
    opener = mocker.Mock(
        side_effect=[CredentialsUnavailableError('not logged in'), store.bucket]
        if skipped
        else [store.bucket, store.bucket]
    )

    exit_code = measure_staged(
        repository=repository,
        outbox=store.outbox,
        known_rows_directory=store.known,
        upload=True,
        bucket_opener=opener,
    )

    assert exit_code == ExitCode.SUCCESS
    measure.assert_called_once()
    assert list(known_directory(repository=repository, store=store).iterdir()) == []
    assert ('the store was not synced' in capsys.readouterr().err) is skipped
    assert len(store.bucket.objects) == MEASURED_RECORDING_COUNT


def test_the_sync_reads_nothing_the_write_role_cannot(mocker, repository, store, capsys):
    """The placements manifest is behind a 403, as for the write role: the sync still succeeds.

    Every request the run makes names a key or prefix under ``replay-rows/``.
    """
    stand_in_measurement(mocker, repository=repository)
    store.bucket.denied_prefixes = ('history/',)
    store.bucket.objects[performance_store.PLACEMENTS_KEY] = b'{}\n'
    change_code(repository=repository, speed=21)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    assert 'the store was not synced' not in capsys.readouterr().err
    asked = [
        str(arguments.get('key', arguments.get('prefix'))) for _, arguments in store.bucket.calls
    ]
    assert all(each.startswith(performance_store.SYNC_PREFIX) for each in asked), asked
    assert not (store.known / performance_store.PLACEMENTS_KEY).exists()


def test_a_tree_already_in_the_bucket_is_not_measured_again(mocker, repository, store):
    """The bucket holds a row for every recording of the tree on this machine: sync, no measure."""
    stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=5)
    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS
    measure = stand_in_measurement(mocker, repository=repository)
    held_keys = sorted(store.bucket.objects)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    measure.assert_not_called()
    assert sorted(store.bucket.objects) == held_keys
    known = known_directory(repository=repository, store=store)
    assert len(read_row_files_recursively(directory=known)) == MEASURED_RECORDING_COUNT


def test_a_failed_upload_leaves_the_outbox_and_names_performance_upload(
    mocker, repository, store, capsys
):
    """Offline or logged out at the end of a long measurement: nothing is lost.

    The rows stay in the outbox, the message names the session that uploads them later, and the
    exit status is non-zero.
    """
    stand_in_measurement(mocker, repository=repository)
    mocker.patch.object(
        performance_store,
        'check_account',
        side_effect=CredentialsUnavailableError('the profile credentials could not be used'),
    )
    change_code(repository=repository, speed=6)

    exit_code = run_measuring(repository=repository, store=store)

    assert exit_code != ExitCode.SUCCESS
    assert len(outbox_files(store=store)) == MEASURED_RECORDING_COUNT
    assert 'nox -s performance-upload' in capsys.readouterr().err
    assert store.bucket.objects == {}


def test_the_upload_reports_through_the_stores_shared_path(mocker, repository, store, capsys):
    """One upload-and-report path for every uploader: labelled ``measure-staged``, PROFILE."""
    stand_in_measurement(mocker, repository=repository)
    shared = mocker.spy(performance_store, 'upload_and_report')
    change_code(repository=repository, speed=19)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    shared.assert_called_once()
    assert shared.call_args.kwargs['label'] == 'measure-staged'
    assert shared.call_args.kwargs['outbox'] == store.outbox
    assert shared.call_args.kwargs['credentials'] == performance_store.CredentialSource.PROFILE
    assert capsys.readouterr().out.endswith(
        f'measure-staged: uploaded {MEASURED_RECORDING_COUNT}, already there 0, refused 0\n'
    )


def test_a_different_row_under_a_key_fails_the_run_as_unusable_input(
    mocker, repository, store, capsys
):
    """A conflict is not a retry case: the file stays, and the run exits UNUSABLE_INPUT."""
    stand_in_measurement(mocker, repository=repository)
    mocker.patch.object(
        store.bucket, 'put_if_absent', side_effect=ConflictingRowError('k: never replaced')
    )
    change_code(repository=repository, speed=20)

    assert run_measuring(repository=repository, store=store) == ExitCode.UNUSABLE_INPUT

    assert len(outbox_files(store=store)) == MEASURED_RECORDING_COUNT
    assert 'never replaced' in capsys.readouterr().err


def test_an_offline_upload_leaves_the_outbox_too(mocker, repository, store, capsys):
    """A request failing mid-upload keeps every file not fully confirmed."""
    stand_in_measurement(mocker, repository=repository)
    mocker.patch.object(
        store.bucket,
        'put_if_absent',
        side_effect=StoreRequestError(
            operation='put', subject='key', reason='EndpointConnectionError'
        ),
    )
    change_code(repository=repository, speed=7)

    assert run_measuring(repository=repository, store=store) != ExitCode.SUCCESS

    assert len(outbox_files(store=store)) == MEASURED_RECORDING_COUNT
    assert 'nox -s performance-upload' in capsys.readouterr().err


def test_a_refused_row_file_stays_in_the_outbox_and_fails_the_run(
    mocker, repository, store, capsys
):
    """A file the store refuses (no rows in it) stays; the run exits non-zero and says how."""
    stand_in_measurement(mocker, repository=repository)
    store.outbox.mkdir(parents=True)
    (store.outbox / 'stray.json').write_text('', encoding='utf-8')
    change_code(repository=repository, speed=18)

    assert run_measuring(repository=repository, store=store) == ExitCode.UNUSABLE_INPUT

    assert outbox_files(store=store) == ['stray.json']
    error = capsys.readouterr().err
    assert 'stray.json' in error
    assert 'nox -s performance-upload' in error
    assert len(store.bucket.objects) == MEASURED_RECORDING_COUNT


def test_an_unreadable_row_outside_this_machines_prefix_does_not_fail_the_run(
    mocker, repository, store
):
    """The mirror holds other trees and machines: only this prefix is read by ``measure``."""
    measure = stand_in_measurement(mocker, repository=repository)
    stray = (
        store.known / 'replay-rows' / 'v1' / 'linux-arm64' / 'other-machine' / 'a' / 'b' / '1.json'
    )
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b'\xff\xfe not text')
    change_code(repository=repository, speed=19)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    measure.assert_called_once()
    assert len(store.bucket.objects) == MEASURED_RECORDING_COUNT


def test_rows_an_earlier_run_left_upload_when_measure_refuses_its_options(
    mocker, repository, store
):
    """``glitchygames measure`` itself refusing (``OPTIONS_REFUSED``) is not the untracked refusal.

    The outbox holds an earlier run's row: it still goes to the store.
    """
    stand_in_measurement(
        mocker, repository=repository, outcome=ExitCode.OPTIONS_REFUSED, fail_after=0
    )
    write_row_files(rows=[ledger_row(recording='older/run.jsonl.gz')], directory=store.outbox)
    change_code(repository=repository, speed=20)

    assert run_measuring(repository=repository, store=store) == ExitCode.OPTIONS_REFUSED

    assert len(store.bucket.objects) == 1
    assert outbox_files(store=store) == []


def test_rows_kept_after_a_failed_measurement_are_not_said_to_stay_when_uploaded(
    mocker, repository, store, capsys
):
    """The failure message is true once the upload then succeeds: the outbox is empty."""
    stand_in_measurement(
        mocker, repository=repository, outcome=ExitCode.INTERNAL_ERROR, fail_after=1
    )
    change_code(repository=repository, speed=21)

    assert run_measuring(repository=repository, store=store) == ExitCode.INTERNAL_ERROR

    assert outbox_files(store=store) == []
    assert 'stay in the outbox' not in capsys.readouterr().err


def test_a_key_that_cannot_be_mirrored_refuses_the_run_by_name(mocker, repository, store, capsys):
    """A bucket key leaving the mirror: a named refusal before measuring, not a traceback."""
    measure = stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=22)
    paths = load_project_settings(project_root=repository).code_tree_paths
    prefix = performance_store.this_machine_prefix(
        code_tree=staged_code_tree(repository=repository, paths=paths)
    )
    store.bucket.objects[f'{prefix}../../../escape.json'] = b'{}'

    assert run_measuring(repository=repository, store=store) == ExitCode.UNUSABLE_INPUT

    measure.assert_not_called()
    error = capsys.readouterr().err
    assert 'would leave the destination' in error


def test_a_machine_with_no_store_prefix_refuses_the_run_by_name(mocker, repository, store, capsys):
    """A platform string naming no architecture: refused before measuring, not a traceback."""
    measure = stand_in_measurement(mocker, repository=repository)
    mocker.patch.object(performance_store.processing, 'machine_description', return_value='nowhere')
    change_code(repository=repository, speed=23)

    assert run_measuring(repository=repository, store=store) == ExitCode.UNUSABLE_INPUT

    measure.assert_not_called()
    assert 'no store prefix' in capsys.readouterr().err


def test_no_upload_measures_into_the_outbox_only(mocker, repository, store, monkeypatch):
    """The Pi clone's run: no bucket opened, no target needed, the rows wait in the outbox."""
    measure = stand_in_measurement(mocker, repository=repository)
    opener = mocker.Mock()
    monkeypatch.delenv(performance_store.ACCOUNT_VARIABLE, raising=False)
    change_code(repository=repository, speed=8)

    exit_code = measure_staged(
        repository=repository,
        outbox=store.outbox,
        known_rows_directory=store.known,
        upload=False,
        bucket_opener=opener,
    )

    assert exit_code == ExitCode.SUCCESS
    measure.assert_called_once()
    opener.assert_not_called()
    assert len(outbox_files(store=store)) == MEASURED_RECORDING_COUNT


def test_a_missing_target_setting_fails_before_measuring_and_names_it(
    mocker, repository, store, monkeypatch, capsys
):
    """An upload with no account setting stops at once, naming the variable."""
    measure = stand_in_measurement(mocker, repository=repository)
    monkeypatch.delenv(performance_store.BUCKET_VARIABLE)
    change_code(repository=repository, speed=9)

    assert run_measuring(repository=repository, store=store) == ExitCode.OPTIONS_REFUSED

    measure.assert_not_called()
    assert performance_store.BUCKET_VARIABLE in capsys.readouterr().err


def test_without_a_bucket_opener_the_store_opens_with_profile_credentials(
    mocker, repository, store
):
    """None opens the real bucket (here a spy returning the fake) with the PROFILE source."""
    stand_in_measurement(mocker, repository=repository)
    opened = mocker.patch.object(performance_store, 'open_bucket', return_value=store.bucket)
    change_code(repository=repository, speed=10)

    exit_code = measure_staged(
        repository=repository,
        outbox=store.outbox,
        known_rows_directory=store.known,
        upload=True,
    )

    assert exit_code == ExitCode.SUCCESS
    assert opened.call_args.kwargs['credentials'] == performance_store.CredentialSource.PROFILE


def test_history_rows_the_measurement_wrote_are_uploaded_with_the_rest(mocker, repository, store):
    """A run a recording held, written as a history row, goes to the store too."""
    stand_in_measurement(mocker, repository=repository, history_recording='older/run.jsonl.gz')
    change_code(repository=repository, speed=11)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    keys = list(store.bucket.objects)
    assert len(keys) == MEASURED_RECORDING_COUNT + 1
    assert sum('/history/' in key for key in keys) == 1


def test_code_that_arrived_without_a_commit_is_measured_by_the_next_run(mocker, repository, store):
    """After updating a branch from main, nothing measured HEAD's tree here: it is measured."""
    measure = stand_in_measurement(mocker, repository=repository)
    write(repository=repository, relative_path='README.md', text='# notes\n')

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    measure.assert_called_once()


def test_a_retry_measures_the_recordings_a_failed_attempt_left_and_uploads_everything(
    mocker, repository, store
):
    """The first attempt writes one recording's row (and a history row) then fails.

    Those rows are valid measurements: uploaded at once, with the failure's exit code. The retry
    measures only the recording that failed.
    """
    stand_in_measurement(
        mocker,
        repository=repository,
        outcome=ExitCode.INTERNAL_ERROR,
        history_recording='older/run.jsonl.gz',
        fail_after=1,
    )
    change_code(repository=repository, speed=12)
    assert run_measuring(repository=repository, store=store) == ExitCode.INTERNAL_ERROR
    assert len(store.bucket.objects) == 2

    measure = stand_in_measurement(mocker, repository=repository)
    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    measure.assert_called_once()
    assert len(store.bucket.objects) == MEASURED_RECORDING_COUNT + 1


def test_rows_left_in_the_outbox_are_uploaded_by_the_next_run_without_measuring(
    mocker, repository, store
):
    """A failed upload, then a good one: the same rows go up and nothing is measured again."""
    stand_in_measurement(mocker, repository=repository)
    check = mocker.patch.object(
        performance_store, 'check_account', side_effect=CredentialsUnavailableError('out')
    )
    change_code(repository=repository, speed=13)
    assert run_measuring(repository=repository, store=store) != ExitCode.SUCCESS
    check.side_effect = None
    measure = stand_in_measurement(mocker, repository=repository)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    measure.assert_not_called()
    assert len(store.bucket.objects) == MEASURED_RECORDING_COUNT
    assert outbox_files(store=store) == []


def test_untracked_files_under_the_measured_paths_refuse_the_run(mocker, repository, store, capsys):
    """An untracked module would be measured though never committed."""
    measure = stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=14)
    (repository / 'src' / 'glitchygames' / 'new_module.py').write_text('x = 1\n', encoding='utf-8')

    assert run_measuring(repository=repository, store=store) == ExitCode.OPTIONS_REFUSED

    measure.assert_not_called()
    assert 'src/glitchygames/new_module.py' in capsys.readouterr().err
    assert store.bucket.objects == {}


def test_an_untracked_member_test_does_not_refuse_the_run(mocker, repository, store):
    """A member's tests are not measured, so an untracked one is not under the measured paths."""
    stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=15)
    member_test = repository / 'src' / 'games' / 'a-game' / 'tests' / 'test_new.py'
    member_test.parent.mkdir(parents=True)
    member_test.write_text('def test_new():\n    pass\n', encoding='utf-8')

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS


def test_an_untracked_member_recording_refuses_the_run(mocker, repository, store, capsys):
    """A member's recordings are measured: an untracked one would be measured unstaged."""
    measure = stand_in_measurement(mocker, repository=repository)
    change_code(repository=repository, speed=16)
    recording = repository / 'src/games/a-game/tests/fixtures/replays/golden.jsonl.gz'
    recording.parent.mkdir(parents=True)
    recording.write_text('recording\n', encoding='utf-8')

    assert run_measuring(repository=repository, store=store) == ExitCode.OPTIONS_REFUSED

    measure.assert_not_called()
    assert 'src/games/a-game/tests/fixtures/replays/golden.jsonl.gz' in capsys.readouterr().err


def test_the_outbox_and_the_mirror_are_ignored_by_git():
    """``.cache`` is already ignored: the outbox and the mirror never show as untracked."""
    root = measure_staged_replays.PROJECT_ROOT
    for relative in (performance_store.DEFAULT_OUTBOX, performance_store.DEFAULT_MIRROR):
        ignored = git(repository=root, arguments=['check-ignore', '--quiet', f'{relative}/a.json'])
        assert not ignored


def test_no_git_hook_measures_a_commit_into_the_repository():
    """It runs by hand only: no commit carries replay-ledger rows (the owner, 2026-11-22).

    The rows live in S3. No hook may run this session. The commit stage holds only the
    large-file check (the owner, 2026-12-10).
    """
    configuration = (measure_staged_replays.PROJECT_ROOT / '.pre-commit-config.yaml').read_text(
        encoding='utf-8'
    )
    commit_hooks = [
        hook['id']
        for repository in yaml.safe_load(configuration)['repos']
        for hook in repository['hooks']
        if 'pre-commit' in hook.get('stages', [])
    ]

    assert 'entry: uv run --locked --extra dev nox -s measure-staged' not in configuration
    assert 'id: replay-metrics' not in configuration
    assert commit_hooks == ['check-added-large-files']


@pytest.mark.parametrize(
    ('arguments', 'upload'), [([], True), (['--no-upload'], False)], ids=['default', 'no-upload']
)
def test_main_measures_this_repository_into_its_outbox_and_mirror(mocker, arguments, upload):
    """main() runs the step here: the outbox and the mirror under .cache, --no-upload honored."""
    core = mocker.patch.object(measure_staged_replays, 'measure_staged', return_value=0)
    root = measure_staged_replays.PROJECT_ROOT

    assert measure_staged_replays.main(arguments) == 0

    core.assert_called_once_with(
        repository=root,
        outbox=root / '.cache' / 'performance-outbox',
        known_rows_directory=root / '.cache' / 'performance-rows',
        upload=upload,
    )


def test_installing_the_hooks_installs_the_commit_and_pre_push_stages():
    """pre-commit install sets up the commit's large-file check and the pre-push checks.

    Pre-push alone from 2026-11-22 (no measuring hook) until the large-file check (the owner,
    2026-12-10). direnv runs it when either shim is missing: a fresh clone, or one from before
    the commit stage came back.
    """
    root = measure_staged_replays.PROJECT_ROOT
    configuration = (root / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    environment = (root / '.envrc').read_text(encoding='utf-8')

    assert 'default_install_hook_types: [pre-commit, pre-push]' in configuration
    assert 'pre-commit install' in environment
    assert '! -x "$hooks_directory/pre-push"' in environment
    assert '! -x "$hooks_directory/pre-commit"' in environment


def test_an_unmeasured_listing_that_fails_measures_so_the_failure_is_said(
    mocker, repository, store, capsys
):
    """``glitchygames unmeasured`` refusing (a game not installed): measuring runs, and says."""
    measure = stand_in_measurement(mocker, repository=repository)
    pyproject = repository / 'pyproject.toml'
    pyproject.write_text(
        pyproject.read_text(encoding='utf-8').replace(
            'games = [', 'games = ["glitchygames-no-such-game", '
        ),
        encoding='utf-8',
    )
    change_code(repository=repository, speed=17)

    assert run_measuring(repository=repository, store=store) == ExitCode.SUCCESS

    measure.assert_called_once()
    assert 'glitchygames-no-such-game' in capsys.readouterr().err


def test_the_command_lines_are_the_engines_own(tmp_path):
    """The two command lines, from their builders, read as meant by the real parser."""
    parser = build_command_parser()
    outbox = tmp_path / 'outbox'
    known = tmp_path / 'known'
    tree = '0123456789abcdef0123456789abcdef01234567'

    listing = parser.parse_args(
        measure_staged_replays.unmeasured_arguments(
            repository=tmp_path, outbox=outbox, known_rows_directory=known, code_tree=tree
        )
    )
    measuring = parser.parse_args(
        measure_staged_replays.measure_arguments(
            repository=tmp_path, outbox=outbox, known_rows_directory=known, code_tree=tree
        )
    )

    assert (listing.tool, listing.code_tree, listing.rows_directory) == (
        'unmeasured',
        tree,
        str(outbox),
    )
    assert listing.known_rows_directory == str(known)
    assert listing.project_root == tmp_path
    assert (measuring.tool, measuring.measure, measuring.code_tree) == ('measure', [], tree)
    assert measuring.allow_dirty
    assert not measuring.skip_dirty
    assert not measuring.force
    assert measuring.rows_directory == str(outbox)
    assert measuring.known_rows_directory == str(known)
    assert measuring.pending is None
    assert measuring.project_root == tmp_path
    assert measuring.game is None


def test_glitchygames_runs_the_command_in_this_process(mocker):
    """The wrapper hands the command line to the engine's command ``main``, returning its status."""
    run = mocker.patch.object(command, 'main', return_value=ExitCode.OPTIONS_REFUSED)

    assert measure_staged_replays.glitchygames(arguments=['unmeasured']) == ExitCode.OPTIONS_REFUSED

    run.assert_called_once_with(['unmeasured'])
