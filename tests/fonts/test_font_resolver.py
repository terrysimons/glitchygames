"""Tests for glitchygames/fonts/resolver.py: finding a font file by name, game catalog first."""

import argparse
import hashlib
import itertools
import logging
import re
import shutil
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest
from pydantic import ValidationError

from glitchygames.fonts import resolver
from glitchygames.fonts.capabilities import FrontEndCapabilities, probe_file_path
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFile,
    FontsourceSource,
    LicenseArtifact,
    engine_catalog,
    load_catalog,
)
from glitchygames.fonts.credits import UnknownFontError
from glitchygames.fonts.fallback import pygame_default_font_path
from glitchygames.fonts.font_cache import (
    FONT_CACHE_ROOT_VARIABLE,
    CorruptBundledFontError,
    store_fetched,
)
from glitchygames.fonts.font_licenses import store_artifact
from glitchygames.fonts.font_manager import FontManager
from glitchygames.fonts.resolver import (
    GAME_FONT_CATALOG,
    FontRecord,
    FontRequest,
    GameFontCatalogError,
    PinnedFontProblem,
    catalog_faces,
    declared_font_ids,
    face_request,
    game_catalog,
    game_font_package,
    missing_fonts,
    pin_fonts,
    pinned_font_refusal,
    resolve_font,
    resolve_font_file,
)
from glitchygames.scenes import Scene
from tests.fonts.font_fixtures import engine_catalog_with_only_an_altered_vera

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pytest_mock import MockerFixture

ENGINE_FOLDER = ENGINE_CATALOG_PATH.parent
_PACKAGE_COUNTER = itertools.count()

# The stand-in game's catalog: id ``vera`` pointing at a copy of VeraBd (a different file from
# the engine's Vera, so the test can tell whose file was resolved).
GAME_CATALOG_TEXT = """
[[font]]
id = "vera"
family = "Stand-in Game Sans"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 700
italic = false
kinds = ["readable"]
scripts = ["Latn"]

[font.license]
spdx = "Bitstream-Vera"
text = "COPYRIGHT.TXT"

[[font.files]]
format = "ttf"
sha256 = "cc037385e4d55bfde89b13e03091ee93bf40c0c52ddd391ff031ab276f13b8e9"
bytes = 58716

[[font.files.sources]]
kind = "bundled"
path = "VeraBd.ttf"
"""


def unavailable_notes(*, caplog: pytest.LogCaptureFixture, piece: str) -> list[int]:
    """List the levels of the resolver's records holding a piece of text.

    A face not on disk is noted at INFO only: the fallback chain's WARNING is the one line it
    gets (glitchygames/fonts/fallback.py, rule 5).

    Returns:
        Their levels, in order.
    """
    return [
        record.levelno
        for record in caplog.records
        if record.name == 'game.fonts' and piece in record.getMessage()
    ]


# The one WARNING of a game face the engine's face of that id stands in for
GIVE_WAY_WORDS = "drawn with the engine's face of that id"


def _engine_vera_path() -> Path:
    return ENGINE_FOLDER / 'bitstream_vera' / 'Vera.ttf'


@pytest.fixture
def game_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Make a stand-in game package on the import path, with a font catalog naming ``vera``.

    Yields:
        str: The package name.
    """
    name = f'standin_game_{next(_PACKAGE_COUNTER)}'
    package_folder = tmp_path / name
    fonts_folder = package_folder / 'fonts'
    fonts_folder.mkdir(parents=True)
    (package_folder / '__init__.py').write_text('', encoding='utf-8')
    (fonts_folder / 'catalog.toml').write_text(GAME_CATALOG_TEXT, encoding='utf-8')
    shutil.copy(ENGINE_FOLDER / 'bitstream_vera' / 'VeraBd.ttf', fonts_folder / 'VeraBd.ttf')
    shutil.copy(ENGINE_FOLDER / 'bitstream_vera' / 'COPYRIGHT.TXT', fonts_folder / 'COPYRIGHT.TXT')
    monkeypatch.syspath_prepend(str(tmp_path))
    yield name
    sys.modules.pop(name, None)


def _game_font_file(*, tmp_path: Path, package: str) -> Path:
    return tmp_path / package / 'fonts' / 'VeraBd.ttf'


def test_engine_font_resolves_to_the_bundled_file():
    """With no game package, ``vera`` is the engine's bundled Vera (no disk cache in tests)."""
    assert resolve_font_file(font_name='vera', game_package=None) == _engine_vera_path()


def test_font_name_is_case_insensitive():
    """The catalog lookup ignores case, so the resolver does too."""
    assert resolve_font_file(font_name='VERA', game_package=None) == _engine_vera_path()


def test_unknown_name_resolves_to_none():
    """No catalog has the name."""
    assert resolve_font_file(font_name='no-such-font', game_package=None) is None


def test_engine_font_resolves_into_the_cache_when_one_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The cache root is read at call time: a set variable gives a cached copy."""
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(tmp_path / 'cache'))
    result = resolve_font_file(font_name='vera', game_package=None)
    assert result is not None
    assert (tmp_path / 'cache') in result.parents
    assert result.read_bytes() == _engine_vera_path().read_bytes()


def test_game_catalog_is_none_without_a_package():
    """None as the package means no game step."""
    assert game_catalog(game_package=None) is None


def test_game_catalog_is_none_for_a_package_that_cannot_be_imported():
    """A package that does not exist has no catalog (and logs nothing)."""
    assert game_catalog(game_package='no_such_game_package_anywhere') is None


def test_game_catalog_is_none_for_a_game_run_as_a_script(monkeypatch: pytest.MonkeyPatch):
    """A game run as ``python script.py`` is package ``__main__``, which has no import spec.

    ``importlib.resources.files`` raises TypeError for it (found in a Bitmappy recording run).
    """
    script_module = types.ModuleType('standin_script_main')
    script_module.__spec__ = None
    monkeypatch.setitem(sys.modules, 'standin_script_main', script_module)

    assert game_catalog(game_package='standin_script_main') is None


def test_game_catalog_is_none_for_a_package_without_fonts(tmp_path: Path, monkeypatch):
    """Most games ship no fonts: absent catalog, no log."""
    name = f'standin_plain_{next(_PACKAGE_COUNTER)}'
    (tmp_path / name).mkdir()
    (tmp_path / name / '__init__.py').write_text('', encoding='utf-8')
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        assert game_catalog(game_package=name) is None
    finally:
        sys.modules.pop(name, None)


def test_game_catalog_loads_the_games_catalog(game_package: str):
    """The game's ``fonts/catalog.toml`` is loaded."""
    catalog = game_catalog(game_package=game_package)
    assert catalog is not None
    assert [entry.id for entry in catalog.fonts] == ['vera']
    assert GAME_FONT_CATALOG == 'fonts/catalog.toml'


