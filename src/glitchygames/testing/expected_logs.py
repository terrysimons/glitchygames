"""Every warning a test logs is one the test declares: a pytest plugin and its rules.

A test in a folder that turns the guard on, and that logs a record at WARNING or above (from any
logger, during its setup, its call or its teardown), must declare it with
``@pytest.mark.expected_log``, and every declaration must be met by exactly ``count`` records. So
a warning in a passing run is always one some test expects, and a new or changed warning fails
the test that causes it::

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'No canvas available', count=2)
    def test_copy_without_a_canvas_copies_nothing(...):
        ...

The arguments are the record's level name, its logger's name and a piece of its message (a
substring of the message's first line, so a temporary path or a timing in it does not matter).
A parametrized test whose cases log differently declares them per case, on ``pytest.param``.
``count=None`` is any number, none included: only for a property-based test, whose drawn examples
(and so how many of them log) vary from run to run (tests/audio/test_render_fuzz.py).

The root conftest loads this module as a plugin, which registers the marker. A folder turns the
guard on with an autouse fixture in its conftest, first in that file so it is set up before, and
torn down after, the other fixtures there and those a test asks for (their records count too)::

    @pytest.fixture(autouse=True)
    def every_warning_is_expected(request: pytest.FixtureRequest) -> Generator[None]:
        yield from expected_logs.only_declared_warnings(request.node)

A file whose folder's conftest would turn it on for every folder below (the top of ``tests/``)
turns it on for itself instead, with tests/declared_warnings_only.py's fixture::

    pytestmark = pytest.mark.usefixtures('declared_warnings_only')

The handler sits on the root logger, so it sees every record that propagates there, whatever
``caplog`` or the live log settings do.

A few records come from the machine, not the test: the audio warnings logged when the machine's
audio does not start (``MACHINE_AUDIO_RECORDS``; CoreAudio on a busy Mac, a headless runner with
no device). A test that does not declare one is not failed for it: the record is still logged,
and the run's summary counts every such record allowed, so a run where audio did not start says
so. A test that declares one (one that stops the mixer on purpose) is held to its count as
usual. A ``--headless`` engine on a native run restarts the pygame the harness started on the native
drivers, with one warning (``HEADLESS_RESTART_RECORDS``): allowed undeclared and counted in the
summary the same way, held to its count when declared. The engine's start-up options record
(``ENGINE_START_RECORDS``: CRITICAL, so it always
shows, on every start by design) is allowed too, and not counted: it is no sign of a problem.
Folders with the guard: Bitmappy's tests
(``src/apps/bitmappy/tests``), ``src/demos/text-input-demo/tests``, and in ``tests/``: ``audio``,
``color``, ``events``, ``interfaces``, ``pixels``, ``scenes``, ``services``, ``state`` and
``templates``
(plans/2026-11-26-ty-checks-the-tests.md brings it to each folder in turn).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, override

import pytest
from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable

MARKER_NAME = 'expected_log'
MARKER_HELP = (
    f'{MARKER_NAME}(level, logger, message_piece, count=1): a WARNING-or-above record the test '
    'logs (glitchygames.testing.expected_logs)'
)


class ExpectedLog(BaseModel):
    """One declared record: its level name, logger name, a piece of its message and how many.

    ``count`` None is any number of records, none included (the module docstring).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    level: str
    logger: str
    message_piece: str
    count: int | None = 1

    def matches(self, record: logging.LogRecord) -> bool:
        """Whether a record is one this declaration describes.

        Returns:
            bool: True when level, logger and message piece all match.

        """
        first_line = record.getMessage().split('\n', 1)[0]
        return (
            record.levelname == self.level
            and record.name == self.logger
            and self.message_piece in first_line
        )


