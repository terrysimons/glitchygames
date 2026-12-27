"""tests/atomic_publish.py: a stand-in child publishes a polled file whole, or the guard fails.

The stand-ins are Python source in a string, written to disk and run as a child. A pid or ready
file one of them writes is polled (or read after a stop) by another process, so it must be
published with ``publish_file`` (a temp name, then ``os.replace``), never written in place:
bugs/2026-12-09-orphan-test-read-an-empty-pid-file.md.
"""

from __future__ import annotations

import ast
import os
import re
import runpy
import textwrap
from pathlib import Path

import pytest

from tests.ast_scanning import PROJECT_ROOT
from tests.atomic_publish import PUBLISH_FILE_SOURCE

# The helper's one function, by identity: a source's top-level function is exempt only when it
# is this exact function (a stand-in defining its own ``publish_file`` is not)
HELPER_FUNCTION_DUMP = ast.dump(
    next(node for node in ast.parse(PUBLISH_FILE_SOURCE).body if isinstance(node, ast.FunctionDef))
)
# A string that is meant as Python: a statement keyword at a line start or after a semicolon
LOOKS_LIKE_PYTHON = re.compile(r'(^|;)[ \t]*(import |from \S+ import |def |class )', re.MULTILINE)
# A ``str.format`` field in a source text (``{path!r}``): a name, as an f-string's field is
FORMAT_FIELD = re.compile(r'\{[A-Za-z_][A-Za-z_0-9]*(![rs])?\}')
# What in a string's text could write a file: an unparseable string holding one hides a write the
# scan cannot see, so it is reported (prose and code fragments without one are not)
MENTIONS_A_WRITE = re.compile(r'write_text|write_bytes|\bopen\(|os\.write|os\.open')
# What opens a file for writing at the descriptor level
DESCRIPTOR_WRITE_FLAGS = ('O_WRONLY', 'O_RDWR', 'O_CREAT', 'O_TRUNC')


def folded_text(*, node: ast.AST) -> str | None:
    """Return a string expression's text: constants, f-strings and ``+`` of them, else None.

    An f-string's replacement field becomes the name ``X``, or nothing when it starts a line.

    Returns:
        The text, or None when the expression is not a string made so.

    """
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        text = ''
        for part in node.values:
            if isinstance(part, ast.Constant):
                text += str(part.value)
            elif not text or text.endswith('\n'):
                # A field filling lines of its own is a piece of source standing in for itself
                continue
            else:
                text += 'X'
        return text
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = folded_text(node=node.left)
        right = folded_text(node=node.right)
        return left + right if left is not None and right is not None else None
    return None


def string_texts(*, tree: ast.AST) -> list[str]:
    """Return every string in a tree: each docstring-free, ``+``-joined run counted once.

    Returns:
        The strings.

    """
    inside_a_larger_string: set[int] = set()
    docstrings: set[int] = set()
    texts: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef))
            and ast.get_docstring(node, clean=False)
            and isinstance(first_statement := node.body[0], ast.Expr)
        ):
            # A docstring is always the body's first statement, an expression
            docstrings.add(id(first_statement.value))
        if isinstance(node, ast.JoinedStr) or (
            isinstance(node, ast.BinOp) and folded_text(node=node) is not None
        ):
            inside_a_larger_string.update(
                id(child) for child in ast.walk(node) if child is not node
            )
    for node in ast.walk(tree):
        if id(node) in inside_a_larger_string or id(node) in docstrings:
            continue
        text = folded_text(node=node)
        if text is not None:
            texts.append(text)
    return texts


def child_sources(*, module_source: str) -> tuple[list[str], list[str]]:
    """Return the Python source strings in a module, at any depth, and those that do not parse.

    A stand-in's source may hold the source of a ``python -c`` child, so each parsed source is
    searched in turn.

    Returns:
        (the sources that parse, dedented; the strings that look like Python but do not parse).

    """
    parsed: list[str] = []
    unparseable: list[str] = []
    pending = string_texts(tree=ast.parse(module_source))
    while pending:
        text = FORMAT_FIELD.sub('X', textwrap.dedent(pending.pop()))
        if not LOOKS_LIKE_PYTHON.search(text):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            if MENTIONS_A_WRITE.search(text):
                unparseable.append(text)
            continue
        parsed.append(text)
        pending.extend(string_texts(tree=tree))
    return parsed, unparseable


