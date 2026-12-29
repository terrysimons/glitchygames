"""Every child process outside the tests is started through glitchygames/process.py.

``process.run_command`` and ``run_command_stopped_at_timeout`` hold the child until it is
reaped, however the wait ends (bugs/2026-11-20-process-stop-tests-failed-under-load.md:
``subprocess.run`` answers Ctrl-C with SIGKILL and no wait, and ``glitchygames record-trace``
exited with its game a zombie). A direct ``subprocess.run`` or ``Popen`` elsewhere would bring
that back, so this fails on any call that starts a process (``subprocess``'s, ``os``'s spawns,
forks and execs, ``asyncio``'s subprocesses, ``multiprocessing``'s workers and the pool of
``concurrent.futures``) in a tracked Python file outside the tests, unless
it is in ALLOWED_LAUNCHES with its reason.

``process.py`` starts no ``multiprocessing`` worker, so one is always an allowance. Its target must
call ``process.end_with_the_parent`` first, or a killed parent leaves it running
(bugs/2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md). That is checked for every start
(``workers_that_may_outlive_their_parent``), each a ``multiprocessing.Process(target=NAME, ...)``
whose ``NAME`` is a function of its own module or of one beside it: any other kind is refused, as
nothing here could tell what it runs.

``start_command``'s child is the long-lived kind, and outlives a killed starter unless it is started
with ``options=StartOptions(ends_with_this_process=True)``. So each start without it is refused too,
unless OUTLIVING_STARTS lists it with what else ends the child
(bugs/2026-12-16-hand-run-tools-leave-their-children-running.md). ``start_command`` under another
name is seen, and any use of it but a call (``partial``, a variable) is refused, as the options that
reach it cannot be read. So is a ``WatchedChild`` made directly, which has no watcher.

The tests (``tests/``, each member's ``tests/``) start processes as they need to; the AI service
(``services/ai-service/``) is its own project that shares no code with the engine.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import pytest

from glitchygames.process import OutputCapture, run_command
from tests.ast_scanning import PROJECT_ROOT, import_bindings, qualified_name

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

GIT_TIMEOUT_SECONDS = 60
# The modules whose process-starting calls are looked for
WATCHED_MODULES = frozenset({
    'subprocess',
    'os',
    'asyncio',
    'multiprocessing',
    # For ``import concurrent.futures``, which binds the first name
    'concurrent',
    'concurrent.futures',
})
# The calls that start a process
LAUNCHING_CALLS = frozenset({
    'subprocess.run',
    'subprocess.Popen',
    'subprocess.call',
    'subprocess.check_call',
    'subprocess.check_output',
    'subprocess.getoutput',
    'subprocess.getstatusoutput',
    'os.system',
    'os.popen',
    'os.fork',
    'os.forkpty',
    'os.posix_spawn',
    'os.posix_spawnp',
    'os.spawnl',
    'os.spawnle',
    'os.spawnlp',
    'os.spawnlpe',
    'os.spawnv',
    'os.spawnve',
    'os.spawnvp',
    'os.spawnvpe',
    'os.execl',
    'os.execle',
    'os.execlp',
    'os.execlpe',
    'os.execv',
    'os.execve',
    'os.execvp',
    'os.execvpe',
    'asyncio.create_subprocess_exec',
    'asyncio.create_subprocess_shell',
    'multiprocessing.Process',
    'multiprocessing.Pool',
    'multiprocessing.Manager',
    # Its result has each of the three
    'multiprocessing.get_context',
    'concurrent.futures.ProcessPoolExecutor',
})
# Files whose ``multiprocessing.get_context`` call makes a context for a queue's locks and starts
# no worker (no ``.Process`` on it), so the two worker checks below leave it be
CONTEXT_WITHOUT_WORKERS = frozenset({'src/apps/bitmappy/src/bitmappy/ai_response_reader.py'})
# Those that start a Python worker of this program, by their first names
WORKER_MODULES = ('multiprocessing.', 'concurrent.futures.')
# What such a worker's target calls before anything else (glitchygames.process)
ENDS_WITH_ITS_PARENT = 'end_with_the_parent'
# What it calls next, so its log lines reach the parent's handlers (glitchygames.worker_log_relay)
SENDS_LOGS_TO_ITS_PARENT = 'send_logs_to_parent'
# Where tracked Python files may start processes their own way: the tests, and the AI service
UNSCANNED_GLOBS = ('tests/**', 'src/*/*/tests/**', 'services/**')
# Each launch allowed outside process.py, by file: the calls, and why it is not process.py's
ALLOWED_LAUNCHES: dict[str, tuple[frozenset[str], str]] = {
    'src/glitchygames/process.py': (
        frozenset({'subprocess.run', 'subprocess.Popen'}),
        'the launchers themselves, start_command, and its one ps listing',
    ),
    'src/apps/bitmappy/src/bitmappy/ai_manager.py': (
        frozenset({'multiprocessing.Process'}),
        'the AI worker, which ends with the editor (ai_worker.run_ai_worker_process)',
    ),
    'src/apps/bitmappy/src/bitmappy/ai_response_reader.py': (
        frozenset({'multiprocessing.get_context'}),
        (
            "the AI worker's response queue takes the default context only to make its Lock and "
            "BoundedSemaphore: no process starts (the worker is ai_manager.py's), and it runs "
            "only after AIManager.setup's AI-off check"
        ),
    ),
    'ansible/roles/ai_service/files/smoke_test.py': (
        frozenset({'subprocess.run', 'subprocess.Popen'}),
        'copied to a host and run alone, where the engine is not installed',
    ),
    'ansible/roles/raspberry_pi_audio/files/apply_hdmi_audio.py': (
        frozenset({'subprocess.run'}),
        (
            'copied to a Pi and run alone by the raspberry_pi_audio role (wpctl in the game '
            "user's session), where the engine is not installed"
        ),
    ),
    'scripts/audio_glitch_probe.py': (
        frozenset({'subprocess.run'}),
        'a hand-run probe; to move to run_command',
    ),
    'scripts/build_browser_bundle.py': (
        frozenset({'subprocess.run'}),
        'git and the submodule build script, outside the engine; to move to run_command',
    ),
    'scripts/generate_sbom.py': (
        frozenset({'subprocess.run'}),
        'syft, a third-party tool; to move to run_command',
    ),
    'scripts/measure_on_raspberry_pi.py': (
        frozenset({'subprocess.Popen'}),
        'ssh fed through its standard input',
    ),
}
# The launcher whose child outlives a killed starter, the option with which it does not, and the
# class only the launcher makes
LONG_LIVED_LAUNCHER = 'glitchygames.process.start_command'
ENDS_WITH_ITS_STARTER = 'ends_with_this_process'
WATCHED_CHILD = 'glitchygames.process.WatchedChild'
LAUNCHER_MODULES = frozenset({'glitchygames', 'glitchygames.process'})
# How many starts each file makes without the option, and why they may
OUTLIVING_STARTS: dict[str, tuple[int, str]] = {
    'src/glitchygames/replay/tools/compare.py': (
        1,
        (
            "the onion skin's replay of OLD: its next frame write fails and it stops; and the "
            'option needs sys.executable to be Python, which it is not in a frozen app'
        ),
    ),
    'scripts/ai_behaviour/paired.py': (
        1,
        'a paired worker: its input ends, and then it does, after at most the question in hand',
    ),
    'scripts/reproduce_killpg_fork_race.py': (
        1,
        (
            'reproduces the stop of a child leading its own group, which the option changes; its '
            'members sleep 30 s'
        ),
    ),
    'scripts/reproduce_orphaned_test_processes.py': (
        1,
        'reproduces what a stopped pytest run leaves; the run is one test and ends by itself',
    ),
    'scripts/reproduce_process_stop_under_load.py': (
        1,
        (
            'counts what a stopped pytest run leaves running: the option kills its group with no '
            'grace, which would change the count'
        ),
    ),
}
# A file that starts a process each way the scan must see
LAUNCHING_SOURCE = (
    'import os\n'
    'import subprocess as sp\n'
    'from subprocess import run as run_it\n'
    'sp.Popen(["game"])\n'
    'run_it(["game"])\n'
    'os.system("game")\n'
    'import multiprocessing\n'
    'from concurrent.futures import ProcessPoolExecutor\n'
    'multiprocessing.Process(target=print)\n'
    'multiprocessing.get_context("spawn").Process(target=print)\n'
    'ProcessPoolExecutor()\n'
)


def launches(*, source: str) -> list[tuple[int, str]]:
    """Find every call in a module's source that starts a process.

    Returns:
        Each call's line and qualified name, in the source's order.

    """
    return sorted((call.lineno, name) for call, name in launching_calls(tree=ast.parse(source)))


def launching_calls(*, tree: ast.Module) -> list[tuple[ast.Call, str]]:
    """Find every call in a parsed module that starts a process.

    Returns:
        Each call and its qualified name.

    """
    bindings = import_bindings(tree=tree, watched_modules=WATCHED_MODULES)
    return [
        (node, name)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            name := qualified_name(
                node=node.func, bindings=bindings, watched_modules=WATCHED_MODULES
            )
        )
        in LAUNCHING_CALLS
    ]


def has_the_option(*, call: ast.Call) -> bool:
    """Tell whether a ``start_command`` call says, there in the call, that its child ends with it.

    Returns:
        True for ``options=StartOptions(..., ends_with_this_process=True)``.

    """
    return any(
        keyword.arg == 'options'
        and isinstance(keyword.value, ast.Call)
        and any(
            option.arg == ENDS_WITH_ITS_STARTER and ast.unparse(option.value) == 'True'
            for option in keyword.value.keywords
        )
        for keyword in call.keywords
    )


def annotation_expressions(*, tree: ast.Module) -> list[ast.expr]:
    """Find every annotation in a module: of arguments, returns and annotated assignments.

    Returns:
        The annotations' expressions.

    """
    found: list[ast.expr | None] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg):
            found.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            found.append(node.annotation)
    return [annotation for annotation in found if annotation is not None]


def starts_that_may_outlive_their_starter(*, source: str) -> list[int]:
    """Find each use of ``start_command`` whose child may outlive a killed starter.

    Returns:
        The line of each use that is not a call with the option (``has_the_option``), and of each
        ``WatchedChild`` made directly.

    """
    tree = ast.parse(source)
    bindings = import_bindings(tree=tree, watched_modules=LAUNCHER_MODULES)

    def is_a(node: ast.expr, name: str) -> bool:
        return name == qualified_name(
            node=node, bindings=bindings, watched_modules=LAUNCHER_MODULES
        )

    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    # Naming it in a type starts nothing
    in_annotations = {
        id(node)
        for annotation in annotation_expressions(tree=tree)
        for node in ast.walk(annotation)
    }
    with_the_option = {id(call.func) for call in calls if has_the_option(call=call)}
    launchers = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.Name, ast.Attribute))
        and is_a(node, LONG_LIVED_LAUNCHER)
        and id(node) not in with_the_option
        and id(node) not in in_annotations
    ]
    made_directly = [call for call in calls if is_a(call.func, WATCHED_CHILD)]
    return sorted(node.lineno for node in (*launchers, *made_directly))


def function_named(*, name: str, module: Path) -> ast.FunctionDef | None:
    """Find a function a module defines, or imports from a module beside it.

    Returns:
        The function, or None when it is neither.

    """
    tree = ast.parse(module.read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module is not None:
            for alias in node.names:
                beside = module.with_name(f'{node.module}.py')
                if (alias.asname or alias.name) == name and beside.is_file():
                    return function_named(name=alias.name, module=beside)
    return None


def ends_with_its_parent(*, function: ast.FunctionDef) -> bool:
    """Tell whether a function's first statement, after its docstring, is the helper's call.

    Returns:
        True when it is ``end_with_the_parent()``.

    """
    statements = function.body[1:] if ast.get_docstring(function) is not None else function.body
    return bool(statements) and ast.unparse(statements[0]) == f'{ENDS_WITH_ITS_PARENT}()'


def workers_failing(*, module: Path, check: Callable[[ast.FunctionDef], bool]) -> list[str]:
    """Find the workers a module starts whose target does not pass ``check``.

    Returns:
        Each one as "line: the call's name", one whose target cannot be read included.

    """
    found = []
    for call, name in launching_calls(tree=ast.parse(module.read_text(encoding='utf-8'))):
        if not name.startswith(WORKER_MODULES):
            continue
        if name == 'multiprocessing.get_context' and any(
            module.as_posix().endswith(file) for file in CONTEXT_WITHOUT_WORKERS
        ):
            continue
        targets = [keyword.value for keyword in call.keywords if keyword.arg == 'target']
        function = (
            function_named(name=targets[0].id, module=module)
            if name == 'multiprocessing.Process' and targets and isinstance(targets[0], ast.Name)
            else None
        )
        if function is None or not check(function):
            found.append(f'{call.lineno}: {name}')
    return found


def workers_that_may_outlive_their_parent(*, module: Path) -> list[str]:
    """Find the workers a module starts whose target does not first call the helper.

    Returns:
        Each one as "line: the call's name", one whose target cannot be read included.

    """
    return workers_failing(
        module=module, check=lambda function: ends_with_its_parent(function=function)
    )


def sends_its_logs_to_its_parent(*, function: ast.FunctionDef) -> bool:
    """Tell whether a function's statement after ``end_with_the_parent()`` sends its logs up.

    Returns:
        True when it is ``send_logs_to_parent(...)``.

    """
    statements = function.body[1:] if ast.get_docstring(function) is not None else function.body
    return (
        len(statements) > 1
        and isinstance(statements[1], ast.Expr)
        and isinstance(statements[1].value, ast.Call)
        and ast.unparse(statements[1].value.func) == SENDS_LOGS_TO_ITS_PARENT
    )


def workers_whose_logs_stay_in_the_worker(*, module: Path) -> list[str]:
    """Find the workers a module starts whose target does not send its logs to the parent.

    Returns:
        Each one as "line: the call's name".

    """
    return workers_failing(
        module=module, check=lambda function: sends_its_logs_to_its_parent(function=function)
    )


def scanned_files(*, project_root: Path) -> list[str]:
    """Return every tracked Python file outside UNSCANNED_GLOBS, relative to the repository.

    Returns:
        The paths, POSIX-style.

    """
    completed = run_command(
        command=['git', 'ls-files', '-z', '--', '*.py'],
        environment=os.environ,
        working_directory=project_root,
        capture_output=OutputCapture.APART,
        timeout_seconds=GIT_TIMEOUT_SECONDS,
    )
    names = [name for name in completed.stdout.split('\0') if name]
    return [
        name
        for name in names
        if not any(PurePosixPath(name).full_match(glob) for glob in UNSCANNED_GLOBS)
    ]


def launches_not_allowed(*, project_root: Path, files: list[str]) -> dict[str, list[str]]:
    """Find the launches in ``files`` that ALLOWED_LAUNCHES does not allow.

    Returns:
        Each one as "line: call", by file, for each file holding one.

    """
    found: dict[str, list[str]] = {}
    for name in files:
        allowed, _reason = ALLOWED_LAUNCHES.get(name, (frozenset(), ''))
        source = (project_root / name).read_text(encoding='utf-8')
        refused = [
            f'{line}: {call}' for line, call in launches(source=source) if call not in allowed
        ]
        if refused:
            found[name] = refused
    return found


def test_every_child_process_outside_the_tests_is_started_through_process():
    """Use ``process.run_command`` (or ``run_command_stopped_at_timeout``, ``start_command``)."""
    found = launches_not_allowed(
        project_root=PROJECT_ROOT, files=scanned_files(project_root=PROJECT_ROOT)
    )

    assert found == {}, f'start these through glitchygames.process (file: line: call): {found}'


def test_every_worker_ends_with_its_parent():
    """Make ``end_with_the_parent()`` the first statement of the worker's target."""
    found = {
        name: workers
        for name in scanned_files(project_root=PROJECT_ROOT)
        if (workers := workers_that_may_outlive_their_parent(module=PROJECT_ROOT / name))
    }

    assert found == {}, f'these workers may outlive a killed parent (file: line: call): {found}'