def test_game_entry_wins_over_the_engine_entry(tmp_path: Path, game_package: str):
    """The game's ``vera`` (a copy of VeraBd) is resolved, not the engine's."""
    result = resolve_font_file(font_name='vera', game_package=game_package)
    assert result == _game_font_file(tmp_path=tmp_path, package=game_package)
    assert result != _engine_vera_path()


def test_game_package_none_skips_the_game_step(game_package: str):
    """Even with a game on the import path, no package means the engine's file."""
    assert resolve_font_file(font_name='vera', game_package=None) == _engine_vera_path()


def test_game_without_the_name_falls_to_the_engine(game_package: str):
    """A name only the engine has is the engine's, with no log."""
    result = resolve_font_file(font_name='verabd', game_package=game_package)
    assert result == ENGINE_FOLDER / 'bitstream_vera' / 'VeraBd.ttf'


@pytest.mark.expected_log('WARNING', 'game.fonts', GIVE_WAY_WORDS, count=1)
def test_altered_game_file_logs_once_and_falls_to_the_engine(tmp_path: Path, game_package: str):
    """A game file whose hash differs logs one warning and the engine's Vera is used."""
    _game_font_file(tmp_path=tmp_path, package=game_package).write_bytes(b'not the font')
    result = resolve_font_file(font_name='vera', game_package=game_package)
    assert result == _engine_vera_path()


@pytest.mark.expected_log('WARNING', 'game.fonts', GIVE_WAY_WORDS, count=1)
def test_game_file_missing_logs_once_and_falls_to_the_engine(tmp_path: Path, game_package: str):
    """A catalog naming a file that is not there: ensure_cached finds no path for any file."""
    _game_font_file(tmp_path=tmp_path, package=game_package).unlink()
    assert resolve_font_file(font_name='vera', game_package=game_package) == _engine_vera_path()


# The game's unreadable catalog's own line (one per game per engine context)
UNREADABLE_CATALOG_WORDS = 'Font catalog '


@pytest.mark.expected_log('WARNING', 'game.fonts', UNREADABLE_CATALOG_WORDS, count=1)
def test_an_unreadable_game_catalog_is_warned_once_naming_it_and_why(
    tmp_path: Path, game_package: str, caplog: pytest.LogCaptureFixture
):
    """A game catalog that is not valid TOML: one WARNING of its own, each name noted at INFO.

    Resolving, planning and listing faces all read the catalog; the engine's faces answer, and no
    name gets a WARNING for a face the game never had.
    """
    catalog_file = _game_font_file(tmp_path=tmp_path, package=game_package).parent / 'catalog.toml'
    catalog_file.write_text('this is = = not toml', encoding='utf-8')

    with caplog.at_level(logging.INFO, logger='game.fonts'):
        vera = resolve_font_file(font_name='vera', game_package=game_package)
        silkscreen = resolve_font_file(font_name='silkscreen-regular', game_package=game_package)
        requests = missing_fonts(font_ids=['vera'], game_package=game_package)
        faces = catalog_faces(game_package=game_package)

    assert vera == _engine_vera_path()
    assert silkscreen is not None
    assert requests == ()
    assert [catalog for catalog, _entry in faces] == [engine_catalog()] * len(faces)
    (warning,) = [record for record in caplog.records if record.levelno >= logging.WARNING]
    message = warning.getMessage()
    assert f'{game_package}/{GAME_FONT_CATALOG}' in message
    assert 'cannot be read' in message
    assert 'Invalid' in message or 'Expected' in message or 'line 1' in message
    notes = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.INFO and 'cannot be read' in record.getMessage()
    ]
    assert any("'vera'" in note for note in notes)
    assert any("'silkscreen-regular'" in note for note in notes)


@pytest.mark.expected_log('WARNING', 'game.fonts', GIVE_WAY_WORDS, count=1)
def test_game_entry_with_no_usable_file_logs_once_and_falls_to_the_engine(
    game_package: str, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
):
    """A game entry none of whose files gives a path: the engine's face draws, one WARNING."""
    engine_vera = _engine_vera_path()
    mocker.patch.object(
        resolver,
        'ensure_cached',
        side_effect=lambda *, catalog, **_keywords: (
            None if catalog.directory != ENGINE_CATALOG_PATH.parent else engine_vera
        ),
    )

    with caplog.at_level(logging.INFO, logger='game.fonts'):
        assert resolve_font_file(font_name='vera', game_package=game_package) == engine_vera

    assert unavailable_notes(caplog=caplog, piece='not on disk') == [logging.INFO, logging.WARNING]


def test_a_probe_failure_is_not_blamed_on_the_games_font(
    game_package: str, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
):
    """A capability probe that cannot run (its file missing) propagates as the engine's failure.

    The probe belongs to the engine, not the game: no "Game ... font failed" warning is logged.
    """
    mocker.patch.object(
        resolver, 'front_end_capabilities', side_effect=FileNotFoundError('probe/catalog.toml')
    )
    caplog.clear()

    with pytest.raises(FileNotFoundError, match='probe'):
        resolve_font_file(font_name='vera', game_package=game_package)

    assert [record for record in caplog.records if record.levelname == 'WARNING'] == []


def test_engine_corruption_propagates(monkeypatch: pytest.MonkeyPatch):
    """A broken engine install is not hidden."""

    def corrupt(**_keywords: object) -> Path:
        message = 'corrupt'
        raise CorruptBundledFontError(message)

    monkeypatch.setattr(resolver, 'ensure_cached', corrupt)
    with pytest.raises(CorruptBundledFontError):
        resolve_font_file(font_name='vera', game_package=None)


def test_engine_entry_with_no_usable_file_is_none(monkeypatch: pytest.MonkeyPatch):
    """An engine entry none of whose files has a path resolves to None, quietly."""
    monkeypatch.setattr(resolver, 'ensure_cached', lambda **_keywords: None)
    assert resolve_font_file(font_name='vera', game_package=None) is None


