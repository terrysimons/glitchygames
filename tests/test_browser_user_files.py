"""The player's own files in the browser (browser/browser_user_files.py), on the desktop.

The module runs only in Pyodide; these load it on a stand-in page (tests/browser_page_stand_ins.py)
built from the browser's contract (its docstring): the file picker is an ``<input type=file>``
whose ``change`` event fires with the chosen files (``cancel`` when the player dismisses it), a
chosen file has a bare name, and a download is an anchor with ``download`` clicked while its object
URL is live. No test waits on a clock: the URL's timer runs when a test says its time has passed.
"""

from __future__ import annotations

import asyncio
import gc
import logging
from typing import TYPE_CHECKING

import pytest

from tests.browser_page_stand_ins import (
    StandInElement,
    StandInFile,
    StandInFileList,
    StandInJsError,
    StandInPage,
    load_browser_module,
)

if TYPE_CHECKING:
    import types
    from collections.abc import Callable
    from pathlib import Path

    from pytest_mock import MockerFixture

    from glitchygames.user_files import UserFiles

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# Event-loop turns a test may take for a copy to finish (then it fails instead of hanging)
TURN_LIMIT = 1000


def load_browser_user_files(*, mocker: MockerFixture, page: StandInPage) -> types.ModuleType:
    """Load browser/browser_user_files.py on ``page``.

    Returns:
        The module.
    """
    return load_browser_module(mocker=mocker, page=page, module_name='browser_user_files')


def opened_picker(*, page: StandInPage) -> StandInElement:
    """Return the file input the page was given to show (the only one made).

    Returns:
        The input element.
    """
    created = [element for element in page.document.created_elements if element.tag == 'input']
    assert len(created) == 1
    return created[0]


def choose(*, page: StandInPage, picker: StandInElement, files: list[StandInFile]) -> None:
    """The player chooses files in the picker: its list fills and ``change`` fires."""
    picker.files = StandInFileList(files=files, jsnull=page.jsnull)
    picker.dispatch(event_type='change')


async def settle_copies() -> None:
    """Give the event loop turns until every copy task (all but this one) has finished.

    Raises:
        AssertionError: If one is still running after TURN_LIMIT turns.
    """
    for _ in range(TURN_LIMIT):
        await asyncio.sleep(0)
        if len(asyncio.all_tasks()) == 1:
            return
    message = f'a copy was still running after {TURN_LIMIT} event-loop turns'
    raise AssertionError(message)


def refuse_failure(file_name: str, error: Exception) -> None:
    """An on_failed for a test where the copy must succeed.

    Raises:
        AssertionError: Always, naming the file and the error.
    """
    message = f'the copy of {file_name} failed: {error!r}'
    raise AssertionError(message)


def browser_log_records(*, caplog: pytest.LogCaptureFixture) -> list[tuple[str, int, str]]:
    """Return what was logged on ``game.browser`` and asyncio's logger, as (name, level, text).

    Returns:
        One tuple per record, in order.
    """
    return [
        (record.name, record.levelno, record.getMessage())
        for record in caplog.records
        if record.name in {'game.browser', 'asyncio'}
    ]


def open_one_file(
    *,
    page: StandInPage,
    user_files: UserFiles,
    chosen_file: StandInFile,
    on_opened: Callable[[Path], None],
    on_failed: Callable[[str, Exception], None],
) -> None:
    """The player opens ``chosen_file`` through the picker; the copy runs to its end.

    The event loop is closed and collected before this returns, so a task whose exception
    nobody read would have been reported by asyncio ("Task exception was never retrieved").
    """

    async def pick() -> None:
        user_files.open_file(
            accepted_extensions=['.toml'], on_opened=on_opened, on_failed=on_failed
        )
        choose(page=page, picker=opened_picker(page=page), files=[chosen_file])
        await settle_copies()

    asyncio.run(pick())
    gc.collect()


def test_the_picker_accepts_the_given_extensions_and_opens(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """open_file makes a file input for those extensions and clicks it, once."""
    page = StandInPage()
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=tmp_path
    )

    user_files.open_file(
        accepted_extensions=['.toml', '.png'],
        on_opened=lambda _path: None,
        on_failed=refuse_failure,
    )

    picker = opened_picker(page=page)
    assert picker.type == 'file'
    assert picker.accept == '.toml,.png'
    assert picker.clicks == 1


