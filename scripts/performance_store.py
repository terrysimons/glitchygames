"""The performance store: measured rows kept in S3, one object per row.

Plan: plans/2026-12-12-performance-data-in-s3-3-store.md. This module builds (and reads back)
the S3 key of each measured row:

    ``replay-rows/v1/<platform>/<machine-slug>/<code_tree>/<recording-slug>/<timestamp>.json``

- ``<platform>``: ``<os>-<arch>`` from the run's platform string (``macos-arm64``).
- ``<machine-slug>``: the row's machine label (its CPU model) as a file-name part
  (``apple-m4-max``).
- ``<code_tree>``: the row's full code tree; ``history`` for a row with none.
- ``<recording-slug>``: the recording, without ``.jsonl.gz``, as a file-name part.
- ``<timestamp>``: the digits of the run's ``measured_at``, as ``row_file_name`` makes them.

The target and the credentials (the plan's Global Constraints):

- The account number and the bucket name are read only by ``target()``, from the environment
  (``GLITCHYGAMES_AWS_ACCOUNT_ID``, the variable the website's stack reads too, and
  ``GLITCHYGAMES_PERFORMANCE_BUCKET``): never a default, never in a tracked file, never printed.
- Every write first runs ``check_account`` (``sts get-caller-identity``), and every S3 request
  carries ``ExpectedBucketOwner``.
- Locally the ``glitchygames`` profile is named explicitly. Verified in this repository's
  botocore 1.44.23, ``botocore/credentials.py``, ``create_credential_resolver``: line 95 sets
  ``disable_env_vars`` when the session's ``profile`` was given explicitly, and lines 154 to 170
  (``if disable_env_vars: ... providers.remove(env_provider)``) remove ``EnvProvider`` from the
  chain then (debug log "Skipping environment variable
  credential check because profile name was explicitly set."). So ``AWS_ACCESS_KEY_ID`` and
  ``AWS_SECRET_ACCESS_KEY`` exported by a shell are ignored (the one exception, per that
  comment, is all three of those and ``AWS_PROFILE`` set, which a profile named in code is not).
  ``boto3.Session(profile_name=...)`` sets that explicit profile.
- In CircleCI (``CredentialSource.WEB_IDENTITY``) there is no profile, and the default chain puts
  the environment provider first, so ``make_session`` removes it from the chain
  (the session's ``credential_provider`` component, ``remove('env')``): web identity
  (``AWS_ROLE_ARN`` and ``AWS_WEB_IDENTITY_TOKEN_FILE``) is the provider used whatever keys are
  exported.
- Our errors (``StoreRequestError``, ``CredentialsUnavailableError``) name the operation and the
  key (or prefix) and never the bucket or the account, and are raised ``from None`` so botocore's
  message (which holds the endpoint URL, so the bucket) stays out of the traceback. botocore's own
  DEBUG logging does name the bucket (and sends the owner header), so ``botocore`` and ``boto3``
  loggers must stay above DEBUG wherever the store runs.
"""

from __future__ import annotations

import base64
import os
import re
from contextlib import contextmanager
from enum import StrEnum
from typing import TYPE_CHECKING, Final, Protocol, cast

import boto3
import botocore.session
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    CredentialRetrievalError,
    LoginError,
    NoCredentialsError,
    PartialCredentialsError,
    SSOError,
    TokenRetrievalError,
)
from pydantic import BaseModel, ConfigDict, Field

from glitchygames.recording_metrics import LedgerRow, file_name_part
from glitchygames.replay import processing
from glitchygames.replay.tools import measure

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

