"""Fixtures the art code's tests share: running a tool in-process, and owls planted for a test.

The tools find the demo's files in the repository checkout they run in
(``mascot_demo_art.demo_files``), from the current working directory upward, so every test runs
from the repository root (``in_the_repository``, autouse); a test of another checkout changes
directory itself.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import mascot_demo_art.owls
from glitchygames.testing import expected_logs

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    type ToolMain = Callable[[Sequence[str]], int]
    type ToolRunner = Callable[..., tuple[int, str]]

# src/demos/mascot-demo-art/tests/ -> the repository root
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
OWLS_PACKAGE = 'mascot_demo_art.owls'


@pytest.fixture(autouse=True)
def every_warning_is_expected(request: pytest.FixtureRequest) -> Generator[None]:
    """Fail a test that logs a WARNING-or-above record it did not declare.

    The rules are in glitchygames.testing.expected_logs. First in this file, so it is set up
    before, and torn down after, the fixtures a test asks for: their records count too.
    """
    yield from expected_logs.only_declared_warnings(request.node)


@pytest.fixture(autouse=True)
def in_the_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run each test from the repository root, where the tools find the demo's files."""
    monkeypatch.chdir(REPOSITORY_ROOT)


@pytest.fixture
def run_art_tool(capsys: pytest.CaptureFixture[str]) -> ToolRunner:
    """Return a runner: ``run_art_tool(build.main, 'hertz', '--output', path)``.

    The runner calls a tool's ``main`` with these arguments, as its command line would, and
    returns the exit code and the output (standard output then standard error). argparse's
    refusal (``SystemExit``) becomes its exit code, as the command line's would.

    The output is collected with pytest's ``capsys``, not ``contextlib.redirect_stdout``: the
    repository runs pytest with live logging (``--log-cli-level``), whose handler suspends and
    resumes global capture on each log line, which puts pytest's own file back on ``sys.stderr``
    over a redirect and loses the tool's message. ``capsys`` is what the live-log handler leaves
    in place.

    Args:
        capsys: Pytest's capture of the standard streams.

    Returns:
        The runner.

    """

    def run_tool_in_process(main: ToolMain, *arguments: str) -> tuple[int, str]:
        try:
            exit_code = main(list(arguments))
        except SystemExit as stopped:
            exit_code = int(stopped.code or 0)
        captured = capsys.readouterr()
        return int(exit_code), captured.out + captured.err

    return run_tool_in_process


@pytest.fixture
def planted_owls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path]:
    """Return a folder whose packages import as owls (``mascot_demo_art.owls.<name>``).

    The folder is added to the owls package's path for the test, so a test plants an owl without
    writing into the repository; the planted owls' modules are forgotten afterwards.

    Yields:
        The folder: write ``<name>/__init__.py`` and its modules into it.

    """
    folder = tmp_path / 'planted_owls'
    folder.mkdir()
    monkeypatch.setattr(
        mascot_demo_art.owls, '__path__', [*mascot_demo_art.owls.__path__, str(folder)]
    )
    before = set(sys.modules)
    yield folder
    for name in set(sys.modules) - before:
        if name.startswith(f'{OWLS_PACKAGE}.'):
            del sys.modules[name]
            # An imported subpackage is also an attribute of its parent package
            vars(mascot_demo_art.owls).pop(name.removeprefix(f'{OWLS_PACKAGE}.'), None)


def plant_owl(*, folder: Path, name: str, modules: dict[str, str]) -> None:
    """Write an owl package into a ``planted_owls`` folder.

    Args:
        folder: The ``planted_owls`` folder.
        name: The owl's package name.
        modules: Module name -> its source.

    """
    package = folder / name
    package.mkdir()
    (package / '__init__.py').write_text('', encoding='utf-8')
    for module, source in modules.items():
        (package / f'{module}.py').write_text(source, encoding='utf-8')


@pytest.fixture
def plant() -> Callable[..., None]:
    """Return ``plant_owl``: ``plant(folder=planted_owls, name='easel', modules={...})``.

    Returns:
        The writer.

    """
    return plant_owl
