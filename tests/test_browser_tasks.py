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

from tests.browser_page_stand_ins import StandInPage, load_browser_module, page_log_records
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
# What starts a task (or a future) that nobody has to await. Checked against asyncio's API
# (round 2, review N-3): ensure_future, create_task (also a TaskGroup's and a loop's), gather,
# shield, as_completed, run_coroutine_threadsafe and a loop's run_in_executor schedule work whose
# result nobody has to read. Not starters: run and a loop's run_until_complete wait for it; wait,
# wait_for and timeout are awaited by their caller; sleep, create_future and call_* take no
# coroutine (call_* are callback takers, below)
TASK_STARTERS = frozenset({
    'ensure_future',
    'create_task',
    'gather',
    'shield',
    'as_completed',
    'run_coroutine_threadsafe',
    'run_in_executor',
})
# A class whose call schedules a task; as a type (``asyncio.Task[None]``) it starts nothing
TASK_CLASSES = frozenset({'Task'})
# What calls a function later, from the page or the loop: an async function there makes a coroutine
# nobody awaits
CALLBACK_TAKERS = frozenset({
    'create_proxy',
    'create_once_callable',
    'call_soon',
    'call_later',
    'call_at',
    'add_done_callback',
    'addEventListener',
    'setTimeout',
    'setInterval',
    'requestAnimationFrame',
    'then',
    'catch',
})
# Event-loop turns a test may take for a task to finish (then it fails instead of hanging)
TURN_LIMIT = 1000


def load_browser_tasks(*, mocker: MockerFixture) -> types.ModuleType:
    """Load browser/browser_tasks.py on a stand-in page.

    Returns:
        The module.
    """
    return load_browser_module(mocker=mocker, page=StandInPage(), module_name='browser_tasks')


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

    assert page_log_records(caplog=caplog) == [('game.browser', logging.ERROR, 'Some work failed')]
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

    assert page_log_records(caplog=caplog) == []
    assert running == set()


def page_module_paths() -> list[Path]:
    """Return every Python module in browser/.

    Returns:
        The paths, sorted.
    """
    return sorted(BROWSER_DIRECTORY.glob('*.py'))


def unobserved_task_findings(*, paths: Iterable[Path], helper_path: Path) -> list[str]:
    """Find each task started outside the helper, and each async function given as a callback.

    Started: any reference to a task starter, called or not (``asyncio.ensure_future``, a bare
    ``create_task`` attribute, ``from asyncio import ensure_future as spawn`` and every use of
    ``spawn``, ``getattr(asyncio, 'gather')``). Given as a callback: an async function of any of
    ``paths`` (the bundle imports browser/ modules by name, so ``browser_storage.flush`` counts)
    referred to anywhere in a callback taker's arguments: directly, in a lambda, in a partial.

    Returns:
        One ``path:line: what`` line per finding, sorted.
    """
    paths = list(paths)
    trees = {
        path: ast.parse(path.read_text(encoding='utf-8'), filename=str(path)) for path in paths
    }
    async_names = {
        node.name
        for tree in trees.values()
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
    }
    findings: list[str] = []
    for path, tree in trees.items():
        if path != helper_path:
            findings.extend(task_starter_findings(path=path, tree=tree))
        findings.extend(async_callback_findings(path=path, tree=tree, async_names=async_names))
    return sorted(findings)


def task_starter_findings(*, path: Path, tree: ast.Module) -> list[str]:
    """Find every reference to a task starter in one module, aliases included.

    Returns:
        One ``path:line: what`` line per reference.
    """
    advice = '(use browser_tasks.start_in_background)'
    aliases = {
        alias.asname: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name in TASK_STARTERS and alias.asname is not None
    }
    findings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            findings.extend(
                f'{path.name}:{node.lineno}: {alias.name} {advice}'
                for alias in node.names
                if alias.name in TASK_STARTERS
            )
            continue
        # Names, attributes and getattr calls are expressions: each has a line
        if not isinstance(node, ast.expr):
            continue
        name = referred_name(node=node)
        if isinstance(node, ast.Call) and referred_name(node=node.func) in TASK_CLASSES:
            findings.append(f'{path.name}:{node.lineno}: {referred_name(node=node.func)} {advice}')
        elif name in TASK_STARTERS:
            findings.append(f'{path.name}:{node.lineno}: {name} {advice}')
        elif name in aliases and isinstance(node, ast.Name):
            findings.append(
                f'{path.name}:{node.lineno}: {name}, an alias of {aliases[name]} {advice}'
            )
    return findings


def async_callback_findings(*, path: Path, tree: ast.Module, async_names: set[str]) -> list[str]:
    """Find each async function referred to in a callback taker's arguments in one module.

    Returns:
        One ``path:line: what`` line per callback taker call.
    """
    findings: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        taker = referred_name(node=node.func)
        if taker not in CALLBACK_TAKERS:
            continue
        arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
        given = sorted({
            name
            for argument in arguments
            for inner in ast.walk(argument)
            if (name := referred_name(node=inner)) in async_names
        })
        findings.extend(
            f'{path.name}:{node.lineno}: async {name} given to {taker} '
            '(its coroutine is never awaited)'
            for name in given
        )
    return findings