def test_every_worker_sends_its_logs_to_its_parent():
    """Make ``send_logs_to_parent(...)`` the statement after ``end_with_the_parent()``.

    A spawned worker inherits none of its parent's logging handlers, so what it logs would reach
    only its own standard error (bugs/2026-12-28-ai-worker-logs-did-not-reach-the-game-log.md).
    """
    found = {
        name: workers
        for name in scanned_files(project_root=PROJECT_ROOT)
        if (workers := workers_whose_logs_stay_in_the_worker(module=PROJECT_ROOT / name))
    }

    assert found == {}, f'these workers log only to themselves (file: line: call): {found}'


@pytest.mark.parametrize(
    ('body', 'sends'),
    [
        pytest.param('end_with_the_parent()\n    send_logs_to_parent(queue)', True, id='sends'),
        pytest.param('end_with_the_parent()\n    print()', False, id='another-call'),
        pytest.param('end_with_the_parent()', False, id='nothing-after'),
        pytest.param('end_with_the_parent()\n    x = 1', False, id='not-a-call'),
    ],
)
def test_a_worker_that_keeps_its_logs_is_found(tmp_path, body, sends):
    """Only a ``Process`` whose named target sends its logs right after ending with its parent."""
    module = tmp_path / 'manager.py'
    module.write_text(
        'import multiprocessing\n'
        f'def target(queue):\n    """Work."""\n    {body}\n'
        'multiprocessing.Process(target=target)\n',
        encoding='utf-8',
    )

    assert (workers_whose_logs_stay_in_the_worker(module=module) == []) is sends


