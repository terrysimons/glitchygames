"""Nox session definitions for linting, testing, security scanning, and benchmarks."""

import argparse
import ast
import contextlib
import dataclasses
import hashlib
import importlib.util
import json
import os
import platform
import re
import secrets
import shlex
import shutil
import socket
import sys
import tempfile
import time
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import nox
from nox.command import CommandFailed

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
    from types import ModuleType

# Importing this file changes nothing in the process (tests import it:
# test_importing_the_noxfile_leaves_the_environment_alone). Each session sets the environment of
# the commands it runs; CircleCI puts uv on PATH itself.

# Use uv as the venv backend so nox sessions get their own isolated venvs
# managed by uv, without touching the project's .venv.
nox.options.default_venv_backend = 'uv'

# The docs site's configuration, named on every mkdocs command line: mkdocs.yml is a link to it,
# which Windows may check out as a one-line text file (tests/test_workspace_config.py)
_DOCS_CONFIGURATION = 'zensical.yml'
# The font cache the test sessions fill before their tests (_fill_font_cache) and the suite
# reads, read-only (tests/filled_font_cache.py: decision 14 of
# plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md). GLITCHYGAMES_FILLED_FONT_CACHE_FOLDER
# names it, read by one reader the harness shares (tests/filled_font_cache_folder.py): unset or
# empty, the repository's .cache/font-cache, which CircleCI keeps between runs
# (continue_config.yml's restore-font-cache-* and save-font-cache-*); a folder outside the
# checkout that survives runs on a machine that keeps no CircleCI cache (the Raspberry Pi jobs)
_REPOSITORY = Path(__file__).resolve().parent
# The one reader of the folder's variable, which the harness imports too: loaded from its file,
# as nox puts no repository folder on sys.path and nothing is installed when the noxfile loads
# (it uses the standard library only)
_FILLED_FONT_CACHE_FOLDER_READER_PATH = _REPOSITORY / 'tests' / 'filled_font_cache_folder.py'


def _filled_font_cache_folder_reader() -> ModuleType:
    """Load tests/filled_font_cache_folder.py, the folder's one reader, from its file.

    Returns:
        The module.

    Raises:
        RuntimeError: If Python cannot load it.

    """
    specification = importlib.util.spec_from_file_location(
        'filled_font_cache_folder', _FILLED_FONT_CACHE_FOLDER_READER_PATH
    )
    if specification is None or specification.loader is None:
        message = f'Cannot load {_FILLED_FONT_CACHE_FOLDER_READER_PATH}'
        raise RuntimeError(message)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


_FILLED_FONT_CACHE_FOLDER_READER = _filled_font_cache_folder_reader()
DEFAULT_FILLED_FONT_CACHE_FOLDER: Path = (
    _FILLED_FONT_CACHE_FOLDER_READER.DEFAULT_FILLED_FONT_CACHE_FOLDER
)
filled_font_cache_folder: Callable[..., Path] = (
    _FILLED_FONT_CACHE_FOLDER_READER.filled_font_cache_folder
)
# What CircleCI's save keys the folder on (nox -s font-cache-manifest, after a fill that
# succeeded): the fill tool's version and every file the folder holds, so whatever changes what
# the fill downloads (a game's new declaration, a re-recorded golden, a new pin, a new fill tool)
# makes a new key (Task 18 review, I1). From the repository, beside the folder
FILLED_FONT_CACHE_MANIFEST = Path('.cache') / 'font-cache-manifest.txt'
# The fill tool, by its sources (a folder: its own modules): its version in the manifest
FONT_CACHE_FILL_TOOL_SOURCES = (
    Path('src/glitchygames/fonts'),
    Path('src/glitchygames/replay/tools/font_cache_tools.py'),
)
_FONT_CACHE_ROOT_VARIABLE = 'GLITCHYGAMES_FONT_CACHE_ROOT'
# The sessions that run the engine's tests, each filling the font cache before them
# (tests/test_ci_config.py finds every session running pytest and every CircleCI job running one
# of these, which restores the cache before it and saves it after)
FONT_CACHE_FILLING_SESSIONS = (
    'test',
    'test-random',
    'test-markdown',
    'performance-test',
    'compare-drivers',
    'test-linux-x11',
)
# The fill: with no game, every project game's declared fonts, the engine's core faces and every
# font the goldens and bundled demos record (glitchygames/replay/tools/font_cache_tools.py)
_FONT_CACHE_FILL = ('glitchygames', 'font-cache-fill')
# The engine's pending ledger when [tool.glitchygames] names none (glitchygames/replay/tools/
# settings.py: ProjectSettings.pending_ledger; tests/test_ci_config.py keeps the two equal)
_DEFAULT_PENDING_LEDGER = '.glitchygames/pending-ledger.jsonl'

_CODE_DIRS = [
    'noxfile.py',
    'src/glitchygames',
    'src/games/mr-muncher',
    'src/games/brave-adventurer',
    'src/games/clockwork-keep',
    'src/games/paddleslap',
    'src/games/drawing-fire',
    'src/games/zombies-aint-my-neighbors',
    'src/demos/dt-demo',
    'src/demos/joystick-demo',
    'src/demos/mascot-demo',
    'src/demos/mascot-demo-art',
    'src/demos/sound-board-demo',
    'src/demos/text-input-demo',
    'src/apps/bitmappy',
    'scripts',
    'tests',
    # The browser page's own modules, copied into each bundle (the owner, 2026-12-08)
    'browser',
    # The website's CDK app and publisher: its own uv project
    # (docs/specs/2026-10-27-glitchy-games-website-design.md), formatted and linted by the same ruff
    # rules
    'infra',
    # Files that sat outside ruff's include list, so no gate saw them (the owner, 2026-12-19: ruff
    # 0.17's RUF201 left 128 findings in pyproject.toml; an `include` of only *.py globs replaces
    # ruff's default, which has pyproject.toml and *.pyi). tests/test_ruff_scope.py keeps every
    # tracked .py, .pyi and pyproject.toml file inside [tool.ruff] include
    'pyproject.toml',
    'conftest.py',
    'vulture_whitelist.py',
    'typings',
    'ansible',
    'src/quicklook',
]
# The source packages vulture and bandit scan: the engine's and each workspace member's (every
# package in a member's src/ is its wheel's: tests/test_workspace_config.py). Listed here, not read
# from scripts/workspace_packages.py, for the reason _MEMBER_DISTRIBUTIONS gives;
# tests/test_workspace_config.py keeps it complete
_SOURCE_PACKAGE_DIRS = [
    'src/glitchygames',
    'src/games/mr-muncher/src/mr_muncher',
    'src/games/brave-adventurer/src/brave_adventurer_core',
    'src/games/brave-adventurer/src/brave_adventurer',
    'src/games/brave-adventurer/src/brave_adventurer_papyrus',
    'src/games/brave-adventurer/src/brave_adventurer_modes',
    'src/games/clockwork-keep/src/clockwork_keep',
    'src/games/paddleslap/src/paddleslap',
    'src/games/drawing-fire/src/drawing_fire',
    'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors',
    'src/demos/dt-demo/src/dt_demo',
    'src/demos/joystick-demo/src/joystick_demo',
    'src/demos/mascot-demo/src/mascot_demo',
    'src/demos/mascot-demo-art/src/mascot_demo_art',
    'src/demos/sound-board-demo/src/sound_board_demo',
    'src/demos/text-input-demo/src/text_input_demo',
    'src/apps/bitmappy/src/bitmappy',
]
# The workspace members' distributions (pyproject.toml [tool.uv.workspace]). Listed here, not read
# through scripts/workspace_packages.py: CI runs nox as a uv tool, whose interpreter has neither
# pydantic nor the engine; tests/test_workspace_config.py keeps the list equal to the workspace
_MEMBER_DISTRIBUTIONS = [
    'mr-muncher',
    'brave-adventurer',
    'clockwork-keep',
    'paddleslap',
    'drawing-fire',
    'zombies-aint-my-neighbors',
    'dt-demo',
    'joystick-demo',
    'mascot-demo',
    'mascot-demo-art',
    'sound-board-demo',
    'text-input-demo',
    'bitmappy',
]


# ---------------------------------------------------------------------------
# Helper functions (reusable logic, not sessions themselves)
# ---------------------------------------------------------------------------


# What keeps a Mac awake while a session runs the suite (`_run_awake`): caffeinate's -i (no idle
# sleep) and -s (no system sleep: honored on AC power only). Neither stops a lid-close sleep on
# battery (bugs/2026-12-11-a-host-sleep-failed-two-gate-tests.md); tests/host_sleep_guard.py names
# that case in the failing tests' reports
_STAY_AWAKE_PROGRAM = 'caffeinate'
_STAY_AWAKE_OPTIONS = ('-i', '-s')
# How the command runs awake, under sh: caffeinate ($1) starts in the background asserting on
# behalf of the shell's own pid (-w "$$"), and the shell then becomes the command (exec), so the
# process nox started, signals and stops is the command itself, as without caffeinate (a
# caffeinate in front would take nox's final SIGKILL and leave pytest running). caffeinate ends
# when that pid ends, however it ends; the command's exit status is the session's
_STAY_AWAKE_SCRIPT = f'"$1" {" ".join(_STAY_AWAKE_OPTIONS)} -w "$$" & shift; exec "$@"'


def _stay_awake_program(*, platform: str = sys.platform) -> str | None:
    """Return caffeinate's path on a Mac that has it; None elsewhere.

    Args:
        platform: ``sys.platform``. Only ``darwin``: Linux's unrelated ``caffeinate`` (the
            caffeine package) takes other options.

    Returns:
        The program's path, or None (not macOS, or no caffeinate on PATH).

    """
    if platform != 'darwin':
        return None
    return shutil.which(_STAY_AWAKE_PROGRAM)


def _run_awake(
    session: nox.Session,
    *command: str,
    env: Mapping[str, str | None] | None = None,
    success_codes: Iterable[int] | None = None,
    external: bool | None = None,
    platform: str = sys.platform,
) -> bool | None:
    """Run a command that runs the suite, keeping a Mac awake until it ends (``session.run``).

    The one path by which every suite-running session (test, test-random, compare-drivers,
    performance-test, test-markdown, and the Docker runs of test-linux-x11 and test-linux-ci) and
    test-ai-service, the local AI service's own tests, run their ``pytest``;
    tests/test_ci_config.py holds every ``pytest`` run in this file to it
    (infra-test's own project excepted). Elsewhere than macOS, or without caffeinate, the
    command is run as given. On macOS with caffeinate it runs through ``_STAY_AWAKE_SCRIPT``:
    nox's Ctrl-C, SIGTERM and SIGKILL reach the command itself, and caffeinate ends with it.

    A command that is not external must be the session environment's own, on every OS (the
    owner, 2026-12-11): a session whose environment lacks ``pytest`` fails rather than run another
    one from PATH (the project's editable one, where ``nox -s test`` promises the built wheel).
    nox by default only warns there, so off the Mac the run gets nox's ``external='error'``; on
    the Mac the command is looked up in ``session.bin_paths`` as nox does and the session fails
    if it is missing, then run by its path. It cannot stop a lid-close sleep on battery
    (tests/host_sleep_guard.py names that case).

    Args:
        session: The nox session.
        command: The command, as ``session.run`` takes it.
        env: ``session.run``'s environment overrides.
        success_codes: ``session.run``'s exit codes that count as success.
        external: True for a program outside the session's environment (``uv``, ``docker``);
            otherwise the program must be in it (nox's ``'error'``). The sh that runs a command
            awake is always external.
        platform: ``sys.platform`` (``_stay_awake_program``); given only by tests, to run the
            macOS path on any host.

    Returns:
        What ``session.run`` returns.

    """
    program = _stay_awake_program(platform=platform)
    if program is None:
        return session.run(
            *command,
            env=env,
            success_codes=success_codes,
            external=True if external is True else 'error',
        )
    first, *rest = command
    bin_paths = session.bin_paths
    if external is not True and bin_paths:
        resolved = shutil.which(first, path=os.pathsep.join(bin_paths))
        if resolved is None:
            session.error(
                f"{first} is not installed in the session's environment ({', '.join(bin_paths)}): "
                'refusing to run another one from PATH'
            )
        first = resolved
    return session.run(
        'sh',
        '-c',
        _STAY_AWAKE_SCRIPT,
        'sh',
        program,
        first,
        *rest,
        env=env,
        success_codes=success_codes,
        external=True,
    )


def _install_from_lockfile(session: nox.Session, *, all_extras: bool = True) -> None:
    """Install the project into the session's venv exactly as uv.lock pins it.

    ``uv sync --frozen`` never re-resolves, so every session, local or CI, on every OS, runs
    the locked versions (installing ``.[api,dev,docs]`` with pip-style resolution picked the
    newest matching versions, so a new release of any dependency could change what CI tested
    without the lockfile changing). ``--no-editable`` installs the built package, as before,
    not the source tree. ``--all-packages`` installs the workspace members too.

    Args:
        session: The nox session whose venv to fill.
        all_extras: Every extra (dev, docs, api) when True; the runtime dependencies only
            when False.

    """
    session.run_install(
        'uv',
        'sync',
        '--frozen',
        '--no-editable',
        '--all-packages',
        # A reused venv keeps an installed project whose version is unchanged, so a module added
        # since would be missing (the docs build imported glitchygames.code_tree): reinstall it,
        # and every workspace member, which is kept the same way
        '--reinstall-package',
        'glitchygames',
        *(
            argument
            for distribution in _MEMBER_DISTRIBUTIONS
            for argument in ('--reinstall-package', distribution)
        ),
        *(['--all-extras'] if all_extras else []),
        env={'UV_PROJECT_ENVIRONMENT': session.virtualenv.location},
    )


def _format_code(session: nox.Session) -> None:
    """Format Python code with ruff (import sorting + black-style formatting)."""
    for target in _CODE_DIRS:
        session.run('ruff', 'check', '--select', 'I', '--fix', target)
    for target in _CODE_DIRS:
        session.run('ruff', 'format', target)


def _check_code_format(session: nox.Session) -> None:
    """Check the code's import order and formatting with ruff, failing on a difference."""
    for target in _CODE_DIRS:
        session.run('ruff', 'check', '--select', 'I', target)
    for target in _CODE_DIRS:
        session.run('ruff', 'format', '--check', target)


def _taplo_has_no_wheel() -> bool:
    """Whether this is Linux on ARM, where pyproject.toml's marker leaves taplo uninstalled.

    Returns:
        True on Linux ARM: taplo has no wheel there and its sdist fails to build.

    """
    return sys.platform == 'linux' and platform.machine() == 'aarch64'


def _format_toml(session: nox.Session) -> None:
    """Format TOML files with taplo."""
    if _taplo_has_no_wheel():
        session.log('taplo has no Linux ARM wheel; skipping TOML formatting.')
        return
    session.run('taplo', 'format', external=True)


def _check_toml_format(session: nox.Session) -> None:
    """Check the TOML files' formatting with taplo, failing on a difference."""
    if _taplo_has_no_wheel():
        session.log('taplo has no Linux ARM wheel; skipping the TOML format check.')
        return
    session.run('taplo', 'format', '--check', external=True)


def _lint_code(session: nox.Session) -> None:
    """Lint Python code with ruff."""
    session.run('ruff', 'check', *_CODE_DIRS)


def _lint_docs(session: nox.Session) -> None:
    """Lint documentation with mkdocs strict build.

    A local build: the complexity graphs are not generated (a placeholder stands in for them;
    only ``docs-deploy`` measures the history, scripts/mkdocs_hooks.py).
    """
    session.run('mkdocs', 'build', '--strict', '--config-file', _DOCS_CONFIGURATION)


def _lint_yaml(session: nox.Session) -> None:
    """Lint YAML files with yamllint."""
    session.run('yamllint', '--strict', '.', external=True)


def _lint_circleci(session: nox.Session) -> None:
    """Validate CircleCI configuration."""
    if os.environ.get('CIRCLECI') == 'true':
        session.log(
            'Running inside CircleCI; skipping config validation'
            ' (agent binary does not support it).'
        )
        return
    if not shutil.which('circleci'):
        session.log('circleci CLI not found on PATH; skipping config validation.')
        return
    # Both: the setup configuration and the configuration it continues with
    session.run('circleci', 'config', 'validate', '.circleci/config.yml', external=True)
    session.run('circleci', 'config', 'validate', str(_CIRCLECI_CONFIG), external=True)


def _lint_github_actions(session: nox.Session) -> None:
    """Lint GitHub Actions workflows with actionlint."""
    if not Path('.github/workflows').is_dir():
        session.log('No .github/workflows/ directory found; skipping actionlint.')
        return
    if not shutil.which('actionlint'):
        session.log('actionlint not found on PATH; skipping.')
        return
    session.run('actionlint', external=True)


def _lint_toml(session: nox.Session) -> None:
    """Lint TOML files with taplo."""
    if _taplo_has_no_wheel():
        session.log('taplo has no Linux ARM wheel; skipping TOML lint.')
        return
    session.run('taplo', 'lint', external=True)


def _lint_dependencies(session: nox.Session) -> None:
    """Check for dependency issues with deptry."""
    session.run('deptry', '.')


def _lint_dead_code(session: nox.Session) -> None:
    """Detect dead code with vulture."""
    session.run('vulture', *_SOURCE_PACKAGE_DIRS, 'vulture_whitelist.py', '--min-confidence=80')


# The commit hook's large-file check (.pre-commit-config.yaml: over 5 MB stops a commit), run by
# CI over every tracked file: a commit made without the hooks (--no-verify, a clone that never
# installed them) is caught before review, not only by GitHub's 100 MB refusal (GH001), which
# forced four branches' history to be rewritten on 2026-12-06. One definition: pre-commit's own
# run of the hook as configured (its --maxkb and --enforce-all)
LARGE_FILES_HOOK = 'check-added-large-files'


def _lint_large_files(session: nox.Session) -> None:
    """Refuse a tracked file over the commit hook's size limit (pre-commit's large-file check)."""
    session.run(
        'pre-commit',
        'run',
        LARGE_FILES_HOOK,
        '--all-files',
        '--hook-stage',
        'pre-commit',
        '--color',
        'never',
    )


# The Python every other session runs on (format, lint, type checks, docs, security, benchmarks,
# builds, complexity, the timer report): 3.15, the development version (the owner, 2026-11-18:
# "Switch the builds over to 3.15", "Only 3.15 for macos too", "pin 3.15", "Also upgrade
# deploy-docs to 3.15"). The tools still target 3.14 (ruff's target-version, the type checkers'
# python-version), so code stays valid on the browser builds' Pyodide 314
PINNED_PYTHONS = ['3.15']


# ---------------------------------------------------------------------------
# Aggregate sessions
# ---------------------------------------------------------------------------


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='format')
def format_all(session: nox.Session) -> None:
    """Run all formatters (code + TOML)."""
    _install_from_lockfile(session)
    _format_code(session)
    _format_toml(session)


# CI's format step: nox -s format formats in place, so it always passed there (2026-11-23)
@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='format-check', default=False)
def format_check(session: nox.Session) -> None:
    """Check the code's and the TOML files' formatting, changing nothing; fails on a difference."""
    _install_from_lockfile(session)
    _check_code_format(session)
    _check_toml_format(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='lint')
def lint_all(session: nox.Session) -> None:
    """Run all linters (code, docs, YAML, TOML, deps, dead code, large files)."""
    _install_from_lockfile(session)
    _lint_code(session)
    _lint_docs(session)
    _lint_yaml(session)
    _lint_circleci(session)
    _lint_github_actions(session)
    _lint_toml(session)
    _lint_dependencies(session)
    _lint_dead_code(session)
    _lint_large_files(session)


# ---------------------------------------------------------------------------
# Individual format sessions
# ---------------------------------------------------------------------------


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='format-code', default=False)
def format_code(session: nox.Session) -> None:
    """Format Python code with ruff (import sorting + black-style formatting)."""
    _install_from_lockfile(session)
    _format_code(session)


@nox.session(venv_backend='none', name='format-toml', default=False)
def format_toml(session: nox.Session) -> None:
    """Format TOML files with taplo."""
    _format_toml(session)


# ---------------------------------------------------------------------------
# Individual lint sessions
# ---------------------------------------------------------------------------


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='lint-code', default=False)
def lint_code(session: nox.Session) -> None:
    """Lint Python code with ruff."""
    _install_from_lockfile(session)
    _lint_code(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='lint-docs', default=False)
def lint_docs(session: nox.Session) -> None:
    """Lint documentation with mkdocs strict build."""
    _install_from_lockfile(session)
    _lint_docs(session)


# git fetch's exit statuses a docs build accepts: fetched, or failed (offline, no remote, no
# gh-pages branch yet)
_GIT_FETCH_STATUSES = [0, 1, 128]


def _glitchygames(
    session: nox.Session, *arguments: str, environment: Mapping[str, str] | None = None
) -> None:
    """Run the engine's ``glitchygames`` command in the project's environment (``uv run``).

    The measurement tools (``measure``, ``clear-published``: glitchygames/replay/tools/
    measure.py) start each game as a child, whose rebaselines must run this checkout's packages
    (the project's editable install) to know their commit: a nox venv's built copy of a package
    cannot name it. The install is editable, the engine and every member (``--all-packages``;
    never ``--no-editable``, which only the test sessions' ``_install_from_lockfile`` passes):
    the bundled demos are found where the packages are installed (glitchygames/bundled_demos.py),
    so an editable install finds them in the repository and the ledger names them by their
    repository paths. The command runs in the repository, which it takes as the project
    (its ``[tool.glitchygames]``: the games, the ledgers). ``environment`` adds variables (the
    font cache fill's root).
    """
    session.run(
        'uv',
        'run',
        '--frozen',
        '--all-packages',
        'glitchygames',
        *arguments,
        external=True,
        # Unset (nox drops None): a session's own venv is not the project's, and uv would warn;
        # UV_NO_EDITABLE would make uv's sync of the project's environment build the packages
        env={'VIRTUAL_ENV': None, 'UV_NO_EDITABLE': None, **(environment or {})},
    )


def _filled_font_cache_environment() -> dict[str, str]:
    """Return the fill's environment for the tests' folder: its root, absolute.

    Returns:
        ``GLITCHYGAMES_FONT_CACHE_ROOT`` naming ``filled_font_cache_folder()``.

    """
    return {_FONT_CACHE_ROOT_VARIABLE: str(filled_font_cache_folder(environment=os.environ))}


def font_cache_fill_tool_digest(*, project_root: Path) -> str:
    """Return the fill tool's version: a SHA-256 of its sources' paths and text.

    Read as text (line endings as Python reads them), so one checkout gives one digest.

    Args:
        project_root: The repository.

    Returns:
        The digest, in hex.

    """
    digest = hashlib.sha256()
    for source in FONT_CACHE_FILL_TOOL_SOURCES:
        path = project_root / source
        files = sorted(path.glob('*.py')) if path.is_dir() else [path]
        for file in files:
            digest.update(file.relative_to(project_root).as_posix().encode())
            digest.update(file.read_text(encoding='utf-8').encode())
    return digest.hexdigest()


def font_cache_manifest_lines(*, folder: Path, project_root: Path) -> list[str]:
    """Return the manifest of a filled folder: the fill tool's version, then every file.

    Args:
        folder: The filled folder.
        project_root: The repository (the fill tool's sources).

    Returns:
        ``fill-tool <digest>``, then each file's path in the folder (``/``-separated), sorted.

    """
    files = sorted(
        path.relative_to(folder).as_posix() for path in folder.rglob('*') if path.is_file()
    )
    return [f'fill-tool {font_cache_fill_tool_digest(project_root=project_root)}', *files]


