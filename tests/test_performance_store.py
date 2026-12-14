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
    ACCOUNT_VARIABLE,
    BUCKET_VARIABLE,
    HISTORY_TREE,
    ROWS_PREFIX,
    CredentialSource,
    CredentialsUnavailableError,
    MissingRowError,
    MissingTargetSettingError,
    RowKeyParts,
    StoreTarget,
    UnkeyableRowError,
    WrongAccountError,
    check_account,
    machine_prefix,
    open_bucket,
    parse_row_key,
    platform_slug,
    row_key,
    target,
    this_machine_prefix,
)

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