def is_the_null_device(*, expression: ast.expr | None) -> bool:
    """Tell whether an expression is ``os.devnull``, alone or wrapped in ``Path(...)``.

    Returns:
        True for the null device itself, not for a path built from it.

    """
    if isinstance(expression, ast.Call) and ast.unparse(expression.func) in {
        'Path',
        'pathlib.Path',
    }:
        expression = expression.args[0] if len(expression.args) == 1 else None
    return expression is not None and ast.unparse(expression) == 'os.devnull'


def opens_the_null_device(*, call: ast.Call) -> bool:
    """Tell whether a call opens or writes ``os.devnull``: its output is thrown away, no file.

    The target is the first argument (or ``file`` / ``path``) of ``open`` and ``os.open``, and
    the object of a method call such as ``Path(os.devnull).open(...)``.

    Returns:
        True when the call's target is the null device.

    """
    if isinstance(call.func, ast.Attribute) and ast.unparse(call.func) != 'os.open':
        return is_the_null_device(expression=call.func.value)
    targets = [
        *call.args[:1],
        *(keyword.value for keyword in call.keywords if keyword.arg in {'file', 'path'}),
    ]
    return any(is_the_null_device(expression=target) for target in targets)


def writes_a_file_whole(*, call: ast.Call) -> bool:
    """Tell whether a call writes a file whole in place (not an append).

    That is ``write_text`` / ``write_bytes``, ``open`` with a mode holding ``w`` or ``x``,
    ``os.write``, or ``os.open`` with write flags. Opening ``os.devnull`` writes no file (owner,
    2026-12-17).

    Returns:
        True for such a call.

    """
    name = getattr(call.func, 'attr', getattr(call.func, 'id', ''))
    owner = getattr(getattr(call.func, 'value', None), 'id', '')
    if opens_the_null_device(call=call):
        return False
    if name in {'write_text', 'write_bytes'} or (owner, name) == ('os', 'write'):
        return True
    if (owner, name) == ('os', 'open'):
        return any(flag in ast.unparse(call) for flag in DESCRIPTOR_WRITE_FLAGS)
    modes = [
        argument.value
        for argument in [*call.args, *(keyword.value for keyword in call.keywords)]
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
    ]
    return name == 'open' and any(
        set(mode) <= set('rwxabt+') and {'w', 'x'} & set(mode) for mode in modes
    )


def truncating_writes(*, source: str) -> list[tuple[str, int]]:
    """Return each whole-file in-place write in a source, outside the helper's own function.

    Returns:
        (the top-level function or class it is in, or ``<module>``; its line) for each call.

    """
    found: list[tuple[str, int]] = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and ast.dump(node) == HELPER_FUNCTION_DUMP:
            continue
        owner = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else '<module>'
        found.extend(
            (owner, call.lineno)
            for call in ast.walk(node)
            if isinstance(call, ast.Call) and writes_a_file_whole(call=call)
        )
    return found


def plain_writes(*, module_source: str) -> list[tuple[str, int]]:
    """Return each in-place whole-file write in a child source of a module.

    Returns:
        (the function it is in, its line) for each such write.

    """
    parsed, _unparseable = child_sources(module_source=module_source)
    return [
        (function, line) for source in parsed for function, line in truncating_writes(source=source)
    ]


