"""Tests for glitchygames.testing.expected_logs: every warning a test logs is one it declares."""

import logging

import pytest

from glitchygames.testing.expected_logs import ExpectedLog, problems_with


def _record(
    *, level: int = logging.WARNING, logger: str = 'game.tools', message: str
) -> logging.LogRecord:
    return logging.LogRecord(logger, level, __file__, 1, message, None, None)


def _declared(message_piece: str, *, count: int = 1, logger: str = 'game.tools') -> ExpectedLog:
    return ExpectedLog(level='WARNING', logger=logger, message_piece=message_piece, count=count)


def test_records_that_are_exactly_the_declared_ones_have_no_problems():
    """Each declaration met by its count, and no other record."""
    records = [_record(message='No canvas available'), _record(message='No canvas available')]

    assert problems_with(records=records, expected=[_declared('No canvas', count=2)]) == []


def test_an_undeclared_record_is_a_problem():
    """A record no declaration describes is reported with its level, logger and message."""
    records = [_record(level=logging.ERROR, message='Disk full')]

    assert problems_with(records=records, expected=[]) == [
        'undeclared: ERROR game.tools: Disk full'
    ]


def test_a_declaration_met_too_few_or_too_many_times_is_a_problem():
    """The count is exact: one record short, one over and none at all are all reported."""
    records = [
        _record(message='Skipped line 4'),
        _record(message='Retrying the request'),
        _record(message='Retrying the request'),
    ]

    assert problems_with(
        records=records,
        expected=[
            _declared('Skipped line', count=2),
            _declared('Retrying the request'),
            _declared('never logged'),
        ],
    ) == [
        'declared 1, logged 2: WARNING game.tools: ...Retrying the request...',
        'declared 2, logged 1: WARNING game.tools: ...Skipped line...',
        'declared 1, logged 0: WARNING game.tools: ...never logged...',
    ]


@pytest.mark.parametrize(
    ('record', 'declaration'),
    [
        (_record(level=logging.ERROR, message='Disk full'), _declared('Disk full')),
        (_record(logger='other', message='Disk full'), _declared('Disk full')),
        (_record(message='Disk full'), _declared('Disk is full')),
    ],
    ids=['level', 'logger', 'message'],
)
def test_a_record_differing_in_level_logger_or_message_is_not_the_declared_one(record, declaration):
    """Level and logger must equal the declaration's, and its piece must be in the message."""
    assert not declaration.matches(record)


def test_only_the_first_line_of_a_message_is_matched():
    """A traceback after the first line is not where a declaration's piece is looked for."""
    record = _record(message='Load failed\nTraceback: KeyError')

    assert _declared('Load failed').matches(record)
    assert not _declared('KeyError').matches(record)


def test_overlapping_pieces_count_each_record_for_the_most_specific_declaration():
    """'failed permanently' and 'failed permanently (not retryable)' are counted apart."""
    records = [
        _record(message='AI request failed permanently (not retryable): bad request'),
        _record(message='AI request failed permanently after 5 attempts'),
    ]
    expected = [
        _declared('AI request failed permanently'),
        _declared('AI request failed permanently (not retryable)'),
    ]

    assert problems_with(records=records, expected=expected) == []


# A folder that turns the guard on, as tests/events/conftest.py does
GUARDED_FOLDER_CONFTEST = """
import pytest

from glitchygames.testing import expected_logs


@pytest.fixture(autouse=True)
def every_warning_is_expected(request):
    yield from expected_logs.only_declared_warnings(request.node)
"""
INNER_TESTS = """
import logging

import pytest


def test_logs_nothing():
    pass


@pytest.mark.expected_log('WARNING', 'inner', 'Disk nearly full')
def test_logs_what_it_declares():
    logging.getLogger('inner').warning('Disk nearly full: 2 MB left')


def test_logs_what_it_does_not_declare():
    logging.getLogger('inner').warning('Disk nearly full: 2 MB left')


@pytest.mark.expected_log('WARNING', 'inner', 'Disk nearly full')
def test_declares_what_it_does_not_log():
    pass
"""


def test_a_guarded_folder_fails_a_test_whose_warnings_differ_from_its_declarations(pytester):
    """Through pytest: a declared warning passes; an undeclared one or a missing one fails."""
    pytester.makeconftest(GUARDED_FOLDER_CONFTEST)
    pytester.makepyfile(test_inner=INNER_TESTS)

    result = pytester.runpytest_inprocess(
        '-p', 'glitchygames.testing.expected_logs', '-p', 'no:randomly'
    )

    # The guard fails in teardown, so a test it fails passes its call and errors at teardown
    result.assert_outcomes(passed=4, errors=2)
    result.stdout.fnmatch_lines([
        '*ERROR at teardown of test_logs_what_it_does_not_declare*',
        '*ERROR at teardown of test_declares_what_it_does_not_log*',
    ])
    result.stdout.fnmatch_lines([
        '*undeclared: WARNING inner: Disk nearly full: 2 MB left*',
        '*declared 1, logged 0: WARNING inner: ...Disk nearly full...*',
    ])
