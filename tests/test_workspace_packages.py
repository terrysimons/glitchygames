"""scripts/workspace_packages.py reads the uv workspace: the one list of member packages."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from scripts.git_checkout import files_not_ignored
from scripts.git_checkout import run_git as scripts_run_git
from scripts.workspace_packages import (
    ENGINE_DIRECTORY,
    ENGINE_PACKAGE,
    WorkspaceMember,
    canonical_distribution_name,
    members_in_layer,
    requirement_distribution,
    source_package_directories,
    workspace_members,
)

from tests import engine_source

PROJECT_ROOT = Path(__file__).resolve().parent.parent

ROOT_PYPROJECT = """
[project]
name = "glitchygames"

[tool.uv.workspace]
members = ["src/games/space-game"]
"""
MEMBER_PYPROJECT = """
[project]
name = "space-game"
dependencies = ["glitchygames>=1.0.0", "Pydantic_Core [email] ; python_version >= '3.14'"]

[project.scripts]
space-game = "space_game:main"

[tool.hatch.build.targets.wheel]
packages = ["space_game"]
"""


def write_workspace(root: Path) -> None:
    """Write a root project with one member, src/games/space-game."""
    (root / 'pyproject.toml').write_text(ROOT_PYPROJECT, encoding='utf-8')
    member = root / 'src' / 'games' / 'space-game'
    (member / 'space_game').mkdir(parents=True)
    (member / 'pyproject.toml').write_text(MEMBER_PYPROJECT, encoding='utf-8')


def test_a_member_is_read_from_its_own_pyproject(tmp_path):
    """A member is described by its own pyproject.toml."""
    write_workspace(tmp_path)

    (member,) = workspace_members(project_root=tmp_path)

    assert member == WorkspaceMember(
        directory=tmp_path / 'src' / 'games' / 'space-game',
        distribution='space-game',
        import_packages=('space_game',),
        console_scripts=('space-game',),
        dependencies=('glitchygames', 'pydantic-core'),
    )
    assert member.package_directories == (tmp_path / 'src' / 'games' / 'space-game' / 'space_game',)
    assert member.tests_directory == tmp_path / 'src' / 'games' / 'space-game' / 'tests'
    assert member.replay_fixtures_directory == (
        tmp_path / 'src' / 'games' / 'space-game' / 'tests' / 'fixtures' / 'replays'
    )


def test_source_packages_are_the_engine_then_every_member(tmp_path):
    """The guards scan the engine, then each member."""
    write_workspace(tmp_path)

    assert source_package_directories(project_root=tmp_path) == [
        tmp_path / 'src' / 'glitchygames',
        tmp_path / 'src' / 'games' / 'space-game' / 'space_game',
    ]


def test_a_member_without_its_pyproject_is_refused(tmp_path):
    """A listed member with no pyproject.toml is an error naming it."""
    write_workspace(tmp_path)
    (tmp_path / 'src' / 'games' / 'space-game' / 'pyproject.toml').unlink()

    with pytest.raises(FileNotFoundError, match='space-game'):
        workspace_members(project_root=tmp_path)


def test_a_member_directory_that_is_missing_is_refused_as_a_directory(tmp_path):
    """A listed member whose directory is gone is not reported as a missing pyproject.toml."""
    write_workspace(tmp_path)
    shutil.rmtree(tmp_path / 'src' / 'games' / 'space-game')

    with pytest.raises(FileNotFoundError, match=r'space-game has no directory'):
        workspace_members(project_root=tmp_path)


@pytest.mark.parametrize(
    'member_pyproject',
    ['[tool.hatch.build.targets.wheel]\npackages = ["space_game"]\n', '[project]\nversion = "1"\n'],
)
def test_a_member_without_a_project_name_is_refused_by_name(tmp_path, member_pyproject):
    """A member lacking [project] or its name raises an error naming the member, not a KeyError."""
    write_workspace(tmp_path)
    member_file = tmp_path / 'src' / 'games' / 'space-game' / 'pyproject.toml'
    member_file.write_text(member_pyproject, encoding='utf-8')

    with pytest.raises(ValueError, match=r'space-game has no \[project\] name'):
        workspace_members(project_root=tmp_path)


@pytest.mark.parametrize('packages', ['"space_game"', '[1]'])
def test_wheel_packages_that_are_not_a_list_of_strings_are_refused(tmp_path, packages):
    """A bare string must not be iterated character by character."""
    write_workspace(tmp_path)
    member_file = tmp_path / 'src' / 'games' / 'space-game' / 'pyproject.toml'
    member_file.write_text(MEMBER_PYPROJECT.replace('["space_game"]', packages), encoding='utf-8')

    with pytest.raises(ValueError, match=r'space-game.*list of strings'):
        workspace_members(project_root=tmp_path)


def test_an_existing_member_validates_again(tmp_path):
    """The before-validator passes anything but a dict through (a member is not a dict)."""
    write_workspace(tmp_path)
    (member,) = workspace_members(project_root=tmp_path)

    assert WorkspaceMember.model_validate(member) == member


def test_a_project_without_a_workspace_has_no_members(tmp_path):
    """Before any workspace is declared there are no members."""
    (tmp_path / 'pyproject.toml').write_text('[project]\nname = "glitchygames"\n', encoding='utf-8')

    assert workspace_members(project_root=tmp_path) == []
    assert source_package_directories(project_root=tmp_path) == [tmp_path / 'src' / 'glitchygames']


def test_the_real_repository_is_readable():
    """The repository itself reads, engine first."""
    directories = source_package_directories(project_root=PROJECT_ROOT)
    members = workspace_members(project_root=PROJECT_ROOT)

    assert directories[0] == PROJECT_ROOT / 'src' / 'glitchygames'
    assert members, 'the repository declares no workspace members'
    for member in members:
        assert all(directory in directories for directory in member.package_directories)


def test_a_member_declaring_no_wheel_packages_is_refused(tmp_path):
    """A member whose wheel packages are missing would be scanned as nothing: refuse it."""
    write_workspace(tmp_path)
    member_pyproject = tmp_path / 'src' / 'games' / 'space-game' / 'pyproject.toml'
    member_pyproject.write_text('[project]\nname = "space-game"\n', encoding='utf-8')

    with pytest.raises(ValueError, match=r'space-game.*no .*packages'):
        workspace_members(project_root=tmp_path)


def test_a_declared_package_that_is_not_a_directory_is_refused(tmp_path):
    """A typo in the wheel packages names the member and the missing directory."""
    write_workspace(tmp_path)
    member_pyproject = tmp_path / 'src' / 'games' / 'space-game' / 'pyproject.toml'
    member_pyproject.write_text(
        MEMBER_PYPROJECT.replace('["space_game"]', '["space_gamme"]'), encoding='utf-8'
    )

    with pytest.raises(FileNotFoundError, match=r'space-game.*space_gamme'):
        workspace_members(project_root=tmp_path)


def test_a_src_layout_package_keeps_its_declared_path(tmp_path):
    """Packages = ["src/space_game"] imports as space_game but lives under src/."""
    write_workspace(tmp_path)
    member_directory = tmp_path / 'src' / 'games' / 'space-game'
    (member_directory / 'space_game').rmdir()
    (member_directory / 'src' / 'space_game').mkdir(parents=True)
    (member_directory / 'pyproject.toml').write_text(
        MEMBER_PYPROJECT.replace('["space_game"]', '["src/space_game"]'), encoding='utf-8'
    )

    (member,) = workspace_members(project_root=tmp_path)

    assert member.import_packages == ('space_game',)
    assert member.package_directories == (member_directory / 'src' / 'space_game',)
    assert member.import_roots == (member_directory / 'src',)


def test_a_package_the_wheel_leaves_out_is_still_scanned(tmp_path):
    """An art package beside the shipped one is source the guards scan; a plain folder is not."""
    write_workspace(tmp_path)
    member_directory = tmp_path / 'src' / 'games' / 'space-game'
    (member_directory / 'space_game').rmdir()
    for package in ('space_game', 'space_game_art'):
        (member_directory / 'src' / package).mkdir(parents=True)
        (member_directory / 'src' / package / '__init__.py').write_text('', encoding='utf-8')
    # Not a package (no __init__.py): data, not source
    (member_directory / 'src' / 'space_game_sheets').mkdir()
    (member_directory / 'pyproject.toml').write_text(
        MEMBER_PYPROJECT.replace('["space_game"]', '["src/space_game"]'), encoding='utf-8'
    )

    (member,) = workspace_members(project_root=tmp_path)

    art_directory = member_directory / 'src' / 'space_game_art'
    assert member.package_directories == (member_directory / 'src' / 'space_game',)
    assert member.unshipped_package_directories == (art_directory,)
    assert member.source_import_packages == ('space_game', 'space_game_art')
    assert source_package_directories(project_root=tmp_path) == [
        tmp_path / 'src' / 'glitchygames',
        member_directory / 'src' / 'space_game',
        art_directory,
    ]


def test_the_mascot_demos_art_code_is_scanned():
    """The real repository's unshipped package, the Mascot Demo's art code, is in the scan."""
    directories = source_package_directories(project_root=PROJECT_ROOT)

    art_package = PROJECT_ROOT / 'src' / 'demos' / 'mascot-demo' / 'src' / 'mascot_demo_art'
    assert art_package in directories


def test_a_flat_member_has_no_unshipped_packages(tmp_path):
    """A flat member's import root is its own directory: a package beside it is not source.

    Its tests folder (a package, with ``__init__.py``) or any other folder there would otherwise
    be scanned as code the member keeps; only a src layout's ``src/`` holds unshipped packages.
    """
    write_workspace(tmp_path)
    member_directory = tmp_path / 'src' / 'games' / 'space-game'
    for folder in ('tests', 'space_game_art'):
        (member_directory / folder).mkdir()
        (member_directory / folder / '__init__.py').write_text('', encoding='utf-8')

    (member,) = workspace_members(project_root=tmp_path)

    assert member.unshipped_package_directories == ()
    assert member.source_package_directories == (member_directory / 'space_game',)


def test_a_flat_members_import_root_is_its_directory(tmp_path):
    """Packages = ["space_game"] at the member's root: imports resolve from the member itself."""
    write_workspace(tmp_path)

    (member,) = workspace_members(project_root=tmp_path)

    assert member.import_roots == (tmp_path / 'src' / 'games' / 'space-game',)


