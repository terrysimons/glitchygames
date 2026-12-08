"""No code discards the exit code of a game it runs in its own process.

A game run in this process ends with SystemExit carrying its exit code: a headless replay's is
``REPLAY_DIVERGED`` when it stopped at its first divergence. Two tools once suppressed it
(``contextlib.suppress(SystemExit)``), so a replay cut short by a divergence measured or watched
only its first frames and said nothing (bugs/2026-12-07-in-process-replays-discarded-their-exit-
code.md). The defect class, as a property: an in-process run's exit code is never discarded.

So this scans every Python file of the repository's own code (the engine and members under
``src/``, ``scripts/``, ``tests/``, ``browser/``) for:

- ``suppress(SystemExit)`` (alone or among other exceptions), which always discards the code;
- an ``except`` handler catching ``SystemExit`` (alone or in a tuple) that neither ends by raising
  again nor binds the exception and reads its ``.code``;
- a console script's entry point loaded and called in place (``entry_point.load()()``) anywhere
  but the body of ``replay_recording_in_this_process`` (glitchygames/replay/tools/children.py),
  the one shared way to replay a recording in this process, which returns the replay's
  ``ExitCode``;
- a call of that helper as a statement of its own, its ``ExitCode`` unused (but directly in a
  ``with pytest.raises(...)`` block, a test that it raises);
- ``except BaseException`` (alone or in a tuple), a bare ``except:`` or
  ``suppress(BaseException)`` that does not end by raising again (the rule of
  tests/test_base_exception_handler_source_guard.py, which scans only the engine and members,
  extended here to ``scripts/``, ``tests/`` and ``browser/``).

What an AST scan cannot see: a handler that reads ``.code`` and then drops it
(``_ = stop.code``), the helper's result kept in a name nobody reads, SystemExit or the helper
reached under another name, and an entry point loaded and called in two statements
(``game = entry_point.load(); game()``).
"""

from __future__ import annotations

import ast

from tests.ast_scanning import PROJECT_ROOT, swallowing_handlers

SCANNED_DIRECTORIES = ('src', 'scripts', 'tests', 'browser')
# Directories under those that hold no code of ours
SKIPPED_DIRECTORY_NAMES = frozenset({'__pycache__', 'node_modules', '.venv', 'build', 'dist'})
# The one place that loads and calls an entry point in this process: this function, in this module
IN_PROCESS_REPLAY_MODULE = 'src/glitchygames/replay/tools/children.py'
IN_PROCESS_REPLAY_FUNCTION = 'replay_recording_in_this_process'
SYSTEM_EXIT_NAMES = frozenset({'SystemExit', 'builtins.SystemExit'})


def scanned_files() -> list[str]:
    """Return every scanned Python file, relative to the repository, sorted.

    Returns:
        The files' POSIX paths.

    """
    return sorted(
        path.relative_to(PROJECT_ROOT).as_posix()
        for directory in SCANNED_DIRECTORIES
        for path in (PROJECT_ROOT / directory).rglob('*.py')
        if not SKIPPED_DIRECTORY_NAMES.intersection(path.relative_to(PROJECT_ROOT).parts)
    )


def catches_system_exit(handler: ast.ExceptHandler) -> bool:
    """Tell whether a handler names SystemExit, alone or in a tuple.

    Returns:
        True when it does.

    """
    if handler.type is None:
        return False
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(ast.unparse(name) in SYSTEM_EXIT_NAMES for name in names)


def keeps_the_exit_code(handler: ast.ExceptHandler) -> bool:
    """Tell whether a handler raises the exit again (last) or reads the caught one's ``.code``.

    Returns:
        True when it does.

    """
    last = handler.body[-1]
    if isinstance(last, ast.Raise) and last.exc is None:
        return True
    if handler.name is None:
        return False
    return any(
        isinstance(node, ast.Attribute)
        and node.attr == 'code'
        and isinstance(node.value, ast.Name)
        and node.value.id == handler.name
        for statement in handler.body
        for node in ast.walk(statement)
    )


def calls_an_entry_point_in_place(call: ast.Call) -> bool:
    """Tell whether a call is ``<something>.load()()``: an entry point loaded and run here.

    Returns:
        True when it is.

    """
    inner = call.func
    return (
        isinstance(inner, ast.Call)
        and isinstance(inner.func, ast.Attribute)
        and inner.func.attr == 'load'
        and not inner.args
        and not inner.keywords
    )


def drops_the_helpers_result(statement: ast.Expr) -> bool:
    """Tell whether a statement is a call of the shared helper alone, its ExitCode unused.

    Returns:
        True when it is.

    """
    call = statement.value
    if not isinstance(call, ast.Call):
        return False
    function = call.func
    name = function.attr if isinstance(function, ast.Attribute) else getattr(function, 'id', None)
    return name == IN_PROCESS_REPLAY_FUNCTION


def statements_expected_to_raise(*, tree: ast.Module) -> set[ast.stmt]:
    """Return the statements directly inside a ``with pytest.raises(...)`` block.

    A helper call there is a test that it raises: there is no result to keep.

    Returns:
        The statements.

    """
    return {
        statement
        for node in ast.walk(tree)
        if isinstance(node, ast.With)
        and any(
            isinstance(item.context_expr, ast.Call)
            and ast.unparse(item.context_expr.func) == 'pytest.raises'
            for item in node.items
        )
        for statement in node.body
    }


def helper_lines(*, tree: ast.Module) -> set[int]:
    """Return the lines of the shared helper's own body (its module's other code excluded).

    Returns:
        Every line ``replay_recording_in_this_process`` spans.

    """
    return {
        line
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == IN_PROCESS_REPLAY_FUNCTION
        for line in range(node.lineno, (node.end_lineno or node.lineno) + 1)
    }


