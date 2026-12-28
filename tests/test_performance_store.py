"""The performance store (scripts/performance_store.py): the S3 key of each measured row.

Plan: plans/2026-12-12-performance-data-in-s3-3-store.md. The key is
``replay-rows/v1/<platform>/<machine slug>/<code tree>/<recording slug>/<timestamp>.json``.
"""

from __future__ import annotations

import hashlib
import io
import os
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import boto3
import pytest
from botocore.exceptions import (
    ClientError,
    EndpointConnectionError,
    LoginRefreshRequired,
    NoCredentialsError,
    ProfileNotFound,
    UnknownCredentialError,
)
from scripts import performance_store
from scripts.performance_store import (
    ACCESS_DENIED_STATUS,
    ACCOUNT_VARIABLE,
    BUCKET_VARIABLE,
    HISTORY_TREE,
    PLACEMENTS_KEY,
    ROWS_PREFIX,
    SYNC_PREFIX,
    UPLOAD_SESSION_COMMAND,
    ConflictingRowError,
    CredentialSource,
    CredentialsUnavailableError,
    MissingRowError,
    MissingTargetSettingError,
    ResponseDetails,
    RowKeyParts,
    StoreRequestError,
    StoreTarget,
    UnkeyableRowError,
    WrongAccountError,
    check_account,
    machine_prefix,
    main,
    open_bucket,
    parse_row_key,
    platform_slug,
    prefix_directory,
    row_key,
    sync_down,
    target,
    this_machine_prefix,
    upload_and_report,
    upload_rows,
)

from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import ledger_text, write_row_files
from glitchygames.replay.tools.settings import load_project_settings
from tests.ledger_repositories import git
from tests.s3_bucket_fake import LIST_PAGE_SIZE, RowBucketFake
from tests.test_recording_metrics import ledger_row

if TYPE_CHECKING:
    from unittest.mock import Mock

    from pytest_mock import MockerFixture

    from glitchygames.machine_state import MachineState
    from glitchygames.recording_metrics import LedgerRow

MAC_PLATFORM = 'macOS-27.2.1-arm64-arm-64bit-Mach-O'
PI_PLATFORM = 'Linux-7.3.0-1004-raspi-aarch64-with-glibc2.42'
CODE_TREE = 'a' * 40
RECORDING = 'src/games/paddleslap/tests/fixtures/replays/golden.jsonl.gz'
RECORDING_SLUG = 'src-games-paddleslap-tests-fixtures-replays-golden'
MEASURED_AT = '2026-10-23T20:00:00+00:00'
MEASURED_DIGITS = '202610232000000000'


def row_on(*, platform: str, cpu_model: str, code_tree: str | None) -> LedgerRow:
    """Return a row measured on the given platform and CPU.

    Returns:
        The row.

    """
    row = ledger_row(recording=RECORDING, measured_at=MEASURED_AT)
    machine_state: MachineState | None = row.run.machine_state
    assert machine_state is not None
    run = row.run.model_copy(
        update={
            'machine': platform,
            'machine_state': machine_state.model_copy(update={'cpu_model': cpu_model}),
        }
    )
    return row.model_copy(update={'run': run, 'code_tree': code_tree})


def mac_row(*, code_tree: str | None = CODE_TREE) -> LedgerRow:
    """Return a row measured on the Mac.

    Returns:
        The row.

    """
    return row_on(platform=MAC_PLATFORM, cpu_model='Apple M4 Max', code_tree=code_tree)


def pi_row(*, code_tree: str | None = CODE_TREE) -> LedgerRow:
    """Return a row measured on the Raspberry Pi 5.

    Returns:
        The row.

    """
    return row_on(
        platform=PI_PLATFORM, cpu_model='Raspberry Pi 5 Model B Rev 1.1', code_tree=code_tree
    )


def test_a_macs_row_key():
    """A macs row key."""
    assert row_key(row=mac_row()) == (
        f'replay-rows/v1/macos-arm64/apple-m4-max/{CODE_TREE}/{RECORDING_SLUG}/'
        f'{MEASURED_DIGITS}.json'
    )


def test_a_raspberry_pis_row_key():
    """A raspberry pis row key."""
    assert row_key(row=pi_row()) == (
        f'replay-rows/v1/linux-aarch64/raspberry-pi-5-model-b-rev-1-1/{CODE_TREE}/'
        f'{RECORDING_SLUG}/{MEASURED_DIGITS}.json'
    )


@pytest.mark.parametrize(
    ('row', 'platform', 'machine_slug', 'code_tree'),
    [
        (mac_row(), 'macos-arm64', 'apple-m4-max', CODE_TREE),
        (pi_row(), 'linux-aarch64', 'raspberry-pi-5-model-b-rev-1-1', CODE_TREE),
        (mac_row(code_tree=None), 'macos-arm64', 'apple-m4-max', HISTORY_TREE),
    ],
)
def test_a_row_key_round_trips_its_fields(row, platform, machine_slug, code_tree):
    """A row key round trips its fields."""
    parts = parse_row_key(key=row_key(row=row))
    assert parts == RowKeyParts(
        platform=platform,
        machine_slug=machine_slug,
        code_tree=code_tree,
        recording_slug=RECORDING_SLUG,
        timestamp=MEASURED_DIGITS,
    )


MALFORMED_CODE_TREES = ['', 'A' * 40, 'a' * 39, 'b' * 64, 'g' * 40, 'a/b', 'HISTORY']


@pytest.mark.parametrize('code_tree', MALFORMED_CODE_TREES)
def test_a_row_of_a_malformed_code_tree_is_refused(code_tree: str) -> None:
    """A tree ``parse_row_key`` would refuse is never written: the bucket is write-once."""
    with pytest.raises(UnkeyableRowError, match='code tree'):
        row_key(row=mac_row(code_tree=code_tree))


@pytest.mark.parametrize('code_tree', MALFORMED_CODE_TREES)
def test_a_prefix_of_a_malformed_code_tree_is_refused(code_tree: str) -> None:
    """``this_machine_prefix`` shares the rule, so a sync never asks for a prefix no row has."""
    with pytest.raises(UnkeyableRowError, match='code tree'):
        machine_prefix(platform='macos-arm64', machine_slug='apple-m4-max', code_tree=code_tree)


@pytest.mark.parametrize('code_tree', [CODE_TREE, 'c0ffee' * 6 + 'c0ff', None])
@pytest.mark.parametrize('make_row', [mac_row, pi_row])
def test_every_key_row_key_makes_parses_back(make_row, code_tree: str | None) -> None:
    """The invariant: ``parse_row_key(row_key(row))`` never raises for a row ``row_key`` takes."""
    row = make_row(code_tree=code_tree)
    parts = parse_row_key(key=row_key(row=row))
    assert parts.code_tree == (HISTORY_TREE if code_tree is None else code_tree)


def test_a_row_without_a_code_tree_is_keyed_under_history():
    """A row without a code tree is keyed under history."""
    assert row_key(row=mac_row(code_tree=None)).startswith(
        f'{ROWS_PREFIX}macos-arm64/apple-m4-max/{HISTORY_TREE}/'
    )


def test_a_machine_without_an_architecture_is_refused_by_name():
    """A machine without an architecture is refused by name."""
    with pytest.raises(UnkeyableRowError, match=r'Windows-11'):
        platform_slug(machine='Windows-11-10.0.26100-SP0')


def test_a_machine_prefix_ends_in_a_slash():
    """A machine prefix ends in a slash."""
    prefix = machine_prefix(
        platform='macos-arm64', machine_slug='apple-m4-max', code_tree=CODE_TREE
    )
    assert prefix == f'replay-rows/v1/macos-arm64/apple-m4-max/{CODE_TREE}/'


def test_a_key_outside_the_rows_prefix_is_refused():
    """A key outside the rows prefix is refused."""
    with pytest.raises(UnkeyableRowError, match=r'elsewhere/x\.json'):
        parse_row_key(key='elsewhere/x.json')


@pytest.mark.parametrize(
    ('row', 'cpu_model', 'platform'),
    [
        (mac_row(), 'Apple M4 Max', MAC_PLATFORM),
        (pi_row(), 'Raspberry Pi 5 Model B Rev 1.1', PI_PLATFORM),
    ],
)
def test_this_machines_prefix_is_its_rows_prefix(mocker, row, cpu_model, platform):
    """This machine's prefix is its rows' prefix, on the Mac and on the Pi."""
    mocker.patch.object(performance_store.measure, 'this_machine', return_value=cpu_model)
    mocker.patch.object(performance_store.processing, 'machine_description', return_value=platform)
    assert row_key(row=row).startswith(this_machine_prefix(code_tree=CODE_TREE))


@pytest.mark.parametrize(
    ('field', 'row'),
    [
        ('machine slug', row_on(platform=MAC_PLATFORM, cpu_model='!!!', code_tree=CODE_TREE)),
        ('recording slug', ledger_row(recording='...jsonl.gz')),
        ('timestamp', ledger_row(measured_at='none')),
    ],
)
def test_a_row_with_an_empty_key_part_is_refused_by_field(field, row):
    """A part that comes out empty would leave a double slash, so the row is refused."""
    if field != 'machine slug':
        row = row_on(
            platform=MAC_PLATFORM, cpu_model='Apple M4 Max', code_tree=CODE_TREE
        ).model_copy(
            update={
                'recording': row.recording,
                'run': row.run.model_copy(update={'machine': MAC_PLATFORM}),
            }
        )
    with pytest.raises(UnkeyableRowError, match=field):
        row_key(row=row)


