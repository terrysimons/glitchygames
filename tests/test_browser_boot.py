"""The page's bootstrap (browser/browser_boot.py), on the desktop: its page lookups and its end.

The module runs only in Pyodide; these load it on a stand-in page (tests/browser_page_stand_ins.py)
whose ``getElementById`` answers JavaScript's null, as Pyodide's ``jsnull``, for a missing element.
Its sibling page modules (storage, clipboard, user files, font client) and ``pyodide_js`` are
empty stand-ins: what is tested here calls none of them. The whole boot was run in Chrome
(bugs/2026-12-13-browser-page-lookup-misses-js-null.md).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import types
from typing import TYPE_CHECKING, Any

import pytest

from glitchygames.clipboard import install_clipboard, system_clipboard
from glitchygames.state.manager import (
    _notify_disk_save_changed,
    stop_observing_disk_save_changes,
)
from glitchygames.user_files import install_user_files, installed_user_files
from tests.browser_page_stand_ins import (
    StandInElementProxy,
    StandInPage,
    StandInProxy,
    load_browser_module,
    stand_in_module,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterator
    from pathlib import Path

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

TITLE = 'Bitmappy'


def load_browser_boot(
    *,
    mocker: MockerFixture,
    page: StandInPage,
    siblings: dict[str, types.ModuleType] | None = None,
) -> types.ModuleType:
    """Load browser/browser_boot.py on ``page``, its sibling modules stood in for.

    Args:
        mocker: The test's mocker.
        page: The page the module talks to.
        siblings: Stand-ins for sibling modules the test uses (the others are empty modules).

    Returns:
        The module.
    """
    modules = {
        name: stand_in_module(name)
        for name in (
            'browser_clipboard',
            'browser_font_client',
            'browser_storage',
            'browser_user_files',
            'pyodide_js',
        )
    }
    modules.update(siblings or {})
    return load_browser_module(
        mocker=mocker, page=page, module_name='browser_boot', other_modules=modules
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


# --- AnimationFrameTicks: one outer tick per requestAnimationFrame callback


def test_a_tick_is_the_next_animation_frames_timestamp_in_seconds(mocker: MockerFixture) -> None:
    """wait_for_tick asks for a frame and returns its timestamp, milliseconds to seconds."""
    page = StandInPage()
    ticks = load_browser_boot(mocker=mocker, page=page).AnimationFrameTicks()

    async def one_frame() -> float:
        waiting = asyncio.create_task(ticks.wait_for_tick())
        await asyncio.sleep(0)
        page.window.run_animation_frame(timestamp_milliseconds=2500.0)
        return await waiting

    assert asyncio.run(one_frame()) == 2.5


def test_a_frame_nobody_waits_for_is_ignored(mocker: MockerFixture) -> None:
    """The callback proxy outlives each wait: a frame before a wait, or a repeat, is dropped."""
    page = StandInPage()
    ticks = load_browser_boot(mocker=mocker, page=page).AnimationFrameTicks()
    callback = page.proxies[0]

    async def frames() -> list[float]:
        callback(1000.0)  # no wait started yet
        first = asyncio.create_task(ticks.wait_for_tick())
        await asyncio.sleep(0)
        callback(2000.0)
        callback(3000.0)  # the same wait, already answered
        results = [await first]
        second = asyncio.create_task(ticks.wait_for_tick())
        await asyncio.sleep(0)
        callback(4000.0)
        results.append(await second)
        return results

    assert asyncio.run(frames()) == [2.0, 4.0]


def test_the_tick_callback_is_one_proxy_kept_until_destroyed(mocker: MockerFixture) -> None:
    """Every wait reuses one proxy (no leak per frame); destroy releases it once."""
    page = StandInPage()
    ticks = load_browser_boot(mocker=mocker, page=page).AnimationFrameTicks()

    async def three_frames() -> None:
        for frame in range(3):
            waiting = asyncio.create_task(ticks.wait_for_tick())
            await asyncio.sleep(0)
            page.window.run_animation_frame(timestamp_milliseconds=float(frame))
            await waiting

    asyncio.run(three_frames())
    live_proxies_while_running = [proxy.destroyed for proxy in page.proxies]
    ticks.destroy()

    assert live_proxies_while_running == [False]
    assert [proxy.destroy_count for proxy in page.proxies] == [1]


# --- the pieces main() uses


def test_the_start_overlay_listener_is_gone_after_the_click(mocker: MockerFixture) -> None:
    """The overlay's listener is a once-callable on a once listener: a second click reaches none."""
    page = StandInPage(element_ids=('start-overlay',))
    boot = load_browser_boot(mocker=mocker, page=page)
    overlay = page.document.body.children[0]

    async def click_twice() -> None:
        waiting = asyncio.create_task(boot.wait_for_click())
        await asyncio.sleep(0)
        overlay.dispatch(event_type='click')
        overlay.dispatch(event_type='click')
        await waiting

    asyncio.run(click_twice())

    assert overlay.style.display == 'none'
    assert overlay.listeners == []