PLAIN_STAND_IN = """
STAND_IN = '''
import os
from pathlib import Path


def test_waits():
    Path('child.pid').write_text(str(os.getpid()), encoding='utf-8')
'''
"""
ONE_LINER_STAND_IN = """
ARGUMENTS = ['-c', 'import os, sys; open(sys.argv[1], "w").write(str(os.getpid()))']
"""
READY_MARKER_STAND_IN = """
STAND_IN = 'from pathlib import Path\\nPath("ready").write_text("1")\\n'
"""
DESCRIPTOR_STAND_IN = """
STAND_IN = '''
import os
descriptor = os.open('ready', os.O_WRONLY | os.O_CREAT)
os.write(descriptor, b'1')
'''
"""
OWN_HELPER_STAND_IN = """
STAND_IN = '''
from pathlib import Path


def publish_file(path, text):
    Path(path).write_text(text, encoding='utf-8')
'''
"""
UNPARSEABLE_STAND_IN = """
STAND_IN = '''
import os
Path('ready').write_text( {placeholder}
'''
"""
ATOMIC_STAND_IN = f"""
STAND_IN = '''{PUBLISH_FILE_SOURCE}
import os


def test_waits():
    publish_file('child.pid', str(os.getpid()))
'''
"""
# Sources that write a file in place and were reviewed (2026-12-09): data or in-process test code,
# not a child another process reads. Keyed by file; each names why. A file listed here
# must still hold such a write (a stale entry fails), and a new file never joins by default.
REVIEWED_IN_PLACE_WRITES = {
    'tests/sprites/test_sprite_save_source_guard.py': "a guard test's sample source",
    'tests/test_disk_sound_cache_fixture.py': "a pytester test's own in-process test source",
    'tests/test_import_failure_threads.py': 'pytester test sources, run in-process',
    'tests/test_interrupted_writes.py': 'pytester test sources, run in-process',
    'tests/test_ledger_write_source_guard.py': 'sample sources the write guard scans',
    'tests/test_original_standard_error.py': 'writes to a descriptor of the standard error',
    'tests/test_text_mode_source_guard.py': 'sample sources the text-mode guard scans',
}
# The files whose child sources publish through the helper: the guard must have seen each, or it
# has gone vacuous
KNOWN_PUBLISHING_FILES = frozenset({
    'tests/replay/tools/test_command_crash_boundary.py',
    'tests/stand_in_games.py',
    'tests/test_driver_comparison.py',
    'tests/test_per_test_limit.py',
    'tests/test_process.py',
    'tests/test_reproduce_orphaned_test_processes.py',
})


def test_a_stand_in_writing_its_pid_in_place_is_flagged():
    """The planted plain write_text is found."""
    assert plain_writes(module_source=PLAIN_STAND_IN) == [('test_waits', 7)]


def test_a_one_line_child_writing_its_pid_in_place_is_flagged():
    """A python -c one-liner opening its pid file for writing is found."""
    assert [function for function, _line in plain_writes(module_source=ONE_LINER_STAND_IN)] == [
        '<module>'
    ]


def test_a_stand_in_writing_a_file_not_named_pid_in_place_is_flagged():
    """A ready marker is as polled as a pid file."""
    assert len(plain_writes(module_source=READY_MARKER_STAND_IN)) == 1


def test_a_stand_in_writing_through_a_descriptor_is_flagged():
    """os.open with write flags and os.write are in-place writes too."""
    assert len(plain_writes(module_source=DESCRIPTOR_STAND_IN)) == 2


def test_a_stand_in_defining_its_own_publisher_is_flagged():
    """The exemption is the helper's exact function, not any function named publish_file."""
    assert len(plain_writes(module_source=OWN_HELPER_STAND_IN)) == 1


def test_a_stand_in_publishing_through_the_helper_is_not_flagged():
    """The helper's own temp-name write is the one allowed in-place write."""
    assert plain_writes(module_source=ATOMIC_STAND_IN) == []


@pytest.mark.parametrize(
    'opening',
    [
        "open(os.devnull, 'w', encoding='utf-8')",
        "open(file=os.devnull, mode='w', encoding='utf-8')",
        "Path(os.devnull).open('w', encoding='utf-8')",
        "pathlib.Path(os.devnull).open(mode='w', encoding='utf-8')",
        "Path(os.devnull).write_text('1', encoding='utf-8')",
        'os.open(os.devnull, os.O_WRONLY)',
    ],
)
def test_opening_the_null_device_is_no_file_write(opening):
    """Output thrown away into os.devnull leaves no file another process could poll."""
    assert truncating_writes(source=f'import os\n{opening}\n') == []


