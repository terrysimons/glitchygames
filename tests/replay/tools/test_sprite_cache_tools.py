"""The sprite-cache-* tools: each command and game flag over the cache API (sprite_cache_tools.py).

The API's own rules are tested in tests/sprites/test_sprite_cache_inventory.py; these check what
each tool adds, as tests/replay/tools/test_sound_cache_tools.py does for sounds: which folders it
works on, what it prints, its exit code, and the refusal when there is no disk cache. A command
naming a game runs it as a child: tests/replay/tools/test_an_unseen_game.py covers that, in all
three GAME forms.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.exit_codes import ExitCode
from glitchygames.replay.tools import command
from glitchygames.replay.tools.sprite_cache_tools import (
    sprite_cache_clear_on_the_game,
    sprite_cache_fill_on_the_game,
    sprite_cache_list_on_the_game,
    sprite_cache_size_on_the_game,
    sprite_cache_verify_on_the_game,
)
from glitchygames.scenes import Scene
from glitchygames.sprites import cache_inventory, disk_cache
from glitchygames.sprites.disk_cache import (
    SPRITE_CACHE_ROOT_VARIABLE,
    SPRITE_SUFFIX,
    engine_sprites_directory,
    sprites_directory,
)
from tests.atomic_publish import PUBLISH_FILE_SOURCE
from tests.sprites.sprite_cache_support import CURRENT, sprite_toml_text, write_sprites

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('display')

# A scene class defined here is in package ``tests``: its folder (identity.game_package)
THIS_GAME = 'tests'
OTHER_GAME = 'paddleslap'
COMMANDS = (
    'sprite-cache-list',
    'sprite-cache-size',
    'sprite-cache-verify',
    'sprite-cache-clear',
    'sprite-cache-fill',
)
GAME_HANDLERS = (
    sprite_cache_list_on_the_game,
    sprite_cache_size_on_the_game,
    sprite_cache_verify_on_the_game,
    sprite_cache_clear_on_the_game,
    sprite_cache_fill_on_the_game,
)


class GameWithSprites(Scene):
    """A stand-in game (the scene class is all the tools read of it)."""


@pytest.fixture
def display() -> None:
    """Give the sprite loader a display (nothing is drawn on it)."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


@pytest.fixture(autouse=True)
def current_compile_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Compile version 5 is current, so versions below it are stale."""
    monkeypatch.setattr(cache_inventory, 'SPRITE_COMPILE_VERSION', CURRENT)
    monkeypatch.setattr(disk_cache, 'SPRITE_COMPILE_VERSION', CURRENT)


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The sprite cache's root, a fresh folder (a clear may leave it empty, which is the point).

    Returns:
        The root.
    """
    root = tmp_path / 'sprite-cache'
    root.mkdir()
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, str(root))
    return root


def two_games(root: Path) -> None:
    """This game: two current sprites and one stale; another game: three current."""
    write_sprites(root, game=THIS_GAME, version=CURRENT, count=2)
    write_sprites(root, game=THIS_GAME, version=CURRENT - 1, count=1)
    write_sprites(root, game=OTHER_GAME, version=CURRENT, count=3)


def game_files(root: Path, *, game: str, version: int = CURRENT) -> list[Path]:
    """List a game's cache files for a compile version.

    Returns:
        The files, in path order.
    """
    folder = sprites_directory(root=root, game=game, compile_version=version)
    return sorted(folder.rglob(f'*{SPRITE_SUFFIX}'))


# --- The commands, with no game: the whole root ---


def test_list_names_every_folder_then_the_total(cache_root, capsys):
    """One line per game and compile version, the stale one marked, then the total."""
    two_games(cache_root)

    assert command.main(['sprite-cache-list']) == ExitCode.SUCCESS

    lines = capsys.readouterr().out.splitlines()
    assert [line.split(':')[0] for line in lines] == [
        f'{OTHER_GAME} compile {CURRENT}',
        f'{THIS_GAME} compile {CURRENT - 1}',
        f'{THIS_GAME} compile {CURRENT}',
        'total',
    ]
    assert lines[1].endswith('(stale)')
    assert not lines[2].endswith('(stale)')
    assert lines[3].startswith('total: 3 folders')


