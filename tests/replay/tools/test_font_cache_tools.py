"""The font-cache-* and font-credits tools: each command and game flag over the font cache's API.

glitchygames/replay/tools/font_cache_tools.py. The API's own rules are tested in
tests/fonts/test_font_cache.py; these check what each tool adds: which faces it works on, what it
prints, its exit code, the refusals, the faces a game's clear keeps for the other games, and what
a fill asks for (a game's declared fonts and the core faces; with no game, the project's games
and then its recordings' fonts). Downloads go only through the host doubles
(tests/fonts/font_hosts.py), given through the fill's client factory (the handler seam): no test
reaches the network. A command naming a game runs it as a child: tests/replay/tools/
test_an_unseen_game.py covers that, in all three GAME forms.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import inspect
import io
import json
import sys
import zipfile
from typing import TYPE_CHECKING, ClassVar

import pytest

from glitchygames.checks import required
from glitchygames.engine import GameEngine
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts import fetch as fetch_module
from glitchygames.fonts import resolver as resolver_module
from glitchygames.fonts.catalog import (
    CORE_FACE_IDS,
    FontCatalog,
    FontsourceSource,
    GithubSource,
    GithubZipSource,
    UrlSource,
    download_url,
    engine_catalog,
)
from glitchygames.fonts.downloads import FONT_DOWNLOADS_VARIABLE
from glitchygames.fonts.fetch import FontClient, font_client
from glitchygames.fonts.font_cache import (
    FONT_CACHE_READ_ONLY_ROOT_VARIABLE,
    FONT_CACHE_ROOT_VARIABLE,
    cached_font_path,
    ensure_cached,
)
from glitchygames.fonts.loader import CONSENT_FILE_NAME
from glitchygames.fonts.resolver import game_catalog
from glitchygames.replay.tools import command, font_cache_tools
from glitchygames.replay.tools.font_cache_tools import (
    font_cache_clear_on_the_game,
    font_cache_fill_command,
    font_cache_fill_on_the_game,
    font_cache_list_on_the_game,
    font_cache_verify_on_the_game,
    font_credits_on_the_game,
)
from glitchygames.replay.tools.registry import tool_named, tool_summary
from glitchygames.scenes import Scene
from tests.fonts.catalog_checks import filled_engine_face_path, store_filled_engine_faces
from tests.fonts.font_hosts import GITLAB_HOST, FontHosts
from tests.stand_in_games import (
    NEVER_ENDING_GAME_SOURCE,
    NEVER_ENDING_GAME_TIMEOUT_SECONDS,
    use_stand_in_game,
    write_header_only_recording,
    write_stand_in_distribution,
    write_stand_in_package,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from glitchygames.fonts.catalog import FontEntry

CACHE_COMMANDS = ('font-cache-list', 'font-cache-verify', 'font-cache-clear', 'font-cache-fill')
GAME_HANDLERS = (
    font_cache_list_on_the_game,
    font_cache_verify_on_the_game,
    font_cache_clear_on_the_game,
    font_cache_fill_on_the_game,
)
# Engine faces with bundled files, none of them a core face (Vera's styles): copied, never
# downloaded
OWN_FACE = 'verabd'
SHARED_FACE = 'verait'
OTHER_FACE = 'verabi'
# A core face the fallback chain's role table does not name: core all the same (the owner)
CORE_FACE = 'orbitron-regular'

# The stand-in game package's faces: a redistributable one jsDelivr serves, a fetch-only one a
# GitHub release serves, and one whose license wants a credit shown to players
PACKAGE = 'standin_font_tools_game'
FETCHED_ID = 'standin-tools-fetched'
FETCH_ONLY_ID = 'standin-tools-fetch-only'
CREDITED_ID = 'standin-tools-credited'
TWO_FILES_ID = 'standin-tools-two-files'
FONT_CONTENT = bytes(range(256)) * 8
ONLY_CONTENT = bytes(reversed(range(256))) * 4
TTF_CONTENT = bytes(range(0, 256, 2)) * 16
WOFF2_CONTENT = bytes(range(1, 256, 2)) * 16
CREDIT_TEXT = 'Stand-in Sans by A. Designer.\n\nShown in the credits, as its license asks.\n'
FETCHED_SOURCE = FontsourceSource(
    kind='fontsource', font_id=FETCHED_ID, version='5.0.0', subset='latin', weight=400,
    style='normal',
)  # fmt: skip
FETCH_ONLY_SOURCE = GithubSource(
    kind='github', repository='example/standin-only', tag='v1.0', asset='StandinOnly-Regular.ttf'
)
TWO_FILES_SOURCE = FETCHED_SOURCE.model_copy(update={'font_id': TWO_FILES_ID})
FETCHED_URL = download_url(source=FETCHED_SOURCE, file_format='ttf')
TWO_FILES_TTF_URL = download_url(source=TWO_FILES_SOURCE, file_format='ttf')
TWO_FILES_WOFF2_URL = download_url(source=TWO_FILES_SOURCE, file_format='woff2')
FETCH_ONLY_URL = download_url(source=FETCH_ONLY_SOURCE, file_format='ttf')


def sha256_of(content: bytes) -> str:
    """Hash bytes as the catalog pins them."""
    return hashlib.sha256(content).hexdigest()


GAME_CATALOG_TEXT = f"""
[[font]]
id = "{FETCHED_ID}"
family = "Stand-in Tools Sans"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = ["Latn"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.files]]
format = "ttf"
sha256 = "{sha256_of(FONT_CONTENT)}"
bytes = {len(FONT_CONTENT)}

[[font.files.sources]]
kind = "fontsource"
font_id = "{FETCHED_ID}"
version = "5.0.0"
subset = "latin"
weight = 400
style = "normal"

[[font]]
id = "{FETCH_ONLY_ID}"
family = "Stand-in Tools Only"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["display"]
scripts = ["Latn"]
fetch_only = true

[font.license]
spdx = "LicenseRef-Standin-Only"
text = "https://example.com/standin-only/terms"
review = "Free to use in games; redistribution forbidden"

[[font.files]]
format = "ttf"
sha256 = "{sha256_of(ONLY_CONTENT)}"
bytes = {len(ONLY_CONTENT)}

[[font.files.sources]]
kind = "github"
repository = "example/standin-only"
tag = "v1.0"
asset = "StandinOnly-Regular.ttf"

[[font]]
id = "{CREDITED_ID}"
family = "Stand-in Credited Sans"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = ["Latn"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.required_artifacts]]
kind = "attribution"
origin = "CREDIT.txt"
sha256 = "{sha256_of(CREDIT_TEXT.encode())}"
bytes = {len(CREDIT_TEXT.encode())}
shown_to_players = true

[[font.files]]
format = "ttf"
sha256 = "{sha256_of(FONT_CONTENT)}"
bytes = {len(FONT_CONTENT)}

[[font.files.sources]]
kind = "fontsource"
font_id = "{CREDITED_ID}"
version = "5.0.0"
subset = "latin"
weight = 400
style = "normal"

[[font]]
id = "{TWO_FILES_ID}"
family = "Stand-in Two Files Sans"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = ["Latn"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.files]]
format = "ttf"
sha256 = "{sha256_of(TTF_CONTENT)}"
bytes = {len(TTF_CONTENT)}

