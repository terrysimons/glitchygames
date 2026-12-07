"""Tests for glitchygames/fonts/font_cache.py: the hash-checked disk cache of font files."""

import logging
import os
import shutil
import sys
from pathlib import Path

import pytest

from glitchygames.fonts.catalog import (
    FontCatalog,
    FontEntry,
    FontFile,
    FontsourceSource,
    engine_catalog,
)
from glitchygames.fonts.font_cache import (
    FONT_CACHE_ROOT_VARIABLE,
    CorruptBundledFontError,
    FetchedContentMismatchError,
    FontCacheDisabledError,
    cached_font_path,
    ensure_cached,
    font_cache_root,
    store_fetched,
    write_verified,
)
from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory


def _vera() -> tuple[FontCatalog, FontEntry, FontFile]:
    catalog = engine_catalog()
    entry = catalog.entry(font_id='vera')
    assert entry is not None
    return catalog, entry, entry.files[0]


def _bundled(*, catalog: FontCatalog, file: FontFile) -> Path:
    path = catalog.bundled_path(file=file)
    if path is None:
        message = 'the file has no bundled source'
        raise AssertionError(message)
    return path


def _cached(*, catalog: FontCatalog, entry: FontEntry, file: FontFile, root: Path) -> Path:
    path = ensure_cached(catalog=catalog, entry=entry, file=file, root=root)
    if path is None:
        message = 'the file was not cached'
        raise AssertionError(message)
    return path


def _flip_one_byte(*, path: Path) -> None:
    content = bytearray(path.read_bytes())
    content[len(content) // 2] ^= 0xFF
    path.write_bytes(bytes(content))


def test_cache_root_unset_is_the_platform_cache_folder(monkeypatch: pytest.MonkeyPatch):
    """An unset variable names the platform cache folder the sound cache uses."""
    monkeypatch.delenv(FONT_CACHE_ROOT_VARIABLE, raising=False)
    assert font_cache_root() == get_cache_directory(CACHE_APP_NAME)


def test_cache_root_set_is_that_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A path names the cache folder."""
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(tmp_path))
    assert font_cache_root() == tmp_path


def test_cache_root_empty_is_no_disk_cache(monkeypatch: pytest.MonkeyPatch):
    """An empty value turns the disk cache off."""
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    assert font_cache_root() is None


def test_the_harness_leaves_the_font_cache_off():
    """The suite never writes to a user's cache folder."""
    assert font_cache_root() is None


def test_cached_path_layout(tmp_path: Path):
    """The path is <root>/fonts/<id>/<first 16 hex of the hash>.<format>."""
    _catalog, entry, file = _vera()
    path = cached_font_path(root=tmp_path, entry=entry, file=file)
    assert path == tmp_path / 'fonts' / 'vera' / f'{file.sha256[:16]}.ttf'


def test_first_call_copies_the_bundled_file(tmp_path: Path):
    """A missing cached copy is made from the bundled file, and leaves no temporary file."""
    catalog, entry, file = _vera()
    result = ensure_cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    expected = tmp_path / 'fonts' / 'vera' / f'{file.sha256[:16]}.ttf'
    assert result == expected
    assert result.read_bytes() == _bundled(catalog=catalog, file=file).read_bytes()
    assert list(expected.parent.iterdir()) == [expected]


def test_a_cached_copy_with_one_changed_byte_is_replaced(tmp_path: Path):
    """A damaged cached copy is repaired from the bundled file."""
    catalog, entry, file = _vera()
    cached = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    _flip_one_byte(path=cached)
    result = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    assert result == cached
    assert result.read_bytes() == _bundled(catalog=catalog, file=file).read_bytes()


def test_a_truncated_cached_copy_is_replaced(tmp_path: Path):
    """A half-written cached copy is repaired from the bundled file."""
    catalog, entry, file = _vera()
    cached = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    cached.write_bytes(cached.read_bytes()[:100])
    result = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    assert result.read_bytes() == _bundled(catalog=catalog, file=file).read_bytes()


def test_a_correct_cached_copy_is_not_rewritten(tmp_path: Path):
    """A hit writes nothing: the modification time stays."""
    catalog, entry, file = _vera()
    cached = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    os.utime(cached, ns=(1_000_000_000, 1_000_000_000))
    result = ensure_cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    assert result == cached
    assert cached.stat().st_mtime_ns == 1_000_000_000


def test_a_correct_cached_copy_is_used_even_when_the_bundled_file_is_corrupt(
    tmp_path: Path,
):
    """A valid cached copy needs no bundled file."""
    catalog, entry, file = _vera()
    cached = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path / 'cache')
    broken_catalog = _catalog_with_altered_bundled_file(tmp_path=tmp_path, entry=entry, file=file)
    result = ensure_cached(catalog=broken_catalog, entry=entry, file=file, root=tmp_path / 'cache')
    assert result == cached