def test_list_names_the_engine_folder_beside_the_games(cache_root, capsys):
    """The engine folder is listed under its own name, beside the games'."""
    write_sprites(cache_root, game='', count=2, engine=True)
    write_sprites(cache_root, game=THIS_GAME, count=1)

    assert command.main(['sprite-cache-list']) == ExitCode.SUCCESS

    names = [line.split(':')[0] for line in capsys.readouterr().out.splitlines()]
    assert f'engine compile {CURRENT}' in names


def test_size_counts_every_sprite_and_the_stale_bytes_apart(cache_root, capsys):
    """Six sprites; the one stale sprite's bytes are said apart."""
    two_games(cache_root)
    (stale,) = game_files(cache_root, game=THIS_GAME, version=CURRENT - 1)
    stale_kilobytes = stale.stat().st_size / 1024

    assert command.main(['sprite-cache-size']) == ExitCode.SUCCESS

    line = capsys.readouterr().out.strip()
    assert line.startswith('6 sprites, ')
    assert f'({stale_kilobytes:.1f} KB stale)' in line


def test_verify_lists_a_damaged_file_and_exits_unusable_input(cache_root, capsys):
    """So a CI step or a script can rely on the exit code, not the text."""
    two_games(cache_root)
    damaged = game_files(cache_root, game=OTHER_GAME)[0]
    damaged.write_bytes(b'not a sprite')

    assert command.main(['sprite-cache-verify']) == ExitCode.UNUSABLE_INPUT

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f'{damaged}: too short')
    assert lines[-1] == 'checked 6 sprites: 1 damaged'
    assert damaged.exists()  # verify removes nothing


def test_verify_of_a_sprite_cache_in_good_order_exits_success(cache_root, capsys):
    """Nothing damaged: success, and the count said."""
    two_games(cache_root)

    assert command.main(['sprite-cache-verify']) == ExitCode.SUCCESS
    assert capsys.readouterr().out.strip() == 'checked 6 sprites: 0 damaged'


def test_clear_removes_every_games_folders(cache_root, capsys):
    """With no game named, every game's folders go; the root itself stays."""
    two_games(cache_root)

    assert command.main(['sprite-cache-clear']) == ExitCode.SUCCESS

    assert capsys.readouterr().out.startswith('removed 6 sprites')
    assert cache_root.is_dir()
    assert list(cache_root.iterdir()) == []


def test_clear_stale_only_keeps_the_current_versions(cache_root, capsys):
    """Only the older compile version goes."""
    two_games(cache_root)

    assert command.main(['sprite-cache-clear', '--stale-only']) == ExitCode.SUCCESS

    assert capsys.readouterr().out.startswith('removed 1 sprites')
    assert len(list(cache_root.rglob(f'*{SPRITE_SUFFIX}'))) == 5


def test_fill_with_no_game_runs_the_projects_games(cache_root, tmp_path, capsys):
    """Fill needs each game's package, so it runs the settings' games, never the whole root.

    The games named here are not installed, so each is refused by name: proof the command read
    them from the settings without starting anything.
    """
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'pyproject.toml').write_text(
        '[project]\nname = "project"\n\n'
        '[tool.glitchygames]\ngames = ["not-installed-one", "not-installed-two"]\n',
        encoding='utf-8',
    )

    status = command.main(['sprite-cache-fill', '--project-root', str(project)])

    assert status == ExitCode.OPTIONS_REFUSED
    errors = capsys.readouterr().err
    assert 'not-installed-one' in errors
    assert 'not-installed-two' in errors
    assert list(cache_root.iterdir()) == []


def game_script(directory: Path, *, name: str, exit_code: int) -> Path:
    """Write a stand-in game started as a child: it records the arguments it got, then exits.

    Returns:
        The script.
    """
    script = directory / f'{name}.py'
    script.write_text(
        PUBLISH_FILE_SOURCE + 'import json, pathlib, sys\n'
        'publish_file(pathlib.Path(sys.argv[0]).with_suffix(".json"), json.dumps(sys.argv[1:]))\n'
        f'sys.exit({exit_code})\n',
        encoding='utf-8',
    )
    return script


