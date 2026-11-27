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

The root conftest loads this module as a plugin, which registers the marker. A folder turns the
guard on with an autouse fixture in its conftest, first in that file so it is set up before, and
torn down after, the other fixtures there and those a test asks for (their records count too)::

    @pytest.fixture(autouse=True)
    def every_warning_is_expected(request: pytest.FixtureRequest) -> Generator[None]:
        yield from expected_logs.only_declared_warnings(request.node)

The handler sits on the root logger, so it sees every record that propagates there, whatever
``caplog`` or the live log settings do. Folders with the guard: Bitmappy's tests
(``src/apps/bitmappy/tests``), ``tests/events`` and ``tests/scenes``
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
    """One declared record: its level name, logger name, a piece of its message and how many."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    level: str
    logger: str
    message_piece: str
    count: int = 1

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


def _describe(record: logging.LogRecord) -> str:
    first_line = record.getMessage().split('\n', 1)[0]
    return f'{record.levelname} {record.name}: {first_line}'


def problems_with(
    *, records: Iterable[logging.LogRecord], expected: Iterable[ExpectedLog]
) -> list[str]:
    """Return one line per record no declaration describes and per declaration not met exactly.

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
            lines.append(f'undeclared: {_describe(record)}')
            continue
        not_full = [index for index in matching if found[index] < by_specificity[index].count]
        found[(not_full or matching)[0]] += 1
    lines.extend(
        f'declared {declaration.count}, logged {count}: {declaration.level} '
        f'{declaration.logger}: ...{declaration.message_piece}...'
        for declaration, count in zip(by_specificity, found, strict=True)
        if count != declaration.count
    )
    return lines


def pytest_configure(config: pytest.Config) -> None:
    """Register the expected_log marker."""
    config.addinivalue_line('markers', MARKER_HELP)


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
    problems = problems_with(records=handler.records, expected=expected)
    if problems:
        pytest.fail('Logged warnings differ from the declared ones:\n' + '\n'.join(problems))
