"""One implementation of a disk cache's files, shared by every kind of cache.

plans/2026-12-28-persistent-sprite-compile-cache.md, decision 1 (the owner, 2026-12-28: "do it
the same way we do for sound"): the lock, the prune, the atomic write, the game-folder rule and
the folder walk live in ``glitchygames.disk_cache_files`` and
``glitchygames.cache_inventory_kinds``, and a cache module (the sound cache's, and the sprite
cache's when it is built) calls them. Mirrored copies drift, so a cache module defining its own is
the defect these tests catch: once for the source (no cache module imports what those rules are
built from, or defines their names), and once for behavior (the sound cache's calls reach the
shared code).
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from glitchygames import cache_inventory_kinds, disk_cache_files
from glitchygames.audio import cache_inventory, disk_cache
from glitchygames.audio.disk_cache import DiskSoundCache
from glitchygames.sprites import cache_inventory as sprite_cache_inventory

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

SOURCE_ROOT = Path(__file__).resolve().parent.parent / 'src' / 'glitchygames'

# Every module of a cache of some kind
CACHE_MODULES = (
    SOURCE_ROOT / 'audio' / 'disk_cache.py',
    SOURCE_ROOT / 'audio' / 'cache_inventory.py',
    SOURCE_ROOT / 'fonts' / 'font_cache.py',
    SOURCE_ROOT / 'sprites' / 'disk_cache.py',
    SOURCE_ROOT / 'sprites' / 'cache_inventory.py',
)
SHARED_MODULES = (
    SOURCE_ROOT / 'disk_cache_files.py',
    SOURCE_ROOT / 'cache_inventory_kinds.py',
)

# The modules a lock, an atomic write, a prune or a folder removal are built from
MODULES_ONLY_THE_SHARED_CODE_IMPORTS = {'filelock', 'tempfile', 'shutil', 'operator'}
# The names of the rules themselves (disk_cache_files and cache_inventory_kinds define them)
NAMES_ONLY_THE_SHARED_CODE_DEFINES = {
    'GAME_FOLDER_NAME',
    'STALE_TEMPORARY_FILE_SECONDS',
    'TEMPORARY_MARKER',
    'KEY_PREFIX_LENGTH',
    'write_lock',
    'WriteObservers',
    'write_aside_then_replace',
    'prune',
    'game_directory',
    'engine_directory',
    'child_folders',
    'remove_if_empty',
    'remove_folders',
    'find_version_folders',
    'engine_versions_to_remove',
    'verify_folders',
    'write_whole_or_raise',
}


def _imported_top_level_modules(path: Path) -> set[str]:
    imported: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported.add(node.module.split('.')[0])
    return imported


def _module_level_names(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


@pytest.mark.parametrize('cache_module', CACHE_MODULES, ids=lambda path: path.name)
def test_a_cache_module_imports_nothing_a_lock_or_a_prune_is_built_from(
    cache_module: Path,
) -> None:
    """A cache module that imports filelock, tempfile, shutil or operator has its own copy."""
    assert not _imported_top_level_modules(cache_module) & MODULES_ONLY_THE_SHARED_CODE_IMPORTS


@pytest.mark.parametrize('cache_module', CACHE_MODULES, ids=lambda path: path.name)
def test_a_cache_module_defines_none_of_the_shared_rules(cache_module: Path) -> None:
    """The lock, prune, atomic write, folder rule and folder walk are defined once."""
    assert not _module_level_names(cache_module) & NAMES_ONLY_THE_SHARED_CODE_DEFINES


@pytest.mark.parametrize(
    'name', sorted(NAMES_ONLY_THE_SHARED_CODE_DEFINES - {'child_folders', 'remove_if_empty'})
)
def test_each_shared_rule_is_defined_in_exactly_one_shared_module(name: str) -> None:
    """Each rule is in the shared modules once: not twice there, and not in a cache module."""
    definers = [
        path for path in (*CACHE_MODULES, *SHARED_MODULES) if name in _module_level_names(path)
    ]
    assert len(definers) == 1
    assert definers[0] in SHARED_MODULES


def test_the_sound_cache_reaches_the_shared_files_code(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """A write, a lock, a prune and the folder rules of the sound cache are the shared ones."""
    spies = {
        name: mocker.spy(disk_cache_files, name)
        for name in (
            'write_aside_then_replace',
            'write_lock',
            'prune',
            'game_directory',
            'engine_directory',
            'file_path',
            'cache_root',
        )
    }
    cache = DiskSoundCache(directory=tmp_path, limit_bytes=1)
    key = 'abcdef'
    samples = disk_cache.np.zeros(4, dtype='int16')

    disk_cache.sounds_directory(root=tmp_path, game='game', render_version=1)
    disk_cache.engine_sounds_directory(root=tmp_path, render_version=1)
    disk_cache.sound_cache_root()
    with cache.write_lock(identity_key=key) as held:
        assert held
        cache.write(identity_key=key, samples_int16=samples, peak=0.5, sample_rate=44100)
    cache.prune()

    for name, spy in spies.items():
        assert spy.call_count >= 1, name


def test_the_sound_inventory_reaches_the_shared_folder_walk(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """The sound inventory lists and removes folders through the shared walk."""
    spies = {
        name: mocker.spy(cache_inventory_kinds, name)
        for name in ('find_version_folders', 'find_numbered_folders', 'remove_folders')
    }
    # cache_inventory imported the names, so the spies must be on the names it calls
    for name, spy in spies.items():
        mocker.patch.object(cache_inventory, name, spy)
    version_folder = tmp_path / 'game' / 'sounds' / '1'
    version_folder.mkdir(parents=True)
    (version_folder / 'ab').mkdir()
    (version_folder / 'ab' / 'abcdef.wav').write_bytes(b'x')

    cache_inventory.inventory(root=tmp_path)
    cache_inventory.clear(root=tmp_path)

    for name, spy in spies.items():
        assert spy.call_count >= 1, name
    assert not (tmp_path / 'game').exists()


def test_the_sprite_inventory_reaches_the_shared_folder_walk(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """The sprite inventory lists, verifies and removes folders through the same shared walk."""
    spies = {
        name: mocker.spy(cache_inventory_kinds, name)
        for name in (
            'find_version_folders',
            'remove_folders',
            'verify_folders',
            'engine_versions_to_remove',
        )
    }
    # sprites.cache_inventory imported the names, so the spies must be on the names it calls
    for name, spy in spies.items():
        mocker.patch.object(sprite_cache_inventory, name, spy)
    version_folder = tmp_path / 'game' / 'sprites' / '1'
    version_folder.mkdir(parents=True)
    (version_folder / 'ab').mkdir()
    (version_folder / 'ab' / 'abcdef.gsc').write_bytes(b'x')

    sprite_cache_inventory.inventory(root=tmp_path)
    sprite_cache_inventory.verify(root=tmp_path)
    sprite_cache_inventory.keep_newest_engine_versions(root=tmp_path, compile_version=1)
    sprite_cache_inventory.clear(root=tmp_path)

    for name, spy in spies.items():
        assert spy.call_count >= 1, name
    assert not (tmp_path / 'game').exists()


def test_both_caches_verify_through_the_one_shared_walk(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """The sound cache's ``verify`` reads its files through ``verify_folders`` too."""
    spy = mocker.spy(cache_inventory_kinds, 'verify_folders')
    mocker.patch.object(cache_inventory, 'verify_folders', spy)

    cache_inventory.verify(root=tmp_path)

    assert spy.call_count == 1