def _catalog_with_altered_bundled_file(
    *, tmp_path: Path, entry: FontEntry, file: FontFile
) -> FontCatalog:
    source_catalog = engine_catalog()
    bundled = _bundled(catalog=source_catalog, file=file)
    altered_directory = tmp_path / 'altered'
    altered = altered_directory / bundled.relative_to(source_catalog.directory)
    altered.parent.mkdir(parents=True)
    shutil.copy(bundled, altered)
    _flip_one_byte(path=altered)
    return FontCatalog(directory=altered_directory, fonts=(entry,))


def test_a_corrupt_bundled_file_raises_naming_the_path_and_the_catalog_hash(tmp_path: Path):
    """A bundled file that does not match its row cannot be repaired."""
    _catalog, entry, file = _vera()
    broken = _catalog_with_altered_bundled_file(tmp_path=tmp_path, entry=entry, file=file)
    with pytest.raises(CorruptBundledFontError) as raised:
        ensure_cached(catalog=broken, entry=entry, file=file, root=tmp_path / 'cache')
    message = str(raised.value)
    assert str(broken.bundled_path(file=file)) in message
    assert file.sha256 in message
    assert isinstance(raised.value, ValueError)
    assert not (tmp_path / 'cache').exists()


def test_a_corrupt_bundled_file_raises_without_a_cache_too(tmp_path: Path):
    """No cache root still checks the bundled file."""
    _catalog, entry, file = _vera()
    broken = _catalog_with_altered_bundled_file(tmp_path=tmp_path, entry=entry, file=file)
    with pytest.raises(CorruptBundledFontError):
        ensure_cached(catalog=broken, entry=entry, file=file, root=None)


def test_no_root_returns_the_bundled_path():
    """Without a disk cache the bundled file is read in place."""
    catalog, entry, file = _vera()
    result = ensure_cached(catalog=catalog, entry=entry, file=file, root=None)
    assert result == catalog.bundled_path(file=file)


def _fontsource_only(*, file: FontFile) -> FontFile:
    source = FontsourceSource(
        kind='fontsource',
        font_id='vera',
        version='1.0.0',
        subset='latin',
        weight=400,
        style='normal',
    )
    return file.model_copy(update={'sources': (source,)})


def test_a_file_with_only_a_download_source_and_no_cached_copy_is_none(tmp_path: Path):
    """Fetching is a later sub-plan's job: there is no path yet."""
    catalog, entry, file = _vera()
    download_only = _fontsource_only(file=file)
    assert ensure_cached(catalog=catalog, entry=entry, file=download_only, root=tmp_path) is None
    assert ensure_cached(catalog=catalog, entry=entry, file=download_only, root=None) is None


def test_a_file_with_only_a_download_source_uses_a_valid_cached_copy(tmp_path: Path):
    """A fetched copy already in the cache is returned."""
    catalog, entry, file = _vera()
    cached = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    download_only = _fontsource_only(file=file)
    result = ensure_cached(catalog=catalog, entry=entry, file=download_only, root=tmp_path)
    assert result == cached


