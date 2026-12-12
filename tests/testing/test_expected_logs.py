"""Tests for glitchygames.testing.expected_logs: every warning a test logs is one it declares."""

import logging

import pytest

from glitchygames.engine.game_engine import startup_options_block
from glitchygames.testing.expected_logs import (
    MACHINE_AUDIO_RECORDS,
    ExpectedLog,
    headless_restart_records,
    machine_records,
    problems_with,
)


def _record(
    *, level: int = logging.WARNING, logger: str = 'game.tools', message: str
) -> logging.LogRecord:
    return logging.LogRecord(logger, level, __file__, 1, message, None, None)


def _declared(
    message_piece: str, *, count: int | None = 1, logger: str = 'game.tools'
) -> ExpectedLog:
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


# What the engine logs when the machine's audio does not start (glitchygames/events/audio.py,
# audio/live.py, audio/voices.py), one record each
MACHINE_AUDIO_LOGS = [
    ('game.audio', "Audio unavailable, running silently: Audio target 'coreaudio' not available"),
    ('game.audio', 'Mixer is not initialized; audio may be unavailable'),
    ('game.audio.live', 'Audio unavailable; live voices are silent'),
    ('game.audio.voices', 'no mixer: sound library plays are silent'),
]


@pytest.mark.parametrize(('logger', 'message'), MACHINE_AUDIO_LOGS)
def test_an_undeclared_warning_from_the_machines_audio_is_allowed_and_counted(logger, message):
    """A machine whose audio did not start fails no test, but each record is counted."""
    records = [_record(logger=logger, message=message)]

    assert problems_with(records=records, expected=[]) == []
    assert machine_records(records=records, expected=[]) == records


def test_every_machine_audio_record_is_one_of_the_engines():
    """The allow list is the four records the engine logs when audio does not start, no more."""
    records = [_record(logger=logger, message=message) for logger, message in MACHINE_AUDIO_LOGS]

    matches = [
        [record for record in records if machine.matches(record)]
        for machine in MACHINE_AUDIO_RECORDS
    ]
    assert [len(matched) for matched in matches] == [1] * len(MACHINE_AUDIO_LOGS)


def test_a_declared_machine_audio_warning_is_held_to_its_count():
    """A test that stops the mixer on purpose declares the warning; it counts, and is not extra."""
    record = _record(logger='game.audio.live', message='Audio unavailable; live voices are silent')
    declared = _declared('Audio unavailable; live voices are silent', logger='game.audio.live')

    assert problems_with(records=[record], expected=[declared]) == []
    assert machine_records(records=[record], expected=[declared]) == []
    missing = (
        'declared 1, logged 0: WARNING game.audio.live: '
        '...Audio unavailable; live voices are silent...'
    )
    assert problems_with(records=[], expected=[declared]) == [missing]


def test_a_warning_like_the_machines_from_another_logger_or_level_is_still_a_problem():
    """Only the engine's own audio records are allowed: the same words elsewhere are not."""
    records = [
        _record(logger='game.tools', message='Audio unavailable; live voices are silent'),
        _record(
            level=logging.ERROR,
            logger='game.audio.live',
            message='Audio unavailable; live voices are silent',
        ),
    ]

    assert len(problems_with(records=records, expected=[])) == len(records)


@pytest.mark.parametrize('logged', [0, 1, 3])
def test_a_declaration_of_any_count_is_met_by_none_one_or_many(logged):
    """count=None: a property-based test whose drawn examples vary logs it any number of times."""
    records = [_record(message='Sound peaked at 1.4, above full scale: clipped')] * logged

    assert (
        problems_with(records=records, expected=[_declared('above full scale', count=None)]) == []
    )


def test_an_any_count_declaration_leaves_every_other_record_undeclared():
    """It describes only its own records."""
    records = [_record(message='above full scale: clipped'), _record(message='Disk full')]

    assert problems_with(records=records, expected=[_declared('above full scale', count=None)]) == [
        'undeclared: WARNING game.tools: Disk full'
    ]


def test_the_engines_start_up_options_record_is_allowed_and_not_counted():
    """Every engine start logs its options at CRITICAL, by design; it is no sign of a problem."""
    record = _record(
        level=logging.CRITICAL,
        logger='game.engine',
        message=startup_options_block(game_name='Sounding Rally', options={'fps': 60}),
    )

    assert problems_with(records=[record], expected=[]) == []
    assert machine_records(records=[record], expected=[]) == []


def test_a_record_like_the_options_one_from_another_logger_or_level_is_still_a_problem():
    """Only the engine's own start-up record is allowed."""
    message = startup_options_block(game_name='Sounding Rally', options={'fps': 60})
    records = [
        _record(level=logging.CRITICAL, logger='game.tools', message=message),
        _record(level=logging.WARNING, logger='game.engine', message=message),
    ]

    assert len(problems_with(records=records, expected=[])) == len(records)


# What the engine logs when a --headless run finds pygame started on a native driver
# (engine/game_engine.py, _enter_headless_mode), as the test harness starts it on a native run
HEADLESS_RESTART_MESSAGE = (
    '--headless: pygame was started before the engine; restarting the display (video driver '
    "'cocoa') and the mixer (audio driver 'coreaudio'; kept: 44100 Hz, size -16, 2 output "
    'channels, 8 mixing channels) on the dummy drivers'
)