@nox.session(venv_backend='none', name='font-cache-manifest', default=False)
def font_cache_manifest(session: nox.Session) -> None:
    """Write what the filled font cache holds (``FILLED_FONT_CACHE_MANIFEST``): CircleCI's key.

    CircleCI's save-font-cache-* runs it right after its own fill step (``nox -s font-cache``,
    before the tests), and only when every step before succeeded: a failed fill fails that step,
    so a partial folder is never saved, and the tests never decide it. Its checksum is the save's
    key, so any change in what the fill left (or in the fill tool) saves
    a new cache, which the next run's restore (by prefix: the newest) starts from. Fails when
    the folder is not there.

    Usage:
        nox -s font-cache-manifest
    """
    folder = filled_font_cache_folder(environment=os.environ)
    if not folder.is_dir():
        session.error(f'No filled font cache at {folder}: the fill did not run (nox -s font-cache)')
    lines = font_cache_manifest_lines(folder=folder, project_root=_REPOSITORY)
    FILLED_FONT_CACHE_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    FILLED_FONT_CACHE_MANIFEST.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    session.log(f'{FILLED_FONT_CACHE_MANIFEST}: {len(lines) - 1} files; {lines[0]}')


def _fill_font_cache(session: nox.Session, *, runner: Sequence[str] = ()) -> bool:
    """Fill the tests' font cache before a session's tests: the only step that uses the network.

    ``glitchygames font-cache-fill`` into ``filled_font_cache_folder()``, which the suite then
    reads, read-only, with downloads off (tests/filled_font_cache.py). It is idempotent: a file
    already kept is not fetched again, so with CircleCI's restored folder (or a local one) it
    downloads only what a catalog change added. A failure (offline, a host down) does not stop
    the tests: the tests needing a face it could not fetch fail naming the fill, and the session
    then fails, saying so (``_font_cache_fill_failure``).

    Args:
        session: The session.
        runner: What runs a program in the session's environment: nothing for the session's own
            venv (``test``, ``performance-test``), ``uv run ...`` for another (``test-random``'s
            throwaway one). ``compare-drivers`` runs the project's (``_glitchygames``).

    Returns:
        Whether the fill succeeded.

    """
    try:
        session.run(
            *runner,
            *_FONT_CACHE_FILL,
            env=_filled_font_cache_environment(),
            external=bool(runner),
        )
    except CommandFailed:
        session.log(_font_cache_fill_failure())
        return False
    return True


def _font_cache_fill_failure() -> str:
    """Say that the tests' font cache fill failed, and what to run.

    Returns:
        The message.

    """
    return (
        f'The font cache fill failed (glitchygames font-cache-fill into '
        f'{filled_font_cache_folder(environment=os.environ)}; its output names each font and '
        'why): the tests needing '
        'a font it could not fetch fail naming it. Connect and run nox -s font-cache'
    )


@nox.session(venv_backend='none', name='font-cache', default=False)
def font_cache(session: nox.Session) -> None:
    """Fill the font cache the tests read (``.cache/font-cache``): the test sessions' first step.

    ``glitchygames font-cache-fill`` with no game: every project game's declared fonts, the
    engine's core faces and every font the goldens and bundled demos record, into
    ``filled_font_cache_folder()``, in the project's environment. Run it once before a plain
    ``pytest``: the suite reads the folder read-only and never downloads, and a test needing a
    face it lacks fails naming the fill (tests/filled_font_cache.py). Idempotent; the only step
    that uses the network. ``nox -s test``, ``test-random``, ``test-markdown``,
    ``compare-drivers`` and ``performance-test`` run it first themselves, and
    ``test-linux-x11``'s container does.

    Usage:
        nox -s font-cache
    """
    _glitchygames(session, *_FONT_CACHE_FILL[1:], environment=_filled_font_cache_environment())


def _pending_ledger_path() -> Path:
    """Return where measured rows wait to be published: ``[tool.glitchygames] pending-ledger``.

    Read from pyproject.toml here, not through the engine's settings: the noxfile runs outside
    the project's environment. A project without the key gets the engine's default
    (``_DEFAULT_PENDING_LEDGER``, glitchygames/replay/tools/settings.py ``pending_ledger``).

    Returns:
        The pending ledger's path, relative to the repository (nox runs from there).

    """
    configuration = tomllib.loads(Path('pyproject.toml').read_text(encoding='utf-8'))
    settings = configuration.get('tool', {}).get('glitchygames', {})
    return Path(settings.get('pending-ledger', _DEFAULT_PENDING_LEDGER))


# Where the performance pages' rows come from: scripts/generate_performance_graphs.py's
# ROW_SOURCE (RowSource.GIT_HISTORY until sub-plan 5's cutover, then RowSource.BUCKET). Read here
# without importing it (this file runs outside the project's environment), as the name of the
# RowSource member
_PERFORMANCE_ROW_SOURCE_SCRIPT = _REPOSITORY / 'scripts' / 'generate_performance_graphs.py'
_BUCKET_ROW_SOURCE = 'BUCKET'
# The synced copy of the performance bucket (scripts/performance_store.py DEFAULT_MIRROR), and the
# file a successful sync touches there: its time is when the copy was last synced
_PERFORMANCE_MIRROR = Path('.cache') / 'performance-rows'
_PERFORMANCE_SYNCED_MARKER = _PERFORMANCE_MIRROR / '.synced'
_PERFORMANCE_STORE = ('python', '-m', 'scripts.performance_store')
# The variable (a CircleCI project variable, never in a tracked file: it names the account) holding
# the performance read role's ARN, and the one CircleCI puts the job's OIDC identity in
_PERFORMANCE_READ_ROLE_VARIABLE = 'PERFORMANCE_READ_ROLE_ARN'
_OIDC_VARIABLE_NAME = 'CIRCLE_OIDC_TOKEN_V2'


def _performance_row_source() -> str:
    """Return the name of the ``RowSource`` member the performance pages are built from.

    Read from ``ROW_SOURCE`` in scripts/generate_performance_graphs.py (the one choice), with
    ``ast``: the noxfile runs outside the project's environment and imports none of it.

    Returns:
        ``GIT_HISTORY`` or ``BUCKET``.

    Raises:
        RuntimeError: ``ROW_SOURCE`` is not assigned a ``RowSource`` member there.

    """
    tree = ast.parse(_PERFORMANCE_ROW_SOURCE_SCRIPT.read_text(encoding='utf-8'))
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == 'ROW_SOURCE'
            and isinstance(node.value, ast.Attribute)
        ):
            return node.value.attr
    message = f'{_PERFORMANCE_ROW_SOURCE_SCRIPT} does not assign ROW_SOURCE a RowSource member'
    raise RuntimeError(message)


def _performance_read_environment(session: nox.Session, *, token_directory: Path) -> dict[str, str]:
    """Return the environment that signs the performance sync in with the read role (CircleCI).

    boto3 assumes ``AWS_ROLE_ARN`` with the OIDC token in ``AWS_WEB_IDENTITY_TOKEN_FILE``, as
    ``deploy-site`` does. The ARN comes from ``PERFORMANCE_READ_ROLE_ARN``; neither it nor the
    token is logged, and the token file is private to this user.

    Args:
        session: The session (it stops, naming the variable, when one is missing).
        token_directory: Where the token file goes.

    Returns:
        ``AWS_ROLE_ARN`` and ``AWS_WEB_IDENTITY_TOKEN_FILE``.

    """
    role_arn = os.environ.get(_PERFORMANCE_READ_ROLE_VARIABLE, '')
    if not role_arn:
        session.error(
            f'{_PERFORMANCE_READ_ROLE_VARIABLE} is not set: add it in CircleCI Project Settings > '
            "Environment Variables, set to the performance stack's PerformanceReadRoleArn output "
            '(infra/README.md)'
        )
    oidc_token = os.environ.get(_OIDC_VARIABLE_NAME, '')
    if not oidc_token:
        session.error(
            f'{_OIDC_VARIABLE_NAME} is not set: CircleCI gives every job an OIDC token unless '
            "the project's OIDC tokens are off (Project Settings)"
        )
    token_file = token_directory / 'performance-read-token'
    token_file.touch(mode=0o600)
    token_file.write_text(oidc_token, encoding='utf-8')
    return {'AWS_ROLE_ARN': role_arn, 'AWS_WEB_IDENTITY_TOKEN_FILE': str(token_file)}


def _sync_performance_rows(session: nox.Session) -> None:
    """Mirror the performance bucket into ``.cache/performance-rows``, with its placements.

    ``performance_store sync --include-placements``: only the docs build's sync fetches the
    placements manifest, with the read role (a measuring sync's write role cannot read it). On
    CircleCI the read role is assumed by OIDC (``--credentials web-identity``); elsewhere the
    ``glitchygames`` profile signs in (``aws login --region us-east-1 --profile glitchygames``).
    The account and bucket come from ``GLITCHYGAMES_AWS_ACCOUNT_ID`` and
    ``GLITCHYGAMES_PERFORMANCE_BUCKET``. A failed sync fails the session. Touches the mirror's
    ``.synced`` marker when it succeeds.

    Args:
        session: The session.

    """
    command = (*_PERFORMANCE_STORE, 'sync', '--include-placements')
    if os.environ.get('CIRCLECI') == 'true':
        with tempfile.TemporaryDirectory(prefix='performance-read-') as token_directory:
            session.run(
                *command,
                '--credentials',
                'web-identity',
                env=_performance_read_environment(session, token_directory=Path(token_directory)),
            )
    else:
        session.run(*command, '--credentials', 'profile')
    _mark_performance_rows_synced()


def _mark_performance_rows_synced() -> None:
    """Record that the mirror was synced now (its marker's time)."""
    _PERFORMANCE_SYNCED_MARKER.parent.mkdir(parents=True, exist_ok=True)
    _PERFORMANCE_SYNCED_MARKER.touch()


def _performance_rows_note(*, synced_now: bool) -> str:
    """Say which performance rows a build will use: the copy's age, or none.

    Args:
        synced_now: Whether this run's sync succeeded.

    Returns:
        The line for the session's log.

    """
    if not _PERFORMANCE_SYNCED_MARKER.is_file():
        return 'Performance rows: no synced copy, so the Performance page is a placeholder.'
    synced_at = datetime.fromtimestamp(_PERFORMANCE_SYNCED_MARKER.stat().st_mtime, tz=UTC)
    when = synced_at.strftime('%Y-%m-%d %H:%M UTC')
    if synced_now:
        return f'Performance rows: synced at {when}.'
    return f'Performance rows: the sync failed; using the copy synced at {when}.'


def _ledger_has_rows(*, path: Path) -> bool:
    """Return whether a ledger file exists and holds a line that is not blank.

    Returns:
        True when there is at least one row to look at.

    """
    if not path.is_file():
        return False
    with path.open(encoding='utf-8', errors='replace') as ledger:
        return any(line.strip() for line in ledger)


@nox.session(venv_backend='none', name='replay-metrics', default=False)
def replay_metrics(session: nox.Session) -> None:
    """Measure every golden replay and bundled demo on this machine into the run ledger.

    ``glitchygames measure`` (glitchygames/replay/tools/measure.py) starts each game the
    project names (``[tool.glitchygames] games``) with ``--measure``, which rebaselines each of
    its recordings headless (a few seconds each), measuring every frame's processing time, and
    appends one row per recording to test-results/replay-metrics/pending.jsonl; ``nox -s
    docs-deploy`` publishes the rows with the docs site (gh-pages), whose Performance page
    graphs them. A recording already measured for this commit on this machine is skipped. A
    checkout with uncommitted changes is refused.

    Usage:
        nox -s replay-metrics                    # Measure what this commit has not measured
        nox -s replay-metrics -- --force         # Measure everything again
        nox -s replay-metrics -- --allow-dirty   # A trial on uncommitted changes (rows say so)
        nox -s replay-metrics -- --only muncher  # Only recordings whose path contains "muncher"

    First ``glitchygames font-cache-fill`` (a replay never downloads: each font the recordings
    name must be on disk), into the font cache root the measurement reads
    (``GLITCHYGAMES_FONT_CACHE_ROOT`` as the caller has it; unset, the platform cache folder).
    """
    _glitchygames(session, *_FONT_CACHE_FILL[1:])
    _glitchygames(session, 'measure', *session.posargs)


@nox.session(venv_backend='none', name='measure-on-raspberry-pi', default=False)
def measure_on_raspberry_pi(session: nox.Session) -> None:
    """Measure HEAD's replays on the Raspberry Pis too, and upload the rows they send back.

    By hand only (no hook runs it). Each Pi measures with ``measure-staged -- --no-upload`` (a Pi
    holds no credential and never uploads); the rows of HEAD's code tree come back into this
    machine's ``.cache/performance-outbox``, which is uploaded once after every Pi. Needs the
    store target (``GLITCHYGAMES_AWS_ACCOUNT_ID``, ``GLITCHYGAMES_PERFORMANCE_BUCKET``) and a login
    (``aws login --region us-east-1 --profile glitchygames``); a failed upload leaves the rows in
    the outbox for ``nox -s performance-upload``. scripts/measure_on_raspberry_pi.py has the rules.

    Usage:
        nox -s measure-on-raspberry-pi   # Measure there, unless the Pi already has; upload
    """
    session.run(
        'uv', 'run', '--locked', 'python', '-m', 'scripts.measure_on_raspberry_pi', external=True
    )


@nox.session(venv_backend='none', name='measure-staged', default=False)
def measure_staged(session: nox.Session) -> None:
    """Measure the replays on the staged code and upload the rows to the performance store.

    Run it by hand after updating a branch, or on a machine that should be on the Performance
    page; no hook runs it and nothing is staged (scripts/measure_staged_replays.py has the flow).
    It syncs this machine's rows for the code tree from the bucket, measures what is lacking into
    ``.cache/performance-outbox`` and uploads that. Not logged in (``aws login --region
    us-east-1 --profile glitchygames``) or offline: the rows stay in the outbox, it exits
    non-zero, and ``nox -s performance-upload`` uploads them later. ``-- --no-upload`` measures
    into the outbox only. ``--locked``: a stale uv.lock fails saying so, where a plain uv run
    would rewrite the lock.

    First ``glitchygames font-cache-fill``, into the root the measurement reads, as
    ``replay-metrics`` does (the Raspberry Pis' measurement, ``measure-on-raspberry-pi``, runs this
    session there with ``--no-upload``, so it fills there too).

    Usage:
        nox -s measure-staged                  # Measure, unless this machine already has; upload
        nox -s measure-staged -- --no-upload   # Measure into the outbox only
    """
    _glitchygames(session, *_FONT_CACHE_FILL[1:])
    session.run(
        'uv',
        'run',
        '--locked',
        'python',
        '-m',
        'scripts.measure_staged_replays',
        *session.posargs,
        external=True,
    )


@nox.session(venv_backend='none', name='performance-upload', default=False)
def performance_upload(session: nox.Session) -> None:
    """Upload the rows waiting in ``.cache/performance-outbox`` to the performance store.

    What ``measure-staged`` leaves behind when it could not upload (offline, logged out). Log in
    first: ``aws login --region us-east-1 --profile glitchygames``. The account and the bucket
    come from ``GLITCHYGAMES_AWS_ACCOUNT_ID`` and ``GLITCHYGAMES_PERFORMANCE_BUCKET``
    (``.envrc.local``). A row file is deleted only once every row in it is stored.

    Usage:
        nox -s performance-upload
    """
    session.run(
        'uv',
        'run',
        '--locked',
        'python',
        '-m',
        'scripts.performance_store',
        'upload',
        external=True,
    )


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='docs-deploy', default=False)
def docs_deploy(session: nox.Session) -> None:
    """Measure the replays, build the docs strictly and publish them to GitHub Pages.

    https://terrysimons.github.io/glitchygames/ serves the gh-pages branch. First ``git fetch
    origin gh-pages`` (the deploy republishes the run ledger merged with what gh-pages holds, so
    a failed fetch stops it; ``--build-only`` goes on offline with what the last fetch saw) and
    ``nox -s replay-metrics``'s measurement (``--skip-dirty``: nothing is measured on a checkout
    with uncommitted changes). ``mkdocs gh-deploy`` then builds the site (its hook,
    scripts/mkdocs_hooks.py, first generates the complexity graphs from HEAD's whole git history
    when they were made from another commit: several minutes, and only a deploy does it; every
    other docs build writes a placeholder; and the performance graphs from the published run
    ledger plus the pending rows, which it publishes with the site), commits it to
    gh-pages and pushes it. Only after that succeeded are the now-published pending rows
    removed (``glitchygames clear-published``), and only when the pending ledger holds rows: a
    deploy without any (CircleCI's) skips it, and so the editable install it would build first.
    Every game's browser build (``python -m scripts.build_browser_bundle all``: the pygame-ce
    wheel is built first when the submodule changed) goes into the site as play/, built afresh
    by the deploy itself (scripts/mkdocs_hooks.py; ``--build-only`` builds them here first). Run
    it from what should be published (usually main after a merge); a warning stops it before
    anything is pushed.

    ``--no-measure`` skips the measurement (CircleCI's deploy after a merge to main: its machines
    vary, so their timings would be noise in the run ledger); the published ledger and any
    pending rows are still merged and published. A measurement is preceded by
    ``glitchygames font-cache-fill``, as in ``replay-metrics``.

    Once the performance pages are built from the bucket (``ROW_SOURCE`` in
    scripts/generate_performance_graphs.py is ``RowSource.BUCKET``: the cutover,
    plans/2026-12-12-performance-data-in-s3-5-docs-from-the-bucket.md) the deploy measures and
    clears nothing here (the rows are in the bucket; ``--no-measure`` has nothing to skip), and
    before it builds: ``performance_store sync --include-placements`` mirrors the bucket into
    ``.cache/performance-rows`` (on CircleCI as the read role, ``PERFORMANCE_READ_ROLE_ARN`` and
    the job's OIDC token; locally with the ``glitchygames`` profile, so ``aws login --region
    us-east-1 --profile glitchygames`` first), then ``check-published`` stops it when the synced
    rows are fewer than the ledger gh-pages holds, or lack a (machine, recording) it holds
    (``--allow-fewer-rows``, for a hand-run deploy that removed rows on purpose), then
    ``check-no-account`` stops it when a tracked file holds the AWS account number (the built
    site is searched the same way by the hook, right before the push).

    Usage:
        nox -s docs-deploy                  # Measure, build (graphs included) and push gh-pages
        nox -s docs-deploy -- --build-only  # Measure and build into site/; no push
        nox -s docs-deploy -- --no-measure  # Build and push without measuring (CI)
        nox -s docs-deploy -- --allow-fewer-rows  # From the bucket: a deliberate removal

    A deploy (not --build-only) is refused unless HEAD is on origin/main: a branch's measured
    rows would be published as landed though their code never reached main.
    """
    _install_from_lockfile(session)
    build_only = '--build-only' in session.posargs
    from_the_bucket = _performance_row_source() == _BUCKET_ROW_SOURCE
    if '--allow-fewer-rows' in session.posargs and not from_the_bucket:
        session.log(
            '--allow-fewer-rows has no effect until the cutover: the performance rows are '
            'still read from git history, and no data-loss check runs.'
        )
    # From the bucket the rows are already stored: nothing is measured or cleared here
    measure = '--no-measure' not in session.posargs and not from_the_bucket
    if not build_only:
        # Only main is published: a branch's history would publish its measured rows as landed
        # though their code never reached main (glitchygames/code_tree.py landed_code_trees)
        _require_head_on_origin_main(session)
    # A deploy publishes the merged ledger in place of the published one, so it must start from
    # what gh-pages holds now: only a build tolerates a failed fetch
    session.run(
        'git',
        'fetch',
        'origin',
        'gh-pages',
        external=True,
        success_codes=_GIT_FETCH_STATUSES if build_only else [0],
    )
    if from_the_bucket:
        _sync_performance_rows(session)
        # Before anything is built or pushed: a short sync (the network dropped) or the account
        # number in a tracked file stops here (the built site is checked by the hook)
        session.run(
            *_PERFORMANCE_STORE,
            'check-published',
            *(('--allow-fewer-rows',) if '--allow-fewer-rows' in session.posargs else ()),
        )
        session.run(*_PERFORMANCE_STORE, 'check-no-account')
    if measure:
        # A replay never downloads: fill first, into the root the measurement reads
        _glitchygames(session, *_FONT_CACHE_FILL[1:])
        _glitchygames(session, 'measure', '--skip-dirty')
    if build_only:
        # A local build builds no games itself (scripts/mkdocs_hooks.py): build them here, so
        # the site holds this commit's play/ as a deploy's does
        session.run('python', '-m', 'scripts.build_browser_bundle', 'all')
        session.run('mkdocs', 'build', '--strict', '--config-file', _DOCS_CONFIGURATION)
        return
    # gh-deploy builds the browser games afresh itself (scripts/mkdocs_hooks.py), however it is
    # run, and publishes them as play/
    session.run('mkdocs', 'gh-deploy', '--strict', '--config-file', _DOCS_CONFIGURATION)
    if from_the_bucket:
        return
    # Only rows waiting here can have been published. Without any (CircleCI's deploy: a fresh
    # checkout that never measures) there is nothing to clear, and ``uv run`` would first build
    # every member from PyPI for nothing, failing a deploy that already published when the
    # network blinks (CircleCI build 3138)
    pending_ledger = _pending_ledger_path()
    if _ledger_has_rows(path=pending_ledger):
        _glitchygames(session, 'clear-published')
    else:
        session.log(f'No pending rows in {pending_ledger}: nothing published to clear.')


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='browser-load-check', default=False)
def browser_load_check(session: nox.Session) -> None:
    """Check that every browser game loads in headless Chrome and reaches its first frame.

    ``python -m scripts.check_browser_games_load`` (its docstring is the contract) builds the
    games site as the docs deploy does (``python -m scripts.build_browser_bundle all``, into
    build/browser-load-check/site, never the published build/browser/site), loads each game the
    site lists in its own headless Chrome, and fails on any page error, a font loader screen the
    game does not expect, or no first frame within the timeout. It needs Chrome (or Chromium),
    the pygame-ce WebAssembly wheel (built from the submodule as ``nox -s browser`` builds it, or
    ``-- --wheel PATH``) and the network: the page loads PyScript and Pyodide from their CDNs, and
    offline each game fails naming what it could not fetch. CircleCI's deploy-docs runs it
    before ``docs-deploy``, so a game that no longer starts stops the deploy before anything is
    published, and the browser-load-check job runs it in a branch's pipeline when the change
    touches a browser bundle's input (scripts/ci_change_scope.py).

    Usage:
        nox -s browser-load-check                                # Every game
        nox -s browser-load-check -- --game mr-muncher           # One game
        nox -s browser-load-check -- --wheel PATH --echo-console # Another wheel; the console
        nox -s browser-load-check -- --in-container              # Chrome in Docker (CircleCI)
    """
    _install_from_lockfile(session)
    session.run('python', '-m', 'scripts.check_browser_games_load', *session.posargs)


# mkdocs serve's address when no --dev-addr is given (zensical.yml sets no dev_addr)
_DOCS_SERVE_DEFAULT_ADDRESS = ('127.0.0.1', 8000)
# How far above, then below, a taken port docs-serve looks for a free one to suggest
_DOCS_SERVE_PORTS_TO_TRY = 20
# The TCP ports an address may name: bind() refuses one above 65535 (OverflowError), and 0
# means "any port"
_LOWEST_PORT = 1
_HIGHEST_PORT = 65535


