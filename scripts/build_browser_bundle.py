r"""Build (and optionally serve) a browser version of one GlitchyGames game.

The site runs on PyScript (Pyodide 314, Python 3.14) with GlitchyGames' own pygame-ce wheel,
built from the ``third_party/pygame-ce`` submodule (our fork, branch ``glitchygames-wasm``:
pygame-ce 2.5.8 plus its WebAssembly fixes).
Design: plans/2026-10-23-game-host-and-browser-runner.md.

It writes, into the output directory:

  index.html          browser/index.html for the game (the canvas, a click-to-play overlay)
  boot.py             browser/boot.py, which awaits browser_boot.py's main: that starts the
                      game with GameEngine.start_async
  browser_*.py        the page's services for the engine (browser/): the bootstrap
                      (browser_boot.py), the page's element lookups (browser_page.py),
                      background work whose failures are logged (browser_tasks.py),
                      IndexedDB-backed saves,
                      the clipboard, the player's own files (a file picker, downloads), and
                      the font download client's installer
  touch_controls.js   on-screen buttons on touch devices (the layout in boot_config.json)
  boot_config.json    which game to start, and its command-line arguments
  <package>.zip       a member game's own package (mr_muncher.zip), unpacked beside the engine's;
                      a member's first package also holds the member's package metadata
                      (``<distribution>-<version>.dist-info``: its name, version and console
                      scripts), so a game is found by its command as an installed one is
  glitchygames.zip    the engine package, without what only desktop tools use (the API server
                      and its services, test helpers, project templates, the large PNG assets,
                      and Bitmappy unless the build is Bitmappy itself); unpacked by PyScript
                      into Python's working directory
  wheels/             the pygame-ce wheel, and the font download client's wheels (httpx2,
                      httpx2-jsfetch, idna: uv.lock's own wheels, checked against its hashes),
                      which the page installs only after the player presses Download
                      (browser/browser_font_client.py); boot_config.json names them
  pyscript.toml       packages (our wheel, numpy, pydantic, tomlkit) and the engine archive
  pyscript/           PyScript's own core (core.js, core.css and the chunks it loads), the pinned
                      release's files checked against their SHA-256 (``PYSCRIPT_FILES``), with its
                      Apache-2.0 licence (pyscript/LICENSE): a page loads nothing from pyscript.net

The wheel is reused when ``dist-pyodide/build-info.json`` in the submodule says it was built
from the submodule's current commit with no uncommitted changes; otherwise it is built with the
submodule's ``buildconfig/glitchygames/build_pyodide_wheel.sh`` (about 2 GB of toolchain, cached
under ~/.cache/glitchygames-pyodide-build; the first build takes several minutes). The client
wheels are fetched from uv.lock's URLs the first time and kept, checked, in that cache's
``download-client-wheels`` folder (``fetched_download_client_wheels``); PyScript's files are
fetched from the release's offline bundle once and kept, checked, in its ``pyscript`` folder
(``fetched_pyscript_files``). Pyodide itself and its packages still come from cdn.jsdelivr.net
when a page runs. Without
``--wheel``, a submodule not checked out yet (``git worktree add`` leaves it empty) is checked
out first, at the commit the repository records (``check_out_submodule``).

``all`` builds every game into one site (default build/browser/site): a directory per game
and an index.html linking them, which ``nox -s docs-deploy`` publishes with the docs as play/
(scripts/mkdocs_hooks.py).

It imports ``scripts.*`` and runs as ``python -m scripts.build_browser_bundle`` from the
repository root.

Usage:
    uv run python -m scripts.build_browser_bundle paddleslap --serve
    uv run python -m scripts.build_browser_bundle all --serve
    uv run python -m scripts.build_browser_bundle mr-muncher --output build/browser/mr-muncher \\
        -- --target-fps 30
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import functools
import hashlib
import html
import importlib.metadata
import io
import json
import re
import shutil
import string
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs the submodule's build script
import sys
import tomllib
import webbrowser
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, override

import httpx2
from pydantic import BaseModel, ConfigDict

from scripts.git_checkout import files_not_ignored, run_git
from scripts.workspace_packages import workspace_members

if TYPE_CHECKING:
    from collections.abc import Sequence

REPOSITORY_DIRECTORY = Path(__file__).resolve().parent.parent
PACKAGE_DIRECTORY = REPOSITORY_DIRECTORY / 'src' / 'glitchygames'
BROWSER_DIRECTORY = REPOSITORY_DIRECTORY / 'browser'
PYGAME_CE_DIRECTORY = REPOSITORY_DIRECTORY / 'third_party' / 'pygame-ce'
WHEEL_BUILD_SCRIPT = Path('buildconfig') / 'glitchygames' / 'build_pyodide_wheel.sh'
WHEEL_OUTPUT_DIRECTORY_NAME = 'dist-pyodide'

# The PyScript release whose pinned Pyodide (314.0.3) our wheel is built for: change both together
PYSCRIPT_RELEASE = '2026.7.3'
# Where the release's own offline bundle is: PyScript's files and Pyodide, one zip. Every page
# serves the files below from its own folder, because pyscript.net's CDN failed CI's browser load
# check twice on 2026-12-28 (jobs 9214, 9217: a certificate error, then a closed connection)
PYSCRIPT_OFFLINE_URL = (
    'https://github.com/pyscript/pyscript/releases/download/'
    f'{PYSCRIPT_RELEASE}/offline_{PYSCRIPT_RELEASE}.zip'
)
# The folder in that zip holding PyScript's own files
PYSCRIPT_OFFLINE_FOLDER = 'offline/pyscript/'
# Every script and style file of the release (not its source maps, Pyodide or MicroPython: the
# page asks cdn.jsdelivr.net for Pyodide), each with its SHA-256: a file with other bytes is
# refused. Checked identical to the files pyscript.net served for 2026.7.3 on 2026-12-28. Change
# these with PYSCRIPT_RELEASE and PYODIDE_PACKAGES' Pyodide, together
PYSCRIPT_FILES = {
    'codemirror_commands-7WzQPAvy.js': (
        '1f7072baf2a2266fcc85efe990f33536ef89bdf138f90b731a9ae669a7b1ece3'
    ),
    'codemirror_lang-python-0Uzjxlfw.js': (
        '2d5c6975c8f5b5dcec10ce36607fdd895d352181e472cfba7866c48071c5993e'
    ),
    'codemirror_language-hp5FIdgW.js': (
        '773e4f72ac79ac80620529251dc02e3f8767165dda1d3271da4096c50d792070'
    ),
    'codemirror_state-bz5DyDhY.js': (
        '4f0a379a7e508fb4209b233cf8c6c88eb019b3da106a7033cbbab7676babe71e'
    ),
    'codemirror_view-B9awT57h.js': (
        '53822e203369582cab3bbf4d32771250e2570713c989004a23e1dcdcc91455b0'
    ),
    'codemirror-DEwTncU0.js': ('a5c8c15190535e58bc9b385e7d82f844ed439d28e9d152e55dd2e7d2c8222521'),
    'core-7nKZylPm.js': ('7bb1561bb740ef233e7045394ff9d3cb72a4a94f5a1a46a0fb8c6c8bcd50482f'),
    'core.js': ('9a8ed9c4af77fb19c706840a333f18e8ff3149d39813c43df328918fdad6f8a6'),
    'deprecations-manager-UP6tbwFz.js': (
        'd7ce34ecf05cfa3c1e8159172f4466eccc6f47bc2cbe7b216dcda19628007658'
    ),
    'donkey-e7O5G-23.js': ('6684b97aa9eb8dbcbcf1b69820be44d3a43d16cd716f6b937d33d01bbed08236'),
    'error-rn9rvhrW.js': ('343dec67fe0aea9e750a69c6be9d3edeb1c2f13bcb20e04b644156464b874552'),
    'index-Cy6nW9Aw.js': ('017a8b199ae5455c1d09e25b63f882c100134ae9d48f24dcfe39fb85a48531a3'),
    'mpy-BC-zLHrK.js': ('3475038aa475f4b635903a23de7c52be61fc76104e723f885c3e521fe5c6acc1'),
    'py-BEbxXN1X.js': ('49f7ebddc9e1b4c7a8be730127c2ab64a0b6113ed204213bd07b6fa858699cd2'),
    'py-editor-CkR6M58-.js': ('fc24c29ec51c9b392161ee872e4dac974c73baf2b25b8c81a44a0528b9d48996'),
    'py-game-Db5sMM1q.js': ('8963c2ee83840de2e2e8336da612223847d66fc240783ff9e477465a8e3d1d5c'),
    'py-terminal-DywECqks.js': ('300357ced7ca6dfeabf68a6c243a2e3a864c6d9a35758345b1e265aaaf9ec3f1'),
    'pyodide_graph-Ci-wK1d9.js': (
        '8a4b93ea9881d1e308596f8ae1717e190d79c37473048eb2e1cfe9e0ae793a0d'
    ),
    'service-worker.js': ('01ba4719c80b6fe911b091a7c05124b64eeece964e09c058ef8f9805daca546b'),
    'storage.js': ('ae1eb3b432f0903bb7bc9e42ceac1bb6e69dd7a65589f243a00c0f56bb8e9b0b'),
    'toml-Blg7Izee.js': ('6b8f6e0f3e142c82eaa322c2a90fec1b6ee4e2002ab4354f4e30d13128a6b950'),
    'toml-V4Savzlc.js': ('b8ddc7914a2d7b2e502ca841a5b92fdb9fc9a565bbd762cd3e0f32c60629178e'),
    'xterm_addon-fit-43qXDVCl.js': (
        '95629434adf6e1f7e78b271a85c8f4c46f48a2a0f12ef8bd1e0813e4fc5b687e'
    ),
    'xterm_addon-web-links-DVH-i-UR.js': (
        '8e49fe91f873fd921a020f94067998f3dc83c32c7d440209a51bf9190c1cc634'
    ),
    'xterm-Bdboj2r8.js': ('ff7b2d62466aa5b8f4d359f9ce73319554832a93b0591e94542fdb8fcb9e70aa'),
    'xterm-readline-BeF1Cf97.js': (
        '3d2d162e67e49173032e38bbeda95926250832a63d5023565fec33adb17c469f'
    ),
    'zip-DQom9hVx.js': ('1c66afa9c78e7001eb5a429ff672652df8f0b7eed3c1d76bfd0cc1cf6adff209'),
    'core.css': ('4a3d70ab34376a646ccfc1216cd79b9c31e80bc3816e2496d2d4d0136e811165'),
    'xterm.css': ('ccb44f3d091228247bfa4e82547eb60cd8e2186eaf85ae5a77031f4e826c8ba2'),
}
# The folder of a bundle holding them, which index.html names
PYSCRIPT_BUNDLE_FOLDER = 'pyscript'
# Apache-2.0, the release's licence (the tag's LICENSE file, unchanged): copied beside the files
PYSCRIPT_LICENSE_PATH = Path(__file__).resolve().parent.parent / 'browser' / 'PYSCRIPT-LICENSE.txt'
PYSCRIPT_CACHE = Path.home() / '.cache' / 'glitchygames-pyodide-build' / 'pyscript'
# Pyodide packages the engine imports (numpy for surfarray and the synth, pydantic, tomlkit)
PYODIDE_PACKAGES = ('numpy', 'pydantic', 'tomlkit')
# The font download client (Task 17 of plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md):
# httpx2 and what it needs under Emscripten, httpx2-jsfetch (the page's fetch as its transport)
# and idna. Their uv.lock wheels ship in the bundle; the page installs them only after the
# player presses Download (fix round 1: no third-party request when the page loads)
FONT_DOWNLOAD_PACKAGES = ('httpx2', 'httpx2-jsfetch', 'idna')
LOCK_FILE = REPOSITORY_DIRECTORY / 'uv.lock'
# The only wheels a page installs from its bundle: pure Python, for any Python 3
PURE_PYTHON_WHEEL_SUFFIX = '-py3-none-any.whl'
DOWNLOAD_CLIENT_WHEEL_CACHE = (
    Path.home() / '.cache' / 'glitchygames-pyodide-build' / ('download-client-wheels')
)
WHEEL_FETCH_TIMEOUT_SECONDS = 60.0

# The game argument that builds every game into one site
ALL_GAMES = 'all'

# browser/boot.py's own modules, served next to it (pyscript.toml's [files])
BROWSER_MODULES = (
    # What boot.py runs: the whole bootstrap (boot.py itself only awaits its main)
    'browser_boot.py',
    # The page's element lookups (JS null as None), which browser_boot.py and a game's own page
    # modules (masterhub_bridge.py) import
    'browser_page.py',
    # Work started without waiting for it, kept and its failure logged: browser_storage.py and
    # browser_user_files.py import it
    'browser_tasks.py',
    'browser_storage.py',
    'browser_clipboard.py',
    'browser_user_files.py',
    'browser_font_client.py',
)
# The page's own scripts, served next to it (index.html loads them)
BROWSER_PAGE_SCRIPTS = ('touch_controls.js',)

# Engine subpackages no game imports: desktop tools only (checked: nothing outside them refers
# to them). Bitmappy is a workspace member now, shipped as its own bitmappy.zip
EXCLUDED_SUBPACKAGES = frozenset({'api', 'services', 'testing', 'templates'})
# glitchygames/assets PNGs are the window icon (1 MB)
EXCLUDED_ASSET_SUFFIXES = frozenset({'.png'})
# The stamp ``all`` writes into the games site: the commit it was built from and its games. The
# docs (scripts/mkdocs_hooks.py, whose SITE_STAMP_NAME a test holds equal) publish a site only
# when it is the deploying commit's
SITE_STAMP_NAME = 'site_build.json'
# Every archive member gets this timestamp, so the same sources make the same archive
ARCHIVE_TIMESTAMP = (2026, 1, 1, 0, 0, 0)

# Every page's tab icon, inline (an SVG data URL), so no page asks for a /favicon.ico the bundle
# does not have (a 404 on each load). No "$": it is substituted into the page template
TAB_ICON_LINK = (
    '<link rel="icon" href="data:image/svg+xml,'
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'>"
    "<rect width='16' height='16' rx='3' fill='%23000'/>"
    "<text x='8' y='12.5' font-size='12' font-family='monospace' font-weight='bold' "
    "text-anchor='middle' fill='%239cf'>G</text></svg>\">"
)


class PageColors(BaseModel):
    """One of the docs site's color schemes, as Material's CSS draws it, for a page of ours.

    Attributes:
        scheme: Material's scheme name (``data-md-color-scheme``): ``default`` or ``slate``.
        primary: The primary color zensical.yml names for the scheme.
        background: The page background (Material's ``--md-default-bg-color``).
        text: The body text (``--md-default-fg-color``).
        link: Links (``--md-typeset-a-color``).
        header_background: The header bar (``--md-primary-fg-color``).
        header_text: The header bar's text (``--md-primary-bg-color``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    scheme: str
    primary: str
    background: str
    text: str
    link: str
    header_background: str
    header_text: str


# The docs site's palette (zensical.yml's theme.palette: light, then dark, both indigo), with the
# colors Material 9's palette.css and main.css give it (its hue is 225deg), so play/ looks like
# the docs. tests/test_workspace_config.py fails when zensical.yml's palette changes
DOCS_COLOR_SCHEMES = (
    PageColors(
        scheme='default',
        primary='indigo',
        background='#fff',
        text='#000000de',
        link='#4051b5',
        header_background='#4051b5',
        header_text='#fff',
    ),
    PageColors(
        scheme='slate',
        primary='indigo',
        background='hsl(225deg 15% 14%)',
        text='hsl(225deg 15% 90% / 82%)',
        link='#5488e8',
        header_background='#4051b5',
        header_text='#fff',
    ),
)
# How far up the docs site's root (Material's scope) is from each of our pages: play/ and
# play/<game>/. Served alone (a local build) the page is at the root, and "../" there is the root
SITE_INDEX_DOCS_ROOT = '../'
GAME_PAGE_DOCS_ROOT = '../../'
# The docs' address (zensical.yml's site_url, which a test holds equal), for the index's link to
# them: the index is served under the docs (play/) and on play.glitchy.games (/games/), where
# "../" is the website's home page, not the docs
DOCS_SITE_URL = 'https://terrysimons.github.io/glitchygames/'


def saved_scheme_script(*, docs_root: str) -> str:
    """Return a script applying the light/dark scheme the reader picked on the docs site.

    Material keeps the choice in localStorage under its scope's path plus ".__palette", as
    {"index": ..., "color": {"scheme": ...}}, and marks its pages with ``data-md-color-scheme``;
    the script sets the same attribute, which the color rules (``docs_color_styles``) read.

    Args:
        docs_root: The docs site's root, relative to the page.

    Returns:
        The ``<script>`` element, indented for the page's ``<head>``.

    """
    return (
        '  <script>\n'
        '    try {\n'
        f"      const key = new URL('{docs_root}', location).pathname + '.__palette';\n"
        '      const saved = JSON.parse(localStorage.getItem(key));\n'
        '      if (saved && saved.color && saved.color.scheme) {\n'
        '        const root = document.documentElement;\n'
        "        root.setAttribute('data-md-color-scheme', saved.color.scheme);\n"
        '      }\n'
        '    } catch (error) {\n'
        '      // No storage (a private window, blocked site data): the system setting decides\n'
        '    }\n'
        '  </script>\n'
    )


def page_color_rule(*, selector: str, colors: PageColors) -> str:
    """Return a CSS rule setting the page's color variables to one scheme's colors."""
    color_scheme = 'dark' if colors.scheme == 'slate' else 'light'
    return (
        f'    {selector} {{ color-scheme: {color_scheme};\n'
        f'      --page-background: {colors.background}; --page-text: {colors.text};\n'
        f'      --page-link: {colors.link};\n'
        f'      --page-header-background: {colors.header_background};\n'
        f'      --page-header-text: {colors.header_text}; }}\n'
    )


def docs_color_styles() -> str:
    """Return the CSS rules giving a page the docs site's colors as ``--page-*`` variables.

    Light unless the system asks for dark; a scheme picked on the docs site (the attribute
    ``saved_scheme_script`` sets) wins over both.

    Returns:
        The rules, indented for the page's ``<style>``.

    """
    light, dark = DOCS_COLOR_SCHEMES
    light_picked = f':root[data-md-color-scheme={light.scheme}]'
    dark_picked = f':root[data-md-color-scheme={dark.scheme}]'
    dark_by_system = f':root:not({light_picked.removeprefix(":root")})'
    return (
        page_color_rule(selector=f':root, {light_picked}', colors=light)
        + '    @media (prefers-color-scheme: dark) {\n'
        + page_color_rule(selector=dark_by_system, colors=dark)
        + '    }\n'
        + page_color_rule(selector=dark_picked, colors=dark)
    )


DEFAULT_PORT = 8000
# Without --port, the ports tried after DEFAULT_PORT is taken (another local server)
FALLBACK_PORT_COUNT = 20
DESCRIPTION = 'Build (and optionally serve) a browser version of one GlitchyGames game.'


def report(message: str) -> None:
    """Write one line to standard output."""
    sys.stdout.write(message + '\n')
    # Shown at once even when piped (the serving process runs until it is stopped)
    sys.stdout.flush()


# The play/ index's sections, in page order; each lists its entries by title (the owner,
# 2026-10-28: sorted alphabetically, Bitmappy below the games in its own "Tools" section)
SECTION_GAMES = 'Games'
SECTION_TOOLS = 'Tools'
INDEX_SECTIONS = (SECTION_GAMES, SECTION_TOOLS)


@dataclasses.dataclass(frozen=True)
class GameSpecification:
    """One game the browser build can start.

    Attributes:
        module: The module holding the game's first scene class.
        scene_class: The scene class GameEngine is constructed with.
        title: The page title.
        member_packages: The import packages of the workspace members holding the game's code,
            the ones depended on first. A game in one package names it (``('mr_muncher',)``);
            a project of layered packages names every one it starts, the shared core first
            (Brave Adventurer's launcher: ``('brave_adventurer_core', 'brave_adventurer',
            'brave_adventurer_papyrus', 'brave_adventurer_modes')``). The bundle ships each as
            ``<package>.zip``, apart from the engine's archive. Empty for a game inside the
            engine package.
        section: The play/ index's section listing it (``SECTION_GAMES`` or ``SECTION_TOOLS``).
        browser_modules: Page-side modules this game needs served beside it (and listed in
            pyscript.toml's ``[files]``), on top of the engine's own ``BROWSER_MODULES``. Each is
            a file in ``browser/`` that only this game's page loads -- bitmappy's
            ``masterhub_bridge.py`` (the MasterHUB web-hub bridge), say -- so other games' bundles
            never ship it. Empty for a game that needs only the engine's page modules.
        first_visit_loader_screens: The font loader's screens a player's first visit shows
            before the game's first frame, in order (scripts/frame_phase_probe.py
            ``LOADER_SCREENS``): the download prompt for a game declaring a face the bundle does
            not hold. Empty for a game whose faces are all bundled. The load check
            (scripts/check_browser_games_load.py) fails on any other list, so a new first-visit
            prompt is a decision, not a surprise.

    """

    module: str
    scene_class: str
    title: str
    member_packages: tuple[str, ...] = ()
    section: str = SECTION_GAMES
    browser_modules: tuple[str, ...] = ()
    first_visit_loader_screens: tuple[str, ...] = ()


# The keys a touch button can press, by DOM KeyboardEvent.code: the event's key, its legacy
# keyCode (Emscripten passes keyCode and code to SDL, which maps code to the scancode the games
# bind) and the name shown under the button ('' for an arrow, whose label is the arrow)
TOUCH_KEYS: dict[str, tuple[str, int, str]] = {
    'ArrowUp': ('ArrowUp', 38, ''),
    'ArrowDown': ('ArrowDown', 40, ''),
    'ArrowLeft': ('ArrowLeft', 37, ''),
    'ArrowRight': ('ArrowRight', 39, ''),
    'Space': (' ', 32, 'Space'),
    'Escape': ('Escape', 27, 'Esc'),
    'KeyW': ('w', 87, 'W'),
    'KeyS': ('s', 83, 'S'),
    'KeyP': ('p', 80, 'P'),
    'Enter': ('Enter', 13, 'Enter'),
    'ShiftLeft': ('Shift', 16, 'Shift'),
    'KeyJ': ('j', 74, 'J'),
    'KeyK': ('k', 75, 'K'),
}


@dataclasses.dataclass(frozen=True)
class TouchButton:
    """One on-screen button: held, it holds its key down.

    Attributes:
        label: What it does ('Jump'), or an arrow.
        code: The key it presses (a ``TOUCH_KEYS`` code).

    """

    label: str
    code: str


# Rows of buttons, top to bottom; None leaves a gap (a D-pad's corners)
type TouchRows = tuple[tuple[TouchButton | None, ...], ...]


@dataclasses.dataclass(frozen=True)
class TouchLayout:
    """A game's touch controls: a cluster for each thumb, and one between them.

    Attributes:
        left: Usually movement.
        center: Pause and the like.
        right: Usually actions.

    """

    left: TouchRows = ()
    center: TouchRows = ()
    right: TouchRows = ()


UP = TouchButton('▲', 'ArrowUp')
DOWN = TouchButton('▼', 'ArrowDown')
LEFT = TouchButton('◀', 'ArrowLeft')
RIGHT = TouchButton('▶', 'ArrowRight')
# The shared pause and game-over screens resume or restart with Space and quit with Esc, so a
# button names its key as well as its action: their "Press SPACE" prompts then point at it
JUMP = TouchButton('Jump', 'Space')
# Every game's own pause is P, never Esc: the pause screen quits on Esc
PAUSE = TouchButton('Pause', 'KeyP')

# Each game's touch controls (keys from its action maps; checked by
# tests/test_browser_touch_controls.py). Bitmappy has none: the editor needs a pointer and a
# keyboard
TOUCH_LAYOUTS: dict[str, TouchLayout] = {
    # Two players on one phone, a thumb each: W/S and the arrows
    'paddleslap': TouchLayout(
        left=((TouchButton('▲', 'KeyW'),), (TouchButton('▼', 'KeyS'),)),
        center=((TouchButton('Pause', 'Space'),),),
        right=((UP,), (DOWN,)),
    ),
    # Both games, and the title screen choosing between them: the arrows choose a game there,
    # Jump (Space) starts it and Pause (P) does nothing
    'brave-adventurer': TouchLayout(left=((LEFT, RIGHT),), center=((PAUSE,),), right=((JUMP,),)),
    'clockwork-keep': TouchLayout(
        left=((LEFT, RIGHT),),
        center=((PAUSE,),),
        right=((TouchButton('Use', 'KeyW'), JUMP), (TouchButton('Run', 'ShiftLeft'),)),
    ),
    'mr-muncher': TouchLayout(
        left=((None, UP, None), (LEFT, None, RIGHT), (None, DOWN, None)),
        center=((PAUSE,),),
        right=((TouchButton('Start', 'Space'),),),
    ),
    # Start (Enter) joins a player and begins; P pauses (Space and Esc belong to the pause screen).
    # In the neighborhood the arrows walk (four ways: a button presses one key), Fire holds J and
    # Switch (K) swaps the weapon (feature plan 8)
    'zombies-aint-my-neighbors': TouchLayout(
        left=((None, UP, None), (LEFT, None, RIGHT), (None, DOWN, None)),
        center=((TouchButton('Pause', 'KeyP'),),),
        right=(
            (TouchButton('Start', 'Enter'),),
            (TouchButton('Fire', 'KeyJ'),),
            (TouchButton('Switch', 'KeyK'),),
        ),
    ),
}


def touch_controls_config(
    *, layout: TouchLayout
) -> dict[str, list[list[dict[str, object] | None]]]:
    """Return a layout as boot_config.json holds it: each button with its key's event fields.

    Returns:
        The clusters (left, center, right), each a list of rows of buttons or None (a gap).

    """

    def button_config(button: TouchButton | None) -> dict[str, object] | None:
        if button is None:
            return None
        key, key_code, key_name = TOUCH_KEYS[button.code]
        return {
            'label': button.label,
            'key_name': key_name,
            'code': button.code,
            'key': key,
            'key_code': key_code,
        }

    return {
        cluster: [[button_config(button) for button in row] for row in rows]
        for cluster, rows in (
            ('left', layout.left),
            ('center', layout.center),
            ('right', layout.right),
        )
    }


GAMES: dict[str, GameSpecification] = {
    'paddleslap': GameSpecification(
        module='paddleslap',
        scene_class='Game',
        title='Paddle Slap',
        member_packages=('paddleslap',),
    ),
    # Both Brave Adventurer games, Classic (drawn in code) and Papyrus (sprite-sheet art), from
    # the launcher's title screen: its four packages, the shared core first and the launcher last
    'brave-adventurer': GameSpecification(
        module='brave_adventurer_modes.title',
        scene_class='TitleScene',
        title='Brave Adventurer',
        member_packages=(
            'brave_adventurer_core',
            'brave_adventurer',
            'brave_adventurer_papyrus',
            'brave_adventurer_modes',
        ),
        # Its face, Tiny5, comes from a CDN, not the bundle: a first visit asks to download it
        first_visit_loader_screens=('download_answer',),
    ),
    'clockwork-keep': GameSpecification(
        module='clockwork_keep.game',
        scene_class='ClockworkKeepScene',
        title='Clockwork Keep',
        member_packages=('clockwork_keep',),
    ),
    'mr-muncher': GameSpecification(
        module='mr_muncher.game',
        scene_class='MrMuncherScene',
        title='Mr. Muncher',
        member_packages=('mr_muncher',),
    ),
    'drawing-fire': GameSpecification(
        module='drawing_fire.game',
        scene_class='DrawingFireScene',
        title='Drawing Fire',
        member_packages=('drawing_fire',),
    ),
    'zombies-aint-my-neighbors': GameSpecification(
        module='zombies_aint_my_neighbors.title',
        scene_class='TitleScene',
        title="Zombies Ain't My Neighbors",
        member_packages=('zombies_aint_my_neighbors',),
    ),
    # The pixel-art editor: its AI sprite generation is off in browser builds (Lucid
    # Circuit's feature flag is unavailable there: glitchygames/feature_flags.py)
    'bitmappy': GameSpecification(
        module='bitmappy.editor',
        scene_class='BitmapEditorScene',
        title='Bitmappy',
        member_packages=('bitmappy',),
        section=SECTION_TOOLS,
        browser_modules=('masterhub_bridge.py',),  # the MasterHUB web-hub bridge (bitmappy only)
    ),
}


def is_bundled(
    *, relative_path: Path, excluded_subpackages: frozenset[str] = EXCLUDED_SUBPACKAGES
) -> bool:
    """Return whether a file of the package (relative to it) belongs in the browser bundle.

    Returns:
        False for byte code, the excluded subpackages and the large assets.

    """
    parts = relative_path.parts
    if '__pycache__' in parts or relative_path.suffix == '.pyc':
        return False
    if parts[0] in excluded_subpackages:
        return False
    return not (parts[0] == 'assets' and relative_path.suffix in EXCLUDED_ASSET_SUFFIXES)


def bundled_package_files(
    *, package_directory: Path, excluded_subpackages: frozenset[str] = EXCLUDED_SUBPACKAGES
) -> list[Path]:
    """Return the package's files that go into the bundle, relative to it, sorted.

    Files git ignores (macOS Finder's ``.DS_Store``) never ship; tracked files and new files not
    yet added do. Bundles are built from a checkout, so a directory outside one raises
    ``NotAGitCheckoutError``.

    Returns:
        The files.

    """
    return sorted(
        relative_path
        for relative_path in files_not_ignored(directory=package_directory)
        if (package_directory / relative_path).is_file()
        and is_bundled(relative_path=relative_path, excluded_subpackages=excluded_subpackages)
    )


class DistributionMetadata(BaseModel):
    """The package metadata an unpacked package carries, as its installed wheel's would.

    Attributes:
        name: The distribution's name (``zombies-aint-my-neighbors``).
        version: Its version.
        console_scripts: Its console scripts, each name to its entry point
            (``zombies_aint_my_neighbors:main``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    version: str
    console_scripts: dict[str, str] = {}


def metadata_files(*, distribution: DistributionMetadata) -> list[tuple[str, bytes]]:
    """Return a distribution's ``.dist-info`` files, as archive members, as a wheel names them.

    ``importlib.metadata`` reads them where the archive is unpacked: METADATA gives the name and
    version (a replay compares the engine's with the recording's), and entry_points.txt the
    console scripts (an inner game finds the game it replays by its command,
    ``glitchygames.replay.tools.children.game_entry_point``).

    Returns:
        Each file's archive name and contents: METADATA, then entry_points.txt when the
        distribution has console scripts.

    """
    # The wheel's escaping of a name and version in its .dist-info directory (PEP 427)
    directory = (
        f'{re.sub(r"[-_.]+", "_", distribution.name)}-'
        f'{distribution.version.replace("-", "_")}.dist-info'
    )
    metadata = (
        f'Metadata-Version: 2.1\nName: {distribution.name}\nVersion: {distribution.version}\n'
    )
    files = [(f'{directory}/METADATA', metadata.encode('utf-8'))]
    if distribution.console_scripts:
        scripts = ''.join(
            f'{name} = {value}\n' for name, value in sorted(distribution.console_scripts.items())
        )
        files.append((
            f'{directory}/entry_points.txt',
            f'[console_scripts]\n{scripts}'.encode(),
        ))
    return files


def write_engine_archive(
    *,
    package_directory: Path,
    archive_path: Path,
    excluded_subpackages: frozenset[str] = EXCLUDED_SUBPACKAGES,
    distribution: DistributionMetadata | None = None,
) -> int:
    """Zip a package's bundled files (the engine's or a member game's) with fixed timestamps.

    Entries are named after ``package_directory`` (``glitchygames/...``, ``mr_muncher/...``).

    With ``distribution``, the archive also holds that distribution's package metadata
    (``metadata_files``): the package is unpacked, not installed, and ``importlib.metadata``
    finds its version and console scripts there.

    Returns:
        How many package files were archived.

    """
    files = bundled_package_files(
        package_directory=package_directory, excluded_subpackages=excluded_subpackages
    )
    members = [
        (
            (Path(package_directory.name) / relative_path).as_posix(),
            (package_directory / relative_path).read_bytes(),
        )
        for relative_path in files
    ]
    if distribution is not None:
        members.extend(metadata_files(distribution=distribution))
    with zipfile.ZipFile(archive_path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, contents in members:
            member = zipfile.ZipInfo(filename=name, date_time=ARCHIVE_TIMESTAMP)
            member.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(member, contents)
    return len(files)


def installed_engine_version() -> str | None:
    """Return the version of the glitchygames package this script runs with.

    Returns:
        The version, or None when the package metadata is not installed.

    """
    try:
        return importlib.metadata.version('glitchygames')
    except importlib.metadata.PackageNotFoundError:
        return None


def engine_distribution() -> DistributionMetadata | None:
    """Return the engine's package metadata for its archive: its name and installed version.

    Returns:
        The metadata, or None when the engine's package metadata is not installed.

    """
    version = installed_engine_version()
    if version is None:
        return None
    return DistributionMetadata(name='glitchygames', version=version)


def member_distribution(*, import_package: str) -> DistributionMetadata | None:
    """Return a member's package metadata, from its pyproject.toml, for its first package.

    A member's metadata goes in one archive, its first import package's (Brave Adventurer's
    ``brave_adventurer_core``), as its wheel holds one ``.dist-info`` for all its packages.

    Args:
        import_package: The package being archived (``zombies_aint_my_neighbors``).

    Returns:
        The member's name, version and console scripts (``[project.scripts]``), or None when
        the package is not its member's first.

    Raises:
        TypeError: If the member's pyproject.toml has no ``[project] version`` string.

    """
    for member in workspace_members(project_root=REPOSITORY_DIRECTORY):
        if member.import_packages[0] != import_package:
            continue
        with (member.directory / 'pyproject.toml').open('rb') as pyproject_file:
            project = tomllib.load(pyproject_file)['project']
        version = project.get('version')
        if not isinstance(version, str):
            message = f'{member.distribution} has no [project] version in its pyproject.toml'
            raise TypeError(message)
        return DistributionMetadata(
            name=member.distribution,
            version=version,
            console_scripts=project.get('scripts', {}),
        )
    return None


class DownloadClientWheel(BaseModel):
    """One of the font download client's wheels, as uv.lock pins it.

    Attributes:
        name: The package's name (``httpx2``).
        version: Its locked version.
        file_name: The wheel's file name.
        url: Where uv.lock says the wheel is.
        sha256: The wheel's SHA-256, as uv.lock records it (hex).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    version: str
    file_name: str
    url: str
    sha256: str


class WheelMismatchError(RuntimeError):
    """A client wheel could not be fetched, or its bytes are not the ones uv.lock pins."""


class PyScriptMismatchError(RuntimeError):
    """PyScript's release could not be fetched, or a file's bytes are not the pinned ones."""


def download_client_wheels() -> tuple[DownloadClientWheel, ...]:
    """Read the font download client's wheels from uv.lock.

    Returns:
        One wheel per ``FONT_DOWNLOAD_PACKAGES`` entry, in order.

    Raises:
        KeyError: If uv.lock holds no version of one of them.
        ValueError: If a package's lock entry has no single pure-Python wheel.
    """
    lock = tomllib.loads(LOCK_FILE.read_text(encoding='utf-8'))
    packages = {package['name']: package for package in lock['package']}
    missing = [name for name in FONT_DOWNLOAD_PACKAGES if name not in packages]
    if missing:
        message = f'uv.lock holds no version of {", ".join(missing)}'
        raise KeyError(message)
    wheels: list[DownloadClientWheel] = []
    for name in FONT_DOWNLOAD_PACKAGES:
        package = packages[name]
        pure = [
            wheel
            for wheel in package.get('wheels', [])
            if wheel['url'].endswith(PURE_PYTHON_WHEEL_SUFFIX)
        ]
        if len(pure) != 1:
            message = (
                f'{name}: uv.lock has not exactly one py3-none-any wheel (a page installs that)'
            )
            raise ValueError(message)
        (wheel,) = pure
        wheels.append(
            DownloadClientWheel(
                name=name,
                version=package['version'],
                file_name=wheel['url'].rpartition('/')[2],
                url=wheel['url'],
                sha256=wheel['hash'].removeprefix('sha256:'),
            )
        )
    return tuple(wheels)


def fetched_download_client_wheels(
    *,
    wheels: tuple[DownloadClientWheel, ...] | None = None,
    cache_directory: Path = DOWNLOAD_CLIENT_WHEEL_CACHE,
    transport: httpx2.BaseTransport | None = None,
) -> tuple[Path, ...]:
    """Return the client wheels' files, fetching each the first time and checking its hash.

    Args:
        wheels: The wheels; None reads them from uv.lock (``download_client_wheels``).
        cache_directory: Where fetched wheels are kept between builds.
        transport: The HTTP transport (a test's); None is the network.

    Returns:
        Each wheel's file, in order, its bytes the ones uv.lock pins.

    Raises:
        WheelMismatchError: If a wheel cannot be fetched, or its bytes are not the pinned ones
            (nothing is kept then).
    """
    pinned = download_client_wheels() if wheels is None else wheels
    cache_directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    with httpx2.Client(
        transport=transport, follow_redirects=True, timeout=WHEEL_FETCH_TIMEOUT_SECONDS
    ) as client:
        for wheel in pinned:
            path = cache_directory / wheel.file_name
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == wheel.sha256:
                paths.append(path)
                continue
            report(f'Fetching {wheel.file_name} (the font download client, uv.lock)')
            response = client.get(wheel.url)
            if not response.is_success:
                message = f'{wheel.file_name}: HTTP {response.status_code} from {wheel.url}'
                raise WheelMismatchError(message)
            content = response.content
            if hashlib.sha256(content).hexdigest() != wheel.sha256:
                message = (
                    f'{wheel.file_name}: the bytes from {wheel.url} are not the ones uv.lock pins'
                )
                raise WheelMismatchError(message)
            temporary = path.with_name(f'{path.name}.partial')
            temporary.write_bytes(content)
            temporary.replace(path)
            paths.append(path)
    return tuple(paths)


def pyscript_files_are_kept(*, directory: Path, files: dict[str, str]) -> bool:
    """Return whether ``directory`` holds every pinned file with its pinned bytes.

    Returns:
        True when each file is there and hashes as pinned.
    """
    return all(
        (directory / name).is_file()
        and hashlib.sha256((directory / name).read_bytes()).hexdigest() == sha256
        for name, sha256 in files.items()
    )


def fetched_pyscript_files(
    *,
    files: dict[str, str] | None = None,
    cache_directory: Path = PYSCRIPT_CACHE,
    url: str = PYSCRIPT_OFFLINE_URL,
    transport: httpx2.BaseTransport | None = None,
) -> Path:
    """Return the folder of PyScript's pinned files, fetching the release the first time.

    The release's offline zip is fetched, each pinned file is read from it and checked against
    its SHA-256, and only when every file matches are they kept (in a folder named for the
    release, under ``cache_directory``). A kept folder whose files all still hash as pinned is
    reused without a request.

    Args:
        files: File name to SHA-256; None is ``PYSCRIPT_FILES``.
        cache_directory: Where the release's files are kept between builds.
        url: The offline zip's address.
        transport: The HTTP transport (a test's); None is the network.

    Returns:
        The folder holding every pinned file.

    Raises:
        PyScriptMismatchError: If the zip cannot be fetched or read, lacks a pinned file, or
            holds a file whose bytes are not the pinned ones (nothing is kept then).
    """
    pinned = PYSCRIPT_FILES if files is None else files
    directory = cache_directory / PYSCRIPT_RELEASE
    if pyscript_files_are_kept(directory=directory, files=pinned):
        return directory
    report(f'Fetching PyScript {PYSCRIPT_RELEASE} (its files are served from each page)')
    with httpx2.Client(
        transport=transport, follow_redirects=True, timeout=WHEEL_FETCH_TIMEOUT_SECONDS
    ) as client:
        response = client.get(url)
    if not response.is_success:
        message = f'PyScript {PYSCRIPT_RELEASE}: HTTP {response.status_code} from {url}'
        raise PyScriptMismatchError(message)
    try:
        archive = zipfile.ZipFile(io.BytesIO(response.content))
    except zipfile.BadZipFile as error:
        message = f'PyScript {PYSCRIPT_RELEASE}: {url} is not a zip file'
        raise PyScriptMismatchError(message) from error
    contents: dict[str, bytes] = {}
    with archive:
        for name, sha256 in pinned.items():
            try:
                content = archive.read(PYSCRIPT_OFFLINE_FOLDER + name)
            except KeyError as error:
                message = f'PyScript {PYSCRIPT_RELEASE}: {name} is not in {url}'
                raise PyScriptMismatchError(message) from error
            if hashlib.sha256(content).hexdigest() != sha256:
                message = f'PyScript {PYSCRIPT_RELEASE}: {name} from {url} is not the pinned bytes'
                raise PyScriptMismatchError(message)
            contents[name] = content
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    for name, content in contents.items():
        (directory / name).write_bytes(content)
    return directory


class FetchedFiles(BaseModel):
    """What a bundle's build fetches (each checked against a pin), apart from the wheel.

    Attributes:
        download_client_wheel_paths: The font download client's wheels
            (``fetched_download_client_wheels``).
        pyscript_directory: The folder of PyScript's pinned files (``fetched_pyscript_files``).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    download_client_wheel_paths: tuple[Path, ...]
    pyscript_directory: Path


def fetch_bundle_files() -> FetchedFiles:
    """Fetch (or reuse, checked) the font download client's wheels and PyScript's files.

    Returns:
        The fetched files.
    """
    return FetchedFiles(
        download_client_wheel_paths=fetched_download_client_wheels(),
        pyscript_directory=fetched_pyscript_files(),
    )


def pyscript_config(
    *,
    wheel_name: str,
    member_packages: tuple[str, ...] = (),
    browser_modules: tuple[str, ...] = (),
) -> str:
    """Return pyscript.toml: our pygame-ce wheel, the engine's packages and its archive.

    Args:
        wheel_name: The pygame-ce wheel's file name.
        member_packages: The import packages of a workspace member game, each listed as its
            own archive beside the engine's, in the order given (dependencies first).
        browser_modules: The game's own page modules (``GameSpecification.browser_modules``),
            served and listed beside the engine's ``BROWSER_MODULES``.

    Returns:
        The TOML text.

    """
    packages = [f'./wheels/{wheel_name}', *PYODIDE_PACKAGES]
    package_lines = ''.join(f'  "{package}",\n' for package in packages)
    member_lines = ''.join(f'"./{package}.zip" = "./*"\n' for package in member_packages)
    module_lines = ''.join(
        f'"./{module}" = "./{module}"\n' for module in (*BROWSER_MODULES, *browser_modules)
    )
    return (
        '# Written by scripts/build_browser_bundle.py\n'
        f'packages = [\n{package_lines}]\n'
        '\n'
        '[files]\n'
        '"./glitchygames.zip" = "./*"\n'
        f'{member_lines}'
        f'{module_lines}'
        '"./boot_config.json" = "./boot_config.json"\n'
    )


def boot_config(
    *, game: str, arguments: list[str], font_download_wheels: Sequence[str]
) -> dict[str, object]:
    """Return what browser/boot.py starts, and the touch controls the page shows.

    browser/boot.py starts the game (its module, scene class and arguments) and gives
    browser/browser_font_client.py the client wheels' file names (in wheels/);
    browser/touch_controls.js builds the on-screen buttons.

    Returns:
        The configuration (written as boot_config.json).

    """
    specification = GAMES[game]
    layout = TOUCH_LAYOUTS.get(game)
    return {
        'game': game,
        'module': specification.module,
        'scene_class': specification.scene_class,
        'title': specification.title,
        'arguments': arguments,
        # browser/touch_controls.js builds the on-screen buttons from it (None: no buttons)
        'touch_controls': None if layout is None else touch_controls_config(layout=layout),
        # browser/browser_font_client.py installs these only after the player presses Download
        'font_download_wheels': list(font_download_wheels),
    }


def render_page(*, template: str, game: str) -> str:
    """Return index.html for ``game`` from the template.

    Returns:
        The page.

    """
    # The template has each block on a line of its own, which ends it
    return string.Template(template).substitute(
        title=GAMES[game].title,
        tab_icon_link=TAB_ICON_LINK,
        saved_scheme_script=saved_scheme_script(docs_root=GAME_PAGE_DOCS_ROOT).removesuffix('\n'),
        docs_color_styles=docs_color_styles().removesuffix('\n'),
    )


def submodule_checked_out(*, pygame_ce_directory: Path) -> bool:
    """Return whether the pygame-ce submodule is checked out (git's own ``.git`` marker is there).

    ``git worktree add`` leaves submodules empty, and in an empty folder ``git -C ... rev-parse``
    answers with the enclosing repository's commit, so nothing else can be trusted without it.

    Returns:
        True when the submodule's ``.git`` file or folder exists.

    """
    return (pygame_ce_directory / '.git').exists()


def check_out_submodule(*, pygame_ce_directory: Path, repository_directory: Path) -> bool:
    """Check out the pygame-ce submodule when it is not (a new worktree's), saying so.

    Runs ``git submodule update --init`` for that one submodule, at the commit the repository
    records. A failure is reported with what to do instead, never raised.

    Returns:
        Whether the submodule is checked out now.

    """
    if submodule_checked_out(pygame_ce_directory=pygame_ce_directory):
        return True
    relative_path = pygame_ce_directory.relative_to(repository_directory).as_posix()
    report(f'{relative_path} is not checked out (a new worktree?): checking it out')
    returncode, output = run_git(
        arguments=['submodule', 'update', '--init', relative_path], directory=repository_directory
    )
    if returncode == 0 and submodule_checked_out(pygame_ce_directory=pygame_ce_directory):
        return True
    report(
        f'Could not check out {relative_path} (git exited {returncode}): {output.strip()}\n'
        f'Run "git submodule update --init {relative_path}" yourself, or pass --wheel'
    )
    return False


def submodule_commit(*, pygame_ce_directory: Path) -> str:
    """Return the pygame-ce submodule's checked-out commit.

    Returns:
        The commit hash.

    """
    return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed git call
        ['git', '-C', str(pygame_ce_directory), 'rev-parse', 'HEAD'],  # ruff: ignore[start-process-with-partial-path] - git from PATH
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def reusable_wheel(*, wheel_directory: Path, commit: str) -> Path | None:
    """Return the built wheel when its build-info says it is this commit's, clean; else None.

    Returns:
        The wheel's path, or None.

    """
    info_path = wheel_directory / 'build-info.json'
    if not info_path.is_file():
        return None
    info = json.loads(info_path.read_text())
    wheel_path = wheel_directory / str(info.get('wheel', ''))
    if (
        info.get('source_commit') == commit
        and info.get('uncommitted_tracked_changes') == 0
        and wheel_path.is_file()
    ):
        return wheel_path
    return None


def build_wheel(*, pygame_ce_directory: Path) -> Path:
    """Build the pygame-ce wheel with the submodule's script and return its path.

    Returns:
        The wheel's path.

    """
    wheel_directory = pygame_ce_directory / WHEEL_OUTPUT_DIRECTORY_NAME
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - the submodule's script
        [
            str(pygame_ce_directory / WHEEL_BUILD_SCRIPT),
            str(pygame_ce_directory),
            str(wheel_directory),
        ],
        check=True,
    )
    info = json.loads((wheel_directory / 'build-info.json').read_text())
    return wheel_directory / str(info['wheel'])


def member_package_directory(*, import_package: str) -> Path:
    """Return the source directory of a workspace member's import package.

    Args:
        import_package: The package's import name (``mr_muncher``).

    Returns:
        The directory.

    Raises:
        LookupError: If no workspace member holds the package.

    """
    for member in workspace_members(project_root=REPOSITORY_DIRECTORY):
        for package_directory in member.package_directories:
            if package_directory.name == import_package:
                return package_directory
    message = f'No workspace member holds the package {import_package}'
    raise LookupError(message)


def write_bundle(
    *,
    game: str,
    output_directory: Path,
    wheel_path: Path,
    fetched: FetchedFiles,
    arguments: list[str],
) -> None:
    """Write the browser site for ``game`` into ``output_directory`` (replacing what was there).

    ``fetched`` holds what the build fetched (``fetch_bundle_files``): the font download client's
    checked wheels, copied into wheels/ beside pygame-ce's, and PyScript's pinned files, copied
    into pyscript/ with the licence, which the page loads instead of pyscript.net.
    """
    if output_directory.exists():
        shutil.rmtree(output_directory)
    (output_directory / 'wheels').mkdir(parents=True)
    shutil.copy2(wheel_path, output_directory / 'wheels' / wheel_path.name)
    for client_wheel in fetched.download_client_wheel_paths:
        shutil.copy2(client_wheel, output_directory / 'wheels' / client_wheel.name)
    pyscript_output = output_directory / PYSCRIPT_BUNDLE_FOLDER
    pyscript_output.mkdir()
    for pyscript_name in PYSCRIPT_FILES:
        shutil.copy2(fetched.pyscript_directory / pyscript_name, pyscript_output / pyscript_name)
    shutil.copy2(PYSCRIPT_LICENSE_PATH, pyscript_output / 'LICENSE')
    shutil.copy2(BROWSER_DIRECTORY / 'boot.py', output_directory / 'boot.py')
    for file_name in (*BROWSER_MODULES, *GAMES[game].browser_modules, *BROWSER_PAGE_SCRIPTS):
        shutil.copy2(BROWSER_DIRECTORY / file_name, output_directory / file_name)
    template = (BROWSER_DIRECTORY / 'index.html').read_text(encoding='utf-8')
    (output_directory / 'index.html').write_text(
        render_page(template=template, game=game), encoding='utf-8'
    )
    (output_directory / 'pyscript.toml').write_text(
        pyscript_config(
            wheel_name=wheel_path.name,
            member_packages=GAMES[game].member_packages,
            browser_modules=GAMES[game].browser_modules,
        ),
        encoding='utf-8',
    )
    (output_directory / 'boot_config.json').write_text(
        json.dumps(
            boot_config(
                game=game,
                arguments=arguments,
                font_download_wheels=[path.name for path in fetched.download_client_wheel_paths],
            ),
            indent=2,
        )
        + '\n',
        encoding='utf-8',
    )
    # Each archive's file count, the engine's first, then each member package's
    file_counts = {
        'glitchygames': write_engine_archive(
            package_directory=PACKAGE_DIRECTORY,
            archive_path=output_directory / 'glitchygames.zip',
            excluded_subpackages=EXCLUDED_SUBPACKAGES,
            distribution=engine_distribution(),
        )
    }
    for member_package in GAMES[game].member_packages:
        file_counts[member_package] = write_engine_archive(
            package_directory=member_package_directory(import_package=member_package),
            archive_path=output_directory / f'{member_package}.zip',
            excluded_subpackages=frozenset(),
            distribution=member_distribution(import_package=member_package),
        )
    archives = ', '.join(f'{package} {count}' for package, count in file_counts.items())
    report(
        f'{output_directory}: {GAMES[game].title}, {sum(file_counts.values())} files '
        f'({archives}), {wheel_path.name}'
    )


class BundleRequestHandler(SimpleHTTPRequestHandler):
    """Serves the bundle with the MIME types Pyodide needs, uncached (a rebuild shows at once)."""

    extensions_map = {  # ruff: ignore[mutable-class-default] - the stdlib attribute it extends
        **SimpleHTTPRequestHandler.extensions_map,
        '.py': 'text/plain',
        '.toml': 'text/plain',
        '.whl': 'application/zip',
        '.wasm': 'application/wasm',
    }

    @override
    def end_headers(self) -> None:
        """Ask the browser not to cache, then end the headers."""
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


# Windows' WSAEACCES: what binding a port a listening socket holds gives there, since
# HTTPServer binds with SO_REUSEADDR (CircleCI's Windows job, 2026-10-24); elsewhere EADDRINUSE
WINDOWS_ACCESS_DENIED_ERROR = 10013


def port_is_taken(error: OSError) -> bool:
    """Return whether binding failed because another socket holds the port.

    Returns:
        True for EADDRINUSE, and on Windows for WSAEACCES (``WINDOWS_ACCESS_DENIED_ERROR``).

    """
    return (
        error.errno == errno.EADDRINUSE
        or getattr(error, 'winerror', None) == WINDOWS_ACCESS_DENIED_ERROR
    )


class PortUnavailableError(OSError):
    """No port to serve on: the one asked for, or every default one, is taken."""


def bind_server(
    *,
    directory: Path,
    port: int | None,
    handler_class: type[BundleRequestHandler] = BundleRequestHandler,
) -> ThreadingHTTPServer:
    """Bind the bundle's server on localhost.

    Args:
        directory: The bundle to serve.
        port: The port to use; None tries DEFAULT_PORT and the FALLBACK_PORT_COUNT after it.
        handler_class: The request handler (a quieter one for the measurement's own server).

    Returns:
        The bound server (not yet serving).

    Raises:
        PortUnavailableError: When the port, or every port tried, is in use.
        OSError: When binding fails for another reason (re-raised as is).

    """
    handler = functools.partial(handler_class, directory=str(directory))
    candidates = (
        [port] if port is not None else range(DEFAULT_PORT, DEFAULT_PORT + FALLBACK_PORT_COUNT + 1)
    )
    for candidate in candidates:
        try:
            return ThreadingHTTPServer(('127.0.0.1', candidate), handler)
        except OSError as error:
            if not port_is_taken(error):
                raise
    message = (
        f'port {port} is in use (choose another with --port)'
        if port is not None
        else f'ports {DEFAULT_PORT}-{DEFAULT_PORT + FALLBACK_PORT_COUNT} are all in use '
        '(choose one with --port)'
    )
    raise PortUnavailableError(errno.EADDRINUSE, message)


def serve(*, server: ThreadingHTTPServer, directory: Path, open_browser: bool) -> None:
    """Serve on ``server`` until interrupted, opening the page in the default browser."""
    with server:
        url = f'http://127.0.0.1:{server.server_address[1]}/'
        report(f'Serving {directory} at {url} (Ctrl-C to stop)')
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            report('Stopped.')


def site_index_page() -> str:
    """Return the site's index.html: a link to each game's page, by section, sorted by title.

    Returns:
        The page.

    """
    sections = ''
    for section in INDEX_SECTIONS:
        entries = sorted(
            (
                (specification.title, game)
                for game, specification in GAMES.items()
                if specification.section == section
            ),
            key=lambda entry: entry[0].casefold(),
        )
        if not entries:
            continue
        links = ''.join(
            f'      <li><a href="{html.escape(game)}/">{html.escape(title)}</a></li>\n'
            for title, game in entries
        )
        sections += f'    <h2>{html.escape(section)}</h2>\n    <ul>\n{links}    </ul>\n'

    return (
        '<!doctype html>\n'
        '<html lang="en">\n'
        '<head>\n'
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '  <title>GlitchyGames in the browser</title>\n'
        f'  {TAB_ICON_LINK}\n'
        '  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
        '  <link rel="stylesheet"'
        ' href="https://fonts.googleapis.com/css?family=Roboto:300,400,700&display=fallback">\n'
        f'{saved_scheme_script(docs_root=SITE_INDEX_DOCS_ROOT)}'
        '  <style>\n'
        f'{docs_color_styles()}'
        '    body { margin: 0; background: var(--page-background); color: var(--page-text);\n'
        '           font-family: Roboto, system-ui, sans-serif; }\n'
        '    header { background: var(--page-header-background); padding: 0.75rem 16px;\n'
        '             font-size: 1.1rem; font-weight: 700;\n'
        '             box-shadow: 0 0 0.2rem #0000001a, 0 0.2rem 0.4rem #0003; }\n'
        '    header a { color: var(--page-header-text); text-decoration: none; }\n'
        '    main { max-width: 40rem; margin: 0 auto; padding: 24px 16px; }\n'
        '    h1, h2 { font-weight: 300; }\n'
        '    main a { color: var(--page-link); }\n'
        '    li { margin: 0.5rem 0; font-size: 1.2rem; }\n'
        '  </style>\n'
        '</head>\n'
        '<body>\n'
        '  <header><a href="../">GlitchyGames</a></header>\n'
        '  <main>\n'
        '    <h1>GlitchyGames in the browser</h1>\n'
        '    <p>Python and pygame-ce in WebAssembly (PyScript). The first load takes a few\n'
        '      seconds; then click the game to start it.</p>\n'
        f'{sections}'
        f'    <p><a href="{DOCS_SITE_URL}">GlitchyGames documentation</a></p>\n'
        '  </main>\n'
        '</body>\n'
        '</html>\n'
    )


class CommitUnreadableError(RuntimeError):
    """git could not name the repository's commit, which the games site's stamp records."""


def repository_commit() -> str:
    """Return the commit the games are built from (the repository's HEAD).

    Returns:
        Its full hash.

    Raises:
        CommitUnreadableError: git could not name it.

    """
    returncode, output = run_git(arguments=['rev-parse', 'HEAD'], directory=REPOSITORY_DIRECTORY)
    if returncode != 0:
        message = f'git rev-parse HEAD failed in {REPOSITORY_DIRECTORY}: {output.strip()}'
        raise CommitUnreadableError(message)
    return output.strip()


def write_site(
    *,
    output_directory: Path,
    wheel_path: Path,
    fetched: FetchedFiles,
) -> None:
    """Write every game's bundle, an index linking them, and the site's stamp.

    Each game goes to ``output_directory/<game>``; the stamp (``SITE_STAMP_NAME``) holds the
    commit the site was built from and its games.
    """
    if output_directory.exists():
        shutil.rmtree(output_directory)
    output_directory.mkdir(parents=True)
    for game in GAMES:
        write_bundle(
            game=game,
            output_directory=output_directory / game,
            wheel_path=wheel_path,
            fetched=fetched,
            arguments=[],
        )
    (output_directory / 'index.html').write_text(site_index_page(), encoding='utf-8')
    (output_directory / SITE_STAMP_NAME).write_text(
        json.dumps({'commit': repository_commit(), 'games': list(GAMES)}, indent=2) + '\n',
        encoding='utf-8',
    )


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, build the bundle and optionally serve it.

    Returns:
        The exit status: 0, or 1 when the bundle cannot be served (no free port).

    """
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument('game', choices=[*sorted(GAMES), ALL_GAMES])
    parser.add_argument(
        '--output', type=Path, default=None, help='default: build/browser/<game> (all: site)'
    )
    parser.add_argument('--wheel', type=Path, default=None, help='use this pygame-ce wheel')
    parser.add_argument('--rebuild-wheel', action='store_true', help='build even if up to date')
    parser.add_argument('--serve', action='store_true', help='serve the bundle and open it')
    parser.add_argument(
        '--port',
        type=int,
        default=None,
        help=f'default: {DEFAULT_PORT}, or the next free port after it',
    )
    parser.add_argument('--no-open', action='store_true', help='serve without opening a browser')
    parser.add_argument('game_arguments', nargs='*', help='after --: the game command line')
    arguments = parser.parse_args(argv)
    builds_site = arguments.game == ALL_GAMES
    if builds_site and arguments.game_arguments:
        parser.error('a game command line needs one game, not all')

    output_directory = arguments.output or REPOSITORY_DIRECTORY / 'build' / 'browser' / (
        'site' if builds_site else arguments.game
    )
    wheel_path = arguments.wheel
    if wheel_path is None:
        if not check_out_submodule(
            pygame_ce_directory=PYGAME_CE_DIRECTORY, repository_directory=REPOSITORY_DIRECTORY
        ):
            return 1
        wheel_directory = PYGAME_CE_DIRECTORY / WHEEL_OUTPUT_DIRECTORY_NAME
        commit = submodule_commit(pygame_ce_directory=PYGAME_CE_DIRECTORY)
        wheel_path = (
            None
            if arguments.rebuild_wheel
            else reusable_wheel(wheel_directory=wheel_directory, commit=commit)
        )
        if wheel_path is None:
            report(
                f'Building the pygame-ce wheel for {commit[:9]} (several minutes the first time)'
            )
            wheel_path = build_wheel(pygame_ce_directory=PYGAME_CE_DIRECTORY)
    fetched = fetch_bundle_files()
    if builds_site:
        write_site(
            output_directory=output_directory,
            wheel_path=wheel_path,
            fetched=fetched,
        )
    else:
        write_bundle(
            game=arguments.game,
            output_directory=output_directory,
            wheel_path=wheel_path,
            fetched=fetched,
            arguments=arguments.game_arguments,
        )
    if arguments.serve:
        try:
            server = bind_server(directory=output_directory, port=arguments.port)
        except PortUnavailableError as error:
            report(f'Cannot serve the bundle: {error.strerror}')
            return 1
        serve(server=server, directory=output_directory, open_browser=not arguments.no_open)
    return 0


if __name__ == '__main__':
    sys.exit(main())