def test_the_start_handler_tolerates_being_called_again(mocker: MockerFixture) -> None:
    """Defensive: the handler itself does nothing the second time (the page cannot call it twice).

    The page's once-callable and ``once`` listener make a repeat impossible, so this calls the
    wrapped function directly, as the one way to reach the guard.
    """
    page = StandInPage(element_ids=('start-overlay',))
    boot = load_browser_boot(mocker=mocker, page=page)
    overlay = page.document.body.children[0]

    async def call_the_handler_twice() -> None:
        waiting = asyncio.create_task(boot.wait_for_click())
        await asyncio.sleep(0)
        handler = overlay.listeners[0][1]
        assert isinstance(handler, StandInProxy)
        handler.function(None)
        handler.function(None)
        await waiting

    asyncio.run(call_the_handler_twice())

    assert overlay.style.display == 'none'


def test_a_required_element_that_the_page_has_is_returned(mocker: MockerFixture) -> None:
    """required_element finds the element index.html always has."""
    page = StandInPage(element_ids=('canvas',))
    boot = load_browser_boot(mocker=mocker, page=page)

    assert boot.required_element(element_id='canvas') == page.document.body.children[0]


def test_the_boot_config_is_read_from_its_file(mocker: MockerFixture, tmp_path: Path) -> None:
    """boot_config.json (as the bundle build writes it) is read as JSON."""
    boot = load_browser_boot(mocker=mocker, page=StandInPage())
    config = {'game': 'paddleslap', 'title': 'Paddle Slap', 'arguments': ['--a', 'b']}
    config_path = tmp_path / 'boot_config.json'
    config_path.write_text(json.dumps(config), encoding='utf-8')
    mocker.patch.object(boot, 'BOOT_CONFIG_PATH', config_path)

    assert boot.read_boot_config() == config