def test_a_src_layout_with_several_packages_has_one_import_root(tmp_path):
    """Two packages under one src/ share their import root, listed once."""
    write_workspace(tmp_path)
    member_directory = tmp_path / 'src' / 'games' / 'space-game'
    (member_directory / 'space_game').rmdir()
    for package in ('space_core', 'space_game'):
        (member_directory / 'src' / package).mkdir(parents=True)
    (member_directory / 'pyproject.toml').write_text(
        MEMBER_PYPROJECT.replace('["space_game"]', '["src/space_core", "src/space_game"]'),
        encoding='utf-8',
    )

    (member,) = workspace_members(project_root=tmp_path)

    assert member.import_packages == ('space_core', 'space_game')
    assert member.import_roots == (member_directory / 'src',)


@pytest.mark.parametrize('members', ['"src/games/space-game"', '[1]'])
def test_workspace_members_that_are_not_a_list_of_strings_are_refused(tmp_path, members):
    """A string must not be iterated character by character."""
    (tmp_path / 'pyproject.toml').write_text(
        f'[project]\nname = "glitchygames"\n\n[tool.uv.workspace]\nmembers = {members}\n',
        encoding='utf-8',
    )

    with pytest.raises(ValueError, match='list of strings'):
        workspace_members(project_root=tmp_path)


