"""Tests for the sprite cache's inventory, clearing, verify and fill (sprites/cache_inventory.py).

plans/2026-12-28-persistent-sprite-compile-cache.md, decisions 1 and 13, build step 5: the cache's
operations are an engine API that the ``sprite-cache-*`` tools and the tests share, the sound
cache's model (tests/audio/test_cache_inventory.py) on the one shared folder walk.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest

import glitchygames
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import cache_inventory, disk_cache
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.cache_inventory import (
    clear,
    fill,
    inventory,
    keep_newest_engine_versions,
    verify,
)
from glitchygames.sprites.compiled_sprites import ENGINE_SPRITE_CACHE
from glitchygames.sprites.disk_cache import (
    SPRITE_SUFFIX,
    current_layers,
    disk_key,
    engine_sprites_directory,
    sprites_directory,
)
from glitchygames.sprites.factory import SpriteFactory
from tests.sprites.sprite_cache_support import (
    CURRENT,
    RAGGED_ROWS_TOML,
    sprite_toml_text,
    write_sprites,
)

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('display')


@pytest.fixture
def display() -> None:
    """Give the sprite loader a display (nothing is drawn on it)."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


@pytest.fixture(autouse=True)
def current_compile_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make CURRENT the compile version the inventory and a game's first load take as current."""
    monkeypatch.setattr(cache_inventory, 'SPRITE_COMPILE_VERSION', CURRENT)
    monkeypatch.setattr(disk_cache, 'SPRITE_COMPILE_VERSION', CURRENT)


def engine_versions(root: Path) -> set[int]:
    """Return the engine folder's compile versions on disk.

    Returns:
        The versions.
    """
    return {
        folder.compile_version for folder in inventory(root=root).folders if folder.game == 'engine'
    }


# --- inventory ------------------------------------------------------------------------------------


def test_the_inventory_lists_each_folder_with_its_files_bytes_and_staleness(tmp_path: Path):
    """Game then version order; the engine folder listed as the game ``engine``; old is stale."""
    write_sprites(tmp_path, game='zombies', count=2)
    write_sprites(tmp_path, game='zombies', version=CURRENT - 1, count=1)
    write_sprites(tmp_path, game='paddleslap', count=3)
    write_sprites(tmp_path, game='', count=1, engine=True)

    found = inventory(root=tmp_path)

    assert [
        (folder.game, folder.compile_version, folder.sprite_count) for folder in found.folders
    ] == [
        ('engine', CURRENT, 1),
        ('paddleslap', CURRENT, 3),
        ('zombies', CURRENT - 1, 1),
        ('zombies', CURRENT, 2),
    ]
    assert [folder.stale for folder in found.folders] == [False, False, True, False]
    assert all(folder.size_bytes > 0 for folder in found.folders)
    assert found.total_bytes == sum(folder.size_bytes for folder in found.folders)
    assert found.stale_bytes == found.folders[2].size_bytes


def test_a_newer_compile_version_than_ours_is_not_stale(tmp_path: Path):
    """Another engine on the machine may be newer: removing its files would thrash both."""
    write_sprites(tmp_path, game='zombies', version=CURRENT + 1, count=1)

    assert not inventory(root=tmp_path).folders[0].stale


def test_the_inventory_ignores_what_is_not_the_caches(tmp_path: Path):
    """A stray file, a folder of another shape and a version that is no number: not listed."""
    write_sprites(tmp_path, game='zombies', count=1)
    (tmp_path / 'notes.txt').write_text('mine', encoding='utf-8')
    (tmp_path / 'photos' / 'trip').mkdir(parents=True)
    (tmp_path / 'zombies' / 'sprites' / 'latest').mkdir()
    (tmp_path / 'zombies' / 'sounds' / '3').mkdir(parents=True)
    (tmp_path / 'zombies' / 'sprites' / str(CURRENT) / 'ab').mkdir(exist_ok=True)
    (tmp_path / 'zombies' / 'sprites' / str(CURRENT) / 'ab' / 'ab.lock').write_text(
        '', encoding='utf-8'
    )

    found = inventory(root=str(tmp_path))

    assert [(folder.game, folder.sprite_count) for folder in found.folders] == [('zombies', 1)]