def test_files_are_tried_in_ttf_otf_woff_order_and_woff2_is_skipped(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
):
    """Where WOFF2 does not load, the first of ttf, otf, woff wins; no woff2."""
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=False, shapes_text=False),
    )
    entry = engine_catalog().entry(font_id='vera')
    assert entry is not None
    template = entry.files[0]
    files = tuple(
        template.model_copy(update={'format': file_format})
        for file_format in ('woff2', 'woff', 'otf', 'ttf')
    )
    asked: list[str] = []

    def fake_ensure(*, file, **_keywords: object) -> Path | None:
        asked.append(file.format)
        return Path('/found') if file.format == 'otf' else None

    monkeypatch.setattr(resolver, 'ensure_cached', fake_ensure)
    patched = entry.model_copy(update={'files': files})
    catalog = engine_catalog().model_copy(update={'fonts': (patched,)})
    monkeypatch.setattr(resolver, 'engine_catalog', lambda: catalog)
    assert resolve_font_file(font_name='vera', game_package=None) == Path('/found')
    assert asked == ['ttf', 'otf']


# One entry listing the probe's WOFF2 and TTF (the catalog tool refuses two files under one id, so
# this catalog is written here, with the real hashes and sizes of the probe files).
BOTH_FORMATS_CATALOG_TEXT = """
[[font]]
id = "probe-both"
family = "GlitchyGames Probe"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = []

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.files]]
format = "ttf"
sha256 = "{ttf_sha256}"
bytes = {ttf_bytes}

[[font.files.sources]]
kind = "bundled"
path = "probe.ttf"

[[font.files]]
format = "woff2"
sha256 = "{woff2_sha256}"
bytes = {woff2_bytes}

[[font.files.sources]]
kind = "bundled"
path = "probe.woff2"
"""


@pytest.mark.parametrize(('loads_woff2', 'expected_suffix'), [(True, '.woff2'), (False, '.ttf')])
def test_woff2_is_preferred_only_where_it_loads(
    tmp_path: Path,
    mocker: MockerFixture,
    *,
    loads_woff2: bool,
    expected_suffix: str,
):
    """An entry with WOFF2 and TTF files resolves to the WOFF2 only when the front end loads it."""
    ttf_source = probe_file_path(font_id='probe-ttf')
    woff2_source = probe_file_path(font_id='probe-woff2')
    shutil.copy(ttf_source, tmp_path / 'probe.ttf')
    shutil.copy(woff2_source, tmp_path / 'probe.woff2')
    shutil.copy(ttf_source.parent / 'OFL.txt', tmp_path / 'OFL.txt')
    (tmp_path / 'catalog.toml').write_text(
        BOTH_FORMATS_CATALOG_TEXT.format(
            ttf_sha256=hashlib.sha256(ttf_source.read_bytes()).hexdigest(),
            ttf_bytes=ttf_source.stat().st_size,
            woff2_sha256=hashlib.sha256(woff2_source.read_bytes()).hexdigest(),
            woff2_bytes=woff2_source.stat().st_size,
        ),
        encoding='utf-8',
    )
    catalog = load_catalog(path=tmp_path / 'catalog.toml')
    mocker.patch.object(resolver, 'engine_catalog', return_value=catalog)
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=loads_woff2, shapes_text=False),
    )
    result = resolve_font_file(font_name='probe-both', game_package=None)
    assert result is not None
    assert result.suffix == expected_suffix


@pytest.mark.parametrize(
    ('loads_woff2', 'expected'),
    [(True, ('woff2', 'ttf', 'otf', 'woff')), (False, ('ttf', 'otf', 'woff'))],
)
def test_preferred_formats_order_follows_the_capability(
    mocker: MockerFixture, *, loads_woff2: bool, expected: tuple[str, ...]
):
    """The order is woff2, ttf, otf, woff where WOFF2 loads, else ttf, otf, woff."""
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=loads_woff2, shapes_text=False),
    )
    assert resolver.preferred_formats() == expected


# ---------------------------------------------------------------------------------------------
# Refusing a face whose license artifacts are not all verified, and planning what is missing
# ---------------------------------------------------------------------------------------------

CREDIT_BYTES = b'Copyright 2026 A. Author. Licensed under the SIL OFL 1.1.\n'
FONTSOURCE = FontsourceSource(
    kind='fontsource', font_id='vera', version='1.0.0', subset='latin', weight=400, style='normal'
)


def _fetched_artifact() -> LicenseArtifact:
    return LicenseArtifact(
        kind='license-text',
        origin='https://example.test/OFL.txt',
        sha256=hashlib.sha256(CREDIT_BYTES).hexdigest(),
        bytes=len(CREDIT_BYTES),
    )


def _engine_vera_entry() -> FontEntry:
    entry = engine_catalog().entry(font_id='vera')
    assert entry is not None
    return entry


def _with_remote_source(*, file: FontFile) -> FontFile:
    """Give a bundled file a Fontsource source as well."""
    return file.model_copy(update={'sources': (*file.sources, FONTSOURCE)})


def _remote_only_file(*, file_format: Literal['ttf', 'woff2'], content: bytes) -> FontFile:
    """Pin a stand-in file that is only downloadable (its bytes are pinned, never parsed)."""
    return FontFile(
        format=file_format,
        sha256=hashlib.sha256(content).hexdigest(),
        bytes=len(content),
        sources=(FONTSOURCE,),
    )


def _catalog_of(*, entry: FontEntry) -> FontCatalog:
    """Make a catalog beside the engine's license artifacts (the stand-in faces reuse Vera's)."""
    return FontCatalog(directory=ENGINE_FOLDER, fonts=(entry,))


def _engine_with(*, mocker: MockerFixture, entry: FontEntry, directory: Path) -> FontCatalog:
    catalog = FontCatalog(directory=directory, fonts=(entry,))
    mocker.patch.object(resolver, 'engine_catalog', return_value=catalog)
    return catalog