def test_a_member_knows_its_layer(tmp_path):
    """A member's layer is its directory's parent under src/."""
    write_workspace(tmp_path)

    (member,) = workspace_members(project_root=tmp_path)

    assert member.layer == 'games'


def test_a_member_outside_a_layer_is_refused(tmp_path):
    """A member must live in src/<layer>/, or the engine cannot name its classes."""
    (tmp_path / 'pyproject.toml').write_text(
        '[tool.uv.workspace]\nmembers = ["space-game"]\n', encoding='utf-8'
    )
    (tmp_path / 'space-game' / 'space_game').mkdir(parents=True)
    (tmp_path / 'space-game' / 'pyproject.toml').write_text(MEMBER_PYPROJECT, encoding='utf-8')

    with pytest.raises(ValueError, match='src/<layer>/'):
        workspace_members(project_root=tmp_path)


def write_layered_workspace(root: Path) -> None:
    """Write a root project with a games member, a demos member and a second games member."""
    members = ('src/games/space-game', 'src/demos/tiny-demo', 'src/games/rock-game')
    members_toml = ', '.join(f'"{member_path}"' for member_path in members)
    (root / 'pyproject.toml').write_text(
        f'[project]\nname = "glitchygames"\n\n[tool.uv.workspace]\nmembers = [{members_toml}]\n',
        encoding='utf-8',
    )
    for member_path in members:
        directory = root / member_path
        package = directory.name.replace('-', '_')
        (directory / package).mkdir(parents=True)
        (directory / 'pyproject.toml').write_text(
            f'[project]\nname = "{directory.name}"\n\n'
            f'[tool.hatch.build.targets.wheel]\npackages = ["{package}"]\n',
            encoding='utf-8',
        )


