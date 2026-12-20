"""The one check for the browser (glitchygames/browser_platform.py)."""

from __future__ import annotations

import sys

import pytest

from glitchygames import browser_platform

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


@pytest.mark.parametrize(
    ('platform', 'expected'),
    [
        (browser_platform.BROWSER_PLATFORM, True),
        ('darwin', False),
        ('linux', False),
        ('win32', False),
    ],
)
def test_only_pyodides_platform_is_the_browser(
    monkeypatch: pytest.MonkeyPatch, *, platform: str, expected: bool
):
    """The platform is read at each call, so a test (or a page) sets it before asking."""
    monkeypatch.setattr(sys, 'platform', platform)

    assert browser_platform.in_browser() is expected


def test_the_browsers_platform_is_pyodides():
    """Pyodide names its platform emscripten (sys.platform in a page)."""
    assert browser_platform.BROWSER_PLATFORM == 'emscripten'