def referred_name(*, node: ast.AST) -> str | None:
    """Name what a node refers to: ``name``, ``something.name`` or ``getattr(x, 'name')``.

    Returns:
        The name, or None for anything else.
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    is_getattr = (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'getattr'
    )
    if is_getattr and len(node.args) > 1:
        name = node.args[1]
        if isinstance(name, ast.Constant) and isinstance(name.value, str):
            return name.value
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


# The forms review I-3 planted that the first guard passed: (name, source, the finding it must
# give). Each is a module of its own beside a browser_storage.py whose async ``flush`` it may use.
PLANTED_FORMS = [
    (
        'an import alias of ensure_future',
        (
            'from asyncio import ensure_future as spawn\n'
            '\n'
            'def chosen(user_files, chosen_file):\n'
            '    spawn(user_files.copy_in(chosen_file))\n'
        ),
        'planted.py:1: ensure_future (use browser_tasks.start_in_background)',
    ),
    (
        'a lambda wrapping an async call, given to create_proxy',
        (
            'from pyodide.ffi import create_proxy\n'
            '\n'
            'async def copy_in(chosen_file):\n'
            '    return chosen_file\n'
            '\n'
            'def listen(chosen_file):\n'
            '    return create_proxy(lambda _event: copy_in(chosen_file))\n'
        ),
        'planted.py:7: async copy_in given to create_proxy (its coroutine is never awaited)',
    ),
    (
        'gather, not awaited',
        (
            'import asyncio\n'
            '\n'
            'def chosen(user_files, chosen_file):\n'
            '    asyncio.gather(user_files.copy_in(chosen_file))\n'
        ),
        'planted.py:4: gather (use browser_tasks.start_in_background)',
    ),
    (
        "another module's async function given to create_proxy",
        (
            'import browser_storage\n'
            'from pyodide.ffi import create_proxy\n'
            '\n'
            'def listen():\n'
            '    return create_proxy(browser_storage.flush)\n'
        ),
        'planted.py:5: async flush given to create_proxy (its coroutine is never awaited)',
    ),
    (
        'call_soon with a lambda that starts a task through an alias',
        (
            'import asyncio\n'
            'from asyncio import ensure_future as spawn\n'
            '\n'
            'def chosen(user_files, chosen_file):\n'
            '    loop = asyncio.get_running_loop()\n'
            '    loop.call_soon(lambda: spawn(user_files.copy_in(chosen_file)))\n'
        ),
        'planted.py:6: spawn, an alias of ensure_future (use browser_tasks.start_in_background)',
    ),
    # Round 2 (review N-3): more of asyncio's ways to schedule work nobody has to await
    (
        'shield, not awaited',
        (
            'import asyncio\n'
            '\n'
            'def chosen(user_files, chosen_file):\n'
            '    asyncio.shield(user_files.copy_in(chosen_file))\n'
        ),
        'planted.py:4: shield (use browser_tasks.start_in_background)',
    ),
    (
        'run_coroutine_threadsafe',
        (
            'import asyncio\n'
            '\n'
            'def chosen(loop, user_files, chosen_file):\n'
            '    asyncio.run_coroutine_threadsafe(user_files.copy_in(chosen_file), loop)\n'
        ),
        'planted.py:4: run_coroutine_threadsafe (use browser_tasks.start_in_background)',
    ),
    (
        'as_completed, partly read',
        (
            'import asyncio\n'
            '\n'
            'def chosen(user_files, chosen_files):\n'
            '    return asyncio.as_completed([user_files.copy_in(f) for f in chosen_files])\n'
        ),
        'planted.py:4: as_completed (use browser_tasks.start_in_background)',
    ),
    (
        'run_in_executor, not awaited',
        (
            'import asyncio\n'
            '\n'
            'def chosen(work):\n'
            '    asyncio.get_running_loop().run_in_executor(None, work)\n'
        ),
        'planted.py:4: run_in_executor (use browser_tasks.start_in_background)',
    ),
    (
        'a Task made directly',
        (
            'import asyncio\n'
            '\n'
            'def chosen(user_files, chosen_file):\n'
            '    asyncio.Task(user_files.copy_in(chosen_file))\n'
        ),
        'planted.py:4: Task (use browser_tasks.start_in_background)',
    ),
]


@pytest.mark.parametrize(
    ('source', 'finding'),
    [pytest.param(source, finding, id=name) for name, source, finding in PLANTED_FORMS],
)
def test_the_scan_finds_each_form_the_first_guard_missed(
    tmp_path: Path, source: str, finding: str
) -> None:
    """Aliases, lambdas, gather, and async functions of other browser/ modules are found too."""
    other_module = tmp_path / 'browser_storage.py'
    other_module.write_text('async def flush():\n    return None\n', encoding='utf-8')
    planted = tmp_path / 'planted.py'
    planted.write_text(source, encoding='utf-8')

    findings = unobserved_task_findings(paths=[other_module, planted], helper_path=TASK_HELPER_PATH)

    assert finding in findings


def test_a_task_type_in_an_annotation_is_not_a_finding(tmp_path: Path) -> None:
    """``asyncio.Task[...]`` as a type starts nothing: only a call of Task does."""
    planted = tmp_path / 'planted.py'
    planted.write_text(
        'import asyncio\n\npending: set[asyncio.Task[None]] = set()\n', encoding='utf-8'
    )

    assert unobserved_task_findings(paths=[planted], helper_path=TASK_HELPER_PATH) == []