def test_a_chosen_file_is_copied_into_the_directory_and_handed_to_the_game(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The chosen file's bytes land in ``directory`` under its name; on_opened gets that path."""
    page = StandInPage()
    directory = tmp_path / 'opened'  # not made yet: the copy makes it
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=directory
    )
    opened: list[Path] = []

    async def pick() -> None:
        user_files.open_file(
            accepted_extensions=['.toml'], on_opened=opened.append, on_failed=refuse_failure
        )
        choose(
            page=page,
            picker=opened_picker(page=page),
            files=[StandInFile(name='sprite.toml', data=b'[sprite]\nname = "x"\n')],
        )
        await settle_copies()

    asyncio.run(pick())

    assert opened == [directory / 'sprite.toml']
    assert (directory / 'sprite.toml').read_bytes() == b'[sprite]\nname = "x"\n'


@pytest.mark.parametrize('name', ['../escape.toml', 'sub/dir/escape.toml', '/etc/escape.toml'])
def test_a_chosen_name_never_leaves_the_directory(
    mocker: MockerFixture, tmp_path: Path, name: str
) -> None:
    """The name is the player's text: only its last part is used, so nothing is written outside."""
    page = StandInPage()
    directory = tmp_path / 'opened'
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=directory
    )
    opened: list[Path] = []

    async def pick() -> None:
        user_files.open_file(
            accepted_extensions=['.toml'], on_opened=opened.append, on_failed=refuse_failure
        )
        choose(
            page=page, picker=opened_picker(page=page), files=[StandInFile(name=name, data=b'data')]
        )
        await settle_copies()

    asyncio.run(pick())

    assert opened == [directory / 'escape.toml']
    assert sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob('*')) == [
        'opened',
        'opened/escape.toml',
    ]


def test_choosing_nothing_hands_the_game_nothing_and_releases_the_listeners(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A change event with no file (the picker closed empty): no callback, no copy, no leak."""
    page = StandInPage()
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=tmp_path / 'opened'
    )
    opened: list[Path] = []

    async def pick() -> None:
        user_files.open_file(
            accepted_extensions=['.toml'], on_opened=opened.append, on_failed=refuse_failure
        )
        choose(page=page, picker=opened_picker(page=page), files=[])
        await settle_copies()

    asyncio.run(pick())

    assert opened == []
    assert not (tmp_path / 'opened').exists()
    assert [proxy.destroyed for proxy in page.proxies] == [True, True]


def test_cancelling_the_picker_hands_the_game_nothing_and_releases_both_listeners(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The picker's cancel event: on_opened never runs, and each listener is released once."""
    page = StandInPage()
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=tmp_path / 'opened'
    )
    opened: list[Path] = []

    async def pick() -> None:
        user_files.open_file(
            accepted_extensions=['.toml'], on_opened=opened.append, on_failed=refuse_failure
        )
        opened_picker(page=page).dispatch(event_type='cancel')
        await settle_copies()

    asyncio.run(pick())

    assert opened == []
    assert [proxy.destroy_count for proxy in page.proxies] == [1, 1]


def test_a_chosen_file_releases_both_listeners_once(mocker: MockerFixture, tmp_path: Path) -> None:
    """After a choice the picker's listeners are gone (each proxy destroyed exactly once)."""
    page = StandInPage()
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=tmp_path
    )

    async def pick() -> None:
        user_files.open_file(
            accepted_extensions=['.toml'], on_opened=lambda _path: None, on_failed=refuse_failure
        )
        choose(
            page=page,
            picker=opened_picker(page=page),
            files=[StandInFile(name='a.toml', data=b'a')],
        )
        await settle_copies()

    asyncio.run(pick())

    assert [proxy.destroy_count for proxy in page.proxies] == [1, 1]


def test_saving_downloads_the_file_under_its_name(mocker: MockerFixture, tmp_path: Path) -> None:
    """save_file starts one download: the saved file's bytes, named as the file is."""
    page = StandInPage()
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=tmp_path
    )
    saved = tmp_path / 'my sprite.toml'
    saved.write_bytes(b'\x00\x01 sprite bytes')

    user_files.save_file(path=saved)

    assert [(download.name, download.contents) for download in page.downloads] == [
        ('my sprite.toml', b'\x00\x01 sprite bytes')
    ]


def test_the_download_is_binary_and_its_url_is_released_only_after_the_click(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The URL lives while the browser reads the file, then is revoked: no URL is left behind."""
    page = StandInPage()
    module = load_browser_user_files(mocker=mocker, page=page)
    saved = tmp_path / 'a.png'
    saved.write_bytes(b'png')

    module.BrowserUserFiles(directory=tmp_path).save_file(path=saved)
    live_after_click = dict(page.url.live)
    delay_milliseconds = page.timeouts[0][1]
    page.run_timeouts()

    assert len(live_after_click) == 1
    assert next(iter(live_after_click.values())).options == {'type': 'application/octet-stream'}
    assert delay_milliseconds == module.DOWNLOAD_URL_LIFETIME_MILLISECONDS
    assert page.url.live == {}
    assert page.url.revoked == list(live_after_click)


def test_each_save_is_its_own_download_with_its_own_url(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """Two saves: two downloads, and revoking one URL leaves the other's file downloadable."""
    page = StandInPage()
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=tmp_path
    )
    first = tmp_path / 'first.toml'
    second = tmp_path / 'second.toml'
    first.write_bytes(b'1')
    second.write_bytes(b'22')

    user_files.save_file(path=first)
    user_files.save_file(path=second)

    assert [(download.name, download.contents) for download in page.downloads] == [
        ('first.toml', b'1'),
        ('second.toml', b'22'),
    ]
    assert len(page.url.live) == 2