def _docs_serve_address(*, arguments: list[str]) -> tuple[str, int]:
    """Return the address ``mkdocs serve`` will bind with these arguments, as it reads them.

    ``--dev-addr HOST:PORT``, ``--dev-addr=HOST:PORT`` or ``-a HOST:PORT``; the last one given
    wins (click's rule for a repeated option); none is ``_DOCS_SERVE_DEFAULT_ADDRESS``.

    Returns:
        The host and port.

    Raises:
        ValueError: The port is not a number from 1 to 65535, naming the address as given.

    """
    address = None
    for index, argument in enumerate(arguments):
        if argument in {'-a', '--dev-addr'} and index + 1 < len(arguments):
            address = arguments[index + 1]
        elif argument.startswith('--dev-addr='):
            address = argument.removeprefix('--dev-addr=')
    if address is None:
        return _DOCS_SERVE_DEFAULT_ADDRESS
    host, _, port = address.rpartition(':')
    if not (port.isascii() and port.isdigit() and _LOWEST_PORT <= int(port) <= _HIGHEST_PORT):
        message = (
            f'--dev-addr {address}: the port must be a number from {_LOWEST_PORT} to '
            f'{_HIGHEST_PORT}'
        )
        raise ValueError(message)
    return host, int(port)


def _address_in_use(*, host: str, port: int) -> bool:
    """Return whether something holds ``host:port``, so ``mkdocs serve`` could not bind it.

    The probe binds as mkdocs' server does (``http.server.HTTPServer``: ``SO_REUSEADDR`` off
    Windows), so a port a stopped server left in TIME_WAIT counts as free, as it is for mkdocs.

    Returns:
        True when the bind fails.

    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if os.name != 'nt':
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return True
    return False


def _free_port_near(*, host: str, port: int) -> int | None:
    """Return a port near ``port`` that nothing holds on ``host``, within 1-65535.

    Looks at the ``_DOCS_SERVE_PORTS_TO_TRY`` ports above ``port``, nearest first, then at as
    many below it, so a taken 65535 still gets a suggestion. Never probes outside 1-65535:
    probing 65536 raised ``OverflowError``
    (bugs/2026-11-22-free-port-search-leaves-the-port-range.md).

    Returns:
        The port, or None when every port looked at is taken.

    """
    above = range(port + 1, min(port + _DOCS_SERVE_PORTS_TO_TRY, _HIGHEST_PORT) + 1)
    below = range(port - 1, max(port - _DOCS_SERVE_PORTS_TO_TRY, _LOWEST_PORT) - 1, -1)
    for candidate in (*above, *below):
        if not _address_in_use(host=host, port=candidate):
            return candidate
    return None


def _listening_process(session: nox.Session, *, port: int) -> str | None:
    """Return the process listening on TCP ``port``, as ``pid N: COMMAND``.

    ``lsof`` finds the listener; ``ps`` gives its whole command line, which tells two Python
    servers apart (2026-11-13: ports 8000-8002 all held by ``python3.14``: another project's
    server and two browser-game servers), else ``lsof``'s short name.

    Returns:
        The first listener ``lsof`` names, or None without ``lsof`` (Windows) or when it names
        none (another user's process, which it cannot see).

    """
    if shutil.which('lsof') is None:
        return None
    listing = session.run(
        'lsof',
        '-nP',
        f'-iTCP:{port}',
        '-sTCP:LISTEN',
        '-Fpc',
        external=True,
        silent=True,
        # 1: no listener lsof can see
        success_codes=[0, 1],
    )
    fields = {line[0]: line[1:] for line in reversed(str(listing or '').splitlines()) if line}
    if 'p' not in fields or 'c' not in fields:
        return None
    command = fields['c']
    if shutil.which('ps') is not None:
        full_command = session.run(
            'ps',
            '-o',
            'command=',
            '-p',
            fields['p'],
            external=True,
            silent=True,
            success_codes=[0, 1],
        )
        command = str(full_command or '').strip() or command
    return f'pid {fields["p"]}: {command}'


def _sync_performance_rows_for_serving(session: nox.Session) -> None:
    """Try to sync the performance rows for ``docs-serve``; go on without them (it only serves).

    Logs the copy's age after the attempt, or that there is none (the page is a placeholder).

    Args:
        session: The session.

    """
    synced_now = False
    try:
        session.run(
            'uv',
            'run',
            '--locked',
            *_PERFORMANCE_STORE,
            'sync',
            '--include-placements',
            external=True,
        )
    except CommandFailed:
        pass
    else:
        _mark_performance_rows_synced()
        synced_now = True
    session.log(_performance_rows_note(synced_now=synced_now))


@nox.session(venv_backend='none', name='docs-serve', default=False)
def docs_serve(session: nox.Session) -> None:
    """Serve the docs locally, built strictly as docs-deploy builds them, but for the graphs.

    ``mkdocs serve --strict`` builds the site and serves it at
    http://127.0.0.1:8000/glitchygames/, rebuilding as files change, until Ctrl-C. Nothing is
    pushed. Arguments after ``--`` go to ``mkdocs serve``. The complexity page shows a
    placeholder: only a deploy generates the complexity graphs (scripts/mkdocs_hooks.py), unless
    they were generated from HEAD already (``nox -s code-complexity -- --graphs``) or
    ``GLITCHYGAMES_DOCS_COMPLEXITY_GRAPHS=1`` is set, which generates them first (minutes).

    Each run builds in a fresh environment of its own (``uv run --isolated``: the locked
    versions, the built packages as ``_install_from_lockfile`` installs them, removed when the
    run ends; about 15 seconds). A session venv is recreated by every run before its code runs,
    so a second run deleted the first's packages mid-build (2026-11-13); now two runs on two
    addresses both work. A taken address is refused before the build, naming its holder where
    ``lsof`` can and a free address near it (or that none within 20 ports is): mkdocs binds only
    after the whole build, about five minutes. So is a port outside 1-65535.

    Once the performance pages are built from the bucket (``ROW_SOURCE`` in
    scripts/generate_performance_graphs.py), the session first tries ``performance_store sync
    --include-placements`` (logged in: ``aws login --region us-east-1 --profile glitchygames``),
    and never fails on it: offline or logged out it logs "the sync failed; using the copy synced
    at <time>", or "no synced copy" (the page is a placeholder), and serves.

    Usage:
        nox -s docs-serve                               # Serve at http://127.0.0.1:8000/
        nox -s docs-serve -- --dev-addr 127.0.0.1:8001  # Another address
        GLITCHYGAMES_DOCS_COMPLEXITY_GRAPHS=1 nox -s docs-serve  # With the complexity graphs
    """
    try:
        host, port = _docs_serve_address(arguments=session.posargs)
    except ValueError as refusal:
        session.error(str(refusal))
    if _address_in_use(host=host, port=port):
        holder = _listening_process(session, port=port)
        held_by = f' (by {holder})' if holder is not None else ''
        free_port = _free_port_near(host=host, port=port)
        if free_port is None:
            session.error(
                f'{host}:{port} is in use{held_by}: stop it, or serve on another address '
                f'(no free port within {_DOCS_SERVE_PORTS_TO_TRY} of {port})'
            )
        session.error(
            f'{host}:{port} is in use{held_by}: stop it, or serve on another address: '
            f'nox -s docs-serve -- --dev-addr {host}:{free_port}'
        )
    if _performance_row_source() == _BUCKET_ROW_SOURCE:
        _sync_performance_rows_for_serving(session)
    session.run(
        'uv',
        'run',
        '--isolated',
        '--frozen',
        '--no-editable',
        '--all-packages',
        '--all-extras',
        '--python',
        *PINNED_PYTHONS,
        'mkdocs',
        'serve',
        '--strict',
        '--config-file',
        _DOCS_CONFIGURATION,
        *session.posargs,
        external=True,
        # Unset (nox drops None): a session's own venv is not the project's, and uv would warn
        env={'VIRTUAL_ENV': None},
    )


@nox.session(venv_backend='none', name='lint-yaml', default=False)
def lint_yaml(session: nox.Session) -> None:
    """Lint YAML files with yamllint."""
    _lint_yaml(session)


@nox.session(venv_backend='none', name='lint-circleci', default=False)
def lint_circleci(session: nox.Session) -> None:
    """Validate CircleCI configuration."""
    _lint_circleci(session)


@nox.session(venv_backend='none', name='lint-github-actions', default=False)
def lint_github_actions(session: nox.Session) -> None:
    """Lint GitHub Actions workflows with actionlint."""
    _lint_github_actions(session)


@nox.session(venv_backend='none', name='lint-ci-config', default=False)
def lint_ci_config(session: nox.Session) -> None:
    """Validate all CI configurations (CircleCI + GitHub Actions)."""
    _lint_circleci(session)
    _lint_github_actions(session)


@nox.session(venv_backend='none', name='lint-toml', default=False)
def lint_toml(session: nox.Session) -> None:
    """Lint TOML files with taplo."""
    _lint_toml(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='lint-dependencies', default=False)
def lint_dependencies(session: nox.Session) -> None:
    """Check for dependency issues with deptry."""
    _install_from_lockfile(session)
    _lint_dependencies(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='lint-dead-code', default=False)
def lint_dead_code(session: nox.Session) -> None:
    """Detect dead code with vulture."""
    _install_from_lockfile(session)
    _lint_dead_code(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='lint-large-files', default=False)
def lint_large_files(session: nox.Session) -> None:
    """Refuse any tracked file over 5 MB with the commit hook's own check (pre-commit)."""
    _install_from_lockfile(session)
    _lint_large_files(session)


# ---------------------------------------------------------------------------
# Static type analysis
# ---------------------------------------------------------------------------


# basedpyright's Node heap in megabytes. Node sizes its heap from the machine's memory (about
# 2240 MB in CircleCI's 8 GiB checks-linux container, 4288 MB on a 2025 Mac), and the project
# needs about 3.4 GB: under that basedpyright empties its caches, and a run may then report a
# false "is not accessed" error (2 runs in 6 at 2240 MB). This covers the peak with room and is
# expected to fit CI's 8 GiB (checked on the first CI run), so every machine checks with the same
# heap (bugs/2026-12-11-basedpyright-false-unused-import-under-heap-pressure.md)
BASEDPYRIGHT_HEAP_MEGABYTES = 6144
# The line basedpyright --verbose prints each time it empties its caches (pyright's
# CacheManager.emptyCache, called by Program._handleMemoryHighUsage): when the used heap passes
# 90% of its limit, or the type cache passes 90% of a Map's 2^24 entries (about 15.1 million),
# whatever the heap. Matched only at the start of a line, so a diagnostic quoting it does not count
BASEDPYRIGHT_CACHE_EMPTIED_MARKER = 'Emptying type cache to avoid heap overflow.'
_BASEDPYRIGHT_CACHE_EMPTIED_LINE = re.compile(
    rf'^{re.escape(BASEDPYRIGHT_CACHE_EMPTIED_MARKER)}', flags=re.MULTILINE
)
# basedpyright's output, kept as it runs, so a hang or a killed run leaves evidence
BASEDPYRIGHT_OUTPUT_RECORD = Path('test-results') / 'basedpyright-output.txt'


def _basedpyright_node_options() -> str:
    """Return NODE_OPTIONS for basedpyright: the caller's own, then the fixed heap size.

    Returns:
        The options, the heap size last, so it wins over one the caller set.

    """
    heap = f'--max-old-space-size={BASEDPYRIGHT_HEAP_MEGABYTES}'
    callers_options = os.environ.get('NODE_OPTIONS', '').strip()
    return f'{callers_options} {heap}' if callers_options else heap


def _static_analysis_basedpyright(session: nox.Session) -> None:
    """Run static type analysis with basedpyright, refusing a verdict reached under heap pressure.

    basedpyright runs with a fixed Node heap (``BASEDPYRIGHT_HEAP_MEGABYTES``, added to any
    NODE_OPTIONS already set) and ``--verbose``. Its output goes to ``BASEDPYRIGHT_OUTPUT_RECORD``
    as it runs (bytes that are not UTF-8 read as replacement characters) and is printed once it
    finishes. If a line starts with ``BASEDPYRIGHT_CACHE_EMPTIED_MARKER`` (an emptying), the
    session fails whatever basedpyright's verdict, naming both reasons basedpyright empties it:
    after an emptying a run may report false errors, and may miss real ones. Otherwise the session
    fails exactly when basedpyright does (its ``CommandFailed`` raised again).
    """
    BASEDPYRIGHT_OUTPUT_RECORD.parent.mkdir(parents=True, exist_ok=True)
    with BASEDPYRIGHT_OUTPUT_RECORD.open(
        mode='w+', encoding='utf-8', errors='replace'
    ) as output_file:
        failure: CommandFailed | None = None
        try:
            session.run(
                'basedpyright',
                '--verbose',
                env={'NODE_OPTIONS': _basedpyright_node_options()},
                stdout=output_file,
            )
        except CommandFailed as failed:
            failure = failed
        output_file.seek(0)
        output = output_file.read()
    sys.stdout.write(output)
    sys.stdout.flush()
    emptyings = len(_BASEDPYRIGHT_CACHE_EMPTIED_LINE.findall(output))
    if emptyings:
        times = 'time' if emptyings == 1 else 'times'
        session.error(
            f'basedpyright emptied its type cache {emptyings} {times} (the lines starting'
            f' "{BASEDPYRIGHT_CACHE_EMPTIED_MARKER}" above, also in {BASEDPYRIGHT_OUTPUT_RECORD}),'
            ' so its verdict cannot be trusted (false "is not accessed" errors, perhaps missed'
            ' real ones). It empties it for one of two reasons. If a line\'s "Used N MB out of'
            ' M MB" is near M, the Node heap is too small for the project: raise'
            ' BASEDPYRIGHT_HEAP_MEGABYTES in noxfile.py, or run on a machine with more memory. If'
            ' it is far from M, the type cache passed its limit of about 15.1 million entries,'
            ' which more heap does not help: find what grew the types (a recent change), and'
            ' report it upstream'
            ' (bugs/2026-12-11-basedpyright-false-unused-import-under-heap-pressure.md)'
        )
    if failure is not None:
        raise failure


def _static_analysis_ty(session: nox.Session) -> None:
    """Run static type analysis with ty (Astral's type checker)."""
    session.run('ty', 'check')


@nox.session(
    python=PINNED_PYTHONS, reuse_venv=False, name='static-analysis-basedpyright', default=False
)
def static_analysis_basedpyright(session: nox.Session) -> None:
    """Run static type analysis with basedpyright (fixed heap; fails if it empties its caches)."""
    _install_from_lockfile(session)
    _static_analysis_basedpyright(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='static-analysis-ty', default=False)
def static_analysis_ty(session: nox.Session) -> None:
    """Run static type analysis with ty (Astral's type checker)."""
    _install_from_lockfile(session)
    _static_analysis_ty(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='static-analysis')
def static_analysis(session: nox.Session) -> None:
    """Run all static type analysis (basedpyright + ty).

    basedpyright runs with a fixed Node heap (``BASEDPYRIGHT_HEAP_MEGABYTES``) and fails the
    session if it empties its type cache (``_static_analysis_basedpyright``).
    """
    _install_from_lockfile(session)
    _static_analysis_basedpyright(session)
    _static_analysis_ty(session)


# ---------------------------------------------------------------------------
# Testing
# ---------------------------------------------------------------------------


# cgroup v2's CPU limit: "<quota> <period>" in microseconds, or "max <period>" for no limit
_CGROUP_CPU_MAX = Path('/sys/fs/cgroup/cpu.max')


def _usable_cpu_count() -> int:
    """Count the CPUs this process may use: its CPU set, capped by a container's CPU quota.

    A container sees the host's CPUs (CircleCI's small Linux executor has 1 vCPU on a host
    with dozens), so the count alone would start dozens of test workers in its 2 GB.

    Returns:
        The usable CPU count, at least 1.

    """
    cpus = os.process_cpu_count() or 1
    try:
        quota, period = _CGROUP_CPU_MAX.read_text(encoding='utf-8').split()
    except OSError, ValueError:
        return cpus
    if quota == 'max':
        return cpus
    return max(1, min(cpus, int(quota) // int(period)))


# The Pythons the suite runs on, each its own session (test-3.15, coverage-combine-3.15): 3.15
# only. Python 3.14 was removed from the tests, CI and every session (the owner, 2026-11-19:
# "let's get rid of Python 3.14 altogether"); it is still the oldest the code must parse and
# type-check as (requires-python, ruff's target-version, the type checkers' python-version), as
# the browser builds' Pyodide 314 runs it. More than one Python here runs them one after the
# other (two at once would share htmlcov/, test-results/ and the coverage data, and each already
# uses every core). tests/test_ci_config.py checks what each CircleCI job runs
TEST_PYTHONS = ('3.15',)


@nox.session(python=list(TEST_PYTHONS), reuse_venv=False)
def test(session: nox.Session) -> None:
    """Run the tests on one Python of TEST_PYTHONS (nox -s test runs them all).

    GLITCHYGAMES_TEST_ORDER picks the order (``choose_suite_order``): unset or ``fixed``, the
    files' own; ``roll``, a coin flip for fixed or shuffled and a seed (CircleCI's test jobs; on
    CircleCI both come from the workspace, job and machine, so a rerun repeats them); a number,
    that seed's shuffle. The order is logged before the run and after a failure, and written to
    test-results/test-order.txt.

    First the font cache fill (``_fill_font_cache``), in this session's environment: the tests
    read the folder it fills and never download. A failed fill still runs the tests, then fails
    the session naming it.
    """
    # The installed copy is built (not editable), so it has no git checkout: the stamp gives it
    # HEAD's commit, which the replay-metrics tests' child rebaselines record and compare. It is
    # written into the installed copy, never the checkout, so a build running alongside neither
    # loses its stamp to this session's removal nor packages this one (BUGS.md #224.47)
    _install_from_lockfile(session)
    _stamp_installed_engine(session)
    filled = _fill_font_cache(session)

    # The SDL drivers are left to the suite (tests/sdl_defaults.py defaults both to dummy, and
    # outside CI tests/driver_comparison.py also runs the native driver and compares the
    # frames); a driver the caller set is passed on and runs alone.

    # PYTEST_WORKERS, when set, is the xdist worker count as given (0: run serially in this
    # process, no worker; CircleCI's Linux job sets 0, its Windows job 4, one a CPU). Otherwise,
    # in CI, use half the CPUs the job may use, to avoid resource exhaustion, or run serially
    # with too few for two workers.
    # Locally, -n auto (from pyproject.toml addopts) uses all cores.
    args: list[str] = []
    requested_workers = os.environ.get('PYTEST_WORKERS')
    if requested_workers is not None:
        args.extend(['-n', str(int(requested_workers))])
    elif os.environ.get('CI') == 'true':
        half_cpus = _usable_cpu_count() // 2
        args.extend(['-n', str(half_cpus if half_cpus > 1 else 0)])

    # Live log output: pyproject.toml's addopts stream WARNING and above as tests run, locally
    # and in CI alike (at DEBUG every test paid for records nobody read, and a serial CI run
    # printed every debug line into the job log). PYTEST_LOG_CLI_LEVEL overrides it (e.g. DEBUG,
    # to re-run a failing job with full logs). A failing test's captured logs are still reported,
    # at the run's level.
    log_cli_level = os.environ.get('PYTEST_LOG_CLI_LEVEL')
    if log_cli_level is not None:
        args.append(f'--log-cli-level={log_cli_level}')

    # A CircleCI job split across machines (GLITCHYGAMES_TEST_SPLIT, tests/circleci_test_split.py)
    # runs one machine's share: no share reaches the 100% coverage rule, so it is off here and
    # applied once to every machine's data combined (coverage-combine); and the JUnit report
    # names each test's file, class and name (xunit1), from which CircleCI learns the timings it
    # splits by
    args.extend(split_share_pytest_arguments(environment=os.environ))

    # The suite's order (GLITCHYGAMES_TEST_ORDER; CircleCI's test jobs roll it), printed before
    # the run and again after a failure, whose log starts 26,000 tests back
    try:
        order = choose_suite_order(environment=os.environ)
    except ValueError as refusal:
        session.error(str(refusal))
    description = describe_suite_order(order=order)
    session.log(description)
    write_suite_order_record(order=order, description=description)
    args.extend(suite_order_pytest_arguments(order=order))

    # Run tests with coverage: pytest-cov (pyproject.toml addopts) prints the terminal report
    # and writes htmlcov/. JUnit XML output is stored for CI test result ingestion. Two runs:
    # every test but the wall_clock ones on the workers chosen above, then those alone, in this
    # process (WALL_CLOCK_SERIAL_PYTEST_ARGUMENTS), collecting only the files that hold them
    # (WALL_CLOCK_TEST_FILES), adding to the first run's coverage, so the 100% rule is applied
    # once, to both
    failed = False
    try:
        _run_awake(session, 'pytest', *args, *WALL_CLOCK_EXCLUDED_PYTEST_ARGUMENTS)
    except CommandFailed:
        failed = True
    try:
        _run_awake(
            session,
            'pytest',
            *args,
            *WALL_CLOCK_SERIAL_PYTEST_ARGUMENTS,
            *WALL_CLOCK_TEST_FILES,
            success_codes=NO_TESTS_IS_SUCCESS,
        )
    except CommandFailed:
        failed = True
    measured_only_repository_files = _measured_only_repository_files(session)
    if failed or not measured_only_repository_files:
        session.error(f'The tests failed. {description}')
    if not filled:
        session.error(_font_cache_fill_failure())


# The test files that read Markdown (each names a Markdown file in its code), which a docs-only
# pull request still runs (nox -s test-markdown, CircleCI's markdown-checks job: the owner,
# 2026-11-20). tests/test_ci_config.py holds the list to exactly the test files that name one,
# less MARKDOWN_NAMED_BUT_NOT_READ_TEST_FILES
MARKDOWN_TEST_FILES = (
    'src/apps/bitmappy/tests/test_bitmappy_packaging.py',
    'tests/benchmarks/test_demo_player_benchmarks.py',
    'tests/replay/tools/test_performance_pages.py',
    'tests/test_ansible_ai_service.py',
    'tests/test_argument_system_docs.py',
    'tests/test_ci_change_scope.py',
    'tests/test_ci_config.py',
    'tests/test_claude_md.py',
    'tests/test_code_tree.py',
    'tests/test_docs_claims.py',
    'tests/test_gen_ref_pages.py',
    'tests/test_generate_complexity_graphs.py',
    'tests/test_instrument_audit_quote_check.py',
    'tests/test_measure_staged_replays.py',
    'tests/test_our_stored_paths.py',
    'tests/test_read_only_views.py',
    'tests/test_suite_collection.py',
    'tests/test_workspace_config.py',
)
# The test files that name a Markdown file but read none of the repository's (a report they write
# themselves, a path quoted in a reason), each with why: a docs-only change does not run them (the
# owner, 2026-11-24: #295's markdown-checks job, 5335, ran the channel-fade audio test and lost it
# to the disk audio driver)
MARKDOWN_NAMED_BUT_NOT_READ_TEST_FILES = {
    'tests/audio/test_channel_fades.py': (
        'writes channel-fade-<case>.md, its trial report; records real audio, no Markdown read'
    ),
    'tests/benchmarks/test_logging_cost.py': (
        'writes test-results/logging-cost.md, its results table; a benchmark, no Markdown read'
    ),
    'tests/replay/test_frames_equal_a_full_repaint.py': (
        "names plans/future-work.md only in an exclusion's reason text; reads no Markdown"
    ),
    'tests/test_font_catalog_tool.py': (
        'names COPYRIGHT.md in a fixture URL and origin; reads no repository Markdown'
    ),
    'tests/test_pinned_font_licenses_attributes.py': (
        'names COPYRIGHT.md as a tool-written license path; reads no repository Markdown'
    ),
    'tests/test_split_reference_path_guard.py': (
        'names bug records only as sample comments and in its docstring; scans Python comments'
    ),
}


def _measured_only_repository_files(session: nox.Session) -> bool:
    """Check the test session's coverage data names only the repository's files.

    A test's module planted in its temp folder passes the local report, which still finds the
    file, and stops CI's combine machine, which does not (tests/coverage_measured_files.py).
    No data file (a run with coverage off) has nothing to check.

    Args:
        session: The test session.

    Returns:
        False when the check named a file outside the repository.

    """
    if not Path(COVERAGE_DATA_FILE).is_file():
        return True
    try:
        session.run('python', '-m', MEASURED_FILES_MODULE, COVERAGE_DATA_FILE)
    except CommandFailed:
        return False
    return True


@nox.session(python=list(TEST_PYTHONS[-1:]), reuse_venv=False, name='test-markdown', default=False)
def test_markdown(session: nox.Session) -> None:
    """Run the tests that read Markdown (MARKDOWN_TEST_FILES): a docs-only change's tests.

    On the installed, stamped engine as the test session has it, the dummy drivers only, in the
    files' own order. Coverage is off: a part of the suite can't reach the 100% rule, and the
    change touched no code. The font cache fill comes first, as the test session's (some of these
    run demos, which draw text); a failed fill fails the session after the tests, naming it.
    """
    _install_from_lockfile(session)
    _stamp_installed_engine(session)
    filled = _fill_font_cache(session)
    _run_awake(session, 'pytest', *MARKDOWN_TEST_FILES, '--no-cov', '--dummy-only')
    if not filled:
        session.error(_font_cache_fill_failure())


# The tests that time real work against a tolerance (tests/harness.py's wall_clock marker) run
# alone, in one process, after the rest: under CPU contention they measure the machine, not the
# code. #287's Windows job (5141) ran 4 workers on 4 CPUs, and a timer accuracy test trailed the
# OS sleep by 19 ms against its 3 ms bound (the owner, 2026-11-23: keep the workers, run these
# alone). The first run leaves them out and its coverage rule off; the second appends to its
# coverage data, applies the rule to both (a split machine's share keeps it off), and writes its
# own JUnit report. A split machine dealt none of them collects nothing: pytest's exit 5 passes.
# The second run is given only the files that hold them (WALL_CLOCK_TEST_FILES), not the whole
# suite to collect and then deselect (31-48 s a CI machine, nearly all collection).
# tests/test_ci_config.py holds the list to exactly the files that use the marker. On a split
# machine (tests/circleci_test_split.py) the second run lists only these files, and the splitter
# gives each to one machine, whole; the first run lists them with every other file, and the
# machine given one runs its tests that are not wall_clock
WALL_CLOCK_MARKER = 'wall_clock'
WALL_CLOCK_TEST_FILES = (
    'tests/animation/test_animation_hardware.py',
    'tests/animation/test_animation_visual.py',
    'tests/timing/test_fast_timer_os.py',
)
WALL_CLOCK_EXCLUDED_PYTEST_ARGUMENTS = ('-m', f'not {WALL_CLOCK_MARKER}', '--cov-fail-under=0')
WALL_CLOCK_SERIAL_PYTEST_ARGUMENTS = (
    '-n',
    '0',
    '-m',
    WALL_CLOCK_MARKER,
    '--cov-append',
    '--junitxml=test-results/junit-wall-clock.xml',
)
# pytest's exit statuses OK and NO_TESTS_COLLECTED (pytest.ExitCode; nox runs without pytest)
NO_TESTS_IS_SUCCESS = [0, 5]


# A machine's share of a split CI job (tests/circleci_test_split.py): its coverage rule off, its
# JUnit report naming each test's file
SPLIT_SHARE_PYTEST_ARGUMENTS = ('--cov-fail-under=0', '-o', 'junit_family=xunit1')


def split_share_pytest_arguments(*, environment: Mapping[str, str]) -> list[str]:
    """Return the test session's extra pytest arguments for a split CI job's share, else none.

    Args:
        environment: The session's environment (GLITCHYGAMES_TEST_SPLIT set: a split job).

    Returns:
        ``SPLIT_SHARE_PYTEST_ARGUMENTS`` when the split is on, else an empty list (the plugin
        refuses any value but ``circleci``, so any value set counts here).

    """
    if environment.get('GLITCHYGAMES_TEST_SPLIT') is None:
        return []
    return list(SPLIT_SHARE_PYTEST_ARGUMENTS)


# The test session's order switch: unset or "fixed" keeps the files' order; "roll" flips a coin
# for fixed or shuffled and, shuffled, draws the seed (CircleCI's test jobs set it: the owner,
# 2026-11-20, "roll to decide if we're randomizing or not, and then also roll the seed if we are
# randomizing"); a number replays that seed's shuffle
SUITE_ORDER_VARIABLE = 'GLITCHYGAMES_TEST_ORDER'
SUITE_ORDER_FIXED = 'fixed'
SUITE_ORDER_ROLL = 'roll'
# On CircleCI a roll is a function of the machine, not a draw, so a rerun repeats its first run's
# roll (the owner, 2026-11-20: "Yes"). The workflow's workspace ID is new each pipeline and, by a
# community report not yet seen here, kept by "Rerun workflow from failed", which gets a new
# workflow ID: the two differ only on a rerun. Unset or empty (a local run), the roll is a draw
CIRCLECI_WORKSPACE_VARIABLE = 'CIRCLE_WORKFLOW_WORKSPACE_ID'
CIRCLECI_WORKFLOW_VARIABLE = 'CIRCLE_WORKFLOW_ID'
CIRCLECI_JOB_VARIABLE = 'CIRCLE_JOB'
CIRCLECI_NODE_INDEX_VARIABLE = 'CIRCLE_NODE_INDEX'
# The order and how it was chosen, for the job's artifacts (test-results/ is stored when: always)
SUITE_ORDER_RECORD = Path('test-results') / 'test-order.txt'


@dataclasses.dataclass(frozen=True)
class SuiteOrder:
    """The order the test session runs the suite in.

    A dataclass, not pydantic: the noxfile runs in nox's own environment (CI's nox is a uv tool
    without the project's packages).

    Attributes:
        seed: pytest-randomly's seed for a shuffled run, or None for the files' own order.
        rolled: Whether a coin flip chose it (``roll``), rather than the environment naming it.
        workspace: The CircleCI workspace a roll came from, or None (a draw, or not rolled).
        machine: The CircleCI job and machine index a roll came from, or None.
        rerun: Whether the workflow is a rerun (its ID differs from its workspace's).

    """

    seed: int | None
    rolled: bool
    workspace: str | None = None
    machine: str | None = None
    rerun: bool = False


def choose_suite_order(
    *, environment: Mapping[str, str], draw: Callable[[int], int] | None = None
) -> SuiteOrder:
    """Choose the suite's order from GLITCHYGAMES_TEST_ORDER, rolling it when asked to.

    Args:
        environment: The session's environment.
        draw: Draws a whole number below its argument; None uses ``secrets.randbelow``. A roll
            without a CircleCI workspace draws twice: below 2 for the coin (1 shuffles), then
            the seed. With one, nothing is drawn: SHA-256 of the workspace, job and machine
            index gives the coin (its first byte's low bit) and the seed (its next four bytes).

    Returns:
        The order.

    Raises:
        ValueError: If the variable holds anything but ``fixed``, ``roll`` or a seed in
            pytest-randomly's range.

    """
    if draw is None:
        draw = secrets.randbelow
    value = environment.get(SUITE_ORDER_VARIABLE)
    if value is None or value == SUITE_ORDER_FIXED:
        return SuiteOrder(seed=None, rolled=False)
    if value == SUITE_ORDER_ROLL:
        workspace = environment.get(CIRCLECI_WORKSPACE_VARIABLE) or None
        if workspace is None:
            if draw(2) == 0:
                return SuiteOrder(seed=None, rolled=True)
            return SuiteOrder(seed=draw(RANDOM_ORDER_SEED_LIMIT), rolled=True)
        job = environment.get(CIRCLECI_JOB_VARIABLE, '')
        node_index = environment.get(CIRCLECI_NODE_INDEX_VARIABLE, '0')
        digest = hashlib.sha256(f'{workspace}\n{job}\n{node_index}'.encode()).digest()
        seed = int.from_bytes(digest[1:5], 'big') % RANDOM_ORDER_SEED_LIMIT
        return SuiteOrder(
            seed=seed if digest[0] % 2 else None,
            rolled=True,
            workspace=workspace,
            machine=f'{job} machine {node_index}',
            rerun=environment.get(CIRCLECI_WORKFLOW_VARIABLE, workspace) != workspace,
        )
    if value.isdecimal() and int(value) < RANDOM_ORDER_SEED_LIMIT:
        return SuiteOrder(seed=int(value), rolled=False)
    message = (
        f'{SUITE_ORDER_VARIABLE}={value!r}: expected {SUITE_ORDER_FIXED!r}, {SUITE_ORDER_ROLL!r} '
        f'or a seed from 0 to {RANDOM_ORDER_SEED_LIMIT - 1}'
    )
    raise ValueError(message)


def suite_order_pytest_arguments(*, order: SuiteOrder) -> list[str]:
    """Return the pytest arguments for an order: none for fixed, pytest-randomly's for a seed.

    Args:
        order: The order.

    Returns:
        The arguments (a shuffle reorders only, as nox -s test-random does).

    """
    if order.seed is None:
        return []
    return [*RANDOM_ORDER_PYTEST_ARGUMENTS, f'--randomly-seed={order.seed}']


def describe_suite_order(*, order: SuiteOrder) -> str:
    """Describe an order for the job's log, with how to replay a shuffled one.

    Args:
        order: The order.

    Returns:
        One line starting "Test order:".

    """
    if order.workspace is not None:
        run = 'rerun: same roll as its first run' if order.rerun else 'first run'
        how = f' (rolled from CircleCI workspace {order.workspace}, {order.machine}; {run})'
    elif order.rolled:
        how = ' (rolled at random: no CircleCI workspace)'
    else:
        how = ''
    if order.seed is None:
        return f"Test order: fixed{how}, the files' own order"
    return (
        f'Test order: shuffled, seed {order.seed}{how}. Replay it with '
        f'{SUITE_ORDER_VARIABLE}={order.seed} nox -s test-3.15, or with pytest '
        f'{shlex.join(suite_order_pytest_arguments(order=order))} -n 0; a split CI machine '
        f'shuffled only its share, the files and tests kept in test-results/test-split-junit.txt '
        f'(its artifacts: the lines starting "kept"), so name those files and tests to replay its '
        f'order'
    )


def write_suite_order_record(*, order: SuiteOrder, description: str) -> None:
    """Write the order and how it was chosen to SUITE_ORDER_RECORD, for the job's artifacts.

    Args:
        order: The order.
        description: Its log line (``describe_suite_order``), written first.

    """
    lines = [
        description,
        f'order={"fixed" if order.seed is None else "shuffled"}',
        f'seed={"" if order.seed is None else order.seed}',
        f'rolled={"yes" if order.rolled else "no"}',
        f'workspace={order.workspace or ""}',
        f'machine={order.machine or ""}',
        f'rerun={"yes" if order.rerun else "no"}',
    ]
    SUITE_ORDER_RECORD.parent.mkdir(parents=True, exist_ok=True)
    SUITE_ORDER_RECORD.write_text('\n'.join(lines) + '\n', encoding='utf-8')


# Where a split CI job's machines leave their coverage data (``.coverage.<name>`` files), and
# the percentage the combined data must reach (pyproject.toml's addopts: --cov-fail-under=100)
COVERAGE_DATA_DIRECTORY = Path('coverage-data')
COVERAGE_REQUIRED_PERCENT = 100
# The audit of a split CI job's share records (every test file and dealt test run once), run
# before its coverage is combined: python -m with the repository root as the working directory
SPLIT_AUDIT_MODULE = 'tests.circleci_split_records'
# The check that coverage measured only the repository's files (a test's planted module in its
# temp folder fails the combine machine's report), run on the combined data after the tests, and
# the data file pytest-cov and coverage combine write
MEASURED_FILES_MODULE = 'tests.coverage_measured_files'
COVERAGE_DATA_FILE = '.coverage'


def locked_version(*, package: str, lock: str) -> str:
    """Return a package's version as uv.lock pins it.

    Args:
        package: The package's name, as uv.lock spells it.
        lock: uv.lock's text.

    Returns:
        The version.

    Raises:
        ValueError: If the lock file pins no such package.

    """
    for entry in tomllib.loads(lock).get('package', []):
        if entry.get('name') == package:
            return entry['version']
    message = f'uv.lock pins no package named {package!r}'
    raise ValueError(message)


@nox.session(python=list(TEST_PYTHONS), reuse_venv=False, name='coverage-combine', default=False)
def coverage_combine(session: nox.Session) -> None:
    """Combine a split CI job's coverage data and apply the 100% rule to the whole.

    One session a Python of TEST_PYTHONS (coverage-combine-3.15): a split job's data is combined
    on the Python it was measured on (the owner, 2026-11-18: "only targeting 3.15 with nox in the
    3.15 jobs").
    The data is the machines' ``.coverage.*`` files in ``coverage-data/`` (or the directory
    given: ``nox -s coverage-combine -- DIRECTORY``). Only coverage is installed, at uv.lock's
    version; the report reads pyproject.toml's settings and the checkout's source, and writes
    htmlcov/. First the machines' share records (``split-records/`` in the directory) are
    audited: every test file and dealt test ran on exactly one machine
    (tests/circleci_split_records.py, standard library only, run in this session's Python).
    """
    version = locked_version(package='coverage', lock=Path('uv.lock').read_text(encoding='utf-8'))
    session.install(f'coverage=={version}')
    directory = session.posargs[0] if session.posargs else str(COVERAGE_DATA_DIRECTORY)
    session.run('python', '-m', SPLIT_AUDIT_MODULE, directory)
    session.run('coverage', 'combine', '--keep', directory)
    session.run('python', '-m', MEASURED_FILES_MODULE, COVERAGE_DATA_FILE)
    session.run('coverage', 'html')
    session.run('coverage', 'report', f'--fail-under={COVERAGE_REQUIRED_PERCENT}')


# pytest-randomly, turned on for a shuffled run (pyproject.toml's addopts block it everywhere
# else, so every other run keeps the files' order; the test session's GLITCHYGAMES_TEST_ORDER,
# which CircleCI rolls, turns it on too): reorder only, with random.seed() left as each test
# sets it, so a shuffled run differs from the others in its order alone
RANDOM_ORDER_PYTEST_ARGUMENTS = ('-p', 'randomly', '--randomly-dont-reset-seed')
# The seeds pytest-randomly takes (it seeds numpy's generator, whose seeds are 32-bit)
RANDOM_ORDER_SEED_LIMIT = 2**32
# Each shuffled run's environment, completed by its Python: a throwaway one from uv.lock with
# everything the project's .venv has, which it never touches
SHUFFLED_RUN_ENVIRONMENT = (
    'uv',
    'run',
    '--isolated',
    '--frozen',
    '--all-extras',
    '--all-groups',
    '--all-packages',
    '--python',
)
# The shuffled run's one Python: the newest of TEST_PYTHONS, 3.15 (the owner, 2026-11-18: "For the
# pre-commit checks only run python 3.15", "so that we can push more quickly")
SHUFFLED_RUN_PYTHON = TEST_PYTHONS[-1]


@nox.session(venv_backend='none', name='test-random', default=False)
def test_random(session: nox.Session) -> None:
    """Run the suite in a shuffled order (pytest-randomly): the pre-push hook's order check.

    Each run shuffles the tests with a new seed (``-- SEED`` reuses one), so a test that passes
    only after, or only before, another fails in some run long before CI's fixed order meets it
    (BUGS.md: a named custom event type took FPSEVENT's id only after a pygame.quit()). It runs
    once, on SHUFFLED_RUN_PYTHON (3.15), so a push waits for one run, not one a Python. The run
    has a throwaway environment
    from uv.lock (``uv run --isolated --python``), never the project's .venv, so it tests 3.15
    whatever Python the .venv was synced on. On every core, under the
    dummy drivers only and without coverage (CI enforces coverage), so it costs a push a few
    minutes, not a full CI run. A failure names its seed and the command that replays
    that order in one process (``-n 0``: across workers the seed fixes the order but not which
    worker runs which test).

    First the font cache fill (``_fill_font_cache``), in the run's throwaway environment, as the
    test session's; a failed fill fails the run after its tests, naming it.
    """
    if session.posargs:
        seed = int(session.posargs[0])
    else:
        seed = secrets.randbelow(RANDOM_ORDER_SEED_LIMIT)
    environment = (*SHUFFLED_RUN_ENVIRONMENT, SHUFFLED_RUN_PYTHON)
    filled = _fill_font_cache(session, runner=environment)
    shuffled = (
        *environment,
        'pytest',
        *RANDOM_ORDER_PYTEST_ARGUMENTS,
        f'--randomly-seed={seed}',
        '--no-cov',
        '--log-cli-level=WARNING',
    )
    dummy_drivers = {'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'}
    # As the test session: every test but the wall_clock ones on every core, then those alone,
    # in one process, collecting only the files that hold them (WALL_CLOCK_TEST_FILES)
    failed = False
    try:
        _run_awake(
            session,
            *shuffled,
            '-n',
            'auto',
            '-m',
            f'not {WALL_CLOCK_MARKER}',
            f'--junitxml=test-results/junit-random-{SHUFFLED_RUN_PYTHON}.xml',
            env=dummy_drivers,
            external=True,
        )
    except CommandFailed:
        failed = True
    try:
        _run_awake(
            session,
            *shuffled,
            '-n',
            '0',
            '-m',
            WALL_CLOCK_MARKER,
            f'--junitxml=test-results/junit-random-{SHUFFLED_RUN_PYTHON}-wall-clock.xml',
            *WALL_CLOCK_TEST_FILES,
            env=dummy_drivers,
            external=True,
            success_codes=NO_TESTS_IS_SUCCESS,
        )
    except CommandFailed:
        failed = True
    if failed:
        replay = shlex.join([
            *environment,
            'pytest',
            *RANDOM_ORDER_PYTEST_ARGUMENTS,
            f'--randomly-seed={seed}',
            '-n',
            '0',
            '--no-cov',
        ])
        session.error(
            f'A shuffled run failed on Python {SHUFFLED_RUN_PYTHON} (seed {seed}): an '
            f'order-dependent test, or a plain failure. Replay this order in one process: '
            f'SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy {replay}  (or the same run: '
            f'nox -s test-random -- {seed}). SKIP=test-random git push skips the check; file '
            f'what it found in BUGS.md'
        )
    if not filled:
        session.error(_font_cache_fill_failure())


# The local AI service: its own uv project with its own lock (not a workspace member), as infra/
_AI_SERVICE_PROJECT = 'services/ai-service'
# What the caller's environment must not choose for its sessions (nox drops a variable set to None).
# VIRTUAL_ENV: the hook's own environment is the repository's, and uv would warn. PYTHONPATH: any
# copy of the service there is imported before this one. The rest are uv's
# (https://docs.astral.sh/uv/reference/environment/): UV_NO_EDITABLE tests a copy built earlier,
# UV_NO_SYNC and UV_NO_PROJECT leave packages the lock doesn't name, and UV_PROJECT_ENVIRONMENT and
# UV_PROJECT empty another project's environment (--exact)
_AI_SERVICE_ENVIRONMENT = {
    'VIRTUAL_ENV': None,
    'PYTHONPATH': None,
    'UV_NO_EDITABLE': None,
    'UV_NO_PROJECT': None,
    'UV_NO_SYNC': None,
    'UV_PROJECT': None,
    'UV_PROJECT_ENVIRONMENT': None,
}
# What basedpyright --stats says of the files it checked, as opposed to read for their types
_BASEDPYRIGHT_FILES_CHECKED = re.compile(r'^Total files checked: (\d+)$', flags=re.MULTILINE)


def _in_the_ai_service(*command: str) -> tuple[str, ...]:
    """Return the command that runs a program in the AI service's folder and locked environment.

    Run it with ``env=_AI_SERVICE_ENVIRONMENT``. ``--exact``: nothing the service's uv.lock doesn't
    name is there; ``--locked``: a lock that no longer matches pyproject.toml fails, unchanged.
    The Python is the one every other session runs on.

    Returns:
        The command.

    """
    return (
        *('uv', 'run', '--directory', _AI_SERVICE_PROJECT, '--locked', '--exact'),
        *('--python', *PINNED_PYTHONS, *command),
    )


def _ai_service_files(session: nox.Session) -> list[str]:
    """List the AI service's Python files, source and tests, relative to its folder.

    A folder without any fails the session: the checkers would all pass on nothing.

    Returns:
        Their paths, sorted within each folder.

    """
    project = _REPOSITORY / _AI_SERVICE_PROJECT
    files: list[str] = []
    for folder in ('src', 'tests'):
        found = sorted((project / folder).rglob('*.py'))
        if not found:
            session.error(f'No Python file in {_AI_SERVICE_PROJECT}/{folder}: nothing to check')
        files.extend(path.relative_to(project).as_posix() for path in found)
    return files


@nox.session(venv_backend='none', name='lint-ai-service', default=False)
def lint_ai_service(session: nox.Session) -> None:
    """Check the local AI service (services/ai-service): ruff, its format, basedpyright and ty.

    The pre-push hook and CircleCI's checks-linux job both run this. The tools are the ones the
    service's uv.lock pins, under its own settings (pyproject.toml, pyrightconfig.json), on its
    source and tests. Each tool exits 0 when it finds no file, so ruff and ty are given every file
    by name (``--no-force-exclude``: whatever the settings leave out), and basedpyright, whose
    settings can leave out a named file, must say that it checked them all.

    Usage:
        nox -s lint-ai-service
    """
    files = _ai_service_files(session)
    for checker in (('ruff', 'check'), ('ruff', 'format', '--check'), ('ty', 'check')):
        session.run(
            *_in_the_ai_service(*checker, '--no-force-exclude', *files),
            external=True,
            env=_AI_SERVICE_ENVIRONMENT,
        )
    # silent: returned, to be read; nox prints it itself when the command fails
    output = str(
        session.run(
            *_in_the_ai_service('basedpyright', '--stats', *files),
            external=True,
            silent=True,
            env=_AI_SERVICE_ENVIRONMENT,
        )
    )
    session.log(output)
    if _BASEDPYRIGHT_FILES_CHECKED.findall(output) != [str(len(files))]:
        session.error(f'basedpyright did not check all {len(files)} files of the AI service')


@nox.session(venv_backend='none', name='test-ai-service', default=False)
def test_ai_service(session: nox.Session) -> None:
    """Run the local AI service's own tests (services/ai-service), held to its 100% coverage.

    The pre-push hook and CircleCI's checks-linux job both run this. The service's pyproject.toml
    holds the pytest settings and the coverage rule, and its uv.lock the environment
    (``_in_the_ai_service``). Run from the service's folder, so its coverage data stays there,
    apart from the suite's; only the JUnit report goes beside the suite's. No test collected fails
    the session: the coverage rule's failure, or pytest's exit status 5 without it.

    Usage:
        nox -s test-ai-service
    """
    _run_awake(
        session,
        *_in_the_ai_service(
            'pytest', f'--junitxml={_REPOSITORY / "test-results" / "junit-ai-service.xml"}'
        ),
        external=True,
        env=_AI_SERVICE_ENVIRONMENT,
    )


# The Linux X11 test image and the X server it draws on (XQuartz's display :0, over TCP)
_LINUX_X11_IMAGE = 'glitchygames-linux-x11'
_LINUX_X11_VENV_VOLUME = 'glitchygames-linux-venv'
_XQUARTZ_PORT = 6000
_XQUARTZ_START_SECONDS = 30
# `xauth nlist` writes each record as hex fields: family, then length-prefixed address, display
# number, auth name and cookie. Family 0000 is a TCP address; display number "0" is 30 in hex
_XAUTH_TCP_FAMILY = '0000'
_XAUTH_WILDCARD_FAMILY = 'ffff'
_XAUTH_DISPLAY_ZERO = ('0001', '30')


def _wait_for_xquartz(session: nox.Session) -> None:
    """Start XQuartz (a no-op when it runs) and wait until it accepts TCP connections.

    Args:
        session: The nox session (for errors).

    """
    session.run('open', '-a', 'XQuartz', external=True)
    deadline = time.monotonic() + _XQUARTZ_START_SECONDS
    while time.monotonic() < deadline:
        with contextlib.suppress(OSError), socket.create_connection(('localhost', _XQUARTZ_PORT)):
            return
        time.sleep(0.5)
    session.error(
        f'XQuartz is not listening on port {_XQUARTZ_PORT}: enable TCP connections with '
        '`defaults write org.xquartz.X11 nolisten_tcp -bool false` and restart XQuartz'
    )


def _write_wildcard_xauthority(session: nox.Session, *, path: Path) -> None:
    """Copy XQuartz's TCP cookie for display :0 to ``path`` with a wildcard address.

    A container's connection does not arrive as this host's name, so a cookie for the host's
    address would not match; the wildcard family matches any address and still needs the
    secret (XQuartz makes a new one at each launch, so this runs every session).

    Args:
        session: The nox session (runs xauth).
        path: The Xauthority file to write.

    """
    records = session.run(
        '/opt/X11/bin/xauth', 'nlist', silent=True, external=True, env={'DISPLAY': ':0'}
    )
    for record in str(records).splitlines():
        family, *fields = record.split()
        if family == _XAUTH_TCP_FAMILY and tuple(fields[2:4]) == _XAUTH_DISPLAY_ZERO:
            path.write_bytes(bytes.fromhex(_XAUTH_WILDCARD_FAMILY + ''.join(fields)))
            path.chmod(0o644)
            return
    session.error('XQuartz has no TCP cookie for display :0 (is XQuartz running?)')


# The Mac's PulseAudio server, which the Linux container plays its sound through: its TCP port,
# the addresses that may connect without a cookie (loopback and Docker's private ranges; the
# container's connections arrive from Docker Desktop's network), and how long it may take to
# start listening
_PULSEAUDIO_PORT = 4713
_PULSEAUDIO_ALLOWED_ADDRESSES = '127.0.0.1;192.168.0.0/16;172.16.0.0/12'
_PULSEAUDIO_TCP_MODULE = (
    'module-native-protocol-tcp',
    f'auth-ip-acl={_PULSEAUDIO_ALLOWED_ADDRESSES}',
    'auth-anonymous=1',
)
_PULSEAUDIO_START_SECONDS = 15


def _pulseaudio_listening() -> bool:
    """Tell whether something accepts connections on PulseAudio's TCP port here.

    Returns:
        True when a connection to localhost's port 4713 succeeds.

    """
    with contextlib.suppress(OSError), socket.create_connection(('localhost', _PULSEAUDIO_PORT)):
        return True
    return False


def _start_pulseaudio(session: nox.Session) -> bool:
    """Start the Mac's PulseAudio server with TCP for the container, unless it runs already.

    The server is left running afterwards, as XQuartz is (`pulseaudio --kill` stops it). A
    server already running without TCP gets the TCP module loaded (`pactl load-module`).

    Args:
        session: The nox session.

    Returns:
        True when the server accepts TCP connections; False (logged in one line: the container
        then uses the dummy audio driver) when PulseAudio is not installed or will not start.

    """
    if shutil.which('pulseaudio') is None:
        session.warn('PulseAudio is not installed (brew install pulseaudio): dummy audio instead')
        return False
    if not _pulseaudio_listening():
        # A server already running gets the TCP module (pactl fails, harmlessly, without one);
        # then one is started if still nothing listens (it fails, harmlessly, if one runs)
        session.run(
            'pactl', 'load-module', *_PULSEAUDIO_TCP_MODULE, external=True, success_codes=[0, 1]
        )
    if not _pulseaudio_listening():
        session.run(
            'pulseaudio',
            '--daemonize=yes',
            '--exit-idle-time=-1',
            f'--load={" ".join(_PULSEAUDIO_TCP_MODULE)}',
            external=True,
            success_codes=[0, 1],
        )
    deadline = time.monotonic() + _PULSEAUDIO_START_SECONDS
    while time.monotonic() < deadline:
        if _pulseaudio_listening():
            return True
        time.sleep(0.5)
    session.warn(
        f'PulseAudio is not listening on port {_PULSEAUDIO_PORT} (see `pulseaudio --check -v`): '
        'dummy audio instead'
    )
    return False


# The container's setup before its command: the locked dev dependencies into the venv volume.
# taplo is left to pyproject.toml's marker, which leaves it out on Linux ARM (the arm64 container)
# and installs it on amd64, where tests/test_ci_config.py's taplo guard needs it
_LINUX_X11_SYNC = 'uv sync --frozen --extra dev --all-packages --quiet'
# The container's font cache fill, into the mounted checkout's default folder, which its harness
# reads (tests/filled_font_cache.py): as every test session, before the tests
_LINUX_X11_FONT_CACHE_FILL = (
    f'{_FONT_CACHE_ROOT_VARIABLE}="$PWD/{DEFAULT_FILLED_FONT_CACHE_FOLDER.as_posix()}" '
    f'uv run {" ".join(_FONT_CACHE_FILL)}'
)


def _run_in_linux_x11_container(
    session: nox.Session,
    *,
    command: list[str],
    video_driver: str = 'x11',
    audio_driver: str = 'dummy',
    success_codes: list[int] | None = None,
) -> None:
    """Run a command in the Linux test container, its windows on this Mac's XQuartz.

    Starts XQuartz, copies its cookie and builds the image (each a no-op when already done),
    then runs the command in /work (this checkout, mounted) with the venv kept in a Docker
    volume between runs. The container is named after this process and removed afterwards,
    even when the session is interrupted.

    Args:
        session: The nox session.
        command: The command, as an argument list.
        video_driver: SDL's video driver in the container (``x11``, or ``dummy``).
        audio_driver: SDL's audio driver in the container: ``dummy``, or ``pulseaudio`` (the
            Mac's PulseAudio server over TCP: start it first with ``_start_pulseaudio``).
        success_codes: The exit codes that count as success (default: 0 only).

    """
    if sys.platform != 'darwin':
        session.error(
            'the Linux X11 container forwards windows to XQuartz, so it runs on macOS only'
        )
    _wait_for_xquartz(session)
    xauthority = Path(session.create_tmp()).resolve() / 'xauthority'
    _write_wildcard_xauthority(session, path=xauthority)
    session.run(
        'docker', 'build', '--quiet', '--tag', _LINUX_X11_IMAGE, 'scripts/linux_x11', external=True
    )
    audio_environment = (
        ['--env', f'PULSE_SERVER=tcp:host.docker.internal:{_PULSEAUDIO_PORT}']
        if audio_driver == 'pulseaudio'
        else []
    )
    container_name = f'{_LINUX_X11_IMAGE}-{os.getpid()}'
    try:
        _run_awake(
            session,
            'docker',
            'run',
            '--rm',
            # An init process as PID 1 reaps orphaned processes, as on any real system: without
            # it a grandchild a test stops stays a zombie (tests/test_process.py)
            '--init',
            '--name',
            container_name,
            '--env',
            'DISPLAY=host.docker.internal:0',
            '--env',
            'XAUTHORITY=/x11/xauthority',
            '--env',
            f'SDL_VIDEODRIVER={video_driver}',
            '--env',
            f'SDL_AUDIODRIVER={audio_driver}',
            *audio_environment,
            '--env',
            'UV_PROJECT_ENVIRONMENT=/venv',
            '--env',
            'UV_LINK_MODE=copy',
            # Coverage data stays in the container, apart from the host's own runs
            '--env',
            'COVERAGE_FILE=/venv/.coverage',
            '--volume',
            f'{xauthority}:/x11/xauthority:ro',
            '--volume',
            f'{Path.cwd()}:/work',
            '--volume',
            f'{_LINUX_X11_VENV_VOLUME}:/venv',
            _LINUX_X11_IMAGE,
            *command,
            external=True,
            success_codes=success_codes,
        )
    finally:
        # Gone already after a normal end (--rm): "No such container" (exit 1) is expected
        session.run(
            'docker',
            'rm',
            '--force',
            container_name,
            external=True,
            silent=True,
            success_codes=[0, 1],
        )


@nox.session(venv_backend='none', name='test-linux-x11', default=False)
def test_linux_x11(session: nox.Session) -> None:
    """Run the tests on Linux in Docker, windows on this Mac's XQuartz, sound on its PulseAudio.

    The suite runs with SDL's x11 video driver (a real framebuffer: real pixel formats and
    window behaviour, unlike the dummy driver) and the pulseaudio audio driver, playing through
    the Mac's PulseAudio server over TCP (`brew install pulseaudio`; the session starts it when
    it is not running, accepting connections from loopback and Docker's private ranges, and
    leaves it running, as XQuartz: `pulseaudio --kill` stops it). Without PulseAudio, or when
    it will not start, the container uses the dummy audio driver (one line says so). Needs
    Docker and XQuartz with TCP connections enabled (`defaults write org.xquartz.X11
    nolisten_tcp -bool false`, then restart XQuartz). The container's venv is kept in a Docker
    volume between runs. Arguments after `--` replace the command, e.g. `nox -s test-linux-x11
    -- uv run pytest tests/animation`. `nox -s compare-drivers -- --drivers dummy,x11-linux`
    compares its frames with the dummy driver's.
    """
    command = session.posargs or [
        'sh',
        '-c',
        (
            f'{_LINUX_X11_SYNC} && {_LINUX_X11_FONT_CACHE_FILL} && '
            'uv run pytest -p no:randomly -p no:cacheprovider'
        ),
    ]
    audio_driver = 'pulseaudio' if _start_pulseaudio(session) else 'dummy'
    _run_in_linux_x11_container(session, command=command, audio_driver=audio_driver)


# CircleCI's Linux job, mirrored by `nox -s test-linux-ci`: its configuration (the job's image,
# resource class and environment are read from it, so the two stay the same), the memory and
# CPUs of its resource classes (https://circleci.com/docs/configuration-reference/#resourceclass),
# where the container's checkout goes and where its test-results/ come back to (git-ignored), the
# uv cache kept between runs, and where the list of files to copy is mounted
# The workflows' configuration (.circleci/config.yml only chooses which tests run, then continues
# with this one)
_CIRCLECI_CONFIG = Path('.circleci/continue_config.yml')
_CIRCLECI_LINUX_JOB = 'test-python-3-15-linux'
# The reusable command that installs the Linux jobs' system packages (the job runs it)
_CIRCLECI_LINUX_SYSTEM_DEPENDENCIES = 'install-linux-system-dependencies'
_CIRCLECI_DOCKER_RESOURCES = {'small': ('2g', '1'), 'medium': ('4g', '2'), 'large': ('8g', '4')}
_LINUX_CI_RESULTS = Path('test-results/linux-ci')
_LINUX_CI_PLATFORM = 'linux/amd64'
_LINUX_CI_UV_CACHE_VOLUME = 'glitchygames-linux-ci-uv-cache'
_LINUX_CI_UV_CACHE = '/uv-cache'
_LINUX_CI_PROJECT = '/home/circleci/project'
_LINUX_CI_FILE_LIST = '/checkout/files'
# A submodule's entry in `git ls-files --stage` (a gitlink)
_GITLINK_MODE = '160000'
# A line of the job's environment block, and a line it may hold that sets nothing
_CIRCLECI_ENVIRONMENT_LINE = re.compile(r'^      (?P<name>[A-Z_][A-Z0-9_]*): "(?P<value>[^"]*)"$')
_CIRCLECI_BLANK_OR_COMMENT = re.compile(r'^\s*(#.*)?$')


@dataclasses.dataclass(frozen=True)
class _HostCheckout:
    """What the container needs of this checkout, read on the host.

    Attributes:
        common_directory: The repository's git directory (``git rev-parse --git-common-dir``):
            a worktree's ``.git`` is a file naming a path in it, so it is mounted at its own
            path and the container clones from it.
        head: HEAD's commit.
        branch: HEAD's branch, or None when detached.
        origin_url: The ``origin`` remote's URL, or None without one.
        files: What git would commit (tracked, and untracked files not ignored), existing, no
            submodule (CircleCI's checkout leaves submodules empty), NUL-separated.

    """

    common_directory: Path
    head: str
    branch: str | None
    origin_url: str | None
    files: bytes


def _circleci_parameter(*, configuration: str, name: str) -> str:
    """Return a CircleCI pipeline parameter's default.

    Args:
        configuration: The CircleCI configuration's text.
        name: The parameter, e.g. ``PYTHON_VERSION``.

    Returns:
        Its ``default``, without quotes.

    Raises:
        ValueError: If the configuration has no such string parameter.

    """
    match = re.search(
        rf'^  {name}:\n    type: string\n    default: "(?P<default>[^"]+)"$',
        configuration,
        flags=re.MULTILINE,
    )
    if match is None:
        message = f'{_CIRCLECI_CONFIG} has no string parameter {name}'
        raise ValueError(message)
    return match['default']


def _circleci_job(*, configuration: str, name: str) -> str:
    """Return a job's definition under ``jobs:`` (its lines, as text).

    Args:
        configuration: The CircleCI configuration's text.
        name: The job.

    Returns:
        From the line after ``  <name>:`` to the next job's (or the end of ``jobs:``).

    Raises:
        ValueError: If the configuration has no such job.

    """
    jobs = configuration[configuration.index('\njobs:\n') :]
    match = re.search(rf'^  {name}:\n(?P<body>(?:(?:    .*)?\n)+)', jobs, flags=re.MULTILINE)
    if match is None:
        message = f'{_CIRCLECI_CONFIG} has no job {name}'
        raise ValueError(message)
    return match['body']


def _circleci_command(*, configuration: str, name: str) -> str:
    """Return a reusable command's definition under ``commands:`` (its lines, as text).

    Args:
        configuration: The CircleCI configuration's text.
        name: The command.

    Returns:
        From the line after ``  <name>:`` to the next command's (or the end of ``commands:``).

    Raises:
        ValueError: If the configuration has no such command.

    """
    commands = configuration[
        configuration.index('\ncommands:\n') : configuration.index('\njobs:\n') + 1
    ]
    match = re.search(rf'^  {name}:\n(?P<body>(?:(?:    .*)?\n)+)', commands, flags=re.MULTILINE)
    if match is None:
        message = f'{_CIRCLECI_CONFIG} has no command {name}'
        raise ValueError(message)
    return match['body']


def _linux_ci_job_packages(*, configuration: str) -> list[str]:
    """Return the apt packages the Linux job installs, from the install line it runs.

    Read from the configuration rather than listed again here, so the Docker reproduction
    installs exactly what the job does (a second list drifted: hidapi's build packages, CircleCI
    job 3629). The job installs them through the shared command
    ``_CIRCLECI_LINUX_SYSTEM_DEPENDENCIES`` (deploy-docs runs it too).

    Args:
        configuration: The CircleCI configuration's text.

    Returns:
        The packages, in the install line's order.

    Raises:
        ValueError: If the job does not run that command, or the command has no
            ``sudo apt-get install -y`` line.

    """
    job = _circleci_job(configuration=configuration, name=_CIRCLECI_LINUX_JOB)
    if f'      - {_CIRCLECI_LINUX_SYSTEM_DEPENDENCIES}\n' not in job:
        message = f'{_CIRCLECI_LINUX_JOB} does not run {_CIRCLECI_LINUX_SYSTEM_DEPENDENCIES}'
        raise ValueError(message)
    command = _circleci_command(
        configuration=configuration, name=_CIRCLECI_LINUX_SYSTEM_DEPENDENCIES
    )
    install = re.search(
        r'^\s+sudo apt-get install -y (?P<packages>\S.*)$', command, flags=re.MULTILINE
    )
    if install is None:
        message = f'{_CIRCLECI_LINUX_SYSTEM_DEPENDENCIES} has no "sudo apt-get install -y" line'
        raise ValueError(message)
    return install['packages'].split()


# The Linux job's variables test-linux-ci does not pass to its container: the split
# (tests/circleci_test_split.py) needs CircleCI's machines, and a local run is one machine that
# runs the whole suite, under pytest's own 100% coverage rule
LINUX_CI_SESSION_LEAVES_OUT = frozenset({'GLITCHYGAMES_TEST_SPLIT'})


def _linux_ci_job_settings(*, configuration: str) -> tuple[str, str, dict[str, str]]:
    """Return the Linux job's image, resource class and environment.

    Args:
        configuration: The CircleCI configuration's text.

    Returns:
        The Docker image (its pipeline parameters filled in), the resource class and the
        job's environment variables.

    Raises:
        ValueError: If the job has no Docker image or resource class, or its environment holds
            a line this reading does not understand (anything but ``NAME: "value"``, a comment
            or a blank line), which would otherwise be left out without a word.

    """
    job = _circleci_job(configuration=configuration, name=_CIRCLECI_LINUX_JOB)
    image = re.search(r'^      - image: (?P<image>\S+.*)$', job, flags=re.MULTILINE)
    resource_class = re.search(r'^    resource_class: (?P<name>\S+)$', job, flags=re.MULTILINE)
    if image is None or resource_class is None:
        message = f'{_CIRCLECI_LINUX_JOB} names no Docker image or resource class'
        raise ValueError(message)
    image_name = re.sub(
        r'<< pipeline\.parameters\.(\w+) >>',
        lambda parameter: _circleci_parameter(configuration=configuration, name=parameter[1]),
        image['image'].strip(),
    )
    environment_block = re.search(
        r'^    environment:\n(?P<lines>(?:(?:      .*)?\n)+)', job, flags=re.MULTILINE
    )
    environment: dict[str, str] = {}
    for line in [] if environment_block is None else environment_block['lines'].splitlines():
        variable = _CIRCLECI_ENVIRONMENT_LINE.match(line)
        if variable is not None:
            environment[variable['name']] = variable['value']
        elif _CIRCLECI_BLANK_OR_COMMENT.match(line) is None:
            message = (
                f'{_CIRCLECI_LINUX_JOB}: an environment line test-linux-ci cannot read '
                f'(write it as NAME: "value"): {line.strip()!r}'
            )
            raise ValueError(message)
    return image_name, resource_class['name'], environment


def _host_git(session: nox.Session, *arguments: str, success_codes: list[int] | None = None) -> str:
    """Run git on the host, in this checkout, and return its output.

    Returns:
        Its standard output (an empty string when the session runs nothing, as in a test).

    """
    output = session.run(
        'git', *arguments, external=True, silent=True, success_codes=success_codes or [0]
    )
    return output if isinstance(output, str) else ''


def _host_checkout(session: nox.Session) -> _HostCheckout:
    """Read this checkout's git directory, HEAD, origin and the files git would commit.

    Returns:
        The checkout's facts for the container.

    """
    common_directory = Path(_host_git(session, 'rev-parse', '--git-common-dir').strip())
    branch = _host_git(
        session, 'symbolic-ref', '--quiet', '--short', 'HEAD', success_codes=[0, 1]
    ).strip()
    origin_url = _host_git(session, 'remote', 'get-url', 'origin', success_codes=[0, 2]).strip()
    submodules = {
        line.split('\t', 1)[1]
        for line in _host_git(session, 'ls-files', '--stage').splitlines()
        if line.startswith(f'{_GITLINK_MODE} ')
    }
    listed = _host_git(session, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    files = [
        name
        for name in dict.fromkeys(listed.split('\0'))
        if name and name not in submodules and Path(name).is_file()
    ]
    return _HostCheckout(
        common_directory=common_directory.resolve(),
        head=_host_git(session, 'rev-parse', 'HEAD').strip(),
        branch=branch or None,
        origin_url=origin_url or None,
        files=b''.join(f'{name}\0'.encode() for name in files),
    )


def _linux_ci_script(
    *,
    python_versions: Sequence[str],
    uv_version: str,
    nox_version: str,
    apt_packages: Sequence[str],
    checkout: _HostCheckout,
) -> str:
    """Return the container's shell script: the Linux job's steps, then the results copied out.

    Args:
        python_versions: The job's Pythons (``PYTHON_VERSION``), installed in that order.
        apt_packages: The job's apt packages (``_linux_ci_job_packages``).
        uv_version: ``UV_VERSION``.
        nox_version: ``NOX_VERSION``.
        checkout: This checkout's facts (``_host_checkout``).

    Returns:
        The script (bash). It exits with the test session's status.

    """
    project = _LINUX_CI_PROJECT
    common = shlex.quote(str(checkout.common_directory))
    head = shlex.quote(checkout.head)
    if checkout.branch is None:
        set_head = [f'git update-ref --no-deref HEAD {head}']
    else:
        branch_reference = shlex.quote(f'refs/heads/{checkout.branch}')
        set_head = [
            f'git update-ref {branch_reference} {head}',
            f'git symbolic-ref HEAD {branch_reference}',
        ]
    origin = (
        ['git remote remove origin']
        if checkout.origin_url is None
        else [f'git remote set-url origin {shlex.quote(checkout.origin_url)}']
    )
    return '\n'.join([
        'set -euo pipefail',
        f'sudo chown "$(id -u):$(id -g)" {_LINUX_CI_UV_CACHE}',
        # The checkout step: what git would commit, never ignored files (the host's caches,
        # Hypothesis's database, __pycache__) nor a submodule's contents, which CircleCI's
        # checkout leaves empty. A copy: the session writes its outputs and a build stamp. cp, not
        # tar: under Docker Desktop's amd64 emulation on Apple silicon, GNU tar 1.35 could not
        # stat any file in a subdirectory of the mounted checkout ("Cannot stat: Function not
        # implemented", 9,765 of 9,793 files, 2026-11-23), while cp copies them all
        f'mkdir -p {project}',
        (
            f'cd /source && xargs -0 -a {_LINUX_CI_FILE_LIST} '
            f'cp --parents --no-dereference --preserve=mode,timestamps -t {project}'
        ),
        # A .git cloned from the repository's own git directory (mounted read-only at its own
        # path: a worktree's .git names it), which another user owns: a safe directory
        "git config --global --add safe.directory '*'",
        f'git clone --quiet --no-checkout {common} {project}.git-clone',
        f'mv {project}.git-clone/.git {project}/.git',
        f'cd {project}',
        # Remote branches as this checkout knows them (as fresh as its last fetch), never its
        # local branches, which the clone named origin/*
        "git for-each-ref --format='%(refname)' refs/remotes | xargs -r -n 1 git update-ref -d",
        (
            f"git fetch --quiet --force {common} '+refs/remotes/*:refs/remotes/*' "
            "'+refs/tags/*:refs/tags/*'"
        ),
        *origin,
        # HEAD is this checkout's commit, on its branch; the index (none: --no-checkout) is
        # rebuilt from it, so git compares the copied files with HEAD
        *set_head,
        'git reset --quiet',
        # The repository's own ignores, which git status reads
        f'if [ -f {common}/info/exclude ]; then cp {common}/info/exclude .git/info/exclude; fi',
        # "Install Linux system dependencies"
        'sudo apt-get update -qq',
        f'sudo apt-get install -y -qq {shlex.join(apt_packages)} > /dev/null',
        # install-deps-posix
        f'curl -LsSf https://astral.sh/uv/{uv_version}/install.sh | sh',
        'export PATH="$HOME/.local/bin:$PATH"',
        'uv --version',
        'uv python install ' + ' '.join(f'"{version}"' for version in python_versions),
        # install-deps-posix installs nox as a uv tool, run directly (no uvx parent process)
        f'uv tool install "nox[uv]=={nox_version}"',
        # nox-test, then the job's store_test_results (to this checkout's test-results/linux-ci),
        # writable by the host's user whatever its id (a Linux host's is not the container's)
        'status=0',
        # Each Python's session, one after the other, as the job's nox-test steps; each one's
        # results kept under its session's name before the next run writes test-results/ again
        *[
            line
            for python in TEST_PYTHONS
            for line in (
                f'nox -s test-{python} || status=1',
                (
                    f'if [ -d test-results ]; then mkdir -p /results/test-{python} && '
                    f'cp -r test-results/. /results/test-{python}/; '
                    f'else echo "test-linux-ci: test-{python} wrote no test-results/"; fi'
                ),
            )
        ],
        'chmod -R a+rwX /results',
        # The container's peak memory (cgroup v2), all of it: uv's installs, the test run and the
        # page cache, which the kernel reclaims before it kills anything (so it can read 2 GB on
        # a healthy run); the memory guard watches the container less its page cache
        'peak=$(cat /sys/fs/cgroup/memory.peak 2>/dev/null || echo unknown)',
        'echo "container peak memory (page cache included): $peak bytes"',
        'exit "$status"',
    ])


@nox.session(venv_backend='none', name='test-linux-ci', default=False)
def test_linux_ci(session: nox.Session) -> None:
    """Run the tests as CircleCI's Linux job does, in Docker, with its memory and CPUs.

    Reads the job (``test-python-3-15-linux``) from .circleci/continue_config.yml: its image
    (``cimg/python:<PYTHON_VERSION>``), its resource class's memory and CPUs (``small``:
    2 GB and 1 CPU; the container gets no swap, as the job has none) and its environment
    (``PYTEST_WORKERS=0``: serial; ``GLITCHYGAMES_TEST_RSS_LIMIT_MB``: tests/memory_guard.py),
    plus ``CI=true`` and ``CIRCLECI=true`` as CircleCI sets them.

    The container gets what git would commit from this checkout (tracked files and untracked
    ones not ignored, uncommitted changes included; never ignored files, and no submodule's
    contents, as CircleCI's checkout has none) and a .git cloned from the repository's git
    directory, mounted read-only at its own path, so it runs from a worktree too. Its HEAD is this
    checkout's, on its branch, and its remote branches are this checkout's, as fresh as its last
    fetch (CircleCI fetches its own). Then it installs fontconfig, uv and Python at the job's
    versions, then nox as a uv tool, and runs each Python's test session (``nox -s test-3.15``),
    as the job does (on one machine: the job's split is left out). Each one's test results come
    back to test-results/linux-ci/test-<python>/ (junit.xml). The uv cache is kept in a Docker
    volume between runs.
    The image is amd64, as CircleCI's machines are (the same wheels; emulated on Apple silicon, so
    slower than CI). Made on macOS; on a Linux host the results are made writable for any user.
    """
    configuration = _CIRCLECI_CONFIG.read_text(encoding='utf-8')
    image, resource_class, job_environment = _linux_ci_job_settings(configuration=configuration)
    if resource_class not in _CIRCLECI_DOCKER_RESOURCES:
        session.error(f'{_CIRCLECI_LINUX_JOB}: unknown resource class {resource_class!r}')
    memory, cpus = _CIRCLECI_DOCKER_RESOURCES[resource_class]
    checkout = _host_checkout(session)
    script = _linux_ci_script(
        python_versions=[
            _circleci_parameter(configuration=configuration, name=name)
            for name in ('PYTHON_VERSION',)
        ],
        uv_version=_circleci_parameter(configuration=configuration, name='UV_VERSION'),
        nox_version=_circleci_parameter(configuration=configuration, name='NOX_VERSION'),
        apt_packages=_linux_ci_job_packages(configuration=configuration),
        checkout=checkout,
    )
    environment = {
        **{
            name: value
            for name, value in job_environment.items()
            if name not in LINUX_CI_SESSION_LEAVES_OUT
        },
        'CI': 'true',
        'CIRCLECI': 'true',
    }
    results = _LINUX_CI_RESULTS.resolve()
    shutil.rmtree(results, ignore_errors=True)
    if results.exists():
        session.error(f'{results} could not be emptied: remove it, then run again')
    results.mkdir(parents=True)
    # The container's user is not this one: it must be able to write the results
    results.chmod(0o777)
    file_list = Path(session.create_tmp()).resolve() / 'files'
    file_list.write_bytes(checkout.files)
    container_name = f'glitchygames-linux-ci-{os.getpid()}'
    session.log(f'{image}: {resource_class} ({memory} memory, {cpus} CPU), {job_environment}')
    try:
        _run_awake(
            session,
            'docker',
            'run',
            '--rm',
            '--init',
            '--name',
            container_name,
            f'--memory={memory}',
            # The same as --memory: no swap on top of it
            f'--memory-swap={memory}',
            f'--cpus={cpus}',
            # CircleCI's machines are amd64: the same wheels (taplo has no arm64 Linux wheel, and
            # building it from source ran out of the 2 GB), emulated on Apple silicon
            f'--platform={_LINUX_CI_PLATFORM}',
            *(
                argument
                for name, value in environment.items()
                for argument in ('--env', f'{name}={value}')
            ),
            '--env',
            f'UV_CACHE_DIR={_LINUX_CI_UV_CACHE}',
            '--volume',
            f'{Path.cwd()}:/source:ro',
            '--volume',
            f'{checkout.common_directory}:{checkout.common_directory}:ro',
            '--volume',
            f'{file_list}:{_LINUX_CI_FILE_LIST}:ro',
            '--volume',
            f'{results}:/results',
            '--volume',
            f'{_LINUX_CI_UV_CACHE_VOLUME}:{_LINUX_CI_UV_CACHE}',
            image,
            'bash',
            '-c',
            script,
            external=True,
        )
    finally:
        # Gone already after a normal end (--rm): "No such container" (exit 1) is expected
        session.run(
            'docker',
            'rm',
            '--force',
            container_name,
            external=True,
            silent=True,
            success_codes=[0, 1],
        )


# The .deb's container check (plans/lucid-circuit-linux.md, section 7): the Pi 5 that builds it runs
# Ubuntu 26.04 (ansible/inventory.yml), and 24.04's glibc is older
_DEB_PACKAGE_DIRECTORY = Path('scripts/deb_package')
_DEB_PACKAGE_PLATFORM = 'linux/arm64'
_DEB_PACKAGE_RELEASE = 'ubuntu:26.04'
_DEB_PACKAGE_OLDER_RELEASE = 'ubuntu:24.04'


@nox.session(venv_backend='none', name='deb-package', default=False)
def deb_package(session: nox.Session) -> None:
    """Check a .deb of the local AI service, built on a Pi, in arm64 containers.

    On the release that built it (an image with systemd running and a user, player, whose
    manager runs): the install and the setup job enabled for every user, `llama-server
    --version` and the CPU variant it loads (its `load_backend` line), the sidecar importing
    glitchygames_ai_service, an upgrade to the same package with a newer version while a unit
    runs (the unit stops; player's models, keys and history stay: Review focus 4), and `dpkg -r`
    leaving nothing under /opt/glitchygames/ai or among the user units. Then, on an older
    release, that apt refuses it. The checks are scripts/deb_package/check_package.sh. Manual:
    it needs Docker and a .deb (`ansible/roles/ai_package` builds one on each Linux host).

    Usage:
        nox -s deb-package -- PATH_TO_DEB
        nox -s deb-package -- PATH_TO_DEB --release debian:trixie --older-release debian:bookworm
    """
    parser = argparse.ArgumentParser(prog='nox -s deb-package --')
    parser.add_argument('deb', type=Path, help='the .deb to check')
    parser.add_argument(
        '--release', default=_DEB_PACKAGE_RELEASE, help='the image of the release that built it'
    )
    parser.add_argument(
        '--older-release',
        default=_DEB_PACKAGE_OLDER_RELEASE,
        help='the image of an older release, whose glibc the package must refuse',
    )
    arguments = parser.parse_args(session.posargs)
    deb = arguments.deb.resolve()
    if not deb.is_file():
        session.error(f'{deb} is not a file')
    checks = _DEB_PACKAGE_DIRECTORY.resolve()
    image = f'glitchygames-deb-package:{arguments.release.replace(":", "-").replace("/", "-")}'
    session.run(
        'docker',
        'build',
        '--quiet',
        f'--platform={_DEB_PACKAGE_PLATFORM}',
        '--build-arg',
        f'RELEASE={arguments.release}',
        '--tag',
        image,
        str(checks),
        external=True,
    )
    mounts = ['--volume', f'{deb.parent}:/debs:ro', '--volume', f'{checks}:/checks:ro']
    container_name = f'glitchygames-deb-package-{os.getpid()}'
    try:
        # systemd as PID 1, so the maintainer scripts reach real user managers
        session.run(
            'docker',
            'run',
            '--detach',
            '--name',
            container_name,
            f'--platform={_DEB_PACKAGE_PLATFORM}',
            '--privileged',
            '--cgroupns=host',
            '--volume',
            '/sys/fs/cgroup:/sys/fs/cgroup:rw',
            '--tmpfs',
            '/run',
            '--tmpfs',
            '/run/lock',
            *mounts,
            image,
            external=True,
            silent=True,
        )
        session.run(
            'docker',
            'exec',
            container_name,
            'sh',
            '/checks/check_package.sh',
            'installed',
            f'/debs/{deb.name}',
            external=True,
        )
    finally:
        session.run(
            'docker',
            'rm',
            '--force',
            container_name,
            external=True,
            silent=True,
            success_codes=[0, 1],
        )
    session.run(
        'docker',
        'run',
        '--rm',
        f'--platform={_DEB_PACKAGE_PLATFORM}',
        *mounts,
        arguments.older_release,
        'sh',
        '/checks/check_package.sh',
        'refused',
        f'/debs/{deb.name}',
        external=True,
    )


@nox.session(venv_backend='none', name='build-sdl-x11', default=False)
def build_sdl_x11(session: nox.Session) -> None:
    """Build SDL with x11 for macOS, so pygame-ce draws on XQuartz (compare-drivers' x11-macos).

    pygame-ce's macOS SDL has no x11. scripts/build_sdl_x11.py builds the SDL version the wheel
    reports, from its GitHub release tarball (SHA-256 pinned per version), with x11 enabled
    against XQuartz (/opt/X11), into ~/Library/Caches/glitchygames/sdl-x11/<version>/ (reused
    when present), then checks that pygame opens and fills a window on XQuartz with
    SDL_DYNAMIC_API naming the library (SDL's dynamic API then runs it in place of the wheel's
    SDL). `nox -s compare-drivers` builds it when needed; this session builds and checks it
    alone. Arguments after `--` go to the script's build command (e.g. `--cache-root DIR`).
    """
    if sys.platform != 'darwin':
        session.error('SDL with x11 is built for macOS only (Linux has x11 in its own SDL)')
    _wait_for_xquartz(session)
    session.run(
        'uv',
        'run',
        'python',
        'scripts/build_sdl_x11.py',
        'build',
        '--check',
        *session.posargs,
        external=True,
    )


# compare-drivers: its output folder (test-results/ is git-ignored), its xdist workers per run
# (a modest count keeps the machine usable: the runs go one after another, and the container's
# run counts too; all cores starved other work), and the master seed each test's unseeded
# engines draw from (with its node id)
_COMPARE_DRIVERS_OUTPUT = Path('test-results/driver-comparison/nox')
# While a comparison runs, the last complete one waits here, and goes back to the output folder
# if this one fails (a run that recorded no test, a pytest that could not run, Ctrl-C); the
# failed comparison's runs are then kept in the failed folder for a look (BUGS.md #192)
_COMPARE_DRIVERS_PREVIOUS = Path('test-results/driver-comparison/nox-previous')
_COMPARE_DRIVERS_FAILED = Path('test-results/driver-comparison/nox-failed')
# Held by the one compare-drivers running (a filelock lock, released when its process ends,
# however it ends): every comparison sets the last one aside and writes the same folders, so a
# second one at the same time (one by hand during a push's hook) deleted the first's runs under
# it (a FileNotFoundError in its fingerprints) and was itself wrecked
_COMPARE_DRIVERS_LOCK = Path('test-results/driver-comparison/compare-drivers.lock')
# Each run's xdist workers without --workers: four, so the by-hand matrix (Docker, XQuartz)
# leaves the machine usable (docs/quality/driver_comparison.md). The pre-push hook passes
# --workers auto (every core): a push is waited for (2026-11-13: 10 minutes instead of 19)
_COMPARE_DRIVERS_WORKERS = '4'
_WORKERS_OPTION = '--workers'
_EVERY_CORE = 'auto'
_COMPARE_DRIVERS_SEED = 20261023
# Seeded tests derive their fresh seeds from it (glitchygames/testing/regressed_seeds.py)
_FRESH_SEED_KEY_OPTION = '--fresh-seed-key'
_FRAME_FINGERPRINTS_PLUGIN = 'glitchygames.testing.frame_fingerprints'
# The plugin's option that runs only the tests marked draws_frames: the others present nothing
# and leave the canvas, so they have no frame to compare (the plugin fails a test whose marker
# is wrong; plans/2026-11-22-compare-drivers-only-drawing-tests.md)
_DRAWS_FRAMES_ONLY_OPTION = '--draws-frames-only'
# pytest's exit codes the comparison continues after: all passed, or some tests failed (a
# failure on one configuration is a finding, reported with the frames)
_PYTEST_FINISHED_CODES = [0, 1]
_DRIVERS_OPTION = '--drivers'
# compare-drivers fails, after its report is written, when a test presents different frames on
# two configurations (the pre-push hook passes it; by hand it only reports)
_FAIL_ON_DIFFERENCE_OPTION = '--fail-on-difference'
_SOUND_OPTION = '--sound'
# The pre-push hook's: skip the comparison when no pushed path can change a frame
_SKIP_WHEN_FRAMES_CANNOT_CHANGE_OPTION = '--skip-when-frames-cannot-change'
# The paths whose changes cannot change a frame a test presents: plans, docs, the replay ledger's
# rows, CI configuration, the bug files (bugs/), and Markdown at the repository's root (BUGS.md,
# CLAUDE.md, ...). An allowlist: any other path (the engine, games, apps, demos, tests, the
# scripts tests import, uv.lock, pyproject.toml, the suite's configuration, a directory added
# later) is compared. The
# comparison judges frames only (a failing test is test-random's to catch), so a docs file a test
# checks may fail that test but never change a frame
_PATH_PREFIXES_THAT_CANNOT_CHANGE_FRAMES = (
    'plans/',
    'docs/',
    'quality/',
    '.circleci/',
    '.github/',
    'bugs/',
)
# pre-commit's "from" for a branch new to the remote
_NO_COMMIT_NAME_CHARACTERS = frozenset('0')


@dataclasses.dataclass(frozen=True)
class _CompareDriversOptions:
    """compare-drivers' options, read from its arguments (``_compare_drivers_arguments``).

    A dataclass, not pydantic: the noxfile runs in nox's own environment (CI's nox is a uv tool
    without the project's packages).

    Attributes:
        drivers: The configurations asked for (None: every available one).
        sound: The container plays its sound through the Mac's PulseAudio.
        fail_on_difference: A driver difference fails the session (the pre-push hook).
        workers: Each run's xdist workers: a whole number, or ``auto`` (every core).
        skip_when_frames_cannot_change: Skip the comparison when no pushed path can change a
            frame (the pre-push hook; ``_why_no_frame_can_change``).
        selection: The remaining arguments (test paths; none: the suite).

    """

    drivers: str | None
    sound: bool
    fail_on_difference: bool
    workers: str
    skip_when_frames_cannot_change: bool
    selection: tuple[str, ...]


def _take_option_value(
    session: nox.Session, *, arguments: list[str], option: str, what: str
) -> str | None:
    """Take ``OPTION VALUE`` or ``OPTION=VALUE`` out of ``arguments``; return the value.

    Args:
        session: The nox session (for a refusal).
        arguments: The arguments (changed in place).
        option: The option, e.g. ``--drivers``.
        what: What its value is, for the refusal of a missing one.

    Returns:
        Its value, or None when it was not given.

    """
    for index, argument in enumerate(arguments):
        if argument.startswith(f'{option}='):
            del arguments[index]
            return argument.partition('=')[2]
        if argument == option:
            if index + 1 >= len(arguments):
                session.error(f'{option} takes {what}')
            value = arguments[index + 1]
            del arguments[index : index + 2]
            return value
    return None


def _compare_drivers_arguments(session: nox.Session) -> _CompareDriversOptions:
    """Read compare-drivers' options; the arguments left over select tests.

    The options: ``--drivers A,B``, ``--sound``, ``--fail-on-difference``, ``--workers N|auto``,
    ``--skip-when-frames-cannot-change``.

    Args:
        session: The nox session (its posargs).

    Returns:
        The options.

    """
    arguments = list(session.posargs)
    drivers = _take_option_value(
        session, arguments=arguments, option=_DRIVERS_OPTION, what='a comma-separated list'
    )
    workers_what = f'a whole number of at least 1, or {_EVERY_CORE}'
    workers = _take_option_value(
        session, arguments=arguments, option=_WORKERS_OPTION, what=workers_what
    )
    if workers is None:
        workers = _COMPARE_DRIVERS_WORKERS
    elif workers != _EVERY_CORE and not (workers.isdigit() and int(workers) >= 1):
        session.error(f'{_WORKERS_OPTION} takes {workers_what}, not {workers!r}')
    sound = _SOUND_OPTION in arguments
    if sound:
        arguments.remove(_SOUND_OPTION)
    fail_on_difference = _FAIL_ON_DIFFERENCE_OPTION in arguments
    if fail_on_difference:
        arguments.remove(_FAIL_ON_DIFFERENCE_OPTION)
    skip_when_frames_cannot_change = _SKIP_WHEN_FRAMES_CANNOT_CHANGE_OPTION in arguments
    if skip_when_frames_cannot_change:
        arguments.remove(_SKIP_WHEN_FRAMES_CANNOT_CHANGE_OPTION)
    return _CompareDriversOptions(
        drivers=drivers,
        sound=sound,
        fail_on_difference=fail_on_difference,
        workers=workers,
        skip_when_frames_cannot_change=skip_when_frames_cannot_change,
        selection=tuple(arguments),
    )


def _path_cannot_change_frames(*, path: str) -> bool:
    """Tell whether a changed path cannot change a frame a test presents.

    Args:
        path: A repository path, as ``git diff --name-only`` prints it.

    Returns:
        True for a path under ``_PATH_PREFIXES_THAT_CANNOT_CHANGE_FRAMES``, or a Markdown file at
        the repository's root; False for every other path.

    """
    return path.startswith(_PATH_PREFIXES_THAT_CANNOT_CHANGE_FRAMES) or (
        '/' not in path and path.endswith('.md')
    )


def _pushed_paths(session: nox.Session) -> list[str] | None:
    """Return the paths the push being checked changes, from pre-commit's range.

    pre-commit gives a pre-push hook ``PRE_COMMIT_FROM_REF`` (the remote's commit, all zeros for
    a branch new to it) and ``PRE_COMMIT_TO_REF`` (the commit pushed). A new branch's range
    starts where it left ``origin/main``.

    Args:
        session: The nox session (to run git).

    Returns:
        The changed paths, or None when they are not known: not run by a push, or git could not
        read the range (then the comparison runs).

    """
    to_reference = os.environ.get('PRE_COMMIT_TO_REF')
    from_reference = os.environ.get('PRE_COMMIT_FROM_REF')
    if not to_reference or not from_reference:
        return None
    try:
        if set(from_reference) <= _NO_COMMIT_NAME_CHARACTERS:
            from_reference = _host_git(session, 'merge-base', 'origin/main', to_reference).strip()
        listing = _host_git(session, 'diff', '--name-only', from_reference, to_reference)
    except CommandFailed:
        return None
    return [line for line in listing.splitlines() if line]


def _why_no_frame_can_change(session: nox.Session) -> str | None:
    """Say why the comparison can be skipped: no pushed path can change a frame.

    Args:
        session: The nox session (to run git).

    Returns:
        The reason, or None when the comparison must run (a path that can change a frame, or a
        push whose paths are not known).

    """
    paths = _pushed_paths(session)
    if paths is None:
        return None
    if not all(_path_cannot_change_frames(path=path) for path in paths):
        return None
    return (
        f'No pushed path can change a frame ({len(paths)} changed, all plans, docs, ledger rows, '
        'CI configuration or root Markdown): the driver comparison is skipped'
    )


@dataclasses.dataclass(frozen=True)
class _DifferingTests:
    """The tests a comparison found differing, split by cause (node ids).

    Attributes:
        frames: Tests that present different frames on two configurations.
        audio: Tests that failed on a native run because the machine's audio was unavailable
            (``scripts/native_audio_health.py``): not frame differences.

    """

    frames: list[str]
    audio: list[str]


# The configurations that are the machine's own driver (scripts/driver_configurations.py's
# NATIVE_CONFIGURATIONS; the noxfile cannot import it, CI's nox lacks the project's packages)
_NATIVE_CONFIGURATION_NAMES = ('cocoa', 'windows', 'wayland', 'x11')
# A test on the native run that takes longer than this fails (pytest-timeout, the thread method).
# Native runs only, never CI or a plain pytest: on 2026-11-20 a hung pygame.mixer.init (SDL's audio
# thread crashed and pygame-ce's parachute handler spun on it, #252) held the native run until it
# was killed by hand. A crash now fails at once; this limit still catches a hang that is not a
# crash. It is longer than any test's own wait on a child (300 s at most;
# tests/test_per_test_limit.py checks it), so under load a test's own timeout, which stops and reaps
# its child, fires first: at 120 s, at a load average of 176, the limit ended a test waiting on its
# Mr. Muncher replay, as bugs/2026-11-20-process-stop-tests-failed-under-load.md records. The thread
# method ends the worker process (xdist reports the crash and replaces the worker) where the signal
# method would not interrupt a call stuck inside a C library. `os._exit` runs no fixture teardown,
# so tests/per_test_limit.py kills and reaps the test's children first (it left them running:
# reproduced 2026-11-22; the bug record
# bugs/2026-11-20-native-run-burned-two-hours-on-a-broken-coreaudio.md)
_NATIVE_RUN_TIMEOUT_SECONDS = 360
# Ten seconds before that, faulthandler (pytest's faulthandler_timeout) writes every thread's
# stack to the worker's real stderr. pytest-timeout's own stack dump goes through the terminal
# writer, which an xdist worker does not forward (measured: nothing is shown), so without this
# the failure would name the test and no stack
_NATIVE_RUN_STACK_DUMP_SECONDS = _NATIVE_RUN_TIMEOUT_SECONDS - 10
_NATIVE_RUN_TIMEOUT_ARGUMENTS = (
    f'--timeout={_NATIVE_RUN_TIMEOUT_SECONDS}',
    '--timeout-method=thread',
    '-o',
    f'faulthandler_timeout={_NATIVE_RUN_STACK_DUMP_SECONDS}',
)


@dataclasses.dataclass(frozen=True)
class _RunSettings:
    """What every run of a comparison shares.

    Attributes:
        workers: Each run's xdist workers (``--workers``: a whole number, or ``auto``).
        fresh_seed_key: The comparison's key for seeded tests' fresh seeds
            (``--fresh-seed-key``): every run, and every re-run, of a test plays the same game
            (glitchygames/testing/regressed_seeds.py), and each comparison draws a new one.
        container_audio_driver: The Linux container's audio driver (``dummy`` or
            ``pulseaudio``).

    """

    workers: str
    fresh_seed_key: str
    container_audio_driver: str = 'dummy'


def _run_fingerprinted_tests(
    session: nox.Session,
    *,
    configuration: dict[str, Any],
    directory: Path,
    arguments: list[str],
    settings: _RunSettings,
) -> None:
    """Run tests on one driver configuration with the frame fingerprints plugin.

    Coverage is off (it would only slow the runs); the live log shows warnings only. Only the
    tests marked ``draws_frames`` run (``--draws-frames-only``): no other test has frames to
    compare.

    Args:
        session: The nox session.
        configuration: A planned configuration (scripts/driver_configurations.py's
            ``PlannedConfiguration`` as JSON): its name, environment and where it runs.
        directory: The run's fingerprints directory (relative to the checkout).
        arguments: More pytest arguments (the test selection, the image request).
        settings: Its workers and the container's audio driver.

    """
    environment: dict[str, str] = configuration['environment']
    pytest_arguments = [
        '-n',
        settings.workers,
        '--no-cov',
        '--log-cli-level=WARNING',
        f'--junitxml={directory}/junit.xml',
        '--hypothesis-seed=0',
        '-p',
        _FRAME_FINGERPRINTS_PLUGIN,
        f'--frame-fingerprints={directory}',
        f'--frame-fingerprints-seed={_COMPARE_DRIVERS_SEED}',
        f'{_FRESH_SEED_KEY_OPTION}={settings.fresh_seed_key}',
        _DRAWS_FRAMES_ONLY_OPTION,
        *(
            _NATIVE_RUN_TIMEOUT_ARGUMENTS
            if configuration['name'] in _NATIVE_CONFIGURATION_NAMES
            else ()
        ),
        *arguments,
    ]
    if configuration['runs_in_linux_container']:
        _run_in_linux_x11_container(
            session,
            command=[
                'sh',
                '-c',
                f'{_LINUX_X11_SYNC} && exec uv run pytest -p no:cacheprovider "$@"',
                'pytest',
                *pytest_arguments,
            ],
            video_driver=environment['SDL_VIDEODRIVER'],
            audio_driver=settings.container_audio_driver,
            success_codes=_PYTEST_FINISHED_CODES,
        )
        return
    _run_awake(
        session,
        'uv',
        'run',
        'pytest',
        *pytest_arguments,
        env=environment,
        success_codes=_PYTEST_FINISHED_CODES,
        external=True,
    )


def _plan_driver_configurations(
    session: nox.Session, *, drivers: str | None, output: Path
) -> list[dict[str, Any]]:
    """Choose compare-drivers' configurations (scripts/driver_configurations.py), dummy first.

    Builds SDL with x11 when x11-macos is chosen.

    Args:
        session: The nox session.
        drivers: The configurations asked for (None: every available one).
        output: The comparison's folder (the plan goes in it).

    Returns:
        The planned configurations (``PlannedConfiguration`` as JSON).

    """
    plan_path = output / 'plan.json'
    session.run(
        'uv',
        'run',
        'python',
        '-m',
        'scripts.driver_configurations',
        'plan',
        f'--output={plan_path}',
        *([] if drivers is None else [f'{_DRIVERS_OPTION}={drivers}']),
        external=True,
    )
    return json.loads(plan_path.read_text(encoding='utf-8'))['configurations']


def _prepare_driver_configurations(
    session: nox.Session, *, configurations: list[dict[str, Any]], sound: bool
) -> str:
    """Start what the configurations need: XQuartz, PulseAudio (``--sound``); check x11-macos.

    Args:
        session: The nox session.
        configurations: The planned configurations.
        sound: The container plays its sound through the Mac's PulseAudio.

    Returns:
        The container's audio driver: ``pulseaudio``, or ``dummy``.

    """
    in_container = any(configuration['runs_in_linux_container'] for configuration in configurations)
    libraries = [
        configuration['environment']['SDL_DYNAMIC_API']
        for configuration in configurations
        if 'SDL_DYNAMIC_API' in configuration['environment']
    ]
    if in_container or libraries:
        _wait_for_xquartz(session)
    for library in libraries:
        session.run(
            'uv',
            'run',
            'python',
            'scripts/build_sdl_x11.py',
            'check',
            f'--library={library}',
            external=True,
        )
    if sound and in_container and _start_pulseaudio(session):
        return 'pulseaudio'
    return 'dummy'


def _run_timed_configurations(
    session: nox.Session,
    *,
    runs: list[tuple[dict[str, Any], str]],
    output: Path,
    arguments: list[str],
    settings: _RunSettings,
) -> Path:
    """Run the suite on each configuration, one after another, timing each run.

    Args:
        session: The nox session.
        runs: Each run's configuration and directory name.
        output: The comparison's folder.
        arguments: More pytest arguments (the test selection).
        settings: Each run's workers and the container's audio driver.

    Returns:
        The file of each run's seconds by its directory name (JSON).

    """
    run_seconds: dict[str, float] = {}
    for configuration, directory_name in runs:
        started = time.monotonic()
        _run_fingerprinted_tests(
            session,
            configuration=configuration,
            directory=output / directory_name,
            arguments=arguments,
            settings=settings,
        )
        run_seconds[directory_name] = time.monotonic() - started
        session.log(f'{directory_name}: {run_seconds[directory_name]:.0f} s')
    run_seconds_path = output / 'run-seconds.json'
    run_seconds_path.write_text(json.dumps(run_seconds, indent=2), encoding='utf-8')
    return run_seconds_path


def _set_aside_previous_comparison(*, output: Path, previous: Path) -> None:
    """Move the last complete comparison aside, and make the output folder empty for this one.

    A previous folder already there was left by a session that ended before it could put it
    back (killed): it is still the last complete comparison, so it stays, and the output folder
    (that session's unfinished runs) is removed.

    Args:
        output: The comparison's folder.
        previous: Where the last complete comparison waits.

    """
    if previous.exists():
        shutil.rmtree(output, ignore_errors=True)
    elif output.exists():
        output.rename(previous)
    output.mkdir(parents=True)


def _restore_previous_comparison(
    session: nox.Session, *, output: Path, previous: Path, failed: Path
) -> None:
    """Keep a failed comparison's runs in the failed folder; put the last complete one back.

    Args:
        session: The nox session (for its log).
        output: The comparison's folder, holding the failed comparison's runs.
        previous: Where the last complete comparison waits (absent: there was none).
        failed: Where the failed comparison's runs are kept (replacing an earlier failure's).

    """
    shutil.rmtree(failed, ignore_errors=True)
    if output.exists():
        output.rename(failed)
    if previous.exists():
        previous.rename(output)
        kept = f'the last complete comparison is still in {output}'
    else:
        kept = 'there is no earlier complete comparison'
    session.log(f'The comparison did not finish: its runs are in {failed}; {kept}')


@nox.session(venv_backend='none', name='compare-drivers', default=False)
def compare_drivers(session: nox.Session) -> None:
    """Compare the frames tests present on every SDL driver configuration available here.

    Every local `pytest` run compares the dummy driver with the native one already
    (tests/driver_comparison.py); this session is the on-demand, deeper check, an N-way matrix.
    The configurations (scripts/driver_configurations.py): `dummy` (the baseline), the native
    driver (`cocoa`, `windows`, `wayland` or `x11`), and on macOS `x11-macos` (x11 drawing on
    XQuartz through an SDL built with x11, `nox -s build-sdl-x11`, built here when needed) and
    `x11-linux` (the Linux container of `test-linux-x11`, forwarding to XQuartz: needs Docker).
    By default every configuration available here runs; `-- --drivers dummy,cocoa,x11-macos`
    chooses (dummy is always the baseline). Every configuration draws in software through the
    same code and the engine presents opaque frames, so a test should present the same pixels
    on each; a difference is a driver dependence (BUGS.md #142, #189).

    The frame fingerprints plugin (glitchygames/testing/frame_fingerprints.py) records every
    frame each test presents. The suite runs twice on dummy (tests whose frames differ between
    those runs are nondeterministic: listed apart, never counted as driver differences; mark
    them `@pytest.mark.frames_vary(reason=...)`) and once on each other configuration, one run
    after another with 4 workers each (`-- --workers N`, or `-- --workers auto` for every core:
    the pre-push hook's); scripts/driver_frame_matrix.py compares every pair. With
    `--skip-when-frames-cannot-change` (the pre-push hook's) a push changing only paths that cannot
    change a frame (`_path_cannot_change_frames`) is not compared. The
    differing tests are re-run on every configuration saving PNGs of the frames around their
    first difference (each re-run stops once it has saved them, unless they reach the test's
    final frame), and each differing pair gets a difference image (differing pixels magenta) under
    test-results/driver-comparison/nox/differences/<first>-vs-<second>/. The report,
    test-results/driver-comparison/nox/matrix.md, has each run's time, a summary per pair, the
    patterns of agreement and a table per test (first differing frame, differing pixels,
    linked images); the summary is printed at the end. It reports; it does not fail on a
    difference, unless given `--fail-on-difference` (the pre-push hook, with `--drivers native`:
    dummy and every native driver available here): then a test presenting different frames on
    two configurations fails the session, after the report is written.

    It fails when a run recorded no test (pytest ran none: `-- --help` or `--collect-only`
    reach every run and exit 0), naming the run, rather than report that every configuration
    agrees (BUGS.md #192), and when a pytest run cannot run at all. A comparison that fails (or
    is interrupted) never replaces the last complete one: that one waits in
    test-results/driver-comparison/nox-previous/ while the comparison runs and goes back to
    nox/ when it fails, and the failed comparison's runs are kept in
    test-results/driver-comparison/nox-failed/.

    The container uses dummy audio; `--sound` plays its sound through the Mac's PulseAudio, as
    `test-linux-x11` does. Other arguments after `--` select tests, e.g. `nox -s
    compare-drivers -- tests/scenes`. The host runs use the project's own environment (`uv
    run`), as a developer's `uv run pytest` does; each names its driver, so none starts a
    comparison of its own. The font cache fill (`nox -s font-cache`) runs first, in that
    environment.
    """
    options = _compare_drivers_arguments(session)
    if options.skip_when_frames_cannot_change:
        reason = _why_no_frame_can_change(session)
        if reason is not None:
            session.log(reason)
            return
    # The runs read the font cache the fill makes (tests/filled_font_cache.py), in the project's
    # environment as they run; a failed fill stops the comparison, as a run would fail on it
    _glitchygames(session, *_FONT_CACHE_FILL[1:], environment=_filled_font_cache_environment())
    output = _COMPARE_DRIVERS_OUTPUT
    with _only_comparison(session, lock_path=_COMPARE_DRIVERS_LOCK):
        _set_aside_previous_comparison(output=output, previous=_COMPARE_DRIVERS_PREVIOUS)
        try:
            differing_tests = _compare_driver_configurations(
                session, output=output, options=options
            )
        except BaseException:
            # Whatever ended it (a failed command, a refusal, Ctrl-C), the last complete
            # comparison stays the report
            _restore_previous_comparison(
                session,
                output=output,
                previous=_COMPARE_DRIVERS_PREVIOUS,
                failed=_COMPARE_DRIVERS_FAILED,
            )
            raise
        shutil.rmtree(_COMPARE_DRIVERS_PREVIOUS, ignore_errors=True)
    # A completed comparison: its report stays the last one, whatever this decides
    if differing_tests.audio:
        session.error(
            f'audio failed in {len(differing_tests.audio)} test(s) on the native driver '
            f"({', '.join(differing_tests.audio)}): the machine's audio was unavailable "
            '(CoreAudio error or mixer not initialized), not a frame difference. Run it again; '
            'if it keeps failing, sudo killall coreaudiod. Report: '
            f'{output / "matrix.md"}'
        )
    if options.fail_on_difference and differing_tests.frames:
        session.error(
            f'{len(differing_tests.frames)} test(s) presented different frames on two driver '
            f'configurations: {", ".join(differing_tests.frames)}. Report and difference images: '
            f'{output / "matrix.md"}. A driver dependence is a bug (BUGS.md); a test whose frames '
            'vary by design takes @pytest.mark.frames_vary(reason=...). '
            'SKIP=compare-drivers git push skips the check'
        )


@contextlib.contextmanager
def _only_comparison(session: nox.Session, *, lock_path: Path) -> Generator[None]:
    """Hold compare-drivers' lock for the comparison inside; refuse when another holds it.

    Refused at once, not waited for: a comparison takes minutes, and the one running (a push's
    hook, or one by hand) is the one to let finish.

    Args:
        session: The nox session (for the refusal).
        lock_path: The lock file (its folder is made if missing).

    Yields:
        Nothing; the comparison runs inside, holding the lock.

    """
    # Imported here: the dev extra has filelock (compare-drivers runs in the project's
    # environment, `uv run --extra dev nox`); CI's nox, a uv tool, never imports it
    from filelock import FileLock, Timeout

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(lock_path)
    try:
        lock.acquire(timeout=0)
    except Timeout:
        session.error(
            f'Another compare-drivers is running (it holds {lock_path}): both would write '
            f'{_COMPARE_DRIVERS_OUTPUT} and wreck each other. Let it finish, then run this again'
        )
    try:
        yield
    finally:
        lock.release()


def _compare_driver_configurations(
    session: nox.Session, *, output: Path, options: _CompareDriversOptions
) -> _DifferingTests:
    """Run compare-drivers' comparison into its (empty) folder: see ``compare_drivers``.

    Args:
        session: The nox session.
        output: The comparison's folder.
        options: The session's options (drivers, sound, workers, test selection).

    Returns:
        The tests whose frames differ between configurations (nondeterministic and
        ``frames_vary`` tests left out), by node id, apart from those that failed because the
        native audio was unavailable (``scripts/native_audio_health.py``); none when every
        configuration agrees.

    """
    configurations = _plan_driver_configurations(session, drivers=options.drivers, output=output)
    # Before the long runs: a CoreAudio that hangs or refuses to start would otherwise cost hours
    # and then blame the change's frames (scripts/native_audio_health.py)
    session.run(
        'uv',
        'run',
        'python',
        '-m',
        'scripts.native_audio_health',
        'probe',
        f'--plan={output / "plan.json"}',
        external=True,
    )
    settings = _RunSettings(
        workers=options.workers,
        # Drawn once: the dummy runs, the native ones and the re-runs all play each fresh-seeded
        # test's same game (bugs/2026-12-16-driver-comparison-compared-two-different-games.md)
        fresh_seed_key=secrets.token_hex(8),
        container_audio_driver=_prepare_driver_configurations(
            session, configurations=configurations, sound=options.sound
        ),
    )
    runs = [
        (configuration, configuration['name'])
        for configuration in configurations
        if configuration['name'] != 'dummy'
    ]
    runs[:0] = [(configurations[0], 'dummy-1'), (configurations[0], 'dummy-2')]
    run_seconds_path = _run_timed_configurations(
        session,
        runs=runs,
        output=output,
        arguments=list(options.selection),
        settings=settings,
    )
    matrix_command = [
        'uv',
        'run',
        'python',
        '-m',
        'scripts.driver_frame_matrix',
        *(
            f'{configuration["name"]}={output / directory_name}'
            for configuration, directory_name in runs
        ),
        f'--output={output}',
        f'--run-seconds={run_seconds_path}',
        # Named in the summary, with the command replaying each differing test's game
        f'{_FRESH_SEED_KEY_OPTION}={settings.fresh_seed_key}',
    ]
    request = output / 'image-request.json'
    summary = session.run(*matrix_command, f'--image-request={request}', external=True, silent=True)
    differing_tests = list(json.loads(request.read_text(encoding='utf-8'))['positions_by_test'])
    if not differing_tests:
        session.log(f'No driver differences: nothing to re-run\n{summary}')
        return _DifferingTests(frames=[], audio=[])
    # One node id per line, passed as @FILE: node ids may hold spaces
    tests_file = output / 'differing-tests.txt'
    tests_file.write_text('\n'.join(differing_tests) + '\n', encoding='utf-8')
    reruns = [
        (configuration, f'{configuration["name"]}-images') for configuration in configurations
    ]
    for configuration, directory_name in reruns:
        _run_fingerprinted_tests(
            session,
            configuration=configuration,
            directory=output / directory_name,
            arguments=[f'--frame-images-request={request}', f'@{tests_file}'],
            settings=settings,
        )
    session.run(
        *matrix_command,
        *(
            f'--rerun={configuration["name"]}={output / directory_name}'
            for configuration, directory_name in reruns
        ),
        external=True,
    )
    return _split_audio_failures(
        session,
        differing_tests=differing_tests,
        tests_file=tests_file,
        junit_paths=[
            output / directory_name / 'junit.xml'
            for configuration, directory_name in runs
            if configuration['name'] in _NATIVE_CONFIGURATION_NAMES
        ],
    )


def _split_audio_failures(
    session: nox.Session,
    *,
    differing_tests: list[str],
    tests_file: Path,
    junit_paths: list[Path],
) -> _DifferingTests:
    """Split the differing tests into frame differences and audio failures.

    A test that failed on a native run with a mixer-unavailable error (``CoreAudio error``,
    ``mixer not initialized``) differs because the machine had no audio, not because a frame
    changed (2026-11-20: 235 such tests were reported as frame differences).

    Args:
        session: The nox session.
        differing_tests: Every test found to present different frames.
        tests_file: Those tests, one node id per line.
        junit_paths: The native runs' junit reports.

    Returns:
        The tests split by cause.

    """
    output = session.run(
        'uv',
        'run',
        'python',
        '-m',
        'scripts.native_audio_health',
        'classify',
        f'--tests-file={tests_file}',
        *(f'--junit={junit_path}' for junit_path in junit_paths),
        external=True,
        silent=True,
    )
    classification = json.loads(str(output))
    if sorted(classification['audio'] + classification['frames']) != sorted(differing_tests):
        session.error('the audio classification lost or invented a differing test')
    return _DifferingTests(frames=classification['frames'], audio=classification['audio'])


@nox.session(venv_backend='none', name='browser', default=False)
def browser(session: nox.Session) -> None:
    """Build a game for the browser (PyScript, Pyodide 314) and serve it on localhost.

    scripts/build_browser_bundle.py writes build/browser/<game>: the page, the engine and our
    pygame-ce wheel. The wheel is built from the third_party/pygame-ce submodule the first time
    (several minutes) and reused while the submodule stays at the same commit. A submodule not
    checked out yet (a new worktree's) is checked out first; ``-- --wheel PATH`` uses a wheel
    built elsewhere instead (another checkout's dist-pyodide/) and needs no submodule. The page
    opens in the default browser; click it to play. Design:
    plans/2026-10-23-game-host-and-browser-runner.md.

    Usage:
        nox -s browser                                   # PaddleSlap
        nox -s browser -- mr-muncher                     # Another game
        nox -s browser -- clockwork-keep --port 9000     # Builder options after the game
        nox -s browser -- paddleslap -- --target-fps 30  # The game's own options after a --
    """
    arguments = session.posargs or ['paddleslap']
    session.run(
        'uv',
        'run',
        '--frozen',
        'python',
        '-m',
        'scripts.build_browser_bundle',
        # Before the game's own arguments, which may follow a -- that ends the builder's options
        '--serve',
        *arguments,
        external=True,
        # Unset (nox drops None): a session's own venv is not the project's, and uv would warn
        env={'VIRTUAL_ENV': None},
    )


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='timer-report', default=False)
def timer_report(session: nox.Session) -> None:
    """Report this machine's timer accuracy (diagnostic; always succeeds).

    The same command on every OS: scripts/timer_report.py detects the OS itself (macOS's
    kern.hv_vmm_present, Linux's hypervisor CPU flag) for whether it runs in a VM, then measures
    the CPU share and how late FastTimer, time.sleep and spin-only sleeps wake.
    """
    _install_from_lockfile(session, all_extras=False)
    session.run('python', 'scripts/timer_report.py')


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='font-sources', default=False)
def font_sources(session: nox.Session) -> None:
    """Fetch every remote font source of every font catalog and compare it with its pin.

    Development only, run by hand: it uses the network, so it is in neither the pre-push gate
    nor CI (a host's answer can change with nothing changed here, and tests never fetch).
    scripts/check_font_sources.py prints one line per source (Fontsource files, GitHub release
    assets and archive members, license artifacts with a URL origin) and fails when any differs
    from its catalog pin. Run it after adding or changing a catalog's remote sources.

    Usage:
        nox -s font-sources                                   # Every font catalog under src/
        nox -s font-sources -- --catalog path/to/catalog.toml # One catalog
    """
    _install_from_lockfile(session, all_extras=False)
    session.run('python', '-m', 'scripts.check_font_sources', *session.posargs)


# The only places with tests that take pytest-benchmark's ``benchmark`` fixture. performance-test
# collects just these: given the whole suite, --benchmark-only collected every test and skipped
# all the others. tests/test_benchmark_paths.py fails if a benchmark is added anywhere else
_BENCHMARK_PATHS = [
    'tests/benchmarks',
    'src/apps/bitmappy/tests/test_bitmappy_benchmarks.py',
    'src/games/drawing-fire/tests/test_drawing_fire_benchmarks.py',
    'src/games/brave-adventurer/tests/test_brave_adventurer_benchmarks.py',
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_sprite_kit.py',
]


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='performance-test', default=False)
def performance_test(session: nox.Session) -> None:
    """Run performance benchmarks; pass or fail, saving nothing into the repository.

    The results table goes to the log only. ``--benchmark-save`` wrote a run into the tracked
    ``.benchmarks/`` on every run, which nothing reads
    (plans/2026-11-04-performance-page-comparison.md, Step 3; the owner, 2026-11-23: no file a
    benchmark writes may get committed). The font cache fill comes first (``_fill_font_cache``): the
    benchmarks run under the harness, which reads the folder it fills.
    """
    _install_from_lockfile(session)
    if not _fill_font_cache(session):
        session.error(_font_cache_fill_failure())

    # Override addopts to avoid conflict with --cov flags from pyproject.toml. Its import mode
    # stays: pytest's default one changes sys.path as a tests package is entered
    _run_awake(
        session,
        'pytest',
        '-o',
        'addopts=',
        '--import-mode=importlib',
        '-p',
        'no:xdist',
        '--benchmark-only',
        # addopts' --log-cli-level=WARNING is cleared above: ask for ERROR records live, so a
        # passing benchmark's ERROR (the steal-immediate benchmark's late stealers) shows in CI
        '--log-cli-level=ERROR',
        *_BENCHMARK_PATHS,
    )


# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------


def _bandit_scan(session: nox.Session) -> None:
    """Run bandit security scan (exclude_dirs configured in pyproject.toml).

    Two runs: every check at medium severity and confidence and up, then B101 (assert_used)
    alone at every level, since an assert outside tests is never allowed (``python -O`` strips
    it) and B101 is low severity, which the first run's filter would hide. The severity filter is
    these command-line options: bandit does not read severity or confidence from pyproject.toml.
    """
    session.run(
        'bandit',
        '-c',
        'pyproject.toml',
        '-ll',  # Medium+ severity
        '-ii',  # Medium+ confidence
        '-r',
        *_SOURCE_PACKAGE_DIRS,
        '-f',
        'json',
        '-o',
        'bandit-report.json',
    )
    session.run(
        'bandit',
        '-c',
        'pyproject.toml',
        '-t',
        'B101',
        '-r',
        *_SOURCE_PACKAGE_DIRS,
    )


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='bandit-scan', default=False)
def bandit_scan(session: nox.Session) -> None:
    """Run bandit security scan."""
    _install_from_lockfile(session)
    _bandit_scan(session)