def test_the_inventory_of_a_root_that_does_not_exist_is_empty(tmp_path: Path):
    """Nothing there, so nothing listed and no error."""
    assert inventory(root=tmp_path / 'nowhere').folders == ()


# --- clear ----------------------------------------------------------------------------------------


def test_clearing_a_game_leaves_the_engine_folder_and_other_games(tmp_path: Path):
    """sprite-cache-clear --game X removes X's folders only (decision 13)."""
    write_sprites(tmp_path, game='zombies', count=2)
    write_sprites(tmp_path, game='paddleslap', count=1)
    engine_folder = write_sprites(tmp_path, game='', count=1, engine=True)

    report = clear(root=tmp_path, game='zombies')

    assert report.removed_sprites == 2
    assert report.freed_bytes > 0
    assert engine_folder.is_dir()
    assert [folder.game for folder in inventory(root=tmp_path).folders] == ['engine', 'paddleslap']
    assert not (tmp_path / 'zombies').exists(), 'the emptied game folder goes too'


def test_a_full_clear_removes_the_engine_folder_and_leaves_the_root(tmp_path: Path):
    """Everything goes, the engine's folder too; the root itself and a stray file stay."""
    write_sprites(tmp_path, game='zombies', count=1)
    write_sprites(tmp_path, game='', count=1, engine=True)
    (tmp_path / 'notes.txt').write_text('mine', encoding='utf-8')

    report = clear(root=tmp_path)

    assert report.removed_sprites == 2
    assert [path.name for path in tmp_path.iterdir()] == ['notes.txt']


def test_a_stale_only_clear_removes_only_older_compile_versions(tmp_path: Path):
    """The current and a newer version stay."""
    write_sprites(tmp_path, game='zombies', version=CURRENT - 1, count=1)
    write_sprites(tmp_path, game='zombies', version=CURRENT, count=2)
    write_sprites(tmp_path, game='zombies', version=CURRENT + 1, count=1)

    report = clear(root=tmp_path, stale_only=True)

    assert report.removed_sprites == 1
    assert [folder.compile_version for folder in inventory(root=tmp_path).folders] == [
        CURRENT,
        CURRENT + 1,
    ]


def test_a_clear_never_removes_what_is_not_the_caches(tmp_path: Path):
    """The root may be a player's folder: only the cache's own folders are removed."""
    write_sprites(tmp_path, game='zombies', count=1)
    (tmp_path / 'zombies' / 'saves').mkdir()
    (tmp_path / 'zombies' / 'saves' / 'slot1.toml').write_text('level = 3', encoding='utf-8')
    (tmp_path / 'notes.txt').write_text('mine', encoding='utf-8')

    clear(root=tmp_path)

    assert (tmp_path / 'zombies' / 'saves' / 'slot1.toml').is_file()
    assert (tmp_path / 'notes.txt').is_file()
    assert not (tmp_path / 'zombies' / 'sprites').exists()


# --- the engine folder's versions -----------------------------------------------------------------


def test_a_launch_keeps_its_own_and_the_newest_other_engine_version(tmp_path: Path):
    """Versions 3, 5 and 6 with 6 running: 5 and 6 stay, 3 goes, its sprites counted."""
    for version in (3, 5, 6):
        write_sprites(tmp_path, game='', version=version, count=2, engine=True)

    report = keep_newest_engine_versions(root=tmp_path, compile_version=6)

    assert engine_versions(tmp_path) == {5, 6}
    assert report.removed_sprites == 2
    assert report.freed_bytes > 0


def test_a_launch_on_an_older_version_keeps_its_own(tmp_path: Path):
    """A game on version 4 beside 6 and 7 keeps its own 4 and the newest other, 7."""
    for version in (4, 6, 7):
        write_sprites(tmp_path, game='', version=version, count=1, engine=True)

    keep_newest_engine_versions(root=str(tmp_path), compile_version=4)

    assert engine_versions(tmp_path) == {4, 7}


def test_a_lone_engine_version_is_kept(tmp_path: Path):
    """One other version and none of the launch's own: it is the newest other, so it stays."""
    write_sprites(tmp_path, game='', version=2, count=1, engine=True)

    report = keep_newest_engine_versions(root=tmp_path, compile_version=5)

    assert engine_versions(tmp_path) == {2}
    assert report.removed_sprites == 0


