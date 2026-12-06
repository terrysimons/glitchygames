"""Tests for glitchygames/fonts/resolver.py: finding a font file by name, game catalog first."""

import hashlib
import itertools
import shutil
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from glitchygames.fonts import resolver
from glitchygames.fonts.capabilities import FrontEndCapabilities, probe_file_path
from glitchygames.fonts.catalog import ENGINE_CATALOG_PATH, engine_catalog, load_catalog
from glitchygames.fonts.font_cache import FONT_CACHE_ROOT_VARIABLE, CorruptBundledFontError
from glitchygames.fonts.resolver import GAME_FONT_CATALOG, game_catalog, resolve_font_file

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


@pytest.mark.expected_log('WARNING', 'game.fonts', 'standin_game_', count=1)
def test_altered_game_file_logs_once_and_falls_to_the_engine(tmp_path: Path, game_package: str):
    """A game file whose hash differs logs one warning and the engine's Vera is used."""
    _game_font_file(tmp_path=tmp_path, package=game_package).write_bytes(b'not the font')
    result = resolve_font_file(font_name='vera', game_package=game_package)
    assert result == _engine_vera_path()


@pytest.mark.expected_log('WARNING', 'game.fonts', 'vera', count=1)
def test_game_file_missing_logs_once_and_falls_to_the_engine(tmp_path: Path, game_package: str):
    """A catalog naming a file that is not there: ensure_cached finds no path for any file."""
    _game_font_file(tmp_path=tmp_path, package=game_package).unlink()
    assert resolve_font_file(font_name='vera', game_package=game_package) == _engine_vera_path()


@pytest.mark.expected_log('WARNING', 'game.fonts', 'failed', count=1)
def test_invalid_game_catalog_logs_once_and_falls_to_the_engine(tmp_path: Path, game_package: str):
    """A game catalog that is not valid TOML logs once and the engine answers."""
    catalog_file = _game_font_file(tmp_path=tmp_path, package=game_package).parent / 'catalog.toml'
    catalog_file.write_text('this is = = not toml', encoding='utf-8')
    assert resolve_font_file(font_name='vera', game_package=game_package) == _engine_vera_path()


@pytest.mark.expected_log('WARNING', 'game.fonts', 'none of its files has a usable path', count=1)
def test_game_entry_with_no_usable_file_logs_once_and_falls_to_the_engine(
    game_package: str, mocker: MockerFixture
):
    """A game entry none of whose files gives a path (none cached or bundled) logs once."""
    engine_vera = _engine_vera_path()
    mocker.patch.object(
        resolver,
        'ensure_cached',
        side_effect=lambda *, catalog, **_keywords: (
            None if catalog.directory != ENGINE_CATALOG_PATH.parent else engine_vera
        ),
    )

    assert resolve_font_file(font_name='vera', game_package=game_package) == engine_vera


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