@pytest.mark.expected_log('WARNING', 'game.browser', 'Could not open sprite.toml', count=1)
def test_a_file_the_browser_cannot_read_is_reported_to_the_game_and_logged(
    mocker: MockerFixture, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """arrayBuffer() rejects (the file vanished): the game is told, the page logs it, nothing lands.

    It used to be silent: no callback, no log, only asyncio's "never retrieved" at collection
    (bugs/2026-12-13-browser-failed-file-open-is-silent.md).
    """
    page = StandInPage()
    directory = tmp_path / 'opened'
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=directory
    )
    read_error = StandInJsError('NotReadableError: The requested file could not be read')
    opened: list[Path] = []
    failures: list[tuple[str, Exception]] = []

    with caplog.at_level(logging.INFO):
        open_one_file(
            page=page,
            user_files=user_files,
            chosen_file=StandInFile(name='sprite.toml', data=b'', read_error=read_error),
            on_opened=opened.append,
            on_failed=lambda file_name, error: failures.append((file_name, error)),
        )

    assert opened == []
    assert failures == [('sprite.toml', read_error)]
    assert browser_log_records(caplog=caplog) == [
        ('game.browser', logging.WARNING, f'Could not open sprite.toml: {read_error}')
    ]
    assert not directory.exists()


@pytest.mark.expected_log('WARNING', 'game.browser', 'Could not open sprite.toml', count=1)
@pytest.mark.parametrize(
    'make_the_copy_fail',
    [
        pytest.param(
            lambda directory: directory.write_bytes(b'a file where the folder goes'),
            id='the folder cannot be made',
        ),
        pytest.param(
            lambda directory: (directory / 'sprite.toml').mkdir(parents=True),
            id='the copy cannot be written',
        ),
    ],
)
def test_a_copy_the_file_system_refuses_is_reported_to_the_game_and_logged(
    mocker: MockerFixture,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    make_the_copy_fail: Callable[[Path], object],
) -> None:
    """Making the folder or writing the copy raises OSError: on_failed gets the name and error."""
    page = StandInPage()
    directory = tmp_path / 'opened'
    make_the_copy_fail(directory)
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=directory
    )
    opened: list[Path] = []
    failures: list[tuple[str, Exception]] = []

    with caplog.at_level(logging.INFO):
        open_one_file(
            page=page,
            user_files=user_files,
            chosen_file=StandInFile(name='sprite.toml', data=b'[sprite]\n'),
            on_opened=opened.append,
            on_failed=lambda file_name, error: failures.append((file_name, error)),
        )

    assert opened == []
    ((file_name, error),) = failures
    assert file_name == 'sprite.toml'
    assert isinstance(error, OSError)
    assert browser_log_records(caplog=caplog) == [
        ('game.browser', logging.WARNING, f'Could not open sprite.toml: {error}')
    ]


@pytest.mark.expected_log('ERROR', 'game.browser', 'Opening sprite.toml failed', count=1)
def test_a_game_whose_on_opened_raises_has_its_error_logged_not_lost(
    mocker: MockerFixture, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The copy worked but the game's on_opened raised: the page logs it, with its traceback.

    Not the game's to be told (it raised it); not dropped either, as asyncio would at collection.
    """
    page = StandInPage()
    user_files = load_browser_user_files(mocker=mocker, page=page).BrowserUserFiles(
        directory=tmp_path
    )
    defect = RuntimeError('a defect in the game')

    def on_opened(_path: Path) -> None:
        raise defect

    with caplog.at_level(logging.INFO):
        open_one_file(
            page=page,
            user_files=user_files,
            chosen_file=StandInFile(name='sprite.toml', data=b'x'),
            on_opened=on_opened,
            on_failed=refuse_failure,
        )

    assert browser_log_records(caplog=caplog) == [
        ('game.browser', logging.INFO, 'Opened sprite.toml (1 bytes)'),
        ('game.browser', logging.ERROR, 'Opening sprite.toml failed'),
    ]
    exception_info = caplog.records[-1].exc_info
    assert isinstance(exception_info, tuple)
    assert exception_info[1] is defect
