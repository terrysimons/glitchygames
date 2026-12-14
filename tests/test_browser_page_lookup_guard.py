"""Guard: the page's Python asks the page for an element only through browser_page.element_by_id.

A missing element is JavaScript's null, which Pyodide hands to Python as ``jsnull``, not None, so
``element = js.document.getElementById(...)`` followed by ``if element is None`` never sees it
(bugs/2026-12-13-browser-page-lookup-misses-js-null.md). The property: every page lookup that can
answer null goes through ``element_by_id``, which answers None for both. This scans every module the
page runs (browser/*.py, and the frame-phase probe a measurement build copies beside them) for a
direct ``getElementById`` or ``querySelector`` call outside browser/browser_page.py, and checks that
the helper itself tests for ``jsnull``.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

BROWSER_DIRECTORY = PROJECT_ROOT / 'browser'
# The one module allowed to ask the page directly
LOOKUP_HELPER_PATH = BROWSER_DIRECTORY / 'browser_page.py'
# Page modules outside browser/: the frame-phase probe (scripts/measure_browser_frames.py copies it)
OTHER_PAGE_MODULE_PATHS = (PROJECT_ROOT / 'scripts' / 'frame_phase_probe.py',)
# DOM lookups that answer null when nothing matches (querySelectorAll answers an empty list)
NULLABLE_LOOKUP_METHODS = frozenset({'getElementById', 'querySelector'})


def page_module_paths() -> list[Path]:
    """Return every Python module the page runs.

    Returns:
        browser/*.py and the other page modules, sorted.
    """
    return sorted([*BROWSER_DIRECTORY.glob('*.py'), *OTHER_PAGE_MODULE_PATHS])


def direct_lookup_findings(*, paths: Iterable[Path], helper_path: Path) -> list[str]:
    """Find each direct nullable page lookup outside the helper.

    Returns:
        One ``path:line: method`` line per call, sorted.
    """
    findings: list[str] = []
    for path in paths:
        if path == helper_path:
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute | ast.Call):
                continue
            name = lookup_name(node=node)
            if name is not None:
                findings.append(
                    f'{path.name}:{node.lineno}: {name} (use browser_page.element_by_id)'
                )
    return sorted(findings)


def lookup_name(*, node: ast.AST) -> str | None:
    """Name the nullable lookup a node reaches for, however it is spelled.

    An attribute named like a lookup counts called or not (``lookup = document.getElementById``
    is an alias), and so does ``getattr(document, 'getElementById')``.

    Returns:
        The method's name, or None when the node is not one.
    """
    if isinstance(node, ast.Attribute) and node.attr in NULLABLE_LOOKUP_METHODS:
        return node.attr
    if isinstance(node, ast.Call):
        return getattr_lookup_name(call=node)
    return None


def getattr_lookup_name(*, call: ast.Call) -> str | None:
    """Name the lookup in ``getattr(x, 'getElementById')``.

    Returns:
        The method's name, or None when the call is something else.
    """
    is_getattr = isinstance(call.func, ast.Name) and call.func.id == 'getattr'
    if is_getattr and len(call.args) > 1:
        name = call.args[1]
        if isinstance(name, ast.Constant) and name.value in NULLABLE_LOOKUP_METHODS:
            return str(name.value)
    return None


def test_no_page_module_looks_an_element_up_directly() -> None:
    """Every page lookup goes through element_by_id, which turns JS null into None."""
    paths = page_module_paths()

    assert LOOKUP_HELPER_PATH in paths
    assert direct_lookup_findings(paths=paths, helper_path=LOOKUP_HELPER_PATH) == []


def test_the_scan_finds_the_lookup_that_crashed_the_bridge(tmp_path: Path) -> None:
    """The bridge's old lines (the crash) are found: the guard fails on the defect it is for."""
    planted = tmp_path / 'masterhub_bridge.py'
    planted.write_text(
        'import js\n'
        '\n'
        'def show_disconnected(*, disconnected):\n'
        "    banner = js.document.getElementById('masterhub-disconnected')\n"
        '    if banner is None:\n'
        "        banner = js.document.createElement('div')\n"
        "    overlay = js.document.querySelector('#start-overlay')\n",
        encoding='utf-8',
    )

    findings = direct_lookup_findings(paths=[planted], helper_path=LOOKUP_HELPER_PATH)

    assert findings == [
        'masterhub_bridge.py:4: getElementById (use browser_page.element_by_id)',
        'masterhub_bridge.py:7: querySelector (use browser_page.element_by_id)',
    ]


def test_the_helper_tests_for_js_null() -> None:
    """element_by_id compares the page's answer with jsnull, not only with None."""
    tree = ast.parse(LOOKUP_HELPER_PATH.read_text(encoding='utf-8'))
    helper = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == 'element_by_id'
    )
    compared = {
        comparator.id
        for node in ast.walk(helper)
        if isinstance(node, ast.Compare)
        for comparator in node.comparators
        if isinstance(comparator, ast.Name)
    }

    assert 'jsnull' in compared


def test_the_scan_finds_an_alias_of_a_lookup(tmp_path: Path) -> None:
    """Binding the method to a name, or reading it with getattr, is a lookup too."""
    planted = tmp_path / 'aliased.py'
    planted.write_text(
        'import js\n'
        '\n'
        'lookup = js.document.getElementById\n'
        "finder = getattr(js.document, 'querySelector')\n"
        "other = getattr(js.document, 'createElement')\n",
        encoding='utf-8',
    )

    findings = direct_lookup_findings(paths=[planted], helper_path=LOOKUP_HELPER_PATH)

    assert findings == [
        'aliased.py:3: getElementById (use browser_page.element_by_id)',
        'aliased.py:4: querySelector (use browser_page.element_by_id)',
    ]