def test_every_long_lived_child_ends_with_its_starter():
    """Give ``start_command`` ``options=StartOptions(ends_with_this_process=True)``.

    A listed file's start that has gone, or has the option now, is taken off the list.
    """
    found = {
        name: len(starts)
        for name in scanned_files(project_root=PROJECT_ROOT)
        if (
            starts := starts_that_may_outlive_their_starter(
                source=(PROJECT_ROOT / name).read_text(encoding='utf-8')
            )
        )
    }

    assert found == {name: count for name, (count, _reason) in OUTLIVING_STARTS.items()}


@pytest.mark.parametrize(
    ('options', 'found'),
    [
        pytest.param('', [2], id='no-options'),
        pytest.param(', options=StartOptions(input_piped=True)', [2], id='another-option'),
        pytest.param(', options=StartOptions(ends_with_this_process=False)', [2], id='off'),
        pytest.param(', options=made_elsewhere', [2], id='not-readable-here'),
        pytest.param(', options=StartOptions(ends_with_this_process=True)', [], id='on'),
    ],
)
@pytest.mark.parametrize(
    ('imported', 'launcher'),
    [
        ('from glitchygames.process import start_command', 'start_command'),
        ('from glitchygames.process import start_command as begin', 'begin'),
        ('from glitchygames import process', 'process.start_command'),
        ('import glitchygames.process', 'glitchygames.process.start_command'),
        ('import glitchygames.process as launchers', 'launchers.start_command'),
    ],
)
def test_a_start_that_may_outlive_its_starter_is_found(imported, launcher, options, found):
    """Under any name, and only the option, readable in the call itself, is enough."""
    source = f'{imported}\n{launcher}(command=[]{options})'

    assert starts_that_may_outlive_their_starter(source=source) == found


