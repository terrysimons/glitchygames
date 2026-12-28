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
The command line (``python -m scripts.performance_store``), by sub-plan:

- ``upload`` and ``sync`` (sub-plan 3): the outbox up, the bucket's mirror down. ``sync
  --include-placements`` (the docs build, under the read role) also mirrors
  ``history/v1/placements.jsonl``.
- ``check-published [--mirror PATH] [--allow-fewer-rows]`` (sub-plan 5, decision 7; no AWS): stops
  when the mirror's rows are fewer than the ledger published on gh-pages, or lack a (machine,
  recording) it holds, comparing by ``LedgerRow.key``. ``--allow-fewer-rows`` is a hand-run
  deploy's way past a deliberate removal (``nox -s docs-deploy -- --allow-fewer-rows``).
- ``check-no-account [--site PATH] [--repository PATH]`` (sub-plan 5; no AWS): stops when
  ``GLITCHYGAMES_AWS_ACCOUNT_ID``'s number is in a tracked file or the built site, naming files
  only, never the number.

- Our errors (``StoreRequestError``, ``CredentialsUnavailableError``) name the operation and the
  key (or prefix) and never the bucket or the account, and are raised ``from None`` so botocore's
  message (which holds the endpoint URL, so the bucket) stays out of the traceback. botocore's own
  DEBUG logging does name the bucket (and sends the owner header), so ``botocore`` and ``boto3``
  loggers must stay above DEBUG wherever the store runs.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import re
import sys
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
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

from glitchygames.code_tree import run_git
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import (
    ROW_FILE_SUFFIX,
    LedgerRow,
    UnreadableRowFileError,
    file_name_part,
    ledger_text,
    parse_ledger,
    published_ledger_text,
    read_row_files_recursively,
)
from glitchygames.replay import processing
from glitchygames.replay.tools import measure
from glitchygames.replay.tools.settings import load_project_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping

REGION: Final = 'us-east-1'
PROFILE_NAME: Final = 'glitchygames'
ACCOUNT_VARIABLE: Final = 'GLITCHYGAMES_AWS_ACCOUNT_ID'
BUCKET_VARIABLE: Final = 'GLITCHYGAMES_PERFORMANCE_BUCKET'
WEB_IDENTITY_VARIABLES: Final = ('AWS_ROLE_ARN', 'AWS_WEB_IDENTITY_TOKEN_FILE')
ACCOUNT_PATTERN: Final = re.compile(r'[0-9]{12}')
LOGIN_COMMAND: Final = f'aws login --region {REGION} --profile {PROFILE_NAME}'
WHERE_TO_SET: Final = '.envrc.local locally, or the CircleCI context'
PRECONDITION_FAILED_CODES: Final = frozenset({'PreconditionFailed', '412'})
# S3's answer to a conditional put racing another on the same key: the put may be tried again
CONDITIONAL_CONFLICT_CODES: Final = frozenset({'ConditionalRequestConflict', '409'})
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
SYNC_PREFIX: Final = 'replay-rows/'
PLACEMENTS_KEY: Final = 'history/v1/placements.jsonl'
DEFAULT_OUTBOX: Final = '.cache/performance-outbox'
DEFAULT_MIRROR: Final = '.cache/performance-rows'
# This repository: the published ledger's ref is read from its settings (pyproject.toml)
PROJECT_ROOT: Final = Path(__file__).resolve().parent.parent
# The session that uploads what an earlier run left in the outbox (noxfile.py)
UPLOAD_SESSION_COMMAND: Final = 'nox -s performance-upload'
ACCESS_DENIED_STATUS: Final = 403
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


def is_code_tree_part(code_tree: str) -> bool:
    """Whether a key may hold this code tree: the one rule ``row_key`` and ``parse_row_key`` share.

    A git tree here is SHA-1, 40 lower-case hex digits; ``history`` is the part for rows with none.
    Anything else (a SHA-256 tree, upper case, a slash) would be written to the write-once bucket
    under a key the readers refuse, so it is refused before any request.

    Returns:
        True for 40 lower-case hex digits or ``history``.

    """
    return code_tree == HISTORY_TREE or CODE_TREE_PATTERN.fullmatch(code_tree) is not None