def _vera_needing_a_fetched_artifact() -> FontEntry:
    """The engine's Vera (bundled, so the file is there) that also requires a fetched artifact."""
    entry = _engine_vera_entry()
    file = _with_remote_source(file=entry.files[0])
    return entry.model_copy(update={'files': (file,), 'required_artifacts': (_fetched_artifact(),)})


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Turn the font cache on in a folder of the test's own.

    Returns:
        Path: The cache root.
    """
    root = tmp_path / 'cache'
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(root))
    return root


def test_an_engine_face_with_a_missing_artifact_is_refused(
    mocker: MockerFixture, cache_root: Path, caplog: pytest.LogCaptureFixture
):
    """The file is there but a required fetched artifact is not: the resolver refuses the face."""
    entry = _vera_needing_a_fetched_artifact()
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    with caplog.at_level(logging.INFO, logger='game.fonts'):
        assert resolve_font_file(font_name='vera', game_package=None) is None

    assert unavailable_notes(caplog=caplog, piece='artifact license-text') == [logging.INFO]


def test_an_engine_face_with_an_altered_artifact_is_refused(
    mocker: MockerFixture, cache_root: Path, caplog: pytest.LogCaptureFixture
):
    """An artifact whose bytes are not the pinned ones refuses the face too."""
    entry = _vera_needing_a_fetched_artifact()
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)
    store_artifact(
        root=cache_root, entry=entry, artifact=entry.required_artifacts[0], content=CREDIT_BYTES
    )
    stored = next(cache_root.rglob('*-OFL.txt'))
    stored.write_bytes(CREDIT_BYTES + b'altered')

    with caplog.at_level(logging.INFO, logger='game.fonts'):
        assert resolve_font_file(font_name='vera', game_package=None) is None

    assert unavailable_notes(caplog=caplog, piece='artifact license-text') == [logging.INFO]


def test_a_face_with_every_artifact_verified_resolves(mocker: MockerFixture, cache_root: Path):
    """The same face resolves once its artifact is stored."""
    entry = _vera_needing_a_fetched_artifact()
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)
    store_artifact(
        root=cache_root, entry=entry, artifact=entry.required_artifacts[0], content=CREDIT_BYTES
    )

    result = resolve_font_file(font_name='vera', game_package=None)

    assert result is not None
    assert result.is_relative_to(cache_root)


@pytest.mark.expected_log('WARNING', 'game.fonts', GIVE_WAY_WORDS, count=1)
def test_a_game_face_with_a_missing_artifact_logs_once_and_the_engine_answers(
    game_package: str, mocker: MockerFixture, cache_root: Path, caplog: pytest.LogCaptureFixture
):
    """A game's refused face is the game's warning, and the engine's face of that name answers."""
    game = game_catalog(game_package=game_package)
    assert game is not None
    refused = game.fonts[0].model_copy(update={'required_artifacts': (_fetched_artifact(),)})
    mocker.patch.object(
        resolver, 'game_catalog', return_value=game.model_copy(update={'fonts': (refused,)})
    )

    with caplog.at_level(logging.INFO, logger='game.fonts'):
        result = resolve_font_file(font_name='vera', game_package=game_package)

    assert result is not None
    assert result.read_bytes() == _engine_vera_path().read_bytes()
    # Noted at INFO as found, then the one WARNING names it and the engine's face drawn
    assert unavailable_notes(caplog=caplog, piece='artifact license-text') == [
        logging.INFO,
        logging.WARNING,
    ]


def test_missing_fonts_lists_a_face_with_no_copy_and_names_the_file_to_fetch(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path
):
    """A face with only a remote file and nothing cached is requested, catalog and file named."""
    file = _remote_only_file(file_format='ttf', content=b'face')
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    catalog = _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    assert missing_fonts(font_ids=['vera'], game_package=None) == (
        FontRequest(catalog=catalog, entry=entry, file=file),
    )


def test_a_stored_file_is_no_longer_missing(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path
):
    """A stored file resolves on the next lookup with no fetch, so it is not planned again."""
    content = b'face'
    file = _remote_only_file(file_format='ttf', content=content)
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)
    store_fetched(root=cache_root, entry=entry, file=file, content=content)

    assert missing_fonts(font_ids=['vera'], game_package=None) == ()
    assert resolve_font_file(font_name='vera', game_package=None) is not None


def test_with_the_cache_disabled_the_request_is_still_returned(
    mocker: MockerFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """An empty cache root: the face is missing and the caller cannot store it (it reports it)."""
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    file = _remote_only_file(file_format='ttf', content=b'face')
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    requests = missing_fonts(font_ids=['vera'], game_package=None)

    assert [request.file for request in requests] == [file]


def test_a_bundled_font_is_never_missing(cache_root: Path, monkeypatch: pytest.MonkeyPatch):
    """Invariant: every engine face with a bundled file is available, with a cache or without."""
    bundled_ids = [
        entry.id
        for entry in engine_catalog().fonts
        if any(isinstance(source, BundledSource) for file in entry.files for source in file.sources)
    ]
    assert bundled_ids
    assert missing_fonts(font_ids=bundled_ids, game_package=None) == ()
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    assert missing_fonts(font_ids=bundled_ids, game_package=None) == ()


def test_a_cached_font_is_never_missing(tmp_path: Path, mocker: MockerFixture, cache_root: Path):
    """A valid cached copy of a preferred format settles a face that has no bundled file."""
    content = b'face'
    file = _remote_only_file(file_format='ttf', content=content)
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)
    assert len(missing_fonts(font_ids=['vera'], game_package=None)) == 1

    store_fetched(root=cache_root, entry=entry, file=file, content=content)

    assert missing_fonts(font_ids=['vera'], game_package=None) == ()


def test_a_bundled_face_with_a_missing_artifact_is_listed_and_a_stored_one_is_not(
    mocker: MockerFixture, cache_root: Path
):
    """The file exists but an artifact does not: the face is planned, its file named."""
    entry = _vera_needing_a_fetched_artifact()
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    requests = missing_fonts(font_ids=['vera'], game_package=None)
    assert [request.file for request in requests] == [entry.files[0]]

    store_artifact(
        root=cache_root, entry=entry, artifact=entry.required_artifacts[0], content=CREDIT_BYTES
    )
    assert missing_fonts(font_ids=['vera'], game_package=None) == ()


def test_a_face_with_a_missing_artifact_and_no_remote_file_is_not_planned(
    mocker: MockerFixture, cache_root: Path
):
    """Nothing can be fetched for a bundled-only file, so no request is made for it."""
    entry = _engine_vera_entry().model_copy(update={'required_artifacts': (_fetched_artifact(),)})
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    assert missing_fonts(font_ids=['vera'], game_package=None) == ()


@pytest.mark.parametrize(('loads_woff2', 'expected_format'), [(True, 'woff2'), (False, 'ttf')])
def test_woff2_is_planned_where_it_loads_and_ttf_where_it_does_not(
    mocker: MockerFixture,
    tmp_path: Path,
    cache_root: Path,
    *,
    loads_woff2: bool,
    expected_format: str,
):
    """The planned file is the first in preferred_formats() order that has a remote source."""
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=loads_woff2, shapes_text=False),
    )
    files = (
        _remote_only_file(file_format='ttf', content=b'ttf face'),
        _remote_only_file(file_format='woff2', content=b'woff2 face'),
    )
    entry = _engine_vera_entry().model_copy(update={'files': files})
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    (request,) = missing_fonts(font_ids=['vera'], game_package=None)

    assert request.file.format == expected_format


