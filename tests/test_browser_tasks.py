"""Work the page starts without waiting for it (browser/browser_tasks.py), and the guard for it.

A task nobody awaits drops its exception: asyncio reports it only when the task is collected
("Task exception was never retrieved"), and the page's log never shows it. A failed file open in the
browser was silent that way (bugs/2026-12-13-browser-failed-file-open-is-silent.md). The property:
every task browser/ starts has its failure observed. ``start_in_background`` keeps the task until
it ends and logs its exception on ``game.browser``; the guard fails on any task started in
browser/*.py another way, and on an async function handed to the page or the loop as a callback
(its coroutine would never be awaited).
"""

from __future__ import annotations

import ast
import asyncio
import gc
import logging
from typing import TYPE_CHECKING

import pytest

from tests.browser_page_stand_ins import StandInPage, load_browser_module
from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    import types
    from collections.abc import Iterable
    from pathlib import Path

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

BROWSER_DIRECTORY = PROJECT_ROOT / 'browser'
# The one module allowed to start a task
TASK_HELPER_PATH = BROWSER_DIRECTORY / 'browser_tasks.py'
# What starts a task (or a future) that nobody has to await
TASK_STARTERS = frozenset({'ensure_future', 'create_task'})
# What calls a function later, from the page or the loop: an async function there makes a coroutine
# nobody awaits
CALLBACK_TAKERS = frozenset({'create_proxy', 'create_once_callable', 'call_soon', 'call_later'})
# Event-loop turns a test may take for a task to finish (then it fails instead of hanging)
TURN_LIMIT = 1000


def load_browser_tasks(*, mocker: MockerFixture) -> types.ModuleType:
    """Load browser/browser_tasks.py on a stand-in page.

    Returns:
        The module.
    """
    return load_browser_module(mocker=mocker, page=StandInPage(), module_name='browser_tasks')


def logged(*, caplog: pytest.LogCaptureFixture) -> list[tuple[str, int, str]]:
    """Return what was logged on ``game.browser`` and asyncio's logger, as (name, level, text).

    Returns:
        One tuple per record, in order.
    """
    return [
        (record.name, record.levelno, record.getMessage())
        for record in caplog.records
        if record.name in {'game.browser', 'asyncio'}
    ]


async def settle() -> None:
    """Give the event loop turns until every task but this one has finished.

    Raises:
        AssertionError: If one is still running after TURN_LIMIT turns.
    """
    for _ in range(TURN_LIMIT):
        await asyncio.sleep(0)
        if len(asyncio.all_tasks()) == 1:
            # One more turn: an ended task's done callbacks run on the turn after it ends
            await asyncio.sleep(0)
            return
    message = f'a task was still running after {TURN_LIMIT} event-loop turns'
    raise AssertionError(message)


def test_a_task_is_kept_until_it_ends_then_released(mocker: MockerFixture) -> None:
    """The loop holds tasks weakly: the given set holds it while it runs, and not after."""
    tasks = load_browser_tasks(mocker=mocker)
    running: set[asyncio.Task[object]] = set()

    async def work() -> str:
        await asyncio.sleep(0)
        return 'done'

    async def start_and_settle() -> tuple[int, int, str]:
        task = tasks.start_in_background(work=work(), description='Some work', keep_in=running)
        held_while_running = len(running)
        await settle()
        return held_while_running, len(running), task.result()

    assert asyncio.run(start_and_settle()) == (1, 0, 'done')