REGION: Final = 'us-east-1'
PROFILE_NAME: Final = 'glitchygames'
ACCOUNT_VARIABLE: Final = 'GLITCHYGAMES_AWS_ACCOUNT_ID'
BUCKET_VARIABLE: Final = 'GLITCHYGAMES_PERFORMANCE_BUCKET'
WEB_IDENTITY_VARIABLES: Final = ('AWS_ROLE_ARN', 'AWS_WEB_IDENTITY_TOKEN_FILE')
ACCOUNT_PATTERN: Final = re.compile(r'[0-9]{12}')
LOGIN_COMMAND: Final = f'aws login --region {REGION} --profile {PROFILE_NAME}'
WHERE_TO_SET: Final = '.envrc.local locally, or the CircleCI context'
PRECONDITION_FAILED_CODES: Final = frozenset({'PreconditionFailed', '412'})
MISSING_KEY_CODES: Final = frozenset({'NoSuchKey', 'NotFound', '404'})
# What the credentials' own failures look like (botocore exceptions and STS/S3 error codes)
CREDENTIAL_ERRORS: Final = (
    LoginError,
    NoCredentialsError,
    PartialCredentialsError,
    CredentialRetrievalError,
    TokenRetrievalError,
    SSOError,
)
CREDENTIAL_ERROR_CODES: Final = frozenset({
    'ExpiredToken',
    'ExpiredTokenException',
    'InvalidClientTokenId',
    'InvalidAccessKeyId',
    'UnrecognizedClientException',
    'InvalidToken',
})

ROWS_PREFIX = 'replay-rows/v1/'
HISTORY_TREE = 'history'
ROW_KEY_SUFFIX = '.json'
KEY_PART_COUNT = 5
CODE_TREE_PATTERN = re.compile(r'[0-9a-f]{40}')

# The architectures a platform string names (``platform.platform()`` spells them these ways)
KNOWN_ARCHITECTURES = frozenset({
    'arm64',
    'aarch64',
    'x86_64',
    'amd64',
    'x86',
    'i386',
    'i686',
    'armv6l',
    'armv7l',
    'riscv64',
    'ppc64le',
    's390x',
})


class UnkeyableRowError(ValueError):
    """A row or key that does not fit the store's key layout."""


class RowKeyParts(BaseModel):
    """The parts of a row's key.

    Attributes:
        platform: ``<os>-<arch>``.
        machine_slug: The machine label as a file-name part.
        code_tree: The full code tree, or ``history``.
        recording_slug: The recording as a file-name part.
        timestamp: The digits of the run's ``measured_at``.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    platform: str
    machine_slug: str
    code_tree: str
    recording_slug: str
    timestamp: str


def platform_slug(*, machine: str) -> str:
    """Return ``<os>-<arch>`` from a platform string (``MeasurementRun.machine``).

    Args:
        machine: The platform string, e.g. ``macOS-27.2.1-arm64-arm-64bit-Mach-O``.

    Returns:
        The slug, e.g. ``macos-arm64``.

    Raises:
        UnkeyableRowError: The string names no known architecture.

    """
    parts = machine.lower().split('-')
    architecture = next((part for part in parts[1:] if part in KNOWN_ARCHITECTURES), None)
    if architecture is None or not parts[0]:
        message = f'{machine}: names no architecture, so the row has no platform'
        raise UnkeyableRowError(message)
    return f'{parts[0]}-{architecture}'


def machine_prefix(*, platform: str, machine_slug: str, code_tree: str) -> str:
    """Return the key prefix of one machine's rows for one code tree.

    Returns:
        The prefix, ending in ``/``.

    """
    return f'{ROWS_PREFIX}{platform}/{machine_slug}/{code_tree}/'


def row_key(*, row: LedgerRow) -> str:
    """Return the S3 key of a row.

    Returns:
        The key.

    Raises:
        UnkeyableRowError: The platform or a key part (machine, recording, timestamp) is empty.

    """
    machine_slug = file_name_part(row.machine)
    recording = file_name_part(row.recording.removesuffix('.jsonl.gz'))
    timestamp = re.sub(r'[^0-9]', '', row.run.measured_at)
    for field, value in (
        ('machine slug', machine_slug),
        ('recording slug', recording),
        ('timestamp', timestamp),
    ):
        if not value:
            message = f'{row.key}: its {field} is empty, so the key would hold //'
            raise UnkeyableRowError(message)
    prefix = machine_prefix(
        platform=platform_slug(machine=row.run.machine),
        machine_slug=machine_slug,
        code_tree=HISTORY_TREE if row.code_tree is None else row.code_tree,
    )
    return f'{prefix}{recording}/{timestamp}{ROW_KEY_SUFFIX}'


def this_machine_prefix(*, code_tree: str) -> str:
    """Return the key prefix of this machine's rows for a code tree (before it has any rows).

    Returns:
        The prefix, ending in ``/``.

    """
    return machine_prefix(
        platform=platform_slug(machine=processing.machine_description()),
        machine_slug=file_name_part(measure.this_machine()),
        code_tree=code_tree,
    )


def parse_row_key(*, key: str) -> RowKeyParts:
    """Return a row key's parts.

    Returns:
        The parts.

    Raises:
        UnkeyableRowError: The key is not one ``row_key`` makes.

    """
    parts = key.removeprefix(ROWS_PREFIX).removesuffix(ROW_KEY_SUFFIX).split('/')
    if (
        not key.startswith(ROWS_PREFIX)
        or not key.endswith(ROW_KEY_SUFFIX)
        or len(parts) != KEY_PART_COUNT
        or not all(parts)
        or not (parts[2] == HISTORY_TREE or CODE_TREE_PATTERN.fullmatch(parts[2]))
    ):
        message = f'{key}: not a row key ({ROWS_PREFIX}<platform>/.../<timestamp>.json)'
        raise UnkeyableRowError(message)
    platform, machine_slug, code_tree, recording_slug, timestamp = parts
    return RowKeyParts(
        platform=platform,
        machine_slug=machine_slug,
        code_tree=code_tree,
        recording_slug=recording_slug,
        timestamp=timestamp,
    )


class S3Client(Protocol):
    """The slice of boto3's S3 client the store uses (boto3 ships no type information)."""

    def put_object(self, **request: object) -> object:
        """Store an object."""
        ...

    def get_object(self, **request: object) -> Mapping[str, object]:
        """Return an object and its body."""
        ...

    def list_objects_v2(self, **request: object) -> Mapping[str, object]:
        """Return one page of keys."""
        ...

    def head_object(self, **request: object) -> Mapping[str, object]:
        """Return an object's metadata."""
        ...


