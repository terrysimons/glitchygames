"""Every warning a Bitmappy test logs is one the test declares.

A test that logs a record at WARNING or above (from any logger, during its setup, its call or
its teardown) must declare it with ``@pytest.mark.expected_log``, and every declaration must be
met by exactly ``count`` records. So a warning in a passing run is always one some test expects,
and a new or changed warning fails the test that causes it::

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'No canvas available', count=2)
    def test_copy_without_a_canvas_copies_nothing(...):
        ...

The arguments are the record's level name, its logger's name and a piece of its message (a
substring of the message's first line, so a temporary path or a timing in it does not matter).
A parametrized test whose cases log differently declares them per case, on ``pytest.param``.

The guard is the autouse fixture ``every_warning_is_expected`` in this folder's conftest; its
handler sits on the root logger, so it sees every record that propagates there, whatever
``caplog`` or the live log settings do.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Iterable

MARKER_NAME = 'expected_log'
MARKER_HELP = (
    f'{MARKER_NAME}(level, logger, message_piece, count=1): a WARNING-or-above record the test '
    'logs (src/apps/bitmappy/tests/expected_logs.py)'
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
