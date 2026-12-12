"""A split CI machine's share record, and the audit that every test ran on exactly one machine.

Each machine of a split CircleCI test job (``tests/circleci_test_split.py``) writes what it ran to
``test-results/test-split-<JUnit report stem>.txt``: every file the timing splitter was given,
and every test of the dealt files, each marked ``kept`` if this machine ran it. The record is
in the job's artifacts (where a failure's replay reads it: the kept files and tests, with the
printed seed, reproduce the machine's order), and ``save-coverage-share-*`` persists it beside the
machine's coverage data, in ``coverage-data/<job>/split-records/node-<index>/``.

The coverage-combine job, which already waits for every machine, then audits the records
(``nox -s coverage-combine``, which runs ``python -m tests.circleci_split_records DIRECTORY``)
with no pytest collection. For each run (the record's name: the main run's and the wall_clock
run's), every machine of the job must have written one record, all must list the same files and
the same dealt tests, every listed file must be kept by exactly one machine, and every dealt test
by exactly one machine. A missing machine, a file or test kept twice or never, or machines that
disagree on the list stops the job, naming each. Before this audit only the split's unit tests
and the splitter's determinism stood behind "every test runs on exactly one machine".

Standard library only: the combine job installs nothing but coverage. So the parsed record is a
``typing.NamedTuple``, not the project's usual pydantic model. Tests:
tests/test_circleci_test_split.py.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

# A line's mark: a kept entry, or one another machine runs (as wide, so the names line up)
KEPT_MARK: Final = 'kept '
OTHER_MARK: Final = '     '
# A line's kind: a file given to the timing splitter, or a test of a dealt file (its node id)
FILE_KIND: Final = 'file '
TEST_KIND: Final = 'test '
_PREFIX_WIDTH: Final = len(KEPT_MARK) + len(FILE_KIND)
_HEADER: Final = re.compile(r'# CircleCI machine (?P<index>\d+) of (?P<total>\d+):')
# Where save-coverage-share-* puts each machine's records in the job's coverage data
RECORDS_DIRECTORY_NAME: Final = 'split-records'
RECORD_PATTERN: Final = 'test-split-*.txt'


class MachineRecord(NamedTuple):
    """One machine's record of one run: which machine, and what it was given and kept."""

    index: int
    total: int
    # Each file given to the splitter, and whether this machine kept it
    files: dict[str, bool]
    # Each test of the dealt files, and whether this machine kept it
    tests: dict[str, bool]


def record_lines(*, record: MachineRecord, heavy_tests: frozenset[str]) -> list[str]:
    """Return a machine's record: a header, then each file and each dealt test, kept ones marked.

    Args:
        record: The machine, and each file and dealt test with whether it kept it, in order.
        heavy_tests: Those of the dealt tests marked heavy (counted in the header).

    Returns:
        The record's lines.

    """
    kept_files = sum(record.files.values())
    kept_tests = {node_id for node_id, kept in record.tests.items() if kept}
    header = (
        f'# CircleCI machine {record.index} of {record.total}: {kept_files} of '
        f'{len(record.files)} files, {len(kept_tests)} of {len(record.tests)} dealt tests '
        f'({len(kept_tests & heavy_tests)} of {len(heavy_tests)} heavy)'
    )
    return [
        header,
        *(
            f'{KEPT_MARK if kept else OTHER_MARK}{FILE_KIND}{name}'
            for name, kept in record.files.items()
        ),
        *(
            f'{KEPT_MARK if kept else OTHER_MARK}{TEST_KIND}{node_id}'
            for node_id, kept in record.tests.items()
        ),
    ]


def read_record(*, text: str) -> MachineRecord:
    """Read a record ``record_lines`` wrote.

    Args:
        text: The record's text.

    Returns:
        The machine, and each file and dealt test with whether it was kept.

    Raises:
        ValueError: If the header or a line is not one ``record_lines`` writes.

    """
    lines = text.splitlines()
    header = _HEADER.match(lines[0]) if lines else None
    if header is None:
        message = f'not a test split record (no "# CircleCI machine N of M:" header): {text[:80]!r}'
        raise ValueError(message)
    files: dict[str, bool] = {}
    tests: dict[str, bool] = {}
    for line in lines[1:]:
        mark, kind, name = (
            line[: len(KEPT_MARK)],
            line[len(KEPT_MARK) : _PREFIX_WIDTH],
            line[_PREFIX_WIDTH:],
        )
        if mark not in {KEPT_MARK, OTHER_MARK} or kind not in {FILE_KIND, TEST_KIND} or not name:
            message = f'not a test split record line: {line!r}'
            raise ValueError(message)
        (files if kind == FILE_KIND else tests)[name] = mark == KEPT_MARK
    return MachineRecord(
        index=int(header['index']), total=int(header['total']), files=files, tests=tests
    )


