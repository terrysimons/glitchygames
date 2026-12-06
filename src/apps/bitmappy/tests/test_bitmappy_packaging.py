"""Tests for Bitmappy's PyInstaller packaging: the frozen entry point and bitmappy.spec."""

import ast
import importlib.util
import runpy
from pathlib import Path, PurePosixPath

import pytest

import bitmappy
from bitmappy import SPRITE_CONFIG_DIR
from glitchygames.audio.listening import pipe_tunes
from glitchygames.fonts.capabilities import PROBE_CATALOG_PATH
from glitchygames.fonts.catalog import ENGINE_CATALOG_PATH, load_catalog
from glitchygames.fonts.font_manager import BUNDLED_FONT_DIRECTORY

# src/apps/bitmappy/tests/ -> the repository root, which holds bitmappy.spec and the paths it names
PROJECT_ROOT = Path(__file__).resolve().parents[4]
SPEC_PATH = PROJECT_ROOT / 'bitmappy.spec'
ENTRY_POINT_PATH = PROJECT_ROOT / 'scripts' / 'bitmappy_entry.py'


def _spec_analysis_call() -> ast.Call:
    """Return bitmappy.spec's Analysis(...) call, parsed (PyInstaller defines Analysis).

    Returns:
        ast.Call: The call.

    """
    spec_tree = ast.parse(SPEC_PATH.read_text(encoding='utf-8'))
    return next(
        node
        for node in ast.walk(spec_tree)
        if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'Analysis'
    )


def _spec_datas() -> list[tuple[str, str]]:
    """Return bitmappy.spec's Analysis(datas=[...]): (source, destination in the bundle) pairs.

    Returns:
        list[tuple[str, str]]: The pairs, in spec order; sources relative to the repository root.

    """
    return next(
        ast.literal_eval(keyword.value)
        for keyword in _spec_analysis_call().keywords
        if keyword.arg == 'datas'
    )