class WarningRecords(logging.Handler):
    """Collects every record at WARNING or above that reaches the root logger."""

    def __init__(self) -> None:
        """Collect from WARNING up."""
        super().__init__(level=logging.WARNING)
        self.records: list[logging.LogRecord] = []

    @override
    def emit(self, record: logging.LogRecord) -> None:
        """Keep the record."""
        self.records.append(record)


# The warnings the engine logs when the machine's audio does not start (the mixer cannot be
# opened), whatever the test does: glitchygames/events/audio.py (AudioManager), audio/live.py
# (the live voice pool) and audio/voices.py (library plays). Not here: warnings a test's own
# setup causes, such as an audio engine made without a live pool (audio/engine.py)
MACHINE_AUDIO_RECORDS: tuple[ExpectedLog, ...] = (
    ExpectedLog(
        level='WARNING', logger='game.audio', message_piece='Audio unavailable, running silently'
    ),
    ExpectedLog(
        level='WARNING',
        logger='game.audio',
        message_piece='Mixer is not initialized; audio may be unavailable',
    ),
    ExpectedLog(
        level='WARNING',
        logger='game.audio.live',
        message_piece='Audio unavailable; live voices are silent',
    ),
    ExpectedLog(
        level='WARNING',
        logger='game.audio.voices',
        message_piece='no mixer: sound library plays are silent',
    ),
)
# The record every engine start logs, at CRITICAL so it always shows
# (engine/game_engine.py, startup_options_block): allowed undeclared and not counted
ENGINE_START_RECORDS: tuple[ExpectedLog, ...] = (
    ExpectedLog(level='CRITICAL', logger='game.engine', message_piece='(secrets redacted):'),
)
# The warning a --headless engine logs when pygame already runs on other drivers
# (engine/game_engine.py, _enter_headless_mode). In a test that is the harness's doing: it starts
# pygame before every engine, on the native drivers in a native run (the owner, 2026-11-29)
HEADLESS_RESTART_RECORDS: tuple[ExpectedLog, ...] = (
    ExpectedLog(
        level='WARNING',
        logger='game.engine',
        message_piece='--headless: pygame was started before the engine',
    ),
)
# The test report properties that count a test's allowed records, summed for the summary
MACHINE_RECORDS_PROPERTY = 'expected_logs_machine_records'
HEADLESS_RESTARTS_PROPERTY = 'expected_logs_headless_restarts'


def _describe(record: logging.LogRecord) -> str:
    first_line = record.getMessage().split('\n', 1)[0]
    return f'{record.levelname} {record.name}: {first_line}'


def _undeclared_of(
    *,
    records: Iterable[logging.LogRecord],
    expected: Iterable[ExpectedLog],
    allowed: Iterable[ExpectedLog],
) -> list[logging.LogRecord]:
    declarations = list(expected)
    allowed_records = list(allowed)
    return [
        record
        for record in records
        if not any(declaration.matches(record) for declaration in declarations)
        and any(allowed_record.matches(record) for allowed_record in allowed_records)
    ]


def machine_records(
    *, records: Iterable[logging.LogRecord], expected: Iterable[ExpectedLog]
) -> list[logging.LogRecord]:
    """Return the records no declaration describes that come from the machine's audio.

    Returns:
        list[logging.LogRecord]: The records ``problems_with`` allows.

    """
    return _undeclared_of(records=records, expected=expected, allowed=MACHINE_AUDIO_RECORDS)


def headless_restart_records(
    *, records: Iterable[logging.LogRecord], expected: Iterable[ExpectedLog]
) -> list[logging.LogRecord]:
    """Return the records no declaration describes that are a --headless engine's restart.

    Returns:
        list[logging.LogRecord]: The records ``problems_with`` allows.

    """
    return _undeclared_of(records=records, expected=expected, allowed=HEADLESS_RESTART_RECORDS)