def test_a_command_runs_each_named_game_with_its_flag(cache_root, tmp_path, capsys):
    """Each --game is started with the tool's flag and options; the worst exit code wins."""
    import json

    first = game_script(tmp_path, name='first', exit_code=ExitCode.SUCCESS)
    second = game_script(tmp_path, name='second', exit_code=ExitCode.UNUSABLE_INPUT)

    status = command.main([
        'sprite-cache-clear',
        '--stale-only',
        '--game',
        str(first),
        '--game',
        str(second),
    ])

    assert status == ExitCode.UNUSABLE_INPUT
    for script in (first, second):
        started_with = json.loads(script.with_suffix('.json').read_text(encoding='utf-8'))
        assert started_with == ['--sprite-cache-clear', '--stale-only']
    assert f'running {first}' in capsys.readouterr().err


def test_fill_in_a_project_naming_no_games_says_so(cache_root, tmp_path, capsys):
    """Nothing to fill is said, not passed over as a silent success."""
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'pyproject.toml').write_text('[project]\nname = "project"\n', encoding='utf-8')

    status = command.main(['sprite-cache-fill', '--project-root', str(project)])

    assert status == ExitCode.SUCCESS
    assert 'no games to fill' in capsys.readouterr().err


@pytest.mark.parametrize('tool', [tool for tool in COMMANDS if tool != 'sprite-cache-fill'])
def test_only_fill_reads_the_projects_settings(tool, cache_root, tmp_path, monkeypatch):
    """The other four never read the project's settings.

    They work on the cache root or the games named: a broken pyproject.toml in the current
    directory is none of their business.
    """
    (tmp_path / 'pyproject.toml').write_text('[tool.glitchygames\n', encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    game = game_script(tmp_path, name='game', exit_code=ExitCode.SUCCESS)

    assert command.main([tool]) == ExitCode.SUCCESS
    assert command.main([tool, '--game', str(game)]) == ExitCode.SUCCESS


def test_a_command_with_unreadable_settings_is_unusable_input(cache_root, tmp_path):
    """Fill reads the project's games from its settings; settings that can't be read refuse."""
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'pyproject.toml').write_text('[tool.glitchygames\n', encoding='utf-8')

    status = command.main(['sprite-cache-fill', '--project-root', str(project)])

    assert status == ExitCode.UNUSABLE_INPUT


@pytest.mark.parametrize('tool', COMMANDS)
@pytest.mark.parametrize('games', [[], ['--game', 'not-installed']], ids=['no game', 'a game'])
def test_every_command_without_a_disk_cache_is_refused(tool, games, monkeypatch, capsys):
    """An empty root variable means no disk cache: refused up front, before any game starts."""
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, '')

    status = command.main([tool, *games])

    assert status == ExitCode.OPTIONS_REFUSED
    errors = capsys.readouterr().err
    assert f'{SPRITE_CACHE_ROOT_VARIABLE} is empty' in errors
    assert 'not-installed' not in errors  # no game was looked up


# --- The game flags: one game's own folders ---


def test_list_on_the_game_names_only_its_folders(cache_root, capsys):
    """Another game's folder is left out, and so is its size from the total."""
    two_games(cache_root)

    status = sprite_cache_list_on_the_game(options={}, game=GameWithSprites)

    assert status == ExitCode.SUCCESS
    lines = capsys.readouterr().out.splitlines()
    assert all(line.startswith(THIS_GAME) for line in lines[:-1])
    assert lines[-1].startswith('total: 2 folders')


def test_size_on_the_game_counts_only_its_sprites(cache_root, capsys):
    """Three of the six sprites are this game's."""
    two_games(cache_root)

    status = sprite_cache_size_on_the_game(options={}, game=GameWithSprites())

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out.startswith('3 sprites, ')