@pytest.mark.parametrize(
    'opening',
    [
        "open('ready', 'w', encoding='utf-8')",
        "open(file='ready', mode='w', encoding='utf-8')",
        "Path('ready').open('w', encoding='utf-8')",
        "Path(devnull_path).open(mode='w', encoding='utf-8')",
        "Path('ready').write_text('1', encoding='utf-8')",
        "os.open('ready', os.O_WRONLY)",
        "open(os.path.join(os.devnull, 'ready'), 'w', encoding='utf-8')",
    ],
)
def test_opening_a_real_path_beside_the_null_device_is_still_a_file_write(opening):
    """Only the null device itself is exempt, not a path that merely mentions it."""
    assert truncating_writes(source=f'import os\n{opening}\n') == [('<module>', 2)]


def test_a_source_that_should_be_python_but_does_not_parse_is_reported():
    """An unparseable source cannot be waved through as 'not a stand-in'."""
    parsed, unparseable = child_sources(module_source=UNPARSEABLE_STAND_IN)

    assert parsed == []
    assert len(unparseable) == 1


def test_no_stand_in_in_the_tests_writes_a_polled_file_in_place():
    """Every child source in tests/ publishes what another process reads through the helper."""
    offenders: list[str] = []
    exempted: set[str] = set()
    unparseable: list[str] = []
    publishing_files: set[str] = set()
    for path in sorted((PROJECT_ROOT / 'tests').rglob('*.py')):
        if path == Path(__file__).resolve():
            continue
        relative = path.relative_to(PROJECT_ROOT).as_posix()
        module_source = path.read_text(encoding='utf-8')
        parsed, broken = child_sources(module_source=module_source)
        unparseable.extend(f'{relative}: {text[:60]!r}' for text in broken)
        if any('publish_file(' in source for source in parsed):
            publishing_files.add(relative)
        writes = plain_writes(module_source=module_source)
        if relative in REVIEWED_IN_PLACE_WRITES:
            if writes:
                exempted.add(relative)
            continue
        offenders.extend(f'{relative}: {function} line {line}' for function, line in writes)

    assert unparseable == [], 'a string that looks like a child source does not parse'
    assert offenders == [], (
        'a child source writes a file in place; use publish_file from tests/atomic_publish.py'
    )
    assert exempted == set(REVIEWED_IN_PLACE_WRITES), 'a reviewed entry no longer writes in place'
    assert publishing_files >= KNOWN_PUBLISHING_FILES, 'the scan no longer finds the stand-ins'


def test_the_pid_file_appears_only_once_it_holds_the_pid(tmp_path, mocker):
    """A file another process polls is never seen half-written (the pid file's whole life).

    The writer is held at its last step, the ``os.replace``: whatever it has done by then, the
    polled name must not exist yet, or a poller that stops the run on seeing it reads an empty
    file. Only the helper's own view of ``os`` is replaced (its globals), not the process's.
    """
    publisher_path = tmp_path / 'publisher.py'
    publisher_path.write_text(PUBLISH_FILE_SOURCE, encoding='utf-8')
    publish_file = runpy.run_path(str(publisher_path))['publish_file']
    pid_path = tmp_path / 'child.pid'
    seen_while_held: list[bool] = []

    def look_at_the_polled_name_then_replace(source, destination):
        seen_while_held.append(pid_path.exists())
        Path(source).replace(destination)

    held_os = mocker.Mock(wraps=os)
    held_os.replace = look_at_the_polled_name_then_replace
    mocker.patch.dict(publish_file.__globals__, {'os': held_os})

    publish_file(pid_path, '4242')

    assert seen_while_held == [False]
    assert pid_path.read_text(encoding='utf-8') == '4242'
    assert not (tmp_path / 'child.pid.partial').exists()


@pytest.mark.parametrize('text', ['', '1'])
def test_a_published_file_holds_exactly_its_text(tmp_path, text):
    """The helper leaves the whole text, empty included, and no temp file."""
    publisher_path = tmp_path / 'publisher.py'
    publisher_path.write_text(PUBLISH_FILE_SOURCE, encoding='utf-8')

    runpy.run_path(str(publisher_path))['publish_file'](tmp_path / 'x', text)

    assert (tmp_path / 'x').read_text(encoding='utf-8') == text
