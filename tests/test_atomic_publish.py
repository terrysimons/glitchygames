"""tests/atomic_publish.py: a stand-in child publishes a polled file whole, or the guard fails.

The stand-ins are Python source in a string, written to disk and run as a child. A pid or ready
file one of them writes is polled (or read after a stop) by another process, so it must be
published with ``publish_file`` (a temp name, then ``os.replace``), never written in place:
bugs/2026-12-09-orphan-test-read-an-empty-pid-file.md.
"""

from __future__ import annotations

import ast
import os
import runpy
import textwrap

import pytest

from tests.ast_scanning import PROJECT_ROOT
from tests.atomic_publish import PUBLISH_FILE_SOURCE

# The one function allowed to write a file in place: it writes the temp name
ALLOWED_WRITER = 'publish_file'


def string_sources(*, module_source: str) -> list[str]:
    """Return every string literal in a module that parses as Python and mentions a pid.

    An f-string's replacement fields become the name ``X``, so a source built with them parses.

    Returns:
        The strings, dedented.

    """
    found: list[str] = []
    for node in ast.walk(ast.parse(module_source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        elif isinstance(node, ast.JoinedStr):
            text = ''.join(
                str(part.value) if isinstance(part, ast.Constant) else 'X' for part in node.values
            )
        else:
            continue
        text = textwrap.dedent(text)
        if 'pid' not in text.lower():
            continue
        try:
            ast.parse(text)
        except SyntaxError:
            continue
        found.append(text)
    return found


def truncating_writes(*, source: str) -> list[tuple[str, int]]:
    """Return each call in a source that writes a file whole in place (not an append).

    That is ``write_text`` / ``write_bytes``, or ``open`` with a mode holding ``w`` or ``x``.

    Returns:
        (the top-level function or class it is in, or ``<module>``; its line) for each call.

    """
    found: list[tuple[str, int]] = []
    for node in ast.parse(source).body:
        owner = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else '<module>'
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            name = getattr(call.func, 'attr', getattr(call.func, 'id', ''))
            modes = [
                argument.value
                for argument in [*call.args, *(keyword.value for keyword in call.keywords)]
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
            ]
            opens_whole = name == 'open' and any(
                set(mode) <= set('rwxabt+') and {'w', 'x'} & set(mode) for mode in modes
            )
            if name in {'write_text', 'write_bytes'} or opens_whole:
                found.append((owner, call.lineno))
    return found


def plain_pid_writes(*, module_source: str) -> list[tuple[str, int]]:
    """Return each in-place whole-file write in a stand-in source that mentions a pid.

    The helper's own write of the temp name is the one allowed.

    Returns:
        (the function it is in, its line) for each such write.

    """
    return [
        (function, line)
        for source in string_sources(module_source=module_source)
        for function, line in truncating_writes(source=source)
        if function != ALLOWED_WRITER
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
ATOMIC_STAND_IN = f"""
STAND_IN = '''{PUBLISH_FILE_SOURCE}
import os


def test_waits():
    publish_file('child.pid', str(os.getpid()))
'''
"""


def test_a_stand_in_writing_its_pid_in_place_is_flagged():
    """The planted plain write_text is found."""
    assert plain_pid_writes(module_source=PLAIN_STAND_IN) == [('test_waits', 7)]


def test_a_one_line_child_writing_its_pid_in_place_is_flagged():
    """A python -c one-liner opening its pid file for writing is found."""
    assert [function for function, _line in plain_pid_writes(module_source=ONE_LINER_STAND_IN)] == [
        '<module>'
    ]


def test_a_stand_in_publishing_through_the_helper_is_not_flagged():
    """The helper's own temp-name write is the one allowed in-place write."""
    assert plain_pid_writes(module_source=ATOMIC_STAND_IN) == []


def test_no_stand_in_in_the_tests_writes_a_polled_file_in_place():
    """Every stand-in source in tests/ publishes its pid through the helper."""
    offenders = [
        f'{path.relative_to(PROJECT_ROOT)}: {function} line {line}'
        for path in sorted((PROJECT_ROOT / 'tests').rglob('*.py'))
        if path != PROJECT_ROOT / 'tests' / 'test_atomic_publish.py'
        for function, line in plain_pid_writes(module_source=path.read_text(encoding='utf-8'))
    ]

    assert offenders == [], (
        'a stand-in source writes a file in place; use publish_file from tests/atomic_publish.py'
    )


def test_the_pid_file_appears_only_once_it_holds_the_pid(tmp_path, mocker):
    """A file another process polls is never seen half-written (the pid file's whole life).

    The writer is paused at its last step: whatever it has done by then, the polled name must
    not exist yet, or a poller that stops the run on seeing it reads an empty file.
    """
    publisher_path = tmp_path / 'publisher.py'
    publisher_path.write_text(PUBLISH_FILE_SOURCE, encoding='utf-8')
    publish_file = runpy.run_path(str(publisher_path))['publish_file']
    pid_path = tmp_path / 'child.pid'
    seen_while_paused: list[bool] = []
    real_replace = os.replace

    def pause_before_publishing(source, destination):
        seen_while_paused.append(pid_path.exists())
        real_replace(source, destination)

    mocker.patch.object(os, 'replace', pause_before_publishing)

    publish_file(pid_path, '4242')

    assert seen_while_paused == [False]
    assert pid_path.read_text(encoding='utf-8') == '4242'
    assert not (tmp_path / 'child.pid.partial').exists()


@pytest.mark.parametrize('text', ['', '1'])
def test_a_published_file_holds_exactly_its_text(tmp_path, text):
    """The helper leaves the whole text, empty included, and no temp file."""
    publisher_path = tmp_path / 'publisher.py'
    publisher_path.write_text(PUBLISH_FILE_SOURCE, encoding='utf-8')

    runpy.run_path(str(publisher_path))['publish_file'](tmp_path / 'x', text)

    assert (tmp_path / 'x').read_text(encoding='utf-8') == text