class StsClient(Protocol):
    """The slice of boto3's STS client the store uses."""

    def get_caller_identity(self) -> Mapping[str, object]:
        """Return the account of the credentials in use."""
        ...


class ClientSession(Protocol):
    """The slice of ``boto3.Session`` the store uses."""

    def client(self, service_name: str) -> object:
        """Return a client for a service."""
        ...


class CredentialChain(Protocol):
    """botocore's ``CredentialResolver``: the providers tried in order."""

    def remove(self, name: str) -> bool:
        """Drop a provider from the chain."""
        ...


class BotocoreSession(Protocol):
    """The slice of ``botocore.session.Session`` the store uses."""

    def set_config_variable(self, logical_name: str, value: object) -> None:
        """Set a configuration variable."""
        ...

    def get_component(self, name: str) -> object:
        """Return a component (built on first use, then kept)."""
        ...


class ReadableBody(Protocol):
    """A response body (botocore's ``StreamingBody``)."""

    def read(self) -> bytes:
        """Return every byte."""
        ...


class MissingTargetSettingError(RuntimeError):
    """A setting naming the store's target is unset, empty or malformed."""


class ResponseDetails(BaseModel):
    """What S3 sent about a request that helps an AWS support case (no bucket, no account).

    Attributes:
        http_status: The HTTP status.
        request_id: S3's request ID.
        extended_request_id: S3's extended request ID (``HostId``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    http_status: int | None = None
    request_id: str | None = None
    extended_request_id: str | None = None


class StoreRequestError(RuntimeError):
    """A request to the bucket (or STS) failed.

    The message names the operation, the key, what happened (the error code, or the kind of
    error) and, when S3 sent them, the HTTP status and request IDs (for an AWS support case);
    never the bucket or the account. A HEAD has no body, so botocore reports its refusals by
    status as the code (``'403'``, ``'404'``): branch on ``http_status``, not on ``reason``.

    Attributes:
        operation: ``put``, ``get``, ``head``, ``list``, ``open s3 client`` or
            ``sts get-caller-identity``.
        reason: The S3 or STS error code, or the name of botocore's error class.
        http_status: The HTTP status, None for an error that never reached the service.
        request_id: S3's request ID, if it sent one.
        extended_request_id: S3's extended request ID (``HostId``), if it sent one.

    """

    def __init__(
        self,
        *,
        operation: str,
        subject: str,
        reason: str,
        details: ResponseDetails | None = None,
    ) -> None:
        """Build the message from the operation, its key or prefix, and the reason."""
        known = details or ResponseDetails()
        shown = [
            detail
            for detail in (
                None if known.http_status is None else f'HTTP {known.http_status}',
                None if known.request_id is None else f'request ID {known.request_id}',
                None
                if known.extended_request_id is None
                else f'extended ID {known.extended_request_id}',
            )
            if detail is not None
        ]
        suffix = f' ({", ".join(shown)})' if shown else ''
        where = f'{operation} {subject}' if subject else operation
        super().__init__(f'{where}: {reason}{suffix}')
        self.operation = operation
        self.reason = reason
        self.http_status = known.http_status
        self.request_id = known.request_id
        self.extended_request_id = known.extended_request_id


class WrongAccountError(RuntimeError):
    """The credentials belong to an account other than the store's."""