def test_members_in_a_layer_are_those_in_its_directory_in_workspace_order(tmp_path):
    """Only the layer's members, in the root pyproject's order."""
    write_layered_workspace(tmp_path)

    games = members_in_layer(project_root=tmp_path, layer='games')
    demos = members_in_layer(project_root=tmp_path, layer='demos')

    assert [member.distribution for member in games] == ['space-game', 'rock-game']
    assert [member.distribution for member in demos] == ['tiny-demo']
    assert members_in_layer(project_root=tmp_path, layer='apps') == []


def test_a_layer_that_is_not_a_workspace_layer_is_refused(tmp_path):
    """A misspelled layer is an error, not an empty list a test could pass on."""
    write_layered_workspace(tmp_path)

    with pytest.raises(ValueError, match="'game' is not a workspace layer"):
        members_in_layer(project_root=tmp_path, layer='game')


def test_this_repositorys_members_are_read():
    """The real workspace (members grow part by part)."""
    distributions = [member.distribution for member in workspace_members(project_root=PROJECT_ROOT)]

    assert 'mr-muncher' in distributions


# A console script a game had before Part 2 and no longer has (Brave Adventurer's launcher
# replaced it): its old root golden directory is checked too
FORMER_GAME_CONSOLE_SCRIPTS = ('brave-adventurer-papyrus',)
ROOT_REPLAY_FIXTURES_DIRECTORY = PROJECT_ROOT / 'tests' / 'fixtures' / 'replays'


def run_git(*, arguments: list[str], directory: Path) -> str:
    """Run git in ``directory`` without the ambient ``GIT_*`` variables.

    Args:
        arguments: The git arguments, after the program.
        directory: The working directory.

    Returns:
        git's standard output.

    """
    returncode, output = scripts_run_git(arguments=arguments, directory=directory)
    assert returncode == 0, output
    return output


def leftover_files(*, directory: Path) -> list[Path]:
    """Return the files a move left in a directory that git does not ignore, relative to it.

    What git ignores (a ``__pycache__`` the old package's imports wrote, Finder's ``.DS_Store``)
    is in no commit and no wheel, so it is not a leftover; a tracked file, or an untracked one no
    ignore rule covers, is.

    Args:
        directory: Where a package was, inside a git checkout.

    Returns:
        The files, sorted (none when the directory is not there).

    """
    if not directory.is_dir():
        return []
    return sorted(files_not_ignored(directory=directory))


def test_the_engines_examples_directory_is_gone():
    """Every game, demo and Bitmappy is a member: nothing is tracked or left at the old place."""
    tracked = run_git(
        arguments=[
            'ls-files',
            '-z',
            '--',
            'src/glitchygames/examples',
            'tests/examples',
            'docs/glitchygames/examples',
        ],
        directory=PROJECT_ROOT,
    )

    assert not tracked
    for leftover_directory in (
        PROJECT_ROOT / 'src' / 'glitchygames' / 'examples',
        PROJECT_ROOT / 'tests' / 'examples',
    ):
        assert leftover_files(directory=leftover_directory) == [], (
            f'{leftover_directory} still holds files the move left behind: remove them'
        )


