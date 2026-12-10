"""Every host a committed font catalog downloads from was measured for a browser page.

Review M3 of Task 17 (plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md): a page reads
another site's answer only when the site allows it, and ``glitchygames.fonts.browser_hosts``
lists the hosts measured in Chrome as readable or unreadable. A source on a host in neither list
would fail in a page with a bare "Failed to fetch" instead of its named reason, so every remote
source and fetched artifact of every catalog under ``src/`` (the engine's, the probe's, each
game's) must be on a measured host. Measure a new host in a real browser before adding it to
either list.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from glitchygames.fonts.browser_hosts import (
    BROWSER_READABLE_HOSTS,
    BROWSER_UNREADABLE_HOSTS,
    url_host,
)
from glitchygames.fonts.catalog import BundledSource, download_url, load_catalog
from tests.test_pinned_font_licenses_attributes import source_catalogs

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MEASURED_HOSTS = BROWSER_READABLE_HOSTS | set(BROWSER_UNREADABLE_HOSTS)


def remote_urls(*, catalog_path: Path) -> list[tuple[str, str]]:
    """List every URL a catalog's faces download from: file sources and fetched artifacts.

    Returns:
        list[tuple[str, str]]: Each face's id and one of its URLs.
    """
    catalog = load_catalog(path=catalog_path)
    urls: list[tuple[str, str]] = []
    for entry in catalog.fonts:
        for file in entry.files:
            urls.extend(
                (entry.id, download_url(source=source, file_format=file.format))
                for source in file.sources
                if not isinstance(source, BundledSource)
            )
        urls.extend(
            (entry.id, artifact.origin)
            for artifact in entry.required_artifacts
            if artifact.is_fetched
        )
    return urls


def test_the_catalogs_are_found():
    """The check reads the engine's, the probe's and Brave Adventurer's catalogs at least."""
    found = {
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in source_catalogs(project_root=PROJECT_ROOT)
    }

    assert {
        'src/glitchygames/fonts/catalog.toml',
        'src/glitchygames/fonts/probe/catalog.toml',
        'src/games/brave-adventurer/src/brave_adventurer_core/fonts/catalog.toml',
    } <= found


@pytest.mark.parametrize(
    'catalog_path',
    source_catalogs(project_root=PROJECT_ROOT),
    ids=lambda path: path.relative_to(PROJECT_ROOT).as_posix(),
)
def test_every_catalog_host_was_measured_for_a_browser_page(catalog_path: Path):
    """Each URL's host is one measured readable or unreadable (browser_hosts rule 1)."""
    unmeasured = [
        (font_id, url)
        for font_id, url in remote_urls(catalog_path=catalog_path)
        if url_host(url=url) not in MEASURED_HOSTS
    ]

    assert unmeasured == []


def test_a_host_is_measured_one_way_only():
    """No host is listed both readable and unreadable."""
    assert not BROWSER_READABLE_HOSTS & set(BROWSER_UNREADABLE_HOSTS)


def faces_the_browser_cannot_download(*, catalog_path: Path) -> set[str]:
    """Name a catalog's faces each of whose download URLs is on an unreadable host.

    Returns:
        set[str]: The ids of faces a browser page cannot download.
    """
    readable: dict[str, bool] = {}
    for font_id, url in remote_urls(catalog_path=catalog_path):
        readable[font_id] = readable.get(font_id, False) or url_host(url=url) not in (
            BROWSER_UNREADABLE_HOSTS
        )
    return {font_id for font_id, can_read in readable.items() if not can_read}


def test_only_monogram_of_the_core_faces_cannot_be_downloaded_in_the_browser():
    """Bungee's google/fonts source (the owner, 2026-12-09) reads in a page; GitLab's does not."""
    engine_catalog_path = PROJECT_ROOT / 'src' / 'glitchygames' / 'fonts' / 'catalog.toml'

    assert faces_the_browser_cannot_download(catalog_path=engine_catalog_path) == {
        'monogram-regular'
    }
