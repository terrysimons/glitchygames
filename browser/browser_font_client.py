"""The page's font download client installer (glitchygames/fonts/download_client.py, rule 2).

The page loads no part of the font download client: pyscript.toml installs only our pygame-ce
wheel and the engine's Pyodide packages, so no page contacts a third-party package host when it
loads (Task 17 fix round 1, the Ledger's ruling). The bundle carries the client's wheels in
wheels/ (httpx2, httpx2-jsfetch, idna: uv.lock's own, checked against its hashes when the bundle
was built; boot_config.json's ``font_download_wheels`` names them), and the engine awaits this
installer only once a download session will be made, after the player pressed Download. It
installs them from the page's own origin with micropip, without asking an index for
dependencies (``deps=False``: the three are httpx2's whole browser closure, which a build test
holds to uv.lock), once per page.

It runs only in the browser (micropip is Pyodide's), outside the package and its desktop test
suite; tests/test_browser_font_client.py loads it with a stand-in micropip.
"""

from __future__ import annotations

import zipfile
from typing import TYPE_CHECKING, TypeIs

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

# Where the bundle keeps its wheels, relative to the page
WHEELS_FOLDER = './wheels/'
# What micropip.install raises for a wheel it cannot fetch or install (Pyodide 314.0.3's micropip
# 0.11.1, measured in Chrome and read in its source; the Task 17 report, fix round 2):
# - zipfile.BadZipFile: a missing wheel (micropip does not check a wheel fetch's HTTP status, so
#   a 404 page's body is opened as the wheel) or corrupt bytes (measured)
# - ValueError: an origin it cannot fetch from (it wraps the fetch's OSError; measured)
# - OSError: that fetch failure unwrapped, for file: and emfs: URLs and two CDN hosts (source)
# - RuntimeError: a checksum mismatch, or its internal errors (source)
# - TypeError: a URL scheme it cannot download from (source)
# Two more are the page's own classes, imported in the page when an install is tried
# (installer_for): micropip.metadata.UnsupportedWheel (a zip with no .dist-info, measured) and
# pyodide.ffi.JsException (Pyodide's unpack of the wheel failed, measured with a bad member).
# A Pyodide that moved or renamed either, or a page without micropip, fails that import: the
# install then fails with that reason, as a failed install does (re-review R3), never a crash
INSTALL_ERRORS: tuple[type[Exception], ...] = (
    zipfile.BadZipFile,
    ValueError,
    OSError,
    RuntimeError,
    TypeError,
)


def installer_for(*, wheel_names: Sequence[str]) -> Callable[[], Awaitable[str | None]]:
    """Make the installer for the bundle's client wheels.

    Args:
        wheel_names: The wheels' file names, in wheels/.

    Returns:
        The installer: awaited, it installs the wheels once (later calls answer at once) and
            gives None, or why they could not be installed.
    """
    installed: list[bool] = []

    async def install() -> str | None:
        if installed:
            return None
        if not wheel_names:
            return 'this page carries no font download client (its build named no wheels)'
        try:
            import micropip
            from micropip.metadata import UnsupportedWheel
            from pyodide.ffi import JsException
        except ImportError as error:
            return (
                'the font download client could not be installed in this page (its micropip '
                f'or Pyodide lacks what the installer needs: {error})'
            )
        try:
            await micropip.install([f'{WHEELS_FOLDER}{name}' for name in wheel_names], deps=False)
        except (*INSTALL_ERRORS, UnsupportedWheel, JsException) as error:
            return f'the font download client could not be installed in this page ({error})'
        installed.append(True)
        return None

    return install


def is_a_list(value: object) -> TypeIs[list[object]]:
    """Tell whether a value read from boot_config.json is a list (of values of any kind).

    Returns:
        True for a list.
    """
    return isinstance(value, list)


def install_from_boot_config(*, config: Mapping[str, object]) -> None:
    """Install the installer for the wheels boot_config.json names, as the engine's.

    Args:
        config: boot_config.json's contents.
    """
    from glitchygames.fonts.download_client import install_download_client_installer

    wheel_names = config.get('font_download_wheels')
    names = [str(name) for name in wheel_names] if is_a_list(wheel_names) else []
    install_download_client_installer(installer=installer_for(wheel_names=names))