def test_verify_on_the_game_checks_only_its_files(cache_root, capsys):
    """Another game's damaged file is not this game's to report."""
    two_games(cache_root)
    game_files(cache_root, game=OTHER_GAME)[0].write_bytes(b'x')

    status = sprite_cache_verify_on_the_game(options={}, game=GameWithSprites)

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out.strip() == 'checked 3 sprites: 0 damaged'


def test_verify_on_the_game_reports_its_damaged_file(cache_root, capsys):
    """Its own damaged file: listed, and the exit code says so."""
    write_sprites(cache_root, game=THIS_GAME, count=1)
    damaged = game_files(cache_root, game=THIS_GAME)[0]
    damaged.write_bytes(b'x')

    status = sprite_cache_verify_on_the_game(options={}, game=GameWithSprites)

    assert status == ExitCode.UNUSABLE_INPUT
    assert capsys.readouterr().out.startswith(f'{damaged}: too short')


@pytest.mark.parametrize(
    ('options', 'left'),
    [({}, {OTHER_GAME}), ({'stale_only': True}, {OTHER_GAME, THIS_GAME})],
    ids=['all its versions', 'stale only'],
)
def test_clear_on_the_game_removes_only_its_folders(cache_root, options, left, capsys):
    """Another game's folder stays; with stale_only, so does its own current version."""
    two_games(cache_root)

    status = sprite_cache_clear_on_the_game(options=options, game=GameWithSprites)

    assert status == ExitCode.SUCCESS
    assert {path.name for path in cache_root.iterdir()} == left
    assert capsys.readouterr().out.startswith('removed ')


def test_a_games_clear_leaves_the_engine_folder(cache_root):
    """The engine's sprites are shared by every game: one game's clear keeps them."""
    write_sprites(cache_root, game=THIS_GAME, count=1)
    write_sprites(cache_root, game='', count=1, engine=True)

    sprite_cache_clear_on_the_game(options={}, game=GameWithSprites)

    assert engine_sprites_directory(root=cache_root, compile_version=CURRENT).is_dir()


def test_fill_on_the_game_writes_its_packages_sprites_into_its_folder(
    cache_root, tmp_path, mocker: MockerFixture, capsys
):
    """Its package's sprite files in its own folder; the engine's own in the engine folder."""
    package = tmp_path / 'package'
    package.mkdir()
    (package / 'one.toml').write_text(sprite_toml_text(1), encoding='utf-8')
    # The stand-in's package is ``tests``: point the tool at the one made here
    mocker.patch(
        'glitchygames.replay.tools.sprite_cache_tools.package_directory_of', return_value=package
    )

    status = sprite_cache_fill_on_the_game(options={}, game=GameWithSprites)

    assert status == ExitCode.SUCCESS
    assert len(game_files(cache_root, game=THIS_GAME)) == 1
    engine_folder = engine_sprites_directory(root=cache_root, compile_version=CURRENT)
    assert len(list(engine_folder.rglob(f'*{SPRITE_SUFFIX}'))) >= 1
    output = capsys.readouterr().out
    assert output.startswith(f'{THIS_GAME}: ')
    assert ' sprites written, 0 already kept, 0 never cached' in output
    assert (
        str(sprites_directory(root=cache_root, game=THIS_GAME, compile_version=CURRENT)) in output
    )
    assert str(engine_folder) in output


@pytest.mark.expected_log('ERROR', 'game.tools', 'is empty, so there is no sprite cache')
@pytest.mark.parametrize('handler', GAME_HANDLERS, ids=lambda handler: handler.__name__)
def test_every_game_flag_without_a_disk_cache_is_refused(handler, monkeypatch, caplog):
    """The refusal is logged as an error, naming the flag and the variable."""
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, '')

    status = handler(options={}, game=GameWithSprites)

    assert status == ExitCode.OPTIONS_REFUSED
    flag = '--' + handler.__name__.removesuffix('_on_the_game').replace('_', '-')
    assert f'{flag}: {SPRITE_CACHE_ROOT_VARIABLE} is empty' in caplog.text