@pytest.mark.parametrize(
    'annotation',
    [
        'def launch(starter: type[start_command]) -> None: ...',
        'def launcher() -> start_command: ...',
        'chosen: start_command | None = None',
        'def launch(*starters: start_command, **named: start_command) -> None: ...',
    ],
)
def test_an_annotation_is_no_start(annotation):
    """Naming it in a type starts nothing."""
    source = f'from glitchygames.process import start_command\n{annotation}'

    assert starts_that_may_outlive_their_starter(source=source) == []


@pytest.mark.parametrize(
    'use',
    [
        'partial(start_command, options=StartOptions(ends_with_this_process=True))',
        'begin = start_command',
        'WatchedChild(["game"])',
    ],
)
def test_a_start_whose_options_cannot_be_read_is_found(use):
    """A start handed on, or a child made without its launcher."""
    source = f'from glitchygames.process import WatchedChild, start_command\n{use}'

    assert starts_that_may_outlive_their_starter(source=source) == [2]


@pytest.mark.parametrize(
    ('start', 'may_outlive'),
    [
        pytest.param('Process(target=ends_first)', False, id='calls-it-first'),
        pytest.param('Process(target=beside)', False, id='from-the-module-beside-it'),
        pytest.param('Process(target=ends_later)', True, id='calls-it-later'),
        pytest.param('Process(target=never_ends)', True, id='never-calls-it'),
        pytest.param('Process(target=print)', True, id='a-function-not-read'),
        pytest.param('Process(None, ends_first)', True, id='a-target-with-no-name'),
        pytest.param('Pool(1)', True, id='a-pool'),
        pytest.param('get_context("spawn").Process(target=ends_first)', True, id='a-context'),
    ],
)
def test_a_worker_that_may_outlive_its_parent_is_found(tmp_path, start, may_outlive):
    """Any start but a ``Process`` whose named target calls the helper first."""
    (tmp_path / 'worker.py').write_text(
        'def in_the_worker():\n    end_with_the_parent()\n', encoding='utf-8'
    )
    module = tmp_path / 'manager.py'
    module.write_text(
        'import multiprocessing\n'
        'from .worker import in_the_worker as beside\n'
        'def ends_first():\n    """Work."""\n    end_with_the_parent()\n    print()\n'
        'def ends_later():\n    print()\n    end_with_the_parent()\n'
        'def never_ends():\n    """Work."""\n'
        f'multiprocessing.{start}\n',
        encoding='utf-8',
    )

    assert bool(workers_that_may_outlive_their_parent(module=module)) is may_outlive