[[font.files.sources]]
kind = "fontsource"
font_id = "{TWO_FILES_ID}"
version = "5.0.0"
subset = "latin"
weight = 400
style = "normal"

[[font.files]]
format = "woff2"
sha256 = "{sha256_of(WOFF2_CONTENT)}"
bytes = {len(WOFF2_CONTENT)}

[[font.files.sources]]
kind = "fontsource"
font_id = "{TWO_FILES_ID}"
version = "5.0.0"
subset = "latin"
weight = 400
style = "normal"
"""

GAME_MODULE_TEXT = '''"""A stand-in game with a font catalog; its tools never build it."""

from glitchygames.scenes import Scene


class FontToolsGame(Scene):
    """Declares the package's redistributable face."""

    NAME = 'FontToolsGame'
    VERSION = '1.0'
    FONTS = ('standin-tools-fetched',)
'''


class GameDeclaringItsFaces(Scene):
    """A stand-in game (package ``tests``, which has no font catalog) declaring engine faces."""

    FONTS: ClassVar = (OWN_FACE, SHARED_FACE, CORE_FACE)


class GameDeclaringOneFace(Scene):
    """A stand-in game declaring one engine face, no core face among them."""

    FONTS: ClassVar = (OWN_FACE,)


class GameDeclaringAnUnknownFace(Scene):
    """A stand-in game naming a face no catalog holds."""

    FONTS: ClassVar = ('no-such-face',)


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The font cache's root, a fresh folder.

    Returns:
        The root.
    """
    root = tmp_path / 'font-cache'
    root.mkdir()
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(root))
    return root


@pytest.fixture
def downloads_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lift the harness's ``never`` (every download here goes to the host doubles)."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)


@pytest.fixture
def stand_in_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Make the stand-in game package, with its font catalog, importable.

    Yields:
        The package name.
    """
    folder = tmp_path / 'packages' / PACKAGE
    (folder / 'fonts').mkdir(parents=True)
    (folder / '__init__.py').write_text('', encoding='utf-8')
    (folder / 'game.py').write_text(GAME_MODULE_TEXT, encoding='utf-8')
    (folder / 'fonts' / 'catalog.toml').write_text(GAME_CATALOG_TEXT, encoding='utf-8')
    (folder / 'fonts' / 'CREDIT.txt').write_text(CREDIT_TEXT, encoding='utf-8')
    monkeypatch.syspath_prepend(str(tmp_path / 'packages'))
    yield PACKAGE
    for module_name in (f'{PACKAGE}.game', PACKAGE):
        sys.modules.pop(module_name, None)


def stand_in_game(*, package: str, fonts: tuple[str, ...] = (FETCHED_ID,)) -> type[Scene]:
    """The stand-in package's scene class, declaring ``fonts``.

    Returns:
        A subclass in the package's module, so its package (and catalog) is the stand-in's.
    """
    base = importlib.import_module(f'{package}.game').FontToolsGame
    return type('FontToolsGame', (base,), {'FONTS': fonts, '__module__': base.__module__})


class CountedClients:
    """A client factory over the host doubles, counting the clients it made."""

    def __init__(self, *, hosts: FontHosts) -> None:
        """Hold the doubles."""
        self.hosts = hosts
        self.made = 0

    def __call__(self) -> FontClient:
        """Make a client whose transport is the doubles.

        Returns:
            The client.
        """
        self.made += 1
        return font_client(transport=self.hosts.transport())


def served_hosts() -> FontHosts:
    """The doubles serving both stand-in faces.

    Returns:
        The doubles.
    """
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
    hosts.serve_github_asset(url=FETCH_ONLY_URL, content=ONLY_CONTENT)
    return hosts


def engine_entry(font_id: str) -> FontEntry:
    """An engine face's entry.

    Returns:
        The entry.
    """
    return required(engine_catalog().entry(font_id=font_id), what=font_id)


def cache_engine_face(*, root: Path, font_id: str) -> Path:
    """Put an engine face's file in the cache, as a lookup or a download would.

    Vera's faces are copied from their bundled files; every other engine face (the core faces:
    decision 12, only Vera ships) is stored with its bytes from the filled font cache, as its
    download would store it.

    Returns:
        The cached file.
    """
    entry = engine_entry(font_id)
    copied = ensure_cached(catalog=engine_catalog(), entry=entry, file=entry.files[0], root=root)
    if copied is not None:
        return copied
    (stored,) = store_filled_engine_faces(root=root, font_ids=(font_id,))
    return stored


def keep_core_faces(*, root: Path) -> None:
    """Put every core face in the cache, as an earlier fill would have downloaded them.

    The core faces download from their upstream hosts, which these tests' doubles do not serve
    (GitLab, a release zip): a fill on such a cache counts them kept and connects only for the
    game's own faces.
    """
    store_filled_engine_faces(root=root, font_ids=CORE_FACE_IDS)


def cached_faces(root: Path) -> set[str]:
    """The face folders under the cache's fonts folder.

    Returns:
        Their names.
    """
    folder = root / 'fonts'
    return {path.name for path in folder.iterdir() if path.is_dir()} if folder.is_dir() else set()


def write_game_script(directory: Path, *, name: str, printed: str, exit_code: int) -> Path:
    """A stand-in game started as a child: it records its arguments, prints a text, then exits.

    Returns:
        The script.
    """
    script = directory / f'{name}.py'
    script.write_text(
        'import json, pathlib, sys\n'
        'pathlib.Path(sys.argv[0]).with_suffix(".json").write_text(json.dumps(sys.argv[1:]))\n'
        f'sys.stdout.write({printed!r})\n'
        f'sys.exit({exit_code})\n',
        encoding='utf-8',
    )
    return script


def write_project(directory: Path, *, games: list[str]) -> Path:
    """A project naming its games.

    Returns:
        The project's folder.
    """
    directory.mkdir(parents=True, exist_ok=True)
    names = ', '.join(json.dumps(game) for game in games)
    (directory / 'pyproject.toml').write_text(
        f'[project]\nname = "project"\n\n[tool.glitchygames]\ngames = [{names}]\n',
        encoding='utf-8',
    )
    return directory


def started_with(script: Path) -> list[str]:
    """The arguments a stand-in game script was started with.

    Returns:
        Them.
    """
    return json.loads(script.with_suffix('.json').read_text(encoding='utf-8'))


# --- The commands, with no game: the whole cache ---


def test_list_names_every_cache_file_then_the_total(cache_root, capsys):
    """One line per cache file, its face first, then the total."""
    own = cache_engine_face(root=cache_root, font_id=OWN_FACE)
    other = cache_engine_face(root=cache_root, font_id=OTHER_FACE)

    assert command.main(['font-cache-list']) == ExitCode.SUCCESS

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f'{OWN_FACE} ttf: {own} (')
    assert lines[1].startswith(f'{OTHER_FACE} ttf: {other} (')
    assert lines[2].startswith('total: 2 font files and 0 license artifacts, ')
    assert lines[2].endswith(f' in {cache_root}')


def test_verify_lists_a_damaged_file_and_exits_unusable_input(cache_root, capsys):
    """So a CI step can rely on the exit code; verify removes nothing."""
    cache_engine_face(root=cache_root, font_id=OWN_FACE)
    damaged = cache_engine_face(root=cache_root, font_id=OTHER_FACE)
    damaged.write_bytes(b'not a font')

    assert command.main(['font-cache-verify']) == ExitCode.UNUSABLE_INPUT

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f'{damaged}: ')
    assert lines[-1] == 'checked 2 font cache files: 1 damaged, 0 in no catalog'
    assert damaged.exists()


def test_verify_of_a_cache_in_good_order_names_a_file_no_catalog_pins(cache_root, capsys):
    """Nothing damaged: success; a file no catalog pins is named apart, not as damaged."""
    cache_engine_face(root=cache_root, font_id=OWN_FACE)
    ghost = cache_root / 'fonts' / 'ghost-face' / '0123456789abcdef.ttf'
    ghost.parent.mkdir(parents=True)
    ghost.write_bytes(b'a face no catalog lists any more')

    assert command.main(['font-cache-verify']) == ExitCode.SUCCESS

    assert capsys.readouterr().out.splitlines() == [
        f'{ghost}: in no catalog, so not checked',
        'checked 1 font cache files: 0 damaged, 1 in no catalog',
    ]


def test_clear_removes_every_cache_file_and_keeps_the_consent_and_the_root(cache_root, capsys):
    """With no game named, every face goes; the player's remembered consent stays."""
    cache_engine_face(root=cache_root, font_id=OWN_FACE)
    cache_engine_face(root=cache_root, font_id=CORE_FACE)
    consent = cache_root / 'fonts' / CONSENT_FILE_NAME
    consent.write_text('never_ask = ["aonchlo-regular"]\n', encoding='utf-8')

    assert command.main(['font-cache-clear']) == ExitCode.SUCCESS

    assert capsys.readouterr().out.startswith('removed 2 font cache files (')
    assert cached_faces(cache_root) == set()
    assert consent.is_file()


# The cache tools that write (rule 1): refused on a read-only root; the others only read it
WRITING_CACHE_COMMANDS = ('font-cache-clear', 'font-cache-fill')
READING_CACHE_COMMANDS = ('font-cache-list', 'font-cache-verify')


@pytest.mark.parametrize('tool', WRITING_CACHE_COMMANDS)
@pytest.mark.parametrize('games', [[], ['--game', 'not-installed']], ids=['no game', 'a game'])
def test_every_writing_cache_command_on_a_read_only_root_is_refused(
    tool, games, cache_root, monkeypatch, capsys
):
    """The tests' filled cache is read-only (tests/filled_font_cache.py): no clear, no fill.

    Refused up front, naming the variable, before any game starts, and nothing is removed.
    """
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    cached = cache_engine_face(root=cache_root, font_id='vera')
    monkeypatch.setenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, str(cache_root))

    status = command.main([tool, *games])

    assert status == ExitCode.OPTIONS_REFUSED
    errors = capsys.readouterr().err
    assert FONT_CACHE_READ_ONLY_ROOT_VARIABLE in errors
    assert 'not-installed' not in errors  # no game was looked up
    assert cached.is_file()


@pytest.mark.parametrize('tool', READING_CACHE_COMMANDS)
def test_the_reading_cache_commands_read_a_read_only_root(tool, cache_root, monkeypatch, capsys):
    """Listing and verifying write nothing, so a read-only root is theirs to read."""
    cache_engine_face(root=cache_root, font_id='vera')
    monkeypatch.setenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, str(cache_root))

    status = command.main([tool])

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out


@pytest.mark.parametrize('tool', CACHE_COMMANDS)
@pytest.mark.parametrize('games', [[], ['--game', 'not-installed']], ids=['no game', 'a game'])
def test_every_cache_command_without_a_disk_cache_is_refused(tool, games, monkeypatch, capsys):
    """An empty root variable means no disk cache: refused up front, before any game starts."""
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')

    status = command.main([tool, *games])

    assert status == ExitCode.OPTIONS_REFUSED
    errors = capsys.readouterr().err
    assert f'{FONT_CACHE_ROOT_VARIABLE} is empty' in errors
    assert 'not-installed' not in errors  # no game was looked up


@pytest.mark.parametrize('games', [[], ['--game', 'not-installed']], ids=['no game', 'a game'])
@pytest.mark.parametrize('value', ['never', 'sometimes'])
def test_fill_with_downloads_never_is_refused_before_any_game_starts(
    cache_root, games, value, monkeypatch, capsys
):
    """Only the variable stops a fill (decision 7); a value it refuses stops it too."""
    monkeypatch.setenv(FONT_DOWNLOADS_VARIABLE, value)

    status = command.main(['font-cache-fill', *games])

    assert status == ExitCode.OPTIONS_REFUSED
    errors = capsys.readouterr().err
    assert FONT_DOWNLOADS_VARIABLE in errors
    assert 'not-installed' not in errors
    assert cached_faces(cache_root) == set()


@pytest.mark.usefixtures('cache_root', 'downloads_allowed')
def test_a_command_runs_each_named_game_with_its_flag_and_options(tmp_path, capsys):
    """Each --game is started with the tool's flag and options; the worst exit code wins."""
    first = write_game_script(tmp_path, name='first', printed='', exit_code=ExitCode.SUCCESS)
    second = write_game_script(
        tmp_path, name='second', printed='', exit_code=ExitCode.SERVICE_UNAVAILABLE
    )
    arguments = ['--accept-terms', FETCH_ONLY_ID, '--game', str(first), '--game', str(second)]

    status = command.main(['font-cache-fill', *arguments])

    assert status == ExitCode.SERVICE_UNAVAILABLE
    for script in (first, second):
        assert started_with(script) == ['--font-cache-fill', '--accept-terms', FETCH_ONLY_ID]
    assert f'running {first}' in capsys.readouterr().err


# --- The game flags: one game's faces ---


def test_list_on_the_game_names_only_its_faces(cache_root, capsys):
    """Another face's file is left out, and so is its size from the total."""
    own = cache_engine_face(root=cache_root, font_id=OWN_FACE)
    cache_engine_face(root=cache_root, font_id=OTHER_FACE)

    status = font_cache_list_on_the_game(options={}, game=GameDeclaringItsFaces)

    assert status == ExitCode.SUCCESS
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f'{OWN_FACE} ttf: {own} (')
    assert lines[1].startswith('total: 1 font files and 0 license artifacts')


def test_list_on_the_game_takes_its_own_catalogs_faces_too(
    cache_root, stand_in_package, downloads_allowed, capsys
):
    """A face only the game's catalog holds, declared or not, is the game's to list."""
    game = stand_in_game(package=stand_in_package, fonts=())
    hosts = served_hosts()
    font_cache_fill_on_the_game(
        options={'accept_terms': [FETCH_ONLY_ID]},
        game=stand_in_game(package=stand_in_package, fonts=(FETCH_ONLY_ID,)),
        client_factory=CountedClients(hosts=hosts),
    )
    capsys.readouterr()

    assert font_cache_list_on_the_game(options={}, game=game) == ExitCode.SUCCESS

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f'{FETCH_ONLY_ID} ttf: ')
    assert lines[-1].startswith('total: 1 font files')


def test_declared_fonts_prints_the_games_declared_ids_alone(capsys, monkeypatch):
    """The hidden option a game's clear asks the other games with: ids, one per line, no root."""
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')

    status = font_cache_list_on_the_game(
        options={'declared_fonts': True, 'font_name': 'Vera'}, game=GameDeclaringItsFaces
    )

    assert status == ExitCode.SUCCESS
    assert capsys.readouterr().out.splitlines() == [OWN_FACE, SHARED_FACE, CORE_FACE, 'vera']


def test_declared_fonts_is_hidden_on_both_front_ends():
    """``--declared-fonts`` is internal: parsed on both front ends, shown in neither's help."""
    game = GameEngine.args(argparse.ArgumentParser())
    parser = command.build_command_parser()

    assert game.parse_args(['--font-cache-list', '--declared-fonts']).declared_fonts is True
    assert parser.parse_args(['font-cache-list', '--declared-fonts']).declared_fonts is True
    assert '--declared-fonts' not in game.format_help()
    assert '--declared-fonts' not in parser.format_help()
    assert '--declared-fonts' not in tool_summary(tool=tool_named(name='font-cache-list'))


def test_verify_on_the_game_checks_only_its_faces(cache_root, capsys):
    """Another face's damaged file is not this game's to report; its own damaged one is."""
    own = cache_engine_face(root=cache_root, font_id=OWN_FACE)
    cache_engine_face(root=cache_root, font_id=OTHER_FACE).write_bytes(b'x')

    assert font_cache_verify_on_the_game(options={}, game=GameDeclaringItsFaces) == (
        ExitCode.SUCCESS
    )
    assert capsys.readouterr().out.strip() == (
        'checked 1 font cache files: 0 damaged, 0 in no catalog'
    )

    own.write_bytes(b'x')
    assert font_cache_verify_on_the_game(options={}, game=GameDeclaringItsFaces) == (
        ExitCode.UNUSABLE_INPUT
    )
    assert capsys.readouterr().out.startswith(f'{own}: ')


def test_a_games_clear_keeps_a_face_another_game_declares_and_the_core_faces(
    cache_root, tmp_path, monkeypatch, capsys
):
    """Carry 4: one game's clear never breaks another offline.

    The other game is asked which fonts it declares (``--font-cache-list --declared-fonts``) and
    says ``verait``: that face stays, as does every core face (the one this game declares too);
    the game's own face goes, and another face (no game's here) is not this game's to remove.
    """
    other_game = write_game_script(
        tmp_path, name='other', printed=f'{SHARED_FACE}\n', exit_code=ExitCode.SUCCESS
    )
    project = write_project(tmp_path / 'project', games=[str(other_game)])
    monkeypatch.chdir(project)
    for font_id in (OWN_FACE, SHARED_FACE, OTHER_FACE, *CORE_FACE_IDS):
        cache_engine_face(root=cache_root, font_id=font_id)

    status = font_cache_clear_on_the_game(options={}, game=GameDeclaringItsFaces)

    assert status == ExitCode.SUCCESS
    assert CORE_FACE in cached_faces(cache_root)
    assert cached_faces(cache_root) == {SHARED_FACE, OTHER_FACE, *CORE_FACE_IDS}
    assert started_with(other_game) == ['--font-cache-list', '--declared-fonts']
    assert capsys.readouterr().out.splitlines() == [
        f'removed 1 font cache files ({cached_size_text(font_id=OWN_FACE)})',
        f'kept {SHARED_FACE}, {CORE_FACE}: an engine core face or another project game uses each',
    ]


def cached_size_text(*, font_id: str) -> str:
    """An engine face's file size as the tools print it.

    Returns:
        The text.
    """
    return f'{engine_entry(font_id).files[0].bytes / 1024:.1f} KB'


def test_a_games_clear_does_not_ask_itself(cache_root, tmp_path, monkeypatch, mocker, capsys):
    """The game's own console script, among the project's games, is not asked: its faces go.

    Nothing of this game's is kept, so no "kept" line is printed.
    """
    project = write_project(tmp_path / 'project', games=['this-game'])
    monkeypatch.chdir(project)
    identity = mocker.Mock(console_script='this-game')
    mocker.patch.object(font_cache_tools, 'game_identity', return_value=identity)
    cache_engine_face(root=cache_root, font_id=OWN_FACE)

    status = font_cache_clear_on_the_game(options={}, game=GameDeclaringOneFace)

    assert status == ExitCode.SUCCESS
    assert cached_faces(cache_root) == set()
    assert capsys.readouterr().out.splitlines() == [
        f'removed 1 font cache files ({cached_size_text(font_id=OWN_FACE)})'
    ]


@pytest.mark.expected_log('ERROR', 'game.tools', '--font-cache-clear: nothing is removed')
@pytest.mark.parametrize(
    ('games', 'expected'),
    [
        ('a game that cannot say', ExitCode.UNUSABLE_INPUT),
        ('a game that names nothing', ExitCode.OPTIONS_REFUSED),
    ],
)
@pytest.mark.usefixtures('cache_root')
def test_a_games_clear_removes_nothing_when_another_game_cannot_say(
    games, expected, tmp_path, monkeypatch, capsys
):
    """A game whose declared fonts cannot be read might need any face: nothing is removed."""
    failing = write_game_script(
        tmp_path, name='failing', printed='', exit_code=ExitCode.UNUSABLE_INPUT
    )
    named = str(failing) if games == 'a game that cannot say' else 'no-such-game-anywhere'
    project = write_project(tmp_path / 'project', games=[named])
    monkeypatch.chdir(project)
    cache_root = tmp_path / 'font-cache'
    cache_engine_face(root=cache_root, font_id=OWN_FACE)

    status = font_cache_clear_on_the_game(options={}, game=GameDeclaringItsFaces)

    assert status == expected
    assert cached_faces(cache_root) == {OWN_FACE}
    assert not capsys.readouterr().out


@pytest.mark.expected_log('ERROR', 'game.tools', 'did not answer within')
def test_a_games_clear_stops_another_game_at_the_projects_timeout_and_removes_nothing(
    cache_root, tmp_path, monkeypatch
):
    """A game that never answers is stopped at ``game-timeout-seconds``, as verify's are.

    It stands for an editor or a server among the project's games: the clear never hangs on it,
    and since it could not say which faces it needs, nothing is removed.
    """
    project = tmp_path / 'project'
    project.mkdir()
    script = project / 'never_ending_game.py'
    script.write_text(NEVER_ENDING_GAME_SOURCE, encoding='utf-8')
    (project / 'pyproject.toml').write_text(
        f'[tool.glitchygames]\ngames = [{json.dumps(str(script))}]\n'
        f'game-timeout-seconds = {NEVER_ENDING_GAME_TIMEOUT_SECONDS}\n',
        encoding='utf-8',
    )
    monkeypatch.chdir(project)
    cache_engine_face(root=cache_root, font_id=OWN_FACE)

    status = font_cache_clear_on_the_game(options={}, game=GameDeclaringItsFaces)

    assert status == ExitCode.INTERNAL_ERROR
    assert cached_faces(cache_root) == {OWN_FACE}


@pytest.mark.expected_log('ERROR', 'game.tools', '--font-cache-clear: ')
def test_a_games_clear_with_unreadable_settings_is_unusable_input(
    cache_root, tmp_path, monkeypatch
):
    """The other games come from the project's settings; settings that can't be read refuse."""
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'pyproject.toml').write_text('[tool.glitchygames\n', encoding='utf-8')
    monkeypatch.chdir(project)
    cache_engine_face(root=cache_root, font_id=OWN_FACE)

    status = font_cache_clear_on_the_game(options={}, game=GameDeclaringItsFaces)

    assert status == ExitCode.UNUSABLE_INPUT
    assert cached_faces(cache_root) == {OWN_FACE}


@pytest.mark.expected_log('ERROR', 'game.tools', 'is empty, so there is no font cache')
@pytest.mark.parametrize('handler', GAME_HANDLERS, ids=lambda handler: handler.__name__)
def test_every_game_flag_without_a_disk_cache_is_refused(handler, monkeypatch, caplog):
    """The refusal is logged as an error, naming the flag and the variable."""
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)

    status = handler(options={}, game=GameDeclaringItsFaces)

    assert status == ExitCode.OPTIONS_REFUSED
    flag = '--' + handler.__name__.removesuffix('_on_the_game').replace('_', '-')
    assert f'{flag}: {FONT_CACHE_ROOT_VARIABLE} is empty' in caplog.text


@pytest.mark.expected_log('ERROR', 'game.tools', "'no-such-face'")
@pytest.mark.parametrize(
    'handler',
    [*GAME_HANDLERS, font_credits_on_the_game],
    ids=lambda handler: handler.__name__,
)
def test_a_game_declaring_an_unknown_face_is_unusable_input(
    handler, cache_root, downloads_allowed, capsys
):
    """Every tool refuses a game whose FONTS names a face no catalog holds, naming it."""
    status = handler(options={}, game=GameDeclaringAnUnknownFace)

    assert status == ExitCode.UNUSABLE_INPUT


@pytest.mark.expected_log('ERROR', 'game.tools', "'no-such-face'")
def test_declared_fonts_of_a_game_declaring_an_unknown_face_is_unusable_input(capsys):
    """The other games' answer is refused as their own run would be."""
    status = font_cache_list_on_the_game(
        options={'declared_fonts': True}, game=GameDeclaringAnUnknownFace
    )

    assert status == ExitCode.UNUSABLE_INPUT
    assert not capsys.readouterr().out


@pytest.mark.expected_log('ERROR', 'game.tools', '--font-cache-list: ')
def test_a_game_whose_catalog_cannot_be_read_is_unusable_input(
    cache_root, tmp_path, stand_in_package
):
    """A broken game catalog is the tool's refusal, not a crash."""
    game = stand_in_game(package=stand_in_package, fonts=())
    catalog = tmp_path / 'packages' / stand_in_package / 'fonts' / 'catalog.toml'
    catalog.write_text('[[font]\n', encoding='utf-8')

    assert font_cache_list_on_the_game(options={}, game=game) == ExitCode.UNUSABLE_INPUT


# --- Fill on a game: its declared fonts and the core faces, through the doubles ---


def test_fill_on_the_game_fetches_its_declared_font_and_keeps_the_core_faces(
    cache_root, stand_in_package, downloads_allowed, capsys
):
    """The declared face arrives through the doubles, with --no-font-downloads given (decision 7).

    The core faces are asked for explicitly (the API fills only what it is asked for); already
    in the cache here, they are counted kept, with no connection. A second fill counts
    everything kept.
    """
    keep_core_faces(root=cache_root)
    game = stand_in_game(package=stand_in_package)
    hosts = served_hosts()
    clients = CountedClients(hosts=hosts)

    status = font_cache_fill_on_the_game(
        options={'font_downloads': False}, game=game, client_factory=clients
    )

    assert status == ExitCode.SUCCESS
    assert hosts.requested == [FETCHED_URL]
    assert cached_faces(cache_root) == {FETCHED_ID, *CORE_FACE_IDS}
    assert capsys.readouterr().out.splitlines() == [
        f'fetched {FETCHED_ID}',
        f'font cache fill: {len(CORE_FACE_IDS)} already kept, 0 copied, 1 fetched, 0 unavailable',
    ]

    again = font_cache_fill_on_the_game(options={}, game=game, client_factory=clients)

    assert again == ExitCode.SUCCESS
    assert capsys.readouterr().out.splitlines() == [
        (
            f'font cache fill: {len(CORE_FACE_IDS) + 1} already kept, 0 copied, 0 fetched, '
            '0 unavailable'
        )
    ]
    assert clients.made == 1


def engine_catalog_served_by(*, hosts: FontHosts) -> FontCatalog:
    """Serve every core face from its own upstream URL through the doubles, with its real bytes.

    A ``url`` source is served at its URL (GitHub's or GitLab's raw files). A ``github-zip``
    source (Bungee's) is served a zip holding the face at its member path; the real release zip
    is not a fixture, so the returned catalog pins that zip (its SHA-256 and size) instead, the
    face's own file pin unchanged.

    Returns:
        The engine catalog, its zip sources pinned to the doubles' zips.
    """
    catalog = engine_catalog()
    fonts = []
    for entry in catalog.fonts:
        if entry.id not in CORE_FACE_IDS:
            fonts.append(entry)
            continue
        font_file = entry.files[0]
        content = filled_engine_face_path(font_id=entry.id).read_bytes()
        sources = []
        for source in font_file.sources:
            if isinstance(source, UrlSource):
                if source.url.startswith(f'https://{GITLAB_HOST}/'):
                    hosts.serve_gitlab_raw(url=source.url, content=content)
                else:
                    hosts.serve_github_raw(url=source.url, content=content)
                sources.append(source)
            else:
                assert isinstance(source, GithubZipSource), entry.id
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, 'w') as writer:
                    writer.writestr(source.member, content)
                zipped = archive.getvalue()
                hosts.serve_github_asset(
                    url=download_url(source=source, file_format=font_file.format), content=zipped
                )
                sources.append(
                    source.model_copy(
                        update={
                            'asset_sha256': hashlib.sha256(zipped).hexdigest(),
                            'asset_bytes': len(zipped),
                        }
                    )
                )
        served = font_file.model_copy(update={'sources': tuple(sources)})
        fonts.append(entry.model_copy(update={'files': (served,)}))
    return catalog.model_copy(update={'fonts': tuple(fonts)})


def test_a_fill_on_an_empty_cache_downloads_every_core_face_from_its_upstream_host(
    cache_root, stand_in_package, downloads_allowed, mocker, capsys
):
    """Decision 12: only Vera ships, so a fill fetches each core face from its own source.

    Through the doubles, every face's real bytes at the catalog's own URLs (GitHub raw, GitLab
    raw, a release zip): each is verified by its pin and stored; nothing is copied.
    """
    hosts = served_hosts()
    catalog = engine_catalog_served_by(hosts=hosts)
    mocker.patch.object(resolver_module, 'engine_catalog', return_value=catalog)
    mocker.patch.object(font_cache_tools, 'engine_catalog', return_value=catalog)
    game = stand_in_game(package=stand_in_package)

    status = font_cache_fill_on_the_game(
        options={}, game=game, client_factory=CountedClients(hosts=hosts)
    )

    assert status == ExitCode.SUCCESS
    assert cached_faces(cache_root) == {FETCHED_ID, *CORE_FACE_IDS}
    lines = capsys.readouterr().out.splitlines()
    assert sorted(lines[:-1]) == sorted(
        f'fetched {font_id}' for font_id in (FETCHED_ID, *CORE_FACE_IDS)
    )
    assert lines[-1] == (
        f'font cache fill: 0 already kept, 0 copied, {len(CORE_FACE_IDS) + 1} fetched, '
        '0 unavailable'
    )
    for font_id in CORE_FACE_IDS:
        entry = required(catalog.entry(font_id=font_id), what=font_id)
        font_file = entry.files[0]
        (source,) = font_file.sources
        assert download_url(source=source, file_format=font_file.format) in hosts.requested
        cached = cached_font_path(root=cache_root, entry=entry, file=font_file)
        assert cached.read_bytes() == filled_engine_face_path(font_id=font_id).read_bytes()


def test_fill_on_the_game_names_each_font_it_could_not_fetch(
    cache_root, stand_in_package, downloads_allowed, capsys
):
    """Carry 1: a failed download is the tool's line (font and reasons) and the unavailable exit."""
    keep_core_faces(root=cache_root)
    game = stand_in_game(package=stand_in_package)

    status = font_cache_fill_on_the_game(
        options={}, game=game, client_factory=CountedClients(hosts=FontHosts())
    )

    assert status == ExitCode.SERVICE_UNAVAILABLE
    lines = capsys.readouterr().out.splitlines()
    (failure,) = [line for line in lines if line.startswith(f'{FETCHED_ID}: ')]
    assert failure.startswith(f'{FETCHED_ID}: could not be made ready: ')
    assert '404' in failure
    assert lines[-1].endswith('0 fetched, 1 unavailable')


def test_fill_refuses_a_fetch_only_face_without_its_terms_accepted(
    cache_root, stand_in_package, downloads_allowed, capsys
):
    """Ruling R4: no --accept-terms naming it, no connection for it, and the unavailable exit."""
    keep_core_faces(root=cache_root)
    game = stand_in_game(package=stand_in_package, fonts=(FETCH_ONLY_ID,))
    hosts = served_hosts()

    status = font_cache_fill_on_the_game(
        options={}, game=game, client_factory=CountedClients(hosts=hosts)
    )

    assert status == ExitCode.SERVICE_UNAVAILABLE
    assert hosts.requested == []
    assert FETCH_ONLY_ID not in cached_faces(cache_root)
    output = capsys.readouterr().out
    assert f'{FETCH_ONLY_ID}: not fetched: ' in output
    assert f'(--accept-terms {FETCH_ONLY_ID})' in output


def test_fill_fetches_a_fetch_only_face_whose_terms_were_accepted(
    cache_root, stand_in_package, downloads_allowed, capsys
):
    """--accept-terms naming it (any case) is the operator's yes: fetched from its own site."""
    keep_core_faces(root=cache_root)
    game = stand_in_game(package=stand_in_package, fonts=(FETCH_ONLY_ID,))
    hosts = served_hosts()

    status = font_cache_fill_on_the_game(
        options={'accept_terms': [FETCH_ONLY_ID.upper()]},
        game=game,
        client_factory=CountedClients(hosts=hosts),
    )

    assert status == ExitCode.SUCCESS
    assert FETCH_ONLY_ID in cached_faces(cache_root)
    assert f'fetched {FETCH_ONLY_ID}' in capsys.readouterr().out


@pytest.mark.expected_log('ERROR', 'game.tools', f'--font-cache-fill: {FONT_DOWNLOADS_VARIABLE}')
def test_fill_on_the_game_with_downloads_never_is_refused(cache_root, capsys):
    """The harness's own ``never``: refused before anything is copied."""
    status = font_cache_fill_on_the_game(options={}, game=GameDeclaringItsFaces)

    assert status == ExitCode.OPTIONS_REFUSED
    assert cached_faces(cache_root) == set()


def test_a_fill_with_no_client_given_downloads_through_the_real_client(
    cache_root, stand_in_package, downloads_allowed, mocker
):
    """Rule 9: the default is ``fetch.font_client``, the one client every font download uses.

    Looked up when the fill starts, not when this module is imported: the module is on every
    game's import path, and ``fetch`` imports httpx2, which the browser bundle lacks.
    """
    keep_core_faces(root=cache_root)
    game = stand_in_game(package=stand_in_package, fonts=(FETCH_ONLY_ID,))
    hosts = served_hosts()
    mocker.patch.object(fetch_module, 'font_client', CountedClients(hosts=hosts))

    status = font_cache_fill_on_the_game(options={'accept_terms': [FETCH_ONLY_ID]}, game=game)

    assert status == ExitCode.SUCCESS
    assert hosts.requested
    assert FETCH_ONLY_ID in cached_faces(cache_root)


def test_the_game_flag_and_the_command_share_the_default_client():
    """Both leave the client to the fill (None), which takes ``fetch.font_client`` then."""
    for handler in (font_cache_fill_on_the_game, font_cache_fill_command):
        assert inspect.signature(handler).parameters['client_factory'].default is None


# --- Fill with no game: the project's games, then its recordings' fonts ---


def own_face_file_hash() -> str:
    """The SHA-256 a recording pins Lexend's file by.

    Returns:
        The hash.
    """
    return engine_entry(OWN_FACE).files[0].sha256


def recorded_fonts_header() -> dict[str, object]:
    """A header's ``fonts``: a file by hash, a fallback face, pygame's own font, and the gone.

    Returns:
        The header fields.
    """
    return {
        'fonts': [
            {'font_id': OWN_FACE, 'sha256': own_face_file_hash(), 'fallback_id': None},
            {'font_id': 'a-missing-face', 'sha256': None, 'fallback_id': SHARED_FACE},
            {'font_id': 'another-missing-face', 'sha256': None, 'fallback_id': 'pygame-default'},
            {'font_id': OTHER_FACE, 'sha256': '0' * 64, 'fallback_id': None},
            {'font_id': 'retired-face', 'sha256': '1' * 64, 'fallback_id': None},
        ]
    }


def test_fill_with_no_game_fills_the_fonts_the_projects_goldens_record(
    cache_root, tmp_path, downloads_allowed, capsys
):
    """Carry 2: each record's file by hash and each fallback face, so CI can replay them.

    pygame's own font needs nothing; a pin no catalog lists any more, or a face no catalog holds,
    is named and left (a rebaseline's case, not a fill's).
    """
    project = write_project(tmp_path / 'project', games=[])
    golden = project / 'tests' / 'fixtures' / 'replays' / 'golden.jsonl.gz'
    golden.parent.mkdir(parents=True)
    write_header_only_recording(path=golden, header=recorded_fonts_header())

    status = command.main(['font-cache-fill', '--project-root', str(project)])

    assert status == ExitCode.SUCCESS
    assert cached_faces(cache_root) == {OWN_FACE, SHARED_FACE}
    output = capsys.readouterr()
    assert 'no games to fill' in output.err
    lines = output.out.splitlines()
    assert lines == [
        (
            f'{golden}: {OTHER_FACE}: no catalog lists its recorded file any more (a rebaseline '
            "draws it with today's file), so nothing is filled"
        ),
        f'{golden}: retired-face: no catalog holds it, so nothing is filled',
        f'copied {OWN_FACE} from its bundled file',
        f'copied {SHARED_FACE} from its bundled file',
        'font cache fill: 0 already kept, 2 copied, 0 fetched, 0 unavailable',
    ]


def test_fill_with_no_game_reads_a_bundled_demos_fonts_after_running_its_game(
    cache_root, tmp_path, monkeypatch, downloads_allowed, capsys
):
    """A game's bundled demo records fonts too: the game runs first, then its demo's are filled."""
    install = tmp_path / 'install'
    write_stand_in_distribution(
        directory=install,
        distribution='standin-font-demos',
        console_scripts={'standin-font-demos': 'standin_font_demos:main'},
    )
    demos = write_stand_in_package(
        directory=install, package='standin_font_demos', demo_names=('rally.jsonl.gz',)
    )
    (install / 'standin_font_demos' / '__init__.py').write_text(
        'def main():\n    raise SystemExit(0)\n', encoding='utf-8'
    )
    write_header_only_recording(path=demos / 'rally.jsonl.gz', header=recorded_fonts_header())
    use_stand_in_game(install_directory=install, monkeypatch=monkeypatch)
    project = write_project(tmp_path / 'project', games=['standin-font-demos', 'not-installed'])

    status = command.main(['font-cache-fill', '--project-root', str(project)])

    # not-installed is refused by name; the demo's fonts are still filled
    assert status == ExitCode.OPTIONS_REFUSED
    assert cached_faces(cache_root) == {OWN_FACE, SHARED_FACE}
    output = capsys.readouterr()
    assert 'running standin-font-demos' in output.err
    assert f'copied {OWN_FACE} from its bundled file' in output.out


def test_fill_with_no_game_names_a_recording_it_cannot_read(
    cache_root, tmp_path, downloads_allowed, capsys
):
    """A golden that is not a recording, or whose fonts are not records: named, unusable input."""
    project = write_project(tmp_path / 'project', games=[])
    folder = project / 'tests' / 'fixtures' / 'replays'
    folder.mkdir(parents=True)
    broken = folder / 'broken.jsonl.gz'
    broken.write_bytes(b'not a recording')
    malformed = folder / 'malformed.jsonl.gz'
    write_header_only_recording(path=malformed, header={'fonts': 'not a list'})

    status = command.main(['font-cache-fill', '--project-root', str(project)])

    assert status == ExitCode.UNUSABLE_INPUT
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f'{broken}: its recorded fonts cannot be read: ')
    assert lines[1].startswith(f'{malformed}: its recorded fonts cannot be read: ')
    assert lines[-1] == 'font cache fill: 0 already kept, 0 copied, 0 fetched, 0 unavailable'


def test_fill_with_no_game_fetches_a_recorded_font_through_the_seam(
    cache_root, tmp_path, stand_in_package, downloads_allowed, capsys
):
    """A recording of the stand-in game pins its fetched face: the command's seam fetches it."""
    project = write_project(tmp_path / 'project', games=[])
    golden = project / 'tests' / 'fixtures' / 'replays' / 'golden.jsonl.gz'
    golden.parent.mkdir(parents=True)
    write_header_only_recording(
        path=golden,
        header={
            'game': f'{stand_in_package}.game:FontToolsGame',
            'fonts': [
                {'font_id': FETCHED_ID, 'sha256': sha256_of(FONT_CONTENT), 'fallback_id': None}
            ],
        },
    )
    hosts = served_hosts()
    arguments = command.build_command_parser().parse_args([
        'font-cache-fill',
        '--project-root',
        str(project),
    ])

    status = font_cache_fill_command(
        tool=tool_named(name='font-cache-fill'),
        arguments=arguments,
        game_arguments=[],
        client_factory=CountedClients(hosts=hosts),
    )

    assert status == ExitCode.SUCCESS
    assert hosts.requested == [FETCHED_URL]
    catalog = required(game_catalog(game_package=stand_in_package), what=stand_in_package)
    entry = required(catalog.entry(font_id=FETCHED_ID), what=FETCHED_ID)
    assert cached_font_path(root=cache_root, entry=entry, file=entry.files[0]).is_file()
    assert f'fetched {FETCHED_ID}' in capsys.readouterr().out


def test_fill_with_no_game_fills_every_file_the_recordings_pin_of_one_face(
    cache_root, tmp_path, stand_in_package, downloads_allowed, capsys
):
    """Two recordings pinned two listed files of one face: both are filled (review I1).

    A replay of either refuses unless its own file is on disk, and the refusal names this fill;
    a fill that kept only the first pin would say it succeeded while the second replay fails.
    """
    project = write_project(tmp_path / 'project', games=[])
    folder = project / 'tests' / 'fixtures' / 'replays'
    folder.mkdir(parents=True)
    for name, content in (('ttf.jsonl.gz', TTF_CONTENT), ('woff2.jsonl.gz', WOFF2_CONTENT)):
        write_header_only_recording(
            path=folder / name,
            header={
                'game': f'{stand_in_package}.game:FontToolsGame',
                'fonts': [
                    {'font_id': TWO_FILES_ID, 'sha256': sha256_of(content), 'fallback_id': None}
                ],
            },
        )
    hosts = FontHosts()
    hosts.serve_jsdelivr(url=TWO_FILES_TTF_URL, content=TTF_CONTENT)
    hosts.serve_jsdelivr(url=TWO_FILES_WOFF2_URL, content=WOFF2_CONTENT)
    arguments = command.build_command_parser().parse_args([
        'font-cache-fill',
        '--project-root',
        str(project),
    ])

    status = font_cache_fill_command(
        tool=tool_named(name='font-cache-fill'),
        arguments=arguments,
        game_arguments=[],
        client_factory=CountedClients(hosts=hosts),
    )

    assert status == ExitCode.SUCCESS
    catalog = required(game_catalog(game_package=stand_in_package), what=stand_in_package)
    entry = required(catalog.entry(font_id=TWO_FILES_ID), what=TWO_FILES_ID)
    for file in entry.files:
        assert cached_font_path(root=cache_root, entry=entry, file=file).is_file(), file.format
    assert sorted(hosts.requested) == sorted([TWO_FILES_TTF_URL, TWO_FILES_WOFF2_URL])
    assert capsys.readouterr().out.splitlines()[-1] == (
        'font cache fill: 0 already kept, 0 copied, 2 fetched, 0 unavailable'
    )


# --- font-credits ---


def test_credits_on_the_game_show_its_faces_credit_text(stand_in_package, capsys):
    """Each face with its designer and copyright line; a shown credit's text indented under it.

    The stand-in faces' copyright artifacts are fetched ones not in this test's cache, so only
    Vera's committed one gives a copyright line.
    """
    game = stand_in_game(package=stand_in_package)

    assert font_credits_on_the_game(options={'font_name': 'Vera'}, game=game) == ExitCode.SUCCESS

    # Declared (fetched, vera), then the catalog's other three faces
    assert capsys.readouterr().out.splitlines() == [
        f'Stand-in Tools Sans ({FETCHED_ID}, OFL-1.1), designed by Stand-in Designer',
        'Bitstream Vera Sans (vera, Bitstream-Vera), designed by Jim Lyles (Bitstream)',
        (
            '    Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera is a'
            ' trademark of Bitstream, Inc.'
        ),
        (
            f'Stand-in Tools Only ({FETCH_ONLY_ID}, LicenseRef-Standin-Only), designed by'
            ' Stand-in Designer'
        ),
        f'Stand-in Credited Sans ({CREDITED_ID}, OFL-1.1), designed by Stand-in Designer',
        '    Stand-in Sans by A. Designer.',
        '',
        '    Shown in the credits, as its license asks.',
        f'Stand-in Two Files Sans ({TWO_FILES_ID}, OFL-1.1), designed by Stand-in Designer',
        '1 of 5 faces need a credit shown to players',
    ]


# What ``font-credits`` with no game prints: every engine face in catalog order
ENGINE_CREDITS_LINES = [
    'Bitstream Vera Sans (vera, Bitstream-Vera), designed by Jim Lyles (Bitstream)',
    (
        '    Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera'
        ' is a trademark of Bitstream, Inc.'
    ),
    'Bitstream Vera Sans (verabd, Bitstream-Vera), designed by Jim Lyles (Bitstream)',
    (
        '    Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera'
        ' is a trademark of Bitstream, Inc.'
    ),
    'Bitstream Vera Sans (verait, Bitstream-Vera), designed by Jim Lyles (Bitstream)',
    (
        '    Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera'
        ' is a trademark of Bitstream, Inc.'
    ),
    'Bitstream Vera Sans (verabi, Bitstream-Vera), designed by Jim Lyles (Bitstream)',
    (
        '    Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera'
        ' is a trademark of Bitstream, Inc.'
    ),
    'Noto Sans (noto-sans-regular, OFL-1.1), designed by Monotype Design Team',
    (
        '    Copyright 2022 The Noto Project Authors'
        ' (https://github.com/notofonts/latin-greek-cyrillic)'
    ),
    'Noto Sans (noto-sans-bold, OFL-1.1), designed by Monotype Design Team',
    (
        '    Copyright 2022 The Noto Project Authors'
        ' (https://github.com/notofonts/latin-greek-cyrillic)'
    ),
    (
        'Atkinson Hyperlegible Next (atkinson-hyperlegible-next-regular, OFL-1.1),'
        ' designed by Elliott Scott, Megan Eiswerth, Linus Boman, Theodore Petrosky,'
        ' Letters from Sweden'
    ),
    (
        '    Copyright 2020-2024 The Atkinson Hyperlegible Next Project Authors'
        ' (https://github.com/googlefonts/atkinson-hyperlegible-next)'
    ),
    (
        'Atkinson Hyperlegible Next (atkinson-hyperlegible-next-bold, OFL-1.1), designed'
        ' by Elliott Scott, Megan Eiswerth, Linus Boman, Theodore Petrosky, Letters from'
        ' Sweden'
    ),
    (
        '    Copyright 2020-2024 The Atkinson Hyperlegible Next Project Authors'
        ' (https://github.com/googlefonts/atkinson-hyperlegible-next)'
    ),
    'Lexend (lexend-regular, OFL-1.1), designed by Bonnie Shaver-Troup, Thomas Jockin',
    # A Reserved Font Name face's line is its license header's, which names the reserved name
    # (the catalog tool's rule: the owner, 2026-12-08); each other core face's is its file's own
    # name-table line (COPYRIGHT.txt)
    (
        '    Copyright 2018 The Lexend Project Authors (https://github.com/googlefonts/lexend),'
        ' with Reserved Font Name \u201cRevReading Lexend\u201d.'
    ),
    (
        'JetBrains Mono (jetbrains-mono-regular, OFL-1.1), designed by Philipp Nurullin,'
        ' Konstantin Bulenkov'
    ),
    (
        '    Copyright 2020 The JetBrains Mono Project Authors'
        ' (https://github.com/JetBrains/JetBrainsMono)'
    ),
    (
        'JetBrains Mono (jetbrains-mono-bold, OFL-1.1), designed by Philipp Nurullin,'
        ' Konstantin Bulenkov'
    ),
    (
        '    Copyright 2020 The JetBrains Mono Project Authors'
        ' (https://github.com/JetBrains/JetBrainsMono)'
    ),
    'Noto Sans Mono (noto-sans-mono-regular, OFL-1.1), designed by Monotype Design Team',
    (
        '    Copyright 2022 The Noto Project Authors'
        ' (https://github.com/notofonts/latin-greek-cyrillic)'
    ),
    'Press Start 2P (press-start-2p-regular, OFL-1.1), designed by CodeMan38',
    (
        '    Copyright 2012 The Press Start 2P Project Authors (cody@zone38.net), with'
        ' Reserved Font Name "Press Start 2P".'
    ),
    'Monogram (monogram-regular, CC0-1.0), designed by Vinicius Menezio',
    '    Copyright Vinicius Menezio 2024',
    'Pixelify Sans (pixelify-sans-regular, OFL-1.1), designed by Stefie Justprince',
    (
        '    Copyright 2021 The Pixelify Sans Project Authors'
        ' (https://github.com/eifetx/Pixelify-Sans)'
    ),
    'Silkscreen (silkscreen-regular, OFL-1.1), designed by Jason Kottke',
    '    Copyright 2001 The Silkscreen Project Authors (https://github.com/googlefonts/silkscreen)',
    'Bungee (bungee-regular, OFL-1.1), designed by David Jonathan Ross',
    '    Copyright 2023 The Bungee Project Authors (https://github.com/djrrb/Bungee)',
    'Russo One (russo-one-regular, OFL-1.1), designed by Jovanny Lemonad',
    '    Copyright (c) 2011-2012, Jovanny Lemonad (jovanny.ru), with Reserved Font Name "Russo"',
    'Orbitron (orbitron-regular, OFL-1.1), designed by Matt McInerney',
    (
        '    Copyright 2018 The Orbitron Project Authors'
        ' (https://github.com/theleagueof/orbitron), with Reserved Font Name: "Orbitron"'
    ),
    'Noto Sans Arabic (noto-sans-arabic-regular, OFL-1.1), designed by Monotype Design Team',
    '    Copyright 2022 The Noto Project Authors (https://github.com/notofonts/arabic)',
    'Noto Sans Hebrew (noto-sans-hebrew-regular, OFL-1.1), designed by Monotype Design Team',
    '    Copyright 2024 The Noto Project Authors (https://github.com/notofonts/hebrew)',
    (
        'Noto Sans Devanagari (noto-sans-devanagari-regular, OFL-1.1), designed by'
        ' Monotype Design Team'
    ),
    '    Copyright 2022 The Noto Project Authors (https://github.com/notofonts/devanagari)',
    'Noto Sans Thai (noto-sans-thai-regular, OFL-1.1), designed by Monotype Design Team',
    '    Copyright 2022 The Noto Project Authors (https://github.com/notofonts/thai)',
    '0 of 23 faces need a credit shown to players',
]


def test_credits_with_no_game_ask_every_engine_face(capsys):
    """Every engine face, with its designer and copyright line; none needs a shown credit today.

    Written out (not derived from ``font_notices``): each designer is the catalog's, each copyright
    line the paragraph of the face's committed copyright artifact.
    """
    assert command.main(['font-credits']) == ExitCode.SUCCESS

    assert capsys.readouterr().out.splitlines() == ENGINE_CREDITS_LINES


def test_credits_run_each_named_game(tmp_path):
    """--game starts each game with the flag."""
    game = write_game_script(tmp_path, name='game', printed='', exit_code=ExitCode.SUCCESS)

    assert command.main(['font-credits', '--game', str(game)]) == ExitCode.SUCCESS
    assert started_with(game) == ['--font-credits']
