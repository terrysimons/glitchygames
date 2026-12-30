"""The browser bundle builder (scripts/build_browser_bundle.py)."""

from __future__ import annotations

import ast
import dataclasses
import errno
import functools
import hashlib
import html
import importlib.metadata
import io
import json
import os
import re
import socket
import sys
import threading
import tomllib
import urllib.request
import zipfile
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import httpx2
import pytest
from packaging.requirements import Requirement
from pydantic import BaseModel, ConfigDict
from scripts import browser_runtime_pins, build_browser_bundle
from scripts.build_browser_bundle import (
    DOCS_COLOR_SCHEMES,
    GAMES,
    PACKAGE_DIRECTORY,
    PYODIDE_PACKAGES,
    PYSCRIPT_RELEASE,
    REPOSITORY_DIRECTORY,
    TAB_ICON_LINK,
    TOUCH_LAYOUTS,
    BundleRequestHandler,
    DistributionMetadata,
    PinnedWheel,
    PortUnavailableError,
    bind_server,
    boot_config,
    bundled_package_files,
    check_out_submodule,
    installed_engine_version,
    is_bundled,
    main,
    pyscript_config,
    render_page,
    reusable_wheel,
    touch_controls_config,
    write_engine_archive,
)
from scripts.git_checkout import NotAGitCheckoutError, run_git
from scripts.workspace_packages import (
    WorkspaceMember,
    canonical_distribution_name,
    declared_console_scripts,
    members_in_layer,
    workspace_members,
)

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command
from glitchygames.replay.tools.children import game_entry_point
from tests import ast_scanning
from tests.ast_scanning import (
    MODULE_LEVEL,
    OS_STARTER_PREFIXES,
    STARTERS_BY_BARE_NAME,
    STARTERS_BY_RECEIVER,
    STARTERS_ON_ANY_RECEIVER,
    ReachedModule,
    StartSite,
    import_chain,
    import_closure,
    parent_modules,
    resolved_module,
    thread_and_process_starts,
)

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

COMMIT = 'a' * 40
WHEEL_NAME = 'pygame_ce-2.5.8.post1-cp314-cp314-pyemscripten_2026_0_wasm32.whl'

if TYPE_CHECKING:
    from collections.abc import Sequence


def git(*, arguments: list[str], directory: Path) -> None:
    """Run git in a directory and require it to succeed."""
    returncode, output = run_git(arguments=arguments, directory=directory)
    assert returncode == 0, output


def make_package(root: Path) -> Path:
    """Make a small package tree, tracked in a git repository, with files bundled and not.

    Returns:
        The package directory.

    """
    package = root / 'glitchygames'
    for relative, content in {
        '__init__.py': '',
        'engine/game_engine.py': 'ENGINE = 1\n',
        'engine/__pycache__/game_engine.cpython-314.pyc': 'bytecode',
        'fonts/bitstream_vera/Vera.ttf': 'font',
        'assets/glitch.png': 'png',
        'assets/eraser.toml': 'toml',
        'api/main.py': 'API = 1\n',
        'services/renderer_service.py': 'SERVICE = 1\n',
    }.items():
        path = package / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        # Bytes, not text: write_text would write Windows line endings there
        path.write_bytes(content.encode('utf-8'))
    # Bundles hold tracked files only, so the tree is a repository with every file added
    git(arguments=['init', '--quiet'], directory=root)
    git(arguments=['add', '.'], directory=root)
    return package


class WindowsPermissionError(PermissionError):
    """A PermissionError as Windows raises it, with ``winerror`` (declared only in Windows' stubs).

    Assigned, not put in the instance's dictionary: on Windows ``winerror`` is a descriptor of
    OSError's, which an instance dictionary entry would not change.
    """

    winerror: int


class TestPackageSelection:
    """Which package files go into the browser bundle."""

    @pytest.mark.parametrize(
        ('relative', 'bundled'),
        [
            ('engine/game_engine.py', True),
            ('fonts/bitstream_vera/Vera.ttf', True),
            ('assets/eraser.toml', True),
            ('engine/__pycache__/game_engine.cpython-314.pyc', False),
            ('assets/glitch.png', False),
            ('api/main.py', False),
            ('services/renderer_service.py', False),
            ('testing/frame_fingerprints.py', False),
            ('templates/game.py', False),
        ],
    )
    def test_is_bundled(self, relative, bundled):
        assert is_bundled(relative_path=Path(relative)) is bundled

    def test_bundled_package_files_are_sorted_and_filtered(self, tmp_path):
        package = make_package(tmp_path)

        assert bundled_package_files(package_directory=package) == [
            Path('__init__.py'),
            Path('assets/eraser.toml'),
            Path('engine/game_engine.py'),
            Path('fonts/bitstream_vera/Vera.ttf'),
        ]

    def test_an_ignored_file_is_not_bundled(self, tmp_path):
        """An ignored .DS_Store stays out of the bundle; a new file not yet added is in it."""
        package = make_package(tmp_path)
        (tmp_path / '.gitignore').write_text('.DS_Store\n', encoding='utf-8')
        (package / '.DS_Store').write_bytes(b'finder')
        (package / 'engine' / '.DS_Store').write_bytes(b'finder')
        (package / 'engine' / 'untracked.py').write_text('UNTRACKED = 1\n', encoding='utf-8')

        files = bundled_package_files(package_directory=package)

        assert Path('.DS_Store') not in files
        assert Path('engine/.DS_Store') not in files
        assert Path('engine/untracked.py') in files
        assert Path('engine/game_engine.py') in files

    def test_outside_a_checkout_is_an_error(self, tmp_path):
        package = tmp_path / 'glitchygames'
        package.mkdir()
        (package / '__init__.py').write_text('', encoding='utf-8')

        # Escaped: a Windows path's backslashes (C:\Users\...) are not a regular expression
        with pytest.raises(NotAGitCheckoutError, match=re.escape(str(package))):
            bundled_package_files(package_directory=package)

    def test_a_missing_git_is_an_error(self, tmp_path, mocker):
        mocker.patch('scripts.git_checkout.shutil.which', return_value=None)

        with pytest.raises(FileNotFoundError, match='git is not on PATH'):
            bundled_package_files(package_directory=tmp_path)


class TestEngineArchive:
    """The engine archive PyScript unpacks."""

    def test_members_are_under_the_package_name(self, tmp_path):
        package = make_package(tmp_path)
        archive_path = tmp_path / 'glitchygames.zip'

        count = write_engine_archive(package_directory=package, archive_path=archive_path)

        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
            assert archive.read('glitchygames/engine/game_engine.py') == b'ENGINE = 1\n'
        assert count == 4
        assert names[0] == 'glitchygames/__init__.py'
        assert 'glitchygames/api/main.py' not in names

    def test_the_engine_version_is_readable_where_the_archive_is_unpacked(self, tmp_path):
        """Unpacked (not installed), the engine still knows its version: a replay checks it."""
        package = make_package(tmp_path)
        archive_path = tmp_path / 'glitchygames.zip'
        unpacked = tmp_path / 'unpacked'

        write_engine_archive(
            package_directory=package,
            archive_path=archive_path,
            distribution=DistributionMetadata(name='glitchygames', version='1.2.3'),
        )
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(unpacked)

        (distribution,) = importlib.metadata.distributions(path=[str(unpacked)])
        assert distribution.metadata['Name'] == 'glitchygames'
        assert distribution.version == '1.2.3'

    def test_without_package_metadata_no_version_is_bundled(self, mocker):
        mocker.patch.object(
            importlib.metadata,
            'version',
            side_effect=importlib.metadata.PackageNotFoundError('glitchygames'),
        )

        assert installed_engine_version() is None

    def test_without_package_metadata_the_engine_archive_holds_none(self, mocker):
        mocker.patch.object(build_browser_bundle, 'installed_engine_version', return_value=None)

        assert build_browser_bundle.engine_distribution() is None

    def test_a_members_metadata_goes_only_with_its_first_package(self):
        """Brave Adventurer's four packages are one distribution: its metadata ships once."""
        first = build_browser_bundle.member_distribution(import_package='brave_adventurer_core')

        assert first is not None
        assert first.name == 'brave-adventurer'
        assert first.console_scripts == {'brave-adventurer': 'brave_adventurer_modes:main'}
        assert (
            build_browser_bundle.member_distribution(import_package='brave_adventurer_modes')
            is None
        )

    def test_a_member_without_a_version_is_refused_by_name(self, tmp_path, mocker):
        member_directory = tmp_path / 'src' / 'games' / 'no-version'
        (member_directory / 'no_version').mkdir(parents=True)
        (member_directory / 'pyproject.toml').write_text(
            '[project]\nname = "no-version"\n', encoding='utf-8'
        )
        member = WorkspaceMember(
            directory=member_directory,
            distribution='no-version',
            import_packages=('no_version',),
            console_scripts=(),
        )
        mocker.patch.object(build_browser_bundle, 'workspace_members', return_value=[member])

        with pytest.raises(
            TypeError, match=r'^no-version has no \[project\] version in its pyproject.toml$'
        ):
            build_browser_bundle.member_distribution(import_package='no_version')

    def test_the_same_sources_make_the_same_archive(self, tmp_path):
        """Fixed timestamps and order: a rebuild of unchanged sources is byte-identical."""
        package = make_package(tmp_path)
        first, second = tmp_path / 'first.zip', tmp_path / 'second.zip'

        write_engine_archive(package_directory=package, archive_path=first)
        (package / 'engine' / 'game_engine.py').touch()
        write_engine_archive(package_directory=package, archive_path=second)

        assert first.read_bytes() == second.read_bytes()


# Task 17: the page downloads fonts through httpx2 and its page-fetch transport, installed from
# the bundle's own wheels only after the player presses Download (fix round 1, review I1)
FONT_DOWNLOAD_CLIENT = ('httpx2', 'httpx2-jsfetch', 'idna')


def locked_package(*, name: str) -> dict[str, Any]:
    """Read one package's record from uv.lock.

    Returns:
        Its table.
    """
    lock = tomllib.loads((REPOSITORY_DIRECTORY / 'uv.lock').read_text(encoding='utf-8'))
    (package,) = (package for package in lock['package'] if package['name'] == name)
    return package


def locked_version(*, name: str) -> str:
    """Read one package's version from uv.lock.

    Returns:
        The version.
    """
    return str(locked_package(name=name)['version'])


def test_httpx2s_browser_closure_is_the_download_clients_packages():
    """httpx2 under Emscripten needs exactly httpx2-jsfetch and idna (uv.lock's markers).

    A new dependency of httpx2 for the browser fails here, before a page fails to import it.
    """
    httpx2 = locked_package(name='httpx2')
    browser_dependencies = {
        dependency['name']
        for dependency in httpx2['dependencies']
        if dependency.get('marker', "sys_platform == 'emscripten'")
        == "sys_platform == 'emscripten'"
    }

    assert browser_dependencies == set(FONT_DOWNLOAD_CLIENT) - {'httpx2'}


def test_the_client_wheels_are_uv_locks_own_wheels_with_their_hashes():
    """Each client package's one pure-Python wheel, at the locked version, URL and hash."""
    wheels = build_browser_bundle.download_client_wheels()

    assert [wheel.name for wheel in wheels] == list(FONT_DOWNLOAD_CLIENT)
    for wheel in wheels:
        (locked_wheel,) = locked_package(name=wheel.name)['wheels']
        assert wheel.version == locked_version(name=wheel.name)
        assert wheel.url == locked_wheel['url']
        assert f'sha256:{wheel.sha256}' == locked_wheel['hash']
        assert wheel.file_name == locked_wheel['url'].rpartition('/')[2]
        assert wheel.file_name.endswith('-py3-none-any.whl')


def test_a_lock_file_without_the_download_client_stops_the_build(tmp_path, mocker):
    """No unpinned install: a client package uv.lock lacks is named, never fetched at latest."""
    lock = tmp_path / 'uv.lock'
    lock.write_text('[[package]]\nname = "idna"\nversion = "3.20"\n', encoding='utf-8')
    mocker.patch.object(build_browser_bundle, 'LOCK_FILE', lock)

    with pytest.raises(KeyError, match='httpx2, httpx2-jsfetch'):
        build_browser_bundle.download_client_wheels()


def test_a_locked_package_without_one_pure_python_wheel_stops_the_build(tmp_path, mocker):
    """The page installs only a py3-none-any wheel: an sdist-only or binary-only lock is refused."""
    lock = tmp_path / 'uv.lock'
    lock.write_text(
        ''.join(
            f'[[package]]\nname = "{name}"\nversion = "1.0"\n'
            f'wheels = [{{ url = "https://example.com/{name}-1.0-cp314-cp314-linux_x86_64.whl", '
            f'hash = "sha256:{"0" * 64}" }}]\n'
            for name in FONT_DOWNLOAD_CLIENT
        ),
        encoding='utf-8',
    )
    mocker.patch.object(build_browser_bundle, 'LOCK_FILE', lock)

    with pytest.raises(ValueError, match=r'^httpx2: .*one py3-none-any wheel'):
        build_browser_bundle.download_client_wheels()


def stand_in_client_wheels(*, contents: dict[str, bytes]) -> tuple[PinnedWheel, ...]:
    """Describe stand-in client wheels whose bytes are ``contents`` (file name to bytes).

    Returns:
        The wheels, each pinned to its content's hash.
    """
    return tuple(
        PinnedWheel(
            name=file_name.partition('-')[0],
            version='1.0',
            file_name=file_name,
            url=f'https://files.example.com/{file_name}',
            sha256=hashlib.sha256(content).hexdigest(),
        )
        for file_name, content in contents.items()
    )


CLIENT_WHEEL_CONTENTS = {
    'httpx2-1.0-py3-none-any.whl': b'httpx2 wheel bytes',
    'idna-1.0-py3-none-any.whl': b'idna wheel bytes',
}


