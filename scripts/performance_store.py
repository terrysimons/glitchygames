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
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict

from glitchygames.recording_metrics import LedgerRow, file_name_part
from glitchygames.replay import processing
from glitchygames.replay.tools import measure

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
