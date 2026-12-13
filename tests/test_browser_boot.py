"""The page's bootstrap (browser/browser_boot.py), on the desktop: its page lookups and its end.

The module runs only in Pyodide; these load it on a stand-in page (tests/browser_page_stand_ins.py)
whose ``getElementById`` answers JavaScript's null, as Pyodide's ``jsnull``, for a missing element.
Its sibling page modules (storage, clipboard, user files, font client) and ``pyodide_js`` are
empty stand-ins: what is tested here calls none of them. The whole boot was run in Chrome
(bugs/2026-12-13-browser-page-lookup-misses-js-null.md).
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

import pytest

from tests.browser_page_stand_ins import StandInPage, load_browser_module, stand_in_module

if TYPE_CHECKING:
    import types
    from collections.abc import Callable

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

TITLE = 'Bitmappy'


def load_browser_boot(*, mocker: MockerFixture, page: StandInPage) -> types.ModuleType:
    """Load browser/browser_boot.py on ``page``, its sibling modules stood in for.

    Returns:
        The module.
    """
    return load_browser_module(
        mocker=mocker,
        page=page,
        module_name='browser_boot',
        other_modules={
            name: stand_in_module(name)
            for name in (
                'browser_clipboard',
                'browser_font_client',
                'browser_storage',
                'browser_user_files',
                'pyodide_js',
            )
        },
    )


def test_the_status_line_shows_the_text(mocker: MockerFixture) -> None:
    """The page's status line gets the text."""
    page = StandInPage(element_ids=('status',))
    boot = load_browser_boot(mocker=mocker, page=page)

    boot.set_status('Loading Bitmappy...')

    assert page.document.body.children[0].textContent == 'Loading Bitmappy...'


def test_a_page_without_a_status_line_still_logs_the_text(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """No status line (the page answers JS null): nothing raises, and the text is logged."""
    page = StandInPage()
    boot = load_browser_boot(mocker=mocker, page=page)

    with caplog.at_level(logging.INFO, logger='game.browser'):
        boot.set_status('Loading Bitmappy...')

    assert 'Loading Bitmappy...' in caplog.messages


def test_the_start_overlay_waits_for_the_click(mocker: MockerFixture) -> None:
    """The overlay shows, the wait ends at the click, and the overlay hides again."""
    page = StandInPage(element_ids=('start-overlay',))
    boot = load_browser_boot(mocker=mocker, page=page)
    overlay = page.document.body.children[0]
    displays: list[str] = []

    async def click_once_shown() -> None:
        waiting = asyncio.create_task(boot.wait_for_click())
        await asyncio.sleep(0)
        displays.append(overlay.style.display)
        overlay.dispatch(event_type='click')
        await waiting
        displays.append(overlay.style.display)

    asyncio.run(click_once_shown())

    assert displays == ['flex', 'none']


def test_a_page_without_the_start_overlay_says_so(mocker: MockerFixture) -> None:
    """No overlay (the page answers JS null): an error naming it, not a JsNull AttributeError."""
    page = StandInPage()
    boot = load_browser_boot(mocker=mocker, page=page)

    with pytest.raises(RuntimeError, match="no 'start-overlay' element"):
        asyncio.run(boot.wait_for_click())


@pytest.mark.parametrize(
    ('ending', 'status'),
    [
        ('returns', f'{TITLE} ended. Reload the page to play again.'),
        ('exits', f'{TITLE} ended (exit 3). Reload to play again.'),
    ],
)
def test_every_end_of_the_game_runs_the_end_steps(
    mocker: MockerFixture, *, ending: str, status: str
) -> None:
    """However the game ends, the status says so and each end step runs once, in order."""
    page = StandInPage(element_ids=('status',))
    boot = load_browser_boot(mocker=mocker, page=page)
    steps_run: list[str] = []

    async def run_game() -> None:
        await asyncio.sleep(0)
        if ending == 'exits':
            raise SystemExit(3)

    asyncio.run(
        boot.run_until_the_game_ends(
            title=TITLE,
            run_game=run_game,
            end_steps=(lambda: steps_run.append('first'), lambda: steps_run.append('second')),
        )
    )

    assert page.document.body.children[0].textContent == status
    assert steps_run == ['first', 'second']


def test_a_game_that_fails_still_runs_the_end_steps(mocker: MockerFixture) -> None:
    """A game that raises: its error propagates, and each end step has run."""
    page = StandInPage(element_ids=('status',))
    boot = load_browser_boot(mocker=mocker, page=page)
    steps_run: list[str] = []

    async def run_game() -> None:
        await asyncio.sleep(0)
        message = 'the game broke'
        raise ValueError(message)

    with pytest.raises(ValueError, match='the game broke'):
        asyncio.run(
            boot.run_until_the_game_ends(
                title=TITLE, run_game=run_game, end_steps=(lambda: steps_run.append('stop'),)
            )
        )

    assert steps_run == ['stop']


def failing_step(*, steps_run: list[str]) -> Callable[[], None]:
    """Make an end step that records itself, then fails.

    Returns:
        The step.
    """

    def step() -> None:
        steps_run.append('failing')
        message = 'the step broke'
        raise RuntimeError(message)

    return step


@pytest.mark.expected_log('ERROR', 'game.browser', 'An end step failed', count=1)
def test_a_failing_end_step_does_not_skip_the_ones_after_it(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """A step that raises is logged; the next steps still run and the game's end is unchanged."""
    page = StandInPage(element_ids=('status',))
    boot = load_browser_boot(mocker=mocker, page=page)
    steps_run: list[str] = []

    async def run_game() -> None:
        await asyncio.sleep(0)

    with caplog.at_level(logging.ERROR, logger='game.browser'):
        asyncio.run(
            boot.run_until_the_game_ends(
                title=TITLE,
                run_game=run_game,
                end_steps=(failing_step(steps_run=steps_run), lambda: steps_run.append('stop')),
            )
        )

    assert steps_run == ['failing', 'stop']
    assert 'the step broke' in caplog.text


@pytest.mark.expected_log('ERROR', 'game.browser', 'An end step failed', count=1)
def test_a_failing_end_step_does_not_replace_the_games_own_error(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """The game raised and a step failed too: the game's error propagates, the step's is logged."""
    page = StandInPage(element_ids=('status',))
    boot = load_browser_boot(mocker=mocker, page=page)
    steps_run: list[str] = []

    async def run_game() -> None:
        await asyncio.sleep(0)
        message = 'the game broke'
        raise ValueError(message)

    with (
        caplog.at_level(logging.ERROR, logger='game.browser'),
        pytest.raises(ValueError, match='the game broke'),
    ):
        asyncio.run(
            boot.run_until_the_game_ends(
                title=TITLE,
                run_game=run_game,
                end_steps=(failing_step(steps_run=steps_run), lambda: steps_run.append('stop')),
            )
        )

    assert steps_run == ['failing', 'stop']
    assert 'the step broke' in caplog.text
