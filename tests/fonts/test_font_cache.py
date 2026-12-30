"""Tests for glitchygames/fonts/font_cache.py: the hash-checked disk cache of font files."""

import hashlib
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest

from glitchygames.checks import required
from glitchygames.fonts.catalog import (
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFile,
    FontLicense,
    FontsourceSource,
    LicenseArtifact,
    download_url,
    engine_catalog,
)
from glitchygames.fonts.downloads import FONT_DOWNLOADS_VARIABLE, FontDownloadsDisabledError
from glitchygames.fonts.fetch import NO_REMOTE_SOURCE, FontClient, font_client
from glitchygames.fonts.font_cache import (
    FILL_PAUSE_SECONDS,
    FONT_CACHE_READ_ONLY_ROOT_VARIABLE,
    FONT_CACHE_ROOT_VARIABLE,
    CorruptBundledFontError,
    FetchedContentMismatchError,
    FontCacheDisabledError,
    FontCacheReadOnlyError,
    cached_font_path,
    clear,
    ensure_cached,
    fill,
    font_cache_root,
    inventory,
    read_only_root,
    reason_the_cache_cannot_store,
    store_fetched,
    verify,
    write_text_atomically,
    write_verified,
)
from glitchygames.fonts.font_licenses import store_artifact
from glitchygames.fonts.font_loader import CONSENT_FILE_NAME
from glitchygames.fonts.resolver import FontRequest
from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory
from tests.fonts.font_fixtures import engine_catalog_with_only_an_altered_vera
from tests.fonts.font_hosts import FontHosts

if TYPE_CHECKING:
    from glitchygames.fonts.catalog import FontSource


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


# The cache API: inventory, verify, clear, fill (rules 7 to 10)

# Stand-in font bytes for a face fetched through the host doubles: pinned, never parsed
STAND_IN_FONT_CONTENT = bytes(range(256)) * 8
STAND_IN_NOTICE_CONTENT = b'Test Sans\nCopyright 2026 The Test Sans Authors\n'
STAND_IN_NOTICE_ORIGIN = 'https://cdn.jsdelivr.net/gh/example/test-sans@v1.0/NOTICE'


def _sha256_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _stand_in_source(*, font_id: str) -> FontsourceSource:
    return FontsourceSource(
        kind='fontsource', font_id=font_id, version='5.0.0', subset='latin', weight=400,
        style='normal',
    )  # fmt: skip


def _stand_in_request(
    *,
    tmp_path: Path,
    font_id: str = 'test-sans-regular',
    with_notice: bool = True,
    fetch_only: bool = False,
    sources_kept: Literal['remote', 'bundled-and-remote', 'bundled-only'] = 'remote',
) -> FontRequest:
    """Make the request for a stand-in face whose file (and NOTICE) jsDelivr serves.

    Returns:
        The request, its catalog a folder of the test's own; with a bundled source, the file is
            also beside that catalog (and with ``bundled-only``, jsDelivr is not one of its
            sources).
    """
    catalog_folder = tmp_path / 'catalog'
    sources: tuple[FontSource, ...] = (_stand_in_source(font_id=font_id),)
    if sources_kept != 'remote':
        catalog_folder.mkdir(parents=True, exist_ok=True)
        (catalog_folder / f'{font_id}.ttf').write_bytes(STAND_IN_FONT_CONTENT)
        bundled = BundledSource(kind='bundled', path=f'{font_id}.ttf')
        sources = (bundled,) if sources_kept == 'bundled-only' else (bundled, *sources)
    file = FontFile(
        format='ttf',
        sha256=_sha256_of(STAND_IN_FONT_CONTENT),
        bytes=len(STAND_IN_FONT_CONTENT),
        sources=sources,
    )
    notice = LicenseArtifact(
        kind='notice',
        origin=STAND_IN_NOTICE_ORIGIN,
        sha256=_sha256_of(STAND_IN_NOTICE_CONTENT),
        bytes=len(STAND_IN_NOTICE_CONTENT),
    )
    entry = FontEntry(
        id=font_id,
        family='Test Sans',
        designer='Stand-in Designer',
        description='A stand-in face for the tests.',
        weight=400,
        italic=False,
        kinds=frozenset({'readable'}),
        scripts=frozenset({'Latn'}),
        license=FontLicense(spdx='OFL-1.1', text='OFL.txt'),
        files=(file,),
        fetch_only=fetch_only,
        required_artifacts=(notice,) if with_notice else (),
    )
    return FontRequest(
        catalog=FontCatalog(directory=catalog_folder, fonts=(entry,)), entry=entry, file=file
    )