@pytest.mark.skipif(sys.platform == 'win32', reason='chmod does not make a folder read-only here')
@pytest.mark.skipif(
    sys.platform != 'win32' and os.geteuid() == 0, reason='chmod does not stop root'
)
@pytest.mark.expected_log('WARNING', 'game.fonts', 'not writable', count=1)
def test_an_unwritable_cache_logs_once_and_returns_the_bundled_path(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """A cache folder that cannot be written falls back to the verified bundled file."""
    catalog, entry, file = _vera()
    root = tmp_path / 'cache'
    root.mkdir()
    root.chmod(0o500)
    try:
        with caplog.at_level(logging.WARNING, logger='game.fonts'):
            result = ensure_cached(catalog=catalog, entry=entry, file=file, root=root)
    finally:
        root.chmod(0o700)
    assert result == catalog.bundled_path(file=file)
    assert [record.levelno for record in caplog.records] == [logging.WARNING]


@pytest.mark.expected_log('WARNING', 'game.fonts', 'after writing', count=1)
def test_a_copy_that_fails_its_recheck_falls_back_to_the_bundled_path(tmp_path: Path, mocker):
    """A copy that does not match after writing is not trusted."""
    catalog, entry, file = _vera()
    mocker.patch(
        'glitchygames.fonts.font_cache._write_atomically',
        side_effect=lambda *, destination, content: (
            destination.parent.mkdir(parents=True, exist_ok=True),
            destination.write_bytes(content[:-1]),
        ),
    )
    result = ensure_cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    assert result == catalog.bundled_path(file=file)


def test_a_failed_write_leaves_no_temporary_file(tmp_path: Path, mocker):
    """The temporary file is removed when the move fails."""
    from glitchygames.fonts import font_cache

    mocker.patch.object(Path, 'replace', side_effect=OSError('refused'))
    with pytest.raises(OSError, match='refused'):
        font_cache._write_atomically(destination=tmp_path / 'sub' / 'x.ttf', content=b'abc')
    assert list((tmp_path / 'sub').iterdir()) == []


def test_a_text_record_shares_the_atomic_write_in_plain_text_mode(tmp_path: Path, mocker):
    """Text is written UTF-8 with the platform's line ends, and a failed move leaves nothing."""
    from glitchygames.fonts import font_cache

    destination = tmp_path / 'fonts' / 'record.toml'
    font_cache.write_text_atomically(destination=destination, text='name = "Aonchló"\nb = 1\n')

    assert destination.read_text(encoding='utf-8') == 'name = "Aonchló"\nb = 1\n'
    assert destination.read_bytes().count(os.linesep.encode()) == 2

    mocker.patch.object(Path, 'replace', side_effect=OSError('refused'))
    with pytest.raises(OSError, match='refused'):
        font_cache.write_text_atomically(destination=destination, text='other = 2\n')
    assert destination.read_text(encoding='utf-8') == 'name = "Aonchló"\nb = 1\n'
    assert list(destination.parent.iterdir()) == [destination]


def test_a_cached_copy_that_cannot_be_read_is_a_miss_not_an_error(tmp_path: Path, mocker):
    """A copy deleted or locked by a concurrent process is a miss, repaired from the bundle."""
    catalog, entry, file = _vera()
    cached = _cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    real_read_bytes = Path.read_bytes
    refusals_left = [1]

    def read_bytes_refusing_the_cached_copy_once(path: Path) -> bytes:
        if path == cached and refusals_left[0]:
            refusals_left[0] -= 1
            message = 'locked by another process'
            raise PermissionError(message)
        return real_read_bytes(path)

    mocker.patch.object(Path, 'read_bytes', read_bytes_refusing_the_cached_copy_once)
    result = ensure_cached(catalog=catalog, entry=entry, file=file, root=tmp_path)
    assert result == cached


def test_a_fetched_file_is_stored_where_the_cache_looks_and_resolves_with_no_fetch(tmp_path: Path):
    """store_fetched writes <root>/fonts/<id>/<sha16>.<format>; the next lookup finds it."""
    catalog, entry, file = _vera()
    download_only = _fontsource_only(file=file)
    content = _bundled(catalog=catalog, file=file).read_bytes()

    stored = store_fetched(root=tmp_path, entry=entry, file=download_only, content=content)

    assert stored == cached_font_path(root=tmp_path, entry=entry, file=download_only)
    assert stored.read_bytes() == content
    assert ensure_cached(catalog=catalog, entry=entry, file=download_only, root=tmp_path) == stored


def test_a_fetched_file_is_stored_under_the_root_only(tmp_path: Path):
    """Invariant: every stored path is inside the root it was given, never the package."""
    catalog, entry, file = _vera()
    content = _bundled(catalog=catalog, file=file).read_bytes()
    root = tmp_path / 'cache'

    stored = store_fetched(root=root, entry=entry, file=file, content=content)

    assert stored.is_relative_to(root)
    assert [path for path in tmp_path.rglob('*') if path.is_file()] == [stored]


def test_store_fetched_refuses_content_of_another_hash_and_writes_nothing(tmp_path: Path):
    """Bytes that are not the catalog's are refused before anything is written."""
    _catalog, entry, file = _vera()

    with pytest.raises(FetchedContentMismatchError, match=file.sha256):
        store_fetched(root=tmp_path, entry=entry, file=file, content=b'not the font')

    assert list(tmp_path.rglob('*')) == []


def test_store_fetched_with_the_cache_disabled_refuses_clearly(tmp_path: Path):
    """An empty cache root has nowhere to store: a clear error, nothing written."""
    catalog, entry, file = _vera()
    content = _bundled(catalog=catalog, file=file).read_bytes()

    with pytest.raises(FontCacheDisabledError, match=FONT_CACHE_ROOT_VARIABLE):
        store_fetched(root=None, entry=entry, file=file, content=content)


def test_bundled_and_fetched_bytes_share_one_write_path(tmp_path: Path, mocker):
    """Invariant: caching a bundled file and storing a fetched one both write through the helper."""
    from glitchygames.fonts import font_cache

    written = mocker.spy(font_cache, '_write_atomically')
    catalog, entry, file = _vera()
    content = _bundled(catalog=catalog, file=file).read_bytes()

    ensure_cached(catalog=catalog, entry=entry, file=file, root=tmp_path / 'bundled')
    store_fetched(root=tmp_path / 'fetched', entry=entry, file=file, content=content)

    assert written.call_count == 2


def test_write_verified_checks_the_size_when_given(tmp_path: Path):
    """A pinned size that differs refuses even bytes with the right hash prefix of nothing."""
    import hashlib

    content = b'abc'
    digest = hashlib.sha256(content).hexdigest()
    with pytest.raises(FetchedContentMismatchError):
        write_verified(
            destination=tmp_path / 'x', content=content, sha256=digest, size=4, purpose='x'
        )
    assert not (tmp_path / 'x').exists()
    assert write_verified(
        destination=tmp_path / 'x', content=content, sha256=digest, size=3, purpose='x'
    ) == (tmp_path / 'x')