# The committed CycloneDX SBOM (scripts/generate_sbom.py writes it, scripts/check_licenses.py and
# grype read it) and grype's reviewed exceptions
_SBOM_PATH = 'docs/sbom.cyclonedx.json'
_GRYPE_CONFIG_PATH = '.grype.yaml'
# The lock the committed SBOM is written from; every other lock file git tracks
# (scripts/lock_files.py lists them) gets an SBOM in the session, for the same grype scan and
# license check
_ROOT_LOCK_PATH = 'uv.lock'
_SUPPLY_CHAIN_TOOLS = ('syft', 'grype')


def _running_in_ci() -> bool:
    """Return whether this is a CI run (``CI`` or ``CIRCLECI`` set, as CircleCI sets both).

    Returns:
        True in CI.

    """
    return bool(os.environ.get('CI') or os.environ.get('CIRCLECI'))


def _refuse_unpinned_supply_chain_tools(session: nox.Session) -> None:
    """Fail unless syft and grype on PATH are the versions CircleCI pins.

    Runs before the SBOM is written: another syft writes another SBOM (its version is in the
    SBOM's metadata), so a wrong one must never rewrite docs/sbom.cyclonedx.json. The pins are
    read by scripts/supply_chain_tools.py from .circleci/continue_config.yml, the one source.

    Args:
        session: The nox session scanning.

    """
    for tool in _SUPPLY_CHAIN_TOOLS:
        pinned = str(
            session.run('python', '-m', 'scripts.supply_chain_tools', 'pinned', tool, silent=True)
            or ''
        ).strip()
        report = str(session.run(tool, 'version', external=True, silent=True) or '')
        version_line = re.search(r'^Version:\s+(\S+)$', report, flags=re.MULTILINE)
        found = version_line[1] if version_line else 'of no version I can read'
        if found != pinned:
            session.error(
                f'{tool} on PATH is {found} but CircleCI pins {pinned}: run `direnv allow` '
                f'(or `direnv reload`) so .envrc puts the pinned {tool} first on PATH'
            )