def _served_hosts(*, request: FontRequest) -> FontHosts:
    """Make jsDelivr doubles serving a stand-in request's file (its last source) and NOTICE."""
    hosts = FontHosts()
    hosts.serve_jsdelivr(
        url=download_url(source=_stand_in_source(font_id=request.entry.id), file_format='ttf'),
        content=STAND_IN_FONT_CONTENT,
    )
    hosts.serve_jsdelivr(url=STAND_IN_NOTICE_ORIGIN, content=STAND_IN_NOTICE_CONTENT)
    return hosts


class _CountedClients:
    """A client factory over the host doubles that counts the clients it made."""

    def __init__(self, *, hosts: FontHosts) -> None:
        self.hosts = hosts
        self.made = 0

    def __call__(self) -> FontClient:
        self.made += 1
        return font_client(transport=self.hosts.transport())


def _vera_request(*, catalog: FontCatalog | None = None, font_id: str = 'vera') -> FontRequest:
    source = catalog if catalog is not None else engine_catalog()
    entry = required(source.entry(font_id=font_id), what=font_id)
    return FontRequest(catalog=source, entry=entry, file=entry.files[0])


def _cache_tree(*, root: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in sorted(root.rglob('*')) if path.is_file()}


def _cache_with_strays(*, root: Path) -> tuple[Path, Path, list[Path]]:
    """Cache Vera and Vera Bold, and add files of no cache shape beside them.

    Returns:
        Vera's cached file, Vera Bold's, and the stray files.
    """
    catalog = engine_catalog()
    vera = _vera_request()
    vera_bold = _vera_request(font_id='verabd')
    vera_path = _cached(catalog=catalog, entry=vera.entry, file=vera.file, root=root)
    bold_path = _cached(catalog=catalog, entry=vera_bold.entry, file=vera_bold.file, root=root)
    strays = [
        root / 'fonts' / 'vera' / 'notes.txt',
        root / 'fonts' / 'vera' / f'{vera.file.sha256[:16]}.ttf.writing-abc123',
        root / 'fonts' / 'vera' / 'not-hexadecimal!.ttf',
        root / 'fonts' / 'vera' / f'{vera.file.sha256[:15]}.ttf',
        root / 'fonts' / 'vera' / f'{vera.file.sha256[:16]}.png',
        root / 'fonts' / 'Not An Id' / f'{vera.file.sha256[:16]}.ttf',
        root / 'fonts' / 'vera' / 'nested' / f'{vera.file.sha256[:16]}.ttf',
        root / 'fonts' / CONSENT_FILE_NAME,
        root / 'other-game' / 'sounds' / '1' / 'tone.wav',
        root / 'foreign.ttf',
    ]
    for stray in strays:
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_bytes(b'not the cache')
    return vera_path, bold_path, strays


def test_inventory_of_a_root_that_does_not_exist_is_empty(tmp_path: Path):
    """No root, no files."""
    listed = inventory(root=tmp_path / 'absent', catalogs=(engine_catalog(),))
    assert listed.files == ()
    assert listed.artifacts == ()
    assert listed.total_bytes == 0


def test_inventory_lists_only_cache_shaped_files(tmp_path: Path):
    """A stray file, a foreign folder and a half-written temporary are never the cache's."""
    vera_path, bold_path, _strays = _cache_with_strays(root=tmp_path)

    listed = inventory(root=str(tmp_path), catalogs=(engine_catalog(),))

    assert listed.root == tmp_path
    assert [(item.font_id, item.format, item.path) for item in listed.files] == [
        ('vera', 'ttf', vera_path),
        ('verabd', 'ttf', bold_path),
    ]
    assert [item.size_bytes for item in listed.files] == [
        vera_path.stat().st_size,
        bold_path.stat().st_size,
    ]
    assert all(item.cataloged for item in listed.files)
    assert listed.total_bytes == vera_path.stat().st_size + bold_path.stat().st_size


def test_inventory_says_whether_a_catalog_names_each_file(tmp_path: Path):
    """A cache-shaped file no catalog given pins is listed, marked uncataloged."""
    vera = _vera_request()
    vera_path = _cached(catalog=vera.catalog, entry=vera.entry, file=vera.file, root=tmp_path)
    ghost = tmp_path / 'fonts' / 'ghost-face' / '0123456789abcdef.woff2'
    ghost.parent.mkdir(parents=True)
    ghost.write_bytes(b'a face no catalog lists any more')

    listed = inventory(root=tmp_path, catalogs=(engine_catalog(),))
    nothing_known = inventory(root=tmp_path, catalogs=())

    assert [(item.path, item.cataloged) for item in listed.files] == [
        (ghost, False),
        (vera_path, True),
    ]
    assert listed.files[0].format == 'woff2'
    assert [item.cataloged for item in nothing_known.files] == [False, False]