def machine_prefix(*, platform: str, machine_slug: str, code_tree: str) -> str:
    """Return the key prefix of one machine's rows for one code tree.

    Returns:
        The prefix, ending in ``/``.

    Raises:
        UnkeyableRowError: The code tree is not one a key may hold (``is_code_tree_part``).

    """
    if not is_code_tree_part(code_tree):
        message = f'{code_tree!r}: not a code tree a key may hold (40 lower-case hex digits)'
        raise UnkeyableRowError(message)
    return f'{ROWS_PREFIX}{platform}/{machine_slug}/{code_tree}/'


def prefix_directory(*, mirror: Path, prefix: str) -> Path:
    """Return the directory of the mirror that ``sync_down`` fills with a prefix's keys.

    A measuring run gives it to the engine as its known rows directory.

    Returns:
        ``<mirror>/<prefix without its trailing slash>``.

    """
    return mirror / prefix.rstrip('/')


def row_key(*, row: LedgerRow) -> str:
    """Return the S3 key of a row.

    Returns:
        The key.

    Raises:
        UnkeyableRowError: The platform or a key part (machine, recording, timestamp) is empty,
            or the code tree is not one a key may hold (``is_code_tree_part``).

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
        or not is_code_tree_part(parts[2])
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

        S3 answers 409 ``ConditionalRequestConflict`` when another conditional write to the key
        is under way (the master plan's spike): the put is tried once more, and a second 409 is
        raised (the file stays in the outbox, and a rerun retries it).

        Returns:
            False when S3 answers 412.

        Raises:
            ClientError: An S3 refusal other than the one answered; ``translating_errors``
                turns it into a ``StoreRequestError``.

        """
        with translating_errors(operation='put', subject=key):
            try:
                return self._put_once(key=key, body=body)
            except ClientError as error:
                if error_code(error=error) not in CONDITIONAL_CONFLICT_CODES:
                    raise
            return self._put_once(key=key, body=body)

    def _put_once(self, *, key: str, body: bytes) -> bool:
        """Send one conditional put.

        Returns:
            True when stored, False when S3 answers 412 (the key exists).

        Raises:
            ClientError: Any other refusal (the caller translates it).

        """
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


class ConflictingRowError(RuntimeError):
    """A different body is already stored under a row's key (rows are never overwritten)."""


class UploadResult(BaseModel):
    """What an upload did.

    Attributes:
        uploaded: Keys stored by this upload.
        already_there: Keys already stored with the same bytes (no-ops).
        refused: Row files left in the outbox, each as ``<file name>: <reason>``.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    uploaded: tuple[str, ...] = ()
    already_there: tuple[str, ...] = ()
    refused: tuple[str, ...] = ()


class SyncResult(BaseModel):
    """What a sync did.

    Attributes:
        downloaded: Objects written to the mirror.
        kept: Objects whose local file already had the same SHA-256.
        total: Objects the bucket holds under the synced keys.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    downloaded: int
    kept: int
    total: int


def stored_sha256(*, bucket: RowBucket, key: str) -> str:
    """Return the SHA-256 of a stored object (its checksum, else its bytes), hex.

    Returns:
        The hex digest.

    """
    checksum = bucket.sha256_of(key=key)
    if checksum is not None:
        return checksum
    return hashlib.sha256(bucket.get(key=key)).hexdigest()


def put_row(*, bucket: RowBucket, key: str, body: bytes) -> bool:
    """Store a row, or confirm the same bytes are already there.

    Returns:
        True when stored now, False when the same body was already stored.

    Raises:
        ConflictingRowError: A different body is stored under the key.

    """
    if bucket.put_if_absent(key=key, body=body):
        return True
    if stored_sha256(bucket=bucket, key=key) != hashlib.sha256(body).hexdigest():
        message = f'{key}: a different row is already stored under this key; it is never replaced'
        raise ConflictingRowError(message)
    return False


def confirm_rows(
    *,
    bucket: RowBucket,
    rows: Iterable[LedgerRow],
    uploaded: list[str],
    already_there: list[str],
) -> list[str]:
    """Put each row, or confirm it is already stored; collect the keys and the refusals.

    A 403 on the comparison is the safety net for a role that cannot read the stored row: that
    row is refused (its file stays), never guessed at.

    Args:
        bucket: The bucket.
        rows: The rows of one file.
        uploaded: Appended with the keys stored now.
        already_there: Appended with the keys already stored with the same bytes.

    Returns:
        The reason for each row refused (unkeyable, or its stored row unreadable for comparison).

    Raises:
        StoreRequestError: A request failed with anything but HTTP 403 on the comparison.

    """
    reasons: list[str] = []
    for row in rows:
        try:
            key = row_key(row=row)
            body = ledger_text(rows=[row]).encode('utf-8')
            (uploaded if put_row(bucket=bucket, key=key, body=body) else already_there).append(key)
        except UnkeyableRowError as error:
            reasons.append(str(error))
        except StoreRequestError as error:
            if error.http_status != ACCESS_DENIED_STATUS:
                raise
            reasons.append(f'the stored row could not be read to compare ({error})')
    return reasons