def _supply_chain_scan(session: nox.Session) -> None:
    """Write the SBOM with syft, scan it with grype, check its licenses, then check its drift.

    Adapted from exoneris noxfile.py's ``security-scan`` (the owner, 2026-10-28: swap safety and
    pip-audit for syft and grype). syft and grype are system binaries (.envrc installs CircleCI's
    pinned versions locally, scripts/supply_chain_tools.py; CircleCI installs the same pinned,
    checksummed releases), not Python packages. Another version of either is refused before the
    SBOM is written (``_refuse_unpinned_supply_chain_tools``). Missing
    locally, the scan warns and is skipped, so bandit still runs for a contributor without them;
    missing in CI, the session fails, so CI never passes a scan that did not happen.

    The SBOM is generated from uv.lock (every package it pins, for every platform and Python
    version, so it is the same file on every machine); each package's license comes from
    scripts/check_licenses.py's overrides or from this session's virtualenv, which uv.lock fills
    with every extra and the dev group (``_install_from_lockfile``; scripts/generate_sbom.py).
    grype fails on a high or critical finding not reviewed in .grype.yaml; the license check
    applies scripts/check_licenses.py's policy. The drift check runs last, so one pass over a
    dependency upgrade reports its CVE and license findings too, rather than stopping at
    "commit the SBOM": it fails when the regenerated SBOM differs from the committed one (the
    dependencies changed without it). Commit the regenerated SBOM with its uv.lock change.

    Every other lock file git tracks is scanned by grype and has its licenses checked too, by
    the same .grype.yaml and the same license policy (``_check_every_other_lock_file``; the
    owner, 2026-12-19 and 2026-12-21), before the drift check: every lock goes through
    ``_scan_lock_sbom``, so no lock is license-checked without its grype scan.
    """
    missing_tools = [tool for tool in _SUPPLY_CHAIN_TOOLS if shutil.which(tool) is None]
    if missing_tools:
        message = (
            f'{" and ".join(missing_tools)} not found on PATH: install with '
            '`direnv allow` (.envrc installs the versions .circleci/continue_config.yml pins)'
        )
        if _running_in_ci():
            session.error(f'{message}; CI must run the SBOM, CVE and license scan')
        session.warn(f'{message}; skipping the SBOM, CVE and license scan')
        return
    _refuse_unpinned_supply_chain_tools(session)
    session.run(
        'python', '-m', 'scripts.generate_sbom', '--lock', 'uv.lock', '--output', _SBOM_PATH
    )
    drift_report = session.run(
        'git', 'status', '--porcelain', '--', _SBOM_PATH, external=True, silent=True
    )
    drifted = [line.strip() for line in str(drift_report or '').splitlines() if line.strip()]
    for drifted_file in drifted:
        session.warn(f'SBOM drift: {drifted_file}')
    _scan_lock_sbom(session, sbom=_SBOM_PATH, lock_file=_ROOT_LOCK_PATH)
    _check_every_other_lock_file(session)
    if drifted:
        session.error(
            f'{_SBOM_PATH} differs from the committed one: the dependencies changed without '
            'their SBOM. Commit the regenerated SBOM with the uv.lock change'
        )