def test_keeping_the_engine_versions_never_touches_a_games_folders(tmp_path: Path):
    """A game's stale folder is the game's own sweep's business."""
    write_sprites(tmp_path, game='paddleslap', version=1, count=1)
    for version in (1, 2, 3):
        write_sprites(tmp_path, game='', version=version, count=1, engine=True)

    keep_newest_engine_versions(root=tmp_path, compile_version=3)

    assert sprites_directory(root=tmp_path, game='paddleslap', compile_version=1).is_dir()


# --- a game's first load sweeps older versions ----------------------------------------------------


def test_a_games_first_load_sweeps_its_own_stale_versions_and_the_engines_but_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """The sweep step 3 left: ``current_layers`` clears what only an older engine wrote.

    That is the game's older versions, and the engine's but its own and the newest other.

    No game runs here, so the folder is ``no-game``; another game's folders are left alone.
    """
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, str(tmp_path))
    for version in (1, 2, CURRENT):
        write_sprites(tmp_path, game=disk_cache.NO_GAME_CACHE_FOLDER, version=version, count=1)
    for version in (1, 2, CURRENT, CURRENT + 1):
        write_sprites(tmp_path, game='', version=version, count=1, engine=True)
    write_sprites(tmp_path, game='paddleslap', version=1, count=1)

    with caplog.at_level(logging.INFO, logger='game.sprites.disk_cache'):
        layers = current_layers()

    assert layers is not None
    found = {(folder.game, folder.compile_version) for folder in inventory(root=tmp_path).folders}
    assert found == {
        ('no-game', CURRENT),
        ('engine', CURRENT),
        ('engine', CURRENT + 1),
        ('paddleslap', 1),
    }
    assert (
        'Removed 2 sprites of older compile versions from the no-game sprite cache' in caplog.text
    )
    assert 'from the engine sprite cache' in caplog.text


def test_a_games_first_load_with_nothing_stale_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """A sweep that removed nothing logs nothing."""
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, str(tmp_path))
    write_sprites(tmp_path, game=disk_cache.NO_GAME_CACHE_FOLDER, count=1)

    with caplog.at_level(logging.INFO, logger='game.sprites.disk_cache'):
        assert current_layers() is not None

    assert 'Removed' not in caplog.text


# --- verify ---------------------------------------------------------------------------------------


def test_verify_of_a_cache_in_good_order_finds_nothing_damaged(tmp_path: Path):
    """Every file read back: counted, none damaged."""
    write_sprites(tmp_path, game='zombies', count=2)
    write_sprites(tmp_path, game='', count=1, engine=True)

    report = verify(root=tmp_path)

    assert (report.checked, report.damaged) == (3, ())


def test_verify_lists_each_damaged_file_and_why_and_removes_nothing(tmp_path: Path):
    """A cut file, a flipped byte and a file that cannot be read are each named, with a reason."""
    folder = write_sprites(tmp_path, game='zombies', count=4)
    files = sorted(folder.rglob(f'*{SPRITE_SUFFIX}'))
    files[0].write_bytes(files[0].read_bytes()[:-5])
    flipped = bytearray(files[1].read_bytes())
    flipped[20] ^= 0xFF
    files[1].write_bytes(bytes(flipped))
    files[2].unlink()
    files[2].mkdir()  # a folder where a file should be: it cannot be read

    report = verify(root=tmp_path)

    assert report.checked == 4
    reasons = {damaged.path: damaged.reason for damaged in report.damaged}
    assert set(reasons) == set(files[:3])
    assert 'digest' in reasons[files[0]]
    assert 'digest' in reasons[files[1]]
    assert reasons[files[2]].startswith('cannot be read')
    assert files[0].exists()
    assert files[1].exists()


def test_verify_of_one_game_reads_only_that_games_folders(tmp_path: Path):
    """The other game's damaged file is not this game's business."""
    write_sprites(tmp_path, game='zombies', count=1)
    other = write_sprites(tmp_path, game='paddleslap', count=1)
    next(other.rglob(f'*{SPRITE_SUFFIX}')).write_bytes(b'not a sprite')

    assert verify(root=tmp_path, game='zombies').damaged == ()
    assert verify(root=tmp_path, game='paddleslap').checked == 1
    assert len(verify(root=tmp_path, game='paddleslap').damaged) == 1
    assert len(verify(root=tmp_path).damaged) == 1