def test_an_undeclared_headless_restart_is_allowed_and_counted():
    """On a native run every --headless engine restarts the harness's pygame: allowed, counted."""
    records = [_record(logger='game.engine', message=HEADLESS_RESTART_MESSAGE)]

    assert problems_with(records=records, expected=[]) == []
    assert headless_restart_records(records=records, expected=[]) == records
    assert machine_records(records=records, expected=[]) == []


def test_a_declared_headless_restart_is_held_to_its_count():
    """A test of the restart declares it; it counts, and is not extra."""
    record = _record(logger='game.engine', message=HEADLESS_RESTART_MESSAGE)
    declared = _declared('pygame was started before the engine', logger='game.engine')

    assert problems_with(records=[record], expected=[declared]) == []
    assert headless_restart_records(records=[record], expected=[declared]) == []
    assert len(problems_with(records=[], expected=[declared])) == 1


def test_a_record_like_the_headless_restart_from_another_logger_or_level_is_still_a_problem():
    """Only the engine's own record is allowed."""
    records = [
        _record(logger='game.tools', message=HEADLESS_RESTART_MESSAGE),
        _record(level=logging.ERROR, logger='game.engine', message=HEADLESS_RESTART_MESSAGE),
    ]

    assert len(problems_with(records=records, expected=[])) == len(records)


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


# The inner run is in this process, so its tests' records reach this folder's guard too: each
# outer test declares the ones its inner tests log
@pytest.mark.expected_log('WARNING', 'inner', 'Disk nearly full: 2 MB left', count=2)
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


MACHINE_AUDIO_INNER_TESTS = """
import logging


def test_the_machines_audio_did_not_start():
    logging.getLogger('game.audio').warning('Mixer is not initialized; audio may be unavailable')
    logging.getLogger('game.audio.live').warning('Audio unavailable; live voices are silent')


def test_and_a_real_warning_too():
    logging.getLogger('game.audio').warning('Mixer is not initialized; audio may be unavailable')
    logging.getLogger('inner').warning('Disk nearly full: 2 MB left')
"""


@pytest.mark.expected_log('WARNING', 'inner', 'Disk nearly full: 2 MB left')
def test_a_guarded_folder_allows_and_counts_warnings_from_the_machines_audio(pytester):
    """Through pytest: the machine's audio fails no test; the summary counts what was allowed."""
    pytester.makeconftest(GUARDED_FOLDER_CONFTEST)
    pytester.makepyfile(test_inner=MACHINE_AUDIO_INNER_TESTS)

    result = pytester.runpytest_inprocess(
        '-p', 'glitchygames.testing.expected_logs', '-p', 'no:randomly'
    )

    # Only the other warning fails its test; the audio records are allowed and counted
    result.assert_outcomes(passed=2, errors=1)
    result.stdout.fnmatch_lines(['*undeclared: WARNING inner: Disk nearly full: 2 MB left*'])
    result.stdout.no_fnmatch_line('*undeclared: WARNING game.audio*')
    result.stdout.fnmatch_lines([
        "*expected_logs: 3 warnings from the machine's audio allowed*",
    ])


HEADLESS_RESTART_INNER_TESTS = f"""
import logging


def test_a_headless_engine_on_a_native_run():
    logging.getLogger('game.engine').warning({HEADLESS_RESTART_MESSAGE!r})
"""


def test_a_guarded_folder_allows_and_counts_headless_restarts(pytester):
    """Through pytest: a --headless restart fails no test; the summary counts it."""
    pytester.makeconftest(GUARDED_FOLDER_CONFTEST)
    pytester.makepyfile(test_inner=HEADLESS_RESTART_INNER_TESTS)

    result = pytester.runpytest_inprocess(
        '-p', 'glitchygames.testing.expected_logs', '-p', 'no:randomly'
    )

    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines([
        "*expected_logs: 1 --headless restarts of the harness's pygame allowed (a native run)*",
    ])


MARKED_FILE_HEADER = """
import pytest

pytestmark = pytest.mark.usefixtures('declared_warnings_only')
"""


@pytest.mark.expected_log('WARNING', 'inner', 'Disk nearly full: 2 MB left', count=2)
def test_a_file_marked_with_the_guard_fixture_is_guarded_without_a_conftest(pytester):
    """Through pytest: a file opting in by its pytestmark is held to its declarations."""
    pytester.makepyfile(test_inner=MARKED_FILE_HEADER + INNER_TESTS)

    result = pytester.runpytest_inprocess(
        '-p',
        'glitchygames.testing.expected_logs',
        '-p',
        'tests.declared_warnings_only',
        '-p',
        'no:randomly',
    )

    result.assert_outcomes(passed=4, errors=2)
    result.stdout.fnmatch_lines(['*undeclared: WARNING inner: Disk nearly full: 2 MB left*'])


@pytest.mark.expected_log('WARNING', 'inner', 'Disk nearly full: 2 MB left', count=2)
def test_a_file_without_the_marker_is_not_guarded(pytester):
    """Only the files that opt in: the same tests unmarked log what they like."""
    pytester.makepyfile(test_inner=INNER_TESTS)

    result = pytester.runpytest_inprocess(
        '-p', 'glitchygames.testing.expected_logs', '-p', 'no:randomly'
    )

    result.assert_outcomes(passed=4)