def problems_with(
    *, records: Iterable[logging.LogRecord], expected: Iterable[ExpectedLog]
) -> list[str]:
    """Return one line per record no declaration describes and per declaration not met exactly.

    A record no declaration describes that comes from the machine's audio
    (``MACHINE_AUDIO_RECORDS``), is a --headless engine's restart (``HEADLESS_RESTART_RECORDS``)
    or is the engine's start-up options (``ENGINE_START_RECORDS``) is allowed. A declaration of
    count None is met by any number of records.

    Returns:
        list[str]: The problems (empty when the records are exactly the declared ones).

    """
    # Each record counts for one declaration: the most specific (longest piece) that matches it
    # and is not yet full, so two declarations whose pieces overlap are counted apart
    by_specificity = sorted(expected, key=lambda declaration: -len(declaration.message_piece))
    found = [0] * len(by_specificity)
    lines: list[str] = []
    for record in records:
        matching = [
            index for index, declaration in enumerate(by_specificity) if declaration.matches(record)
        ]
        if not matching:
            allowed = (*MACHINE_AUDIO_RECORDS, *HEADLESS_RESTART_RECORDS, *ENGINE_START_RECORDS)
            if not any(allowed_record.matches(record) for allowed_record in allowed):
                lines.append(f'undeclared: {_describe(record)}')
            continue
        not_full = [
            index
            for index in matching
            if (limit := by_specificity[index].count) is None or found[index] < limit
        ]
        found[(not_full or matching)[0]] += 1
    lines.extend(
        f'declared {declaration.count}, logged {count}: {declaration.level} '
        f'{declaration.logger}: ...{declaration.message_piece}...'
        for declaration, count in zip(by_specificity, found, strict=True)
        if declaration.count is not None and count != declaration.count
    )
    return lines


def pytest_configure(config: pytest.Config) -> None:
    """Register the expected_log marker."""
    config.addinivalue_line('markers', MARKER_HELP)


def _allowed_count(terminalreporter: pytest.TerminalReporter, *, property_name: str) -> int:
    return sum(
        int(value)
        for reports in terminalreporter.stats.values()
        for report in reports
        if getattr(report, 'when', None) == 'teardown'
        for name, value in getattr(report, 'user_properties', ())
        if name == property_name
    )


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Say how many allowed records the guard counted, for each kind there were any of."""
    machine = _allowed_count(terminalreporter, property_name=MACHINE_RECORDS_PROPERTY)
    if machine:
        terminalreporter.write_line(
            f"expected_logs: {machine} warnings from the machine's audio allowed "
            '(the audio device did not start on this run)'
        )
    restarts = _allowed_count(terminalreporter, property_name=HEADLESS_RESTARTS_PROPERTY)
    if restarts:
        terminalreporter.write_line(
            f"expected_logs: {restarts} --headless restarts of the harness's pygame allowed "
            '(a native run)'
        )


def only_declared_warnings(test: pytest.Item) -> Generator[None]:
    """Fail the test if the WARNING-or-above records it logs differ from those it declares.

    A folder's autouse fixture yields from this with its ``request.node`` (see the module
    docstring).

    Args:
        test: The test, whose ``expected_log`` markers are its declarations.

    Yields:
        None: While the test runs.

    """
    handler = WarningRecords()
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        yield
    finally:
        root.removeHandler(handler)
    expected = [
        ExpectedLog(
            level=marker.args[0],
            logger=marker.args[1],
            message_piece=marker.args[2],
            **marker.kwargs,
        )
        for marker in test.iter_markers(MARKER_NAME)
    ]
    for property_name, allowed in (
        (MACHINE_RECORDS_PROPERTY, machine_records(records=handler.records, expected=expected)),
        (
            HEADLESS_RESTARTS_PROPERTY,
            headless_restart_records(records=handler.records, expected=expected),
        ),
    ):
        if allowed:
            test.user_properties.append((property_name, len(allowed)))
    problems = problems_with(records=handler.records, expected=expected)
    if problems:
        pytest.fail('Logged warnings differ from the declared ones:\n' + '\n'.join(problems))