def test_inventory_lists_the_fetched_license_artifacts_apart(tmp_path: Path):
    """A face's fetched artifacts are the cache's too, listed beside its files."""
    request = _stand_in_request(tmp_path=tmp_path)
    notice = request.entry.required_artifacts[0]
    stored = store_artifact(
        root=tmp_path, entry=request.entry, artifact=notice, content=STAND_IN_NOTICE_CONTENT
    )
    temporary = stored.with_name(f'{stored.name}.writing-abc123')
    temporary.write_bytes(b'half')

    listed = inventory(root=tmp_path, catalogs=(request.catalog,))
    nothing_known = inventory(root=tmp_path, catalogs=())

    assert listed.files == ()
    assert [(item.font_id, item.path, item.cataloged) for item in listed.artifacts] == [
        ('test-sans-regular', stored, True)
    ]
    assert listed.artifacts[0].size_bytes == len(STAND_IN_NOTICE_CONTENT)
    assert listed.total_bytes == len(STAND_IN_NOTICE_CONTENT)
    assert [item.cataloged for item in nothing_known.artifacts] == [False]


def test_inventory_and_verify_write_nothing(tmp_path: Path):
    """Invariant: reading the cache leaves every file under the root as it was."""
    _cache_with_strays(root=tmp_path)
    before = _cache_tree(root=tmp_path)

    inventory(root=tmp_path, catalogs=(engine_catalog(),))
    verify(root=tmp_path, catalogs=(engine_catalog(),))

    assert _cache_tree(root=tmp_path) == before


def test_verify_finds_a_flipped_byte_and_a_truncated_file_and_leaves_both(tmp_path: Path):
    """Each damaged file is listed with why; nothing is removed or repaired."""
    vera_path, bold_path, _strays = _cache_with_strays(root=tmp_path)
    _flip_one_byte(path=vera_path)
    bold_path.write_bytes(bold_path.read_bytes()[:100])
    before = _cache_tree(root=tmp_path)

    report = verify(root=tmp_path, catalogs=(engine_catalog(),))

    assert report.checked == 2
    assert [damaged.path for damaged in report.damaged] == [vera_path, bold_path]
    assert 'SHA-256' in report.damaged[0].reason
    assert '100 bytes' in report.damaged[1].reason
    assert report.uncataloged == ()
    assert _cache_tree(root=tmp_path) == before


def test_verify_finds_nothing_damaged_in_a_sound_cache(tmp_path: Path):
    """Valid copies are checked and pass."""
    _cache_with_strays(root=tmp_path)
    report = verify(root=tmp_path, catalogs=(engine_catalog(),))
    assert report.checked == 2
    assert report.damaged == ()


def test_verify_lists_an_uncataloged_file_apart_not_as_damaged(tmp_path: Path):
    """A file no catalog pins cannot be checked: it is named apart."""
    _cache_with_strays(root=tmp_path)
    ghost = tmp_path / 'fonts' / 'ghost-face' / '0123456789abcdef.ttf'
    ghost.parent.mkdir(parents=True)
    ghost.write_bytes(b'a face no catalog lists any more')

    report = verify(root=tmp_path, catalogs=(engine_catalog(),))

    assert report.checked == 2
    assert report.damaged == ()
    assert report.uncataloged == (ghost,)


def test_verify_checks_the_fetched_artifacts(tmp_path: Path):
    """A fetched artifact altered on disk is damaged; an unknown one is uncataloged."""
    request = _stand_in_request(tmp_path=tmp_path)
    notice = request.entry.required_artifacts[0]
    stored = store_artifact(
        root=tmp_path, entry=request.entry, artifact=notice, content=STAND_IN_NOTICE_CONTENT
    )
    stored.write_bytes(STAND_IN_NOTICE_CONTENT.replace(b'2026', b'2025'))
    unknown = stored.with_name('fedcba9876543210-AUTHORS')
    unknown.write_bytes(b'someone')

    report = verify(root=tmp_path, catalogs=(request.catalog,))

    assert report.checked == 1
    assert [damaged.path for damaged in report.damaged] == [stored]
    assert report.uncataloged == (unknown,)


def test_verify_reports_a_file_that_cannot_be_read(tmp_path: Path, mocker):
    """A file locked or gone between listing and reading is damaged, with the reason."""
    vera = _vera_request()
    vera_path = _cached(catalog=vera.catalog, entry=vera.entry, file=vera.file, root=tmp_path)
    real_read_bytes = Path.read_bytes

    def read_bytes_refusing_vera(path: Path) -> bytes:
        if path == vera_path:
            message = 'locked by another process'
            raise PermissionError(message)
        return real_read_bytes(path)

    mocker.patch.object(Path, 'read_bytes', read_bytes_refusing_vera)
    report = verify(root=tmp_path, catalogs=(engine_catalog(),))

    assert [damaged.path for damaged in report.damaged] == [vera_path]
    assert 'cannot be read' in report.damaged[0].reason
    assert 'locked by another process' in report.damaged[0].reason


