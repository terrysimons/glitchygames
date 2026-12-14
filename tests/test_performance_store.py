"""The performance store (scripts/performance_store.py): the S3 key of each measured row.

Plan: plans/2026-12-12-performance-data-in-s3-3-store.md. The key is
``replay-rows/v1/<platform>/<machine slug>/<code tree>/<recording slug>/<timestamp>.json``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from scripts import performance_store
from scripts.performance_store import (
    HISTORY_TREE,
    ROWS_PREFIX,
    RowKeyParts,
    UnkeyableRowError,
    machine_prefix,
    parse_row_key,
    platform_slug,
    row_key,
    this_machine_prefix,
)

from tests.test_recording_metrics import ledger_row

if TYPE_CHECKING:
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