def test_a_save_flushes_the_storage_in_the_background(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """glitchygames.state tells the page about each save; the page writes the storage back."""
    storage = StandInBootStorage(events=[])
    boot = load_browser_boot(
        mocker=mocker, page=StandInPage(), siblings={'browser_storage': storage}
    )

    boot.flush_soon(tmp_path / 'save.toml')

    assert storage.calls == ['flush in background']


def stand_in_masterhub_bridge_is_not_shipped(*, mocker: MockerFixture) -> None:
    """Make ``import masterhub_bridge`` fail as it does in a bundle without the bridge."""
    mocker.patch.dict('sys.modules', {'masterhub_bridge': None})


def test_a_bundle_without_the_bridge_registers_none(mocker: MockerFixture) -> None:
    """Only the bitmappy bundle ships masterhub_bridge: elsewhere there is no bridge, no error."""
    boot = load_browser_boot(mocker=mocker, page=StandInPage())
    stand_in_masterhub_bridge_is_not_shipped(mocker=mocker)

    assert boot.install_masterhub_bridge() is None


class StandInHubBridge:
    """``masterhub_bridge.MasterHubBridge``: ``install(scene)`` is what the editor calls."""

    def install(self, scene: object) -> None:
        """Wire a scene (not used here)."""
        del scene


def stand_in_bitmappy_seam(*, registered: list[object]) -> dict[str, types.ModuleType]:
    """Make the modules ``import bitmappy.masterhub`` finds: its ``install_masterhub`` records.

    Returns:
        ``sys.modules`` entries for ``bitmappy`` and ``bitmappy.masterhub``.
    """

    def install_masterhub(*, installer: Callable[[object], None] | None) -> None:
        registered.append(installer)

    seam = stand_in_module('bitmappy.masterhub', install_masterhub=install_masterhub)
    return {'bitmappy': stand_in_module('bitmappy', masterhub=seam), 'bitmappy.masterhub': seam}


def test_the_bitmappy_bundle_registers_its_bridge_for_the_editor(mocker: MockerFixture) -> None:
    """With the bridge shipped, the editor will wire it: the seam holds that bridge's install."""
    boot = load_browser_boot(mocker=mocker, page=StandInPage())
    registered: list[object] = []
    mocker.patch.dict(
        'sys.modules',
        {
            'masterhub_bridge': stand_in_module(
                'masterhub_bridge', MasterHubBridge=StandInHubBridge
            ),
            **stand_in_bitmappy_seam(registered=registered),
        },
    )

    bridge = boot.install_masterhub_bridge()

    assert isinstance(bridge, StandInHubBridge)
    assert registered == [bridge.install]


def test_a_real_break_importing_the_seam_is_not_swallowed(mocker: MockerFixture) -> None:
    """A missing module other than the bridge (the seam itself) propagates: no silent no-op."""
    boot = load_browser_boot(mocker=mocker, page=StandInPage())
    mocker.patch.dict(
        'sys.modules',
        {
            'masterhub_bridge': stand_in_module(
                'masterhub_bridge', MasterHubBridge=StandInHubBridge
            ),
            'bitmappy.masterhub': None,
        },
    )

    with pytest.raises(ModuleNotFoundError) as caught:
        boot.install_masterhub_bridge()

    assert caught.value.name == 'bitmappy.masterhub'


def test_a_normal_bundle_installs_no_frame_probe(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """Without ``frame_probe`` in the config the probe is never installed or logged."""
    boot = load_browser_boot(mocker=mocker, page=StandInPage())
    installed: list[dict[str, Any]] = []

    def install_in_browser(*, settings: dict[str, Any], emit: Callable[[str], None]) -> None:
        installed.append(settings)
        emit('installed')

    mocker.patch.dict(
        'sys.modules',
        {
            'frame_phase_probe': stand_in_module(
                'frame_phase_probe', install_in_browser=install_in_browser
            )
        },
    )
    config: Any = {'title': TITLE}

    with caplog.at_level(logging.INFO, logger='game.browser'):
        boot.install_frame_probe(config=config)

    assert installed == []
    assert not any('Frame-phase probe' in message for message in caplog.messages)


def test_a_measurement_bundle_installs_the_probe_with_its_settings(
    mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """The probe gets the settings boot_config.json carries, and reports to the console."""
    boot = load_browser_boot(mocker=mocker, page=StandInPage())
    installed: list[dict[str, Any]] = []

    def install_in_browser(*, settings: dict[str, Any], emit: Callable[[str], None]) -> None:
        installed.append(settings)
        emit('FRAME_PHASE_REPORT {}')

    mocker.patch.dict(
        'sys.modules',
        {
            'frame_phase_probe': stand_in_module(
                'frame_phase_probe', install_in_browser=install_in_browser
            )
        },
    )
    settings = {'measure_seconds': 8, 'warmup_seconds': 2}

    config: Any = {'title': TITLE, 'frame_probe': settings}

    boot.install_frame_probe(config=config)

    assert installed == [settings]
    assert capsys.readouterr().out == 'FRAME_PHASE_REPORT {}\n'


# --- main(): the whole boot, on a stand-in page and stand-in siblings


class StandInGameEngine:
    """``glitchygames.engine.GameEngine`` as boot uses it: options, and a loop of animation ticks.

    The engine is built from ``game`` (the scene class); ``start_async`` takes one tick a frame
    through ``wait_for_tick`` and ends after ``FRAMES`` frames, or raises what ``ending`` says.
    """

    FRAMES = 3
    created: list[StandInGameEngine]
    # One ordered list of what the boot did, shared with the stand-in storage and canvas
    events: list[str]
    ending: BaseException | None = None

    def __init__(self, *, game: type) -> None:
        """Keep the game; engines are listed so a test can read them."""
        self.game = game
        self.options = {'log_level': 'warning'}
        self.tick_seconds: list[float] = []
        self.argv_at_construction = list(sys.argv)
        StandInGameEngine.created.append(self)
        StandInGameEngine.events.append('engine built')

    async def start_async(self, *, wait_for_tick: Callable[[], Awaitable[float]]) -> None:
        """Run frames, one tick each, then end the way the test says."""
        StandInGameEngine.events.append('engine started')
        for _frame in range(self.FRAMES):
            self.tick_seconds.append(await wait_for_tick())
        StandInGameEngine.events.append('engine ended')
        if self.ending is not None:
            raise self.ending


class StandInBootStorage(types.ModuleType):
    """browser_storage.py as boot uses it, recording each call in order."""

    def __init__(self, *, events: list[str]) -> None:
        """Start with no calls; each is also added to the boot's ordered ``events``."""
        super().__init__('browser_storage')
        self.calls: list[str] = []
        self._events = events
        # GLITCHYGAMES_SPRITE_CACHE_ROOT as the page's caches were mounted (None: unset)
        self.sprite_root_when_caches_were_mounted: str | None = None

    def _record(self, call: str) -> None:
        self.calls.append(call)
        self._events.append(call)

    async def mount_persistent_directory(self, path: str) -> dict[str, object]:
        """Record the mount.

        Returns:
            A report.
        """
        self._record(f'mount {path}')
        return {'path': path, 'mounted': True}

    async def mount_engine_caches(self) -> list[dict[str, object]]:
        """Record the cache mounts.

        Returns:
            One report.
        """
        self._record('mount caches')
        self.sprite_root_when_caches_were_mounted = os.environ.get('GLITCHYGAMES_SPRITE_CACHE_ROOT')
        return [{'path': 'caches', 'mounted': True}]

    def flush_on_page_hide(self) -> None:
        """Record the listener installation."""
        self._record('flush on page hide')

    def install_clear_saved_data_button(self, *, button: StandInElementProxy) -> None:
        """Record which page element got the button's behavior."""
        self._record(f'clear button on {button.id}')

    def flush_in_background(self) -> None:
        """Record a background flush."""
        self._record('flush in background')

    async def flush(self) -> None:
        """Record the final flush."""
        self._record('flush')


class StandInBootBridge:
    """The MasterHUB bridge as boot stops it."""

    def __init__(self) -> None:
        """Start running."""
        self.stops = 0

    def stop(self) -> None:
        """Record the stop."""
        self.stops += 1


class BootRun:
    """Everything one ``main()`` run touched, for the tests to read."""

    def __init__(self, *, mocker: MockerFixture, tmp_path: Path, page: StandInPage) -> None:
        """Load boot on ``page`` with stand-in siblings and a stand-in engine."""
        self.page = page
        self.events: list[str] = []
        self.storage = StandInBootStorage(events=self.events)
        self.canvases: list[object] = []
        self.font_client_configs: list[object] = []
        self.opened_directories: list[Path] = []
        self.bridge: StandInBootBridge | None = None
        run = self

        class StandInClipboard:
            """browser_clipboard.BrowserClipboard."""

            def copy(self, text: str) -> None:
                """Hold text."""
                self.text = text

            def paste(self) -> str:
                """Return held text."""
                return getattr(self, 'text', '')

        class StandInUserFiles:
            """browser_user_files.BrowserUserFiles."""

            def __init__(self, *, directory: Path) -> None:
                """Keep the directory."""
                self.directory = directory
                run.opened_directories.append(directory)

            def open_file(self, **_arguments: object) -> None:
                """Not used here."""

            def save_file(self, **_arguments: object) -> None:
                """Not used here."""

        clipboard_module = stand_in_module('browser_clipboard', BrowserClipboard=StandInClipboard)
        user_files_module = stand_in_module('browser_user_files', BrowserUserFiles=StandInUserFiles)
        font_client_module = stand_in_module(
            'browser_font_client',
            install_from_boot_config=lambda *, config: self.font_client_configs.append(config),
        )
        pyodide_js = stand_in_module(
            'pyodide_js',
            canvas=types.SimpleNamespace(setCanvas2D=self.give_canvas_to_sdl),
        )
        self.boot = load_browser_boot(
            mocker=mocker,
            page=page,
            siblings={
                'browser_storage': self.storage,
                'browser_clipboard': clipboard_module,
                'browser_user_files': user_files_module,
                'browser_font_client': font_client_module,
                'pyodide_js': pyodide_js,
            },
        )
        self.save_root = tmp_path / 'share'
        mocker.patch.object(self.boot, 'SAVE_ROOT', self.save_root)
        self.scene_class = type('TestScene', (), {})
        mocker.patch.dict(
            'sys.modules',
            {'boot_test_game': stand_in_module('boot_test_game', TestScene=self.scene_class)},
        )
        self.config = {
            'game': 'testgame',
            'module': 'boot_test_game',
            'scene_class': 'TestScene',
            'title': TITLE,
            'arguments': ['--log-level', 'warning'],
            'touch_controls': None,
            'font_download_wheels': [],
        }
        config_path = tmp_path / 'boot_config.json'
        config_path.write_text(json.dumps(self.config), encoding='utf-8')
        mocker.patch.object(self.boot, 'BOOT_CONFIG_PATH', config_path)
        StandInGameEngine.created = []
        StandInGameEngine.events = self.events
        StandInGameEngine.ending = None
        mocker.patch('glitchygames.engine.GameEngine', StandInGameEngine)
        mocker.patch.object(self.boot, 'install_masterhub_bridge', self.install_bridge)

    def give_canvas_to_sdl(self, canvas: object) -> None:
        """Stand in for ``pyodide_js.canvas.setCanvas2D``."""
        self.canvases.append(canvas)
        self.events.append('canvas given to SDL')

    def install_bridge(self) -> StandInBootBridge | None:
        """Stand in for ``install_masterhub_bridge``.

        Returns:
            The test's bridge, or None.
        """
        return self.bridge

    async def play(self, *, frames: int = 3) -> None:
        """Run ``main()``, click the start overlay when shown, and give the game its frames."""
        StandInGameEngine.FRAMES = frames
        main = asyncio.create_task(self.boot.main())
        overlay = self.page.document.get_element_by_id('start-overlay')
        for _turn in range(TURN_LIMIT):
            await asyncio.sleep(0)
            if main.done():
                break
            if getattr(overlay, 'style', None) is not None and overlay.style.display == 'flex':
                overlay.dispatch(event_type='click')
            if self.page.window.animation_frame_callbacks:
                self.page.window.run_animation_frame(timestamp_milliseconds=16.0)
        await main


# Event-loop turns a boot may take (then the test fails instead of hanging)
TURN_LIMIT = 1000
PAGE_ELEMENTS = ('status', 'canvas', 'start-overlay', 'clear-saved-data')


@pytest.fixture
def process_state_restored(mocker: MockerFixture) -> Iterator[None]:
    """Undo what main() sets process-wide: argv, the root log level, the engine's page seams.

    Yields:
        None.
    """
    mocker.patch.object(sys, 'argv', list(sys.argv))
    root = logging.getLogger()
    level = root.level
    handlers = list(root.handlers)
    yield
    root.setLevel(level)
    root.handlers[:] = handlers  # main() calls logging.basicConfig, which adds one if there is none
    install_clipboard(clipboard=None)
    install_user_files(user_files=None)


@pytest.fixture
def boot_run(
    mocker: MockerFixture, tmp_path: Path, process_state_restored: None
) -> Iterator[BootRun]:
    """Return a boot on a page with every element index.html has.

    Yields:
        The run, not yet played.
    """
    del process_state_restored
    run = BootRun(mocker=mocker, tmp_path=tmp_path, page=StandInPage(element_ids=PAGE_ELEMENTS))
    yield run
    # main() registers the save observer process-wide
    stop_observing_disk_save_changes(observer=run.boot.flush_soon)


def test_the_page_walks_through_loading_click_playing_and_ended(
    boot_run: BootRun, caplog: pytest.LogCaptureFixture
) -> None:
    """The status line says each stage, in order, and the last says how to play again."""
    with caplog.at_level(logging.INFO, logger='game.browser'):
        asyncio.run(boot_run.play())

    stages = [message for message in caplog.messages if message.startswith((TITLE, 'Loading'))]
    assert stages == [
        f'Loading {TITLE}...',
        f'{TITLE}: click to play',
        TITLE,
        f'{TITLE} ended. Reload the page to play again.',
    ]
    assert boot_run.page.document.body.children[0].textContent == stages[-1]


def test_the_game_is_built_from_the_configured_scene_and_ticks_follow_the_display(
    boot_run: BootRun,
) -> None:
    """The engine gets the config's scene class and argv; each tick is a frame's time in seconds."""
    asyncio.run(boot_run.play(frames=3))

    (engine,) = StandInGameEngine.created
    assert engine.game is boot_run.scene_class
    assert engine.argv_at_construction == ['testgame', '--log-level', 'warning']
    assert engine.tick_seconds == [0.016, 0.016, 0.016]


def test_the_engines_log_level_is_applied_to_the_page(boot_run: BootRun) -> None:
    """The engine parses --log-level when constructed: main sets the root logger to it."""
    asyncio.run(boot_run.play())

    assert logging.getLogger().level == logging.WARNING


def test_the_boot_runs_in_order_canvas_storage_engine_then_the_final_flush(
    boot_run: BootRun,
) -> None:
    """SDL gets the canvas, storage is mounted and loaded, then the game runs, then it flushes."""
    asyncio.run(boot_run.play())

    assert boot_run.events == [
        'canvas given to SDL',
        f'mount {boot_run.save_root}',
        'mount caches',
        'flush on page hide',
        'clear button on clear-saved-data',
        'engine built',
        'engine started',
        'engine ended',
        'flush',
    ]


def test_the_sprite_cache_is_off_in_the_page_unless_the_build_asks_for_it(
    boot_run: BootRun, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 9 / open question 3: the root is empty (no disk layer) before the caches mount.

    The Chrome measurement did not show the cache paying (docs/architecture/sprite_cache.md,
    "In the browser"), so a normal bundle runs as ``--sprite-cache ram`` whatever the page's folder.
    """
    monkeypatch.delenv('GLITCHYGAMES_SPRITE_CACHE_ROOT', raising=False)

    asyncio.run(boot_run.play())

    mounted_with = boot_run.storage.sprite_root_when_caches_were_mounted
    assert mounted_with is not None
    assert not mounted_with


def test_a_measurement_bundle_can_turn_the_sprite_cache_on(
    boot_run: BootRun, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``sprite_cache_in_the_browser`` in boot_config.json leaves the cache's root as it is."""
    monkeypatch.delenv('GLITCHYGAMES_SPRITE_CACHE_ROOT', raising=False)
    config_path = tmp_path / 'boot_config.json'
    config_path.write_text(
        json.dumps({**boot_run.config, 'sprite_cache_in_the_browser': True}), encoding='utf-8'
    )

    asyncio.run(boot_run.play())

    assert boot_run.storage.sprite_root_when_caches_were_mounted is None


def test_sdl_draws_on_the_pages_canvas_element(boot_run: BootRun) -> None:
    """The element given to SDL is the page's canvas."""
    asyncio.run(boot_run.play())

    assert boot_run.canvases == [boot_run.page.document.get_element_by_id('canvas')]


def test_a_page_without_the_clear_button_fails_naming_it_before_mounting_anything(
    mocker: MockerFixture, tmp_path: Path, process_state_restored: None
) -> None:
    """A page not made from browser/index.html has no button: a RuntimeError names it."""
    del process_state_restored
    run = BootRun(
        mocker=mocker,
        tmp_path=tmp_path,
        page=StandInPage(element_ids=('status', 'canvas', 'start-overlay')),
    )

    with pytest.raises(RuntimeError, match="no 'clear-saved-data' element"):
        asyncio.run(run.boot.main())

    assert run.storage.calls == []


def test_a_page_without_a_canvas_fails_naming_it_before_mounting_anything(
    mocker: MockerFixture, tmp_path: Path, process_state_restored: None
) -> None:
    """No canvas (JS null): a RuntimeError names it, and no storage was touched."""
    del process_state_restored
    run = BootRun(
        mocker=mocker, tmp_path=tmp_path, page=StandInPage(element_ids=('status', 'start-overlay'))
    )

    with pytest.raises(RuntimeError, match="no 'canvas' element"):
        asyncio.run(run.boot.main())

    assert run.storage.calls == []


def test_the_pages_clipboard_files_and_font_client_are_installed_for_the_game(
    boot_run: BootRun,
) -> None:
    """The engine's seams are the page's: clipboard, the player's files, the font client."""
    asyncio.run(boot_run.play())

    assert type(system_clipboard()).__name__ == 'StandInClipboard'
    assert installed_user_files() is not None
    assert boot_run.opened_directories == [boot_run.boot.OPENED_FILES_DIRECTORY]
    assert boot_run.font_client_configs == [boot_run.config]


def test_each_save_the_game_makes_writes_the_storage_back(
    boot_run: BootRun, tmp_path: Path
) -> None:
    """glitchygames.state announces a save: the page flushes in the background."""
    asyncio.run(boot_run.play())
    boot_run.storage.calls.clear()

    _notify_disk_save_changed(path=tmp_path / 'save.toml')

    assert boot_run.storage.calls == ['flush in background']


def animation_frame_proxy_releases(*, run: BootRun) -> list[int]:
    """Return how often each animation-frame callback proxy was destroyed.

    Returns:
        One count per such proxy (the start overlay's once-callable is another proxy).
    """
    return [
        proxy.destroy_count
        for proxy in run.page.proxies
        if getattr(proxy.function, '__name__', '') == '_on_animation_frame'
    ]


def test_the_animation_callback_is_released_when_the_game_ends(boot_run: BootRun) -> None:
    """Nothing the page started for the game outlives it: the frame callback proxy is destroyed."""
    asyncio.run(boot_run.play())

    assert animation_frame_proxy_releases(run=boot_run) == [1]


def test_the_masterhub_bridge_is_stopped_when_the_game_ends(boot_run: BootRun) -> None:
    """In Bitmappy, the bridge's heartbeat and listener are released at the end, once."""
    boot_run.bridge = StandInBootBridge()

    asyncio.run(boot_run.play())

    assert boot_run.bridge.stops == 1


def test_a_game_that_raises_still_releases_everything_and_flushes(boot_run: BootRun) -> None:
    """The game's error propagates; the callback is released, bridge stopped, storage flushed."""
    boot_run.bridge = StandInBootBridge()
    StandInGameEngine.ending = ValueError('the game broke')

    async def play_a_game_that_breaks() -> None:
        with pytest.raises(ValueError, match='the game broke'):
            await boot_run.play()

    asyncio.run(play_a_game_that_breaks())

    assert animation_frame_proxy_releases(run=boot_run) == [1]
    assert boot_run.bridge.stops == 1
    assert boot_run.storage.calls[-1] == 'flush'