def discarded_exit_codes(*, source: str, in_process_replay_module: bool = False) -> list[int]:
    """Return the lines that can discard an in-process run's exit code.

    Args:
        source: A module's source.
        in_process_replay_module: Whether it is the module whose helper may call an entry point
            in place.

    Returns:
        Each offending line, in order.

    """
    tree = ast.parse(source)
    allowed_lines = helper_lines(tree=tree) if in_process_replay_module else set()
    expected_to_raise = statements_expected_to_raise(tree=tree)
    # A BaseException or bare except that does not raise again swallows SystemExit with the rest
    # (the engine's and members' are also held by tests/test_base_exception_handler_source_guard.py)
    lines = swallowing_handlers(source=source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ExceptHandler)
            and catches_system_exit(node)
            and not keeps_the_exit_code(node)
        ):
            lines.append(node.lineno)
        if (
            isinstance(node, ast.Expr)
            and drops_the_helpers_result(node)
            and node not in expected_to_raise
        ):
            lines.append(node.lineno)
        if not isinstance(node, ast.Call):
            continue
        if ast.unparse(node.func) in {'contextlib.suppress', 'suppress'} and any(
            ast.unparse(argument) in SYSTEM_EXIT_NAMES for argument in node.args
        ):
            lines.append(node.lineno)
        if calls_an_entry_point_in_place(node) and node.lineno not in allowed_lines:
            lines.append(node.lineno)
    return sorted(lines)


def test_no_code_discards_an_in_process_runs_exit_code():
    """Every SystemExit caught is raised again or read, and only the helper runs entry points."""
    findings = [
        f'{relative}:{line}'
        for relative in scanned_files()
        for line in discarded_exit_codes(
            source=(PROJECT_ROOT / relative).read_text(encoding='utf-8'),
            in_process_replay_module=relative == IN_PROCESS_REPLAY_MODULE,
        )
    ]

    assert findings == []


def test_the_scan_reads_every_kind_of_code_that_runs_a_game_in_process():
    """Not a vacuous pass: the scripts, the test children and the engine's handlers are read."""
    files = set(scanned_files())

    assert {
        'scripts/ai_behaviour/capture.py',
        'scripts/mirror_measurements/common.py',
        'scripts/frame_phase_probe.py',
        'tests/replay/removed_sprites_watch.py',
        'src/glitchygames/engine/game_engine.py',
        'src/apps/bitmappy/src/bitmappy/editor.py',
        'browser/boot.py',
        IN_PROCESS_REPLAY_MODULE,
    } <= files


def test_every_way_of_discarding_the_exit_code_is_found():
    """Each way: suppress, unread handlers, entry points in place, dropped results, BaseException.

    A bare handler, an unread name, a tuple, the helper's result dropped (outside a test that it
    raises), and a BaseException or bare except that does not raise again.
    """
    source = (
        'with contextlib.suppress(SystemExit):\n    run()\n'  # line 1
        'try:\n    run()\nexcept SystemExit:\n    pass\n'  # line 5
        'try:\n    run()\nexcept SystemExit as stop:\n    log()\n'  # line 9
        'try:\n    run()\nexcept (ValueError, SystemExit) as stop:\n    print(stop)\n'  # line 13
        'game_entry_point(console_script=name).load()()\n'  # line 15
        'with suppress(OSError, SystemExit):\n    run()\n'  # line 16
        'replay_recording_in_this_process(console_script=name, path=path)\n'  # line 18
        'children.replay_recording_in_this_process(console_script=name, path=path)\n'  # line 19
        'try:\n    main()\nexcept BaseException:\n    pass\n'  # line 22
        'try:\n    main()\nexcept:\n    log()\n'  # line 26
        'with contextlib.suppress(BaseException):\n    main()\n'  # line 28
    )

    assert discarded_exit_codes(source=source) == [1, 5, 9, 13, 15, 16, 18, 19, 22, 26, 28]


def test_raising_again_or_reading_the_code_keeps_it():
    """The handlers the engine, Bitmappy, the browser page and the tests use pass."""
    source = (
        'try:\n    run()\nexcept SystemExit:\n    clean()\n    raise\n'
        'try:\n    run()\nexcept SystemExit as stop:\n    status = stop.code\n'
        'try:\n    run()\nexcept (OSError, SystemExit) as stop:\n    report(stop.code)\n'
        'with contextlib.suppress(OSError):\n    run()\n'
        'entry_point.load()\n'
        'exit_code = replay_recording_in_this_process(console_script=name, path=path)\n'
        'if replay_recording_in_this_process(console_script=name, path=path):\n    fail()\n'
        'try:\n    main()\nexcept BaseException:\n    clean()\n    raise\n'
        'with pytest.raises(UnknownExitStatusError):\n'
        '    replay_recording_in_this_process(console_script=name, path=path)\n'
    )

    assert discarded_exit_codes(source=source) == []


def test_only_the_shared_helper_runs_an_entry_point_in_place():
    """In its module, only replay_recording_in_this_process's own body loads and calls one."""
    in_the_helper = 'def replay_recording_in_this_process():\n    return entry_point.load()()\n'
    in_another_function = 'def another():\n    return entry_point.load()()\n'

    assert discarded_exit_codes(source=in_the_helper, in_process_replay_module=True) == []
    assert discarded_exit_codes(source=in_another_function, in_process_replay_module=True) == [2]
    assert discarded_exit_codes(source=in_the_helper) == [2]