def test_verify_reads_a_file_of_another_compile_version_as_well_formed(tmp_path: Path):
    """A stale folder's files are not damaged: only an older engine wrote them."""
    write_sprites(tmp_path, game='zombies', version=CURRENT - 1, count=1)

    assert verify(root=tmp_path).damaged == ()


# --- fill -----------------------------------------------------------------------------------------


def write_package(directory: Path) -> Path:
    """Write a stand-in game package: sprite files, a TOML file that is no sprite, a ragged sprite.

    The ragged one's rows are repaired, so its compile is never cached.

    Returns:
        The package directory.
    """
    package = directory / 'game_package'
    (package / 'art').mkdir(parents=True)
    (package / 'art' / 'one.toml').write_text(sprite_toml_text(1), encoding='utf-8')
    (package / 'two.toml').write_text(sprite_toml_text(2), encoding='utf-8')
    (package / 'settings.toml').write_text('[game]\nlevels = 3\n', encoding='utf-8')
    (package / 'ragged.toml').write_text(RAGGED_ROWS_TOML, encoding='utf-8')
    return package


def engine_asset_count() -> int:
    """Count the engine package's own sprite files, found by content.

    Returns:
        The count.
    """
    from glitchygames.testing.sprite_files import sprite_files_by_content

    engine_directory = Path(glitchygames.__file__ or '').parent
    return len(sprite_files_by_content(candidate_files=engine_directory.rglob('*.toml')))


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_fill_compiles_a_games_sprites_into_its_folder_and_the_engines_into_the_engine_folder(
    tmp_path: Path,
):
    """Every sprite file the package holds (found by content) lands in the game's folder.

    The engine's own (``glitchygames/assets``) land once in the engine's; a file that is no sprite
    and a compile that is never written are not files.
    """
    package = write_package(tmp_path)
    root = tmp_path / 'cache'

    report = fill(root=root, game_name='zombies', package_directory=package)

    assert report.folder == sprites_directory(root=root, game='zombies', compile_version=CURRENT)
    assert report.engine_folder == engine_sprites_directory(root=root, compile_version=CURRENT)
    assert len(list(report.folder.rglob(f'*{SPRITE_SUFFIX}'))) == 2
    assert len(list(report.engine_folder.rglob(f'*{SPRITE_SUFFIX}'))) == engine_asset_count()
    assert report.written == 2 + engine_asset_count()
    assert report.already_kept == 0
    assert report.skipped == 1, 'the ragged sprite repairs its rows: never cached'


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired', count=2)
def test_a_second_fill_writes_nothing_more(tmp_path: Path, mocker: MockerFixture):
    """Idempotent: every file is counted as kept, none compiled or written again."""
    package = write_package(tmp_path)
    root = tmp_path / 'cache'
    first = fill(root=root, game_name='zombies', package_directory=package)
    before = {path: path.stat().st_mtime_ns for path in root.rglob(f'*{SPRITE_SUFFIX}')}
    compile_spy = mocker.spy(AnimatedSprite, 'compile_text_by_loading')

    second = fill(root=root, game_name='zombies', package_directory=package)

    assert {path: path.stat().st_mtime_ns for path in root.rglob(f'*{SPRITE_SUFFIX}')} == before
    assert (second.written, second.already_kept) == (0, first.written)
    assert second.skipped == first.skipped
    # Only the one never-cached sprite is compiled again (it is never a file to find)
    assert compile_spy.call_count == 1


def test_fill_counts_a_text_the_loader_refuses_as_skipped(tmp_path: Path):
    """A sprite file whose values fail the schema raises on every load: nothing is made."""
    package = tmp_path / 'package'
    package.mkdir()
    bad = '[sprite]\nname = "bad"\npixels = """\nab\nba\n"""\n\n[colors."a"]\nred = 999\n'
    (package / 'bad.toml').write_text(bad, encoding='utf-8')

    report = fill(root=tmp_path / 'cache', game_name='zombies', package_directory=package)

    assert report.skipped == 1
    assert len(list(report.folder.rglob(f'*{SPRITE_SUFFIX}'))) == 0