class TestTheClientWheelsAreFetchedWhenTheBundleIsBuilt:
    """The build fetches each wheel once, checks it against uv.lock's hash, and keeps it."""

    def test_each_wheel_is_fetched_checked_and_kept(self, tmp_path):
        requested: list[str] = []

        def answer(request: httpx2.Request) -> httpx2.Response:
            requested.append(str(request.url))
            return httpx2.Response(200, content=CLIENT_WHEEL_CONTENTS[request.url.path[1:]])

        paths = build_browser_bundle.fetched_pinned_wheels(
            wheels=stand_in_client_wheels(contents=CLIENT_WHEEL_CONTENTS),
            cache_directory=tmp_path / 'cache',
            source='uv.lock',
            transport=httpx2.MockTransport(answer),
        )

        assert [path.read_bytes() for path in paths] == list(CLIENT_WHEEL_CONTENTS.values())
        assert [path.name for path in paths] == list(CLIENT_WHEEL_CONTENTS)
        assert requested == [f'https://files.example.com/{name}' for name in CLIENT_WHEEL_CONTENTS]

    def test_a_kept_wheel_is_not_fetched_again(self, tmp_path):
        cache = tmp_path / 'cache'
        cache.mkdir()
        for file_name, content in CLIENT_WHEEL_CONTENTS.items():
            (cache / file_name).write_bytes(content)

        def refuse(request: httpx2.Request) -> httpx2.Response:
            message = f'asked for a kept wheel: {request.url}'
            raise AssertionError(message)

        paths = build_browser_bundle.fetched_pinned_wheels(
            wheels=stand_in_client_wheels(contents=CLIENT_WHEEL_CONTENTS),
            cache_directory=cache,
            source='uv.lock',
            transport=httpx2.MockTransport(refuse),
        )

        assert [path.read_bytes() for path in paths] == list(CLIENT_WHEEL_CONTENTS.values())

    def test_a_wheel_whose_bytes_are_not_the_locked_ones_stops_the_build_and_is_not_kept(
        self, tmp_path
    ):
        cache = tmp_path / 'cache'
        (cache).mkdir()
        (cache / 'idna-1.0-py3-none-any.whl').write_bytes(b'a damaged kept copy')

        def answer(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(
                200, content=b'not the locked bytes ' + request.url.path.encode()
            )

        with pytest.raises(
            build_browser_bundle.WheelMismatchError, match=r'httpx2-1\.0-py3-none-any'
        ):
            build_browser_bundle.fetched_pinned_wheels(
                wheels=stand_in_client_wheels(contents=CLIENT_WHEEL_CONTENTS),
                cache_directory=cache,
                source='uv.lock',
                transport=httpx2.MockTransport(answer),
            )

        assert not (cache / 'httpx2-1.0-py3-none-any.whl').exists()

    def test_a_failed_answer_stops_the_build_naming_the_url(self, tmp_path):
        def answer(request: httpx2.Request) -> httpx2.Response:
            del request
            return httpx2.Response(404)

        with pytest.raises(
            build_browser_bundle.WheelMismatchError, match=r'404.*files\.example\.com'
        ):
            build_browser_bundle.fetched_pinned_wheels(
                wheels=stand_in_client_wheels(contents=CLIENT_WHEEL_CONTENTS),
                cache_directory=tmp_path / 'cache',
                source='uv.lock',
                transport=httpx2.MockTransport(answer),
            )


def test_the_page_loads_no_download_client_package():
    """Review I1 (the Ledger's ruling): nothing of the client is installed when the page loads.

    pyscript.toml's packages are installed before the game starts, from PyPI for a bare name;
    the client comes from the bundle's wheels only after the player presses Download.
    """
    packages = tomllib.loads(pyscript_config(wheel_name=WHEEL_NAME))['packages']
    named = {Requirement(package).name for package in packages if not package.startswith('./')}
    local = {
        package.rpartition('/')[2].partition('-')[0]
        for package in packages
        if package.startswith('./')
    }

    assert not named & set(FONT_DOWNLOAD_CLIENT)
    assert not local & {name.replace('-', '_') for name in FONT_DOWNLOAD_CLIENT}


def stand_in_fetched_files(
    *, directory: Path, client_wheels: Sequence[Path] = ()
) -> build_browser_bundle.FetchedFiles:
    """Return stand-in fetched files: the given client wheels, a start wheel, PyScript and Pyodide.

    Returns:
        The files.
    """
    start_wheel = directory / 'tomlkit-1.0-py3-none-any.whl'
    start_wheel.write_bytes(b'stand-in tomlkit')
    package_folder = directory / 'stand-in-pyodide-packages'
    package_folder.mkdir(exist_ok=True)
    for name in build_browser_bundle.PYODIDE_PACKAGE_FILES:
        (package_folder / name).write_bytes(f'stand-in {name}'.encode())
    return build_browser_bundle.FetchedFiles(
        download_client_wheel_paths=tuple(client_wheels),
        start_wheel_paths=(start_wheel,),
        pyscript_directory=stand_in_pyscript_directory(directory=directory),
        pyodide_package_paths=tuple(
            package_folder / name for name in build_browser_bundle.PYODIDE_PACKAGE_FILES
        ),
    )


def stand_in_pyscript_directory(*, directory: Path) -> Path:
    """Write a stand-in for PyScript's fetched folder: every pinned file, with other bytes.

    Returns:
        The folder.
    """
    folder = directory / 'stand-in-pyscript'
    folder.mkdir(exist_ok=True)
    for name in build_browser_bundle.PYSCRIPT_FILES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(f'stand-in {name}'.encode())
    return folder


PYSCRIPT_CONTENTS = {
    'core.js': b'core',
    'core.css': b'css',
    'chunk-AbC.js': b'chunk',
    'pyodide/pyodide.mjs': b'pyodide',
}
PYSCRIPT_PINS = {
    name: hashlib.sha256(content).hexdigest() for name, content in PYSCRIPT_CONTENTS.items()
}


def pyscript_offline_zip(*, contents: dict[str, bytes]) -> bytes:
    """Return a stand-in for the release's offline zip, its files under offline/pyscript/.

    Returns:
        The zip's bytes.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('offline/index.html', b'<html>')
        for name, content in contents.items():
            archive.writestr(build_browser_bundle.PYSCRIPT_OFFLINE_FOLDER + name, content)
    return buffer.getvalue()


class TestPyScriptIsFetchedWhenTheBundleIsBuilt:
    """PyScript's files come from the release's offline zip, each checked against its pin."""

    def fetch(self, *, cache: Path, answer, files=None) -> Path:
        return build_browser_bundle.fetched_pyscript_files(
            files=PYSCRIPT_PINS if files is None else files,
            cache_directory=cache,
            transport=httpx2.MockTransport(answer),
        )

    def test_the_pinned_files_are_fetched_checked_and_kept(self, tmp_path):
        requested: list[str] = []

        def answer(request: httpx2.Request) -> httpx2.Response:
            requested.append(str(request.url))
            return httpx2.Response(200, content=pyscript_offline_zip(contents=PYSCRIPT_CONTENTS))

        folder = self.fetch(cache=tmp_path / 'cache', answer=answer)

        assert {
            path.relative_to(folder).as_posix(): path.read_bytes()
            for path in folder.rglob('*')
            if path.is_file()
        } == PYSCRIPT_CONTENTS
        assert requested == [build_browser_bundle.PYSCRIPT_OFFLINE_URL]

    def test_the_pinned_release_is_the_one_the_url_names(self):
        assert build_browser_bundle.PYSCRIPT_OFFLINE_URL.endswith(
            f'/{PYSCRIPT_RELEASE}/offline_{PYSCRIPT_RELEASE}.zip'
        )
        assert {'core.js', 'core.css'} <= set(build_browser_bundle.PYSCRIPT_FILES)
        assert {
            'pyodide/pyodide.mjs',
            'pyodide/pyodide.asm.mjs',
            'pyodide/pyodide.asm.wasm',
            'pyodide/pyodide-lock.json',
            'pyodide/python_stdlib.zip',
        } <= set(build_browser_bundle.PYSCRIPT_FILES)
        assert all(
            re.fullmatch(r'[0-9a-f]{64}', sha256)
            for sha256 in build_browser_bundle.PYSCRIPT_FILES.values()
        )

    def test_kept_files_are_not_fetched_again(self, tmp_path):
        def answer(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=pyscript_offline_zip(contents=PYSCRIPT_CONTENTS))

        self.fetch(cache=tmp_path / 'cache', answer=answer)

        def refuse(request: httpx2.Request) -> httpx2.Response:
            message = f'asked for kept files: {request.url}'
            raise AssertionError(message)

        folder = self.fetch(cache=tmp_path / 'cache', answer=refuse)

        assert (folder / 'core.js').read_bytes() == b'core'

    def test_a_wrong_hash_is_refused_and_nothing_is_kept(self, tmp_path):
        """A file whose bytes are not the pinned ones stops the build, naming it."""
        tampered = {**PYSCRIPT_CONTENTS, 'core.js': b'tampered core'}

        def answer(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=pyscript_offline_zip(contents=tampered))

        cache = tmp_path / 'cache'
        with pytest.raises(build_browser_bundle.PyScriptMismatchError, match=r'core\.js.*pinned'):
            self.fetch(cache=cache, answer=answer)

        assert not (cache / PYSCRIPT_RELEASE).exists()

    def test_a_damaged_kept_file_is_fetched_again(self, tmp_path):
        def answer(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=pyscript_offline_zip(contents=PYSCRIPT_CONTENTS))

        cache = tmp_path / 'cache'
        folder = self.fetch(cache=cache, answer=answer)
        (folder / 'core.css').write_bytes(b'damaged')

        folder = self.fetch(cache=cache, answer=answer)

        assert (folder / 'core.css').read_bytes() == b'css'

    def test_a_file_the_release_lacks_is_refused_naming_it(self, tmp_path):
        without = {name: PYSCRIPT_CONTENTS[name] for name in ('core.js', 'core.css')}
        without['pyodide/pyodide.mjs'] = PYSCRIPT_CONTENTS['pyodide/pyodide.mjs']

        def answer(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=pyscript_offline_zip(contents=without))

        with pytest.raises(build_browser_bundle.PyScriptMismatchError, match=r'chunk-AbC\.js'):
            self.fetch(cache=tmp_path / 'cache', answer=answer)

    def test_a_failed_answer_is_refused_naming_the_url(self, tmp_path):
        def answer(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(503)

        with pytest.raises(
            build_browser_bundle.PyScriptMismatchError, match=r'HTTP 503 from https'
        ):
            self.fetch(cache=tmp_path / 'cache', answer=answer)

    def test_an_answer_that_is_not_a_zip_is_refused(self, tmp_path):
        def answer(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=b'<html>a captive portal</html>')

        with pytest.raises(build_browser_bundle.PyScriptMismatchError, match='not a zip'):
            self.fetch(cache=tmp_path / 'cache', answer=answer)


# Every host a page used to load its runtime from, or falls back to for a package Pyodide's lock
# lacks: a page, and everything written beside it, names none of them (PR #436, jobs 9214 and
# 9217: a CDN's failure failed a PR that touched nothing in the browser)
OUTSIDE_RUNTIME_HOSTS = (
    'pyscript.net',
    'cdn.jsdelivr.net',
    'pypi.org',
    'files.pythonhosted.org',
)


def write_stand_in_bundle(*, game: str, tmp_path: Path, mocker) -> Path:
    """Write ``game``'s bundle, and the Pyodide beside it, from stand-in fetched files.

    Returns:
        The bundle's folder (the shared Pyodide is ``<it>/../pyodide``).
    """
    mocker.patch.object(build_browser_bundle, 'write_engine_archive', return_value=0)
    wheel_path = tmp_path / WHEEL_NAME
    wheel_path.write_bytes(b'')
    site = tmp_path / 'site'
    fetched = stand_in_fetched_files(directory=tmp_path)
    build_browser_bundle.write_pyodide(
        directory=build_browser_bundle.shared_pyodide_directory(bundle_directory=site),
        fetched=fetched,
    )
    build_browser_bundle.write_bundle(
        game=game,
        output_directory=site,
        wheel_path=wheel_path,
        fetched=fetched,
        arguments=[],
    )
    return site


class TestNoPageLoadsFromAnOutsideHost:
    """A page, and everything the builder writes beside it, names no outside runtime host.

    The defect class: a page whose load depends on a third-party host for a file the project
    could ship (PyScript's CDN, then Pyodide's), which fails a PR that touched nothing in the
    browser (PR #436, jobs 9214 and 9217). The cure: every page loads PyScript, Pyodide and its
    packages from its own folder, so the check holds for every game and every file written.
    """

    @pytest.mark.parametrize('host', OUTSIDE_RUNTIME_HOSTS)
    def test_the_page_template_names_no_outside_host(self, host):
        template = (build_browser_bundle.BROWSER_DIRECTORY / 'index.html').read_text(
            encoding='utf-8'
        )

        assert host not in template

    @pytest.mark.parametrize('game', sorted(GAMES))
    def test_a_games_bundle_names_no_outside_host_outside_the_runtime_files(
        self, game, tmp_path, mocker
    ):
        site = write_stand_in_bundle(game=game, tmp_path=tmp_path, mocker=mocker)

        page = (site / 'index.html').read_text(encoding='utf-8')
        assert 'href="pyscript/core.css"' in page
        assert 'src="pyscript/core.js"' in page
        checked = 0
        for path in site.rglob('*'):
            is_runtime = path.is_relative_to(site / 'pyscript')
            if path.is_file() and not is_runtime and path.suffix not in {'.whl', '.zip'}:
                text = path.read_text(encoding='utf-8')
                for host in OUTSIDE_RUNTIME_HOSTS:
                    assert host not in text, (host, path)
                checked += 1
        assert checked >= len(build_browser_bundle.BROWSER_MODULES)

    @pytest.mark.parametrize('game', sorted(GAMES))
    def test_a_games_pyscript_config_names_only_files_the_bundle_holds(
        self, game, tmp_path, mocker
    ):
        """Its interpreter is the shared Pyodide; each package is local or Pyodide's own."""
        site = write_stand_in_bundle(game=game, tmp_path=tmp_path, mocker=mocker)

        config = tomllib.loads((site / 'pyscript.toml').read_text(encoding='utf-8'))

        assert config['interpreter'] == '../pyodide/pyodide.mjs'
        assert (site / config['interpreter']).resolve() == (
            tmp_path / 'pyodide' / 'pyodide.mjs'
        ).resolve()
        assert (site / config['interpreter']).is_file()
        for package in config['packages']:
            if package.startswith('./'):
                assert (site / package).is_file(), package
            else:
                # Pyodide loads it from its lock, which lists it, from its own folder
                assert package in build_browser_bundle.PYODIDE_LOCKED_PACKAGES
                assert any(
                    path.name.lower().startswith(package)
                    for path in (tmp_path / 'pyodide').iterdir()
                ), package

    @pytest.mark.parametrize('game', sorted(GAMES))
    def test_a_games_bundle_holds_exactly_pyscripts_files_and_the_shared_pyodide_is_beside_it(
        self, game, tmp_path, mocker
    ):
        site = write_stand_in_bundle(game=game, tmp_path=tmp_path, mocker=mocker)

        pyscript_files = {
            path.relative_to(site / 'pyscript').as_posix()
            for path in (site / 'pyscript').rglob('*')
            if path.is_file()
        }
        pyodide_files = {
            path.relative_to(tmp_path / 'pyodide').as_posix()
            for path in (tmp_path / 'pyodide').rglob('*')
            if path.is_file()
        }
        assert pyscript_files == {*browser_runtime_pins.PYSCRIPT_OWN_FILES, 'LICENSE'}
        assert pyodide_files == {
            *browser_runtime_pins.PYODIDE_CORE_FILES,
            *build_browser_bundle.PYODIDE_PACKAGE_FILES,
            'LICENSE',
        }
        assert not (site / 'pyscript' / 'pyodide').exists()

    def test_the_licences_shipped_with_them_are_apache_2_and_mpl_2(self, tmp_path, mocker):
        site = write_stand_in_bundle(game='paddleslap', tmp_path=tmp_path, mocker=mocker)

        pyscript_licence = (site / 'pyscript' / 'LICENSE').read_text(encoding='utf-8')
        pyodide_licence = (tmp_path / 'pyodide' / 'LICENSE').read_text(encoding='utf-8')

        assert pyscript_licence.lstrip().startswith('Apache License\n')
        assert 'Version 2.0, January 2004' in pyscript_licence
        assert pyodide_licence.startswith('Mozilla Public License Version 2.0\n')
        assert '1. Definitions' in pyodide_licence
        # MPL-2.0's own text lists the GNU licences it is compatible with: not software that
        # ships. No bundled file is under one of them (the pins' licence note)
        assert 'Affero' in pyodide_licence


class TestEveryGameSharesOnePyodide:
    """A site holds one ``pyodide/`` that every game names; a lone bundle is built the same way."""

    def test_the_site_writes_pyodide_once_and_every_game_names_it(self, tmp_path, mocker):
        mocker.patch.object(build_browser_bundle, 'write_engine_archive', return_value=0)
        mocker.patch.object(build_browser_bundle, 'repository_commit', return_value='abc')
        wheel_path = tmp_path / WHEEL_NAME
        wheel_path.write_bytes(b'')
        site = tmp_path / 'site'

        build_browser_bundle.write_site(
            output_directory=site,
            wheel_path=wheel_path,
            fetched=stand_in_fetched_files(directory=tmp_path),
        )

        assert sorted(path.name for path in (site / 'pyodide').glob('pyodide*.mjs')) == [
            'pyodide.asm.mjs',
            'pyodide.mjs',
        ]
        assert not list(site.glob('*/pyscript/pyodide'))
        for game in GAMES:
            assert not list((site / game).rglob('*.wasm')), game
            config = tomllib.loads((site / game / 'pyscript.toml').read_text(encoding='utf-8'))
            assert config['interpreter'] == '../pyodide/pyodide.mjs'

    def test_a_lone_bundle_is_written_with_pyodide_beside_it_and_served_from_there(
        self, tmp_path, mocker
    ):
        """``nox -s browser -- <game>``: the page is at <parent>/<game>/, Pyodide beside it."""
        mocker.patch.object(build_browser_bundle, 'write_engine_archive', return_value=0)
        mocker.patch.object(
            build_browser_bundle,
            'fetch_bundle_files',
            return_value=stand_in_fetched_files(directory=tmp_path),
        )
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')
        served: list[tuple[Path, str]] = []
        mocker.patch.object(build_browser_bundle, 'bind_server', return_value=mocker.Mock())
        mocker.patch.object(
            build_browser_bundle,
            'serve',
            side_effect=lambda **arguments: served.append((
                arguments['directory'],
                arguments['page_path'],
            )),
        )
        output = tmp_path / 'build' / 'paddleslap'

        status = main([
            'paddleslap',
            '--wheel',
            str(wheel),
            '--output',
            str(output),
            '--serve',
            '--no-open',
        ])

        assert status == 0
        assert (tmp_path / 'build' / 'pyodide' / 'pyodide.mjs').is_file()
        assert (output / 'index.html').is_file()
        assert served == [(tmp_path / 'build', 'paddleslap/')]

    def test_serving_names_the_page_below_the_served_folder(self, mocker, capsys):
        server = mocker.MagicMock()
        server.server_address = ('127.0.0.1', 8123)
        server.__enter__.return_value = server
        opened = mocker.patch.object(build_browser_bundle.webbrowser, 'open')

        build_browser_bundle.serve(
            server=server, directory=Path('/served'), open_browser=True, page_path='paddleslap/'
        )

        opened.assert_called_once_with('http://127.0.0.1:8123/paddleslap/')
        assert 'http://127.0.0.1:8123/paddleslap/' in capsys.readouterr().out


class TestPyodideIsPinnedAndFetchedWhenTheBundleIsBuilt:
    """Pyodide's core comes with PyScript's zip; its packages are fetched one by one, checked."""

    def test_the_pins_are_well_formed_and_name_the_pinned_pyodide(self):
        for sha256 in (
            *build_browser_bundle.PYSCRIPT_FILES.values(),
            *build_browser_bundle.PYODIDE_PACKAGE_FILES.values(),
        ):
            assert re.fullmatch(r'[0-9a-f]{64}', sha256)
        assert browser_runtime_pins.PYODIDE_PACKAGE_URL.endswith(
            f'/v{browser_runtime_pins.PYODIDE_VERSION}/full/'
        )
        assert all(
            f'-cp{browser_runtime_pins.PYODIDE_VERSION.split(".")[0]}-' in name
            for name in build_browser_bundle.PYODIDE_PACKAGE_FILES
            if not name.endswith('-py3-none-any.whl')
        )

    def test_the_builder_uses_the_pins_file_not_a_copy(self):
        """CircleCI keys its cache on scripts/browser_runtime_pins.py: no pin may live elsewhere."""
        assert build_browser_bundle.PYSCRIPT_FILES is browser_runtime_pins.PYSCRIPT_FILES
        assert build_browser_bundle.PYODIDE_PACKAGE_FILES is (
            browser_runtime_pins.PYODIDE_PACKAGE_FILES
        )
        assert (
            build_browser_bundle.PYSCRIPT_OFFLINE_URL == browser_runtime_pins.PYSCRIPT_OFFLINE_URL
        )

    def test_every_package_the_page_installs_is_pinned(self):
        """Micropip installs the page's wheels; the locked packages and what pydantic needs too."""
        pinned = {
            name.partition('-')[0].lower() for name in build_browser_bundle.PYODIDE_PACKAGE_FILES
        }

        assert {'micropip', 'numpy', 'pydantic', 'pydantic_core'} <= pinned
        assert set(build_browser_bundle.PYODIDE_LOCKED_PACKAGES) <= pinned
        assert set(build_browser_bundle.PYODIDE_PACKAGES) == {
            *build_browser_bundle.PYODIDE_LOCKED_PACKAGES,
            *build_browser_bundle.START_WHEEL_PACKAGES,
        }

    def test_the_package_wheels_are_described_from_the_pins(self):
        wheels = build_browser_bundle.pyodide_package_wheels()

        assert [wheel.file_name for wheel in wheels] == list(
            build_browser_bundle.PYODIDE_PACKAGE_FILES
        )
        for wheel in wheels:
            assert wheel.url == browser_runtime_pins.PYODIDE_PACKAGE_URL + wheel.file_name
            assert wheel.sha256 == build_browser_bundle.PYODIDE_PACKAGE_FILES[wheel.file_name]

    def test_a_package_with_other_bytes_is_refused_and_not_kept(self, tmp_path):
        """The defect planted: a CDN that served other bytes for a pinned package."""
        wheels = build_browser_bundle.pyodide_package_wheels()
        requested: list[str] = []

        def answer(request: httpx2.Request) -> httpx2.Response:
            requested.append(str(request.url))
            return httpx2.Response(200, content=b'bytes the pin does not name')

        with pytest.raises(
            build_browser_bundle.WheelMismatchError, match=re.escape(wheels[0].file_name)
        ):
            build_browser_bundle.fetched_pinned_wheels(
                wheels=wheels,
                cache_directory=tmp_path / 'cache',
                source='scripts/browser_runtime_pins.py',
                transport=httpx2.MockTransport(answer),
            )

        assert requested == [wheels[0].url]
        assert not list((tmp_path / 'cache').iterdir())

    def test_a_kept_package_whose_bytes_changed_is_fetched_again(self, tmp_path):
        content = b'a pinned package'
        wheel = build_browser_bundle.PinnedWheel(
            name='numpy',
            version='1',
            file_name='numpy-1-py3-none-any.whl',
            url='https://files.example.com/numpy-1-py3-none-any.whl',
            sha256=hashlib.sha256(content).hexdigest(),
        )
        cache = tmp_path / 'cache'
        cache.mkdir()
        (cache / wheel.file_name).write_bytes(b'damaged')

        (path,) = build_browser_bundle.fetched_pinned_wheels(
            wheels=(wheel,),
            cache_directory=cache,
            source='scripts/browser_runtime_pins.py',
            transport=httpx2.MockTransport(lambda request: httpx2.Response(200, content=content)),
        )

        assert path.read_bytes() == content

    def test_the_start_wheels_are_uv_locks_own_wheels(self):
        wheels = build_browser_bundle.start_wheels()

        assert [wheel.name for wheel in wheels] == list(build_browser_bundle.START_WHEEL_PACKAGES)
        for wheel in wheels:
            (locked_wheel,) = locked_package(name=wheel.name)['wheels']
            assert wheel.version == locked_version(name=wheel.name)
            assert f'sha256:{wheel.sha256}' == locked_wheel['hash']

    def test_every_fetch_cache_is_under_the_one_folder_circleci_caches(self):
        for cache in (
            build_browser_bundle.PYSCRIPT_CACHE,
            build_browser_bundle.PYODIDE_PACKAGE_CACHE,
            build_browser_bundle.LOCKED_WHEEL_CACHE,
        ):
            assert cache.parent == build_browser_bundle.FETCH_CACHE

    def test_fetch_bundle_files_fetches_every_kind_of_file_into_its_cache(self, mocker):
        wheel_fetches = mocker.patch.object(
            build_browser_bundle,
            'fetched_pinned_wheels',
            side_effect=lambda **arguments: tuple(
                arguments['cache_directory'] / wheel.file_name for wheel in arguments['wheels']
            ),
        )
        pyscript_fetch = mocker.patch.object(
            build_browser_bundle, 'fetched_pyscript_files', return_value=Path('pyscript-files')
        )

        fetched = build_browser_bundle.fetch_bundle_files()

        pyscript_fetch.assert_called_once_with()
        assert fetched.pyscript_directory == Path('pyscript-files')
        assert [path.name for path in fetched.start_wheel_paths] == [
            wheel.file_name for wheel in build_browser_bundle.start_wheels()
        ]
        assert [path.parent for path in fetched.pyodide_package_paths] == [
            build_browser_bundle.PYODIDE_PACKAGE_CACHE
        ] * len(build_browser_bundle.PYODIDE_PACKAGE_FILES)
        assert wheel_fetches.call_count == 3


def test_the_bundle_carries_the_client_wheels_and_its_config_names_them(tmp_path, mocker):
    """The wheels go beside pygame-ce's in wheels/, and boot_config.json lists them in order."""
    mocker.patch.object(build_browser_bundle, 'write_engine_archive', return_value=0)
    wheel_path = tmp_path / WHEEL_NAME
    wheel_path.write_bytes(b'')
    client_wheels = []
    for file_name, content in CLIENT_WHEEL_CONTENTS.items():
        (tmp_path / file_name).write_bytes(content)
        client_wheels.append(tmp_path / file_name)

    build_browser_bundle.write_bundle(
        game='paddleslap',
        output_directory=tmp_path / 'site',
        wheel_path=wheel_path,
        fetched=stand_in_fetched_files(directory=tmp_path, client_wheels=client_wheels),
        arguments=[],
    )

    for file_name, content in CLIENT_WHEEL_CONTENTS.items():
        assert (tmp_path / 'site' / 'wheels' / file_name).read_bytes() == content
    config = json.loads((tmp_path / 'site' / 'boot_config.json').read_text(encoding='utf-8'))
    assert config['font_download_wheels'] == list(CLIENT_WHEEL_CONTENTS)


def top_level_imports(*, source: str) -> set[str]:
    """Return the top-level name of every absolute import in ``source``, function bodies included.

    Returns:
        The names (``import a.b`` and ``from a.b import c`` both name ``a``).
    """
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.partition('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.partition('.')[0])
    return names


TOMLKIT_WHEEL_NAME = 'tomlkit-0.15.3-py3-none-any.whl'


class TestGeneratedFiles:
    """pyscript.toml, boot_config.json and index.html."""

    def test_pyscript_config_loads_our_wheel_and_the_engine(self):
        config = tomllib.loads(
            pyscript_config(wheel_name=WHEEL_NAME, start_wheel_names=(TOMLKIT_WHEEL_NAME,))
        )

        # The page's own Pyodide, and every package local: tomlkit is not in Pyodide's lock, so
        # a bare name would send PyScript to PyPI
        assert config['interpreter'] == '../pyodide/pyodide.mjs'
        assert config['packages'] == [
            f'./wheels/{WHEEL_NAME}',
            'numpy',
            'pydantic',
            f'./wheels/{TOMLKIT_WHEEL_NAME}',
        ]
        assert config['files']['./glitchygames.zip'] == './*'
        assert config['files']['./boot_config.json'] == './boot_config.json'
        for module in (
            'browser_boot.py',
            'browser_page.py',
            'browser_tasks.py',
            'browser_storage.py',
            'browser_clipboard.py',
            'browser_user_files.py',
            'browser_font_client.py',
        ):
            assert config['files'][f'./{module}'] == f'./{module}'

    def test_a_member_games_package_is_its_own_archive(self):
        """Mr. Muncher's bundle ships mr_muncher.zip beside the engine's archive."""
        config = pyscript_config(wheel_name=WHEEL_NAME, member_packages=('mr_muncher',))

        assert '"./glitchygames.zip" = "./*"' in config
        assert '"./mr_muncher.zip" = "./*"' in config
        assert (
            './mr_muncher.zip' not in tomllib.loads(pyscript_config(wheel_name=WHEEL_NAME))['files']
        )

    def test_a_games_browser_modules_are_served_beside_the_engines(self):
        """A game's own page modules are listed next to the engine's BROWSER_MODULES."""
        files = tomllib.loads(
            pyscript_config(wheel_name=WHEEL_NAME, browser_modules=('masterhub_bridge.py',))
        )['files']

        assert files['./masterhub_bridge.py'] == './masterhub_bridge.py'
        assert './browser_storage.py' in files  # the engine's own page modules are still there
        assert (
            './masterhub_bridge.py'
            not in tomllib.loads(pyscript_config(wheel_name=WHEEL_NAME))['files']
        )  # a bundle that names none does not list it

    @pytest.mark.parametrize('game', sorted(GAMES))
    def test_every_page_module_a_bundle_imports_is_in_that_bundle(self, game: str):
        """Each browser/ module a shipped page file imports ships in the same game's bundle.

        A page module missing from BROWSER_MODULES (or a game's browser_modules) is a
        ModuleNotFoundError on the page only. The one optional import is browser_boot.py's of
        the MasterHUB bridge, which it catches and skips in bundles without the bridge.
        """
        shipped = {
            'boot.py',
            *build_browser_bundle.BROWSER_MODULES,
            *GAMES[game].browser_modules,
        }
        page_module_names = {
            path.stem for path in build_browser_bundle.BROWSER_DIRECTORY.glob('*.py')
        }
        optional_imports = {('browser_boot.py', 'masterhub_bridge')}
        missing = sorted(
            f'{file_name} imports {imported}'
            for file_name in shipped
            for imported in top_level_imports(
                source=(build_browser_bundle.BROWSER_DIRECTORY / file_name).read_text()
            )
            if imported in page_module_names
            and f'{imported}.py' not in shipped
            and (file_name, imported) not in optional_imports
        )

        assert missing == []

    def test_only_bitmappy_names_a_browser_module(self):
        """The MasterHUB bridge ships only in bitmappy's bundle; no other game names one."""
        assert GAMES['bitmappy'].browser_modules == ('masterhub_bridge.py',)
        assert [name for name, game in GAMES.items() if game.browser_modules] == ['bitmappy']

    def test_the_engine_archive_holds_no_examples(self):
        """The engine's examples package is gone: no game, demo or sound is under examples/."""
        files = bundled_package_files(package_directory=PACKAGE_DIRECTORY)

        assert not any(path.parts[0] == 'examples' for path in files)

    def test_only_member_games_name_member_packages(self):
        assert GAMES['mr-muncher'].member_packages == ('mr_muncher',)
        assert GAMES['clockwork-keep'].member_packages == ('clockwork_keep',)
        assert GAMES['paddleslap'].member_packages == ('paddleslap',)
        assert GAMES['drawing-fire'].member_packages == ('drawing_fire',)
        assert GAMES['zombies-aint-my-neighbors'].member_packages == ('zombies_aint_my_neighbors',)
        assert GAMES['bitmappy'].member_packages == ('bitmappy',)
        assert [name for name, game in GAMES.items() if game.member_packages] == [
            'paddleslap',
            'brave-adventurer',
            'clockwork-keep',
            'mr-muncher',
            'drawing-fire',
            'zombies-aint-my-neighbors',
            'bitmappy',
        ]

    def test_brave_adventurer_starts_its_title_screen_with_both_games(self):
        """One page for both games: the launcher's title screen, and all four packages."""
        brave_adventurer = GAMES['brave-adventurer']

        assert (brave_adventurer.module, brave_adventurer.scene_class) == (
            'brave_adventurer_modes.title',
            'TitleScene',
        )
        assert brave_adventurer.member_packages == (
            'brave_adventurer_core',
            'brave_adventurer',
            'brave_adventurer_papyrus',
            'brave_adventurer_modes',
        )
        (member,) = [
            member
            for member in workspace_members(project_root=REPOSITORY_DIRECTORY)
            if member.distribution == 'brave-adventurer'
        ]
        assert set(brave_adventurer.member_packages) == set(member.import_packages)

    def test_a_game_depending_on_a_member_ships_both_archives(self, tmp_path, monkeypatch):
        """A game needing a shared core lists both archives, the one depended on first."""
        member_packages = ('brave_adventurer_core', 'brave_adventurer_papyrus')
        config_text = pyscript_config(wheel_name=WHEEL_NAME, member_packages=member_packages)
        archive_lines = [
            line.split(' = ')[0].strip('"') for line in config_text.splitlines() if '.zip' in line
        ]

        assert archive_lines == [
            './glitchygames.zip',
            './brave_adventurer_core.zip',
            './brave_adventurer_papyrus.zip',
        ]

        written_packages = []

        def record_archive(*, package_directory, archive_path, **_ignored):
            written_packages.append(archive_path.name)
            return 0

        game = dataclasses.replace(GAMES['mr-muncher'], member_packages=member_packages)
        monkeypatch.setitem(GAMES, 'two-archive-game', game)
        monkeypatch.setattr(build_browser_bundle, 'write_engine_archive', record_archive)
        monkeypatch.setattr(
            build_browser_bundle,
            'member_package_directory',
            lambda *, import_package: tmp_path / import_package,
        )
        wheel_path = tmp_path / WHEEL_NAME
        wheel_path.write_bytes(b'')
        build_browser_bundle.write_bundle(
            game='two-archive-game',
            output_directory=tmp_path / 'site',
            wheel_path=wheel_path,
            fetched=stand_in_fetched_files(directory=tmp_path),
            arguments=[],
        )

        assert written_packages == [
            'glitchygames.zip',
            'brave_adventurer_core.zip',
            'brave_adventurer_papyrus.zip',
        ]

    def test_a_member_package_no_member_holds_is_refused_by_name(self, tmp_path, mocker):
        """A game naming a member package the workspace lacks fails, naming it (#224 item 37)."""
        game = dataclasses.replace(GAMES['mr-muncher'], member_packages=('no_such_package',))
        mocker.patch.dict(GAMES, {'missing-package-game': game})
        mocker.patch.object(build_browser_bundle, 'write_engine_archive', return_value=0)
        wheel_path = tmp_path / WHEEL_NAME
        wheel_path.write_bytes(b'')

        with pytest.raises(
            LookupError, match=r'^No workspace member holds the package no_such_package$'
        ):
            build_browser_bundle.write_bundle(
                game='missing-package-game',
                output_directory=tmp_path / 'site',
                wheel_path=wheel_path,
                fetched=stand_in_fetched_files(directory=tmp_path),
                arguments=[],
            )

    def test_the_bundle_report_counts_every_archives_files(self, tmp_path, mocker, capsys):
        """The engine's files and each member package's are counted, each archive named."""
        file_counts = {
            'glitchygames.zip': 100,
            'brave_adventurer_core.zip': 7,
            'brave_adventurer_papyrus.zip': 5,
        }

        def counted_archive(*, archive_path: Path, **_ignored: object) -> int:
            return file_counts[archive_path.name]

        game = dataclasses.replace(
            GAMES['mr-muncher'],
            member_packages=('brave_adventurer_core', 'brave_adventurer_papyrus'),
        )
        mocker.patch.dict(GAMES, {'two-archive-game': game})
        mocker.patch.object(build_browser_bundle, 'write_engine_archive', counted_archive)
        mocker.patch.object(
            build_browser_bundle,
            'member_package_directory',
            side_effect=lambda *, import_package: tmp_path / import_package,
        )
        wheel_path = tmp_path / WHEEL_NAME
        wheel_path.write_bytes(b'')

        build_browser_bundle.write_bundle(
            game='two-archive-game',
            output_directory=tmp_path / 'site',
            wheel_path=wheel_path,
            fetched=stand_in_fetched_files(directory=tmp_path),
            arguments=[],
        )

        assert capsys.readouterr().out == (
            f'{tmp_path / "site"}: Mr. Muncher, 112 files (glitchygames 100, '
            f'brave_adventurer_core 7, brave_adventurer_papyrus 5), {WHEEL_NAME}\n'
        )

    def test_boot_config_names_the_game_and_its_arguments(self):
        assert boot_config(
            game='mr-muncher',
            arguments=['--target-fps', '30'],
            font_download_wheels=('httpx2-1.0-py3-none-any.whl',),
        ) == {
            'game': 'mr-muncher',
            'module': 'mr_muncher.game',
            'scene_class': 'MrMuncherScene',
            'title': 'Mr. Muncher',
            'arguments': ['--target-fps', '30'],
            'touch_controls': touch_controls_config(layout=TOUCH_LAYOUTS['mr-muncher']),
            'font_download_wheels': ['httpx2-1.0-py3-none-any.whl'],
        }

    def test_render_page_fills_the_title(self):
        page = render_page(template='<title>$title</title>', game='paddleslap')

        assert page == '<title>Paddle Slap</title>'

    def test_every_game_module_has_its_scene_class(self):
        """The table names real modules and classes (what boot.py imports in the browser).

        Its games are the workspace's, by distribution: every games-layer member and Bitmappy
        (the demos layer has no browser build: decision 6,
        plans/2026-10-26-workspace-packages-3-demos.md), and every games-layer member but
        Drawing Fire has a touch layout (tests/test_browser_touch_controls.py
        ``GAMES_WITHOUT_TOUCH_CONTROLS``).
        """
        games = {
            member.distribution
            for member in members_in_layer(project_root=REPOSITORY_DIRECTORY, layer='games')
        }

        assert games
        assert set(GAMES) == games | {'bitmappy'}
        assert set(TOUCH_LAYOUTS) == games - {'drawing-fire'}
        for specification in GAMES.values():
            module = __import__(specification.module, fromlist=[specification.scene_class])
            assert hasattr(module, specification.scene_class)


class TestReusableWheel:
    """When the submodule's built wheel is reused instead of rebuilt."""

    @staticmethod
    def write_build(directory: Path, **info_overrides: object) -> Path:
        """Write a wheel and its build-info.json into ``directory``.

        Returns:
            The wheel's path.

        """
        directory.mkdir(parents=True, exist_ok=True)
        wheel = directory / WHEEL_NAME
        wheel.write_bytes(b'wheel')
        info: dict[str, object] = {
            'wheel': WHEEL_NAME,
            'source_commit': COMMIT,
            'uncommitted_tracked_changes': 0,
        }
        info.update(info_overrides)
        (directory / 'build-info.json').write_text(json.dumps(info))
        return wheel

    def test_a_clean_build_of_this_commit_is_reused(self, tmp_path):
        wheel = self.write_build(tmp_path)

        assert reusable_wheel(wheel_directory=tmp_path, commit=COMMIT) == wheel

    def test_no_build_info_means_no_wheel(self, tmp_path):
        assert reusable_wheel(wheel_directory=tmp_path, commit=COMMIT) is None

    def test_another_commits_build_is_not_reused(self, tmp_path):
        self.write_build(tmp_path, source_commit='b' * 40)

        assert reusable_wheel(wheel_directory=tmp_path, commit=COMMIT) is None

    def test_a_build_with_uncommitted_changes_is_not_reused(self, tmp_path):
        self.write_build(tmp_path, uncommitted_tracked_changes=2)

        assert reusable_wheel(wheel_directory=tmp_path, commit=COMMIT) is None

    def test_a_missing_wheel_file_is_not_reused(self, tmp_path):
        self.write_build(tmp_path).unlink()

        assert reusable_wheel(wheel_directory=tmp_path, commit=COMMIT) is None


class TestMain:
    """The command line, end to end (no serving)."""

    @pytest.fixture(autouse=True)
    def client_wheels_fetched_offline(self, tmp_path, mocker) -> list[Path]:
        """Answer the build's fetch of the client wheels with stand-in files (no network).

        Returns:
            The stand-in wheels' paths.
        """
        folder = tmp_path / 'client-wheels'
        folder.mkdir()
        paths = []
        for file_name, content in CLIENT_WHEEL_CONTENTS.items():
            (folder / file_name).write_bytes(content)
            paths.append(folder / file_name)
        mocker.patch.object(
            build_browser_bundle,
            'fetch_bundle_files',
            return_value=stand_in_fetched_files(directory=tmp_path, client_wheels=paths),
        )
        return paths

    def test_main_writes_the_bundle_with_a_given_wheel(self, tmp_path):
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')
        output = tmp_path / 'site'

        status = main(['paddleslap', '--wheel', str(wheel), '--output', str(output), '--', '-x'])

        assert status == 0
        assert sorted(path.name for path in output.iterdir()) == [
            'boot.py',
            'boot_config.json',
            'browser_boot.py',
            'browser_clipboard.py',
            'browser_font_client.py',
            'browser_page.py',
            'browser_storage.py',
            'browser_tasks.py',
            'browser_user_files.py',
            'glitchygames.zip',
            'index.html',
            'paddleslap.zip',
            'pyscript',
            'pyscript.toml',
            'touch_controls.js',
            'wheels',
        ]
        assert (output / 'wheels' / WHEEL_NAME).read_bytes() == b'wheel'
        assert sorted(path.name for path in (output / 'wheels').iterdir()) == sorted([
            WHEEL_NAME,
            *CLIENT_WHEEL_CONTENTS,
            'tomlkit-1.0-py3-none-any.whl',
        ])
        assert json.loads((output / 'boot_config.json').read_text())['arguments'] == ['-x']
        page = (output / 'index.html').read_text()
        assert '<title>Paddle Slap</title>' in page
        # The tab icon is inline: the page asks for no /favicon.ico, which the bundle lacks
        assert TAB_ICON_LINK in page
        assert '$' not in TAB_ICON_LINK
        with zipfile.ZipFile(output / 'glitchygames.zip') as archive:
            names = set(archive.namelist())
        assert 'glitchygames/host.py' in names
        assert not any(name.startswith('glitchygames/api/') for name in names)

    def test_all_writes_every_game_and_a_page_linking_them(self, tmp_path):
        """The site published with the docs (play/): one bundle per game, and an index."""
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')
        output = tmp_path / 'site'

        status = main(['all', '--wheel', str(wheel), '--output', str(output)])

        assert status == 0
        assert sorted(path.name for path in output.iterdir()) == sorted([
            *GAMES,
            'index.html',
            'pyodide',
            build_browser_bundle.SITE_STAMP_NAME,
        ])
        index = (output / 'index.html').read_text()
        assert TAB_ICON_LINK in index
        for game, specification in GAMES.items():
            assert (output / game / 'index.html').is_file()
            # The page escapes each title (Zombies Ain't My Neighbors holds an apostrophe)
            assert f'<a href="{game}/">{html.escape(specification.title)}</a>' in index

    def test_the_index_lists_the_games_then_the_tools_each_sorted_by_title(self):
        """Games first, then Tools (Bitmappy); each section's links in alphabetical order.

        The owner (2026-10-28): sort them alphabetically, and put Bitmappy below in its own
        "Tools" section.
        """
        page = build_browser_bundle.site_index_page()
        games_heading = page.index('<h2>Games</h2>')
        tools_heading = page.index('<h2>Tools</h2>')
        links = re.findall(r'<a href="([^"]+)/">([^<]+)</a>', page)
        listed = [(game, title) for game, title in links if game in GAMES]
        games = [title for game, title in listed if GAMES[game].section == 'Games']
        tools = [title for game, title in listed if GAMES[game].section == 'Tools']

        assert games_heading < tools_heading
        assert games == sorted(games, key=str.casefold)
        assert tools == ['Bitmappy']
        assert page.index('>Bitmappy</a>') > tools_heading
        assert all(page.index(f'>{title}</a>') < tools_heading for title in games)

    def test_the_index_has_the_docs_header_bar(self):
        """An indigo header bar like the docs', linking back to them."""
        page = build_browser_bundle.site_index_page()
        light, _dark = DOCS_COLOR_SCHEMES

        assert f'--page-header-background: {light.header_background};' in page
        assert '<header><a href="../">GlitchyGames</a></header>' in page

    def test_the_index_links_the_docs_by_their_address_wherever_it_is_served(self):
        """The documentation link is the docs' site_url, not ../ (the website's home page).

        The index is served under the docs as play/ and on play.glitchy.games as /games/,
        where ../ is the website's home page, not the documentation. The address is
        zensical.yml's site_url.
        """
        page = build_browser_bundle.site_index_page()
        configuration = (REPOSITORY_DIRECTORY / 'zensical.yml').read_text(encoding='utf-8')
        site_url = re.search(r'^site_url: (\S+)$', configuration, flags=re.MULTILINE)

        assert site_url is not None
        assert site_url[1] == build_browser_bundle.DOCS_SITE_URL
        assert f'<a href="{site_url[1]}">GlitchyGames documentation</a>' in page
        assert '<a href="../">GlitchyGames documentation</a>' not in page

    def test_all_takes_no_game_arguments(self, tmp_path, capsys):
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')

        with pytest.raises(SystemExit) as exit_info:
            main(['all', '--wheel', str(wheel), '--output', str(tmp_path / 'site'), '--', '-x'])

        assert exit_info.value.code == 2
        assert 'a game command line needs one game' in capsys.readouterr().err

    def test_only_the_bitmappy_bundle_holds_the_editor(self, tmp_path):
        """Bitmappy's bundle ships its package as bitmappy.zip; no engine archive holds it."""
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')

        engine_archives = {}
        for game in ('bitmappy', 'paddleslap'):
            main([game, '--wheel', str(wheel), '--output', str(tmp_path / game)])
            with zipfile.ZipFile(tmp_path / game / 'glitchygames.zip') as archive:
                engine_archives[game] = set(archive.namelist())
        with zipfile.ZipFile(tmp_path / 'bitmappy' / 'bitmappy.zip') as archive:
            bitmappy_names = set(archive.namelist())

        assert 'bitmappy/editor.py' in bitmappy_names
        assert not (tmp_path / 'paddleslap' / 'bitmappy.zip').exists()
        for engine_names in engine_archives.values():
            assert not any(
                name.startswith(('bitmappy/', 'glitchygames/bitmappy/')) for name in engine_names
            )
        assert not any(name.startswith('glitchygames/api/') for name in engine_archives['bitmappy'])

    def test_a_member_games_bundle_holds_its_package_apart_from_the_engine(self, tmp_path):
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')

        main(['mr-muncher', '--wheel', str(wheel), '--output', str(tmp_path / 'muncher')])

        with zipfile.ZipFile(tmp_path / 'muncher' / 'mr_muncher.zip') as archive:
            member_names = set(archive.namelist())
        with zipfile.ZipFile(tmp_path / 'muncher' / 'glitchygames.zip') as archive:
            engine_names = set(archive.namelist())
        assert 'mr_muncher/game.py' in member_names
        assert not any(name.startswith('glitchygames/') for name in member_names)
        assert not any(name.startswith('mr_muncher/') for name in engine_names)
        assert '"./mr_muncher.zip" = "./*"' in (tmp_path / 'muncher' / 'pyscript.toml').read_text()

    def test_bitmappys_bundle_ships_the_engine_and_its_app_package(self, tmp_path):
        """Bitmappy is a member of the apps layer: it ships glitchygames.zip and bitmappy.zip."""
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')

        main(['bitmappy', '--wheel', str(wheel), '--output', str(tmp_path / 'bitmappy')])

        assert sorted(path.name for path in (tmp_path / 'bitmappy').glob('*.zip')) == [
            'bitmappy.zip',
            'glitchygames.zip',
        ]
        assert '"./bitmappy.zip" = "./*"' in (tmp_path / 'bitmappy' / 'pyscript.toml').read_text()

    def test_drawing_fires_bundle_ships_its_sprite_in_its_package(self, tmp_path):
        """The soldier sprite is package data: it ships in drawing_fire.zip, not the engine's."""
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')

        main(['drawing-fire', '--wheel', str(wheel), '--output', str(tmp_path / 'fire')])

        with zipfile.ZipFile(tmp_path / 'fire' / 'drawing_fire.zip') as archive:
            member_names = set(archive.namelist())
        assert {'drawing_fire/game.py', 'drawing_fire/sprites/soldier.toml'} <= member_names
        assert '"./drawing_fire.zip" = "./*"' in (tmp_path / 'fire' / 'pyscript.toml').read_text()

    def test_paddleslaps_bundle_ships_its_demo_in_its_package(self, tmp_path):
        """The attract-mode demo is package data: it ships in paddleslap.zip, not the engine's."""
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')

        main(['paddleslap', '--wheel', str(wheel), '--output', str(tmp_path / 'slap')])

        with zipfile.ZipFile(tmp_path / 'slap' / 'paddleslap.zip') as archive:
            member_names = set(archive.namelist())
        assert {'paddleslap/__init__.py', 'paddleslap/demos/rally.jsonl.gz'} <= member_names
        assert '"./paddleslap.zip" = "./*"' in (tmp_path / 'slap' / 'pyscript.toml').read_text()

    def test_main_replaces_an_earlier_bundle(self, tmp_path):
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')
        output = tmp_path / 'site'
        output.mkdir()
        (output / 'stale.txt').write_text('old')

        main(['paddleslap', '--wheel', str(wheel), '--output', str(output)])

        assert not (output / 'stale.txt').exists()

    def test_main_reuses_the_submodules_wheel(self, tmp_path, mocker):
        """Without --wheel, a clean build of the submodule's commit is used, not rebuilt."""
        wheel_directory = tmp_path / 'pygame-ce' / 'dist-pyodide'
        wheel = TestReusableWheel.write_build(wheel_directory)
        (tmp_path / 'pygame-ce' / '.git').write_text('gitdir: elsewhere\n')  # checked out
        mocker.patch.object(build_browser_bundle, 'PYGAME_CE_DIRECTORY', tmp_path / 'pygame-ce')
        mocker.patch.object(build_browser_bundle, 'submodule_commit', return_value=COMMIT)
        build_wheel = mocker.patch.object(build_browser_bundle, 'build_wheel')

        main(['paddleslap', '--output', str(tmp_path / 'site')])

        build_wheel.assert_not_called()
        assert (tmp_path / 'site' / 'wheels' / wheel.name).is_file()


def test_the_server_sends_python_as_text_and_never_caches(tmp_path):
    """The local server gives Pyodide the MIME types it needs and turns caching off."""
    # Bytes, not text: write_text would write Windows line endings there
    (tmp_path / 'boot.py').write_bytes(b'print(1)\n')
    handler = functools.partial(BundleRequestHandler, directory=str(tmp_path))
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/boot.py') as response:
                content_type = response.headers['Content-Type']
                cache_control = response.headers['Cache-Control']
                body = response.read()
        finally:
            server.shutdown()

    assert content_type == 'text/plain'
    assert cache_control == 'no-store'
    assert body == b'print(1)\n'


def occupied_port() -> socket.socket:
    """Bind and listen on a free localhost port, holding it.

    Returns:
        The listening socket (close it when done).

    """
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(('127.0.0.1', 0))
    holder.listen()
    return holder


def site_index() -> str:
    """The play/ index page."""
    return build_browser_bundle.site_index_page()


def game_page() -> str:
    """A game's page, rendered from the real template (browser/index.html)."""
    template = (build_browser_bundle.BROWSER_DIRECTORY / 'index.html').read_text(encoding='utf-8')
    return render_page(template=template, game='paddleslap')


# Each page of ours, with the docs site's root relative to it (play/ and play/<game>/)
OUR_PAGES = [
    pytest.param(site_index, '../', id='play-index'),
    pytest.param(game_page, '../../', id='game-page'),
]


@pytest.mark.parametrize(('page_maker', '_docs_root'), OUR_PAGES)
def test_our_pages_wear_the_docs_colors_not_black(page_maker, _docs_root):
    """The play/ index and each game's page have the docs site's light and dark colors.

    The owner (2026-11-13): make the play/ page use the same color scheme as the docs pages,
    not black, and then the canvas around the games too. Light by default, dark when the
    reader's system asks for it.
    """
    page = page_maker()
    light, dark = DOCS_COLOR_SCHEMES

    assert 'background: #000' not in page
    # Once each: a template comment naming a placeholder must not get the block filled in too
    assert page.count(build_browser_bundle.docs_color_styles().rstrip()) == 1
    light_rule = page.index(f':root[data-md-color-scheme={light.scheme}]')
    dark_media = page.index('@media (prefers-color-scheme: dark)')
    dark_rule = page.index(f':root[data-md-color-scheme={dark.scheme}]')
    for colors, rule_start in ((light, light_rule), (dark, dark_rule)):
        rule = page[rule_start : page.index('}', rule_start)]
        assert f'--page-background: {colors.background};' in rule
        assert f'--page-text: {colors.text};' in rule
        assert f'--page-link: {colors.link};' in rule
    # With no saved choice the system's dark setting picks the dark colors
    media_rule = page[dark_media : page.index('}', page.index('{', dark_media) + 1)]
    assert f'--page-background: {dark.background};' in media_rule
    assert 'background: var(--page-background)' in page
    assert 'color: var(--page-text)' in page


@pytest.mark.parametrize(('page_maker', 'docs_root'), OUR_PAGES)
def test_our_pages_follow_the_scheme_the_reader_picked_in_the_docs(page_maker, docs_root):
    """A reader who toggled the docs to light or dark sees the same scheme on our pages.

    Material keeps the choice in localStorage under its scope's path (the docs site's root) plus
    ".__palette", as {"index": ..., "color": {"scheme": ...}}; the page reads that key and sets
    the same attribute Material's pages carry, before the body is drawn.
    """
    page = page_maker()

    assert page.count(build_browser_bundle.saved_scheme_script(docs_root=docs_root).strip()) == 1
    assert "setAttribute('data-md-color-scheme', saved.color.scheme)" in page
    # Reading storage can throw (private windows, blocked storage): the page still renders
    assert 'try {' in page
    assert page.index('<script>') < page.index('<body>')


class TestServerPort:
    """A taken default port falls back to the next free one; an asked-for port does not."""

    def test_a_taken_default_port_falls_back_to_a_later_one(self, tmp_path, mocker):
        holder = occupied_port()
        taken = holder.getsockname()[1]
        mocker.patch.object(build_browser_bundle, 'DEFAULT_PORT', taken)
        try:
            server = bind_server(directory=tmp_path, port=None)
            try:
                assert server.server_address[1] > taken
            finally:
                server.server_close()
        finally:
            holder.close()

    def test_a_taken_port_asked_for_is_an_error(self, tmp_path):
        holder = occupied_port()
        taken = holder.getsockname()[1]
        try:
            with pytest.raises(PortUnavailableError, match=f'port {taken} is in use'):
                bind_server(directory=tmp_path, port=taken)
        finally:
            holder.close()

    def test_every_default_port_taken_is_an_error(self, tmp_path, mocker):
        holder = occupied_port()
        mocker.patch.object(build_browser_bundle, 'DEFAULT_PORT', holder.getsockname()[1])
        mocker.patch.object(build_browser_bundle, 'FALLBACK_PORT_COUNT', 0)
        try:
            with pytest.raises(PortUnavailableError, match='are all in use'):
                bind_server(directory=tmp_path, port=None)
        finally:
            holder.close()

    def test_other_bind_errors_are_raised_as_they_are(self, tmp_path, mocker):
        mocker.patch.object(
            build_browser_bundle,
            'ThreadingHTTPServer',
            side_effect=PermissionError(errno.EACCES, 'denied'),
        )
        with pytest.raises(PermissionError):
            bind_server(directory=tmp_path, port=80)

    def test_windows_access_denied_on_a_held_port_is_a_taken_port(self, tmp_path, mocker):
        """Windows refuses a port another socket holds with WSAEACCES, not WSAEADDRINUSE.

        HTTPServer binds with SO_REUSEADDR, and Windows answers that for a port a listening
        socket holds with WSAEACCES (CircleCI's Windows job, 2026-10-24).
        """
        held = WindowsPermissionError(errno.EACCES, 'forbidden')
        held.winerror = build_browser_bundle.WINDOWS_ACCESS_DENIED_ERROR
        mocker.patch.object(build_browser_bundle, 'ThreadingHTTPServer', side_effect=held)

        with pytest.raises(PortUnavailableError, match='port 8123 is in use'):
            bind_server(directory=tmp_path, port=8123)

    def test_main_reports_a_taken_port_and_exits_1(self, tmp_path, capsys):
        wheel = tmp_path / WHEEL_NAME
        wheel.write_bytes(b'wheel')
        holder = occupied_port()
        taken = holder.getsockname()[1]
        try:
            status = main([
                'paddleslap',
                '--wheel',
                str(wheel),
                '--output',
                str(tmp_path / 'site'),
                '--serve',
                '--port',
                str(taken),
            ])
        finally:
            holder.close()

        assert status == 1
        assert f'Cannot serve the bundle: port {taken} is in use' in capsys.readouterr().out


# Console scripts that are not games: the API server and client, and the engine's tools'
# command (glitchygames, which starts games but is none)
NOT_GAME_CONSOLE_SCRIPTS = frozenset({'glitchygames-server', 'glitchygames-client', 'glitchygames'})


def test_every_game_has_a_browser_build():
    """Each game's console script is a page under play/ (Papyrus was once left out).

    Brave Adventurer's two games are one console script and one page: the launcher's title
    screen offers both. The demos get no browser build (the user, 2026-10-26): a console script
    of a member in the demos layer, as the workspace says, is left out.
    """
    scripts = declared_console_scripts(project_root=REPOSITORY_DIRECTORY)
    demo_console_scripts = {
        console_script
        for member in workspace_members(project_root=REPOSITORY_DIRECTORY)
        if member.layer == 'demos'
        for console_script in member.console_scripts
    }

    assert 'dt-demo' in demo_console_scripts
    assert set(GAMES) == set(scripts) - NOT_GAME_CONSOLE_SCRIPTS - demo_console_scripts


# The browser's own Python packages: the pygame-ce wheel the bundle builds (pygame) and the engine
# package. Everything else a game imports must be the standard library, a workspace member the
# bundle ships, or a module of PYODIDE_PACKAGES and what they depend on
BROWSER_WHEEL_MODULES = frozenset({'pygame', 'glitchygames'})

# Run in a child Python: refuse every third-party module the browser lacks, then import a game's
# first scene module as the page does. A refused module raises ModuleNotFoundError, as Pyodide
# does, so an import guarded by try/except ImportError (miniaudio, hid) still passes
BROWSER_IMPORT_PROBE = """
import importlib, json, sys

allowed = set(json.loads(sys.argv[1]))
refused = []


class RefuseWhatTheBrowserLacks:
    def find_spec(self, name, path=None, target=None):
        top = name.partition('.')[0]
        if (
            top in allowed
            or top in sys.stdlib_module_names
            or top in sys.builtin_module_names
            or top.startswith('_sysconfigdata')
        ):
            return None
        refused.append(top)
        raise ModuleNotFoundError(f'No module named {top!r} (not in the browser bundle)')


sys.meta_path.insert(0, RefuseWhatTheBrowserLacks())
try:
    importlib.import_module(sys.argv[2])
except ModuleNotFoundError as error:
    print(f'{sys.argv[2]}: {error}; refused before it: {refused}')
    sys.exit(1)
"""


def distribution_modules(*, distribution: str) -> set[str]:
    """Return the top-level modules an installed distribution and its dependencies provide.

    Returns:
        The import names of the distribution and of every distribution it requires (extras and
        other platforms' markers left out), recursively.

    """
    provided_by: dict[str, set[str]] = {}
    for module, distributions in importlib.metadata.packages_distributions().items():
        for name in distributions:
            provided_by.setdefault(name.lower().replace('_', '-'), set()).add(module)
    modules: set[str] = set()
    pending = [distribution]
    seen: set[str] = set()
    while pending:
        name = pending.pop().lower().replace('_', '-')
        if name in seen:
            continue
        seen.add(name)
        modules |= provided_by.get(name, set())
        for requirement_text in importlib.metadata.requires(name) or []:
            requirement = Requirement(requirement_text)
            if requirement.marker is None or requirement.marker.evaluate({'extra': ''}):
                pending.append(requirement.name)
    return modules


def test_a_distribution_brings_its_dependencies_modules():
    """The modules of pydantic include pydantic_core's, which pydantic requires."""
    assert {'pydantic', 'pydantic_core'} <= distribution_modules(distribution='pydantic')


def browser_modules() -> set[str]:
    """Return the top-level modules a browser page can import beyond the standard library.

    Returns:
        The bundle's own wheel's, every bundled workspace member's, and PYODIDE_PACKAGES' with
        their dependencies'.

    """
    modules = set(BROWSER_WHEEL_MODULES)
    for specification in GAMES.values():
        modules |= set(specification.member_packages)
    for package in PYODIDE_PACKAGES:
        modules |= distribution_modules(distribution=package)
    return modules


@pytest.mark.parametrize('game', sorted(GAMES))
def test_every_browser_game_imports_with_only_the_browser_packages(game: str):
    """A game's page imports only what the bundle installs (every game crashed on filelock).

    disk_cache.py imported filelock at its top (#213), which every game reaches through the
    engine, and the bundle installs only PYODIDE_PACKAGES: each play page stopped with
    ModuleNotFoundError at startup while every desktop test passed. This imports each game's
    first scene module in a child Python that refuses, as Pyodide does, any third-party module
    the bundle does not install.
    """
    result = run_command(
        command=[
            sys.executable,
            '-c',
            BROWSER_IMPORT_PROBE,
            json.dumps(sorted(browser_modules())),
            GAMES[game].module,
        ],
        environment=os.environ,
        timeout_seconds=120,
        capture_output=OutputCapture.TOGETHER,
    )

    assert result.returncode == 0, result.stdout


# What a page imports once it starts a game, beyond the game's own modules:
# GameEngine.start_async's loader stages and GameHost.load_before_the_game_async import these only
# then
BROWSER_START_PATH_MODULES: Final[tuple[str, ...]] = (
    'glitchygames.fonts.font_loader',
    'glitchygames.fonts.font_loading_screen',
    'glitchygames.loading.loader',
    'glitchygames.loading.loading_screen',
)


@pytest.mark.parametrize('module', BROWSER_START_PATH_MODULES)
def test_the_browser_start_path_imports_with_only_the_browser_packages(module: str):
    """Starting a game on a page imports only what the bundle installs.

    The game's own import test above never reaches the start path: the font loader is imported
    only when the engine starts the game. It imported httpx2 through ``fetch.FetchFailure``, which
    no page installs, so every page would have stopped as it started its game. The download
    client is imported only when a download starts.
    """
    result = run_command(
        command=[
            sys.executable,
            '-c',
            BROWSER_IMPORT_PROBE,
            json.dumps(sorted(browser_modules())),
            module,
        ],
        environment=os.environ,
        timeout_seconds=120,
        capture_output=OutputCapture.TOGETHER,
    )

    assert result.returncode == 0, result.stdout


# The browser code path guards. The class: no desktop-only module (the HTTP client httpx2, an
# engine subpackage the bundle leaves out) and no thread or process start is reached on a page.
# Bitmappy's editor once imported httpx2 at load through ai_worker -> glitchygames.ai.local_service
# for a type, and every Bitmappy page would have stopped. These read every module that loads
# with what a page imports (tests/ast_scanning.py's import_closure), without importing it.

# Modules no page holds as it loads: the HTTP clients. A page installs httpx2 only when the
# player presses Download for a font (FONT_DOWNLOAD_CLIENT), so a module importing it at load
# stops every page before that
DESKTOP_ONLY_MODULES: Final[frozenset[str]] = frozenset({'httpx2', 'httpx'})
# The page's own files that import the engine and the game (boot.py imports the game's module by
# name from boot_config.json, so each game's module is an entry point too)
BROWSER_BOOT_SCRIPT = 'boot.py'


class UnreachedStart(BaseModel):
    """The thread or process starts one function makes, and why none runs on a page."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Each start the function makes, as written, in source order
    calls: tuple[str, ...]
    # What keeps the function from running on a page
    gate: str


# Every thread or process start in a module that loads on a page, by ``module:function``: the
# starts it makes and why none runs there. A page cannot start a process, and a thread there never
# runs (Pyodide runs one thread). A new start fails the guard until it is listed here with the gate
# that keeps it off the page, a second start in a listed function too; a listed start the scan no
# longer finds fails as well
BROWSER_UNREACHED_STARTS: Final[dict[str, UnreachedStart]] = {
    'bitmappy.ai_manager:AIManager.setup': UnreachedStart(
        calls=('multiprocessing.Process',),
        gate=(
            'ai_off_reason() first: Lucid Circuit is unavailable in the browser '
            '(feature_flags.lucid_circuit_availability)'
        ),
    ),
    'glitchygames.ai_link:AiLink.start': UnreachedStart(
        calls=('threading.Thread',),
        gate=(
            'create_link makes no link while Lucid Circuit is off, and it is unavailable in '
            'the browser'
        ),
    ),
    'glitchygames.worker_log_relay:WorkerLogRelay.start': UnreachedStart(
        calls=('threading.Thread',),
        gate=(
            'only AIManager.setup makes a relay, after ai_off_reason(): Lucid Circuit is '
            'unavailable in the browser (feature_flags.lucid_circuit_availability)'
        ),
    ),
    'bitmappy.ai_response_reader:AIResponseReader.start': UnreachedStart(
        calls=('threading.Thread',),
        gate=(
            'only AIManager.setup starts a reader, after ai_off_reason() and the worker start: '
            'Lucid Circuit is unavailable in the browser (feature_flags.lucid_circuit_availability)'
        ),
    ),
    'bitmappy.ai_response_reader:ResponseQueue.__init__': UnreachedStart(
        calls=('multiprocessing.get_context',),
        gate=(
            'only AIManager.setup makes the response queue, after ai_off_reason(): Lucid Circuit '
            'is unavailable in the browser (feature_flags.lucid_circuit_availability); it starts '
            'no process, the context only makes a Lock and a BoundedSemaphore'
        ),
    ),
    'glitchygames.ai_link:AiLink._start_service': UnreachedStart(
        calls=('process.run_command',), gate='the link starts the service: no link on a page'
    ),
    'glitchygames.audio.controller_audio:ControllerAudio.play_file': UnreachedStart(
        calls=('threading.Thread',),
        gate='browser_platform.in_browser() returns False first (and no page installs miniaudio)',
    ),
    'glitchygames.audio.controller_audio:ControllerAudio.play_haptic': UnreachedStart(
        calls=('threading.Thread',),
        gate='browser_platform.in_browser() returns False first (and no page installs miniaudio)',
    ),
    'glitchygames.audio.controller_audio:ControllerAudio.play_haptic_custom': UnreachedStart(
        calls=('threading.Thread',),
        gate='browser_platform.in_browser() returns False first (and no page installs miniaudio)',
    ),
    'glitchygames.audio.tts:MacOSTTS.speak_to_file': UnreachedStart(
        calls=('run_command',),
        gate="MacOSTTS.available: macOS's say program only (sys.platform 'darwin')",
    ),
    'glitchygames.audio.voice_assistant:VoiceAssistant.stop_listening_and_respond': UnreachedStart(
        calls=('threading.Thread',),
        gate=(
            'browser_platform.in_browser() drops the recording first (and a VoiceAssistant needs '
            'miniaudio, which no page installs)'
        ),
    ),
    'glitchygames.build_info:_git_output': UnreachedStart(
        calls=('run_command',),
        gate='browser_platform.in_browser() returns None first',
    ),
    'glitchygames.code_tree:_completed_git': UnreachedStart(
        calls=('run_command',), gate='the measure and performance tools only'
    ),
    'glitchygames.events.voice:VoiceEventManager.start_listening': UnreachedStart(
        calls=('threading.Thread',),
        gate='SPEECH_RECOGNITION_AVAILABLE: no page installs speech_recognition',
    ),
    'glitchygames.machine_state:_tool_output': UnreachedStart(
        calls=('run_command',),
        gate=(
            'a recording measurement only (--record-trace), and browser_platform.in_browser() '
            'returns None first'
        ),
    ),
    'glitchygames.process:_run_owned_child': UnreachedStart(
        calls=('subprocess.Popen',), gate='the launcher itself: its callers are listed here'
    ),
    'glitchygames.process:end_with_the_parent': UnreachedStart(
        calls=('threading.Thread',),
        gate='raises NotAChildProcessError first: a page has no multiprocessing parent',
    ),
    'glitchygames.process:start_command': UnreachedStart(
        calls=('subprocess.Popen',), gate='the launcher itself: its callers are listed here'
    ),
    'glitchygames.process:_start_the_watcher': UnreachedStart(
        calls=('subprocess.Popen',), gate='start_command only: its callers are listed here'
    ),
    'glitchygames.process:_list_group': UnreachedStart(
        calls=('subprocess.run',), gate='stopping a started child: nothing is started on a page'
    ),
    'glitchygames.recording_metrics:published_ledger_text': UnreachedStart(
        calls=('run_command',), gate='the measure tools only'
    ),
    'glitchygames.replay.audit:_run_replay_subprocess': UnreachedStart(
        calls=('run_command',), gate='--audit only: the page passes no tool option'
    ),
    'glitchygames.replay.rebuild:_supervise': UnreachedStart(
        calls=('run_command',),
        gate='a replay restart: restarts_available() is False in a page (replay/controls.py)',
    ),
    'glitchygames.replay.tools.cache_tools:run_each_game': UnreachedStart(
        calls=('run_command',), gate='a cache tool only'
    ),
    'glitchygames.replay.tools.children:replay_recording_headless': UnreachedStart(
        calls=('run_command',), gate='the replay tools only'
    ),
    'glitchygames.replay.tools.children:rebaseline_recording_headless': UnreachedStart(
        calls=('run_command',), gate='the replay tools only'
    ),
    'glitchygames.replay.tools.children:launch_game': UnreachedStart(
        calls=('run_command',), gate='the tools only'
    ),
    'glitchygames.replay.tools.compare:OnionSkin._start_child': UnreachedStart(
        calls=('start_command',), gate='--compare-trace only: the page passes no tool option'
    ),
    'glitchygames.replay.tools.font_cache_tools:other_games_declared_fonts': UnreachedStart(
        calls=('run_command',), gate='the font-cache tools only'
    ),
    'glitchygames.replay.tools.measure:git_listed_files': UnreachedStart(
        calls=('run_command',), gate='the measure tools only'
    ),
    'glitchygames.replay.tools.measure:child_unmeasured': UnreachedStart(
        calls=('run_command',), gate='the measure tools only'
    ),
    'glitchygames.replay.tools.verify:verify_one': UnreachedStart(
        calls=('run_command',), gate='the verify tool only'
    ),
}


def bundled_packages() -> frozenset[str]:
    """Return the top-level packages a page holds: the engine's and every bundled member's.

    Returns:
        The package names.
    """
    return frozenset({
        'glitchygames',
        *(package for game in GAMES.values() for package in game.member_packages),
    })


def browser_entry_points() -> list[str]:
    """Return every module of the bundled packages a page imports itself.

    The page's own files' imports (every one, function bodies included: boot.py's functions all
    run there), each game's module (boot.py imports it by name), and what the engine's browser
    start imports only once it starts (``BROWSER_START_PATH_MODULES``).

    Returns:
        The module names, sorted.
    """
    page_files = {
        BROWSER_BOOT_SCRIPT,
        *build_browser_bundle.BROWSER_MODULES,
        *(module for game in GAMES.values() for module in game.browser_modules),
    }
    packages = bundled_packages()
    entry_points = {game.module for game in GAMES.values()} | set(BROWSER_START_PATH_MODULES)
    for page_file in page_files:
        tree = ast.parse((build_browser_bundle.BROWSER_DIRECTORY / page_file).read_text())
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            entry_points.update(name for name in names if name.partition('.')[0] in packages)
    return sorted(entry_points)


def desktop_only_reasons(*, closure: dict[str, ReachedModule]) -> list[str]:
    """List each desktop-only module the closure reaches, with the chain of imports to it.

    Desktop-only: one of ``DESKTOP_ONLY_MODULES``, or an engine subpackage the bundle leaves out
    (``EXCLUDED_SUBPACKAGES``: the API server and client, test helpers, templates).

    Returns:
        One line per finding, ``entry -> ... -> module -> desktop module``, sorted.
    """
    excluded = tuple(
        f'glitchygames.{subpackage}' for subpackage in build_browser_bundle.EXCLUDED_SUBPACKAGES
    )
    found: set[str] = set()
    for module_name, reached in closure.items():
        chain = ' -> '.join(import_chain(closure=closure, module_name=module_name))
        if module_name in excluded or module_name.startswith(
            tuple(f'{name}.' for name in excluded)
        ):
            found.add(f'{chain} (left out of the bundle)')
        found.update(
            f'{chain} -> {imported}'
            for imported in reached.imports
            if imported.partition('.')[0] in DESKTOP_ONLY_MODULES
        )
    return sorted(found)


def browser_start_sites(*, closure: dict[str, ReachedModule]) -> dict[str, list[StartSite]]:
    """Return every thread or process start in the closure's modules, by ``module:function``.

    Returns:
        The sites of each key.
    """
    sites: dict[str, list[StartSite]] = {}
    for module_name, reached in closure.items():
        for site in thread_and_process_starts(
            module_name=module_name, source=reached.file.read_text(encoding='utf-8')
        ):
            sites.setdefault(site.key, []).append(site)
    return sites


def start_audit_differences(
    *, sites: dict[str, list[StartSite]], audit: dict[str, UnreachedStart]
) -> list[str]:
    """Compare the starts found, function by function, with an audit's.

    Returns:
        One line per function whose starts differ from its row (unlisted, stale, or another
        list of calls), sorted.
    """
    found = {key: tuple(site.call for site in key_sites) for key, key_sites in sites.items()}
    listed = {key: row.calls for key, row in audit.items()}
    return sorted(
        f'{key}: listed {listed.get(key, ())}, found {found.get(key, ())}'
        for key in set(found) | set(listed)
        if found.get(key, ()) != listed.get(key, ())
    )


@functools.cache
def browser_closure() -> dict[str, ReachedModule]:
    """Return what loads on a page, from every browser entry point (computed once).

    Returns:
        The closure (``import_closure``).
    """
    return import_closure(entry_points=browser_entry_points(), followed_packages=bundled_packages())


class TestBrowserCodePaths:
    """No desktop-only module and no thread or process start is reached on a page."""

    def test_the_entry_points_are_every_games_module_and_what_the_page_imports(self):
        """Every game's module, the page files' imports and the start path are entry points."""
        entry_points = browser_entry_points()

        assert {game.module for game in GAMES.values()} <= set(entry_points)
        assert set(BROWSER_START_PATH_MODULES) <= set(entry_points)
        # boot.py's and masterhub_bridge.py's own imports
        assert {'glitchygames.engine', 'glitchygames.clipboard'} <= set(entry_points)
        assert 'bitmappy.masterhub_push' in entry_points

    def test_no_browser_code_path_imports_a_desktop_only_module(self):
        """Nothing that loads on a page imports httpx2 or a module the bundle leaves out.

        Each finding names its chain, from the entry point the page imports to the module that
        imports the desktop-only one.
        """
        closure = browser_closure()

        assert desktop_only_reasons(closure=closure) == []

    def test_every_entry_point_and_its_parent_packages_are_read(self):
        """An entry point the scan cannot find fails here, never silently drops out of it.

        Its parent packages are read too: Python runs every parent's ``__init__`` first.
        """
        entry_points = browser_entry_points()
        loaded_first = {
            name
            for entry_point in entry_points
            for name in parent_modules(module=entry_point) | {entry_point}
        }

        assert sorted(loaded_first - set(browser_closure())) == []

    def test_every_thread_or_process_start_on_a_browser_code_path_is_audited(self):
        """Each start in a module that loads on a page names the gate that keeps it off the page.

        A start site missing from ``BROWSER_UNREACHED_STARTS`` fails, and so does a listed one the
        scan no longer finds there.
        """
        sites = browser_start_sites(closure=browser_closure())

        assert start_audit_differences(sites=sites, audit=BROWSER_UNREACHED_STARTS) == []

    def test_a_second_start_in_a_listed_function_and_a_removed_one_both_fail(self):
        """The audit holds each function's starts, not only its name."""
        audit = {
            'game:Game.setup': UnreachedStart(calls=('threading.Thread',), gate='never on a page'),
            'game:Game.save': UnreachedStart(
                calls=('run_command', 'run_command'), gate='never on a page'
            ),
        }
        source = (
            'class Game:\n'
            '    def setup(self):\n'
            '        threading.Thread(target=print).start()\n'
            '        subprocess.Popen(["true"])\n'
            '    def save(self):\n'
            '        run_command(command=[])\n'
        )
        sites: dict[str, list[StartSite]] = {}
        for site in thread_and_process_starts(module_name='game', source=source):
            sites.setdefault(site.key, []).append(site)

        assert start_audit_differences(sites=sites, audit=audit) == [
            "game:Game.save: listed ('run_command', 'run_command'), found ('run_command',)",
            (
                "game:Game.setup: listed ('threading.Thread',), found "
                "('threading.Thread', 'subprocess.Popen')"
            ),
        ]

    def test_a_planted_desktop_import_is_found_with_its_chain(self, tmp_path):
        """A game reaching httpx2 through a relative import, two modules down, is found."""
        package = tmp_path / 'planted_game'
        package.mkdir()
        (package / '__init__.py').write_text('from .editor import Editor\n')
        (package / 'editor.py').write_text('from .worker import Choice\n\nclass Editor: ...\n')
        (package / 'worker.py').write_text('import httpx2\n\nclass Choice: ...\n')

        closure = import_closure(
            entry_points=['planted_game.editor'],
            followed_packages=frozenset({'planted_game'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == [
            'planted_game.editor -> planted_game.worker -> httpx2'
        ]

    def test_an_entry_points_parent_package_is_read(self, tmp_path):
        """A page importing ``pkg.title`` runs ``pkg/__init__.py`` first: its httpx2 is found."""
        package = tmp_path / 'parent_game'
        package.mkdir()
        (package / '__init__.py').write_text('import httpx2\n')
        (package / 'title.py').write_text('class Title: ...\n')

        closure = import_closure(
            entry_points=['parent_game.title'],
            followed_packages=frozenset({'parent_game'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == [
            'parent_game.title -> parent_game -> httpx2'
        ]

    def test_nested_parent_packages_are_chained_in_the_order_they_load(self, tmp_path):
        """``outer.inner.title`` runs ``outer`` then ``outer.inner``: the chain says so."""
        package = tmp_path / 'nested_game'
        (package / 'inner').mkdir(parents=True)
        (package / '__init__.py').write_text('')
        (package / 'inner' / '__init__.py').write_text('import httpx2\n')
        (package / 'inner' / 'title.py').write_text('class Title: ...\n')

        closure = import_closure(
            entry_points=['nested_game.inner.title'],
            followed_packages=frozenset({'nested_game'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == [
            'nested_game.inner.title -> nested_game -> nested_game.inner -> httpx2'
        ]

    def test_a_parent_without_an_init_file_is_skipped_in_the_chain(self, tmp_path):
        """A namespace parent runs no ``__init__``: the chain links to the nearest real one."""
        inner = tmp_path / 'ns' / 'inner'
        inner.mkdir(parents=True)
        (inner / '__init__.py').write_text('import httpx2\n')
        (inner / 'title.py').write_text('class Title: ...\n')

        closure = import_closure(
            entry_points=['ns.inner.title'],
            followed_packages=frozenset({'ns'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == ['ns.inner.title -> ns.inner -> httpx2']

    def test_a_namespace_level_between_real_packages_is_skipped_in_the_chain(self, tmp_path):
        """Real ``a``, namespace ``a.b``, real ``a.b.c``: the chain links ``a.b.c`` after ``a``."""
        deep = tmp_path / 'deep_a' / 'b' / 'c'
        deep.mkdir(parents=True)
        (tmp_path / 'deep_a' / '__init__.py').write_text('')
        (deep / '__init__.py').write_text('import httpx2\n')
        (deep / 'title.py').write_text('class Title: ...\n')

        closure = import_closure(
            entry_points=['deep_a.b.c.title'],
            followed_packages=frozenset({'deep_a'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == [
            'deep_a.b.c.title -> deep_a -> deep_a.b.c -> httpx2'
        ]

    def test_two_namespace_levels_above_a_real_package_are_skipped(self, tmp_path):
        """Namespaces ``m`` and ``m.n`` over real ``m.n.o``: nothing above it is in the chain."""
        deep = tmp_path / 'deep_m' / 'n' / 'o'
        deep.mkdir(parents=True)
        (deep / '__init__.py').write_text('import httpx2\n')
        (deep / 'title.py').write_text('class Title: ...\n')

        closure = import_closure(
            entry_points=['deep_m.n.o.title'],
            followed_packages=frozenset({'deep_m'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == ['deep_m.n.o.title -> deep_m.n.o -> httpx2']

    def test_a_lookup_error_names_the_entry_point_and_the_module(self, tmp_path, mocker):
        """An error looking up a parent says which entry point was read and which module failed."""
        (tmp_path / 'named_game').mkdir()
        (tmp_path / 'named_game' / '__init__.py').write_text('')
        (tmp_path / 'named_game' / 'title.py').write_text('')
        real_module_source = ast_scanning.module_source

        def refuse_the_parent(*, module_name, search_locations=None):
            if module_name == 'named_game':
                message = "'x' must be imported before finding 'x.y'"
                raise ModuleNotFoundError(message)
            return real_module_source(module_name=module_name, search_locations=search_locations)

        mocker.patch('tests.ast_scanning.module_source', side_effect=refuse_the_parent)

        with pytest.raises(ModuleNotFoundError) as raised:
            import_closure(
                entry_points=['named_game.title'],
                followed_packages=frozenset({'named_game'}),
                search_locations=[str(tmp_path)],
            )

        message = str(raised.value)
        assert "entry point 'named_game.title': cannot find module 'named_game' " in message
        assert raised.value.name == 'named_game'

    def test_a_lookup_error_on_the_entry_point_itself_names_it_once(self, tmp_path, mocker):
        """When the entry point is the module that fails, its name is not repeated."""
        mocker.patch(
            'tests.ast_scanning.module_source',
            side_effect=ModuleNotFoundError("'x' must be imported before finding 'x.y'"),
        )

        with pytest.raises(ModuleNotFoundError) as raised:
            import_closure(
                entry_points=['solo_game.title'],
                followed_packages=frozenset({'solo_game'}),
                search_locations=[str(tmp_path)],
            )

        assert str(raised.value).count("'solo_game.title'") == 1

    def test_a_missing_entry_point_is_named_even_when_its_parent_package_exists(self, tmp_path):
        """A mistyped entry point is an error naming it, not a bare KeyError from its parent."""
        package = tmp_path / 'typo_game'
        package.mkdir()
        (package / '__init__.py').write_text('')

        with pytest.raises(ModuleNotFoundError, match=r"entry point 'typo_game\.titel'"):
            import_closure(
                entry_points=['typo_game.titel'],
                followed_packages=frozenset({'typo_game'}),
                search_locations=[str(tmp_path)],
            )

    def test_an_import_that_does_not_run_as_the_module_loads_is_not_followed(self, tmp_path):
        """A function body's import and a TYPE_CHECKING block's never run on loading."""
        package = tmp_path / 'lazy_game'
        package.mkdir()
        (package / '__init__.py').write_text('')
        (package / 'editor.py').write_text(
            'from typing import TYPE_CHECKING\n'
            'if TYPE_CHECKING:\n'
            '    import httpx2\n'
            'def request():\n'
            '    import httpx2\n'
        )

        closure = import_closure(
            entry_points=['lazy_game.editor'],
            followed_packages=frozenset({'lazy_game'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == []

    def test_a_modules_lazy_attribute_loads_with_it(self, tmp_path):
        """A module ``__getattr__`` (PEP 562) runs as ``from package import Name`` loads."""
        package = tmp_path / 'lazy_attribute_game'
        package.mkdir()
        (package / '__init__.py').write_text(
            'def __getattr__(name):\n    from .client import Client\n    return Client\n'
        )
        (package / 'client.py').write_text('import httpx2\n\nclass Client: ...\n')
        (tmp_path / 'lazy_attribute_entry.py').write_text(
            'from lazy_attribute_game import Client\n'
        )

        closure = import_closure(
            entry_points=['lazy_attribute_entry'],
            followed_packages=frozenset({'lazy_attribute_game', 'lazy_attribute_entry'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == [
            'lazy_attribute_entry -> lazy_attribute_game -> lazy_attribute_game.client -> httpx2'
        ]

    def test_a_module_left_out_of_the_bundle_is_found(self, tmp_path):
        """Reaching an engine subpackage the bundle leaves out is desktop-only too."""
        engine = tmp_path / 'glitchygames'
        (engine / 'api').mkdir(parents=True)
        (engine / '__init__.py').write_text('')
        (engine / 'api' / '__init__.py').write_text('')
        (engine / 'scene.py').write_text('from glitchygames.api import client\n')
        (engine / 'api' / 'client.py').write_text('')

        closure = import_closure(
            entry_points=['glitchygames.scene'],
            followed_packages=frozenset({'glitchygames'}),
            search_locations=[str(tmp_path)],
        )

        assert desktop_only_reasons(closure=closure) == [
            'glitchygames.scene -> glitchygames.api (left out of the bundle)',
            'glitchygames.scene -> glitchygames.api.client (left out of the bundle)',
        ]

    @pytest.mark.parametrize(
        ('source', 'call'),
        [
            ('import threading\nthreading.Thread(target=print).start()\n', 'threading.Thread'),
            ('from threading import Thread\nThread(target=print).start()\n', 'Thread'),
            ('import subprocess\nsubprocess.run(["true"])\n', 'subprocess.run'),
            (
                'import multiprocessing\nmultiprocessing.Process().start()\n',
                'multiprocessing.Process',
            ),
            (
                'import multiprocessing\nmultiprocessing.get_context("spawn").Process().start()\n',
                'multiprocessing.get_context',
            ),
            ('import multiprocessing\nmultiprocessing.Manager()\n', 'multiprocessing.Manager'),
            ('import os\nos.execv("a", [])\n', 'os.execv'),
            ('import asyncio\nasyncio.to_thread(print)\n', 'asyncio.to_thread'),
            (
                'from concurrent.futures import ThreadPoolExecutor\nThreadPoolExecutor()\n',
                'ThreadPoolExecutor',
            ),
            (
                'from glitchygames import process\nprocess.run_command(command=[])\n',
                'process.run_command',
            ),
            ('loop = None\nloop.run_in_executor(None, print)\n', 'loop.run_in_executor'),
        ],
    )
    def test_a_planted_start_is_found(self, source, call):
        """Each kind of thread or process start is found, at module level as in a function."""
        in_a_function = 'class Game:\n    def setup(self):\n' + ''.join(
            f'        {line}\n' for line in source.splitlines()
        )

        at_module_level = thread_and_process_starts(module_name='planted', source=source)
        in_a_method = thread_and_process_starts(module_name='planted', source=in_a_function)

        assert [(site.key, site.call) for site in at_module_level] == [
            (f'planted:{MODULE_LEVEL}', call)
        ]
        assert [(site.key, site.call) for site in in_a_method] == [('planted:Game.setup', call)]

    def test_other_calls_named_like_a_start_are_not_starts(self):
        """``run`` and ``Process`` on another receiver, and a bare ``run``, start nothing."""
        source = 'asyncio.run(main())\nrun()\nmodels.Process()\nos.path.join("a")\n'

        assert thread_and_process_starts(module_name='planted', source=source) == []

    @pytest.mark.parametrize(
        ('statement', 'package', 'resolved'),
        [
            ('from .worker import Choice', 'game', 'game.worker'),
            ('from .. import shared', 'game.editor', 'game'),
            ('from ..tools.worker import Choice', 'game.editor', 'game.tools.worker'),
            ('from . import worker', 'game', 'game'),
            ('from ..worker import Choice', 'game', None),
            ('from .worker import Choice', '', None),
            ('from game.worker import Choice', '', 'game.worker'),
        ],
    )
    def test_a_relative_import_is_resolved_against_its_package(self, statement, package, resolved):
        """Each dot past the first climbs one package; climbing above the top resolves nothing."""
        node = ast.parse(statement).body[0]
        assert isinstance(node, ast.ImportFrom)

        assert resolved_module(node=node, package=package) == resolved


# The run-time half of the browser guards: each game runs on the browser's platform, so the
# lazily imported paths the static scan cannot see (imports inside functions) run as on a page.
# How many outer ticks each game runs before the probe posts QUIT, and how many it may run
# after that before the probe gives up on it
BROWSER_RUN_TICKS: Final[int] = 10
BROWSER_RUN_TICK_LIMIT: Final[int] = 200

# Run in a child Python. It fakes the page first: sys.platform becomes the browser's (the way the
# engine's own tests fake a page) before the game and the engine are imported, so import-time
# platform gates and import-time starts come out as on a page. Only pygame and
# the standard-library modules the probe patches or checks calls through are imported first, on the
# desktop's platform: under emscripten pygame-ce takes the path of Pyodide's static build, which a
# desktop pygame lacks, and on Windows asyncio would pick its Unix event loop and subprocess and
# multiprocessing their POSIX branches (Pyodide's own standard library is a build of its own
# anyway); the probe reports any of them imported after the fake. Then every thread and process
# start is made to fail as Pyodide fails it (RuntimeError for a thread, OSError for a process),
# each recorded with the call outside the standard library that made it. The refusals sit where
# every start API in the static guard's lists (tests/ast_scanning.py) ends up: Thread.start and
# _thread's starters for threads (Timer, executors, asyncio.to_thread, run_in_executor),
# Popen.__init__ for subprocess, asyncio's subprocesses and glitchygames.process, BaseProcess.start
# for multiprocessing (Process, Pool, every context, ProcessPoolExecutor), os's starters by name,
# multiprocessing.util.spawnv_passfds (the resource tracker and the forkserver, above its import of
# _posixsubprocess, which win32 lacks), and the C launchers below them (_posixsubprocess.fork_exec
# and Windows' _winapi.CreateProcess). BROWSER_STARTER_CALLS proves each listed API hits one, and
# each refusal is reached by a row or is a backstop in BROWSER_BACKSTOP_REFUSALS.
#
# Mode 'game': import the game's module, then do as browser/boot.py does (sys.argv the game's
# command, GameEngine(game=...), start_async on outer ticks); QUIT is posted after run_ticks
# ticks. Mode 'refusals': run each of the given calls and say whether it was refused, the refusal
# it reached, or the exception it ended in if none. With model_a_host_without_posixsubprocess,
# _posixsubprocess is made unimportable before the fake, as on win32, so a POSIX host meets the
# import failure a win32 host meets; nothing else of win32 is modeled (its SemLock, Pipe, os.name,
# _winapi). The last line printed is the result as JSON.
#
# Not run: boot.py's install steps (observe_disk_save_changes, install_clipboard,
# install_user_files, browser_font_client.install_from_boot_config, install_masterhub_bridge,
# install_frame_probe), which need Pyodide's js module (boot.py imports it at its top), and any
# input: a game runs its default start only.
BROWSER_RUN_PROBE = """
import json, sys, sysconfig, traceback, types

settings = json.loads(sys.argv[1])
standard_library = sysconfig.get_paths()['stdlib']
import pygame
import _thread, asyncio, concurrent.futures, concurrent.futures.process, concurrent.futures.thread
import importlib, multiprocessing, multiprocessing.pool, multiprocessing.process
import multiprocessing.util, os, subprocess, threading

launchers = []
for launcher_module, launcher in (('_posixsubprocess', 'fork_exec'), ('_winapi', 'CreateProcess')):
    try:
        launchers.append((importlib.import_module(launcher_module), launcher))
    except ImportError:
        pass
if settings['model_a_host_without_posixsubprocess']:
    # As on win32, where _posixsubprocess does not exist: its launcher can't be patched and an
    # import of it fails. subprocess keeps the real module, bound at its import, so a row that
    # got past Popen.__init__ would really fork here with no refusal below it; none does, as
    # Popen.__init__ is refused above it and the desktop run proves every row refused
    launchers = [entry for entry in launchers if entry[0].__name__ != '_posixsubprocess']
    sys.modules['_posixsubprocess'] = None

modules_at_the_fake = set(sys.modules)
sys.platform = settings['platform']
if settings['search_directory']:
    sys.path.insert(0, settings['search_directory'])

started = []
# The refusal each start reached, by name, in the order of started
reached = []


def refusal_name(owner, name):
    if isinstance(owner, types.ModuleType):
        return f'{owner.__name__}.{name}'
    return f'{owner.__module__}.{owner.__qualname__}.{name}'


def refuse(kind, refusal):
    def refused(*arguments, **keywords):
        stack = traceback.extract_stack()[:-1]
        callers = [frame for frame in stack if not frame.filename.startswith(standard_library)]
        caller = (callers or stack)[-1]
        started.append(f'{kind} from {caller.filename}:{caller.lineno} ({caller.name})')
        reached.append(refusal)
        if kind == 'process':
            raise OSError(38, 'a browser page cannot start a process')
        raise RuntimeError("can't start new thread")

    return refused


thread_starts = [(threading.Thread, 'start')] + [
    (_thread, name)
    for name in ('start_new_thread', 'start_new', 'start_joinable_thread')
    if hasattr(_thread, name)
]
# multiprocessing.util.spawnv_passfds launches the resource tracker and the forkserver (both look
# it up by that name when called). It is refused above its own import of _posixsubprocess, which
# SemLock's POSIX branch, chosen by the faked platform when it is called, reaches on any host
process_starts = [
    (subprocess.Popen, '__init__'),
    (multiprocessing.process.BaseProcess, 'start'),
    (multiprocessing.util, 'spawnv_passfds'),
]
process_starts += [
    (os, name)
    for name in dir(os)
    if name in {'fork', 'forkpty', 'system', 'popen', 'posix_spawn', 'posix_spawnp'}
    or name.startswith(('spawn', 'exec'))
]
process_starts += launchers
for owner, name in thread_starts:
    setattr(owner, name, refuse('thread', refusal_name(owner, name)))
for owner, name in process_starts:
    setattr(owner, name, refuse('process', refusal_name(owner, name)))
installed_refusals = sorted(
    refusal_name(owner, name) for owner, name in thread_starts + process_starts
)
# The modules the refusals patch and the ones the checked calls go through: each must have been
# imported before the fake, on the desktop's platform
desktop_modules = {
    owner.__name__ if isinstance(owner, types.ModuleType) else owner.__module__
    for owner, _ in thread_starts + process_starts
} | {'asyncio', 'concurrent.futures.process', 'concurrent.futures.thread', 'multiprocessing.pool'}
imported_after_the_fake = sorted(desktop_modules - modules_at_the_fake)

if settings['mode'] == 'refusals':
    import glitchygames.process

    names = {
        '_thread': _thread,
        'asyncio': asyncio,
        'concurrent': concurrent,
        'glitchygames': glitchygames,
        'multiprocessing': multiprocessing,
        'os': os,
        'subprocess': subprocess,
        'threading': threading,
    }
    refused = {}
    reached_refusal = {}
    not_refused_endings = {}
    for key, statement in settings['calls'].items():
        before = len(started)
        ending = 'no exception'
        try:
            exec(statement, dict(names))
        except Exception as error:
            ending = f'{type(error).__name__}: {error}'
        refused[key] = len(started) > before
        if refused[key]:
            reached_refusal[key] = reached[before]
        else:
            not_refused_endings[key] = ending
    result = {
        'refused': refused,
        'reached_refusal': reached_refusal,
        'not_refused_endings': not_refused_endings,
        'installed_refusals': installed_refusals,
        'imported_after_the_fake': imported_after_the_fake,
    }
    print(json.dumps(result))
    raise SystemExit(0)

game_class = getattr(importlib.import_module(settings['module']), settings['scene_class'])
from glitchygames.engine import GameEngine
from glitchygames.recording import post_input_event

# The flag is the tests' own: boot.py gives the game its command alone
sys.argv = [settings['command'], '--no-unhandled-events']
ticks = []


async def wait_for_tick():
    await asyncio.sleep(0)
    ticks.append(len(ticks) / 60)
    if len(ticks) == settings['run_ticks']:
        post_input_event(pygame.event.Event(pygame.QUIT))
    if len(ticks) > settings['tick_limit']:
        raise RuntimeError(f'still running after {len(ticks)} ticks')
    return ticks[-1]


exit_code = 0
try:
    asyncio.run(GameEngine(game=game_class).start_async(wait_for_tick=wait_for_tick))
except SystemExit as exit_request:
    exit_code = exit_request.code
print(json.dumps({'started': started, 'ticks': len(ticks), 'exit_code': exit_code}))
"""


class BrowserRun(BaseModel):
    """What one game did on the browser's platform (``BROWSER_RUN_PROBE``'s 'game' mode)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Each thread or process start, with the call that made it
    started: list[str]
    ticks: int
    exit_code: int


class BrowserRefusals(BaseModel):
    """Which calls the page probe refused (``BROWSER_RUN_PROBE``'s 'refusals' mode)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Each call's key, and whether the call was refused as a start
    refused: dict[str, bool]
    # Each refused call's key and the refusal it reached first (``module.name`` or
    # ``module.Class.name``)
    reached_refusal: dict[str, str]
    # Each call not refused and the exception it ended in (``Type: message``, or 'no exception')
    not_refused_endings: dict[str, str]
    # Every refusal the probe installed on this host, by the same names
    installed_refusals: list[str]
    # The modules the refusals patch or the calls go through that were first imported after
    # the platform was faked
    imported_after_the_fake: list[str]


def run_the_page_probe(
    *, settings: dict[str, object], model_a_host_without_posixsubprocess: bool = False
) -> str:
    """Run ``BROWSER_RUN_PROBE`` in a child Python and return its last line.

    Args:
        settings: The probe's settings (its mode and that mode's values); the browser's
            platform is added here.
        model_a_host_without_posixsubprocess: Make ``_posixsubprocess`` unimportable before the
            fake, as on win32, so this host takes the path a Windows host takes.

    Returns:
        The probe's last printed line, its result as JSON.

    Raises:
        AssertionError: If the probe itself failed (its output is in the message).
    """
    result = run_command(
        command=[
            sys.executable,
            '-c',
            BROWSER_RUN_PROBE,
            json.dumps({
                'platform': BROWSER_PLATFORM,
                'model_a_host_without_posixsubprocess': model_a_host_without_posixsubprocess,
                **settings,
            }),
        ],
        environment=os.environ,
        timeout_seconds=120,
        capture_output=OutputCapture.TOGETHER,
    )
    last_line = result.stdout.strip().rpartition('\n')[2]
    if result.returncode != 0 or not last_line.startswith('{'):
        message = f'the page probe failed (exit {result.returncode}):\n{result.stdout}'
        raise AssertionError(message)
    return last_line


def run_on_the_browsers_platform(
    *, module: str, scene_class: str, command: str, search_directory: Path | None = None
) -> BrowserRun:
    """Run one game for ``BROWSER_RUN_TICKS`` ticks as a page would, in a child Python.

    Args:
        module: The game's module (``GameSpecification.module``).
        scene_class: The scene class in it.
        command: The game's command, its ``sys.argv[0]``.
        search_directory: A directory to import the module from first (a planted game).

    Returns:
        The run.
    """
    last_line = run_the_page_probe(
        settings={
            'mode': 'game',
            'module': module,
            'scene_class': scene_class,
            'command': command,
            'search_directory': '' if search_directory is None else str(search_directory),
            'run_ticks': BROWSER_RUN_TICKS,
            'tick_limit': BROWSER_RUN_TICK_LIMIT,
        }
    )
    return BrowserRun.model_validate_json(last_line)


def refusals_on_the_browsers_platform(
    *, calls: dict[str, str], model_a_host_without_posixsubprocess: bool = False
) -> BrowserRefusals:
    """Run each call under the page probe's refusals and say which were refused.

    Args:
        calls: Each call's key and its statement (run with the probe's modules in scope).
        model_a_host_without_posixsubprocess: Run as a host without ``_posixsubprocess`` (win32).

    Returns:
        Which calls were refused, the refusal each reached, and how the others ended.
    """
    last_line = run_the_page_probe(
        settings={'mode': 'refusals', 'search_directory': '', 'calls': calls},
        model_a_host_without_posixsubprocess=model_a_host_without_posixsubprocess,
    )
    return BrowserRefusals.model_validate_json(last_line)


# A program that does not exist: a call that slips past the probe's refusals fails to find it
# rather than running anything
MISSING_PROGRAM: Final[str] = '/nonexistent/glitchygames-page-probe-check'

# One statement for each start API in the static guard's lists (tests/ast_scanning.py), keyed as
# ``receiver.name`` (STARTERS_BY_RECEIVER), ``os.prefix*`` (OS_STARTER_PREFIXES, run once for each
# such name os has; ``{name}`` is the name), the bare name (STARTERS_BY_BARE_NAME) or
# ``*.name`` (STARTERS_ON_ANY_RECEIVER). Each must be refused by the page probe. A fork that slips
# past the probe ends its child at once. The comments name the refusal each row reaches first
# (measured on macOS, 2026-12-08; the pool rows re-measured 2026-12-11 on macOS, with and without
# _posixsubprocess): a row is the only proof of its refusal where it says so, so keep it even when
# its API looks covered by another
# (test_every_refusal_the_page_probe_installs_is_reached_or_a_listed_backstop checks it)
BROWSER_STARTER_CALLS: Final[dict[str, str]] = {
    # Thread.start
    'threading.Thread': 'threading.Thread(target=print).start()',
    'threading.Timer': 'threading.Timer(0, print).start()',
    # _thread's own starters, by name
    '_thread.start_new_thread': '_thread.start_new_thread(print, ())',
    '_thread.start_new': '_thread.start_new(print, ())',
    # _thread.start_joinable_thread, the only row that reaches it: threading binds its own alias
    # at import, so Thread.start never goes through the patched _thread attribute
    '_thread.start_joinable_thread': '_thread.start_joinable_thread(print)',
    # BaseProcess.start: the only rows that reach it (Pool and ProcessPoolExecutor stop earlier;
    # get_context and Manager measured on macOS, 2026-12-16, with and without _posixsubprocess)
    'multiprocessing.Process': 'multiprocessing.Process(target=print).start()',
    'multiprocessing.get_context': (
        "multiprocessing.get_context('spawn').Process(target=print).start()"
    ),
    'multiprocessing.Manager': 'multiprocessing.Manager()',
    # multiprocessing.util.spawnv_passfds, the only rows that reach it: the first lock's SemLock
    # takes its POSIX branch under the faked platform and launches the resource tracker before any
    # worker, on every host (a host without _posixsubprocess, win32, included); with that refusal
    # gone they fall to _posixsubprocess.fork_exec, or on win32 to ModuleNotFoundError, unrefused
    'multiprocessing.Pool': 'multiprocessing.Pool(1)',
    'futures.ProcessPoolExecutor': 'concurrent.futures.ProcessPoolExecutor().submit(print)',
    # Thread.start (the executor's first worker)
    'futures.ThreadPoolExecutor': 'concurrent.futures.ThreadPoolExecutor().submit(print)',
    # Popen.__init__, for the subprocess helpers below too
    'subprocess.Popen': f'subprocess.Popen([{MISSING_PROGRAM!r}])',
    'subprocess.run': f'subprocess.run([{MISSING_PROGRAM!r}])',
    'subprocess.call': f'subprocess.call([{MISSING_PROGRAM!r}])',
    'subprocess.check_call': f'subprocess.check_call([{MISSING_PROGRAM!r}])',
    'subprocess.check_output': f'subprocess.check_output([{MISSING_PROGRAM!r}])',
    'subprocess.getoutput': f'subprocess.getoutput({MISSING_PROGRAM!r})',
    'subprocess.getstatusoutput': f'subprocess.getstatusoutput({MISSING_PROGRAM!r})',
    # os's starters, each by its own name
    'os.fork': 'os._exit(0) if os.fork() == 0 else None',
    'os.forkpty': 'os._exit(0) if os.forkpty()[0] == 0 else None',
    'os.system': f'os.system({MISSING_PROGRAM!r})',
    'os.popen': f'os.popen({MISSING_PROGRAM!r})',
    'os.posix_spawn': f'os.posix_spawn({MISSING_PROGRAM!r}, [{MISSING_PROGRAM!r}], {{}})',
    'os.posix_spawnp': f'os.posix_spawnp({MISSING_PROGRAM!r}, [{MISSING_PROGRAM!r}], {{}})',
    'os.spawn*': (
        f'os.{{name}}(os.P_NOWAIT, {MISSING_PROGRAM!r}, [{MISSING_PROGRAM!r}], {{{{}}}})'
    ),
    'os.exec*': f'os.{{name}}({MISSING_PROGRAM!r}, [{MISSING_PROGRAM!r}], {{{{}}}})',
    # Thread.start (the loop's default executor)
    'asyncio.to_thread': 'asyncio.run(asyncio.to_thread(print))',
    # Popen.__init__, for asyncio's subprocesses and glitchygames.process alike
    'asyncio.create_subprocess_exec': (
        f'asyncio.run(asyncio.create_subprocess_exec({MISSING_PROGRAM!r}))'
    ),
    'asyncio.create_subprocess_shell': (
        f'asyncio.run(asyncio.create_subprocess_shell({MISSING_PROGRAM!r}))'
    ),
    'process.run_command': (
        f'glitchygames.process.run_command(command=[{MISSING_PROGRAM!r}], environment={{}},'
        ' timeout_seconds=None)'
    ),
    'process.start_command': (
        f'glitchygames.process.start_command(command=[{MISSING_PROGRAM!r}], environment={{}},'
        ' output=None)'
    ),
    # The bare names reach the same refusals as their receiver forms above
    'Thread': 'threading.Thread(target=print).start()',
    'Popen': f'subprocess.Popen([{MISSING_PROGRAM!r}])',
    'ThreadPoolExecutor': 'concurrent.futures.ThreadPoolExecutor().submit(print)',
    'ProcessPoolExecutor': 'concurrent.futures.ProcessPoolExecutor().submit(print)',
    'start_new_thread': '_thread.start_new_thread(print, ())',
    'start_joinable_thread': '_thread.start_joinable_thread(print)',
    'run_command': (
        f'glitchygames.process.run_command(command=[{MISSING_PROGRAM!r}], environment={{}},'
        ' timeout_seconds=None)'
    ),
    'start_command': (
        f'glitchygames.process.start_command(command=[{MISSING_PROGRAM!r}], environment={{}},'
        ' output=None)'
    ),
    # Thread.start (the loop's default executor)
    '*.run_in_executor': (
        'async def run_in_executor():\n'
        '    await asyncio.get_running_loop().run_in_executor(None, print)\n'
        'asyncio.run(run_in_executor())'
    ),
}


def listed_starters() -> set[str]:
    """Every start API in the static guard's lists, keyed as ``BROWSER_STARTER_CALLS`` is.

    Returns:
        The keys.
    """
    return (
        {f'{receiver}.{name}' for receiver, names in STARTERS_BY_RECEIVER.items() for name in names}
        | {f'os.{prefix}*' for prefix in OS_STARTER_PREFIXES}
        | set(STARTERS_BY_BARE_NAME)
        | {f'*.{name}' for name in STARTERS_ON_ANY_RECEIVER}
    )


def starter_calls_on_this_platform() -> dict[str, str]:
    """``BROWSER_STARTER_CALLS`` for this platform's os: prefixes expanded, absent names left out.

    Returns:
        Each call's key and statement.
    """
    calls: dict[str, str] = {}
    for key, statement in BROWSER_STARTER_CALLS.items():
        receiver, _, name = key.rpartition('.')
        if receiver == 'os' and name.endswith('*'):
            prefix = name.removesuffix('*')
            calls |= {
                f'os.{os_name}': statement.format(name=os_name)
                for os_name in dir(os)
                if os_name.startswith(prefix)
            }
        elif receiver != 'os' or hasattr(os, name):
            calls[key] = statement
    return calls


# The refusals the page probe installs that no row of BROWSER_STARTER_CALLS reaches, each with why
# it is kept: a backstop below a refusal that fires first. Every other installed refusal must be
# reached by a row, and a backstop a row reaches is stale (measured on macOS, 2026-12-11, with and
# without _posixsubprocess; Windows by the reasons)
BROWSER_BACKSTOP_REFUSALS: Final[dict[str, str]] = {
    '_posixsubprocess.fork_exec': (
        'POSIX only; its callers, Popen.__init__ and multiprocessing.util.spawnv_passfds, are'
        ' refused above it, so it catches only a launch that bypasses both'
    ),
    '_winapi.CreateProcess': (
        'Windows only; Popen.__init__ and BaseProcess.start are refused above it, and the pools'
        ' stop at spawnv_passfds, so it catches only a launch that bypasses them'
    ),
}


def refusal_coverage_problems(
    *, installed: set[str], reached: set[str], backstops: set[str]
) -> list[str]:
    """Say which installed refusals are unproven: neither reached nor a backstop, or stale.

    Args:
        installed: The refusals the probe installed on this host.
        reached: The refusals at least one row reached.
        backstops: The refusals listed as backstops (some are not installed on every host).

    Returns:
        One line per problem, empty when every installed refusal is proven or a backstop.
    """
    unreached = [
        f'{refusal}: installed but reached by no row and not a listed backstop'
        for refusal in sorted(installed - reached - backstops)
    ]
    stale = [
        f'{refusal}: listed as a backstop but reached by a row'
        for refusal in sorted(backstops & reached)
    ]
    return unreached + stale


def test_every_listed_start_api_has_a_call_in_the_page_probes_check():
    """A start API added to the static guard's lists needs a call the page probe must refuse."""
    assert set(BROWSER_STARTER_CALLS) == listed_starters()


def test_the_page_probe_refuses_every_listed_start_api():
    """Each start API the static guard lists is refused on the page probe's faked page."""
    calls = starter_calls_on_this_platform()

    refusals = refusals_on_the_browsers_platform(calls=calls)

    assert set(refusals.refused) == set(calls)
    assert refusals.not_refused_endings == {}
    assert [key for key, refused in refusals.refused.items() if not refused] == []


def test_the_page_probe_refuses_every_listed_start_api_on_a_host_without_posixsubprocess():
    """A host without ``_posixsubprocess`` (win32) has every listed start API refused too.

    Under the faked platform a pool's first SemLock takes its POSIX branch and launches the
    resource tracker; on win32 the launch's ``import _posixsubprocess`` failed before any refusal,
    so the pool rows were not refused (#347's Windows CI run, 47 of 50).
    """
    calls = starter_calls_on_this_platform()

    refusals = refusals_on_the_browsers_platform(
        calls=calls, model_a_host_without_posixsubprocess=True
    )

    assert set(refusals.refused) == set(calls)
    assert refusals.not_refused_endings == {}
    assert refusals.imported_after_the_fake == []


def test_every_refusal_the_page_probe_installs_is_reached_or_a_listed_backstop():
    """Each refusal is proven by a row that reaches it, or is a backstop listed with its reason."""
    refusals = refusals_on_the_browsers_platform(calls=starter_calls_on_this_platform())

    problems = refusal_coverage_problems(
        installed=set(refusals.installed_refusals),
        reached=set(refusals.reached_refusal.values()),
        backstops=set(BROWSER_BACKSTOP_REFUSALS),
    )

    assert problems == []


def test_the_refusal_coverage_check_flags_an_unreached_refusal_and_a_stale_backstop():
    """The check can fail both ways: unreached and unlisted, or listed yet reached."""
    problems = refusal_coverage_problems(
        installed={'reached.start', 'unreached.start', 'stale.start', 'backstop.start'},
        reached={'reached.start', 'stale.start'},
        backstops={'stale.start', 'backstop.start', 'other_platform.start'},
    )

    assert problems == [
        'unreached.start: installed but reached by no row and not a listed backstop',
        'stale.start: listed as a backstop but reached by a row',
    ]


def test_the_page_probe_imports_what_it_patches_before_it_fakes_the_page():
    """The patched standard-library modules make their import-time choices on the desktop.

    Imported under the faked platform, asyncio would pick its Unix event loop and subprocess and
    multiprocessing their POSIX branches on Windows.
    """
    refusals = refusals_on_the_browsers_platform(calls={})

    assert refusals.imported_after_the_fake == []


def test_a_call_that_starts_nothing_is_not_counted_as_refused():
    """The check can fail: a call that reaches no refusal is reported as not refused."""
    refusals = refusals_on_the_browsers_platform(calls={'print': 'print()', 'missing': 'nothing'})

    assert refusals.refused == {'print': False, 'missing': False}
    assert refusals.reached_refusal == {}
    assert refusals.not_refused_endings == {
        'print': 'no exception',
        'missing': "NameError: name 'nothing' is not defined",
    }


@pytest.mark.parametrize('game', sorted(GAMES))
def test_every_browser_game_starts_no_thread_or_process_on_a_page(game: str):
    """A game run as a page runs it starts no thread or process, lazily imported paths included.

    The static guards read only what loads with a page's modules; this runs each game, on the
    browser's platform from before its first import, through ``start_async`` as browser/boot.py
    does, with every start made to fail, so a start behind a function-level import fails here.

    Not covered: boot.py's install steps (clipboard, user files, disk-save observer, font client,
    Masterhub bridge, frame probe), which need Pyodide's js module, and any input: each game runs
    its default start only, as ``BROWSER_RUN_PROBE``'s comment says.
    """
    specification = GAMES[game]

    run = run_on_the_browsers_platform(
        module=specification.module, scene_class=specification.scene_class, command=game
    )

    assert run.started == []
    assert (run.exit_code, run.ticks) == (ExitCode.SUCCESS, BROWSER_RUN_TICKS)


# A game whose first frame makes a start behind an import inside a function, which the static
# scan does not see (written to tmp_path; never imported by this process). The start is on line 11
PLANTED_LAZY_START_GAME = """
from glitchygames.scenes import Scene


class PlantedLazyStartGame(Scene):
    NAME = 'PlantedLazyStartGame'

    def dt_tick(self, dt):
        import {module}

        {start}
"""
PLANTED_LAZY_START_LINE: Final[int] = 11


@pytest.mark.parametrize(
    ('kind', 'module', 'start'),
    [
        ('thread', 'threading', 'threading.Thread(target=print).start()'),
        ('process', 'subprocess', "subprocess.run(['true'], check=False)"),
        ('process', 'multiprocessing', 'multiprocessing.Process(target=print).start()'),
    ],
    ids=['thread', 'subprocess-run', 'multiprocessing-process'],
)
def test_a_planted_lazy_start_fails_the_run_on_a_page(kind, module, start, tmp_path):
    """A start behind a function-level import is caught, with the line that makes it."""
    game_file = tmp_path / 'planted_lazy_start_game.py'
    game_file.write_text(PLANTED_LAZY_START_GAME.format(module=module, start=start))

    run = run_on_the_browsers_platform(
        module='planted_lazy_start_game',
        scene_class='PlantedLazyStartGame',
        command='planted-lazy-start-game',
        search_directory=tmp_path,
    )

    assert run.started[:1] == [f'{kind} from {game_file}:{PLANTED_LAZY_START_LINE} (dt_tick)']
    assert run.exit_code != ExitCode.SUCCESS


# A game that starts a thread while it is imported, only when the platform already reads as the
# browser's then (the start is on line 9, refused and caught, so the game still runs)
PLANTED_IMPORT_TIME_START_GAME = """
import sys
import threading

from glitchygames.scenes import Scene

if sys.platform == 'emscripten':
    try:
        threading.Thread(target=print).start()
    except RuntimeError:
        pass


class PlantedImportTimeStartGame(Scene):
    NAME = 'PlantedImportTimeStartGame'
"""
PLANTED_IMPORT_TIME_START_LINE: Final[int] = 9


def test_a_game_is_imported_on_the_browsers_platform_with_its_starts_refused(tmp_path):
    """The page is faked before the game's import: import-time gates and starts are a page's."""
    game_file = tmp_path / 'planted_import_time_start_game.py'
    game_file.write_text(PLANTED_IMPORT_TIME_START_GAME)

    run = run_on_the_browsers_platform(
        module='planted_import_time_start_game',
        scene_class='PlantedImportTimeStartGame',
        command='planted-import-time-start-game',
        search_directory=tmp_path,
    )

    assert run.started == [f'thread from {game_file}:{PLANTED_IMPORT_TIME_START_LINE} (<module>)']


def test_the_games_site_is_stamped_with_its_commit_and_its_games(tmp_path, mocker):
    """``all`` stamps the site: the docs publish it only when it is the deploying commit's."""
    mocker.patch.object(build_browser_bundle, 'write_bundle')
    mocker.patch.object(build_browser_bundle, 'repository_commit', return_value=COMMIT)
    site = tmp_path / 'site'

    build_browser_bundle.write_site(
        output_directory=site,
        wheel_path=tmp_path / WHEEL_NAME,
        fetched=stand_in_fetched_files(directory=tmp_path),
    )

    stamp = json.loads((site / build_browser_bundle.SITE_STAMP_NAME).read_text())
    assert stamp == {'commit': COMMIT, 'games': list(GAMES)}
    assert 'zombies-aint-my-neighbors' in stamp['games']


def test_the_repository_commit_is_heads(tmp_path):
    """The stamp's commit is the repository's HEAD, as git names it."""
    returncode, head = run_git(arguments=['rev-parse', 'HEAD'], directory=REPOSITORY_DIRECTORY)

    assert returncode == 0
    assert build_browser_bundle.repository_commit() == head.strip()


def test_a_commit_git_cannot_name_stops_the_build(mocker):
    """No stamp is better than a wrong one: the build stops, naming git's complaint."""
    mocker.patch.object(build_browser_bundle, 'run_git', return_value=(128, 'fatal: not a repo\n'))

    with pytest.raises(
        build_browser_bundle.CommitUnreadableError, match=r'git rev-parse HEAD failed.*not a repo'
    ):
        build_browser_bundle.repository_commit()


def unpacked_bundle(*, game: str, directory: Path) -> Path:
    """Build a game's bundle (with a stand-in wheel) and unpack its archives, as PyScript does.

    Returns:
        The directory the archives were unpacked into, as the page's working directory holds
        them.

    """
    wheel_path = directory / WHEEL_NAME
    wheel_path.write_bytes(b'')
    site = directory / 'site'
    build_browser_bundle.write_bundle(
        game=game,
        output_directory=site,
        wheel_path=wheel_path,
        fetched=stand_in_fetched_files(directory=directory),
        arguments=[],
    )
    unpacked = directory / 'unpacked'
    for archive_path in sorted(site.glob('*.zip')):
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(unpacked)
    return unpacked


@pytest.mark.parametrize('game', sorted(GAMES))
def test_each_bundle_names_its_games_command_as_the_installed_game_does(game: str, tmp_path):
    """Unpacked, a game's bundle holds its console script, pointing where the installed one does.

    An inner game finds the game it replays by its command (``game_entry_point``), in the
    installed package metadata. The bundle unpacks the packages without installing them, so it
    must carry that metadata itself: without it the attract demo failed at once in the browser
    and the idle loop showed only the intro.
    """
    unpacked = unpacked_bundle(game=game, directory=tmp_path)

    bundled_commands = {
        entry_point.name: entry_point.value
        for distribution in importlib.metadata.distributions(path=[str(unpacked)])
        for entry_point in distribution.entry_points.select(group='console_scripts')
    }

    assert bundled_commands.get(game) == game_entry_point(console_script=game).value


def browser_distributions() -> set[str]:
    """Return the canonical names of the distributions a browser page has installed.

    Returns:
        The bundle's pygame-ce wheel's and PYODIDE_PACKAGES' with every distribution they
        require (extras and other platforms' markers left out), recursively.

    """
    names: set[str] = set()
    pending = ['pygame-ce', *PYODIDE_PACKAGES]
    while pending:
        name = canonical_distribution_name(name=pending.pop())
        if name in names:
            continue
        names.add(name)
        for requirement_text in importlib.metadata.requires(name) or []:
            requirement = Requirement(requirement_text)
            if requirement.marker is None or requirement.marker.evaluate({'extra': ''}):
                pending.append(requirement.name)
    return names


# Run in a child Python: see only the distributions the browser has (the unpacked bundle's and
# the installed browser_distributions'), with the unpacked bundle first on sys.path, then find a
# game by its command as an inner game does and load its entry point from the bundle
BROWSER_COMMAND_PROBE = """
import importlib.machinery, json, re, sys
from pathlib import Path

bundle = Path(sys.argv[1]).resolve()
allowed = set(json.loads(sys.argv[2]))
command = sys.argv[3]
sys.path.insert(0, str(bundle))
find_every_distribution = importlib.machinery.PathFinder.find_distributions


def find_the_browsers_distributions(*args, **kwargs):
    for distribution in find_every_distribution(*args, **kwargs):
        in_bundle = Path(distribution.locate_file('')).resolve() == bundle
        name = re.sub(r'[-_.]+', '-', distribution.metadata['Name'] or '').lower()
        if in_bundle or name in allowed:
            yield distribution


importlib.machinery.PathFinder.find_distributions = staticmethod(find_the_browsers_distributions)

from glitchygames.replay.tools.children import game_entry_point

try:
    entry_point = game_entry_point(console_script=command)
except KeyError:
    print(f'{command}: no command of that name in the bundle')
    sys.exit(1)
entry_point.load()
module_file = Path(sys.modules[entry_point.module].__file__).resolve()
if not module_file.is_relative_to(bundle):
    print(f'{command}: {entry_point.value} loaded from {module_file}, not the bundle')
    sys.exit(1)
"""


@pytest.mark.parametrize('game', sorted(GAMES))
def test_every_browser_game_is_found_by_its_command_with_only_the_bundle(game: str, tmp_path):
    """In the browser's Python, a game's command finds the game, loaded from the bundle.

    The sibling of the import check above, for what is looked up at run time rather than
    imported: package metadata. A child Python sees only the distributions the page has, the
    unpacked bundle first on its path, and finds the game by its command as an inner game does
    (``game_entry_point``, then ``load``). On the desktop the installed metadata answers; the
    attract demo failed in the browser because the bundle carried none.
    """
    unpacked = unpacked_bundle(game=game, directory=tmp_path)

    result = run_command(
        command=[
            sys.executable,
            '-c',
            BROWSER_COMMAND_PROBE,
            str(unpacked),
            json.dumps(sorted(browser_distributions())),
            game,
        ],
        environment=os.environ,
        timeout_seconds=120,
        capture_output=OutputCapture.TOGETHER,
    )

    assert result.returncode == 0, result.stdout


def repository_with_an_unchecked_out_submodule(*, tmp_path: Path) -> Path:
    """Return a clone of a repository whose submodule third_party/pygame-ce is left empty.

    As ``git worktree add`` leaves it: the folder exists, nothing is checked out in it. The
    submodule is a local repository, so git's file protocol is allowed in a HOME of the test's
    own (git refuses local submodules by default since 2.38.1).

    Returns:
        The clone.

    """
    submodule = tmp_path / 'pygame-ce-origin'
    submodule.mkdir()
    (submodule / 'build.sh').write_bytes(b'echo build\n')
    git(arguments=['init', '--quiet'], directory=submodule)
    git(arguments=['add', '.'], directory=submodule)
    git(
        arguments=['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 's'],
        directory=submodule,
    )
    origin = tmp_path / 'origin'
    origin.mkdir()
    git(arguments=['init', '--quiet'], directory=origin)
    git(
        arguments=[
            '-c',
            'protocol.file.allow=always',
            'submodule',
            'add',
            '--quiet',
            submodule.as_uri(),
            'third_party/pygame-ce',
        ],
        directory=origin,
    )
    git(
        arguments=['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'o'],
        directory=origin,
    )
    clone = tmp_path / 'clone'
    git(arguments=['clone', '--quiet', origin.as_uri(), str(clone)], directory=tmp_path)
    return clone


class TestTheSubmoduleIsCheckedOut:
    """Without --wheel the build needs pygame-ce, which a new worktree has not checked out."""

    def test_an_empty_submodule_is_checked_out(self, tmp_path, monkeypatch, capsys):
        """A new worktree's empty third_party/pygame-ce is checked out at the recorded commit.

        Once, nox -s browser in a new worktree failed with FileNotFoundError on the submodule's
        build script, after naming the outer repository's commit as pygame-ce's.
        """
        clone = repository_with_an_unchecked_out_submodule(tmp_path=tmp_path)
        home = tmp_path / 'home'
        home.mkdir()
        (home / '.gitconfig').write_text('[protocol "file"]\n\tallow = always\n')
        monkeypatch.setenv('HOME', str(home))
        submodule_directory = clone / 'third_party' / 'pygame-ce'
        assert submodule_directory.is_dir()
        assert not (submodule_directory / 'build.sh').exists()

        checked_out = check_out_submodule(
            pygame_ce_directory=submodule_directory, repository_directory=clone
        )

        assert checked_out is True
        assert (submodule_directory / 'build.sh').is_file()
        assert 'third_party/pygame-ce is not checked out' in capsys.readouterr().out

    def test_a_checked_out_submodule_is_left_alone(self, tmp_path, mocker):
        """No git call when the submodule's .git marker is there."""
        submodule_directory = tmp_path / 'third_party' / 'pygame-ce'
        submodule_directory.mkdir(parents=True)
        (submodule_directory / '.git').write_text('gitdir: elsewhere\n')
        run_git = mocker.patch.object(build_browser_bundle, 'run_git')

        checked_out = check_out_submodule(
            pygame_ce_directory=submodule_directory, repository_directory=tmp_path
        )

        assert checked_out is True
        run_git.assert_not_called()

    def test_a_failed_check_out_says_what_to_do_and_the_build_exits_1(
        self, tmp_path, mocker, capsys
    ):
        """A failed git call is reported with the command to run, or --wheel; nothing is built."""
        git(arguments=['init', '--quiet'], directory=tmp_path)  # no such submodule recorded
        submodule_directory = tmp_path / 'third_party' / 'pygame-ce'
        submodule_directory.mkdir(parents=True)
        mocker.patch.object(build_browser_bundle, 'REPOSITORY_DIRECTORY', tmp_path)
        mocker.patch.object(build_browser_bundle, 'PYGAME_CE_DIRECTORY', submodule_directory)
        build_wheel = mocker.patch.object(build_browser_bundle, 'build_wheel')

        exit_code = main(['paddleslap', '--output', str(tmp_path / 'site')])

        assert exit_code == 1
        build_wheel.assert_not_called()
        output = capsys.readouterr().out
        assert 'Could not check out third_party/pygame-ce' in output
        assert 'git submodule update --init third_party/pygame-ce' in output
        assert '--wheel' in output


class PageChrome(HTMLParser):
    """What a game's page holds beside its canvas: each element's tag, id, attributes, parents."""

    def __init__(self) -> None:
        """Start with an empty page."""
        super().__init__()
        self.open_ids: list[str] = []
        self.elements: list[tuple[str, dict[str, str | None], tuple[str, ...], str]] = []
        self._open_elements: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Note the element and which ids it is inside."""
        attributes = dict(attrs)
        if tag in {'meta', 'link', 'br', 'img', 'input'}:
            return  # void elements have no end tag
        self._open_elements.append(len(self.elements))
        self.elements.append((tag, attributes, tuple(self.open_ids), ''))
        self.open_ids.append(attributes.get('id') or '')

    def handle_endtag(self, tag: str) -> None:
        """Leave the element."""
        del tag
        self.open_ids.pop()
        self._open_elements.pop()

    def handle_data(self, data: str) -> None:
        """Add text to the innermost open element."""
        if self._open_elements:
            index = self._open_elements[-1]
            tag, attributes, parents, text = self.elements[index]
            self.elements[index] = (tag, attributes, parents, text + data)


@pytest.mark.parametrize('game', sorted(GAMES))
def test_every_game_page_has_the_clear_saved_data_button_beside_the_title(game: str) -> None:
    """Each game's built page has one disabled button, outside the canvas, by the game's title.

    The owner (2026-12-28): a button on each game's page that deletes the glitchygames data in
    the browser, for testing. It is page chrome (never inside the canvas's frame), starts
    disabled (the page enables it once the storage is mounted: browser_storage.py) and sits in
    the same header as the game's title.
    """
    template = (build_browser_bundle.BROWSER_DIRECTORY / 'index.html').read_text(encoding='utf-8')
    chrome = PageChrome()
    chrome.feed(render_page(template=template, game=game))

    buttons = [element for element in chrome.elements if element[1].get('id') == 'clear-saved-data']
    assert len(buttons) == 1
    tag, attributes, parents, text = buttons[0]
    assert tag == 'button'
    assert attributes.get('type') == 'button'
    assert 'disabled' in attributes
    assert text == 'Clear saved data'
    assert 'frame' not in parents
    (title,) = [element for element in chrome.elements if element[1].get('id') == 'game-title']
    assert title[3] == GAMES[game].title
    assert title[2] == parents