def delete_if_unchanged(*, path: Path, original_bytes: bytes) -> list[str]:
    """Delete a row file whose rows are all confirmed, unless its bytes changed since the read.

    A file already gone was deleted by an overlapping upload in this checkout (or by hand): its
    rows are confirmed in the bucket, so that is done, not an error.

    Returns:
        The reason the file was kept, if it was.

    """
    try:
        if path.read_bytes() != original_bytes:
            return ['the file changed during upload, so it was kept']
        path.unlink(missing_ok=True)
    except FileNotFoundError:
        return []
    except OSError as error:
        return [f'its rows are stored, but the file could not be deleted ({error})']
    return []


def upload_rows(
    *,
    outbox: Path,
    bucket: RowBucket,
    store_target: StoreTarget,
    credentials: CredentialSource,
) -> UploadResult:
    """Upload every row file of the outbox, deleting a file only once all its rows are confirmed.

    A row is confirmed when its put succeeded or the same bytes are already stored. A file with
    any row refused (unkeyable, no rows, stored row unreadable for comparison) stays whole in the
    outbox; its confirmed rows are no-ops on the rerun.

    Returns:
        The keys uploaded and already there, and the files refused with their reasons.

    A different body stored under a row's key raises ``ConflictingRowError`` (from ``put_row``;
    the file stays).

    A request failing for any reason but a refused HEAD (``confirm_rows``) propagates.

    """
    check_account(store_target=store_target, credentials=credentials)
    uploaded: list[str] = []
    already_there: list[str] = []
    refused: list[str] = []
    paths = sorted(outbox.glob(f'*{ROW_FILE_SUFFIX}')) if outbox.is_dir() else []
    for path in paths:
        file_name = path.name
        # One read per file: its rows and its unreadable-line count come from this one parse,
        # and the bytes are checked again before the file is deleted
        try:
            original_bytes = path.read_bytes()
            parsed = parse_ledger(text=original_bytes.decode('utf-8'))
        except (OSError, UnicodeDecodeError) as error:
            refused.append(f'{file_name}: the row file cannot be read ({error})')
            continue
        rows = parsed.rows
        reasons: list[str] = []
        if parsed.unreadable_lines:
            reasons.append(f'{parsed.unreadable_lines} lines could not be read')
        if not rows and not parsed.unreadable_lines:
            reasons.append('it holds no rows')
        reasons.extend(
            confirm_rows(bucket=bucket, rows=rows, uploaded=uploaded, already_there=already_there)
        )
        if not reasons:
            reasons.extend(delete_if_unchanged(path=path, original_bytes=original_bytes))
        if reasons:
            refused.append(f'{file_name}: {"; ".join(reasons)}')
    return UploadResult(
        uploaded=tuple(uploaded), already_there=tuple(already_there), refused=tuple(refused)
    )


