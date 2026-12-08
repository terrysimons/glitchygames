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

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

# Where the bundle keeps its wheels, relative to the page
WHEELS_FOLDER = './wheels/'
# What micropip raises for a wheel it cannot fetch or install: a page fetch's failure (OSError),
# a wheel it refuses (ValueError) and an install that fails (RuntimeError)
INSTALL_ERRORS = (OSError, ValueError, RuntimeError)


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
        import micropip

        try:
            await micropip.install([f'{WHEELS_FOLDER}{name}' for name in wheel_names], deps=False)
        except INSTALL_ERRORS as error:
            return f'the font download client could not be installed in this page ({error})'
        installed.append(True)
        return None

    return install


def install_from_boot_config(*, config: dict[str, object]) -> None:
    """Install the installer for the wheels boot_config.json names, as the engine's.

    Args:
        config: boot_config.json's contents.
    """
    from glitchygames.fonts.download_client import install_download_client_installer

    wheel_names = config.get('font_download_wheels')
    names = [str(name) for name in wheel_names] if isinstance(wheel_names, list) else []
    install_download_client_installer(installer=installer_for(wheel_names=names))
