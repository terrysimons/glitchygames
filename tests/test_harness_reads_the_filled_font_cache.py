"""The harness points the suite at the font cache the fill made, read-only (decision 14).

plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md, Task 18: the tests read the folder
``glitchygames font-cache-fill`` filled before them (tests/filled_font_cache.py), never download,
never write it, and fail naming the fill when it is missing.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from glitchygames.checks import required
from glitchygames.fonts.catalog import (
    CORE_FACE_IDS,
    engine_catalog,
)
from glitchygames.fonts.downloads import (
    FONT_DOWNLOADS_VARIABLE,
    NEVER,
    FontDownloadsDisabledError,
)
from glitchygames.fonts.fetch import font_client
from glitchygames.fonts.font_cache import (
    FONT_CACHE_READ_ONLY_ROOT_VARIABLE,
    FONT_CACHE_ROOT_VARIABLE,
    FontCacheReadOnlyError,
    font_cache_root,
    inventory,
    store_fetched,
    verify,
)
from glitchygames.fonts.resolver import missing_fonts, resolve_font_file
from tests import filled_font_cache
from tests.filled_font_cache import (
    FILLED_FONT_CACHE_FOLDER,
    font_cache_environment,
    require_filled_font_cache,
)
from tests.fonts.catalog_checks import filled_engine_face_path

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# A core face: it downloads on demand (Task 16), so the tests take it from the filled cache
CORE_FACE = 'noto-sans-regular'


def filled_folder(*, folder: Path) -> Path:
    """Fill a folder of the test's own as the nox step fills the real one: the core faces.

    Each face's bytes come from the filled cache (the core faces ship no file to copy, decision
    12), stored as a download would be; nothing is downloaded.

    Returns:
        The filled folder.
    """
    engine = engine_catalog()
    for font_id in CORE_FACE_IDS:
        entry = required(engine.entry(font_id=font_id), what=font_id)
        content = filled_engine_face_path(font_id=font_id).read_bytes()
        store_fetched(root=folder, entry=entry, file=entry.files[0], content=content)
    return folder


def test_the_module_names_the_engines_variables():
    """The harness applies the module before the engine is imported, so it spells the names."""
    assert filled_font_cache.FONT_CACHE_ROOT_VARIABLE == FONT_CACHE_ROOT_VARIABLE
    assert (
        filled_font_cache.FONT_CACHE_READ_ONLY_ROOT_VARIABLE == FONT_CACHE_READ_ONLY_ROOT_VARIABLE
    )


def test_a_filled_folder_is_the_root_and_read_only(tmp_path):
    """Present: both variables name it."""
    folder = tmp_path / 'font-cache'
    folder.mkdir()

    assert font_cache_environment(folder=folder) == {
        FONT_CACHE_ROOT_VARIABLE: str(folder),
        FONT_CACHE_READ_ONLY_ROOT_VARIABLE: str(folder),
    }


def test_without_the_folder_there_is_no_disk_cache(tmp_path):
    """Absent (a first run offline): the root is empty, as before, and nothing is read-only."""
    assert font_cache_environment(folder=tmp_path / 'not-filled') == {FONT_CACHE_ROOT_VARIABLE: ''}


def test_the_harness_applied_the_filled_folders_environment():
    """This process's variables are exactly what the module gives for the repository's folder.

    Set, not defaulted: whatever a developer's shell exported, the read-only root is unset unless
    the folder was filled.
    """
    chosen = font_cache_environment(folder=FILLED_FONT_CACHE_FOLDER)
    root = os.environ[FONT_CACHE_ROOT_VARIABLE]
    read_only_root = os.environ.get(FONT_CACHE_READ_ONLY_ROOT_VARIABLE)
    downloads = os.environ[FONT_DOWNLOADS_VARIABLE]

    assert root == chosen[FONT_CACHE_ROOT_VARIABLE]
    assert read_only_root == chosen.get(FONT_CACHE_READ_ONLY_ROOT_VARIABLE)
    assert downloads == NEVER


def test_a_downloaded_face_resolves_from_the_filled_folder_with_no_connection(
    tmp_path, monkeypatch
):
    """Under the harness's environment a core face (no bundled file: Task 16) comes from the folder.

    Downloads are ``never``: no client can connect. The folder here is the test's own, holding
    the face's bytes from the filled cache.
    """
    entry = required(engine_catalog().entry(font_id=CORE_FACE), what=CORE_FACE)
    folder = tmp_path / 'font-cache'
    content = filled_engine_face_path(font_id=CORE_FACE).read_bytes()
    store_fetched(root=folder, entry=entry, file=entry.files[0], content=content)
    for name, value in font_cache_environment(folder=folder).items():
        monkeypatch.setenv(name, value)

    path = required(resolve_font_file(font_name=CORE_FACE, game_package=None), what=CORE_FACE)

    assert path.is_relative_to(folder)
    assert missing_fonts(font_ids=(CORE_FACE,), game_package=None) == ()
    with pytest.raises(FontDownloadsDisabledError):
        font_client()


def test_a_test_writing_to_the_filled_folder_is_refused(tmp_path, monkeypatch):
    """Storing a font there fails and leaves the folder as the fill left it."""
    folder = filled_folder(folder=tmp_path / 'font-cache')
    for name, value in font_cache_environment(folder=folder).items():
        monkeypatch.setenv(name, value)
    before = sorted(path for path in folder.rglob('*') if path.is_file())
    entry = required(engine_catalog().entry(font_id=CORE_FACE), what=CORE_FACE)

    with pytest.raises(FontCacheReadOnlyError, match=FONT_CACHE_READ_ONLY_ROOT_VARIABLE):
        store_fetched(root=font_cache_root(), entry=entry, file=entry.files[0], content=b'font')

    assert sorted(path for path in folder.rglob('*') if path.is_file()) == before


def test_a_missing_filled_folder_fails_naming_the_fill(tmp_path):
    """Never a silent skip: the failure says what fills it."""
    with pytest.raises(pytest.fail.Exception, match='font-cache-fill') as failure:
        require_filled_font_cache(folder=tmp_path / 'not-filled')

    assert 'nox -s font-cache' in str(failure.value)


def test_the_filled_font_cache_holds_every_core_face_verified(filled_font_cache):
    """The folder the fill made (nox's test sessions fill it first) has the core faces, intact.

    Without the fill this fails naming it, as every test needing a downloaded face does.
    """
    found = inventory(root=filled_font_cache, catalogs=(engine_catalog(),))
    report = verify(root=filled_font_cache, catalogs=(engine_catalog(),))

    assert set(CORE_FACE_IDS) <= {item.font_id for item in found.files if item.cataloged}
    assert report.damaged == ()
    assert report.checked >= len(CORE_FACE_IDS)
