"""The page's element lookups (browser/browser_page.py), on the desktop.

The module runs only in Pyodide; these load it on a stand-in page (tests/browser_page_stand_ins.py)
whose ``getElementById`` answers JavaScript's null, as Pyodide's ``jsnull``, for a missing element.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.browser_page_stand_ins import StandInPage, load_browser_module

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def test_an_element_the_page_has_is_returned(mocker: MockerFixture) -> None:
    """The page's own element comes back (a fresh proxy each lookup, equal to the element)."""
    page = StandInPage(element_ids=('status',))
    browser_page = load_browser_module(mocker=mocker, page=page, module_name='browser_page')

    element = browser_page.element_by_id(element_id='status')

    assert element == page.document.body.children[0]


def test_each_lookup_is_a_fresh_proxy_of_the_same_element(mocker: MockerFixture) -> None:
    """Pyodide makes a new JsProxy per lookup: ``is`` fails, ``==`` (JavaScript's ===) holds."""
    page = StandInPage(element_ids=('status', 'canvas'))
    browser_page = load_browser_module(mocker=mocker, page=page, module_name='browser_page')

    first = browser_page.element_by_id(element_id='status')
    second = browser_page.element_by_id(element_id='status')
    other = browser_page.element_by_id(element_id='canvas')

    assert first is not second
    assert first == second
    assert first != other


def test_a_missing_element_is_none_not_js_null(mocker: MockerFixture) -> None:
    """JavaScript's null (Pyodide's jsnull, which is not None) comes back as None."""
    page = StandInPage()
    browser_page = load_browser_module(mocker=mocker, page=page, module_name='browser_page')

    assert page.document.getElementById('status') is page.jsnull  # the page's own answer
    assert browser_page.element_by_id(element_id='status') is None


def test_a_none_answer_is_none(mocker: MockerFixture) -> None:
    """An answer of None (an older Pyodide's conversion of null) is None as well."""
    page = StandInPage()
    page.document.getElementById = lambda _element_id: None
    browser_page = load_browser_module(mocker=mocker, page=page, module_name='browser_page')

    assert browser_page.element_by_id(element_id='status') is None
