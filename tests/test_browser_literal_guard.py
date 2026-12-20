"""The browser is asked about in one place: no source but browser_platform.py names its platform.

glitchygames/browser_platform.py is the one check (``in_browser()``, read at each call), and its
``BROWSER_PLATFORM`` the one copy of Pyodide's ``sys.platform``. A copy elsewhere drifts from it
and is easily read at import: ``replay/controls.py`` held ``sys.platform != 'emscripten'`` in a
constant, and ``feature_flags.lucid_circuit_availability`` its own comparison, until
plans/2026-12-19-feature-flags.md (section 1, guard 6) replaced both. The scan reads the engine's
and every workspace member's source (tests/workspace_sources.py), so it is a test of this
repository.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from glitchygames.browser_platform import BROWSER_PLATFORM
from tests.ast_scanning import PROJECT_ROOT
from tests.workspace_sources import scanned_source_files, write_project_with_member_module

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# The one module that may spell the platform (keyed as scanned_source_files keys the engine)
PLATFORM_MODULE = 'browser_platform.py'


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
