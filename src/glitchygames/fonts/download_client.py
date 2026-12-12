"""Making the font download client (httpx2) importable, only once a download is certain.

plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md, Task 17 (fix round 1, the Ledger's
ruling: no third-party request on page load). Rules:

1. On the desktop httpx2 is installed with the engine: nothing is installed, and
   ``download_client_ready`` answers at once, without suspending (the blocking start's flow
   awaits it: ``loader.completed_without_suspending``).
2. A browser page does not load httpx2 with the page. Its bundle carries the client's wheels
   (httpx2, httpx2-jsfetch, idna, at uv.lock's versions, checked against uv.lock's hashes when
   the bundle is built: scripts/build_browser_bundle.py), and the page installs a
   ``DownloadClientInstaller`` (browser/browser_font_client.py) that installs them from the
   bundle with micropip.
3. The loader awaits ``download_client_ready`` only once a session will be made: after the
   browser's player pressed Download, never for Play without, a game with nothing to download
   or downloads turned off (``loader.py`` rule 7). An installer that fails gives its reason,
   which every face the session would have fetched is then missing for (decision 15 follows,
   with the browser's substitute fonts button).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, Self

if TYPE_CHECKING:
    from collections.abc import Awaitable


class DownloadClientInstaller(Protocol):
    """Installs the download client where it does not ship with the engine (rule 2)."""

    def __call__(self) -> Awaitable[str | None]:
        """Install the client.

        Returns:
            An awaitable of None once httpx2 can be imported, or of why it cannot.
        """
        ...


class _InstallerRegistry:
    """The process's installer: the browser page's, or None (the desktop's way, rule 1)."""

    def __init__(self: Self) -> None:
        """Start with none."""
        self.installer: DownloadClientInstaller | None = None


_REGISTRY = _InstallerRegistry()


def install_download_client_installer(*, installer: DownloadClientInstaller | None) -> None:
    """Make ``installer`` the one ``download_client_ready`` awaits (None: the desktop's way).

    Args:
        installer: A browser page's installer, or None.
    """
    _REGISTRY.installer = installer


async def download_client_ready() -> str | None:
    """Make the download client importable, installing it where it is not (rules 1 to 3).

    Returns:
        None once httpx2 can be imported, or why it cannot.
    """
    installer = _REGISTRY.installer
    if installer is None:
        return None
    return await installer()


__all__ = [
    'DownloadClientInstaller',
    'download_client_ready',
    'install_download_client_installer',
]