@pytest.mark.expected_log('ERROR', 'game.browser', 'Some work failed', count=1)
def test_a_task_that_raises_is_logged_with_its_traceback_not_left_for_asyncio(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """Its exception is an error on game.browser naming the work; asyncio has nothing to report."""
    tasks = load_browser_tasks(mocker=mocker)
    defect = RuntimeError('a defect')

    async def work() -> None:
        await asyncio.sleep(0)
        raise defect

    async def start_and_settle() -> None:
        tasks.start_in_background(work=work(), description='Some work', keep_in=set())
        await settle()

    with caplog.at_level(logging.INFO):
        asyncio.run(start_and_settle())
        gc.collect()

    assert logged(caplog=caplog) == [('game.browser', logging.ERROR, 'Some work failed')]
    exception_info = caplog.records[-1].exc_info
    assert isinstance(exception_info, tuple)
    assert exception_info[1] is defect


@pytest.mark.parametrize('outcome', ['returns', 'is cancelled'])
def test_a_task_that_returns_or_is_cancelled_logs_nothing(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture, outcome: str
) -> None:
    """Only an exception is a failure: a result or a cancellation is not logged."""
    tasks = load_browser_tasks(mocker=mocker)
    running: set[asyncio.Task[object]] = set()

    async def work() -> None:
        await asyncio.sleep(0)

    async def start_and_settle() -> None:
        task = tasks.start_in_background(work=work(), description='Some work', keep_in=running)
        if outcome == 'is cancelled':
            task.cancel()
        await settle()

    with caplog.at_level(logging.INFO):
        asyncio.run(start_and_settle())
        gc.collect()

    assert logged(caplog=caplog) == []
    assert running == set()


def page_module_paths() -> list[Path]:
    """Return every Python module in browser/.

    Returns:
        The paths, sorted.
    """
    return sorted(BROWSER_DIRECTORY.glob('*.py'))


def unobserved_task_findings(*, paths: Iterable[Path], helper_path: Path) -> list[str]:
    """Find each task started outside the helper, and each async function given as a callback.

    Returns:
        One ``path:line: what`` line per finding, sorted.
    """
    findings: list[str] = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        async_names = {
            node.name for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called = called_name(node=node)
            if called in TASK_STARTERS and path != helper_path:
                findings.append(
                    f'{path.name}:{node.lineno}: {called} (use browser_tasks.start_in_background)'
                )
            if called in CALLBACK_TAKERS and node.args:
                given = called_name_of(node=node.args[0])
                if given in async_names:
                    findings.append(
                        f'{path.name}:{node.lineno}: async {given} given to {called} '
                        '(its coroutine is never awaited)'
                    )
    return sorted(findings)


def called_name(*, node: ast.Call) -> str | None:
    """Name what a call calls (``asyncio.ensure_future(...)``: ``ensure_future``).

    Returns:
        The name, or None for a call of something unnamed.
    """
    return called_name_of(node=node.func)


def called_name_of(*, node: ast.AST) -> str | None:
    """Name a function reference: ``name`` or ``something.name``.

    Returns:
        The name, or None for anything else.
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def test_every_task_browser_starts_has_its_failure_observed() -> None:
    """No module starts a task except through start_in_background, or hands the page a coroutine."""
    paths = page_module_paths()

    assert TASK_HELPER_PATH in paths
    assert unobserved_task_findings(paths=paths, helper_path=TASK_HELPER_PATH) == []


def test_the_scan_finds_the_copy_that_failed_silently(tmp_path: Path) -> None:
    """The old picker lines (the silent failure) are found: the guard fails on its own defect."""
    planted = tmp_path / 'browser_user_files.py'
    planted.write_text(
        'import asyncio\n'
        'from pyodide.ffi import create_proxy\n'
        '\n'
        'class BrowserUserFiles:\n'
        '    def chosen(self, files, on_opened):\n'
        '        task = asyncio.ensure_future(self._copy_in(files.item(0), on_opened))\n'
        '        other = asyncio.get_running_loop().create_task(self._copy_in(None, None))\n'
        '\n'
        '    async def _copy_in(self, chosen_file, on_opened):\n'
        '        on_opened(await chosen_file.arrayBuffer())\n'
        '\n'
        '    def listen(self):\n'
        '        return create_proxy(self._copy_in)\n',
        encoding='utf-8',
    )

    findings = unobserved_task_findings(paths=[planted], helper_path=TASK_HELPER_PATH)

    assert findings == [
        (
            'browser_user_files.py:13: async _copy_in given to create_proxy '
            '(its coroutine is never awaited)'
        ),
        'browser_user_files.py:6: ensure_future (use browser_tasks.start_in_background)',
        'browser_user_files.py:7: create_task (use browser_tasks.start_in_background)',
    ]