def test_clear_by_id_removes_only_that_faces_files_and_leaves_a_stray(tmp_path: Path):
    """A face's clear takes its cache files only: another face and every stray stay."""
    vera_path, bold_path, strays = _cache_with_strays(root=tmp_path)
    vera_size = vera_path.stat().st_size

    report = clear(root=tmp_path, font_ids=('VERA',))

    assert report.removed_files == 1
    assert report.freed_bytes == vera_size
    assert not vera_path.exists()
    assert bold_path.exists()
    assert all(stray.exists() for stray in strays)
    assert vera_path.parent.is_dir()  # it still holds the strays


def test_clear_removes_the_folders_it_empties(tmp_path: Path):
    """A face folder left empty goes, and so does the fonts folder; the root stays."""
    vera = _vera_request()
    vera_path = _cached(catalog=vera.catalog, entry=vera.entry, file=vera.file, root=tmp_path)
    request = _stand_in_request(tmp_path=tmp_path)
    store_artifact(
        root=tmp_path,
        entry=request.entry,
        artifact=request.entry.required_artifacts[0],
        content=STAND_IN_NOTICE_CONTENT,
    )

    expected_bytes = vera_path.stat().st_size + len(STAND_IN_NOTICE_CONTENT)

    report = clear(root=tmp_path, font_ids=('vera', 'test-sans-regular'))

    assert report.removed_files == 2
    assert report.freed_bytes == expected_bytes
    assert list(tmp_path.iterdir()) == []


def test_clear_of_everything_removes_every_cache_file_and_nothing_else(tmp_path: Path):
    """No ids: every cache file goes; the consent file and the strays stay."""
    vera_path, bold_path, strays = _cache_with_strays(root=tmp_path)
    total = vera_path.stat().st_size + bold_path.stat().st_size

    report = clear(root=tmp_path)

    assert report.removed_files == 2
    assert report.freed_bytes == total
    assert sorted(path for path in tmp_path.rglob('*') if path.is_file()) == sorted(strays)
    assert (tmp_path / 'fonts' / 'verabd').exists() is False


def test_clear_keeps_the_faces_it_is_told_to_keep(tmp_path: Path):
    """A face another game shares, named in keep_font_ids, survives a game's clear."""
    vera_path, bold_path, _strays = _cache_with_strays(root=tmp_path)

    kept = clear(root=tmp_path, font_ids=('vera', 'verabd'), keep_font_ids=('VERABD',))

    assert (kept.removed_files, vera_path.exists(), bold_path.exists()) == (1, False, True)

    removed = clear(root=tmp_path, font_ids=('verabd',))

    assert (removed.removed_files, bold_path.exists()) == (1, False)


def test_clear_of_everything_keeps_the_faces_it_is_told_to_keep(tmp_path: Path):
    """No ids but some kept: every other face goes."""
    vera_path, bold_path, _strays = _cache_with_strays(root=tmp_path)

    report = clear(root=tmp_path, keep_font_ids=('vera',))

    assert (report.removed_files, vera_path.exists(), bold_path.exists()) == (1, True, False)


def test_clear_of_a_root_that_does_not_exist_removes_nothing(tmp_path: Path):
    """Nothing to clear is no error."""
    report = clear(root=tmp_path / 'absent')
    assert (report.removed_files, report.freed_bytes) == (0, 0)


def test_inventory_of_some_faces_lists_only_theirs(tmp_path: Path):
    """A game's tool asks for its own faces: another face's files are left out (any case)."""
    vera_path, _bold_path, _strays = _cache_with_strays(root=tmp_path)
    request = _stand_in_request(tmp_path=tmp_path)
    artifact = store_artifact(
        root=tmp_path,
        entry=request.entry,
        artifact=request.entry.required_artifacts[0],
        content=STAND_IN_NOTICE_CONTENT,
    )

    listed = inventory(
        root=tmp_path,
        catalogs=(engine_catalog(), request.catalog),
        font_ids=('VERA', 'test-sans-regular'),
    )

    assert [item.path for item in listed.files] == [vera_path]
    assert [item.path for item in listed.artifacts] == [artifact]


def test_verify_of_some_faces_checks_only_theirs(tmp_path: Path):
    """Another face's damaged file is not reported, nor counted as checked."""
    vera_path, bold_path, _strays = _cache_with_strays(root=tmp_path)
    _flip_one_byte(path=bold_path)

    report = verify(root=tmp_path, catalogs=(engine_catalog(),), font_ids=('vera',))

    assert report.checked == 1
    assert report.damaged == ()
    _flip_one_byte(path=vera_path)
    damaged = verify(root=tmp_path, catalogs=(engine_catalog(),), font_ids=('vera',))
    assert [item.path for item in damaged.damaged] == [vera_path]