def test_a_pool_is_found_through_the_packages_own_name():
    """``import concurrent.futures`` binds only ``concurrent``."""
    source = 'import concurrent.futures\nconcurrent.futures.ProcessPoolExecutor()\n'

    assert launches(source=source) == [(2, 'concurrent.futures.ProcessPoolExecutor')]


def test_every_allowed_launch_is_still_there():
    """An allowance whose launch has gone (moved to run_command) is removed, not left open."""
    files = scanned_files(project_root=PROJECT_ROOT)
    found_by_file = {
        name: {call for _line, call in launches(source=(PROJECT_ROOT / name).read_text('utf-8'))}
        for name in ALLOWED_LAUNCHES
        if name in files
    }

    assert {name: calls for name, (calls, _reason) in ALLOWED_LAUNCHES.items()} == found_by_file


def test_a_launch_is_found_however_it_is_imported():
    """Through a module alias, a name imported from the module, and ``os``."""
    assert launches(source=LAUNCHING_SOURCE) == [
        (4, 'subprocess.Popen'),
        (5, 'subprocess.run'),
        (6, 'os.system'),
        (9, 'multiprocessing.Process'),
        (10, 'multiprocessing.get_context'),
        (11, 'concurrent.futures.ProcessPoolExecutor'),
    ]


