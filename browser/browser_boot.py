"""Start a GlitchyGames game in the browser: what browser/boot.py runs (``main``).

The page (browser/index.html, rendered by `python -m scripts.build_browser_bundle`) loads
Pyodide with GlitchyGames' own pygame-ce wheel (the fork's build:
plans/2026-10-23-game-host-and-browser-runner.md) and unpacks the engine and the game's member
packages (glitchygames.zip, then one archive per member package the game needs, as the bundle's
pyscript.toml lists them) into the working directory. ``main`` then:

1. gives SDL the page's canvas;
2. mounts IndexedDB-backed storage over ~/.local/share, where glitchygames.state keeps saves on
   this platform, and over the sound cache's and the font cache's roots
   (``browser_storage.mount_engine_caches``: both ~/.cache/glitchygames here, one mount), where
   compiled sounds and downloaded fonts are kept (and the sprite cache's, when a build turns it on:
   ``set_the_sprite_cache``, off in a normal bundle), so a later visit reads them instead of
   compiling or downloading again; loads what earlier visits stored, and flushes after every
   save (``observe_disk_save_changes``), after each burst of files any engine cache kind writes
   (``engine_cache_kinds.ENGINE_CACHE_KINDS``: sound, font, sprite) and when the
   page is hidden; enables the page's "Clear saved data" button
   (``browser_storage.install_clear_saved_data_button``: it empties those
   folders and reloads); installs the page's clipboard
   (browser_clipboard.py), the player's own files (browser_user_files.py: a file picker to
   open, downloads to save) and the font download client's installer (browser_font_client.py:
   the client's wheels, in the bundle, are installed only after the player presses Download);
   In a measurement build (``frame_probe`` in boot_config.json) it also installs the
   frame-phase probe (``install_frame_probe``);
3. waits for a click on the page (browsers start audio only after a user gesture);
4. runs the game with ``GameEngine.start_async``, one outer tick per animation frame: the game
   host's ``TickPacer`` runs a frame on every whole number of display ticks when the target
   period is that close (60 FPS: every tick at 60 Hz, every second at 120 Hz, so frames follow
   the display), and otherwise averages the target FPS (60 FPS on 144 Hz);
5. once the game has ended, however it ended (``run_until_the_game_ends``), releases what the
   page started for it: the animation-frame callback and, in Bitmappy, the MasterHUB bridge's
   heartbeat and message listener (``MasterHubBridge.stop``); then flushes the storage.

Page elements are looked up through ``browser_page.element_by_id``, which answers None for a
missing one (Pyodide hands JavaScript's null to Python as ``jsnull``, not None).

It runs only in the browser (it imports Pyodide's ``js`` and ``pyodide_js``), outside the package
and its desktop test suite. It is a module of its own, not boot.py's body, so ruff and both type
checkers read all of it: boot.py's one top-level ``await`` (PyScript's) is invalid syntax to them.
"""

import asyncio
import importlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

import browser_clipboard
import browser_font_client
import browser_storage
import browser_user_files
import js
import pyodide_js
from browser_page import element_by_id
from pyodide.ffi import create_once_callable, create_proxy

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from masterhub_bridge import MasterHubBridge
    from pyodide.ffi import JsProxy

LOG = logging.getLogger('game.browser')
BOOT_CONFIG_PATH = Path('boot_config.json')
SAVE_ROOT = Path.home() / '.local' / 'share'
# Where files the player opens through the file picker are copied
OPENED_FILES_DIRECTORY = Path.home() / 'opened'
# The engine's own format (GameEngine.initialize_arguments' basicConfig)
LOG_FORMAT = '%(name)s - %(levelname)s - %(message)s'


class BootConfig(TypedDict):
    """boot_config.json, as ``scripts.build_browser_bundle`` writes it (``boot_config``)."""

    game: str
    module: str
    scene_class: str
    title: str
    arguments: list[str]
    # browser/touch_controls.js reads it; None for no buttons
    touch_controls: object
    font_download_wheels: list[str]
    # Only a measurement build has it (scripts/measure_browser_frames.py)
    frame_probe: NotRequired[dict[str, Any]]
    # True leaves the sprite compile cache on in the page; only a measurement build has it
    # (scripts/measure_browser_sprite_cache.py), as the page runs without it by default
    sprite_cache_in_the_browser: NotRequired[bool]