def test_the_font_cache_reaches_the_shared_files_code(
    tmp_path: Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The font cache's root, write, observers and folder removal are the shared ones."""
    from glitchygames.fonts import font_cache

    spies = {
        'cache_root': mocker.spy(disk_cache_files, 'cache_root'),
        'write_whole_or_raise': mocker.spy(disk_cache_files, 'write_whole_or_raise'),
        'notify': mocker.spy(disk_cache_files.WriteObservers, 'notify'),
        'remove_if_empty': mocker.spy(cache_inventory_kinds, 'remove_if_empty'),
    }
    monkeypatch.setenv(font_cache.FONT_CACHE_ROOT_VARIABLE, str(tmp_path))
    assert font_cache.font_cache_root() == tmp_path

    font_cache.write_text_atomically(destination=tmp_path / 'fonts' / 'a.toml', text='a = 1\n')
    (tmp_path / 'fonts' / 'a.toml').unlink()
    font_cache.clear(root=tmp_path, font_ids=['no-such-face'])
    # A clear that removed a file goes on to the folders it left empty
    face = tmp_path / 'fonts' / 'a-face'
    face.mkdir()
    (face / f'{"0" * 16}.ttf').write_bytes(b'x')
    font_cache.clear(root=tmp_path)

    for name, spy in spies.items():
        assert spy.call_count >= 1, name


def test_a_shared_write_raises_what_the_system_refuses_and_leaves_no_temporary_file(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """``write_whole_or_raise`` raises ``OSError``; ``write_aside_then_replace`` reports it."""
    import logging

    target = tmp_path / 'ab' / 'file.bin'
    mocker.patch.object(Path, 'replace', side_effect=OSError('refused'))

    with pytest.raises(OSError, match='refused'):
        disk_cache_files.write_whole_or_raise(path=target, content=b'abc')
    assert list(target.parent.iterdir()) == []

    written = disk_cache_files.write_aside_then_replace(
        path=target, data=b'abc', logger=logging.getLogger('test'), description='File'
    )
    assert written is False
    assert list(target.parent.iterdir()) == []