def test_clear_keeps_the_remembered_consent(tmp_path: Path):
    """The player's "don't ask again" answers are not cache content: no clear forgets them."""
    consent = tmp_path / 'fonts' / CONSENT_FILE_NAME
    write_text_atomically(destination=consent, text='never_ask = ["aonchlo-regular"]\n')

    clear(root=tmp_path)

    assert consent.read_text(encoding='utf-8') == 'never_ask = ["aonchlo-regular"]\n'


def test_fill_fetches_a_missing_font_then_a_second_fill_fetches_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The file and its NOTICE arrive through the doubles; a second fill counts them as kept."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path)
    hosts = _served_hosts(request=request)
    clients = _CountedClients(hosts=hosts)
    root = tmp_path / 'cache'

    first = fill(root=root, requests=(request,), client_factory=clients)

    assert first.fetched == ('test-sans-regular',)
    assert (first.already_kept, first.copied, first.failures) == ((), (), ())
    cached = cached_font_path(root=root, entry=request.entry, file=request.file)
    assert cached.read_bytes() == STAND_IN_FONT_CONTENT
    assert len(hosts.requested) == 2
    assert {item.font_id for item in inventory(root=root, catalogs=()).artifacts} == {
        'test-sans-regular'
    }

    second = fill(root=root, requests=(request,), client_factory=clients)

    assert second.already_kept == ('test-sans-regular',)
    assert (second.fetched, second.copied, second.failures) == ((), (), ())
    assert len(hosts.requested) == 2
    assert clients.made == 1


def test_fill_copies_a_bundled_face_without_a_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A face with a bundled file (the core, until it downloads on demand) is copied."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    clients = _CountedClients(hosts=FontHosts())
    vera = _vera_request()

    report = fill(root=tmp_path, requests=(vera, vera), client_factory=clients)

    assert report.copied == ('vera',)
    assert (report.fetched, report.already_kept, report.failures) == ((), (), ())
    assert cached_font_path(root=tmp_path, entry=vera.entry, file=vera.file).is_file()
    assert clients.made == 0
    again = fill(root=tmp_path, requests=(vera,), client_factory=clients)
    assert again.already_kept == ('vera',)


def test_fill_fetches_what_a_copied_bundled_face_still_lacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A copied file whose fetched artifact is missing: only the artifact is downloaded."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    for sources_kept in ('bundled-and-remote', 'bundled-only'):
        folder = tmp_path / sources_kept
        request = _stand_in_request(tmp_path=folder, sources_kept=sources_kept)
        hosts = _served_hosts(request=request)
        root = folder / 'cache'

        report = fill(root=root, requests=(request,), client_factory=_CountedClients(hosts=hosts))

        assert report.fetched == ('test-sans-regular',), sources_kept
        assert (report.copied, report.failures) == ((), ()), sources_kept
        assert hosts.requested == [STAND_IN_NOTICE_ORIGIN], sources_kept
        again = fill(root=root, requests=(request,), client_factory=_CountedClients(hosts=hosts))
        assert again.already_kept == ('test-sans-regular',), sources_kept


def test_fill_leaves_a_valid_cached_file_and_fetches_only_its_missing_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A bundled face already cached but lacking its artifact is not copied again."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path, sources_kept='bundled-only')
    hosts = _served_hosts(request=request)
    root = tmp_path / 'cache'
    cached = cached_font_path(root=root, entry=request.entry, file=request.file)
    cached.parent.mkdir(parents=True)
    cached.write_bytes(STAND_IN_FONT_CONTENT)
    os.utime(cached, ns=(1_000_000_000, 1_000_000_000))

    report = fill(root=root, requests=(request,), client_factory=_CountedClients(hosts=hosts))

    assert report.fetched == ('test-sans-regular',)
    assert hosts.requested == [STAND_IN_NOTICE_ORIGIN]
    assert cached.stat().st_mtime_ns == 1_000_000_000


def test_fill_names_the_missing_artifact_of_a_copied_face_when_it_cannot_be_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The failure is the artifact's own (its URL and the host's answer), not the font file's."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path, sources_kept='bundled-only')

    report = fill(
        root=tmp_path / 'cache',
        requests=(request,),
        client_factory=_CountedClients(hosts=FontHosts()),
    )

    assert [failure.font_id for failure in report.failures] == ['test-sans-regular']
    reasons = report.failures[0].reasons
    assert all(STAND_IN_NOTICE_ORIGIN in reason and '404' in reason for reason in reasons)
    assert NO_REMOTE_SOURCE not in ' '.join(reasons)