def _scan_lock_sbom(session: nox.Session, *, sbom: str, lock_file: str) -> None:
    """Scan one lock's SBOM with grype, then check its licenses: the one path every lock takes.

    grype fails on a high or critical finding .grype.yaml does not list (the same rules for
    every lock); scripts/check_licenses.py fails on a license its policy refuses, or when the
    SBOM does not hold exactly the packages the lock pins.

    Args:
        session: The security-scan session.
        sbom: The CycloneDX SBOM written from the lock.
        lock_file: The lock it was written from.

    """
    session.run(
        *('grype', f'sbom:{sbom}', '--fail-on', 'high', '--config', _GRYPE_CONFIG_PATH),
        external=True,
    )
    session.run('python', '-m', 'scripts.check_licenses', '--sbom', sbom, '--lock', lock_file)


def _parse_lock_file_listing(listing: str) -> dict[str, str | None]:
    """Read ``python -m scripts.lock_files``' JSON: each lock, and the uv project to sync for it.

    Args:
        listing: Its standard output.

    Returns:
        The uv project folder (None: not a uv lock) by lock file, in the listing's order. Output
        that is not JSON raises ``json.JSONDecodeError`` (a ``ValueError``).

    Raises:
        TypeError: When it is not an array of ``{"lock": str, "uv_project": str or null}``.

    """
    entries: object = json.loads(listing)
    if not isinstance(entries, list):
        message = 'not a JSON array'
        raise TypeError(message)
    uv_projects: dict[str, str | None] = {}
    for entry in cast('list[object]', entries):
        fields = cast('dict[str, object]', entry) if isinstance(entry, dict) else {}
        lock, uv_project = fields.get('lock'), fields.get('uv_project')
        if not isinstance(lock, str) or not (uv_project is None or isinstance(uv_project, str)):
            message = f'an entry without its lock and uv_project: {entry!r}'
            raise TypeError(message)
        uv_projects[lock] = uv_project
    return uv_projects