def test_ignored_leftovers_of_a_move_are_not_leftover_files(tmp_path):
    """A __pycache__ or Finder .DS_Store left where a package was is no leftover; a file is.

    Both are ignored, so nothing of them is in the repository or a wheel: a guard tripping on
    them fails locally for nothing (an old examples/ __pycache__ did).
    """
    run_git(arguments=['init', '--quiet'], directory=tmp_path)
    (tmp_path / '.gitignore').write_text('__pycache__/\n.DS_Store\n', encoding='utf-8')
    moved = tmp_path / 'examples'
    (moved / 'paddleslap' / '__pycache__').mkdir(parents=True)
    (moved / 'paddleslap' / '__pycache__' / 'game.cpython-314.pyc').write_bytes(b'')
    (moved / '.DS_Store').write_bytes(b'')

    assert leftover_files(directory=moved) == []
    assert leftover_files(directory=tmp_path / 'never-there') == []

    (moved / 'paddleslap' / 'forgotten.py').write_text('', encoding='utf-8')

    assert leftover_files(directory=moved) == [Path('paddleslap') / 'forgotten.py']


def test_leftover_files_ignores_a_git_dir_from_the_environment(tmp_path, monkeypatch):
    """A GIT_DIR set by a git hook does not send the helper to another repository."""
    other_repository = tmp_path / 'other'
    other_repository.mkdir()
    run_git(arguments=['init', '--quiet'], directory=other_repository)
    (other_repository / 'other.py').write_text('', encoding='utf-8')
    run_git(arguments=['add', 'other.py'], directory=other_repository)
    repository = tmp_path / 'repository'
    repository.mkdir()
    run_git(arguments=['init', '--quiet'], directory=repository)
    (repository / 'moved').mkdir()
    (repository / 'moved' / 'demo.py').write_text('', encoding='utf-8')
    run_git(arguments=['add', 'moved/demo.py'], directory=repository)
    monkeypatch.setenv('GIT_DIR', str(other_repository / '.git'))
    monkeypatch.setenv('GIT_INDEX_FILE', str(other_repository / '.git' / 'index'))

    assert leftover_files(directory=repository / 'moved') == [Path('demo.py')]


def test_the_root_goldens_are_the_engines_own():
    """No game's recording lives under the root tests/: each game's are in its member."""
    game_members = [
        member for member in workspace_members(project_root=PROJECT_ROOT) if member.layer == 'games'
    ]
    game_names = {
        name
        for member in game_members
        for name in (member.distribution, *member.console_scripts, *member.import_packages)
    } | set(FORMER_GAME_CONSOLE_SCRIPTS)

    assert {member.distribution for member in game_members} == {
        'mr-muncher',
        'clockwork-keep',
        'brave-adventurer',
        'paddleslap',
        'drawing-fire',
        'zombies-aint-my-neighbors',
    }
    assert [
        name for name in sorted(game_names) if (ROOT_REPLAY_FIXTURES_DIRECTORY / name).exists()
    ] == []


def test_the_engine_tests_know_the_engines_source_directory_as_the_workspace_does():
    """tests/engine_source.py keeps its own copy, so engine tests need not import this script."""
    assert engine_source.ENGINE_PACKAGE == ENGINE_PACKAGE
    assert engine_source.ENGINE_DIRECTORY == ENGINE_DIRECTORY


@pytest.mark.parametrize(
    ('requirement', 'distribution'),
    [
        ('glitchygames', 'glitchygames'),
        ('glitchygames>=1.0.0', 'glitchygames'),
        ('pygame-ce', 'pygame-ce'),
        ('Pydantic_Core [email] ; python_version >= "3.14"', 'pydantic-core'),
        ('aisuite[anthropic,aws]>=0.1.14', 'aisuite'),
        ('zope.interface ~= 6.0', 'zope-interface'),
        ('name @ https://example.invalid/name.whl', 'name'),
    ],
)
def test_a_requirement_names_its_distribution(requirement, distribution):
    """Only the name counts, canonical (PEP 503): extras, versions and markers are dropped."""
    assert requirement_distribution(requirement=requirement) == distribution


def test_a_requirement_without_a_name_is_refused():
    """A requirement that does not start with a name is a mistake in a pyproject.toml."""
    with pytest.raises(ValueError, match='names no distribution'):
        requirement_distribution(requirement='>=1.0')


def test_canonical_distribution_names_fold_case_and_separators():
    """PEP 503: lower case, and each run of -, _ and . is one -."""
    assert canonical_distribution_name(name='Pydantic__Core.Extra') == 'pydantic-core-extra'