class CredentialsUnavailableError(RuntimeError):
    """The credentials are missing, expired or not set up."""


class MissingRowError(LookupError):
    """The bucket holds no object under a key."""


class CredentialSource(StrEnum):
    """Where the credentials come from."""

    PROFILE = 'profile'
    WEB_IDENTITY = 'web-identity'


class StoreTarget(BaseModel):
    """The AWS account and bucket the store writes to.

    Neither value shows in ``repr`` or ``str``, so logging the object prints neither.

    Attributes:
        account_id: The 12-digit AWS account number.
        bucket: The bucket name.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    account_id: str = Field(repr=False)
    bucket: str = Field(repr=False)


def target(*, environment: Mapping[str, str] | None = None) -> StoreTarget:
    """Read the store's target from the environment (``os.environ`` at call time by default).

    Args:
        environment: The variables to read instead of ``os.environ``.

    Returns:
        The target.

    Raises:
        MissingTargetSettingError: A variable is unset or empty, or the account is not 12 digits.

    """
    variables = os.environ if environment is None else environment
    missing = [name for name in (ACCOUNT_VARIABLE, BUCKET_VARIABLE) if not variables.get(name)]
    if missing:
        message = f'unset or empty: {", ".join(missing)}; set it in {WHERE_TO_SET}'
        raise MissingTargetSettingError(message)
    account_id = variables[ACCOUNT_VARIABLE]
    if not ACCOUNT_PATTERN.fullmatch(account_id):
        message = f'{ACCOUNT_VARIABLE} is not a 12-digit account number'
        raise MissingTargetSettingError(message)
    return StoreTarget(account_id=account_id, bucket=variables[BUCKET_VARIABLE])


class RowBucket(Protocol):
    """The bucket's operations the store needs."""

    def put_if_absent(self, *, key: str, body: bytes) -> bool:
        """Store the body unless the key exists.

        Returns:
            False when the key exists.

        """
        ...

    def get(self, *, key: str) -> bytes:
        """Return the object's bytes."""
        ...

    def list_keys(self, *, prefix: str) -> list[str]:
        """Return every key under the prefix."""
        ...

    def sha256_of(self, *, key: str) -> str | None:
        """Return the object's stored SHA-256 checksum, hex (None when it has none)."""
        ...


