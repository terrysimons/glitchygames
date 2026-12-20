"""The browser is named in one place: no source or test but browser_platform.py spells its platform.

glitchygames/browser_platform.py is the one check (``in_browser()``, read at each call), and its
``BROWSER_PLATFORM`` the one copy of Pyodide's ``sys.platform``. A copy elsewhere drifts from it
and is easily read at import: ``replay/controls.py`` held ``sys.platform != 'emscripten'`` in a
constant, and ``feature_flags.lucid_circuit_availability`` its own comparison, until
plans/2026-12-19-feature-flags.md (section 1, guard 6) replaced both. The scan reads the engine's
and every workspace member's source (tests/workspace_sources.py), so it is a test of this
repository.

The tests are scanned too (the owner, 2026-12-19, review finding I1): a test that fakes a page sets
``sys.platform`` to ``BROWSER_PLATFORM``, so a renamed platform moves every test with it. One test
spells it, the one that pins the constant to Pyodide's name (``PINNING_TEST``). This file's own
planted offenders are whole modules held in longer strings, never the bare name, so the scan of
this file finds none of them.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest
from scripts.workspace_packages import workspace_members

from glitchygames.browser_platform import BROWSER_PLATFORM
from tests.ast_scanning import PROJECT_ROOT
from tests.workspace_sources import scanned_source_files, write_project_with_member_module

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# The one module that may spell the platform (keyed as scanned_source_files keys the engine)
PLATFORM_MODULE = 'browser_platform.py'
# The one test that may: it checks the constant is Pyodide's name, which only the name can say
PINNING_TEST = 'tests/test_browser_platform.py'
ENGINE_TESTS_DIRECTORY = 'tests'


def browser_literals(source_path: Path) -> list[int]:
    """Return the line of each string literal that is exactly the browser's platform.

    Prose that mentions the platform (a docstring, a comment, a longer message) is not a copy.
    Not detected: the name built at run time (``'emscr' + 'ipten'``, an f-string's parts), or a
    test of a prefix (``sys.platform.startswith('emscr')``).

    Returns:
        The lines, in source order.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and node.value == BROWSER_PLATFORM
    )


def browser_literal_offenders(*, sources: list[tuple[str, Path]]) -> list[str]:
    """Return each copy of the browser's platform outside its own module.

    Returns:
        ``<key>:<line>`` for each.

    """
    return [
        f'{key}:{line}'
        for key, source_path in sources
        if key != PLATFORM_MODULE
        for line in browser_literals(source_path)
    ]


def scanned_test_files(*, project_root: Path) -> list[tuple[str, Path]]:
    """Return every Python file of the engine's tests and of each workspace member's tests.

    Args:
        project_root: The repository.

    Returns:
        ``(path relative to the repository, path)`` for each, in scan order.

    """
    directories = [
        project_root / ENGINE_TESTS_DIRECTORY,
        *(member.tests_directory for member in workspace_members(project_root=project_root)),
    ]
    resolved_root = project_root.resolve()
    return [
        (test_path.resolve().relative_to(resolved_root).as_posix(), test_path)
        for directory in directories
        if directory.is_dir()
        for test_path in sorted(directory.rglob('*.py'))
    ]


def offenders_in_tests(*, tests: list[tuple[str, Path]]) -> list[str]:
    """Return each copy of the browser's platform in the tests, but for the pinning test's.

    Returns:
        ``<key>:<line>`` for each.

    """
    return [
        f'{key}:{line}'
        for key, test_path in tests
        if key != PINNING_TEST
        for line in browser_literals(test_path)
    ]


def test_no_test_spells_the_browsers_platform_but_the_one_pinning_it():
    """A test faking a page sets ``sys.platform`` to ``BROWSER_PLATFORM``, never the name."""
    tests = scanned_test_files(project_root=PROJECT_ROOT)

    assert offenders_in_tests(tests=tests) == []
    # The pinning test spells it exactly once, and the members' tests were read too
    keys = dict(tests)
    assert len(browser_literals(keys[PINNING_TEST])) == 1
    assert any(key.startswith('src/') for key in keys)
    assert 'tests/test_browser_literal_guard.py' in keys