def sync_down(
    *,
    bucket: RowBucket,
    destination: Path,
    prefix: str = SYNC_PREFIX,
    include_placements: bool = False,
) -> SyncResult:
    """Mirror the keys under the prefix locally, and the placements manifest only when asked.

    Args:
        bucket: The bucket.
        destination: The mirror's root; each key lands at ``<destination>/<key>``.
        prefix: The keys to mirror.
        include_placements: Also mirror ``history/v1/placements.jsonl`` when present. Only the
            docs build's sync passes True (the read role, sub-plan 5): the write role a measuring
            run uses cannot read ``history/*``, so measuring (``measure_staged``, a Pi's run,
            sub-plan 6's ``measure_main``) never asks for it.

    Returns:
        How many objects were downloaded, kept (same SHA-256) and held in all.

    Raises:
        UnkeyableRowError: A key would land outside the destination.

    """
    keys = bucket.list_keys(prefix=prefix)
    if (
        include_placements
        and PLACEMENTS_KEY not in keys
        and PLACEMENTS_KEY in bucket.list_keys(prefix=PLACEMENTS_KEY)
    ):
        keys.append(PLACEMENTS_KEY)
    root = destination.resolve()
    downloaded = 0
    kept = 0
    for key in keys:
        local = (destination / key).resolve()
        if '..' in key.split('/') or not local.is_relative_to(root) or local == root:
            message = f'{key}: this key would leave the destination'
            raise UnkeyableRowError(message)
        body: bytes | None = None
        if local.is_file():
            checksum = bucket.sha256_of(key=key)
            if checksum is None:
                body = bucket.get(key=key)
                checksum = hashlib.sha256(body).hexdigest()
            if hashlib.sha256(local.read_bytes()).hexdigest() == checksum:
                kept += 1
                continue
        if body is None:
            body = bucket.get(key=key)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(body)
        downloaded += 1
    return SyncResult(downloaded=downloaded, kept=kept, total=len(keys))


# What stops an upload without being a bug, and a retry may get past: the rows stay in the outbox
RETRYABLE_UPLOAD_FAILURES: Final = (
    CredentialsUnavailableError,
    WrongAccountError,
    StoreRequestError,
    MissingRowError,
)


def upload_and_report(
    *,
    store_target: StoreTarget,
    outbox: Path,
    label: str,
    credentials: CredentialSource,
    bucket_opener: Callable[[], RowBucket] | None = None,
) -> int:
    """Upload the outbox and say what happened: the one path every uploader reports through.

    ``performance-upload``, ``measure-staged`` and ``measure-on-raspberry-pi`` all call this, so
    their messages and exit codes cannot drift apart.

    Args:
        store_target: The store's target.
        outbox: The outbox.
        label: What starts each line (the tool's name).
        credentials: Where the credentials come from.
        bucket_opener: Opens the bucket; None opens the store's with ``credentials``.

    Returns:
        ``SUCCESS``; ``SERVICE_UNAVAILABLE`` when the store could not be used (logged out,
        another account, offline: every row stays, and ``nox -s performance-upload`` is named);
        ``UNUSABLE_INPUT`` when a file was refused or a different row is stored under a key (the
        file stays: a retry alone cannot help).

    """
    try:
        bucket = (
            open_bucket(store_target=store_target, credentials=credentials)
            if bucket_opener is None
            else bucket_opener()
        )
        result = upload_rows(
            outbox=outbox, bucket=bucket, store_target=store_target, credentials=credentials
        )
    except ConflictingRowError as error:
        sys.stderr.write(f'{label}: {error}; the file stays in {outbox}\n')
        return ExitCode.UNUSABLE_INPUT
    except RETRYABLE_UPLOAD_FAILURES as error:
        sys.stderr.write(
            f'{label}: the rows could not be uploaded ({error}); they stay in {outbox}; upload '
            f'them later with {UPLOAD_SESSION_COMMAND}\n'
        )
        return ExitCode.SERVICE_UNAVAILABLE
    sys.stdout.write(
        f'{label}: uploaded {len(result.uploaded)}, already there '
        f'{len(result.already_there)}, refused {len(result.refused)}\n'
    )
    if not result.refused:
        return ExitCode.SUCCESS
    for refusal in result.refused:
        sys.stderr.write(f'{label}: refused {refusal}\n')
    sys.stderr.write(
        f'{label}: refused rows stay in {outbox}; after fixing them, run {UPLOAD_SESSION_COMMAND}\n'
    )
    return ExitCode.UNUSABLE_INPUT


