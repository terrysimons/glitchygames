"""The page's elements, looked up from Python: the one place browser/ asks the page for one.

A missing element is JavaScript's ``null``, and Pyodide (314) hands that to Python as
``pyodide.ffi.jsnull``: a distinct object, not None, so ``if element is None`` never sees a missing
element, and the next attribute read raises ``AttributeError: 'JsNull' object has no attribute``
(bugs/2026-12-13-browser-page-lookup-misses-js-null.md). ``element_by_id`` answers None for both,
so callers test for None as Python code does. Every page lookup in browser/ goes through it
(guarded by tests/test_browser_page_lookup_guard.py).

It runs only in the browser (it imports Pyodide's ``js`` and ``pyodide.ffi``); every bundle ships it
(scripts/build_browser_bundle.py's ``BROWSER_MODULES``).
"""

from typing import TYPE_CHECKING

import js
from pyodide.ffi import jsnull

if TYPE_CHECKING:
    from pyodide.ffi import JsProxy


def element_by_id(*, element_id: str) -> JsProxy | None:
    """Return the page's element with this id, or None when the page has none.

    Returns:
        The element, or None for JavaScript's null (``jsnull``) as well as for None.
    """
    element = js.document.getElementById(element_id)
    if element is None or element is jsnull:
        return None
    return element