def test_a_face_with_only_a_format_that_does_not_load_is_not_planned(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path
):
    """A WOFF2-only face where WOFF2 does not load has no file to plan."""
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=False, shapes_text=False),
    )
    entry = _engine_vera_entry().model_copy(
        update={'files': (_remote_only_file(file_format='woff2', content=b'woff2 face'),)}
    )
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    assert missing_fonts(font_ids=['vera'], game_package=None) == ()


def test_a_games_entry_shadows_the_engines_in_the_plan(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path
):
    """The game's remote-only entry of an id is planned; the engine's bundled one is not asked."""
    file = _remote_only_file(file_format='ttf', content=b'game face')
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    game = _catalog_of(entry=entry)
    mocker.patch.object(resolver, 'game_catalog', return_value=game)

    requests = missing_fonts(font_ids=['vera'], game_package='any_game')

    assert requests == (FontRequest(catalog=game, entry=entry, file=file),)


def test_a_game_entry_with_a_copy_is_not_missing_even_if_the_engine_has_none(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path
):
    """A game face that resolves settles the id."""
    content = b'game face'
    file = _remote_only_file(file_format='ttf', content=content)
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    mocker.patch.object(resolver, 'game_catalog', return_value=_catalog_of(entry=entry))
    store_fetched(root=cache_root, entry=entry, file=file, content=content)

    assert missing_fonts(font_ids=['vera'], game_package='any_game') == ()


def test_a_game_entry_that_fails_is_warned_and_still_planned(
    game_package: str, tmp_path: Path, cache_root: Path
):
    """A game's altered bundled file is noted (drawing warns once); its remote file is planned."""
    _game_font_file(tmp_path=tmp_path, package=game_package).write_bytes(b'not the font')
    game = game_catalog(game_package=game_package)
    assert game is not None
    entry = game.fonts[0].model_copy(
        update={'files': (_with_remote_source(file=game.fonts[0].files[0]),)}
    )
    game_with_remote = game.model_copy(update={'fonts': (entry,)})

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(resolver, 'game_catalog', lambda *, game_package: game_with_remote)
        requests = missing_fonts(font_ids=['vera'], game_package=game_package)

    assert [request.entry for request in requests] == [entry]


def test_a_failed_game_entry_with_nothing_to_fetch_leaves_the_engines_to_answer(
    game_package: str, tmp_path: Path, cache_root: Path
):
    """A game's bundled-only entry that fails is noted; the engine's bundled Vera is fine."""
    _game_font_file(tmp_path=tmp_path, package=game_package).write_bytes(b'not the font')

    assert missing_fonts(font_ids=['vera'], game_package=game_package) == ()


def test_an_altered_engine_vera_plans_nothing_and_does_not_raise(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path, caplog: pytest.LogCaptureFixture
):
    """Vera, declared on every start, is altered and has nothing to fetch: the plan is empty.

    A broken font file never stops the game (the owner, 2026-12-05): the damage is noted at INFO
    here, and drawing the face says what draws it.
    """
    mocker.patch.object(
        resolver,
        'engine_catalog',
        return_value=engine_catalog_with_only_an_altered_vera(folder=tmp_path / 'engine'),
    )

    with caplog.at_level(logging.INFO, logger='game.fonts'):
        requests = missing_fonts(font_ids=['vera'], game_package=None)

    assert requests == ()
    (note,) = [
        record
        for record in caplog.records
        if "Font 'vera' cannot be used as it is" in record.getMessage()
    ]
    assert note.levelno == logging.INFO
    assert 'SHA-256' in note.getMessage()


def test_a_game_only_face_that_cannot_be_fetched_is_not_planned(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path
):
    """An id only the game has, with no file to fetch, is known but plans nothing."""
    entry = _engine_vera_entry().model_copy(update={'id': 'game-only'})
    unusable = entry.model_copy(
        update={
            'files': (
                entry.files[0].model_copy(
                    update={'sources': (BundledSource(kind='bundled', path='gone.ttf'),)}
                ),
            )
        }
    )
    mocker.patch.object(resolver, 'game_catalog', return_value=_catalog_of(entry=unusable))
    mocker.patch.object(resolver, 'ensure_cached', return_value=None)

    assert missing_fonts(font_ids=['game-only'], game_package='any_game') == ()


def test_an_unknown_id_raises(cache_root: Path):
    """An id no catalog holds is an error, not a quiet gap."""
    with pytest.raises(UnknownFontError, match='no-such-face'):
        missing_fonts(font_ids=['no-such-face'], game_package=None)


def test_ids_are_planned_once_in_the_order_given(
    mocker: MockerFixture, tmp_path: Path, cache_root: Path
):
    """Case differences and repeats plan one request."""
    file = _remote_only_file(file_format='ttf', content=b'face')
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    requests = missing_fonts(font_ids=['Vera', 'vera', 'VERA'], game_package=None)

    assert len(requests) == 1


# ---------------------------------------------------------------------------------------------
# face_request: the request that makes one face ready, cached or not (a fill's)
# ---------------------------------------------------------------------------------------------


def test_face_request_builds_a_request_for_a_face_already_on_disk(cache_root: Path):
    """Vera is bundled, so nothing is missing; a fill still gets its bundled file to copy."""
    entry = _engine_vera_entry()

    request = face_request(font_id='Vera', game_package=None)

    assert request == FontRequest(catalog=engine_catalog(), entry=entry, file=entry.files[0])
    assert missing_fonts(font_ids=['vera'], game_package=None) == ()


def test_face_request_of_a_remote_only_face_names_the_file_to_fetch(
    mocker: MockerFixture, cache_root: Path
):
    """A face with no bundled file: the first remote file in preferred_formats() order."""
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=False, shapes_text=False),
    )
    files = (
        _remote_only_file(file_format='woff2', content=b'woff2 face'),
        _remote_only_file(file_format='ttf', content=b'ttf face'),
    )
    entry = _engine_vera_entry().model_copy(update={'files': files})
    catalog = _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    request = face_request(font_id='vera', game_package=None)

    assert request == FontRequest(catalog=catalog, entry=entry, file=files[1])


def test_face_request_prefers_a_bundled_file_to_a_download(mocker: MockerFixture, cache_root: Path):
    """A bundled TTF is ready to copy: it wins over a remote WOFF2 even where WOFF2 loads."""
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=True, shapes_text=False),
    )
    bundled = _engine_vera_entry().files[0]
    files = (_remote_only_file(file_format='woff2', content=b'woff2 face'), bundled)
    entry = _engine_vera_entry().model_copy(update={'files': files})
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    request = face_request(font_id='vera', game_package=None)

    assert request is not None
    assert request.file == bundled