def _check_every_other_lock_file(session: nox.Session) -> None:
    """Scan and license-check every lock file git tracks besides the root uv.lock.

    ``python -m scripts.lock_files`` lists them from ``git ls-files`` (it fails on a lock file of
    a kind the check cannot read yet), so a lock file added later is checked without editing
    this session. Each gets an SBOM written by scripts/generate_sbom.py into this session's
    folder, never committed (infra/ deploys the website, services/ai-service/ is installed by
    Ansible, src/quicklook/ builds a local macOS extension; none ships in the package the
    committed SBOM and its drift check are for), which grype scans by the same .grype.yaml as
    the root's (the owner, 2026-12-21); grype matches SwiftPM packages through GitHub's Swift
    advisories only (checked 2026-12-21: swift-nio 2.0.0 gives a Critical). A uv lock is first
    synced into a virtualenv of its own (``uv sync --frozen``: exactly what it pins, every extra
    and group, on the session's Python), from which its packages' metadata licenses are read, as
    the root lock's are from this session's virtualenv. ``_scan_lock_sbom`` then scans it with
    grype and checks it with scripts/check_licenses.py, which skips the lock's own projects and
    fails unless the SBOM holds exactly the packages the lock pins.

    Which locks are uv locks is scripts/lock_files.py's to say (each entry's ``uv_project``),
    never this file's: the noxfile runs in nox's own environment, which need not have
    ``packaging`` or the engine that scripts/lock_files.py imports, so it reads the listing's
    JSON instead of importing it.

    The two syncs need the network, or a uv cache that already holds their wheels: the pre-push
    hook's run too (CircleCI keys its uv cache on every tracked uv.lock).

    Args:
        session: The security-scan session.

    """
    # stderr=None: its standard error goes to the terminal, never into the JSON read here (nox's
    # silent run captures standard error with standard output unless told otherwise)
    listing = str(session.run('python', '-m', 'scripts.lock_files', silent=True, stderr=None))
    try:
        uv_projects = _parse_lock_file_listing(listing)
    except (ValueError, TypeError) as error:
        session.error(f'scripts.lock_files wrote no listing this can read ({error}): {listing!r}')
    lock_files = list(uv_projects)
    if _ROOT_LOCK_PATH not in lock_files:
        session.error(
            f'scripts.lock_files did not list {_ROOT_LOCK_PATH}: the license check would miss '
            f'the lock files it found ({", ".join(lock_files) or "none"})'
        )
    for lock_file in lock_files:
        if lock_file == _ROOT_LOCK_PATH:
            continue
        folder = Path(session.virtualenv.location) / 'lock-files' / lock_file
        sbom = str(folder / 'sbom.cyclonedx.json')
        environment_arguments: list[str] = []
        uv_project = uv_projects[lock_file]
        if uv_project is not None:
            environment = str(folder / 'environment')
            session.run(
                *('uv', 'sync', '--frozen', '--all-packages', '--all-extras', '--all-groups'),
                *('--project', uv_project, '--python', *PINNED_PYTHONS),
                # The same isolation as the AI service's sessions, into a virtualenv of its own
                env={**_AI_SERVICE_ENVIRONMENT, 'UV_PROJECT_ENVIRONMENT': environment},
                external=True,
            )
            environment_arguments = ['--environment', environment]
        session.run(
            *('python', '-m', 'scripts.generate_sbom', '--lock', lock_file, '--output', sbom),
            *environment_arguments,
        )
        _scan_lock_sbom(session, sbom=sbom, lock_file=lock_file)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='security-scan', default=False)