GOOD_KEY = (
    f'replay-rows/v1/macos-arm64/apple-m4-max/{CODE_TREE}/{RECORDING_SLUG}/{MEASURED_DIGITS}.json'
)


@pytest.mark.parametrize(
    'key',
    [
        GOOD_KEY.replace('replay-rows/v1/', 'replay-rows/v2/'),
        GOOD_KEY.replace('/apple-m4-max', ''),
        GOOD_KEY.replace('/apple-m4-max/', '//'),
        GOOD_KEY.replace(CODE_TREE, 'a' * 12),
        GOOD_KEY.replace(CODE_TREE, 'Z' * 40),
        GOOD_KEY.removesuffix('.json'),
    ],
)
def test_a_malformed_row_key_is_refused(key):
    """A key with the wrong prefix, part count, an empty part or a bad tree is refused."""
    with pytest.raises(UnkeyableRowError):
        parse_row_key(key=key)


# The target, the credentials and the account check. Numbers are fake: 123456789012 is the
# store's account, 111122223333 another one.
STORE_ACCOUNT = '123456789012'
OTHER_ACCOUNT = '111122223333'
BUCKET_NAME = 'a-fake-bucket-name'
FAKE_ENVIRONMENT = {ACCOUNT_VARIABLE: STORE_ACCOUNT, BUCKET_VARIABLE: BUCKET_NAME}
INFRA_SETTINGS = Path(__file__).parent.parent / 'infra' / 'src' / 'glitchy_site' / 'settings.py'
LOGIN_ADVICE = 'aws login --region us-east-1 --profile glitchygames'


def fake_target() -> StoreTarget:
    """Fake target."""
    return target(environment=FAKE_ENVIRONMENT)


def patched_session(*, mocker: MockerFixture, account: str = STORE_ACCOUNT) -> Mock:
    """Patch ``boto3.Session``; return the session whose clients are mocks.

    Returns:
        The session mock (``session.client.return_value`` is the client).
    """
    session_class = mocker.patch('boto3.Session')
    session = session_class.return_value
    session.client.return_value.get_caller_identity.return_value = {'Account': account}
    return session_class


def client_error(*, code: str, status: int | None = None) -> ClientError:
    """Client error, with the response metadata S3 sends when a status is given."""
    response: dict[str, object] = {'Error': {'Code': code, 'Message': 'x'}}
    if status is not None:
        response['ResponseMetadata'] = {
            'HTTPStatusCode': status,
            'RequestId': 'REQUESTID123',
            'HostId': 'EXTENDEDID456',
        }
    return ClientError(cast('Any', response), 'Operation')