class AnimationFrameTicks:
    """Outer ticks for the game host: one per requestAnimationFrame callback (one proxy)."""

    def __init__(self) -> None:
        """Make the callback proxy (kept for the whole run)."""
        self._pending: asyncio.Future[float] | None = None
        self._callback = create_proxy(self._on_animation_frame)

    def _on_animation_frame(self, timestamp_milliseconds: float) -> None:
        if self._pending is not None and not self._pending.done():
            self._pending.set_result(timestamp_milliseconds / 1000.0)

    async def wait_for_tick(self) -> float:
        """Wait for the next animation frame.

        Returns:
            Its timestamp in seconds (the browser's monotonic frame clock).

        """
        self._pending = asyncio.get_running_loop().create_future()
        js.window.requestAnimationFrame(self._callback)
        return await self._pending

    def destroy(self) -> None:
        """Release the callback proxy."""
        self._callback.destroy()


def set_status(text: str) -> None:
    """Show ``text`` in the page's status line (and the log)."""
    element = element_by_id(element_id='status')
    if element is not None:
        element.textContent = text
    LOG.info(text)


def required_element(*, element_id: str) -> JsProxy:
    """Return the page's element with this id, which index.html always has.

    Returns:
        The element.

    Raises:
        RuntimeError: When the page has none (a page not made from browser/index.html).

    """
    element = element_by_id(element_id=element_id)
    if element is None:
        message = f'The page has no {element_id!r} element (browser/index.html has one)'
        raise RuntimeError(message)
    return element


async def wait_for_click() -> None:
    """Show the start overlay and wait until the player clicks or presses a key on the page.

    A page without the overlay fails here (``required_element``'s RuntimeError names it).
    """
    overlay = required_element(element_id='start-overlay')
    clicked: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def start(_event: object) -> None:
        if not clicked.done():
            clicked.set_result(None)

    handler = create_once_callable(start)
    overlay.style.display = 'flex'
    overlay.addEventListener('click', handler, js.Object.fromEntries([['once', True]]))
    await clicked
    overlay.style.display = 'none'


def flush_soon(_path: Path) -> None:
    """Flush the save storage after a save (called by glitchygames.state; does not wait)."""
    browser_storage.flush_in_background()


def read_boot_config() -> BootConfig:
    """Read boot_config.json (written by `python -m scripts.build_browser_bundle`).

    Returns:
        The game, its module and scene class, title and command-line arguments.

    """
    config: BootConfig = json.loads(BOOT_CONFIG_PATH.read_text(encoding='utf-8'))
    return config


def install_masterhub_bridge() -> MasterHubBridge | None:
    """Register bitmappy's MasterHUB web-hub bridge, when this bundle ships it (bitmappy only).

    The bridge (masterhub_bridge.py) and bitmappy.masterhub ship only in the bitmappy bundle, so a
    missing ``masterhub_bridge`` module just means "not this game" and is skipped. Any other import
    error -- a real break inside the bridge or the seam -- propagates instead of being swallowed
    into a silent no-op (the failure mode that once hid a bug), and each path logs one line.

    Returns:
        The bridge, whose ``stop`` the caller runs once the game ends; None in other bundles.

    Raises:
        ModuleNotFoundError: If importing the bridge or the seam fails for any reason other than
            the bridge module simply not being shipped in this bundle.

    """
    try:
        import masterhub_bridge

        from bitmappy.masterhub import install_masterhub
    except ModuleNotFoundError as error:
        if error.name != 'masterhub_bridge':
            raise
        LOG.info('No MasterHUB bridge in this bundle; the hub mirror is off')
        return None
    bridge = masterhub_bridge.MasterHubBridge()
    install_masterhub(installer=bridge.install)
    LOG.info('MasterHUB bridge registered; the hub mirror is active')
    return bridge


def set_the_sprite_cache(*, config: BootConfig) -> None:
    """Run the page without the sprite compile cache unless the build asks for it.

    The Chrome measurement of the sprite compile cache plan (decision 9, open question 3) found
    the cache does not pay in the browser (docs/architecture/sprite_cache.md, "In the
    browser"), so the root is empty: no disk layer is made, and
    ``browser_storage.mount_engine_caches`` mounts and observes nothing for sprites. Only a
    measurement build (``sprite_cache_in_the_browser``) leaves it on. Called before the caches
    are mounted.
    """
    # Here, not at the top: the engine is imported once the page has its canvas (``main``)
    from glitchygames.sprites.disk_cache import SPRITE_CACHE_ROOT_VARIABLE

    if not config.get('sprite_cache_in_the_browser', False):
        os.environ[SPRITE_CACHE_ROOT_VARIABLE] = ''