def test_fill_reports_a_cache_that_cannot_be_written_in_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker
):
    """A bundled face whose copy cannot be written fails with that reason, with no download."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    mocker.patch(
        'glitchygames.fonts.font_cache._write_atomically', side_effect=OSError('the disk is full')
    )
    for sources_kept in ('bundled-only', 'bundled-and-remote'):
        folder = tmp_path / sources_kept
        request = _stand_in_request(tmp_path=folder, sources_kept=sources_kept, with_notice=False)
        hosts = _served_hosts(request=request)
        clients = _CountedClients(hosts=hosts)

        report = fill(root=folder / 'cache', requests=(request,), client_factory=clients)

        assert [failure.font_id for failure in report.failures] == ['test-sans-regular']
        reason = report.failures[0].reasons[0]
        assert 'not writable' in reason, sources_kept
        assert 'the disk is full' in reason, sources_kept
        assert (report.copied, report.fetched) == ((), ()), sources_kept
        assert clients.made == 0, sources_kept


def test_fill_paces_its_session_through_the_engine_clock_until_it_is_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker
):
    """Fill steps the session and waits between steps only through glitchygames.clock."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path)
    hosts = _served_hosts(request=request)
    hosts.pace_bodies()
    released_per_pause = mocker.patch(
        'glitchygames.clock.raw_sleep', side_effect=lambda _seconds: hosts.release_chunk()
    )

    report = fill(
        root=tmp_path / 'cache', requests=(request,), client_factory=_CountedClients(hosts=hosts)
    )

    assert report.fetched == ('test-sans-regular',)
    assert released_per_pause.call_count >= hosts.chunks_served
    assert all(call.args[0] == FILL_PAUSE_SECONDS for call in released_per_pause.call_args_list)


def test_fill_with_the_variable_never_refuses_before_any_connection(tmp_path: Path):
    """GLITCHYGAMES_FONT_DOWNLOADS=never (the harness's) stops a fill before anything happens."""
    request = _stand_in_request(tmp_path=tmp_path)
    hosts = _served_hosts(request=request)
    clients = _CountedClients(hosts=hosts)

    with pytest.raises(FontDownloadsDisabledError, match=FONT_DOWNLOADS_VARIABLE):
        fill(root=tmp_path / 'cache', requests=(request, _vera_request()), client_factory=clients)

    assert clients.made == 0
    assert hosts.requested == []
    assert not (tmp_path / 'cache').exists()


def test_fill_downloads_whatever_the_font_downloads_flag_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker
):
    """Decision 7: only the variable is asked, never the full gate (the flag, headless, ...)."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    full_gate = mocker.patch(
        'glitchygames.fonts.downloads.reason_font_downloads_are_off',
        return_value='--no-font-downloads was given',
    )
    request = _stand_in_request(tmp_path=tmp_path)

    report = fill(
        root=tmp_path / 'cache',
        requests=(request,),
        client_factory=_CountedClients(hosts=_served_hosts(request=request)),
    )

    assert report.fetched == ('test-sans-regular',)
    full_gate.assert_not_called()


def test_fill_with_the_cache_disabled_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """An empty cache root has nowhere to fill: refused before any connection."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path)
    clients = _CountedClients(hosts=_served_hosts(request=request))

    with pytest.raises(FontCacheDisabledError, match=FONT_CACHE_ROOT_VARIABLE):
        fill(root=None, requests=(request,), client_factory=clients)

    assert clients.made == 0


def test_fill_returns_each_failure_with_its_font_and_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A font no source gives is in the result, never only a log line; the rest still arrive."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    served = _stand_in_request(tmp_path=tmp_path)
    unserved = _stand_in_request(tmp_path=tmp_path, font_id='other-sans-regular', with_notice=False)
    hosts = _served_hosts(request=served)

    report = fill(
        root=tmp_path / 'cache',
        requests=(served, unserved),
        client_factory=_CountedClients(hosts=hosts),
    )

    assert report.fetched == ('test-sans-regular',)
    assert [failure.font_id for failure in report.failures] == ['other-sans-regular']
    assert '404' in report.failures[0].reasons[0]


def test_fill_refuses_a_fetch_only_face_without_its_terms_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A fetch-only face needs the operator's yes (accepted_terms): without it, no connection."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path, fetch_only=True)
    hosts = _served_hosts(request=request)
    clients = _CountedClients(hosts=hosts)
    root = tmp_path / 'cache'

    refused = fill(root=root, requests=(request,), client_factory=clients)

    assert refused.terms_not_accepted == ('test-sans-regular',)
    assert (refused.fetched, refused.failures) == ((), ())
    assert hosts.requested == []

    accepted = fill(
        root=root,
        requests=(request,),
        client_factory=clients,
        accepted_terms=frozenset({'test-sans-regular'}),
    )

    assert accepted.fetched == ('test-sans-regular',)
    assert accepted.terms_not_accepted == ()