def make_session(*, credentials: CredentialSource) -> ClientSession:
    """Return the boto3 session for a credential source.

    The profile is always named, so botocore ignores any ``AWS_ACCESS_KEY_ID`` and
    ``AWS_SECRET_ACCESS_KEY`` the shell exports (see the module docstring).

    Returns:
        The session.

    Raises:
        CredentialsUnavailableError: The profile does not exist, or a web-identity variable is
            unset.

    """
    if credentials is CredentialSource.PROFILE:
        try:
            return cast(
                'ClientSession', boto3.Session(profile_name=PROFILE_NAME, region_name=REGION)
            )
        except BotoCoreError as error:
            message = f'the {PROFILE_NAME} profile is not set up: run {LOGIN_COMMAND}'
            raise CredentialsUnavailableError(message) from error
    unset = [name for name in WEB_IDENTITY_VARIABLES if not os.environ.get(name)]
    if unset:
        message = f'web-identity credentials need {", ".join(unset)} (CircleCI sets them)'
        raise CredentialsUnavailableError(message)
    # The default chain tries exported access keys before web identity: drop them from it
    botocore_session = cast('BotocoreSession', botocore.session.Session())
    botocore_session.set_config_variable('region', REGION)
    cast('CredentialChain', botocore_session.get_component('credential_provider')).remove('env')
    return cast(
        'ClientSession', boto3.Session(botocore_session=botocore_session, region_name=REGION)
    )


def error_code(*, error: ClientError) -> str:
    """Return the S3 or STS error code of a ``ClientError``.

    Returns:
        The code, empty when the response has none.

    """
    response = cast('Mapping[str, Mapping[str, str]]', error.response)
    return response.get('Error', {}).get('Code', '')


def reason_for(*, error: BotoCoreError | ClientError) -> str:
    """Return what to say happened: the error code, or the name of botocore's error class.

    Never botocore's message: for a connection error it holds the endpoint URL (the bucket).

    Returns:
        The reason.

    """
    if isinstance(error, ClientError):
        return error_code(error=error) or type(error).__name__
    return type(error).__name__


def details_of(*, error: BotoCoreError | ClientError) -> ResponseDetails:
    """Return the status and request IDs S3 sent with an error (none for a botocore error).

    Returns:
        The details.

    """
    if not isinstance(error, ClientError):
        return ResponseDetails()
    response = cast('Mapping[str, Mapping[str, object]]', error.response)
    metadata = response.get('ResponseMetadata', {})
    status = metadata.get('HTTPStatusCode')
    request_id = metadata.get('RequestId')
    extended_request_id = metadata.get('HostId')
    return ResponseDetails(
        http_status=status if isinstance(status, int) else None,
        request_id=request_id if isinstance(request_id, str) else None,
        extended_request_id=extended_request_id if isinstance(extended_request_id, str) else None,
    )


@contextmanager
def translating_errors(*, operation: str, subject: str) -> Generator[None]:
    """Turn botocore's errors into ``StoreRequestError`` with a message free of the bucket.

    Raises:
        StoreRequestError: botocore or S3 failed.

    """
    try:
        yield
    except (BotoCoreError, ClientError) as error:
        raise StoreRequestError(
            operation=operation,
            subject=subject,
            reason=reason_for(error=error),
            details=details_of(error=error),
        ) from None


def raise_if_missing(*, error: ClientError, key: str) -> None:
    """Raise ``MissingRowError`` when the error says the key does not exist.

    Raises:
        MissingRowError: The error is S3's NoSuchKey or a HEAD's 404.

    """
    if error_code(error=error) in MISSING_KEY_CODES:
        raise MissingRowError(key) from error