def test_face_request_asks_the_games_catalog_first(mocker: MockerFixture, cache_root: Path):
    """The game's entry of an id shadows the engine's, as resolution does."""
    file = _remote_only_file(file_format='ttf', content=b'game face')
    entry = _engine_vera_entry().model_copy(update={'files': (file,)})
    game = _catalog_of(entry=entry)
    mocker.patch.object(resolver, 'game_catalog', return_value=game)

    request = face_request(font_id='vera', game_package='any_game')

    assert request == FontRequest(catalog=game, entry=entry, file=file)


def test_face_request_with_a_hash_names_that_file_in_either_catalog(
    mocker: MockerFixture, cache_root: Path
):
    """A recording's pin: the file of that SHA-256 (the engine's, the game's having none)."""
    game_file = _remote_only_file(file_format='ttf', content=b'game face')
    game_entry = _engine_vera_entry().model_copy(update={'files': (game_file,)})
    mocker.patch.object(resolver, 'game_catalog', return_value=_catalog_of(entry=game_entry))
    engine_entry = _engine_vera_entry()

    request = face_request(
        font_id='vera', game_package='any_game', sha256=engine_entry.files[0].sha256
    )

    assert request == FontRequest(
        catalog=engine_catalog(), entry=engine_entry, file=engine_entry.files[0]
    )


def test_face_request_with_a_hash_no_catalog_lists_is_none(cache_root: Path):
    """A pin no catalog lists any more cannot be filled (a rebaseline's case, not a fill's)."""
    assert face_request(font_id='vera', game_package=None, sha256='0' * 64) is None


def test_face_request_of_a_face_with_no_file_in_a_format_that_loads_is_none(
    mocker: MockerFixture, cache_root: Path
):
    """A WOFF2-only face where WOFF2 does not load has nothing to make ready."""
    mocker.patch(
        'glitchygames.fonts.resolver.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=False, shapes_text=False),
    )
    entry = _engine_vera_entry().model_copy(
        update={'files': (_remote_only_file(file_format='woff2', content=b'woff2 face'),)}
    )
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)

    assert face_request(font_id='vera', game_package=None) is None


def test_face_request_of_an_unknown_id_raises(cache_root: Path):
    """An id in neither catalog is an error, as in the plan."""
    with pytest.raises(UnknownFontError, match='no-such-face'):
        face_request(font_id='no-such-face', game_package=None)


def _scene_class(*, module: str, fonts: tuple[str, ...] = ()) -> type[Scene]:
    """Build a stand-in game scene class in a module, declaring these ``FONTS``.

    Returns:
        type[Scene]: The class.
    """

    class StandInScene(Scene):
        FONTS = fonts

    StandInScene.__module__ = module
    return StandInScene


def test_declared_font_ids_lists_the_classes_fonts_in_order():
    """The class's ``FONTS`` come back in the order declared."""
    game_class = _scene_class(module='no_such_game_anywhere', fonts=('verabd', 'vera'))
    assert declared_font_ids(game_class=game_class, font_name_option=None) == ('verabd', 'vera')


def test_declared_font_ids_adds_a_catalog_font_name_once():
    """A ``--font-name`` that is a catalog id is added after ``FONTS``, never twice."""
    game_class = _scene_class(module='no_such_game_anywhere', fonts=('verabd',))
    assert declared_font_ids(game_class=game_class, font_name_option='vera') == ('verabd', 'vera')
    assert declared_font_ids(game_class=game_class, font_name_option='VeraBd') == ('verabd',)


def test_declared_font_ids_ignores_a_system_font_name():
    """A ``--font-name`` that is no catalog id is a system font: not added, not an error."""
    game_class = _scene_class(module='no_such_game_anywhere', fonts=('vera',))
    assert declared_font_ids(game_class=game_class, font_name_option='Arial') == ('vera',)


def test_declared_font_ids_add_the_games_screen_font_after_its_fonts():
    """A game's ``SCREEN_FONT`` is declared too: made ready, pinned and credited like ``FONTS``."""
    game_class = _scene_class(module='no_such_game_anywhere', fonts=('vera',))
    game_class.SCREEN_FONT = 'press-start-2p-regular'

    assert declared_font_ids(game_class=game_class, font_name_option=None) == (
        'vera',
        'press-start-2p-regular',
    )


def test_a_screen_font_also_in_fonts_is_declared_once():
    """Naming the face in both places lists it once, where ``FONTS`` puts it."""
    game_class = _scene_class(module='no_such_game_anywhere', fonts=('press-start-2p-regular',))
    game_class.SCREEN_FONT = 'Press-Start-2P-Regular'

    assert declared_font_ids(game_class=game_class, font_name_option=None) == (
        'press-start-2p-regular',
    )


def test_a_screen_font_no_catalog_holds_is_refused_naming_the_class():
    """Planted defect: a misspelled screen font fails as a misspelled ``FONTS`` entry does."""
    game_class = _scene_class(module='no_such_game_anywhere')
    game_class.SCREEN_FONT = 'no-such-face'

    with pytest.raises(UnknownFontError, match=r'StandInScene\.SCREEN_FONT.*no-such-face'):
        declared_font_ids(game_class=game_class, font_name_option=None)


def test_declared_font_ids_of_a_game_declaring_none_is_empty():
    """No ``FONTS`` and no catalog id option: nothing to download."""
    game_class = _scene_class(module='no_such_game_anywhere')
    assert declared_font_ids(game_class=game_class, font_name_option=None) == ()
    assert declared_font_ids(game_class=game_class, font_name_option='Arial') == ()


def test_declared_font_ids_of_a_game_declaring_none_with_the_real_default_is_vera():
    """``--font-name`` defaults to Vera, a catalog id, so even a game declaring none lists it.

    So an empty declaration is never what avoids a download session: ``missing_fonts`` is (Vera
    is bundled, so nothing is missing).
    """
    options = FontManager.args(argparse.ArgumentParser()).parse_args([])
    game_class = _scene_class(module='no_such_game_anywhere')

    declared = declared_font_ids(game_class=game_class, font_name_option=options.font_name)

    assert declared == ('vera',)
    assert missing_fonts(font_ids=declared, game_package=None) == ()


def test_declared_font_ids_refuses_an_unknown_id_naming_the_class():
    """An id in neither catalog is refused, with the class's name."""
    game_class = _scene_class(module='no_such_game_anywhere', fonts=('no-such-face',))
    with pytest.raises(UnknownFontError, match=r'StandInScene.*no-such-face'):
        declared_font_ids(game_class=game_class, font_name_option=None)


