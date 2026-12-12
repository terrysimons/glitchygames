"""The check that coverage measured only the repository's own files, run after the tests.

Coverage chooses what to measure by package name (pyproject.toml's ``--cov=<package>``), so a
test that plants a throwaway module inside a measured package (the mascot art tests' owls,
imported as ``mascot_demo_art.owls.<name>`` from the test's temp folder) gets that temp file
measured as product code. On the machine that ran the tests the file still exists, so the report
works and nothing shows; on CircleCI's coverage-combine machine, which has only the checkout, the
report stops with "No source for code" (#346's first CI run after #350 moved the combine to its
own machine). pyproject.toml's ``omit`` leaves out the planted owls; this check catches the next
planted module of any test before CI does.

A measured file passes when it is inside the repository (its sources, or nox's environments in
``.nox/``) or inside a ``site-packages`` folder (an installed copy, which ``[tool.coverage.paths]``
maps back to the repository's source). Anything else (a temp folder, a home directory) is named.

Run with the repository root as the working directory:
``python -m tests.coverage_measured_files COVERAGE_DATA_FILE`` (the test session after its runs,
and coverage-combine after combining). Needs only coverage. Tests:
tests/test_coverage_measured_files.py.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from coverage import CoverageData

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

# An installed package's folder; [tool.coverage.paths] maps its files back to the source
INSTALLED_PACKAGES_FOLDER: Final = 'site-packages'


def foreign_files(*, measured: Iterable[str], repository: Path) -> list[str]:
    """Return the measured files outside the repository and every installed-packages folder.

    Args:
        measured: The files coverage measured, as its data names them.
        repository: The repository's root.

    Returns:
        The foreign files, sorted.

    """
    root = repository.resolve()
    return sorted(
        name
        for name in measured
        if not Path(name).resolve().is_relative_to(root)
        and INSTALLED_PACKAGES_FOLDER not in Path(name).parts
    )


def main(arguments: Sequence[str]) -> int:
    """Name each measured file outside the repository, read from the coverage data file named.

    Args:
        arguments: The command's arguments: one coverage data file.

    Returns:
        0 when every measured file is the repository's, else 1 (2 for a wrong argument count or
        a data file that does not exist).

    """
    if len(arguments) != 1:
        sys.stderr.write('usage: python -m tests.coverage_measured_files COVERAGE_DATA_FILE\n')
        return 2
    data_file = Path(arguments[0])
    if not data_file.is_file():
        sys.stderr.write(f'coverage measured files: no coverage data file {data_file}\n')
        return 2
    data = CoverageData(basename=str(data_file))
    data.read()
    foreign = foreign_files(measured=data.measured_files(), repository=Path.cwd())
    for name in foreign:
        sys.stderr.write(
            f'coverage measured files: {name} is outside the repository: a test imported a'
            ' module it wrote into a measured package; add its folder to'
            ' [tool.coverage.run] omit in pyproject.toml\n'
        )
    if foreign:
        return 1
    sys.stdout.write(
        f"coverage measured files: all {len(data.measured_files())} are the repository's\n"
    )
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