class Boto3RowBucket:
    """A ``RowBucket`` over boto3's S3 client; every request names the expected owner."""

    def __init__(self, *, session: ClientSession, store_target: StoreTarget) -> None:
        """Make the S3 client and keep the arguments every request carries."""
        with translating_errors(operation='open s3 client', subject=''):
            self._client = cast('S3Client', session.client('s3'))
        self._request: dict[str, object] = {
            'Bucket': store_target.bucket,
            'ExpectedBucketOwner': store_target.account_id,
        }

    def put_if_absent(self, *, key: str, body: bytes) -> bool:
        """Store the body unless the key exists (``If-None-Match: *``), with a SHA-256 checksum.

        Returns:
            False when S3 answers 412.

        Raises:
            ClientError: An S3 refusal other than the one answered; ``translating_errors``
                turns it into a ``StoreRequestError``.

        """
        with translating_errors(operation='put', subject=key):
            try:
                self._client.put_object(
                    **self._request,
                    Key=key,
                    Body=body,
                    IfNoneMatch='*',
                    ChecksumAlgorithm='SHA256',
                )
            except ClientError as error:
                if error_code(error=error) in PRECONDITION_FAILED_CODES:
                    return False
                raise
        return True

    def get(self, *, key: str) -> bytes:
        """Return the object's bytes.

        A key that does not exist is a ``MissingRowError`` (via ``raise_if_missing``).

        Returns:
            The body.

        Raises:
            ClientError: An S3 refusal other than the one answered; ``translating_errors``
                turns it into a ``StoreRequestError``.

        """
        with translating_errors(operation='get', subject=key):
            try:
                response = self._client.get_object(**self._request, Key=key)
            except ClientError as error:
                raise_if_missing(error=error, key=key)
                raise
            return cast('ReadableBody', response['Body']).read()

    def list_keys(self, *, prefix: str) -> list[str]:
        """Return every key under the prefix, following the continuation tokens.

        Returns:
            The keys.

        """
        keys: list[str] = []
        continuation: dict[str, str] = {}
        with translating_errors(operation='list', subject=prefix):
            while True:
                response = self._client.list_objects_v2(
                    **self._request, Prefix=prefix, **continuation
                )
                entries = cast('list[Mapping[str, str]]', response.get('Contents', []))
                keys.extend(entry['Key'] for entry in entries)
                if not response.get('IsTruncated'):
                    return keys
                continuation = {'ContinuationToken': str(response['NextContinuationToken'])}

    def sha256_of(self, *, key: str) -> str | None:
        """Return the object's stored SHA-256 checksum, hex.

        A key that does not exist is a ``MissingRowError`` (via ``raise_if_missing``).

        Returns:
            The checksum, or None when the object has none.

        Raises:
            ClientError: An S3 refusal other than the one answered; ``translating_errors``
                turns it into a ``StoreRequestError``.

        """
        with translating_errors(operation='head', subject=key):
            try:
                response = self._client.head_object(
                    **self._request, Key=key, ChecksumMode='ENABLED'
                )
            except ClientError as error:
                raise_if_missing(error=error, key=key)
                raise
            checksum = response.get('ChecksumSHA256')
            return None if checksum is None else base64.b64decode(str(checksum)).hex()


def open_bucket(*, store_target: StoreTarget, credentials: CredentialSource) -> RowBucket:
    """Open the store's bucket.

    Returns:
        The bucket; every request passes the target's bucket and ``ExpectedBucketOwner``.

    """
    session = make_session(credentials=credentials)
    return Boto3RowBucket(session=session, store_target=store_target)


def is_credential_error(*, error: BotoCoreError | ClientError) -> bool:
    """Whether the error says the credentials are missing, expired or invalid.

    Returns:
        True for a credential failure, False for a network or service one.

    """
    if isinstance(error, ClientError):
        return error_code(error=error) in CREDENTIAL_ERROR_CODES
    return isinstance(error, CREDENTIAL_ERRORS)


def check_account(*, store_target: StoreTarget, credentials: CredentialSource) -> None:
    """Refuse unless the credentials belong to the target's account (``sts get-caller-identity``).

    Raises:
        WrongAccountError: The accounts differ (neither number is in the message).
        CredentialsUnavailableError: The credentials are missing or expired (the profile source
            adds how to log in).
        StoreRequestError: STS failed for another reason (network, service).

    """
    session = make_session(credentials=credentials)
    try:
        sts = cast('StsClient', session.client('sts'))
        identity = sts.get_caller_identity()
    except (BotoCoreError, ClientError) as error:
        if not is_credential_error(error=error):
            raise StoreRequestError(
                operation='sts get-caller-identity',
                subject='',
                reason=reason_for(error=error),
                details=details_of(error=error),
            ) from None
        advice = f': run {LOGIN_COMMAND}' if credentials is CredentialSource.PROFILE else ''
        message = (
            f'the {credentials.value} credentials could not be used (missing or expired){advice}'
        )
        raise CredentialsUnavailableError(message) from None
    if identity.get('Account') != store_target.account_id:
        message = (
            f"the credentials are for a different account than the store's ({ACCOUNT_VARIABLE}); "
            f'the accounts differ. Credential source: {credentials.value}'
        )
        raise WrongAccountError(message)