def security_scan(session: nox.Session) -> None:
    """Run all security scans: bandit, then the syft SBOM, grype CVEs and the license check.

    The grype scan and the license check cover every lock file git tracks
    (scripts/lock_files.py): the root uv.lock's committed SBOM, and an SBOM written in the
    session for each other one.
    """
    _install_from_lockfile(session)
    _bandit_scan(session)
    _supply_chain_scan(session)


# ---------------------------------------------------------------------------
# Build / Package
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _build_stamp(session: nox.Session) -> Generator[None]:
    """Write the engine's build stamp for the builds inside, and remove it after.

    A packaged engine has no git checkout, so the stamp (glitchygames/_build_info.json, gitignored,
    packaged through hatch's ``artifacts``) carries the commit it was built from and whether the
    checkout had uncommitted changes (glitchygames/build_info.py). It is removed afterwards so no
    stale stamp reaches a later build. Written before the session installs the package
    (``--no-editable`` builds it), so the installed copy PyInstaller collects has it too.

    A stamp already in the checkout fails the write (another build's, or a killed one's: BUGS.md
    #224.47); the write runs before the ``try``, so that failure never removes the other build's
    stamp.

    Args:
        session: The nox session building.

    Yields:
        Nothing; the builds run inside.

    """
    session.run('uv', 'run', '--frozen', 'python', 'scripts/write_build_stamp.py', external=True)
    try:
        yield
    finally:
        session.run(
            'uv',
            'run',
            '--frozen',
            'python',
            'scripts/write_build_stamp.py',
            '--remove',
            external=True,
        )


def _stamp_installed_engine(session: nox.Session) -> None:
    """Write the build stamp into the session's installed engine (this checkout's revision).

    The package is found without importing it (``find_spec`` of a top-level package runs none
    of it), so nothing it imports, pygame's banner included, reaches the output read here.

    Args:
        session: The nox session whose installed engine to stamp.

    """
    installed_directory = session.run(
        'python',
        '-c',
        'import importlib.util; '
        "print(importlib.util.find_spec('glitchygames').submodule_search_locations[0])",
        silent=True,
    )
    if not isinstance(installed_directory, str):
        session.error('Could not find the installed glitchygames package to stamp')
    # The session's own python, not `uv run`: inside a session uv targets the session's
    # environment and would sync it again (editable), replacing the installed copy being stamped
    session.run('python', 'scripts/write_build_stamp.py', '--into', installed_directory.strip())


def _build_binary(session: nox.Session) -> None:
    """Build a standalone Bitmappy binary with PyInstaller."""
    session.run(
        'pyinstaller',
        'bitmappy.spec',
        '--distpath',
        'dist',
        '--workpath',
        'build/pyinstaller',
        '--noconfirm',
    )


def _build_wheel(session: nox.Session) -> None:
    """Build the engine's wheel and every workspace member's with uv build."""
    session.run('uv', 'build', '--all-packages', '--wheel', '--out-dir', 'dist', external=True)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='build-binary', default=False)
def build_binary(session: nox.Session) -> None:
    """Build a standalone Bitmappy binary with PyInstaller.

    Outputs a single-file executable to dist/:
      - Linux:   dist/bitmappy
      - macOS:   dist/bitmappy
      - Windows: dist/bitmappy.exe

    Usage:
        nox -s build-binary
    """
    with _build_stamp(session):
        _install_from_lockfile(session)
        _build_binary(session)


@nox.session(venv_backend='none', name='build-wheel', default=False)
def build_wheel(session: nox.Session) -> None:
    """Build the wheel (.whl) of every workspace package (the engine and each member).

    Usage:
        nox -s build-wheel
    """
    with _build_stamp(session):
        _build_wheel(session)


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='build', default=False)
def build_all(session: nox.Session) -> None:
    """Build the Bitmappy binary and the wheel of every workspace package.

    Usage:
        nox -s build
    """
    with _build_stamp(session):
        _install_from_lockfile(session)
        _build_binary(session)
        _build_wheel(session)


# ---------------------------------------------------------------------------
# Code Complexity
# ---------------------------------------------------------------------------


@nox.session(python=PINNED_PYTHONS, reuse_venv=False, name='code-complexity', default=False)
def code_complexity(session: nox.Session) -> None:
    """Analyze code complexity with wily and optionally generate the docs' complexity explorer data.

    Tools: complexity_report.py (wily: the working tree's changes against HEAD, the history measured
    in a temporary worktree so the working tree is never checked out over), and
    generate_complexity_graphs.py (the docs' complexity explorer data, generated in a temporary
    worktree from the whole history into docs/quality/graphs/, which git ignores; a deploy's
    docs build does too, and a later local docs build of the same HEAD shows them)

    Usage:
        nox -s code-complexity              # The working tree's changes against HEAD
        nox -s code-complexity -- --graphs  # Also generate the docs' complexity explorer data
        nox -s code-complexity -- --rank    # Show files ranked by complexity
    """
    _install_from_lockfile(session)

    # The working tree against HEAD, its history measured in a temporary worktree: wily build
    # checks each revision out where it runs, which in the working tree would rewrite the files
    # being worked on (scripts/complexity_report.py)
    rank_arguments = ['--rank'] if '--rank' in session.posargs else []
    # As a module from the project root: the session installs the package (not editable), so the
    # script's own `from scripts...` import needs the root on sys.path, which -m gives it
    session.run('python', '-m', 'scripts.complexity_report', *rank_arguments)

    # Optional: generate graphs for documentation
    if '--graphs' in session.posargs:
        session.run('python', 'scripts/generate_complexity_graphs.py')


# ---------------------------------------------------------------------------
# Website (infra/: docs/specs/2026-10-27-glitchy-games-website-design.md)
# ---------------------------------------------------------------------------

# infra/ is its own uv project with its own lock (not a workspace member), so these sessions
# run its locked environment with `uv run --project infra` instead of a nox venv
_INFRA_PROJECT = 'infra'
# The CDK CLI, run with npx (Node is already needed: the CDK's Python library runs on it). npm's
# `latest` on 2026-10-28; it must be at least as new as the cloud assembly aws-cdk-lib writes
# (infra/uv.lock), or the CLI refuses the app
_AWS_CDK_CLI_VERSION = '2.1146.1'
# Where infra-diff and infra-deploy read the budget alert's address: it is never written in this
# public repository (glitchy_site/settings.py, BUDGET_EMAIL_ENVIRONMENT_VARIABLE)
_BUDGET_EMAIL_ENVIRONMENT_VARIABLE = 'GLITCHY_SITE_BUDGET_EMAIL'


def _run_cdk(session: nox.Session, *cdk_arguments: str) -> None:
    """Run the CDK CLI on infra/'s app, passing the budget email from the environment.

    Args:
        session: The nox session.
        *cdk_arguments: The CLI's command and options (``diff``, ``deploy --all``, ...).

    """
    budget_email = os.environ.get(_BUDGET_EMAIL_ENVIRONMENT_VARIABLE, '')
    if not budget_email:
        session.error(
            f'Set {_BUDGET_EMAIL_ENVIRONMENT_VARIABLE} to the address AWS Budgets alerts '
            '(it is never written in the repository)'
        )
    with session.chdir(_INFRA_PROJECT):
        session.run(
            'npx',
            '--yes',
            f'aws-cdk@{_AWS_CDK_CLI_VERSION}',
            *cdk_arguments,
            '--context',
            f'budget_alert_email={budget_email}',
            external=True,
        )


@nox.session(venv_backend='none', name='infra-test', default=False)
def infra_test(session: nox.Session) -> None:
    """Test the website's CDK app and publisher (pytest), and its CloudFront Function (node).

    Usage:
        nox -s infra-test
    """
    session.run(
        'uv', 'run', '--project', _INFRA_PROJECT, '--frozen', 'pytest', 'infra/tests', external=True
    )
    # The CloudFront Function is JavaScript: Node's own test runner, no packages to install. A
    # glob, which node expands itself (no shell runs here): Node 24, CircleCI's, loads a folder
    # named after --test as one module ("Cannot find module"); only newer Nodes search it
    session.run('node', '--test', 'infra/tests/functions/**/*.test.mjs', external=True)


@nox.session(venv_backend='none', name='infra-diff', default=False)
def infra_diff(session: nox.Session) -> None:
    """Show what infra-deploy would change in AWS (cdk diff); needs AWS credentials.

    Every CDK command needs GLITCHYGAMES_AWS_ACCOUNT_ID, the account the stacks belong to (the
    app refuses to synthesize without it or in another account): export it in .envrc.local and
    run through ``direnv exec .``, or set it in the command (infra/README.md). Set
    GLITCHY_SITE_BUDGET_EMAIL in the command as well.

    Usage (both variables set):
        nox -s infra-diff
        nox -s infra-diff -- GlitchyGamesSite   # One stack
    """
    _run_cdk(session, 'diff', *session.posargs)


@nox.session(venv_backend='none', name='infra-deploy', default=False)
def infra_deploy(session: nox.Session) -> None:
    """Deploy the website's stacks (cdk deploy) from the owner's Mac, with admin credentials.

    Deploy GlitchyGamesDnsZones first and set its name servers at Namecheap: the other stacks'
    certificates validate through those zones
    (docs/specs/2026-10-27-glitchy-games-website-design.md, Manual steps). A change that widens IAM
    permissions asks for approval first. A named stack also deploys the stacks it depends on, unless
    ``--exclusively`` follows it. Every CDK command needs GLITCHYGAMES_AWS_ACCOUNT_ID, as infra-diff
    says.

    Usage (GLITCHYGAMES_AWS_ACCOUNT_ID and GLITCHY_SITE_BUDGET_EMAIL set):
        nox -s infra-deploy -- GlitchyGamesDnsZones
        nox -s infra-deploy              # Every stack
    """
    stacks = session.posargs or ['--all']
    _run_cdk(session, 'deploy', *stacks, '--require-approval', 'broadening')


def _require_head_on_origin_main(session: nox.Session) -> None:
    """Fail the session unless HEAD is on origin/main (what the deploys may publish).

    Args:
        session: The nox session.

    """
    session.run('git', 'merge-base', '--is-ancestor', 'HEAD', 'origin/main', external=True)


# What site-publish publishes when given nothing: the website (for now its page, its 404 page and
# the mockup) as the site's root, with the browser games at games/
# (docs/specs/2026-10-27-glitchy-games-website-design.md, What gets published)
_SITE_DEFAULT_SOURCE = 'src/website'
# The games site python -m scripts.build_browser_bundle all writes (deploy-site attaches the one
# deploy-docs built)
_SITE_DEFAULT_GAMES = 'build/browser/site'


def _site_publish_arguments(session: nox.Session) -> list[str]:
    """Return the publisher's arguments: the defaults filled in, and HEAD as ``--commit``.

    Args:
        session: The nox session.

    ``--option=value`` is split into ``--option value`` first, so the defaults and the refusal
    of a typed ``--commit`` see both forms.

    Returns:
        The arguments for ``python -m glitchy_site.publish``.

    """
    arguments: list[str] = []
    for argument in session.posargs:
        if argument == '--allow-unmerged':
            continue
        # --games=DIR is read as --games DIR, so the checks below see every option however it
        # is written (argparse takes both forms, and keeps the last of a repeated option)
        if argument.startswith('--') and '=' in argument:
            arguments.extend(argument.split('=', 1))
        else:
            arguments.append(argument)
    if '--commit' in arguments:
        session.error(
            'site-publish passes HEAD as --commit itself: games are published only with the '
            'commit they were built from'
        )
    if '--source' not in arguments:
        arguments = ['--source', _SITE_DEFAULT_SOURCE, *arguments]
    if '--without-games' not in arguments and '--games' not in arguments:
        arguments = [*arguments, '--games', _SITE_DEFAULT_GAMES]
    if '--games' in arguments:
        head = session.run('git', 'rev-parse', 'HEAD', external=True, silent=True)
        arguments = [*arguments, '--commit', str(head).strip()]
    return arguments


@nox.session(venv_backend='none', name='site-publish', default=False)
def site_publish(session: nox.Session) -> None:
    """Publish the site to play.glitchy.games (glitchy_site.publish); needs AWS credentials.

    CircleCI's deploy-site job runs it after a merge to main (OIDC credentials), with the games
    deploy-docs built; the owner can run it from the Mac with their own profile, after
    ``uv run python -m scripts.build_browser_bundle all``.

    The site is src/website with the browser games (build/browser/site) at games/: the publisher
    refuses games not built from HEAD (passed as ``--commit``; never typed) or short a game
    their stamp lists. ``--without-games`` publishes the source alone, deleting any games the
    bucket holds. A publish is refused unless HEAD is on origin/main and the source has no
    uncommitted changes, so only what main holds may reach the site. ``--dry-run`` changes
    nothing and skips the checks; ``--allow-unmerged`` skips them on purpose, for a preview
    from a branch.

    Usage:
        nox -s site-publish                                   # src/website + the games
        nox -s site-publish -- --games DIR                    # Another games build (of HEAD)
        nox -s site-publish -- --without-games                # src/website alone
        nox -s site-publish -- --source DIR --without-games   # Another directory alone
        nox -s site-publish -- --upload-all                   # Unchanged files too
        nox -s site-publish -- --dry-run                      # Print the plan, change nothing
        nox -s site-publish -- --allow-unmerged               # Publish a branch's preview
    """
    arguments = _site_publish_arguments(session)
    if '--allow-unmerged' not in session.posargs and '--dry-run' not in arguments:
        _require_head_on_origin_main(session)
        source = arguments[arguments.index('--source') + 1]
        changes = session.run(
            'git', 'status', '--porcelain', '--', source, external=True, silent=True
        )
        if changes and changes.strip():
            session.error(
                f'{source} has uncommitted changes; commit them, or preview with '
                f'--allow-unmerged:\n{changes}'
            )
    session.run(
        'uv',
        'run',
        '--project',
        _INFRA_PROJECT,
        '--frozen',
        'python',
        '-m',
        'glitchy_site.publish',
        *arguments,
        external=True,
    )