def _kept_counts(*, entries: Iterable[Mapping[str, bool]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for machine_entries in entries:
        for name, kept in machine_entries.items():
            counts[name] = counts.get(name, 0) + int(kept)
    return counts


def audit_run(*, run: str, records: Sequence[MachineRecord]) -> list[str]:
    """Return what is wrong with one run's records from every machine; empty when nothing is.

    Args:
        run: The run's name (its record's file name), for the messages.
        records: Every machine's record of the run.

    Returns:
        One message a problem: a machine missing or recorded twice, machines that disagree on
        the list or the machine count, a file or a dealt test kept by no machine or by two.

    """
    if not records:
        return [f'{run}: no machine left a record']
    problems: list[str] = []
    totals = sorted({record.total for record in records})
    if len(totals) > 1:
        problems.append(f'{run}: the machines disagree on their count: {totals}')
    total = totals[-1]
    indexes = [record.index for record in records]
    missing = sorted(set(range(total)) - set(indexes))
    if missing:
        problems.append(f'{run}: no record from machine(s) {missing} of {total}')
    repeated = sorted({index for index in indexes if indexes.count(index) > 1})
    if repeated:
        problems.append(f'{run}: two records from machine(s) {repeated}')
    for kind, lists in (
        ('files', [record.files for record in records]),
        ('dealt tests', [record.tests for record in records]),
    ):
        if any(set(entries) != set(lists[0]) for entries in lists):
            problems.append(f'{run}: the machines were not given the same {kind}')
        counts = _kept_counts(entries=lists)
        never = sorted(name for name, count in counts.items() if count == 0)
        twice = sorted(name for name, count in counts.items() if count > 1)
        if never:
            problems.append(f'{run}: {kind} no machine ran: {", ".join(never)}')
        if twice:
            problems.append(f'{run}: {kind} more than one machine ran: {", ".join(twice)}')
    return problems


def audit_directory(*, directory: Path) -> list[str]:
    """Audit every machine's records in a split job's coverage data directory.

    Args:
        directory: The job's ``coverage-data/<job>`` directory, holding
            ``split-records/node-<index>/test-split-*.txt``.

    Returns:
        Every problem ``audit_run`` finds, run by run; one if there are no records at all.

    """
    paths = sorted((directory / RECORDS_DIRECTORY_NAME).glob(f'*/{RECORD_PATTERN}'))
    if not paths:
        return [f'no test split records in {directory / RECORDS_DIRECTORY_NAME}']
    runs: dict[str, list[MachineRecord]] = {}
    for path in paths:
        record = read_record(text=path.read_text(encoding='utf-8'))
        runs.setdefault(path.name, []).append(record)
    return [
        problem for run, records in runs.items() for problem in audit_run(run=run, records=records)
    ]


def main(arguments: Sequence[str]) -> int:
    """Audit the records in the directory named, printing each problem.

    Args:
        arguments: The command's arguments: one directory.

    Returns:
        0 when every test ran on exactly one machine, else 1 (2 for a wrong argument count).

    """
    if len(arguments) != 1:
        sys.stderr.write('usage: python -m tests.circleci_split_records COVERAGE_DATA_DIRECTORY\n')
        return 2
    directory = Path(arguments[0])
    problems = audit_directory(directory=directory)
    for problem in problems:
        sys.stderr.write(f'test split audit: {problem}\n')
    if problems:
        return 1
    runs = sorted({
        path.name for path in (directory / RECORDS_DIRECTORY_NAME).glob(f'*/{RECORD_PATTERN}')
    })
    sys.stdout.write(f'test split audit: every file and dealt test ran once ({", ".join(runs)})\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