def rows_lost(
    *, mirror: Path, published_text: str, recording_renames: Mapping[str, str]
) -> list[str]:
    """Return the published rows the synced rows lack (the data-loss check).

    Decision 7 of plans/2026-12-12-performance-data-in-s3-design.md: a deploy publishes the
    synced rows, so a sync that stopped halfway (the network dropped) would republish a shorter
    site. Each published row must be in the synced copy, compared by ``LedgerRow.held_key``, never
    by bytes (the published ledger holds each row relabelled with the main commit it is shown at)
    and with a recording that moved at its current path (a rename is not a loss). Reviewed
    2026-12-28: a count and (machine, recording) pairs let a newer synced row hide a lost one (a
    Pi uploading during a deploy).

    Args:
        mirror: The mirror's root (``sync_down``'s destination).
        published_text: The published ledger's text (``published_ledger_text``).
        recording_renames: Recordings that moved, old path -> new (``[tool.glitchygames]``).

    Returns:
        One problem naming how many published rows are missing and the first few (empty when
        nothing was lost).

    A row object that can't be read raises ``UnreadableRowFileError``.

    """
    synced_keys = {
        row.held_key(recording_renames=recording_renames)
        for row in read_row_files_recursively(directory=mirror / ROWS_PREFIX)
    }
    published_keys = {
        row.held_key(recording_renames=recording_renames)
        for row in parse_ledger(text=published_text).rows
    }
    lost = sorted(published_keys - synced_keys)
    if not lost:
        return []
    named = ', '.join(lost[:LOST_ROWS_NAMED])
    more = len(lost) - LOST_ROWS_NAMED
    names = f'{named} and {more} more' if more > 0 else named
    return [f'the published ledger holds {len(lost)} rows the synced copy lacks: {names}']


LOST_ROWS_NAMED: Final = 5


def check_published(*, mirror: Path, allow_fewer_rows: bool) -> int:
    """Run the data-loss check against the published ledger: ``check-published``.

    Args:
        mirror: The mirror's root.
        allow_fewer_rows: Pass with the problems as a warning (a deliberate removal, by hand).

    Returns:
        0 when nothing was lost, or the problems are allowed; else ``UNUSABLE_INPUT``, the
        problems on standard error. A published ledger that is missing or empty is refused
        outright (nothing to compare), even with ``allow_fewer_rows``.

    """
    settings = load_project_settings(project_root=PROJECT_ROOT)
    published_text = published_ledger_text(
        project_root=PROJECT_ROOT, published_ledger=settings.published_ledger
    )
    if not published_text.strip():
        # Missing is not empty: with no published ledger the check would pass whatever was lost
        sys.stderr.write(
            f'the published ledger ({settings.published_ledger}) is missing or empty here, so '
            'nothing can be compared: fetch it first (git fetch origin gh-pages)\n'
        )
        return ExitCode.UNUSABLE_INPUT
    problems = rows_lost(
        mirror=mirror,
        published_text=published_text,
        recording_renames=settings.recording_renames,
    )
    if not problems:
        return ExitCode.SUCCESS
    if allow_fewer_rows:
        sys.stderr.write('warning: --allow-fewer-rows given, so these were not stopped:\n')
    else:
        sys.stderr.write(
            'the deploy would publish less than the site holds now (a sync that stopped early? '
            'run it again; a deliberate removal: --allow-fewer-rows, by hand):\n'
        )
    sys.stderr.writelines(f'  {problem}\n' for problem in problems)
    return ExitCode.SUCCESS if allow_fewer_rows else ExitCode.UNUSABLE_INPUT


def files_naming_account(*, account_id: str, repository: Path, site: Path | None) -> list[str]:
    """Return the files that hold the account number: tracked ones, and the built site's.

    The search is over bytes, in this process (the number is never an argument of a command), and
    names files only.

    Args:
        account_id: The 12-digit account number.
        repository: The git repository whose tracked files are searched.
        site: The built site, or None to search the tracked files only.

    Returns:
        Each file, as ``tracked: <path>`` or ``site: <path>``; empty when none holds it.

    """
    needle = account_id.encode()
    tracked = run_git(repository=repository, arguments=['ls-files', '-z']).split('\0')
    found = [
        f'tracked: {name}'
        for name in tracked
        if name and (repository / name).is_file() and needle in (repository / name).read_bytes()
    ]
    if site is not None:
        found.extend(
            f'site: {path.relative_to(site).as_posix()}'
            for path in sorted(site.rglob('*'))
            if path.is_file() and needle in path.read_bytes()
        )
    return found