def test_a_launch_outside_the_allowances_is_refused_and_one_inside_is_not(tmp_path: Path):
    """A planted launch in a game is refused; the same calls in process.py are allowed."""
    for name in ('src/games/rally/src/rally/game.py', 'src/glitchygames/process.py'):
        path = tmp_path / name
        path.parent.mkdir(parents=True)
        path.write_text(LAUNCHING_SOURCE, encoding='utf-8')

    found = launches_not_allowed(
        project_root=tmp_path,
        files=['src/games/rally/src/rally/game.py', 'src/glitchygames/process.py'],
    )

    assert found == {
        'src/games/rally/src/rally/game.py': [
            '4: subprocess.Popen',
            '5: subprocess.run',
            '6: os.system',
            '9: multiprocessing.Process',
            '10: multiprocessing.get_context',
            '11: concurrent.futures.ProcessPoolExecutor',
        ],
        'src/glitchygames/process.py': [
            '6: os.system',
            '9: multiprocessing.Process',
            '10: multiprocessing.get_context',
            '11: concurrent.futures.ProcessPoolExecutor',
        ],
    }


def test_the_scan_covers_the_scripts_and_skips_the_tests():
    """The scripts and the engine are scanned; the engine's and the members' tests are not."""
    files = scanned_files(project_root=PROJECT_ROOT)

    assert 'scripts/generate_sbom.py' in files
    assert 'src/glitchygames/process.py' in files
    assert 'tests/test_process.py' not in files
    assert not [name for name in files if name.startswith('src/games/paddleslap/tests/')]