def test_declared_font_ids_knows_the_games_own_catalog(game_package: str):
    """An id only the game's catalog holds is known, and a catalog-id option from it is added."""
    game_class = _scene_class(module=f'{game_package}.scene', fonts=('vera',))
    assert declared_font_ids(game_class=game_class, font_name_option='vera') == ('vera',)


# --- where a game's catalog lives (Scene.FONT_CATALOG_PACKAGE, the owner, 2026-12-07)


def test_a_game_naming_no_catalog_package_reads_its_own_top_level_package(game_package: str):
    """None, the default: the handed class's top-level package, as before the setting."""
    game_class = _scene_class(module=f'{game_package}.scene')

    assert game_class.FONT_CATALOG_PACKAGE is None
    assert game_font_package(game_class=game_class) == game_package


def test_a_game_in_the_engines_package_naming_none_has_no_game_catalog():
    """The engine's own scenes have no game catalog, as before the setting."""
    assert game_font_package(game_class=_scene_class(module='glitchygames.scenes.scene')) is None


def test_a_named_catalog_package_is_read_whatever_package_the_class_is_in(game_package: str):
    """A game spread over packages names the one holding its catalog: every entry reads it."""
    launcher = _scene_class(module='some_launcher_package.title')
    launcher.FONT_CATALOG_PACKAGE = game_package
    edition = _scene_class(module='some_edition_package.game')
    edition.FONT_CATALOG_PACKAGE = game_package

    assert game_font_package(game_class=launcher) == game_package
    assert game_font_package(game_class=edition) == game_package
    # Its catalog is the one declared fonts are checked against
    launcher.FONTS = ('vera',)
    assert declared_font_ids(game_class=launcher, font_name_option=None) == ('vera',)


def test_a_named_package_that_cannot_be_imported_is_refused_naming_the_class():
    """A misspelled package stops the start, naming the attribute and what was looked for."""
    game_class = _scene_class(module='some_launcher_package.title')
    game_class.FONT_CATALOG_PACKAGE = 'no_such_package_anywhere'

    with pytest.raises(
        GameFontCatalogError,
        match=(
            r"StandInScene\.FONT_CATALOG_PACKAGE names 'no_such_package_anywhere'"
            r'.*fonts/catalog\.toml'
        ),
    ):
        declared_font_ids(game_class=game_class, font_name_option=None)


def test_a_named_package_without_a_catalog_is_refused(game_package: str, tmp_path: Path):
    """Planted defect: the package exists but holds no fonts/catalog.toml."""
    (tmp_path / game_package / 'fonts' / 'catalog.toml').unlink()
    game_class = _scene_class(module='some_launcher_package.title')
    game_class.FONT_CATALOG_PACKAGE = game_package

    with pytest.raises(GameFontCatalogError, match=rf'{game_package}.*no fonts/catalog\.toml'):
        declared_font_ids(game_class=game_class, font_name_option=None)


@pytest.mark.parametrize(
    'named',
    [
        # A module of a package: its folder is not a game's top-level package
        'glitchygames.fonts',
        # A dotted name whose first part does not exist (find_spec would raise on its own)
        'nope.sub',
        '',
        'not a name',
    ],
)
def test_a_catalog_package_that_is_not_a_top_level_package_name_is_refused(named: str):
    """Only a dot-free identifier names a top-level package; anything else is refused clearly."""
    game_class = _scene_class(module='some_launcher_package.title')
    game_class.FONT_CATALOG_PACKAGE = named

    with pytest.raises(
        GameFontCatalogError,
        match=(
            rf'StandInScene\.FONT_CATALOG_PACKAGE names {re.escape(repr(named))}: '
            r'not a top-level'
        ),
    ):
        declared_font_ids(game_class=game_class, font_name_option=None)


def test_naming_the_engines_own_package_is_refused():
    """The engine's catalog is never read a second time as a game's."""
    game_class = _scene_class(module='some_launcher_package.title')
    game_class.FONT_CATALOG_PACKAGE = 'glitchygames'

    with pytest.raises(GameFontCatalogError, match=r"'glitchygames'.*the engine's own"):
        declared_font_ids(game_class=game_class, font_name_option=None)


def test_a_scene_declares_no_fonts_by_default():
    """``Scene.FONTS`` is empty, as ``Scene.SOUNDS`` is."""
    assert Scene.FONTS == ()


# --- a replay's pinned fonts (sub-plan 3, Task 11)


def _vera_sha256() -> str:
    return _engine_vera_entry().files[0].sha256


class TestFontRecord:
    """A recorded font names its file's hash or the fallback face that drew it, never both."""

    def test_a_file_or_a_fallback_is_accepted(self):
        by_file = FontRecord(font_id='vera', sha256=_vera_sha256(), fallback_id=None)
        by_fallback = FontRecord(font_id='verabd', sha256=None, fallback_id='vera')

        assert by_file.sha256 == _vera_sha256()
        assert by_fallback.fallback_id == 'vera'

    @pytest.mark.parametrize(
        ('sha256', 'fallback_id'), [(None, None), ('0' * 64, 'vera')], ids=['neither', 'both']
    )
    def test_exactly_one_of_hash_and_fallback_is_set(self, sha256, fallback_id):
        with pytest.raises(ValidationError, match='exactly one'):
            FontRecord(font_id='verabd', sha256=sha256, fallback_id=fallback_id)

    def test_a_face_is_never_its_own_fallback(self):
        with pytest.raises(ValidationError, match='its own fallback'):
            FontRecord(font_id='vera', sha256=None, fallback_id='vera')

    def test_it_is_frozen_and_refuses_unknown_fields(self):
        assert FontRecord.model_config.get('frozen') is True
        with pytest.raises(ValidationError):
            FontRecord.model_validate({
                'font_id': 'vera',
                'sha256': _vera_sha256(),
                'fallback_id': None,
                'size': 12,
            })