def test_a_sprite_another_process_wrote_while_fill_compiled_it_is_counted_as_kept(
    tmp_path: Path, mocker: MockerFixture
):
    """Two fills at once: the lock lets one write, and the other counts the file as kept."""
    package = tmp_path / 'package'
    package.mkdir()
    text = sprite_toml_text(1)
    (package / 'one.toml').write_text(text, encoding='utf-8')
    root = tmp_path / 'cache'
    layers = disk_cache.layers_in(root=root, game='zombies')
    real_store = disk_cache.SpriteDiskLayers.store

    def the_other_process_writes_first(self, **arguments):
        real_store(self, **arguments)  # the other process's write
        return False  # this one found the file there under the lock

    mocker.patch.object(disk_cache.SpriteDiskLayers, 'store', the_other_process_writes_first)

    report = fill(root=root, game_name='zombies', package_directory=package)

    assert layers.game.has(text=text, sprite_class=AnimatedSprite)
    assert report.already_kept >= 1
    assert report.written == 0
    assert report.skipped == 0


def test_fill_with_no_package_fills_only_the_engines(tmp_path: Path):
    """A game whose package cannot be found still gets the engine's sprites."""
    report = fill(root=tmp_path, game_name='zombies', package_directory=None)

    assert report.written == engine_asset_count()
    assert not report.folder.exists()


def test_a_second_games_fill_finds_the_engines_sprites_kept(tmp_path: Path):
    """The engine's own are stored once for every game."""
    first = fill(root=tmp_path, game_name='zombies', package_directory=None)

    second = fill(root=tmp_path, game_name='paddleslap', package_directory=None)

    assert (second.written, second.already_kept) == (0, first.written)


def test_a_game_named_engine_is_refused_by_fill(tmp_path: Path):
    """No game may be the engine's folder."""
    with pytest.raises(ValueError, match='game'):
        fill(root=tmp_path, game_name='engine', package_directory=None)


def test_fill_follows_a_link_to_a_file_once(tmp_path: Path):
    """A file the package reaches twice (a link) is one sprite."""
    package = tmp_path / 'package'
    package.mkdir()
    (package / 'one.toml').write_text(sprite_toml_text(1), encoding='utf-8')
    Path(package / 'link.toml').symlink_to(package / 'one.toml')

    report = fill(root=tmp_path / 'cache', game_name='zombies', package_directory=package)

    assert len(list(report.folder.rglob(f'*{SPRITE_SUFFIX}'))) == 1
    assert report.already_kept == 0


@pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
def test_a_launch_after_a_fill_reads_every_sprite_and_compiles_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
):
    """The point of fill: what it wrote is what a load reads (the key is the loader's own).

    The sprite files load the way a game's do, through ``SpriteFactory`` and by path, with the
    memory cache empty and the compile made to fail: every one must come from the disk layer.
    """
    package = write_package(tmp_path)
    root = tmp_path / 'cache'
    monkeypatch.setenv(disk_cache.SPRITE_CACHE_ROOT_VARIABLE, str(root))
    # The loading game is the one filled: no game runs, so its folder is ``no-game``
    fill(root=root, game_name=disk_cache.NO_GAME_CACHE_FOLDER, package_directory=package)
    ENGINE_SPRITE_CACHE.clear()
    mocker.patch.object(
        AnimatedSprite, 'compile_text_by_loading', side_effect=AssertionError('compiled')
    )

    loaded = [
        SpriteFactory.load_sprite(filename=str(path))
        for path in (package / 'art' / 'one.toml', package / 'two.toml')
    ]
    default = SpriteFactory.load_sprite()  # the engine's own raspberry

    assert [sprite.name for sprite in loaded] == ['sprite 1', 'sprite 2']
    assert default.name


def test_the_sprite_files_the_engine_holds_are_the_ones_fill_stores(tmp_path: Path):
    """Each engine asset's file is where a load of it would look: the engine's folder."""
    fill(root=tmp_path, game_name='zombies', package_directory=None)
    layers = disk_cache.layers_in(root=tmp_path, game='zombies')
    raspberry = Path(glitchygames.__file__ or '').parent / 'assets' / 'raspberry.toml'
    text = raspberry.read_text(encoding='utf-8')

    assert layers.engine.has(text=text, sprite_class=AnimatedSprite)
    assert not layers.game.has(text=text, sprite_class=AnimatedSprite)
    assert disk_key(text=text, sprite_class=AnimatedSprite)