def _spec_hidden_imports() -> list[str]:
    """Return the module names in bitmappy.spec's Analysis(hiddenimports=[...]).

    The spec is Python, so it is parsed rather than executed (PyInstaller defines Analysis).

    Returns:
        list[str]: The hidden import names, in spec order.

    """
    spec_tree = ast.parse(SPEC_PATH.read_text(encoding='utf-8'))
    for node in ast.walk(spec_tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'Analysis':
            for keyword in node.keywords:
                if keyword.arg == 'hiddenimports' and isinstance(keyword.value, ast.List):
                    return [ast.literal_eval(element) for element in keyword.value.elts]
    pytest.fail('bitmappy.spec has no Analysis(hiddenimports=[...])')
    return []


def test_entry_point_calls_freeze_support_before_starting_bitmappy(mocker):
    """freeze_support() runs before Bitmappy starts (and parses its arguments).

    In the frozen app, multiprocessing starts child processes (the AI worker, the resource
    tracker) by re-running this executable with its own arguments; freeze_support() must
    run them and exit before Bitmappy's argument parser sees those arguments.
    """
    call_order = mocker.Mock()
    mocker.patch('multiprocessing.freeze_support', call_order.freeze_support)
    mocker.patch('bitmappy.main', call_order.main)

    runpy.run_path(str(ENTRY_POINT_PATH), run_name='__main__')

    assert [call[0] for call in call_order.mock_calls] == ['freeze_support', 'main']


@pytest.mark.parametrize('module_name', _spec_hidden_imports())
def test_every_spec_hidden_import_exists(module_name):
    """Each hidden import names a module that exists, so PyInstaller can collect it."""
    assert importlib.util.find_spec(module_name) is not None, module_name


def _missing_sources(*, sources: list[str]) -> list[str]:
    """Return the datas sources that are neither a file nor a directory (PyInstaller takes both)."""
    return [source for source in sources if not (PROJECT_ROOT / source).exists()]


def test_a_missing_data_source_is_reported():
    """The check fails for a source that exists as neither a file nor a directory."""
    assert _missing_sources(sources=['pyproject.toml', 'src', 'no/such/source']) == [
        'no/such/source'
    ]


def test_spec_script_and_data_sources_exist():
    """The Analysis script exists, and every datas source exists as a file or a directory."""
    scripts = ast.literal_eval(_spec_analysis_call().args[0])
    data_sources = [source for source, _destination in _spec_datas()]

    assert all((PROJECT_ROOT / script).is_file() for script in scripts), scripts
    assert data_sources
    assert not _missing_sources(sources=data_sources)


def test_the_spec_bundles_the_resources_where_bitmappy_reads_them():
    """The frozen app finds the sprite library where SPRITE_CONFIG_DIR looks for it.

    PyInstaller sets a bundled module's __file__ under sys._MEIPASS, so the frozen Bitmappy
    reads <_MEIPASS>/bitmappy/resources/sprites: a datas destination must cover that path, and
    its source must hold the sprite library there.
    """
    package_parent = Path(bitmappy.__file__).resolve().parent.parent
    sprite_library_in_bundle = PurePosixPath(
        SPRITE_CONFIG_DIR.resolve().relative_to(package_parent).as_posix()
    )
    covering_datas = [
        (source, PurePosixPath(destination))
        for source, destination in _spec_datas()
        if sprite_library_in_bundle.is_relative_to(destination)
    ]

    assert sprite_library_in_bundle == PurePosixPath('bitmappy/resources/sprites')
    assert covering_datas
    for source, destination in covering_datas:
        bundled_sprite_library = (
            PROJECT_ROOT / source / sprite_library_in_bundle.relative_to(destination)
        )
        assert sorted(path.name for path in bundled_sprite_library.glob('*.toml')) == sorted(
            path.name for path in SPRITE_CONFIG_DIR.glob('*.toml')
        )


def test_spec_lists_the_audio_module_pygame_sdl2_imports():
    """pygame._sdl2 imports pygame._sdl2.audio when the package is imported; list it explicitly."""
    assert 'pygame._sdl2.audio' in _spec_hidden_imports()


def test_spec_names_only_hook_directories_that_exist():
    """Every hookspath entry is a directory: PyInstaller ignores a missing one silently.

    The spec names none today (the AI client is the engine's own code, with no provider modules
    found by globbing), so a hook directory added later has to be there.
    """
    hook_paths = next(
        ast.literal_eval(keyword.value)
        for keyword in _spec_analysis_call().keywords
        if keyword.arg == 'hookspath'
    )

    assert all((PROJECT_ROOT / hook_path).is_dir() for hook_path in hook_paths)


def _engine_font_data_files() -> list[Path]:
    """Return every engine font data file read at run time.

    The probe catalog and its files (every font resolution runs the probe), the engine catalog
    and each bundled core face, each catalog's license texts, and the bundled Vera folder.

    Returns:
        list[Path]: The files, resolved.

    """
    files: list[Path] = [
        BUNDLED_FONT_DIRECTORY / name.name for name in BUNDLED_FONT_DIRECTORY.iterdir()
    ]
    for catalog_path in (PROBE_CATALOG_PATH, ENGINE_CATALOG_PATH):
        catalog = load_catalog(path=catalog_path)
        files.append(catalog_path)
        for entry in catalog.fonts:
            if not entry.license.text.startswith('https://'):
                files.append(catalog.directory / entry.license.text)
            files.extend(
                bundled_path
                for font_file in entry.files
                if (bundled_path := catalog.bundled_path(file=font_file)) is not None
            )
    return [path.resolve() for path in files]


def _bundled_files(*, datas: list[tuple[str, str]]) -> dict[PurePosixPath, Path]:
    """Expand datas pairs into the files the bundle holds, as PyInstaller copies them.

    A directory source puts each file under it at destination/<path under the source>; a file
    source puts the file at destination/<its name>.

    Returns:
        dict[PurePosixPath, Path]: Each path in the bundle to its source file, resolved.

    """
    bundled: dict[PurePosixPath, Path] = {}
    for source, destination in datas:
        source_path = PROJECT_ROOT / source
        if source_path.is_dir():
            for file in source_path.rglob('*'):
                if file.is_file():
                    bundle_path = (
                        PurePosixPath(destination) / file.relative_to(source_path).as_posix()
                    )
                    bundled[bundle_path] = file.resolve()
        else:
            bundled[PurePosixPath(destination) / source_path.name] = source_path.resolve()
    return bundled


def _unpackaged_files(*, files: list[Path], datas: list[tuple[str, str]]) -> list[str]:
    """Return the engine files the bundle does not hold where the frozen engine reads them.

    A bundled glitchygames module's __file__ is under _MEIPASS at glitchygames/, so a file at
    src/glitchygames/<rest> is read from <_MEIPASS>/glitchygames/<rest>.

    Returns:
        list[str]: The missing files, as paths in the bundle.

    """
    source_root = (PROJECT_ROOT / 'src').resolve()
    bundled = _bundled_files(datas=datas)
    return [
        bundle_path.as_posix()
        for file in files
        if bundled.get(bundle_path := PurePosixPath(file.relative_to(source_root).as_posix()))
        != file
    ]


def test_an_unpackaged_engine_file_is_reported():
    """The check names an unbundled file, and accepts one a folder or a file pair bundles."""
    probe_folder = BUNDLED_FONT_DIRECTORY.parent / 'probe'
    files = [(probe_folder / 'catalog.toml').resolve(), ENGINE_CATALOG_PATH.resolve()]
    file_pair = ('src/glitchygames/fonts/catalog.toml', 'glitchygames/fonts')
    folder_pair = ('src/glitchygames/fonts/probe', 'glitchygames/fonts/probe')

    assert _unpackaged_files(files=files, datas=[file_pair]) == [
        'glitchygames/fonts/probe/catalog.toml'
    ]
    assert _unpackaged_files(files=files, datas=[file_pair, folder_pair]) == []


def test_the_spec_bundles_every_engine_font_file_read_at_run_time():
    """The frozen app holds the probe, the catalogs, every core face and license, and Vera.

    Every font resolution runs the capability probe, which reads probe/catalog.toml and its
    files: without them the frozen app's bundled fonts fail and shaped lines crash.
    """
    files = _engine_font_data_files()

    assert PROBE_CATALOG_PATH.resolve() in files
    assert _unpackaged_files(files=files, datas=_spec_datas()) == []


# Engine data files the frozen Bitmappy does not bundle, each with why no run-time path of the
# frozen app reads it (checked 2026-12-06 by grepping src/glitchygames for readers). A new
# non-Python file under src/glitchygames fails the sweep below until it is bundled in
# bitmappy.spec or named here with its reason.
UNBUNDLED_ENGINE_DATA = {
    'py.typed': 'a typing marker for installed wheels; nothing reads it',
    '_git_archival.txt': 'git archive metadata; the frozen app carries a build stamp instead',
    'ai/': 'documentation beside the AI code',
    'templates/': 'cookiecutter templates the engine never reads at run time',
    'resources/sounds/': (
        'sounds only the games load (tests/test_engine_resources.py); no reader in the engine '
        'or in Bitmappy'
    ),
    'christmas_tree.spr': 'a sprite no engine code loads (examples and tests only)',
    'hi.spr': 'a sprite no engine code loads (examples and tests only)',
    'ini.spr': 'a sprite no engine code loads (examples and tests only)',
    'save.spr': 'a sprite no engine code loads (examples and tests only)',
    'sprite.spr': 'a sprite no engine code loads (examples and tests only)',
    'thingy.spr': 'a sprite no engine code loads (examples and tests only)',
    'yaml.spr': 'a sprite no engine code loads (examples and tests only)',
    'color/resources/README.md': 'documentation beside the palettes',
}


def _engine_data_files() -> list[Path]:
    """Return every non-Python file in the engine package, resolved.

    Returns:
        list[Path]: The files, sorted.

    """
    engine_root = (PROJECT_ROOT / 'src' / 'glitchygames').resolve()
    return sorted(
        file.resolve()
        for file in engine_root.rglob('*')
        if file.is_file()
        and file.suffix not in {'.py', '.pyc'}
        and '__pycache__' not in file.parts
        and file.name != '.DS_Store'
    )


def _unaccounted_engine_data(*, datas: list[tuple[str, str]]) -> list[str]:
    """Return the engine data files neither bundled by datas nor named in UNBUNDLED_ENGINE_DATA.

    Returns:
        list[str]: The files, as paths under glitchygames/.

    """
    source_root = (PROJECT_ROOT / 'src').resolve()
    engine_root = source_root / 'glitchygames'
    bundled = _bundled_files(datas=datas)
    unaccounted: list[str] = []
    for file in _engine_data_files():
        bundle_path = PurePosixPath(file.relative_to(source_root).as_posix())
        relative = file.relative_to(engine_root).as_posix()
        if bundled.get(bundle_path) == file:
            continue
        if any(relative == name or relative.startswith(name) for name in UNBUNDLED_ENGINE_DATA):
            continue
        unaccounted.append(bundle_path.as_posix())
    return unaccounted


def test_an_unbundled_engine_data_file_is_reported():
    """The sweep names a data folder the spec leaves out, and accepts it once bundled."""
    tunes = ('src/glitchygames/audio/listening/tunes', 'glitchygames/audio/listening/tunes')
    other_datas = [pair for pair in _spec_datas() if pair[0] != tunes[0]]

    missing = _unaccounted_engine_data(datas=other_datas)

    assert 'glitchygames/audio/listening/tunes/index.json' in missing
    assert _unaccounted_engine_data(datas=[*other_datas, tunes]) == []


def test_every_engine_data_file_is_bundled_or_named_as_unread():
    """Every engine data file the frozen app can read is in bitmappy.spec's datas.

    The listening tunes (pipe_tunes.TUNES_DIRECTORY, read by --listening-pipes, a flag on every
    game including Bitmappy) were missing because only fonts were checked; this covers every
    non-Python file in the engine package.
    """
    assert _unaccounted_engine_data(datas=_spec_datas()) == []


def test_the_spec_bundles_every_listening_tune_the_index_names():
    """Each tune file the listening index names is held where the frozen engine reads it."""
    tune_files = [
        (pipe_tunes.TUNES_DIRECTORY / str(entry['file'])).resolve()
        for entry in pipe_tunes.tune_entries()
    ]
    tune_files.append((pipe_tunes.TUNES_DIRECTORY / pipe_tunes.TUNES_INDEX_FILE).resolve())

    assert len(tune_files) > 1
    assert _unpackaged_files(files=tune_files, datas=_spec_datas()) == []