def check_no_account(*, repository: Path, site: Path | None) -> int:
    """Stop when the account number is in a tracked file or the built site: ``check-no-account``.

    The account comes from ``GLITCHYGAMES_AWS_ACCOUNT_ID``. Only file names are printed, never
    the number.

    Args:
        repository: The git repository.
        site: The built site (None: tracked files only).

    Returns:
        0 when no file holds it; ``UNUSABLE_INPUT`` naming each file that does; ``OPTIONS_REFUSED``
        when the variable is unset (a pass would mean nothing).

    """
    account_id = os.environ.get(ACCOUNT_VARIABLE, '')
    if not ACCOUNT_PATTERN.fullmatch(account_id):
        sys.stderr.write(
            f'{ACCOUNT_VARIABLE} is unset or not a 12-digit account number: with no account to '
            f'look for, a pass would mean nothing; set it in {WHERE_TO_SET}\n'
        )
        return ExitCode.OPTIONS_REFUSED
    files = files_naming_account(account_id=account_id, repository=repository, site=site)
    if not files:
        return ExitCode.SUCCESS
    sys.stderr.write('these files hold the AWS account number, so nothing is published:\n')
    sys.stderr.writelines(f'  {name}\n' for name in files)
    return ExitCode.UNUSABLE_INPUT


def build_parser() -> argparse.ArgumentParser:
    """Return the command line's parser.

    Returns:
        The parser.

    """
    parser = argparse.ArgumentParser(prog='python -m scripts.performance_store')
    subcommands = parser.add_subparsers(dest='command', required=True)
    upload = subcommands.add_parser('upload', help='upload the outbox to the bucket')
    upload.add_argument('--outbox', type=Path, default=DEFAULT_OUTBOX)
    sync = subcommands.add_parser('sync', help='mirror the bucket locally')
    sync.add_argument('--destination', type=Path, default=DEFAULT_MIRROR)
    sync.add_argument('--prefix', default=SYNC_PREFIX)
    sync.add_argument(
        '--include-placements',
        action='store_true',
        help='also mirror the placements manifest (the docs build, with the read role)',
    )
    published = subcommands.add_parser(
        'check-published',
        help='stop when the synced rows hold less than the published ledger (no AWS)',
    )
    published.add_argument('--mirror', type=Path, default=DEFAULT_MIRROR)
    published.add_argument(
        '--allow-fewer-rows',
        action='store_true',
        help='a deliberate removal (a hand-run deploy): report the problems and pass',
    )
    account = subcommands.add_parser(
        'check-no-account',
        help='stop when the AWS account number is in a tracked file or the built site (no AWS)',
    )
    account.add_argument('--site', type=Path, default=None)
    account.add_argument('--repository', type=Path, default=PROJECT_ROOT)
    for subcommand in (upload, sync):
        subcommand.add_argument(
            '--credentials',
            type=CredentialSource,
            choices=list(CredentialSource),
            default=CredentialSource.PROFILE,
        )
    return parser


def run_command(*, arguments: argparse.Namespace) -> int:
    """Run the parsed subcommand.

    Returns:
        The exit status (non-zero when anything was refused).

    """
    # The two checks read files and git only: no target, no credentials, no AWS
    if arguments.command == 'check-published':
        return check_published(mirror=arguments.mirror, allow_fewer_rows=arguments.allow_fewer_rows)
    if arguments.command == 'check-no-account':
        return check_no_account(repository=arguments.repository, site=arguments.site)
    store_target = target()
    if arguments.command == 'upload':
        return upload_and_report(
            store_target=store_target,
            outbox=arguments.outbox,
            label='performance-upload',
            credentials=arguments.credentials,
        )
    bucket = open_bucket(store_target=store_target, credentials=arguments.credentials)
    synced = sync_down(
        bucket=bucket,
        destination=arguments.destination,
        prefix=arguments.prefix,
        include_placements=arguments.include_placements,
    )
    sys.stdout.write(f'downloaded {synced.downloaded}, kept {synced.kept}, total {synced.total}\n')
    return ExitCode.SUCCESS


def main(arguments: list[str] | None = None) -> int:
    """Run the command line (``upload``, ``sync``, ``check-published`` or ``check-no-account``).

    Returns:
        0 on success; non-zero on any refusal or failure, with the reason on stderr.

    """
    parsed = build_parser().parse_args(arguments)
    try:
        return run_command(arguments=parsed)
    except MissingTargetSettingError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.OPTIONS_REFUSED
    except (
        ConflictingRowError,
        UnkeyableRowError,
        UnreadableRowFileError,
        WrongAccountError,
        CredentialsUnavailableError,
    ) as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.UNUSABLE_INPUT
    except (StoreRequestError, MissingRowError) as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.SERVICE_UNAVAILABLE
    except OSError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.CANNOT_WRITE_OUTPUT


if __name__ == '__main__':
    sys.exit(main())