def test_an_upload_under_another_account_is_refused_without_either_number(
    mocker: MockerFixture,
) -> None:
    """An upload under another account is refused without either number."""
    patched_session(mocker=mocker, account=OTHER_ACCOUNT)

    with pytest.raises(WrongAccountError) as refusal:
        check_account(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    message = str(refusal.value)
    assert 'accounts differ' in message
    assert 'profile' in message
    assert STORE_ACCOUNT not in message
    assert OTHER_ACCOUNT not in message


def test_the_matching_account_passes(mocker: MockerFixture) -> None:
    """The matching account passes."""
    session_class = patched_session(mocker=mocker)

    check_account(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    session_class.return_value.client.assert_called_once_with('sts')


@pytest.mark.parametrize(
    'failure',
    [client_error(code='ExpiredToken'), ProfileNotFound(profile='glitchygames')],
    ids=['expired', 'missing-profile'],
)
def test_a_missing_or_expired_profile_says_how_to_log_in(
    mocker: MockerFixture, failure: Exception
) -> None:
    """A missing or expired profile says how to log in."""
    session_class = patched_session(mocker=mocker)
    session_class.return_value.client.return_value.get_caller_identity.side_effect = failure
    if isinstance(failure, ProfileNotFound):
        session_class.side_effect = failure

    with pytest.raises(CredentialsUnavailableError, match=LOGIN_ADVICE):
        check_account(store_target=fake_target(), credentials=CredentialSource.PROFILE)


def test_a_missing_target_setting_is_named() -> None:
    """A missing target setting is named."""
    with pytest.raises(MissingTargetSettingError, match=BUCKET_VARIABLE) as no_bucket:
        target(environment={ACCOUNT_VARIABLE: STORE_ACCOUNT})
    assert '.envrc.local' in str(no_bucket.value)

    with pytest.raises(MissingTargetSettingError, match=ACCOUNT_VARIABLE):
        target(environment={ACCOUNT_VARIABLE: '', BUCKET_VARIABLE: BUCKET_NAME})


@pytest.mark.parametrize('account', ['12345678901', '1234567890123', 'abcdefghijkl'])
def test_an_account_that_is_not_twelve_digits_is_refused_without_its_value(account: str) -> None:
    """An account that is not twelve digits is refused without its value."""
    with pytest.raises(MissingTargetSettingError) as refusal:
        target(environment={ACCOUNT_VARIABLE: account, BUCKET_VARIABLE: BUCKET_NAME})

    assert ACCOUNT_VARIABLE in str(refusal.value)
    assert account not in str(refusal.value)


def test_the_target_reads_the_process_environment_at_call_time(mocker: MockerFixture) -> None:
    """The target reads the process environment at call time."""
    mocker.patch.dict(os.environ, FAKE_ENVIRONMENT)

    assert target().account_id == STORE_ACCOUNT


def test_the_target_prints_neither_value() -> None:
    """The target prints neither value."""
    store_target = fake_target()

    for printed in (repr(store_target), str(store_target)):
        assert STORE_ACCOUNT not in printed
        assert BUCKET_NAME not in printed


def test_every_s3_request_names_the_expected_bucket_owner(mocker: MockerFixture) -> None:
    """Every s3 request names the expected bucket owner."""
    session_class = patched_session(mocker=mocker)
    client = session_class.return_value.client.return_value
    client.get_object.return_value = {'Body': io.BytesIO(b'row')}
    client.list_objects_v2.return_value = {'Contents': [{'Key': 'k'}], 'IsTruncated': False}
    client.head_object.return_value = {}
    bucket = open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    assert bucket.put_if_absent(key='k', body=b'row')
    assert bucket.get(key='k') == b'row'
    assert bucket.list_keys(prefix='') == ['k']
    assert bucket.sha256_of(key='k') is None

    for method in (
        client.put_object,
        client.get_object,
        client.list_objects_v2,
        client.head_object,
    ):
        method.assert_called_once()
        assert method.call_args.kwargs['ExpectedBucketOwner'] == STORE_ACCOUNT
        assert method.call_args.kwargs['Bucket'] == BUCKET_NAME
    assert client.put_object.call_args.kwargs['IfNoneMatch'] == '*'


def test_the_put_asks_for_a_sha256_checksum_and_the_head_returns_it(mocker: MockerFixture) -> None:
    """Task 3's same-body check needs the stored SHA-256: put writes it, head must ask for it."""
    client = patched_session(mocker=mocker).return_value.client.return_value
    client.head_object.return_value = {}
    bucket = open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    bucket.put_if_absent(key='k', body=b'row')
    bucket.sha256_of(key='k')

    assert client.put_object.call_args.kwargs['ChecksumAlgorithm'] == 'SHA256'
    assert client.head_object.call_args.kwargs['ChecksumMode'] == 'ENABLED'


def test_the_boto3_bucket_follows_continuation_tokens(mocker: MockerFixture) -> None:
    """The boto3 bucket follows continuation tokens."""
    client = patched_session(mocker=mocker).return_value.client.return_value
    client.list_objects_v2.side_effect = [
        {'Contents': [{'Key': 'a'}], 'IsTruncated': True, 'NextContinuationToken': 'token'},
        {'Contents': [{'Key': 'b'}], 'IsTruncated': False},
    ]
    bucket = open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    assert bucket.list_keys(prefix='p') == ['a', 'b']
    assert client.list_objects_v2.call_args.kwargs['ContinuationToken'] == 'token'


def test_the_boto3_bucket_maps_s3_answers(mocker: MockerFixture) -> None:
    """The boto3 bucket maps s3 answers."""
    client = patched_session(mocker=mocker).return_value.client.return_value
    bucket = open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    client.put_object.side_effect = client_error(code='PreconditionFailed')
    assert bucket.put_if_absent(key='k', body=b'') is False
    client.put_object.side_effect = client_error(code='AccessDenied')
    with pytest.raises(performance_store.StoreRequestError, match='AccessDenied'):
        bucket.put_if_absent(key='k', body=b'')

    client.get_object.side_effect = client_error(code='NoSuchKey')
    with pytest.raises(MissingRowError):
        bucket.get(key='k')
    client.get_object.side_effect = client_error(code='AccessDenied')
    with pytest.raises(performance_store.StoreRequestError, match='AccessDenied'):
        bucket.get(key='k')

    client.head_object.side_effect = client_error(code='404')
    with pytest.raises(MissingRowError):
        bucket.sha256_of(key='k')
    # A HEAD has no body: botocore reports S3's 403 as the code '403', not 'AccessDenied'
    client.head_object.side_effect = client_error(code='403', status=403)
    with pytest.raises(performance_store.StoreRequestError) as head_refusal:
        bucket.sha256_of(key='k')
    assert head_refusal.value.http_status == 403
    assert head_refusal.value.request_id == 'REQUESTID123'
    assert head_refusal.value.extended_request_id == 'EXTENDEDID456'
    assert 'REQUESTID123' in str(head_refusal.value)

    client.head_object.side_effect = None
    client.head_object.return_value = {'ChecksumSHA256': 'q80='}
    assert bucket.sha256_of(key='k') == 'abcd'


def test_the_profile_is_named_whatever_keys_the_shell_exports(mocker: MockerFixture) -> None:
    """The profile is named whatever keys the shell exports."""
    mocker.patch.dict(os.environ, {'AWS_ACCESS_KEY_ID': 'stale', 'AWS_SECRET_ACCESS_KEY': 'stale'})
    session_class = patched_session(mocker=mocker)

    check_account(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    session_class.assert_called_once_with(profile_name='glitchygames', region_name='us-east-1')


def test_botocore_ignores_environment_keys_when_a_profile_is_named(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The module docstring's finding, checked against the installed botocore (no AWS contact)."""
    config = tmp_path / 'config'
    config.write_text('[profile glitchygames]\nregion = us-east-1\n')
    credentials_file = tmp_path / 'credentials'
    credentials_file.write_text(
        '[glitchygames]\naws_access_key_id = profilekey\naws_secret_access_key = profilesecret\n'
    )
    mocker.patch.dict(
        os.environ,
        {
            'AWS_ACCESS_KEY_ID': 'stalekey',
            'AWS_SECRET_ACCESS_KEY': 'stalesecret',
            'AWS_CONFIG_FILE': str(config),
            'AWS_SHARED_CREDENTIALS_FILE': str(credentials_file),
        },
    )
    os.environ.pop('AWS_PROFILE', None)

    session_spy = mocker.spy(boto3, 'Session')

    performance_store.make_session(credentials=CredentialSource.PROFILE)

    resolved = session_spy.spy_return.get_credentials()
    assert resolved is not None
    assert resolved.access_key == 'profilekey'


@pytest.mark.parametrize('unset', ['AWS_ROLE_ARN', 'AWS_WEB_IDENTITY_TOKEN_FILE'])
@pytest.mark.parametrize('how', ['absent', 'empty'])
def test_web_identity_needs_circlecis_variables(
    mocker: MockerFixture, unset: str, how: str
) -> None:
    """Each of the two variables is refused by name, whether absent or empty."""
    variables = {'AWS_ROLE_ARN': 'arn-placeholder', 'AWS_WEB_IDENTITY_TOKEN_FILE': '/token'}
    mocker.patch.dict(os.environ, variables)
    if how == 'empty':
        os.environ[unset] = ''
    else:
        del os.environ[unset]
    session_class = patched_session(mocker=mocker)

    with pytest.raises(CredentialsUnavailableError, match=unset):
        open_bucket(store_target=fake_target(), credentials=CredentialSource.WEB_IDENTITY)

    session_class.assert_not_called()


def test_web_identity_uses_the_region_and_no_profile(mocker: MockerFixture) -> None:
    """The web-identity session names the region and no profile."""
    mocker.patch.dict(
        os.environ, {'AWS_ROLE_ARN': 'arn-placeholder', 'AWS_WEB_IDENTITY_TOKEN_FILE': '/token'}
    )
    session_class = patched_session(mocker=mocker)

    check_account(store_target=fake_target(), credentials=CredentialSource.WEB_IDENTITY)

    assert session_class.call_args.kwargs['region_name'] == 'us-east-1'
    assert 'profile_name' not in session_class.call_args.kwargs


def test_web_identity_is_the_provider_used_whatever_keys_the_shell_exports(
    mocker: MockerFixture,
) -> None:
    """Exported access keys must not win: the chain has no environment provider."""
    mocker.patch.dict(
        os.environ,
        {
            'AWS_ACCESS_KEY_ID': 'stale',
            'AWS_SECRET_ACCESS_KEY': 'stale',
            'AWS_ROLE_ARN': 'arn-placeholder',
            'AWS_WEB_IDENTITY_TOKEN_FILE': '/token',
        },
    )
    session_class = patched_session(mocker=mocker)

    performance_store.make_session(credentials=CredentialSource.WEB_IDENTITY)

    resolver = session_class.call_args.kwargs['botocore_session'].get_component(
        'credential_provider'
    )
    assert resolver.get_provider('assume-role-with-web-identity') is not None
    with pytest.raises(UnknownCredentialError):
        resolver.get_provider('env')


def test_the_store_and_the_stack_read_the_same_variable() -> None:
    """The store and the stack read the same variable."""
    settings = INFRA_SETTINGS.read_text()

    assert f"EXPECTED_ACCOUNT_ENVIRONMENT_VARIABLE = '{ACCOUNT_VARIABLE}'" in settings


def test_the_fake_refuses_a_second_put_of_a_key() -> None:
    """The fake refuses a second put of a key."""
    bucket = RowBucketFake()

    assert bucket.put_if_absent(key='k', body=b'first')
    assert not bucket.put_if_absent(key='k', body=b'second')
    assert bucket.get(key='k') == b'first'


def test_the_fake_lists_sorted_in_pages_of_one_thousand() -> None:
    """The fake lists sorted in pages of one thousand."""
    bucket = RowBucketFake()
    total = LIST_PAGE_SIZE * 2 + 5
    for number in range(total):
        bucket.put_if_absent(key=f'p/{number:05d}', body=b'')
    bucket.put_if_absent(key='other/key', body=b'')

    keys = bucket.list_keys(prefix='p/')

    assert keys == [f'p/{number:05d}' for number in range(total)]
    pages = [call for call in bucket.calls if call[0] == 'list_page']
    assert len(pages) == 3


def test_the_fake_reports_the_stored_checksum_and_missing_keys() -> None:
    """The fake reports the stored checksum and missing keys."""
    bucket = RowBucketFake()
    bucket.put_if_absent(key='k', body=b'row')

    assert bucket.sha256_of(key='k') == hashlib.sha256(b'row').hexdigest()
    with pytest.raises(MissingRowError):
        bucket.sha256_of(key='missing')
    with pytest.raises(MissingRowError):
        bucket.get(key='missing')
    assert [name for name, _ in bucket.calls] == [
        'put_if_absent',
        'sha256_of',
        'sha256_of',
        'get',
    ]


CREDENTIAL_FAILURES = [
    NoCredentialsError(),
    LoginRefreshRequired(),
    client_error(code='ExpiredToken'),
    client_error(code='InvalidClientTokenId'),
]
OTHER_FAILURES = [
    (
        EndpointConnectionError(endpoint_url=f'https://{BUCKET_NAME}.s3.amazonaws.com/'),
        'EndpointConnectionError',
    ),
    (client_error(code='InternalFailure'), 'InternalFailure'),
]


def make_failing_bucket(*, mocker: MockerFixture, failure: Exception) -> Mock:
    """Open a bucket over a client whose every call raises the failure.

    Returns:
        The client mock.
    """
    client = patched_session(mocker=mocker).return_value.client.return_value
    for method in ('put_object', 'get_object', 'list_objects_v2', 'head_object'):
        getattr(client, method).side_effect = failure
    return client


@pytest.mark.parametrize('failure', CREDENTIAL_FAILURES)
def test_login_advice_is_given_for_credential_errors_of_the_profile(
    mocker: MockerFixture, failure: Exception
) -> None:
    """A missing or expired profile credential says how to log in."""
    session_class = patched_session(mocker=mocker)
    session_class.return_value.client.return_value.get_caller_identity.side_effect = failure

    with pytest.raises(CredentialsUnavailableError, match=LOGIN_ADVICE):
        check_account(store_target=fake_target(), credentials=CredentialSource.PROFILE)


@pytest.mark.parametrize('failure', CREDENTIAL_FAILURES)
def test_web_identity_credential_errors_get_no_local_login_advice(
    mocker: MockerFixture, failure: Exception
) -> None:
    """CircleCI has no `aws login`: the refusal names the source and gives no such advice."""
    mocker.patch.dict(
        os.environ, {'AWS_ROLE_ARN': 'arn-placeholder', 'AWS_WEB_IDENTITY_TOKEN_FILE': '/token'}
    )
    session_class = patched_session(mocker=mocker)
    session_class.return_value.client.return_value.get_caller_identity.side_effect = failure

    with pytest.raises(CredentialsUnavailableError) as refusal:
        check_account(store_target=fake_target(), credentials=CredentialSource.WEB_IDENTITY)

    assert 'aws login' not in str(refusal.value)
    assert 'web-identity' in str(refusal.value)


@pytest.mark.parametrize(('failure', 'reason'), OTHER_FAILURES)
@pytest.mark.parametrize('credentials', list(CredentialSource))
def test_a_network_or_sts_error_says_what_happened_without_login_advice(
    mocker: MockerFixture, failure: Exception, reason: str, credentials: CredentialSource
) -> None:
    """Only credential errors get the advice; the others name the operation and the error."""
    mocker.patch.dict(
        os.environ, {'AWS_ROLE_ARN': 'arn-placeholder', 'AWS_WEB_IDENTITY_TOKEN_FILE': '/token'}
    )
    session_class = patched_session(mocker=mocker)
    session_class.return_value.client.return_value.get_caller_identity.side_effect = failure

    with pytest.raises(performance_store.StoreRequestError) as refusal:
        check_account(store_target=fake_target(), credentials=credentials)

    message = str(refusal.value)
    assert 'sts get-caller-identity' in message
    assert refusal.value.reason == reason
    assert message == f'sts get-caller-identity: {reason}'
    assert 'aws login' not in message


@pytest.mark.parametrize(
    'failure',
    [
        EndpointConnectionError(endpoint_url=f'https://{BUCKET_NAME}.s3.amazonaws.com/k'),
        ClientError(
            {
                'Error': {
                    'Code': 'AccessDenied',
                    'Message': f'bucket {BUCKET_NAME} account {STORE_ACCOUNT}',
                }
            },
            'Operation',
        ),
    ],
    ids=['connection', 'client'],
)
def test_no_raised_error_holds_the_bucket_or_the_account(
    mocker: MockerFixture, failure: Exception
) -> None:
    """Our errors name the operation and the key, never the bucket or account, even chained."""
    make_failing_bucket(mocker=mocker, failure=failure)
    bucket = open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)
    calls = {
        'put': lambda: bucket.put_if_absent(key='the/key', body=b''),
        'get': lambda: bucket.get(key='the/key'),
        'head': lambda: bucket.sha256_of(key='the/key'),
        'list': lambda: bucket.list_keys(prefix='the/'),
    }

    for operation, call in calls.items():
        with pytest.raises(performance_store.StoreRequestError) as refusal:
            call()
        printed = ''.join(traceback.format_exception(refusal.value))
        assert BUCKET_NAME not in printed
        assert STORE_ACCOUNT not in printed
        assert refusal.value.__cause__ is None
        assert refusal.value.__suppress_context__
        assert str(refusal.value).startswith(operation)
        assert 'the/' in str(refusal.value)


def test_opening_the_s3_client_is_translated_like_every_other_request(
    mocker: MockerFixture,
) -> None:
    """A credential error while the S3 client resolves credentials is a StoreRequestError."""
    session_class = patched_session(mocker=mocker)
    session_class.return_value.client.side_effect = NoCredentialsError()

    with pytest.raises(performance_store.StoreRequestError) as refusal:
        open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    assert refusal.value.reason == 'NoCredentialsError'
    assert refusal.value.__cause__ is None
    assert BUCKET_NAME not in str(refusal.value)


def test_a_client_error_keeps_its_status_and_request_ids(mocker: MockerFixture) -> None:
    """The status and the request IDs (no bucket, no account) go to an AWS support case."""
    client = patched_session(mocker=mocker).return_value.client.return_value
    client.get_object.side_effect = client_error(code='SlowDown', status=503)
    bucket = open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)

    with pytest.raises(performance_store.StoreRequestError) as refusal:
        bucket.get(key='k')

    assert refusal.value.http_status == 503
    assert refusal.value.request_id == 'REQUESTID123'
    assert refusal.value.extended_request_id == 'EXTENDEDID456'
    assert (
        str(refusal.value)
        == 'get k: SlowDown (HTTP 503, request ID REQUESTID123, extended ID EXTENDEDID456)'
    )


def test_a_botocore_error_has_no_status() -> None:
    """A connection error never reached S3: no status, no IDs."""
    error = performance_store.StoreRequestError(operation='get', subject='k', reason='X')

    assert error.http_status is None
    assert error.request_id is None


# Task 3: upload, list and sync


def timed_row(*, minute: int) -> LedgerRow:
    """Return a Mac row measured at the given minute (each minute is its own key).

    Returns:
        The row.

    """
    row = mac_row()
    run = row.run.model_copy(update={'measured_at': f'2026-10-23T20:{minute:02d}:00+00:00'})
    return row.model_copy(update={'run': run})


class FailingThirdPut(RowBucketFake):
    """A bucket whose third put fails like a dropped network."""

    def __init__(self) -> None:
        """Start empty, with the failure armed."""
        super().__init__()
        self.failing = True

    def put_if_absent(self, *, key: str, body: bytes) -> bool:
        """Put, failing the third time while armed.

        Returns:
            What the fake returns.

        Raises:
            StoreRequestError: On the third put while armed.

        """
        if self.failing and len([call for call in self.calls if call[0] == 'put_if_absent']) == 2:
            self.calls.append(('put_if_absent', {'key': key, 'body': body}))
            raise StoreRequestError(operation='put', subject=key, reason='EndpointConnectionError')
        return super().put_if_absent(key=key, body=body)


class UnreadableBucket(RowBucketFake):
    """A bucket whose HEAD is refused, like CircleCI's write-only role."""

    def sha256_of(self, *, key: str) -> str | None:
        """Refuse.

        Raises:
            StoreRequestError: Always, with HTTP 403.

        """
        raise StoreRequestError(
            operation='head',
            subject=key,
            reason='403',
            details=ResponseDetails(http_status=403),
        )


@pytest.fixture
def account_checked(mocker: MockerFixture) -> Mock:
    """Make the account check pass, and return the patch.

    Returns:
        The patched ``check_account``.
    """
    return mocker.patch('scripts.performance_store.check_account')


def upload(*, outbox: Path, bucket: RowBucketFake):
    """Run ``upload_rows`` against the fake.

    Returns:
        The result.
    """
    return upload_rows(
        outbox=outbox,
        bucket=bucket,
        store_target=fake_target(),
        credentials=CredentialSource.PROFILE,
    )


def test_the_outbox_is_emptied_only_after_a_successful_upload(
    tmp_path: Path, account_checked: Mock
) -> None:
    """The outbox is emptied only after a successful upload."""
    rows = [timed_row(minute=minute) for minute in range(5)]
    write_row_files(rows=rows, directory=tmp_path)
    bucket = FailingThirdPut()
    with pytest.raises(StoreRequestError):
        upload(outbox=tmp_path, bucket=bucket)
    account_checked.assert_called_once()
    assert len(list(tmp_path.glob('*.json'))) == 3
    assert len(bucket.objects) == 2
    # The rerun uploads the rest and treats the uploaded ones as no-ops; then nothing remains
    bucket.failing = False
    result = upload(outbox=tmp_path, bucket=bucket)
    assert len(result.uploaded) == 3
    assert not list(tmp_path.glob('*.json'))
    assert sorted(bucket.objects) == sorted(row_key(row=row) for row in rows)


def test_a_file_stays_when_its_put_is_not_confirmed(tmp_path: Path, account_checked: Mock) -> None:
    """A file stays when its put is not confirmed."""
    del account_checked
    write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)
    bucket = FailingThirdPut()
    bucket.calls.extend([('put_if_absent', {})] * 2)
    with pytest.raises(StoreRequestError):
        upload(outbox=tmp_path, bucket=bucket)
    assert len(list(tmp_path.glob('*.json'))) == 1


def test_the_same_row_again_is_a_no_op(tmp_path: Path, account_checked: Mock) -> None:
    """The same row again is a no op."""
    del account_checked
    rows = [timed_row(minute=minute) for minute in range(3)]
    bucket = RowBucketFake()
    write_row_files(rows=rows, directory=tmp_path)
    first = upload(outbox=tmp_path, bucket=bucket)
    stored = dict(bucket.objects)
    write_row_files(rows=rows, directory=tmp_path)
    second = upload(outbox=tmp_path, bucket=bucket)
    assert len(first.uploaded) == 3
    assert not second.uploaded
    assert sorted(second.already_there) == sorted(row_key(row=row) for row in rows)
    assert bucket.objects == stored
    assert not list(tmp_path.glob('*.json'))


def test_an_objects_body_is_the_rows_ledger_line(tmp_path: Path, account_checked: Mock) -> None:
    """An objects body is the rows ledger line."""
    del account_checked
    row = timed_row(minute=0)
    bucket = RowBucketFake()
    write_row_files(rows=[row], directory=tmp_path)
    upload(outbox=tmp_path, bucket=bucket)
    assert bucket.objects[row_key(row=row)] == ledger_text(rows=[row]).encode('utf-8')


def test_a_different_row_under_an_existing_key_is_refused(
    tmp_path: Path, account_checked: Mock
) -> None:
    """A different row under an existing key is refused."""
    del account_checked
    row = timed_row(minute=0)
    bucket = RowBucketFake()
    bucket.objects[row_key(row=row)] = b'something else\n'
    paths = write_row_files(rows=[row], directory=tmp_path)
    with pytest.raises(ConflictingRowError, match=row_key(row=row)):
        upload(outbox=tmp_path, bucket=bucket)
    assert paths[0].exists()
    assert bucket.objects[row_key(row=row)] == b'something else\n'


def test_an_unkeyable_row_stays_and_the_others_upload(
    tmp_path: Path, account_checked: Mock
) -> None:
    """An unkeyable row stays and the others upload."""
    del account_checked
    good = timed_row(minute=0)
    bad = timed_row(minute=1)
    bad = bad.model_copy(update={'run': bad.run.model_copy(update={'machine': 'nonsense'})})
    bad_path = write_row_files(rows=[bad], directory=tmp_path)[0]
    write_row_files(rows=[good], directory=tmp_path)
    bucket = RowBucketFake()
    result = upload(outbox=tmp_path, bucket=bucket)
    assert result.uploaded == (row_key(row=good),)
    assert len(result.refused) == 1
    assert result.refused[0].startswith(bad_path.name)
    assert [path.name for path in tmp_path.glob('*.json')] == [bad_path.name]


def test_a_file_of_several_rows_stays_whole_when_any_row_fails(
    tmp_path: Path, account_checked: Mock
) -> None:
    """A file of several rows stays whole when any row fails."""
    del account_checked
    good = timed_row(minute=0)
    bad = timed_row(minute=1)
    bad = bad.model_copy(update={'run': bad.run.model_copy(update={'machine': 'nonsense'})})
    path = tmp_path / 'several.json'
    path.write_text(ledger_text(rows=[good, bad]), encoding='utf-8')
    bucket = RowBucketFake()
    result = upload(outbox=tmp_path, bucket=bucket)
    assert result.uploaded == (row_key(row=good),)
    assert path.read_text(encoding='utf-8') == ledger_text(rows=[good, bad])
    again = upload(outbox=tmp_path, bucket=bucket)
    assert again.already_there == (row_key(row=good),)
    assert path.exists()


def test_a_file_with_no_rows_stays_and_is_refused(tmp_path: Path, account_checked: Mock) -> None:
    """A file with no rows stays and is refused."""
    del account_checked
    (tmp_path / 'empty.json').write_text('', encoding='utf-8')
    result = upload(outbox=tmp_path, bucket=RowBucketFake())
    assert len(result.refused) == 1
    assert (tmp_path / 'empty.json').exists()


def test_a_missing_outbox_uploads_nothing(tmp_path: Path, account_checked: Mock) -> None:
    """A missing outbox uploads nothing."""
    del account_checked
    result = upload(outbox=tmp_path / 'absent', bucket=RowBucketFake())
    assert result.uploaded == ()
    assert result.already_there == ()
    assert result.refused == ()


def test_a_stored_row_that_cannot_be_read_is_not_guessed_at(
    tmp_path: Path, account_checked: Mock
) -> None:
    """A stored row that cannot be read is not guessed at."""
    del account_checked
    row = timed_row(minute=0)
    bucket = UnreadableBucket()
    bucket.objects[row_key(row=row)] = ledger_text(rows=[row]).encode('utf-8')
    path = write_row_files(rows=[row], directory=tmp_path)[0]
    result = upload(outbox=tmp_path, bucket=bucket)
    assert result.already_there == ()
    assert len(result.refused) == 1
    assert 'could not be read to compare' in result.refused[0]
    assert path.exists()


def test_another_head_failure_is_not_swallowed(tmp_path: Path, account_checked: Mock) -> None:
    """Another head failure is not swallowed."""
    del account_checked
    row = timed_row(minute=0)

    class ServerErrorBucket(RowBucketFake):
        def sha256_of(self, *, key: str) -> str | None:
            raise StoreRequestError(
                operation='head',
                subject=key,
                reason='500',
                details=ResponseDetails(http_status=500),
            )

    bucket = ServerErrorBucket()
    bucket.objects[row_key(row=row)] = b'x'
    write_row_files(rows=[row], directory=tmp_path)
    with pytest.raises(StoreRequestError):
        upload(outbox=tmp_path, bucket=bucket)


def test_a_stored_object_without_a_checksum_is_compared_by_its_bytes(
    tmp_path: Path, account_checked: Mock
) -> None:
    """A stored object without a checksum is compared by its bytes."""
    del account_checked
    row = timed_row(minute=0)

    class NoChecksumBucket(RowBucketFake):
        def sha256_of(self, *, key: str) -> str | None:
            return None

    bucket = NoChecksumBucket()
    bucket.objects[row_key(row=row)] = ledger_text(rows=[row]).encode('utf-8')
    write_row_files(rows=[row], directory=tmp_path)
    result = upload(outbox=tmp_path, bucket=bucket)
    assert result.already_there == (row_key(row=row),)


def test_the_account_is_checked_before_anything_is_read(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """The account is checked before anything is read."""
    mocker.patch(
        'scripts.performance_store.check_account', side_effect=WrongAccountError('different')
    )
    write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)
    bucket = RowBucketFake()
    with pytest.raises(WrongAccountError):
        upload(outbox=tmp_path, bucket=bucket)
    assert bucket.calls == []


def test_sync_downloads_only_changed_objects(tmp_path: Path) -> None:
    """Sync downloads only changed objects."""
    bucket = RowBucketFake()
    keys = [row_key(row=timed_row(minute=minute)) for minute in range(3)]
    for key in keys:
        bucket.objects[key] = f'body {key}\n'.encode()
    first = sync_down(bucket=bucket, destination=tmp_path)
    assert (first.downloaded, first.kept, first.total) == (3, 0, 3)
    assert (tmp_path / keys[0]).read_bytes() == bucket.objects[keys[0]]
    second = sync_down(bucket=bucket, destination=tmp_path)
    assert (second.downloaded, second.kept, second.total) == (0, 3, 3)
    new_key = row_key(row=timed_row(minute=9))
    bucket.objects[new_key] = b'new\n'
    third = sync_down(bucket=bucket, destination=tmp_path)
    assert (third.downloaded, third.kept, third.total) == (1, 3, 4)


def test_sync_replaces_a_local_file_that_differs(tmp_path: Path) -> None:
    """Sync replaces a local file that differs."""
    bucket = RowBucketFake()
    key = row_key(row=timed_row(minute=0))
    bucket.objects[key] = b'right\n'
    (tmp_path / key).parent.mkdir(parents=True)
    (tmp_path / key).write_bytes(b'wrong\n')
    result = sync_down(bucket=bucket, destination=tmp_path)
    assert result.downloaded == 1
    assert (tmp_path / key).read_bytes() == b'right\n'


def test_sync_includes_the_placements_manifest_when_asked_and_present(tmp_path: Path) -> None:
    """The docs build's sync (the read role) asks for the manifest; it comes when present."""
    bucket = RowBucketFake()
    bucket.objects['history/v1/placements.jsonl'] = b'{}\n'
    bucket.objects['other/thing'] = b'no\n'
    result = sync_down(bucket=bucket, destination=tmp_path, include_placements=True)
    assert result.total == 1
    assert (tmp_path / 'history/v1/placements.jsonl').read_bytes() == b'{}\n'
    assert not (tmp_path / 'other').exists()


def test_sync_refuses_a_key_that_would_leave_the_destination(tmp_path: Path) -> None:
    """Sync refuses a key that would leave the destination."""
    bucket = RowBucketFake()
    bucket.objects[f'{ROWS_PREFIX}../../escape'] = b'x'
    with pytest.raises(UnkeyableRowError):
        sync_down(bucket=bucket, destination=tmp_path / 'inside')
    assert not (tmp_path / 'escape').exists()


@pytest.fixture
def command_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the process environment at the fake target."""
    for name, value in FAKE_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)


def test_the_upload_command_uploads_and_exits_zero(
    tmp_path: Path, mocker: MockerFixture, command_environment: None
) -> None:
    """The upload command uploads and exits zero."""
    del command_environment
    bucket = RowBucketFake()
    mocker.patch('scripts.performance_store.open_bucket', return_value=bucket)
    mocker.patch('scripts.performance_store.check_account')
    write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)
    assert main(['upload', '--outbox', str(tmp_path)]) == ExitCode.SUCCESS
    assert len(bucket.objects) == 1


def test_the_command_exits_non_zero_on_any_refusal(
    tmp_path: Path,
    mocker: MockerFixture,
    command_environment: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command exits non zero on any refusal."""
    del command_environment
    bucket = RowBucketFake()
    mocker.patch('scripts.performance_store.open_bucket', return_value=bucket)
    mocker.patch('scripts.performance_store.check_account')
    bad = timed_row(minute=1)
    bad = bad.model_copy(update={'run': bad.run.model_copy(update={'machine': 'nonsense'})})
    write_row_files(rows=[bad], directory=tmp_path)
    assert main(['upload', '--outbox', str(tmp_path)]) != ExitCode.SUCCESS
    shown = capsys.readouterr()
    assert BUCKET_NAME not in shown.out + shown.err
    assert STORE_ACCOUNT not in shown.out + shown.err


@pytest.mark.parametrize(
    'failure',
    [
        ConflictingRowError('key'),
        WrongAccountError('different'),
        CredentialsUnavailableError('expired'),
        StoreRequestError(operation='put', subject='k', reason='x'),
    ],
)
def test_the_command_exits_non_zero_on_every_failure(
    tmp_path: Path,
    mocker: MockerFixture,
    command_environment: None,
    failure: Exception,
) -> None:
    """The command exits non zero on every failure."""
    del command_environment
    mocker.patch('scripts.performance_store.open_bucket', side_effect=failure)
    assert main(['upload', '--outbox', str(tmp_path)]) != ExitCode.SUCCESS
    assert main(['sync', '--destination', str(tmp_path)]) != ExitCode.SUCCESS


def test_the_command_names_a_missing_setting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command names a missing setting."""
    monkeypatch.delenv(ACCOUNT_VARIABLE, raising=False)
    assert main(['upload', '--outbox', str(tmp_path)]) == ExitCode.OPTIONS_REFUSED
    assert ACCOUNT_VARIABLE in capsys.readouterr().err


def test_the_command_exits_non_zero_on_an_undecodable_row_file(
    tmp_path: Path, mocker: MockerFixture, command_environment: None
) -> None:
    """The command exits non zero on an unreadable row file."""
    del command_environment
    mocker.patch('scripts.performance_store.open_bucket', return_value=RowBucketFake())
    mocker.patch('scripts.performance_store.check_account')
    (tmp_path / 'bad.json').write_bytes(b'\xff\xfe')
    assert main(['upload', '--outbox', str(tmp_path)]) != ExitCode.SUCCESS


def test_the_sync_command_mirrors_the_bucket(
    tmp_path: Path, mocker: MockerFixture, command_environment: None
) -> None:
    """The sync command mirrors the bucket."""
    del command_environment
    bucket = RowBucketFake()
    key = row_key(row=timed_row(minute=0))
    bucket.objects[key] = b'x\n'
    mocker.patch('scripts.performance_store.open_bucket', return_value=bucket)
    assert main(['sync', '--destination', str(tmp_path), '--credentials', 'web-identity']) == 0
    assert (tmp_path / key).read_bytes() == b'x\n'


def test_a_file_with_an_unreadable_line_stays_and_is_refused(
    tmp_path: Path, account_checked: Mock
) -> None:
    """A line the reader skips is never uploaded, so its file must never be deleted."""
    del account_checked
    good = timed_row(minute=0)
    path = tmp_path / 'mixed.json'
    text = ledger_text(rows=[good]) + '{"not": "a row"}\nnot json at all\n'
    path.write_text(text, encoding='utf-8')
    bucket = RowBucketFake()
    result = upload(outbox=tmp_path, bucket=bucket)
    assert path.read_text(encoding='utf-8') == text
    assert len(result.refused) == 1
    assert 'mixed.json' in result.refused[0]
    assert '2 lines could not be read' in result.refused[0]
    # The good row went up (confirmed), the file is still not done
    assert result.uploaded == (row_key(row=good),)
    again = upload(outbox=tmp_path, bucket=bucket)
    assert again.already_there == (row_key(row=good),)
    assert path.exists()


def test_every_refused_rows_reason_is_reported(tmp_path: Path, account_checked: Mock) -> None:
    """A file with several refused rows reports each reason."""
    del account_checked
    rows = []
    for minute, machine in ((0, 'nonsense-one'), (1, 'nonsense-two')):
        row = timed_row(minute=minute)
        rows.append(row.model_copy(update={'run': row.run.model_copy(update={'machine': machine})}))
    (tmp_path / 'two.json').write_text(ledger_text(rows=rows), encoding='utf-8')
    result = upload(outbox=tmp_path, bucket=RowBucketFake())
    assert len(result.refused) == 1
    assert 'nonsense-one' in result.refused[0]
    assert 'nonsense-two' in result.refused[0]


def test_sync_downloads_a_changed_object_once_when_it_has_no_checksum(tmp_path: Path) -> None:
    """With no stored checksum a changed object is fetched once, not twice."""

    class NoChecksumBucket(RowBucketFake):
        def sha256_of(self, *, key: str) -> str | None:
            return None

    bucket = NoChecksumBucket()
    key = row_key(row=timed_row(minute=0))
    bucket.objects[key] = b'right\n'
    (tmp_path / key).parent.mkdir(parents=True)
    (tmp_path / key).write_bytes(b'wrong\n')
    result = sync_down(bucket=bucket, destination=tmp_path)
    assert result.downloaded == 1
    assert [call for call in bucket.calls if call[0] == 'get'] == [('get', {'key': key})]
    assert (tmp_path / key).read_bytes() == b'right\n'
    assert sync_down(bucket=bucket, destination=tmp_path).kept == 1


@pytest.mark.parametrize('subcommand', ['upload', 'sync'])
def test_every_subcommand_names_a_missing_setting(
    subcommand: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Both subcommands exit with the refusal status naming the unset variable."""
    monkeypatch.delenv(BUCKET_VARIABLE, raising=False)
    option = '--outbox' if subcommand == 'upload' else '--destination'
    assert main([subcommand, option, str(tmp_path)]) == ExitCode.OPTIONS_REFUSED
    assert BUCKET_VARIABLE in capsys.readouterr().err


def test_a_row_gone_from_the_bucket_mid_sync_exits_with_one_line(
    tmp_path: Path,
    mocker: MockerFixture,
    command_environment: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """MissingRowError is a named failure, not a traceback."""
    del command_environment
    mocker.patch('scripts.performance_store.open_bucket', return_value=RowBucketFake())
    mocker.patch('scripts.performance_store.sync_down', side_effect=MissingRowError('some/key'))
    assert main(['sync', '--destination', str(tmp_path)]) == ExitCode.SERVICE_UNAVAILABLE
    shown = capsys.readouterr().err
    assert 'some/key' in shown
    assert 'Traceback' not in shown


def test_a_file_system_failure_exits_with_one_line(
    tmp_path: Path,
    mocker: MockerFixture,
    command_environment: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An OSError (the mirror cannot be written) is a named failure, not a traceback."""
    del command_environment
    bucket = RowBucketFake()
    bucket.objects[row_key(row=timed_row(minute=0))] = b'x\n'
    mocker.patch('scripts.performance_store.open_bucket', return_value=bucket)
    blocker = tmp_path / 'file'
    blocker.write_text('not a directory', encoding='utf-8')
    assert main(['sync', '--destination', str(blocker)]) == ExitCode.CANNOT_WRITE_OUTPUT
    shown = capsys.readouterr().err
    assert shown.strip()
    assert 'Traceback' not in shown


def test_a_file_swapped_during_the_upload_is_kept_and_reported(
    tmp_path: Path, account_checked: Mock
) -> None:
    """A file whose bytes changed after they were read holds rows never uploaded: keep it."""
    del account_checked
    original = timed_row(minute=0)
    newcomer = timed_row(minute=7)
    path = write_row_files(rows=[original], directory=tmp_path)[0]

    class SwappingBucket(RowBucketFake):
        def put_if_absent(self, *, key: str, body: bytes) -> bool:
            path.write_text(ledger_text(rows=[newcomer]), encoding='utf-8')
            return super().put_if_absent(key=key, body=body)

    bucket = SwappingBucket()
    result = upload(outbox=tmp_path, bucket=bucket)
    assert path.read_text(encoding='utf-8') == ledger_text(rows=[newcomer])
    assert result.uploaded == (row_key(row=original),)
    assert len(result.refused) == 1
    assert 'changed during upload' in result.refused[0]
    # The rerun uploads the newcomer and then the file may go
    assert upload(outbox=tmp_path, bucket=RowBucketFake()).uploaded == (row_key(row=newcomer),)
    assert not path.exists()


def test_a_file_that_will_not_decode_is_refused_and_kept(
    tmp_path: Path, account_checked: Mock
) -> None:
    """A decode failure is a refusal with a reason, not a traceback."""
    del account_checked
    good = write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)[0]
    bad = tmp_path / 'bad.json'
    bad.write_bytes(b'\xff\xfe')
    result = upload(outbox=tmp_path, bucket=RowBucketFake())
    assert bad.exists()
    assert not good.exists()
    assert len(result.refused) == 1
    assert result.refused[0].startswith('bad.json: ')
    assert 'cannot be read' in result.refused[0]


def test_a_machine_prefix_sync_asks_for_nothing_outside_replay_rows(tmp_path: Path) -> None:
    """A measuring sync (the write role, which cannot read ``history/*``) never asks for it.

    The bucket holds the placements manifest, behind a denial like the write role's: the sync
    still succeeds, and no request names a key or prefix outside ``replay-rows/``.
    """
    bucket = RowBucketFake(denied_prefixes=('history/',))
    bucket.objects[PLACEMENTS_KEY] = b'{}\n'
    key = row_key(row=timed_row(minute=0))
    bucket.objects[key] = b'row\n'
    prefix = machine_prefix(
        platform='macos-arm64', machine_slug='apple-m4-max', code_tree=CODE_TREE
    )
    result = sync_down(bucket=bucket, destination=tmp_path, prefix=prefix)
    assert result.total == 1
    asked = [str(arguments.get('key', arguments.get('prefix'))) for _, arguments in bucket.calls]
    assert asked
    assert all(each.startswith(SYNC_PREFIX) for each in asked), asked
    assert not (tmp_path / PLACEMENTS_KEY).exists()


def test_a_whole_bucket_sync_leaves_the_manifest_unless_asked(tmp_path: Path) -> None:
    """The default is False whatever the prefix: only the docs build's sync passes the flag."""
    bucket = RowBucketFake()
    bucket.objects[PLACEMENTS_KEY] = b'{}\n'
    sync_down(bucket=bucket, destination=tmp_path)
    assert not (tmp_path / PLACEMENTS_KEY).exists()
    assert all(PLACEMENTS_KEY not in str(arguments) for _, arguments in bucket.calls)


def test_a_denied_manifest_fails_the_sync_that_asked_for_it(tmp_path: Path) -> None:
    """The write role asking for the manifest is the 403 the flag exists to avoid."""
    bucket = RowBucketFake(denied_prefixes=('history/',))
    bucket.objects[PLACEMENTS_KEY] = b'{}\n'
    with pytest.raises(StoreRequestError) as refusal:
        sync_down(bucket=bucket, destination=tmp_path, include_placements=True)
    assert refusal.value.http_status == ACCESS_DENIED_STATUS


@pytest.mark.parametrize('flag', [[], ['--include-placements']])
def test_the_sync_command_fetches_the_manifest_only_when_asked(
    tmp_path: Path,
    mocker: MockerFixture,
    command_environment: None,
    flag: list[str],
) -> None:
    """``sync`` leaves the manifest out unless ``--include-placements`` asks for it."""
    del command_environment
    bucket = RowBucketFake()
    bucket.objects[PLACEMENTS_KEY] = b'{}\n'
    mocker.patch('scripts.performance_store.open_bucket', return_value=bucket)
    assert main(['sync', '--destination', str(tmp_path), *flag]) == ExitCode.SUCCESS
    assert (tmp_path / PLACEMENTS_KEY).exists() is bool(flag)


def test_the_fake_denies_reads_and_writes_under_a_denied_prefix() -> None:
    """A denied prefix answers like S3 does a role without the permission: HTTP 403."""
    bucket = RowBucketFake(denied_prefixes=('history/',))
    bucket.objects['history/x'] = b'x'
    for request in (
        lambda: bucket.get(key='history/x'),
        lambda: bucket.sha256_of(key='history/x'),
        lambda: bucket.put_if_absent(key='history/y', body=b'y'),
    ):
        with pytest.raises(StoreRequestError) as refusal:
            request()
        assert refusal.value.http_status == ACCESS_DENIED_STATUS
    # Listing is bucket-wide in the stack (s3:ListBucket), so it is never denied by prefix
    assert bucket.list_keys(prefix='history/') == ['history/x']
    assert 'history/y' not in bucket.objects


def test_the_fake_can_hold_an_object_without_a_checksum(tmp_path: Path) -> None:
    """An object stored before checksums (or copied without one) answers None: bytes compare."""
    bucket = RowBucketFake(without_checksum=True)
    key = row_key(row=timed_row(minute=0))
    bucket.objects[key] = b'row\n'
    assert bucket.sha256_of(key=key) is None
    assert sync_down(bucket=bucket, destination=tmp_path).downloaded == 1
    assert sync_down(bucket=bucket, destination=tmp_path).kept == 1


def test_a_file_gone_before_its_delete_counts_as_uploaded(
    tmp_path: Path, account_checked: Mock
) -> None:
    """Two uploads overlapping in one checkout: the other one deleted the file first.

    Every row is confirmed in the bucket, so nothing is lost: no traceback, no refusal.
    """
    del account_checked
    path = write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)[0]

    class OverlappingUpload(RowBucketFake):
        def put_if_absent(self, *, key: str, body: bytes) -> bool:
            path.unlink()
            return super().put_if_absent(key=key, body=body)

    result = upload(outbox=tmp_path, bucket=OverlappingUpload())
    assert result.uploaded == (row_key(row=timed_row(minute=0)),)
    assert result.refused == ()


def test_a_file_that_cannot_be_deleted_is_refused_not_raised(
    tmp_path: Path, mocker: MockerFixture, account_checked: Mock
) -> None:
    """Its rows are stored; the file stays and says why, and the rerun finds them there."""
    del account_checked
    path = write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)[0]
    mocker.patch.object(Path, 'unlink', side_effect=PermissionError('read-only outbox'))
    result = upload(outbox=tmp_path, bucket=RowBucketFake())
    assert path.exists()
    assert len(result.refused) == 1
    assert 'could not be deleted' in result.refused[0]


def test_a_concurrent_conditional_write_is_retried_once(mocker: MockerFixture) -> None:
    """S3 answers 409 ConditionalRequestConflict to a put racing another: try it again once."""
    client = patched_session(mocker=mocker).return_value.client.return_value
    bucket = open_bucket(store_target=fake_target(), credentials=CredentialSource.PROFILE)
    client.put_object.side_effect = [
        client_error(code='ConditionalRequestConflict', status=409),
        client_error(code='PreconditionFailed', status=412),
    ]
    assert bucket.put_if_absent(key='k', body=b'') is False
    assert client.put_object.call_count == 2
    client.put_object.reset_mock()
    client.put_object.side_effect = [
        client_error(code='ConditionalRequestConflict', status=409),
        client_error(code='ConditionalRequestConflict', status=409),
    ]
    with pytest.raises(StoreRequestError, match='ConditionalRequestConflict'):
        bucket.put_if_absent(key='k', body=b'')
    assert client.put_object.call_count == 2


LABEL = 'some-tool'


def report(*, outbox: Path, bucket: RowBucketFake) -> int:
    """Run the shared upload-and-report path against the fake.

    Returns:
        Its exit status.
    """
    return upload_and_report(
        store_target=fake_target(),
        outbox=outbox,
        label=LABEL,
        credentials=CredentialSource.PROFILE,
        bucket_opener=lambda: bucket,
    )


def test_the_shared_report_counts_what_went_up(
    tmp_path: Path, account_checked: Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """Success: one line with the label and the three counts, exit 0, the outbox empty."""
    del account_checked
    write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)
    assert report(outbox=tmp_path, bucket=RowBucketFake()) == ExitCode.SUCCESS
    assert capsys.readouterr().out == f'{LABEL}: uploaded 1, already there 0, refused 0\n'
    assert list(tmp_path.iterdir()) == []


def test_the_shared_report_names_refused_files_and_where_they_stay(
    tmp_path: Path, account_checked: Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refusal: each file named, where it stays, the session that retries; UNUSABLE_INPUT."""
    del account_checked
    (tmp_path / 'stray.json').write_text('', encoding='utf-8')
    assert report(outbox=tmp_path, bucket=RowBucketFake()) == ExitCode.UNUSABLE_INPUT
    error = capsys.readouterr().err
    assert f'{LABEL}: refused stray.json' in error
    assert f'refused rows stay in {tmp_path}' in error
    assert UPLOAD_SESSION_COMMAND in error


@pytest.mark.parametrize(
    'failure',
    [
        CredentialsUnavailableError('expired'),
        WrongAccountError('different'),
        StoreRequestError(operation='put', subject='k', reason='EndpointConnectionError'),
        MissingRowError('k'),
    ],
)
def test_the_shared_report_keeps_the_rows_when_the_store_fails(
    tmp_path: Path,
    mocker: MockerFixture,
    capsys: pytest.CaptureFixture[str],
    failure: Exception,
) -> None:
    """Offline, logged out, another account: the rows stay and a retry is named."""
    mocker.patch('scripts.performance_store.check_account', side_effect=failure)
    path = write_row_files(rows=[timed_row(minute=0)], directory=tmp_path)[0]
    assert report(outbox=tmp_path, bucket=RowBucketFake()) == ExitCode.SERVICE_UNAVAILABLE
    error = capsys.readouterr().err
    assert path.exists()
    assert str(failure) in error
    assert f'they stay in {tmp_path}' in error
    assert UPLOAD_SESSION_COMMAND in error


def test_the_shared_report_stops_on_a_conflict_without_suggesting_a_retry(
    tmp_path: Path, account_checked: Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """A different row under a key: a retry cannot help, so UNUSABLE_INPUT and the file stays."""
    del account_checked
    row = timed_row(minute=0)
    path = write_row_files(rows=[row], directory=tmp_path)[0]
    bucket = RowBucketFake()
    bucket.objects[row_key(row=row)] = b'another row\n'
    assert report(outbox=tmp_path, bucket=bucket) == ExitCode.UNUSABLE_INPUT
    error = capsys.readouterr().err
    assert path.exists()
    assert 'never replaced' in error
    assert f'the file stays in {tmp_path}' in error
    assert UPLOAD_SESSION_COMMAND not in error


def test_the_upload_command_reports_through_the_shared_path(
    tmp_path: Path,
    mocker: MockerFixture,
    command_environment: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``performance-upload`` says where refused rows stay, like the measuring scripts do."""
    del command_environment
    mocker.patch('scripts.performance_store.open_bucket', return_value=RowBucketFake())
    mocker.patch('scripts.performance_store.check_account')
    (tmp_path / 'stray.json').write_text('', encoding='utf-8')
    assert main(['upload', '--outbox', str(tmp_path)]) == ExitCode.UNUSABLE_INPUT
    shown = capsys.readouterr()
    assert shown.out.startswith('performance-upload: uploaded 0')
    assert f'refused rows stay in {tmp_path}' in shown.err


def test_a_known_directory_is_the_prefix_inside_the_mirror(tmp_path: Path) -> None:
    """Where ``sync_down`` writes a prefix's keys, so the engine reads them as known."""
    prefix = machine_prefix(
        platform='macos-arm64', machine_slug='apple-m4-max', code_tree=CODE_TREE
    )
    assert prefix_directory(mirror=tmp_path, prefix=prefix) == tmp_path / prefix.rstrip('/')
    bucket = RowBucketFake()
    key = f'{prefix}{RECORDING_SLUG}/{MEASURED_DIGITS}.json'
    bucket.objects[key] = b'row\n'
    sync_down(bucket=bucket, destination=tmp_path, prefix=prefix)
    assert (prefix_directory(mirror=tmp_path, prefix=prefix) / RECORDING_SLUG).is_dir()


def mirror_rows(*, mirror: Path, rows: list[LedgerRow]) -> None:
    """Fill a mirror as ``sync_down`` does: each row at its key."""
    for row in rows:
        path = mirror / row_key(row=row)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ledger_text(rows=[row]), encoding='utf-8')


def check_published(
    *, mirror: Path, published: list[LedgerRow], mocker: MockerFixture, arguments: list[str] | None
) -> int:
    """Run ``check-published`` against a mirror, with a published ledger holding ``published``.

    Returns:
        The exit status.

    """
    mocker.patch(
        'scripts.performance_store.published_ledger_text',
        return_value=ledger_text(rows=published),
    )
    return main(['check-published', '--mirror', str(mirror), *(arguments or [])])


def test_a_missing_machine_and_recording_stops_the_deploy(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """The count is not lower, yet a Pi's recording the site shows has no synced row."""
    mirror_rows(mirror=tmp_path, rows=[timed_row(minute=0), timed_row(minute=1)])

    status = check_published(
        mirror=tmp_path, published=[timed_row(minute=0), pi_row()], mocker=mocker, arguments=None
    )

    assert status != ExitCode.SUCCESS
    shown = capsys.readouterr()
    assert 'the published ledger holds 1 rows the synced copy lacks' in shown.err
    assert pi_row().key in shown.err


def test_a_lower_count_stops_the_deploy(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """A sync that stopped halfway (the network dropped) leaves fewer rows than the site shows."""
    mirror_rows(mirror=tmp_path, rows=[timed_row(minute=0)])

    status = check_published(
        mirror=tmp_path,
        published=[timed_row(minute=0), timed_row(minute=1)],
        mocker=mocker,
        arguments=None,
    )

    assert status == ExitCode.UNUSABLE_INPUT
    shown = capsys.readouterr()
    assert 'the published ledger holds 1 rows the synced copy lacks' in shown.err
    assert timed_row(minute=1).key in shown.err
    assert not shown.out


def test_allow_fewer_rows_passes_it_and_says_why(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """A deliberate removal: the hand-run deploy names the problems as a warning and goes on."""
    mirror_rows(mirror=tmp_path, rows=[timed_row(minute=0)])

    status = check_published(
        mirror=tmp_path,
        published=[timed_row(minute=0), pi_row()],
        mocker=mocker,
        arguments=['--allow-fewer-rows'],
    )

    assert status == ExitCode.SUCCESS
    shown = capsys.readouterr()
    assert 'warning: --allow-fewer-rows' in shown.err
    assert 'the published ledger holds 1 rows the synced copy lacks' in shown.err
    assert pi_row().key in shown.err


def test_a_relabelled_published_row_counts_as_its_synced_row(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """The site shows a row relabelled with its main commit: same key, other bytes, no loss."""
    synced = timed_row(minute=0)
    relabelled = synced.model_copy(update={'code_tree': None, 'frame_count': 99})
    assert relabelled.key == synced.key
    assert ledger_text(rows=[relabelled]) != ledger_text(rows=[synced])
    mirror_rows(mirror=tmp_path, rows=[synced])

    status = check_published(mirror=tmp_path, published=[relabelled], mocker=mocker, arguments=None)

    assert status == ExitCode.SUCCESS
    assert not capsys.readouterr().err


def test_a_lost_row_is_not_hidden_by_a_newer_one(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """Published minutes 0 and 1, synced 0 and 2: the count and the pairs match, a row is lost.

    A Pi uploading during a deploy adds a newer row to the synced copy while a sync that stopped
    early lacks an older one (review of 2026-12-28).
    """
    mirror_rows(mirror=tmp_path, rows=[timed_row(minute=0), timed_row(minute=2)])

    status = check_published(
        mirror=tmp_path,
        published=[timed_row(minute=0), timed_row(minute=1)],
        mocker=mocker,
        arguments=None,
    )

    assert status == ExitCode.UNUSABLE_INPUT
    shown = capsys.readouterr()
    assert timed_row(minute=1).key in shown.err
    assert timed_row(minute=2).key not in shown.err


def test_many_lost_rows_are_named_up_to_a_limit(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """The problem counts every lost row and names the first few."""
    lost = [timed_row(minute=minute) for minute in range(1, 9)]
    mirror_rows(mirror=tmp_path, rows=[timed_row(minute=0)])

    status = check_published(
        mirror=tmp_path,
        published=[timed_row(minute=0), *lost],
        mocker=mocker,
        arguments=None,
    )

    assert status == ExitCode.UNUSABLE_INPUT
    shown = capsys.readouterr().err
    assert 'the published ledger holds 8 rows the synced copy lacks' in shown
    assert 'and 3 more' in shown


def test_a_moved_recording_is_not_a_lost_row(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """The synced row is at the recording's new path, the published at its old: not a loss."""
    synced = timed_row(minute=0)
    old_path = 'old/place/golden.jsonl.gz'
    published = synced.model_copy(update={'recording': old_path})
    mirror_rows(mirror=tmp_path, rows=[synced])
    settings = load_project_settings(project_root=performance_store.PROJECT_ROOT)
    mocker.patch(
        'scripts.performance_store.load_project_settings',
        return_value=settings.model_copy(
            update={'recording_renames': {old_path: synced.recording}}
        ),
    )

    assert (
        check_published(mirror=tmp_path, published=[published], mocker=mocker, arguments=None) == 0
    )
    assert not capsys.readouterr().err
    # Without the rename the same rows are a loss: the test holds the rename's effect
    mocker.patch('scripts.performance_store.load_project_settings', return_value=settings)
    assert (
        check_published(mirror=tmp_path, published=[published], mocker=mocker, arguments=None)
        == ExitCode.UNUSABLE_INPUT
    )


@pytest.mark.parametrize('arguments', [None, ['--allow-fewer-rows']])
def test_a_missing_published_ledger_is_refused_not_passed(
    tmp_path: Path,
    mocker: MockerFixture,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str] | None,
) -> None:
    """With no gh-pages ledger here, nothing can be compared: say so, never pass vacuously."""
    mirror_rows(mirror=tmp_path, rows=[timed_row(minute=0)])

    status = check_published(mirror=tmp_path, published=[], mocker=mocker, arguments=arguments)

    assert status == ExitCode.UNUSABLE_INPUT
    shown = capsys.readouterr().err
    assert 'missing or empty' in shown
    assert 'git fetch origin gh-pages' in shown


def test_check_published_calls_no_aws(
    tmp_path: Path,
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pull request's tooling has no target set, and the check needs none."""
    monkeypatch.delenv(ACCOUNT_VARIABLE, raising=False)
    monkeypatch.delenv(BUCKET_VARIABLE, raising=False)
    open_bucket_call = mocker.patch('scripts.performance_store.open_bucket')

    mirror_rows(mirror=tmp_path, rows=[timed_row(minute=0)])

    assert (
        check_published(
            mirror=tmp_path, published=[timed_row(minute=0)], mocker=mocker, arguments=None
        )
        == 0
    )
    open_bucket_call.assert_not_called()


ACCOUNT = '123456789012'


def tracked_repository(*, tmp_path: Path, contents: dict[str, str]) -> Path:
    """Return a git repository tracking these files.

    Returns:
        The repository.

    """
    repository = tmp_path / 'repository'
    repository.mkdir()
    git(repository=repository, arguments=['init', '--quiet'])
    for name, text in contents.items():
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    git(repository=repository, arguments=['add', '.'])
    return repository


def test_check_no_account_finds_the_number_in_a_built_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The built site names the account: the deploy stops, naming the page."""
    monkeypatch.setenv(ACCOUNT_VARIABLE, ACCOUNT)
    repository = tracked_repository(tmp_path=tmp_path, contents={'README': 'clean\n'})
    site = tmp_path / 'site'
    (site / 'quality').mkdir(parents=True)
    (site / 'quality' / 'performance.html').write_text(
        f'<p>bucket in {ACCOUNT}</p>', encoding='utf-8'
    )
    (site / 'index.html').write_text('<p>clean</p>', encoding='utf-8')

    status = main(['check-no-account', '--site', str(site), '--repository', str(repository)])

    assert status == ExitCode.UNUSABLE_INPUT
    shown = capsys.readouterr()
    assert 'quality/performance.html' in shown.err
    assert 'index.html' not in shown.err.replace('performance', '')


def test_check_no_account_names_files_but_never_the_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A tracked file holds the account: its name is printed, the number never is."""
    monkeypatch.setenv(ACCOUNT_VARIABLE, ACCOUNT)
    repository = tracked_repository(
        tmp_path=tmp_path,
        contents={'notes/stack.txt': f'deployed to {ACCOUNT}\n', 'README': 'clean\n'},
    )

    status = main(['check-no-account', '--repository', str(repository)])

    assert status == ExitCode.UNUSABLE_INPUT
    shown = capsys.readouterr()
    assert 'notes/stack.txt' in shown.err
    assert ACCOUNT not in shown.err + shown.out
    assert 'README' not in shown.err


def test_check_no_account_passes_a_clean_repository_and_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing names it: exit 0, and still the number is never printed."""
    monkeypatch.setenv(ACCOUNT_VARIABLE, ACCOUNT)
    repository = tracked_repository(tmp_path=tmp_path, contents={'README': 'clean\n'})
    site = tmp_path / 'site'
    site.mkdir()
    (site / 'index.html').write_bytes(b'\x00\xffbinary but clean')

    status = main(['check-no-account', '--site', str(site), '--repository', str(repository)])

    assert status == ExitCode.SUCCESS
    assert ACCOUNT not in ''.join(capsys.readouterr())


def test_check_no_account_finds_it_in_a_binary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A built asset is searched as bytes: a font or image holding the number counts."""
    monkeypatch.setenv(ACCOUNT_VARIABLE, ACCOUNT)
    repository = tracked_repository(tmp_path=tmp_path, contents={'README': 'clean\n'})
    site = tmp_path / 'site'
    site.mkdir()
    (site / 'data.bin').write_bytes(b'\x00\xff' + ACCOUNT.encode() + b'\x00')

    status = main(['check-no-account', '--site', str(site), '--repository', str(repository)])

    assert status == ExitCode.UNUSABLE_INPUT
    assert 'data.bin' in capsys.readouterr().err


def test_check_no_account_refuses_without_the_account_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no account to look for, a pass would mean nothing: the check refuses."""
    monkeypatch.delenv(ACCOUNT_VARIABLE, raising=False)
    repository = tracked_repository(tmp_path=tmp_path, contents={'README': 'clean\n'})

    status = main(['check-no-account', '--repository', str(repository)])

    assert status == ExitCode.OPTIONS_REFUSED
    assert ACCOUNT_VARIABLE in capsys.readouterr().err