class TestPinnedFonts:
    """While a replay's pins are set, a pinned name answers with what the recorded run drew."""

    def test_a_pinned_file_answers_by_id_and_hash_over_the_games_face(self, game_package: str):
        """The game's ``vera`` would win, but the recording drew the engine's: the pin answers."""
        pin_fonts(records=[FontRecord(font_id='vera', sha256=_vera_sha256(), fallback_id=None)])

        resolution = resolve_font(font_name='Vera', game_package=game_package)

        assert resolution.path == _engine_vera_path()
        assert resolution.sha256 == _vera_sha256()

    def test_a_pinned_fallback_answers_though_the_face_is_on_disk(self):
        pin_fonts(records=[FontRecord(font_id='verabd', sha256=None, fallback_id='vera')])

        assert resolve_font_file(font_name='verabd', game_package=None) == _engine_vera_path()

    def test_a_pinned_pygame_font_answers_with_pygames_file(self):
        pin_fonts(records=[FontRecord(font_id='vera', sha256=None, fallback_id='pygame-default')])

        resolution = resolve_font(font_name='vera', game_package=None)

        assert resolution.path == pygame_default_font_path()
        assert resolution.sha256 is None

    def test_a_pinned_file_not_on_disk_answers_nothing_saying_why(self):
        pin_fonts(records=[FontRecord(font_id='vera', sha256='0' * 64, fallback_id=None)])

        resolution = resolve_font(font_name='vera', game_package=None)

        assert resolution.path is None
        assert len(resolution.reasons) == 1
        assert 'recorded file' in resolution.reasons[0]

    def test_pinning_replaces_the_earlier_pins(self):
        pin_fonts(records=[FontRecord(font_id='verabd', sha256=None, fallback_id='vera')])
        pin_fonts(records=[])

        assert resolve_font_file(font_name='verabd', game_package=None) != _engine_vera_path()

    def test_an_unpinned_name_resolves_as_before(self):
        pin_fonts(records=[FontRecord(font_id='verabd', sha256=None, fallback_id='vera')])

        assert resolve_font_file(font_name='vera', game_package=None) == _engine_vera_path()
        assert resolve_font(font_name='vera', game_package=None).sha256 == _vera_sha256()


class TestPinnedFontRefusal:
    """Why a replay cannot draw a recorded font as recorded: names the font and font-cache-fill."""

    def test_a_file_on_disk_and_a_fallback_on_disk_are_not_refused(self):
        by_file = FontRecord(font_id='vera', sha256=_vera_sha256(), fallback_id=None)
        by_fallback = FontRecord(font_id='verabd', sha256=None, fallback_id='vera')
        by_pygame = FontRecord(font_id='vera', sha256=None, fallback_id='pygame-default')

        for record in (by_file, by_fallback, by_pygame):
            assert pinned_font_refusal(record=record, game_package=None) is None

    def test_a_cached_file_is_not_refused(self, mocker: MockerFixture, cache_root: Path):
        entry = _engine_vera_entry().model_copy(
            update={'files': (_remote_only_file(file_format='ttf', content=b'stand-in'),)}
        )
        _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)
        store_fetched(root=cache_root, entry=entry, file=entry.files[0], content=b'stand-in')
        record = FontRecord(font_id='vera', sha256=entry.files[0].sha256, fallback_id=None)

        assert pinned_font_refusal(record=record, game_package=None) is None

    def test_a_file_no_catalog_lists_is_refused_naming_the_font(self):
        record = FontRecord(font_id='vera', sha256='0' * 64, fallback_id=None)

        refusal = pinned_font_refusal(record=record, game_package=None)

        assert refusal is not None
        assert "'vera'" in refusal.reason
        assert '0000000000000000' in refusal.reason
        assert 'no font catalog lists it' in refusal.reason
        assert refusal.problem == PinnedFontProblem.FILE_NOT_LISTED

    def test_a_file_not_cached_is_refused_naming_the_font(
        self, mocker: MockerFixture, cache_root: Path
    ):
        entry = _engine_vera_entry().model_copy(
            update={'files': (_remote_only_file(file_format='ttf', content=b'stand-in'),)}
        )
        _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)
        record = FontRecord(font_id='vera', sha256=entry.files[0].sha256, fallback_id=None)

        refusal = pinned_font_refusal(record=record, game_package=None)

        assert refusal is not None
        assert "'vera'" in refusal.reason
        assert 'not on disk' in refusal.reason
        assert refusal.problem == PinnedFontProblem.FILE_NOT_ON_DISK

    def test_a_fallback_face_not_on_disk_is_refused_naming_both(self, mocker: MockerFixture):
        remote = _engine_vera_entry().model_copy(
            update={
                'id': 'standin-remote',
                'files': (_remote_only_file(file_format='ttf', content=b'stand-in'),),
            }
        )
        _engine_with(mocker=mocker, entry=remote, directory=ENGINE_FOLDER)
        record = FontRecord(font_id='vera', sha256=None, fallback_id='standin-remote')

        refusal = pinned_font_refusal(record=record, game_package=None)

        assert refusal is not None
        assert "'vera'" in refusal.reason
        assert "'standin-remote'" in refusal.reason
        assert 'not on disk' in refusal.reason
        assert refusal.problem == PinnedFontProblem.FALLBACK_NOT_ON_DISK

    def test_a_fallback_face_no_catalog_holds_is_refused(self):
        record = FontRecord(font_id='vera', sha256=None, fallback_id='no-such-face')

        refusal = pinned_font_refusal(record=record, game_package=None)

        assert refusal is not None
        assert 'no font catalog holds it' in refusal.reason
        assert refusal.problem == PinnedFontProblem.FALLBACK_NOT_LISTED

    def test_a_damaged_fallback_face_is_refused_not_raised(
        self, mocker: MockerFixture, tmp_path: Path
    ):
        catalog = engine_catalog_with_only_an_altered_vera(folder=tmp_path)
        mocker.patch.object(resolver, 'engine_catalog', return_value=catalog)
        record = FontRecord(font_id='verabd', sha256=None, fallback_id='vera')

        refusal = pinned_font_refusal(record=record, game_package=None)

        assert refusal is not None
        assert "'vera'" in refusal.reason

    def test_a_damaged_bundled_file_is_refused_not_raised(
        self, mocker: MockerFixture, tmp_path: Path
    ):
        catalog = engine_catalog_with_only_an_altered_vera(folder=tmp_path)
        mocker.patch.object(resolver, 'engine_catalog', return_value=catalog)
        record = FontRecord(font_id='vera', sha256=_vera_sha256(), fallback_id=None)

        refusal = pinned_font_refusal(record=record, game_package=None)

        assert refusal is not None
        assert "'vera'" in refusal.reason


def test_a_pinned_file_missing_its_license_artifact_is_refused(
    mocker: MockerFixture, cache_root: Path
):
    """The recorded file is on disk, but a license file it requires is not: refused, naming it."""
    entry = _vera_needing_a_fetched_artifact()
    _engine_with(mocker=mocker, entry=entry, directory=ENGINE_FOLDER)
    record = FontRecord(font_id='vera', sha256=entry.files[0].sha256, fallback_id=None)

    refusal = pinned_font_refusal(record=record, game_package=None)

    assert refusal is not None
    assert 'not on disk' in refusal.reason
    assert 'artifact license-text' in refusal.reason