def install_frame_probe(*, config: BootConfig) -> None:
    """Install the frame-phase probe when boot_config.json asks for one (a measurement build).

    Only ``python -m scripts.measure_browser_frames`` writes ``frame_probe`` (its settings) and
    copies ``frame_phase_probe.py`` beside this file; a normal bundle has neither, and this does
    nothing. The probe prints its report to the console (scripts/frame_phase_probe.py).
    """
    settings = config.get('frame_probe')
    if settings is None:
        return
    import frame_phase_probe

    frame_phase_probe.install_in_browser(settings=settings, emit=print)
    LOG.info('Frame-phase probe installed: %s', settings)


async def run_until_the_game_ends(
    *,
    title: str,
    run_game: Callable[[], Awaitable[None]],
    end_steps: Sequence[Callable[[], None]],
) -> None:
    """Run the game, say on the page that it ended, then run each end step once, in order.

    The end steps run however the game ends (it returns, exits, or raises: the error then
    propagates), so nothing the page started for the game outlives it. Each runs on its own: one
    that fails is logged and the rest still run.
    """
    try:
        await run_game()
        set_status(f'{title} ended. Reload the page to play again.')
    except SystemExit as exit_request:
        set_status(f'{title} ended (exit {exit_request.code}). Reload to play again.')
    finally:
        for end_step in end_steps:
            try:
                end_step()
            except Exception:
                # One failing step must not skip the rest or replace the game's own error
                LOG.exception('An end step failed: %r', end_step)


async def main() -> None:
    """Boot the configured game and run it until it ends."""
    # Standard output reaches only the browser console; PyScript shows anything written to
    # standard error on the page itself. The engine's own basicConfig then finds this handler
    # and does nothing, so the engine's --log-level is applied below, once it is parsed
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format=LOG_FORMAT)
    config = read_boot_config()
    set_status(f'Loading {config["title"]}...')

    pyodide_js.canvas.setCanvas2D(required_element(element_id='canvas'))
    clear_button = required_element(element_id='clear-saved-data')

    set_the_sprite_cache(config=config)
    storage_report = await browser_storage.mount_persistent_directory(str(SAVE_ROOT))
    LOG.info('Save storage: %s', storage_report)
    for cache_report in await browser_storage.mount_engine_caches():
        LOG.info('Cache storage (sounds, fonts): %s', cache_report)
    browser_storage.flush_on_page_hide()
    browser_storage.install_clear_saved_data_button(button=clear_button)

    # The engine parses its command line when it is constructed
    sys.argv = [config['game'], *config.get('arguments', [])]
    module = importlib.import_module(config['module'])
    game_class = getattr(module, config['scene_class'])

    from glitchygames.clipboard import install_clipboard
    from glitchygames.engine import GameEngine
    from glitchygames.state.manager import observe_disk_save_changes
    from glitchygames.user_files import install_user_files

    observe_disk_save_changes(observer=flush_soon)
    install_clipboard(clipboard=browser_clipboard.BrowserClipboard())
    install_user_files(
        user_files=browser_user_files.BrowserUserFiles(directory=OPENED_FILES_DIRECTORY)
    )
    browser_font_client.install_from_boot_config(config=config)
    # bitmappy's hub mirror (None in bundles without the bridge); stopped when the game ends
    masterhub_bridge = install_masterhub_bridge()
    install_frame_probe(config=config)  # a measurement build's probe (nothing otherwise)

    set_status(f'{config["title"]}: click to play')
    await wait_for_click()
    set_status(config['title'])

    ticks = AnimationFrameTicks()

    async def run_game() -> None:
        engine = GameEngine(game=game_class)
        # The engine's own options (C8), not GameEngine.OPTIONS, the current game's view
        logging.getLogger().setLevel(engine.options['log_level'].upper())
        await engine.start_async(wait_for_tick=ticks.wait_for_tick)

    end_steps = [ticks.destroy]
    if masterhub_bridge is not None:
        end_steps.append(masterhub_bridge.stop)
    try:
        await run_until_the_game_ends(title=config['title'], run_game=run_game, end_steps=end_steps)
    finally:
        await browser_storage.flush()