def test_fill_reports_a_corrupt_bundled_file_as_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A bundled file that is not its pin cannot be copied: named in the result, not raised."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    broken = engine_catalog_with_only_an_altered_vera(folder=tmp_path / 'altered')
    clients = _CountedClients(hosts=FontHosts())

    report = fill(
        root=tmp_path / 'cache', requests=(_vera_request(catalog=broken),), client_factory=clients
    )

    assert [failure.font_id for failure in report.failures] == ['vera']
    assert 'does not have the catalog SHA-256' in report.failures[0].reasons[0]
    assert report.copied == ()
    assert clients.made == 0


def test_fill_writes_only_under_the_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Invariant (decision 8): every file a fill writes is under the root it was given."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path)
    root = tmp_path / 'cache'
    outside_before = {path for path in tmp_path.rglob('*') if path.is_file()}

    fill(
        root=root,
        requests=(request, _vera_request()),
        client_factory=_CountedClients(hosts=_served_hosts(request=request)),
    )

    written = {path for path in tmp_path.rglob('*') if path.is_file()} - outside_before
    assert written
    assert all(path.is_relative_to(root) for path in written)


# --- rule 11: a read-only root


def _read_only(*, monkeypatch: pytest.MonkeyPatch, folder: Path) -> Path:
    """Name a folder the read-only root; the folder is made.

    Returns:
        The folder.
    """
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, str(folder))
    return folder


def _every_file(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob('*') if path.is_file())


@pytest.mark.parametrize('configured', [None, ''], ids=['unset', 'empty'])
def test_no_read_only_root_unless_one_is_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, configured: str | None
):
    """Unset or empty: no folder is read-only, and a root stores."""
    if configured is None:
        monkeypatch.delenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, configured)

    assert read_only_root() is None
    assert reason_the_cache_cannot_store(root=tmp_path) is None


def test_the_read_only_root_and_every_folder_in_it_cannot_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """The named folder and any root inside it are read-only; a folder beside it is not."""
    folder = _read_only(monkeypatch=monkeypatch, folder=tmp_path / 'filled')

    assert read_only_root() == folder
    for root in (folder, folder / 'inner', tmp_path / 'filled' / '..' / 'filled'):
        reason = reason_the_cache_cannot_store(root=root)
        assert reason is not None
        assert FONT_CACHE_READ_ONLY_ROOT_VARIABLE in reason
    assert reason_the_cache_cannot_store(root=tmp_path / 'filled-too') is None
    assert reason_the_cache_cannot_store(root=tmp_path) is None


def test_a_disabled_cache_cannot_store_either():
    """No root: the reason names the empty root variable."""
    reason = reason_the_cache_cannot_store(root=None)

    assert reason is not None
    assert FONT_CACHE_ROOT_VARIABLE in reason


def test_a_read_only_root_reads_the_copy_of_a_face_with_no_bundled_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A downloaded face (no bundled source) already in the read-only root is what a lookup gets."""
    request = _stand_in_request(tmp_path=tmp_path)
    root = tmp_path / 'filled'
    stored = store_fetched(
        root=root, entry=request.entry, file=request.file, content=STAND_IN_FONT_CONTENT
    )
    _read_only(monkeypatch=monkeypatch, folder=root)

    found = ensure_cached(
        catalog=request.catalog, entry=request.entry, file=request.file, root=root
    )

    assert found == stored


def test_a_read_only_root_without_the_downloaded_face_has_no_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """No bundled source and no copy: no path (the face is missing), and nothing written."""
    request = _stand_in_request(tmp_path=tmp_path)
    root = _read_only(monkeypatch=monkeypatch, folder=tmp_path / 'filled')

    found = ensure_cached(
        catalog=request.catalog, entry=request.entry, file=request.file, root=root
    )

    assert found is None
    assert _every_file(root) == []


def test_a_read_only_root_reads_a_bundled_face_in_place_though_it_holds_a_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A bundled face reads the package's file whether the root is read-only or absent."""
    catalog, entry, file = _vera()
    root = tmp_path / 'filled'
    _cached(catalog=catalog, entry=entry, file=file, root=root)
    _read_only(monkeypatch=monkeypatch, folder=root)

    assert ensure_cached(catalog=catalog, entry=entry, file=file, root=root) == _bundled(
        catalog=catalog, file=file
    )


