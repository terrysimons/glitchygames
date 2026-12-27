"""The page's clipboard (browser/browser_clipboard.py), on the desktop.

The module runs only in Pyodide; these load it on a stand-in page (tests/browser_page_stand_ins.py)
built from the browser's contract (its docstring): a paste event carries the pasted text, a page
served over plain HTTP has no ``navigator.clipboard``, and ``writeText`` returns a Promise that
Safari rejects outside the key's own handler.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest

from tests.browser_page_stand_ins import StandInPage, StandInPasteEvent, load_browser_module

if TYPE_CHECKING:
    import types

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def load_browser_clipboard(*, mocker: MockerFixture, page: StandInPage) -> types.ModuleType:
    """Load browser/browser_clipboard.py on ``page``.

    Returns:
        The module.
    """
    return load_browser_module(mocker=mocker, page=page, module_name='browser_clipboard')


def test_a_paste_event_makes_its_text_what_the_game_pastes(mocker: MockerFixture) -> None:
    """Ctrl/Cmd+V fires the page's paste event with its text; ``paste()`` then returns it."""
    page = StandInPage()
    clipboard = load_browser_clipboard(mocker=mocker, page=page).BrowserClipboard()

    page.document.dispatch(event_type='paste', event=StandInPasteEvent(text='from the page'))

    assert clipboard.paste() == 'from the page'


def test_a_paste_with_no_text_keeps_what_was_there(mocker: MockerFixture) -> None:
    """A paste event with no text (an image, say) does not blank the text the game holds."""
    page = StandInPage()
    clipboard = load_browser_clipboard(mocker=mocker, page=page).BrowserClipboard()
    clipboard.copy('kept')

    page.document.dispatch(event_type='paste', event=StandInPasteEvent(text=''))

    assert clipboard.paste() == 'kept'


def test_the_clipboard_listens_for_paste_events_only(mocker: MockerFixture) -> None:
    """One listener, on ``paste``: other page events never reach the clipboard."""
    page = StandInPage()
    load_browser_clipboard(mocker=mocker, page=page).BrowserClipboard()

    assert [event_type for event_type, _listener in page.document.listeners] == ['paste']


def test_copied_text_pastes_in_the_game_and_goes_to_the_system_clipboard(
    mocker: MockerFixture,
) -> None:
    """Copy keeps the text (it pastes inside the game) and writes it to the system clipboard."""
    page = StandInPage()
    clipboard = load_browser_clipboard(mocker=mocker, page=page).BrowserClipboard()

    clipboard.copy('copied')

    assert clipboard.paste() == 'copied'
    assert page.system_clipboard.written == ['copied']


def test_a_page_without_a_system_clipboard_still_pastes_what_was_copied(
    mocker: MockerFixture,
) -> None:
    """Plain HTTP has no navigator.clipboard: copying raises nothing, and the text stays in-game."""
    page = StandInPage(secure_context=False)
    clipboard = load_browser_clipboard(mocker=mocker, page=page).BrowserClipboard()

    clipboard.copy('stays in the game')

    assert clipboard.paste() == 'stays in the game'
    assert page.system_clipboard.written == []


def test_a_refused_system_write_is_logged_and_the_text_still_pastes_in_the_game(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """Safari refuses the write outside the key's handler: logged, the game keeps the text."""
    page = StandInPage()
    clipboard = load_browser_clipboard(mocker=mocker, page=page).BrowserClipboard()
    clipboard.copy('refused text')

    with caplog.at_level(logging.INFO, logger='game.browser'):
        page.system_clipboard.promises[0].reject(error='NotAllowedError')

    assert clipboard.paste() == 'refused text'
    assert any('NotAllowedError' in message for message in caplog.messages)
    assert caplog.records[-1].levelno == logging.INFO