def test_a_planted_copy_in_a_test_is_found_and_the_pinning_test_spells_one(tmp_path):
    """An engine test's copy and a member test's are found; the pinning test's is not."""
    write_project_with_member_module(project_root=tmp_path, source='')
    member_tests = tmp_path / 'src' / 'games' / 'space-game' / 'tests'
    member_tests.mkdir()
    (member_tests / 'test_space_game.py').write_text(
        "import sys\n\ndef test_page(monkeypatch):\n    monkeypatch.setattr(sys, 'platform', "
        "'emscripten')\n",
        encoding='utf-8',
    )
    engine_tests = tmp_path / ENGINE_TESTS_DIRECTORY
    engine_tests.mkdir()
    (engine_tests / 'test_page.py').write_text(
        "PLATFORMS = ['win32', 'emscripten']\n", encoding='utf-8'
    )
    (engine_tests / 'test_browser_platform.py').write_text(
        "assert BROWSER_PLATFORM == 'emscripten'\n", encoding='utf-8'
    )

    offenders = offenders_in_tests(tests=scanned_test_files(project_root=tmp_path))

    assert offenders == ['tests/test_page.py:1', 'src/games/space-game/tests/test_space_game.py:4']


def test_no_source_but_the_platform_module_spells_the_browsers_platform():
    """Ask ``browser_platform.in_browser()``, at the call, never ``sys.platform`` directly."""
    sources = scanned_source_files(project_root=PROJECT_ROOT)

    assert browser_literal_offenders(sources=sources) == []
    # The platform module was scanned and holds the one copy, so a pass is not an empty scan
    (platform_module,) = [path for key, path in sources if key == PLATFORM_MODULE]
    assert len(browser_literals(platform_module)) == 1


@pytest.mark.parametrize(
    ('source', 'lines'),
    [
        ("import sys\nRESTARTS = sys.platform != 'emscripten'", [2]),
        ("import sys\n\ndef f():\n    return sys.platform == 'emscripten'", [4]),
        ("PLATFORMS = ('win32', 'emscripten')", [1]),
        ("match sys.platform:\n    case 'emscripten':\n        pass", [2]),
        ("A = 'emscripten'\nB = {'emscripten': 1}", [1, 2]),
    ],
)
def test_a_planted_copy_is_found(tmp_path, source, lines):
    """At import or in a function, compared, listed or matched."""
    source_path = tmp_path / 'planted.py'
    source_path.write_text(f'{source}\n', encoding='utf-8')

    assert browser_literal_offenders(sources=[('planted.py', source_path)]) == [
        f'planted.py:{line}' for line in lines
    ]


@pytest.mark.parametrize(
    'source',
    [
        '"""Under Pyodide (``sys.platform`` is ``emscripten``) a page runs one process."""',
        '# emscripten: the browser',
        "MESSAGE = 'not on emscripten'",
        'from glitchygames import browser_platform\nIN_PAGE = browser_platform.in_browser',
    ],
)
def test_prose_and_the_one_check_pass(tmp_path, source):
    """A docstring, a comment or a message that mentions it is no copy of the platform."""
    source_path = tmp_path / 'planted.py'
    source_path.write_text(f'{source}\n', encoding='utf-8')

    assert browser_literal_offenders(sources=[('planted.py', source_path)]) == []


def test_the_platform_module_may_spell_it_and_no_other_file_of_its_name(tmp_path):
    """A member's module named browser_platform.py is no exemption."""
    source_path = tmp_path / PLATFORM_MODULE
    source_path.write_text("BROWSER_PLATFORM = 'emscripten'\n", encoding='utf-8')

    assert browser_literal_offenders(sources=[(PLATFORM_MODULE, source_path)]) == []
    assert browser_literal_offenders(
        sources=[('src/games/space-game/space_game/browser_platform.py', source_path)]
    ) == ['src/games/space-game/space_game/browser_platform.py:1']


def test_a_copy_in_a_member_is_reported_under_its_repository_path(tmp_path):
    """The walk reads a member's file."""
    member_key = write_project_with_member_module(
        project_root=tmp_path, source="import sys\n\nIN_PAGE = sys.platform == 'emscripten'\n"
    )

    offenders = browser_literal_offenders(sources=scanned_source_files(project_root=tmp_path))

    assert offenders == [f'{member_key}:3']