def test_a_read_only_root_still_refuses_a_damaged_bundled_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """Rule 3 holds: a bundled file of another hash raises, though the root holds a good copy."""
    catalog, entry, file = _vera()
    root = tmp_path / 'filled'
    _cached(catalog=catalog, entry=entry, file=file, root=root)
    altered_catalog = engine_catalog_with_only_an_altered_vera(folder=tmp_path / 'altered')
    altered_entry = required(altered_catalog.entry(font_id='vera'), what='vera')
    _read_only(monkeypatch=monkeypatch, folder=root)

    with pytest.raises(CorruptBundledFontError):
        ensure_cached(
            catalog=altered_catalog, entry=altered_entry, file=altered_entry.files[0], root=root
        )


def test_a_damaged_copy_in_a_read_only_root_is_left_and_the_bundled_file_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """Rule 3's repair is a write: under a read-only root the bundled file is read instead."""
    catalog, entry, file = _vera()
    root = tmp_path / 'filled'
    cached = _cached(catalog=catalog, entry=entry, file=file, root=root)
    _flip_one_byte(path=cached)
    damaged = cached.read_bytes()
    _read_only(monkeypatch=monkeypatch, folder=root)

    assert ensure_cached(catalog=catalog, entry=entry, file=file, root=root) == _bundled(
        catalog=catalog, file=file
    )
    assert cached.read_bytes() == damaged


def test_storing_a_fetched_file_in_a_read_only_root_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A store names the read-only variable, writes nothing, and is an OSError to its callers."""
    catalog, entry, file = _vera()
    root = _read_only(monkeypatch=monkeypatch, folder=tmp_path / 'filled')
    content = _bundled(catalog=catalog, file=file).read_bytes()

    with pytest.raises(FontCacheReadOnlyError, match=FONT_CACHE_READ_ONLY_ROOT_VARIABLE):
        store_fetched(root=root, entry=entry, file=file, content=content)

    assert issubclass(FontCacheReadOnlyError, OSError)
    assert _every_file(root) == []


def test_storing_an_artifact_in_a_read_only_root_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A fetched license artifact is refused as a font file is."""
    request = _stand_in_request(tmp_path=tmp_path)
    (artifact,) = (item for item in request.entry.required_artifacts if item.is_fetched)
    root = _read_only(monkeypatch=monkeypatch, folder=tmp_path / 'filled')

    with pytest.raises(FontCacheReadOnlyError):
        store_artifact(root=root, entry=request.entry, artifact=artifact, content=b'notice')

    assert _every_file(root) == []


def test_every_write_under_a_read_only_root_is_refused_where_it_is_made(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """Invariant: the one write (rule 4) refuses any path under the read-only root.

    The consent file's write is the cache's only other write, and goes through it too.
    """
    root = _read_only(monkeypatch=monkeypatch, folder=tmp_path / 'filled')

    with pytest.raises(FontCacheReadOnlyError):
        write_text_atomically(destination=root / 'fonts' / CONSENT_FILE_NAME, text='never_ask = []')
    with pytest.raises(FontCacheReadOnlyError):
        write_verified(
            destination=root / 'anywhere' / 'file.bin',
            content=b'bytes',
            sha256=_sha256_of(b'bytes'),
            purpose='a test file',
        )

    assert _every_file(root) == []


def test_a_root_of_the_tests_own_beside_a_read_only_one_stores(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A test that stores a font uses its own root, which the read-only root does not cover."""
    catalog, entry, file = _vera()
    _read_only(monkeypatch=monkeypatch, folder=tmp_path / 'filled')
    own_root = tmp_path / 'own'
    content = _bundled(catalog=catalog, file=file).read_bytes()

    stored = store_fetched(root=own_root, entry=entry, file=file, content=content)

    assert stored.read_bytes() == content


def test_fill_into_a_read_only_root_is_refused_before_anything(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A fill has nowhere to write: refused before a copy or a client."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    request = _stand_in_request(tmp_path=tmp_path, sources_kept='bundled-and-remote')
    clients = _CountedClients(hosts=_served_hosts(request=request))
    root = _read_only(monkeypatch=monkeypatch, folder=tmp_path / 'filled')

    with pytest.raises(FontCacheReadOnlyError, match=FONT_CACHE_READ_ONLY_ROOT_VARIABLE):
        fill(root=root, requests=(request,), client_factory=clients)

    assert clients.made == 0
    assert _every_file(root) == []


def test_clear_of_a_read_only_root_is_refused_and_removes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A clear removes files: under a read-only root, none."""
    catalog, entry, file = _vera()
    root = tmp_path / 'filled'
    cached = _cached(catalog=catalog, entry=entry, file=file, root=root)
    _read_only(monkeypatch=monkeypatch, folder=root)

    with pytest.raises(FontCacheReadOnlyError):
        clear(root=root)

    assert _every_file(root) == [cached]
