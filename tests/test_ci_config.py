"""CircleCI's pinned tool versions match the ones uv.lock pins, so CI runs what a local run does."""

from __future__ import annotations

import ast
import dataclasses
import functools
import inspect
import io
import json
import os
import re
import shlex
import shutil
import socket
import sys
import tomllib
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, NoReturn

import pytest
import yaml
from pydantic import BaseModel, ConfigDict
from scripts import browser_runtime_pins, build_browser_bundle
from scripts.workspace_packages import workspace_members

from glitchygames.process import OutputCapture, run_command
from tests.ansible_inventory import raspberry_pi_hosts
from tests.filled_font_cache_folder import FILLED_FONT_CACHE_FOLDER_VARIABLE
from tests.ledger_repositories import GIT_TIMEOUT_SECONDS, environment_without_git_variables, git
from tests.repository_sprite_files import (
    REPOSITORY_ACTUAL_SPRITE_FILES,
    repository_sprite_file_id,
)
from tests.test_workspace_config import parse_jsonc

if TYPE_CHECKING:
    from collections.abc import Sequence

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The pipeline's configuration: the workflows, continued from the setup configuration, which only
# chooses what runs (tests/test_ci_change_scope.py; docs-only changes skip the test jobs)
CIRCLECI_CONFIG_PATH = PROJECT_ROOT / '.circleci' / 'continue_config.yml'
CIRCLECI_SETUP_PATH = PROJECT_ROOT / '.circleci' / 'config.yml'
# How a job's text names its platform: the Linux image, the Windows executor
LINUX_IMAGE_MARKER = '      - image: cimg/python:'
WINDOWS_EXECUTOR_MARKER = 'name: win/default'
# A job that runs a test session runs one of these commands
TEST_SESSION_COMMANDS = ('      - nox-test:\n', '      - nox-test-windows:\n')
LOCK_PATH = PROJECT_ROOT / 'uv.lock'
# The highest TCP port; bind() refuses anything above it
HIGHEST_PORT = 65535


def pipeline_parameter_default(*, name: str) -> str:
    """Return a CircleCI pipeline parameter's default.

    Args:
        name: The parameter, e.g. ``NOX_VERSION``.

    Returns:
        Its ``default``, without quotes.

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    match = re.search(
        rf'^  {name}:\n    type: string\n    default: "(?P<default>[^"]+)"$',
        configuration,
        flags=re.MULTILINE,
    )
    assert match is not None, f'{CIRCLECI_CONFIG_PATH} has no string parameter {name}'
    return match['default']


def locked_version(*, package: str) -> str:
    """Return the version uv.lock pins for a package.

    Args:
        package: The package's name.

    Returns:
        The locked version.

    """
    with LOCK_PATH.open('rb') as lock_file:
        lock = tomllib.load(lock_file)
    versions = [entry['version'] for entry in lock['package'] if entry['name'] == package]
    assert len(versions) == 1, f'uv.lock pins {package} {len(versions)} times: {versions}'
    return versions[0]


@pytest.mark.parametrize(
    ('parameter', 'package'),
    [
        # CI installs nox as a uv tool, outside the project's environment
        ('NOX_VERSION', 'nox'),
        # CI installs uv itself before anything reads uv.lock (GHSA-hq85-5cpj-mr62: < 0.13.4)
        ('UV_VERSION', 'uv'),
    ],
)
def test_circleci_pins_the_locked_version(parameter, package):
    """Each tool CI installs itself is the version uv.lock pins."""
    assert pipeline_parameter_default(name=parameter) == locked_version(package=package)


def test_every_pipeline_parameter_the_config_uses_is_declared():
    """Each ``<< pipeline.parameters.NAME >>`` names a declared pipeline parameter.

    CircleCI refuses the whole pipeline over one unknown name ("Unknown variable(s)"), and a
    branch merged after a rename keeps the old one: the website's jobs still named
    ``PYTHON_LATEST_VERSION`` after main renamed it ``PYTHON_VERSION``, and no job ran.
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    declared = set(yaml.safe_load(configuration)['parameters'])
    used = set(re.findall(r'<<\s*pipeline\.parameters\.(\w+)\s*>>', configuration))

    assert used, f'{CIRCLECI_CONFIG_PATH} uses no pipeline parameters: the pattern is stale'
    assert used - declared == set()


def test_the_raspberry_pi_playbook_pins_circlecis_uv():
    """The uv the owner measures with on the Pi is the one its CI job installs."""
    playbook = (PROJECT_ROOT / 'ansible' / 'raspberry_pi_runner.yml').read_text(encoding='utf-8')

    uv_version = pipeline_parameter_default(name='UV_VERSION')

    assert f'    raspberry_pi_uv_version: "{uv_version}"\n' in playbook


RASPBERRY_PI_PLAYBOOK_PATH = PROJECT_ROOT / 'ansible' / 'raspberry_pi_runner.yml'
CI_USER = '{{ ci_user }}'


def raspberry_pi_play() -> dict:
    """Return the Raspberry Pi playbook's one play.

    Returns:
        The play, parsed.

    """
    return yaml.safe_load(RASPBERRY_PI_PLAYBOOK_PATH.read_text(encoding='utf-8'))[0]


def raspberry_pi_role_files() -> list[Path]:
    """Return the Pi roles' task and handler files (ansible/roles/raspberry_pi_*).

    Returns:
        The files, sorted.

    """
    roles = PROJECT_ROOT / 'ansible' / 'roles'
    return sorted(
        path
        for path in roles.glob('raspberry_pi_*/*/*.yml')
        if path.parent.name in {'tasks', 'handlers'}
    )


def raspberry_pi_tasks() -> list[dict]:
    """Return every Pi task and handler: each play's, then each Pi role's, blocks flattened.

    Returns:
        The tasks, in order.

    """
    plays = yaml.safe_load(RASPBERRY_PI_PLAYBOOK_PATH.read_text(encoding='utf-8'))
    pending = [task for play in plays for task in [*play['tasks'], *play.get('handlers', [])]]
    for path in raspberry_pi_role_files():
        pending += yaml.safe_load(path.read_text(encoding='utf-8'))
    flattened: list[dict] = []
    while pending:
        task = pending.pop(0)
        if 'block' in task:
            pending[:0] = task['block']
        else:
            flattened.append(task)
    return flattened


def test_the_raspberry_pi_playbook_names_its_deploy_and_ci_users():
    """Two users, each named once: the one Ansible logs in as, and the runner's."""
    variables = raspberry_pi_play()['vars']

    assert variables['deploy_user'] == '{{ ansible_user }}'
    assert variables['ci_user'] == 'circleci'
    assert 'raspberry_pi_video_users' not in variables


def test_the_raspberry_pi_playbook_names_its_users_only_through_their_variables():
    """No task spells out ansible_user or the circleci account: only the two variables do."""
    playbook = RASPBERRY_PI_PLAYBOOK_PATH.read_text(encoding='utf-8')
    roles_text = ''.join(path.read_text(encoding='utf-8') for path in raspberry_pi_role_files())
    tasks_text = playbook[playbook.index('\n  pre_tasks:') :] + roles_text

    assert raspberry_pi_role_files()
    assert 'ansible_user' not in tasks_text
    assert not re.search(r'(name|owner|group|become_user): circleci\s*$', tasks_text, re.MULTILINE)
    assert 'AutomaticLogin=circleci' not in tasks_text
    assert 'autologin-user=circleci' not in tasks_text


def test_raspberry_pi_tasks_never_become_the_deploy_user():
    """Only the CI user is reached through sudo; deploy-user tasks say become: false.

    Ansible skips sudo when the become user is the login user (BECOME_ALLOW_SAME_USER), so
    become_user naming the deploy user would only look like a switch.
    """
    tasks = raspberry_pi_tasks()
    switching = [task for task in tasks if 'become_user' in task]

    assert switching
    assert all(task['become_user'] == CI_USER for task in switching)
    assert all(task.get('become', True) is not False for task in switching)


def test_every_raspberry_pi_task_has_a_name():
    """Each task is named, so a run's output says what each step was."""
    assert all(task.get('name') for task in raspberry_pi_tasks())


def test_deploy_user_tasks_run_as_the_login_user():
    """The tasks working in the deploy user's home run with become: false."""
    tasks = raspberry_pi_tasks()
    names = {task['name']: task for task in tasks}

    for name in (
        'Read the installed uv version',
        'Install uv at its pinned version',
        'Set the git identity of commits made here',
        'Clone the repository the pre-push hook measures in',
    ):
        assert names[name].get('become') is False, name


def test_the_deploy_users_throttling_check_runs_on_a_fresh_connection():
    """The play reconnects between adding the deploy user to video and checking it.

    Its open ssh connection keeps the groups it logged in with (a fresh Pi's first run failed
    here, 2026-11-14). The CI user is checked through sudo, which reads its groups afresh.
    """
    tasks = raspberry_pi_tasks()
    position = {task['name']: index for index, task in enumerate(tasks)}
    reconnect = tasks[position["Reconnect, so the deploy user's session has its new group"]]
    deploy_check = tasks[position['Check the deploy user can read the throttling state']]
    ci_check = tasks[position['Check the CI user can read the throttling state']]

    assert (
        position['Add the users who read the throttling state to the video group']
        < position["Reconnect, so the deploy user's session has its new group"]
        < position['Check the deploy user can read the throttling state']
    )
    assert reconnect['ansible.builtin.meta'] == 'reset_connection'
    assert deploy_check['become'] is False
    assert ci_check['become_user'] == CI_USER
    assert 'loop' not in deploy_check
    assert 'loop' not in ci_check


def circleci_jobs() -> dict[str, dict[str, object]]:
    """Return the CircleCI configuration's jobs, with YAML merge keys resolved.

    Returns:
        Each job's settings, by name.

    """
    return yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))['jobs']


def test_each_raspberry_pis_job_uses_the_resource_class_ansible_registers():
    """Each Pi's job (build-and-test-<host>) runs on the resource class its runner registers."""
    jobs = circleci_jobs()
    hosts = raspberry_pi_hosts()

    assert list(hosts) == [
        'raspberry-pi-4-4gb-ubuntu',
        'raspberry-pi-5-8gb-ubuntu',
        'raspberry-pi-5-16gb-ubuntu',
        'raspberry-pi-5-8gb-raspberry-pi-os',
        'raspberry-pi-5-16gb-raspberry-pi-os',
    ]
    for host, variables in hosts.items():
        assert (
            jobs[f'build-and-test-{host}']['resource_class']
            == (variables['raspberry_pi_resource_class'])
        )


@pytest.mark.parametrize(
    'host',
    [
        'raspberry-pi-5-8gb-ubuntu',
        'raspberry-pi-5-16gb-ubuntu',
        'raspberry-pi-5-8gb-raspberry-pi-os',
        'raspberry-pi-5-16gb-raspberry-pi-os',
    ],
)
def test_each_raspberry_pi_5_job_is_the_raspberry_pi_4_job_on_its_own_runner(host):
    """Only the runner differs, so the Pis' results compare the hardware, not the settings."""
    jobs = circleci_jobs()

    assert jobs[f'build-and-test-{host}'] == {
        **jobs['build-and-test-raspberry-pi-4-4gb-ubuntu'],
        'resource_class': f'terrysimons/{host}',
    }


def test_the_8_gb_raspberry_pi_5_is_in_the_inventory():
    """The owner's third Pi (2026-11-14): a Pi 5 with 8 GB at 172.23.23.140, on Ubuntu 26.10."""
    host = raspberry_pi_hosts()['raspberry-pi-5-8gb-ubuntu']

    assert host['ansible_host'] == '172.23.23.140'
    assert host['raspberry_pi_hostname'] == 'rpi5-8gb-ubuntu-2610'
    assert host['raspberry_pi_resource_class'] == 'terrysimons/raspberry-pi-5-8gb-ubuntu'
    assert '8 GB' in host['raspberry_pi_description']


def test_circleci_runs_an_installed_nox_never_through_uvx():
    """Each job installs nox once, as a uv tool, and runs it directly: no uvx parent waits on it.

    Under ``uvx`` the uvx process stayed alive as nox's parent, about 47 MiB the Linux job's
    memory guard counted (plans/future-work.md, 2026-10-28). Each installation (the POSIX jobs'
    install-deps-posix, the Windows job's own step) pins NOX_VERSION and comes before the job's
    first nox session.
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    install = 'uv tool install "nox[uv]==<< pipeline.parameters.NOX_VERSION >>"'
    install_deps_posix = configuration[
        configuration.index('\n  install-deps-posix:\n') : configuration.index('\n  nox-format:\n')
    ]
    install_deps_windows = configuration[
        configuration.index('\n  install-deps-windows:\n') : configuration.index(
            '\n  nox-test-windows:\n'
        )
    ]

    assert re.search(r'^\s+uvx ', configuration, flags=re.MULTILINE) is None
    assert configuration.count(install) == 2
    assert install in install_deps_posix
    assert install in install_deps_windows
    for name, job in circleci_job_texts().items():
        first_nox = re.search(r'^\s+(- nox-|nox -s )', job, flags=re.MULTILINE)
        if first_nox is not None:
            before = job[: first_nox.start()]
            installs = ('      - install-deps-posix', '      - install-deps-windows')
            assert any(install_step in before for install_step in installs), name
    # The tool is never restored from a cache: the uv caches name uv's Python, not all its data
    assert '- ~/.local/share/uv\n' not in configuration


def test_circleci_installs_uv_at_its_pinned_version():
    """Every uv installer CI runs is the one for UV_VERSION, never the newest release."""
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    installer_urls = re.findall(r'https://astral\.sh/uv/[^\n|]*?install\.(?:sh|ps1)', configuration)

    assert installer_urls, 'CircleCI installs uv with no astral.sh installer'
    assert set(installer_urls) == {
        'https://astral.sh/uv/<< pipeline.parameters.UV_VERSION >>/install.sh',
        'https://astral.sh/uv/<< pipeline.parameters.UV_VERSION >>/install.ps1',
    }


# A fresh interpreter's report of what importing noxfile changed in its own environment
NOXFILE_IMPORT_PROBE = (
    'import json, os\n'
    'before = dict(os.environ)\n'
    'import noxfile\n'
    'after = dict(os.environ)\n'
    'print(json.dumps(sorted(key for key in before.keys() | after.keys()'
    ' if before.get(key) != after.get(key))))\n'
)


def test_importing_the_noxfile_leaves_the_environment_alone():
    """Importing noxfile changes no environment variable of the importing process.

    Tests import noxfile (this file does), so a change made at import time leaks into every later
    test of that process, at a moment that depends on the test order: #288 (CircleCI's automated
    fixer) added ~/.local/bin to PATH there, which could change which uv, git or python a later
    test runs. A fresh interpreter imports it with ~/.local/bin left out of PATH, where that
    change would happen.
    """
    local_bin = str(Path.home() / '.local' / 'bin')
    environment = dict(os.environ)
    environment['PATH'] = os.pathsep.join(
        entry for entry in environment.get('PATH', '').split(os.pathsep) if entry != local_bin
    )

    completed = run_command(
        command=[sys.executable, '-c', NOXFILE_IMPORT_PROBE],
        environment=environment,
        timeout_seconds=60.0,
        capture_output=OutputCapture.APART,
        working_directory=PROJECT_ROOT,
    )

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []


def test_the_linux_ci_session_installs_what_the_linux_job_installs():
    """The Linux job installs the port tools, and test-linux-ci does the same; neither ansible-core.

    The apt packages test-linux-ci reads from the job (``_linux_ci_job_packages``). iproute2 (ss)
    and lsof: without the platform's port tool the real-socket port test in
    tests/test_ansible_ai_service.py skips. ansible-core comes from uv.lock's dev extra (main's
    #215), which the syntax checks there run first; a separate ``uv tool install`` was a second
    copy nothing ran, removed (the owner, 2026-11-19; plans/lucid-circuit-linux.md, 12).
    """
    import noxfile

    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    noxfile_source = (PROJECT_ROOT / 'noxfile.py').read_text(encoding='utf-8')

    assert {'iproute2', 'lsof'} <= set(noxfile._linux_ci_job_packages(configuration=configuration))
    assert re.findall(r'uv tool install "?ansible', configuration) == []
    assert re.findall(r'uv tool install "?ansible', noxfile_source) == []


def test_the_linux_ci_checkout_copies_with_cp_not_tar():
    """The container's checkout copy uses cp: GNU tar cannot stat the mount under amd64 emulation.

    Docker Desktop's amd64 emulation on Apple silicon refused tar's stat of every file in a
    subdirectory of the mounted checkout ("Function not implemented"), so the session copied 28
    of 9,793 files and stopped (2026-11-23); cp copies them all.
    """
    import noxfile

    script = noxfile._linux_ci_script(
        python_versions=['3.15.2'],
        uv_version='0.13.9',
        nox_version='2026.7.11',
        apt_packages=['fontconfig'],
        checkout=noxfile._HostCheckout(
            common_directory=Path('/repository/.git'),
            head='0' * 40,
            branch='main',
            origin_url=None,
            files=b'README.md\x00src/glitchygames/world.py\x00',
        ),
    )

    assert 'cp --parents --no-dereference' in script
    assert 'tar -C /source' not in script


class RecordingSession:
    """Stands in for a nox session: records every command, runs nothing.

    Passed where the noxfile's helpers declare ``nox.Session``, each call with a ty suppression
    (the owner's yes, 2026-11-29): nox's Session has no constructor without a session runner, and
    typing a subclass would copy its three ``run`` overloads.
    """

    def __init__(
        self,
        *,
        posargs: list[str],
        outputs: dict[str, str] | None = None,
        failing_programs: frozenset[str] = frozenset(),
    ) -> None:
        """Start with the session's arguments and no commands.

        Args:
            posargs: The session's arguments.
            outputs: What a command prints, by its program (``python``), or by its program and
                first argument (``git rev-parse``), which wins: ``run`` returns it for
                ``silent=True`` and writes it into the file given as ``stdout=``, as nox does.
            failing_programs: The programs whose commands exit non-zero: ``run`` raises
                ``CommandFailed`` for them after printing, as nox does.

        """
        self.posargs = posargs
        self.outputs = {} if outputs is None else outputs
        self.failing_programs = failing_programs
        self.commands: list[tuple[str, ...]] = []
        # Each command's environment overrides (``env=``), by command
        self.environments: dict[tuple[str, ...], object] = {}
        # Each command's options (``success_codes=``, ``silent=``, ...), by command
        self.options: dict[tuple[str, ...], dict[str, object]] = {}
        # What the session logged (``session.log``), in order
        self.logs: list[str] = []
        self.virtualenv = type('Virtualenv', (), {'location': '.nox/docs-deploy'})()
        # The session environment's bin folders (nox's ``bin_paths``; None: no venv of its own)
        self.bin_paths: list[str] | None = None

    def log(self, message: str) -> None:
        """Record a message the session logs."""
        self.logs.append(message)

    def run(self, *command: str, **options: object) -> str | None:
        """Record a command the session runs, and its environment overrides.

        Returns:
            A silent command's canned output (``outputs``), else None.

        Raises:
            CommandFailed: For a program in ``failing_programs``.

        """
        from nox.command import CommandFailed

        self.commands.append(command)
        self.environments[command] = options.get('env')
        self.options[command] = options
        output = self.outputs.get(' '.join(command[:2]), self.outputs.get(command[0]))
        stdout = options.get('stdout')
        if output is not None and isinstance(stdout, io.TextIOBase):
            stdout.write(output)
            stdout.flush()
        if command[0] in self.failing_programs:
            reason = f'{command[0]} failed'
            raise CommandFailed(reason)
        return output if options.get('silent') else None

    def error(self, message: str) -> NoReturn:
        """Fail the session, as nox's ``session.error`` does.

        Raises:
            RuntimeError: Always, with the message.

        """
        raise RuntimeError(message)

    def run_install(self, *command: str, **options: object) -> None:
        """Record an install command the session runs, and its environment overrides."""
        self.commands.append(command)
        self.environments[command] = options.get('env')

    def install(self, *packages: str, **options: object) -> None:
        """Record a package install (``session.install``) as the command ``install``."""
        self.run_install('install', *packages, **options)


# How the measurement sessions run the engine's ``glitchygames`` command: in the project's
# environment, every member installed editable (noxfile._glitchygames)
GLITCHYGAMES_IN_THE_PROJECT = ('uv', 'run', '--frozen', '--all-packages', 'glitchygames')


def docs_deploy_commands(*, posargs: list[str]) -> list[tuple[str, ...]]:
    """Return the commands ``nox -s docs-deploy`` runs with these arguments.

    Returns:
        The commands, in order.

    """
    import noxfile

    session = RecordingSession(posargs=posargs)
    noxfile.docs_deploy(session)
    return session.commands


def pending_ledger(*, mocker, tmp_path: Path, text: str | None) -> Path:
    """Point the docs deploy at a pending ledger in tmp_path holding ``text`` (None: no file).

    Returns:
        The pending ledger's path.

    """
    import noxfile

    path = tmp_path / 'pending.jsonl'
    if text is not None:
        path.write_text(text, encoding='utf-8')
    mocker.patch.object(noxfile, '_pending_ledger_path', return_value=path)
    return path


def test_docs_deploy_measures_the_replays_by_default(mocker, tmp_path):
    """A deploy from a person's machine measures this commit's replays first, then clears.

    Both through the engine's command: ``glitchygames measure --skip-dirty`` before the build,
    ``glitchygames clear-published`` after the push (the measured rows wait in the pending
    ledger).
    """
    pending_ledger(mocker=mocker, tmp_path=tmp_path, text='{"recording": "a row"}\n')

    commands = docs_deploy_commands(posargs=[])

    measuring = commands.index((*GLITCHYGAMES_IN_THE_PROJECT, 'measure', '--skip-dirty'))
    deploying = commands.index(('mkdocs', 'gh-deploy', '--strict', '--config-file', 'zensical.yml'))
    clearing = commands.index((*GLITCHYGAMES_IN_THE_PROJECT, 'clear-published'))
    assert measuring < deploying < clearing


BUILD_THE_BROWSER_GAMES = ('python', '-m', 'scripts.build_browser_bundle', 'all')


def test_docs_deploy_leaves_the_browser_games_to_gh_deploy(mocker, tmp_path):
    """gh-deploy builds the games afresh itself (scripts/mkdocs_hooks.py): not twice."""
    pending_ledger(mocker=mocker, tmp_path=tmp_path, text=None)

    commands = docs_deploy_commands(posargs=['--no-measure'])

    assert BUILD_THE_BROWSER_GAMES not in commands
    assert ('mkdocs', 'gh-deploy', '--strict', '--config-file', 'zensical.yml') in commands


def test_docs_deploy_build_only_builds_the_browser_games_before_the_docs():
    """A local build builds no games itself, so --build-only builds them first, as a deploy does."""
    commands = docs_deploy_commands(posargs=['--build-only', '--no-measure'])

    building_games = commands.index(BUILD_THE_BROWSER_GAMES)
    building_docs = commands.index(('mkdocs', 'build', '--strict', '--config-file', 'zensical.yml'))
    assert building_games < building_docs


@pytest.mark.parametrize('text', [None, '', '\n  \n'])
def test_docs_deploy_without_pending_rows_clears_nothing(mocker, tmp_path, text):
    """No pending rows (CircleCI's fresh checkout): no ``clear-published``, so no member builds.

    ``uv run --all-packages`` there first built every member from PyPI, and a network blink
    failed a deploy that had already published (CircleCI build 3138).
    """
    import noxfile

    path = pending_ledger(mocker=mocker, tmp_path=tmp_path, text=text)
    session = RecordingSession(posargs=['--no-measure'])

    noxfile.docs_deploy(session)

    assert ('mkdocs', 'gh-deploy', '--strict', '--config-file', 'zensical.yml') in session.commands
    assert not any('clear-published' in command for command in session.commands)
    assert session.logs == [f'No pending rows in {path}: nothing published to clear.']


def test_docs_deploy_with_no_measure_still_clears_rows_measured_before(mocker, tmp_path):
    """Rows measured earlier (``nox -s replay-metrics``) are published, so they are cleared."""
    pending_ledger(mocker=mocker, tmp_path=tmp_path, text='{"recording": "a row"}\n')

    commands = docs_deploy_commands(posargs=['--no-measure'])

    assert commands[-1] == (*GLITCHYGAMES_IN_THE_PROJECT, 'clear-published')


def test_the_pending_ledger_is_the_projects_setting_or_the_engines_default(tmp_path, monkeypatch):
    """Read from pyproject.toml; a project without the key gets the engine's own default."""
    import noxfile

    from glitchygames.replay.tools.settings import ProjectSettings

    monkeypatch.chdir(tmp_path)
    (tmp_path / 'pyproject.toml').write_text('[project]\nname = "a-game"\n', encoding='utf-8')
    default = noxfile._pending_ledger_path()
    (tmp_path / 'pyproject.toml').write_text(
        '[tool.glitchygames]\npending-ledger = "measured/pending.jsonl"\n', encoding='utf-8'
    )

    assert default == Path(ProjectSettings().pending_ledger)
    assert noxfile._pending_ledger_path() == Path('measured/pending.jsonl')


def test_this_repositorys_pending_ledger_is_its_setting():
    """Ours is the [tool.glitchygames] pending-ledger in the root pyproject.toml."""
    import noxfile

    settings = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))

    assert noxfile._pending_ledger_path() == Path(
        settings['tool']['glitchygames']['pending-ledger']
    )


def test_replay_metrics_runs_on_the_editable_install_of_every_package():
    """Bundled demos are found where installed: editable, so in the repository, by its paths."""
    import noxfile

    session = RecordingSession(posargs=['--only', 'rally'])
    noxfile.replay_metrics(session)

    _fill, command = session.commands
    # The engine's command (glitchygames/replay/tools/measure.py), not the deleted script
    assert command == (*GLITCHYGAMES_IN_THE_PROJECT, 'measure', '--only', 'rally')
    assert '--no-editable' not in command
    assert session.environments[command] == {'VIRTUAL_ENV': None, 'UV_NO_EDITABLE': None}


@pytest.mark.parametrize('configuration_name', ['dummy', 'cocoa'])
def test_every_compare_drivers_run_runs_only_the_drawing_tests(configuration_name, tmp_path):
    """Each run (a baseline, a native one, the images re-run) passes --draws-frames-only."""
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile._run_fingerprinted_tests(
        session,  # ty: ignore[invalid-argument-type]
        configuration={
            'name': configuration_name,
            'environment': {'SDL_VIDEODRIVER': configuration_name},
            'runs_in_linux_container': False,
        },
        directory=tmp_path / 'run',
        arguments=['tests/scenes', '-m', 'slow'],
        settings=noxfile._RunSettings(workers='4', fresh_seed_key='a-key'),
    )

    (command,) = session.commands
    assert '--draws-frames-only' in command
    # The caller's selection stays: the plugin deselects after any -m
    assert command[-3:] == ('tests/scenes', '-m', 'slow')


def test_the_test_sessions_install_stays_built():
    """The test sessions install the built packages on purpose (what a user installs)."""
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile._install_from_lockfile(session)  # ty: ignore[invalid-argument-type]

    (command,) = session.commands
    assert '--no-editable' in command
    assert '--all-packages' in command


def test_docs_deploy_with_no_measure_measures_nothing():
    """CI deploys with --no-measure: its machines vary, so their timings would be noise."""
    commands = docs_deploy_commands(posargs=['--no-measure'])

    assert not any('measure' in command for command in commands)
    assert ('mkdocs', 'gh-deploy', '--strict', '--config-file', 'zensical.yml') in commands


PERFORMANCE_STORE = ('python', '-m', 'scripts.performance_store')
BUILD_THE_DOCS = ('mkdocs', 'gh-deploy', '--strict', '--config-file', 'zensical.yml')


class FailingCommandSession(RecordingSession):
    """A recording session where commands naming a word fail, as nox's ``run`` does."""

    def __init__(self, *, posargs: list[str], failing_word: str) -> None:
        """Fail every command with ``failing_word`` among its arguments."""
        super().__init__(posargs=posargs)
        self.failing_word = failing_word

    def run(self, *command: str, **options: object) -> str | None:
        """Record the command, then fail it if it names the word.

        Returns:
            What the recording session returns.

        Raises:
            CommandFailed: For a command naming the word.
        """
        from nox.command import CommandFailed

        result = super().run(*command, **options)
        if self.failing_word in command:
            reason = f'{self.failing_word} failed'
            raise CommandFailed(reason)
        return result


@pytest.fixture
def from_the_bucket(mocker, monkeypatch, tmp_path):
    """Build the performance pages from the bucket (the cutover's choice), with the marker in tmp.

    Returns:
        The path of the mirror's marker, where a successful sync leaves its time.
    """
    import noxfile

    marker = tmp_path / 'mirror' / '.synced'
    monkeypatch.setattr(noxfile, '_PERFORMANCE_SYNCED_MARKER', marker)
    mocker.patch.object(noxfile, '_performance_row_source', return_value='BUCKET')
    monkeypatch.delenv('CIRCLECI', raising=False)
    return marker


def test_the_noxfiles_row_source_is_the_scripts_choice():
    """The noxfile reads ROW_SOURCE without importing it: it must name what the script holds."""
    import noxfile
    from scripts.generate_performance_graphs import ROW_SOURCE, RowSource

    assert RowSource[noxfile._performance_row_source()] is ROW_SOURCE


def test_a_deploy_from_git_history_never_syncs_or_checks_the_bucket(mocker, tmp_path):
    """Until the cutover: no performance_store command, the measuring and clearing as before."""
    import noxfile

    mocker.patch.object(noxfile, '_performance_row_source', return_value='GIT_HISTORY')
    pending_ledger(mocker=mocker, tmp_path=tmp_path, text='{"recording": "a row"}\n')

    commands = docs_deploy_commands(posargs=[])

    assert not any(command[:3] == PERFORMANCE_STORE for command in commands)
    assert (*GLITCHYGAMES_IN_THE_PROJECT, 'clear-published') in commands


def test_docs_deploy_syncs_and_checks_before_publishing(from_the_bucket):
    """Sync with the placements, then the data-loss check and the account check, then the push."""
    session = RecordingSession(posargs=['--no-measure'])
    import noxfile

    noxfile.docs_deploy(session)

    sync = (*PERFORMANCE_STORE, 'sync', '--include-placements', '--credentials', 'profile')
    check = (*PERFORMANCE_STORE, 'check-published')
    account = (*PERFORMANCE_STORE, 'check-no-account')
    order = [session.commands.index(command) for command in (sync, check, account, BUILD_THE_DOCS)]
    assert order == sorted(order)
    assert from_the_bucket.is_file()


def test_docs_deploy_stops_when_rows_were_lost(from_the_bucket):
    """The check fails: nothing is built or pushed."""
    import noxfile
    from nox.command import CommandFailed

    session = FailingCommandSession(posargs=['--no-measure'], failing_word='check-published')

    with pytest.raises(CommandFailed):
        noxfile.docs_deploy(session)

    assert BUILD_THE_DOCS not in session.commands
    assert (*PERFORMANCE_STORE, 'check-no-account') not in session.commands


def test_docs_deploy_stops_when_the_sync_fails(from_the_bucket):
    """A sync that failed (offline, logged out) stops the deploy before any check or build."""
    import noxfile
    from nox.command import CommandFailed

    session = FailingCommandSession(posargs=['--no-measure'], failing_word='sync')

    with pytest.raises(CommandFailed):
        noxfile.docs_deploy(session)

    assert not any('check-published' in command for command in session.commands)
    assert BUILD_THE_DOCS not in session.commands
    assert not from_the_bucket.exists()


@pytest.mark.parametrize(
    'posargs', [['--allow-fewer-rows'], ['--no-measure', '--allow-fewer-rows']]
)
def test_docs_deploy_passes_allow_fewer_rows_through(from_the_bucket, posargs):
    """A hand-run deploy that removed rows on purpose says so to the check, and only to it."""
    import noxfile

    session = RecordingSession(posargs=posargs)
    noxfile.docs_deploy(session)

    assert (*PERFORMANCE_STORE, 'check-published', '--allow-fewer-rows') in session.commands
    assert (*PERFORMANCE_STORE, 'check-published') not in session.commands


def test_docs_deploy_says_allow_fewer_rows_has_no_effect_before_the_cutover(mocker, tmp_path):
    """From git history no data-loss check runs: the flag is logged as having no effect."""
    import noxfile

    pending_ledger(mocker=mocker, tmp_path=tmp_path, text=None)
    session = RecordingSession(posargs=['--no-measure', '--allow-fewer-rows'])
    noxfile.docs_deploy(session)

    assert [log for log in session.logs if '--allow-fewer-rows has no effect' in log]
    assert not any('check-published' in command for command in session.commands)
    quiet = RecordingSession(posargs=['--no-measure'])
    noxfile.docs_deploy(quiet)
    assert not [log for log in quiet.logs if 'no effect' in log]


def test_docs_deploy_does_not_allow_fewer_rows_unasked(from_the_bucket):
    """Without the flag the check runs as a plain one."""
    import noxfile

    session = RecordingSession(posargs=['--no-measure'])
    noxfile.docs_deploy(session)

    assert (*PERFORMANCE_STORE, 'check-published') in session.commands
    assert not any('--allow-fewer-rows' in command for command in session.commands)


def test_docs_deploy_measures_and_clears_nothing_from_the_bucket(mocker, tmp_path, from_the_bucket):
    """The rows are in the bucket: no measuring, font fill or clear-published, by default too."""
    pending_ledger(mocker=mocker, tmp_path=tmp_path, text='{"recording": "a row"}\n')

    commands = docs_deploy_commands(posargs=[])

    assert BUILD_THE_DOCS in commands
    assert not any('measure' in command or 'clear-published' in command for command in commands)
    assert not any('font-cache-fill' in command for command in commands)


def test_a_local_deploy_signs_in_with_the_glitchygames_profile(from_the_bucket):
    """No variables of CircleCI's: the profile, and no environment of its own for the sync."""
    import noxfile

    session = RecordingSession(posargs=['--build-only'])
    noxfile.docs_deploy(session)

    sync = (*PERFORMANCE_STORE, 'sync', '--include-placements', '--credentials', 'profile')
    assert session.environments[sync] is None
    assert ('mkdocs', 'build', '--strict', '--config-file', 'zensical.yml') in session.commands
    assert BUILD_THE_DOCS not in session.commands


class CapturingSession(RecordingSession):
    """A session that reads the token file while the sync's command runs."""

    def __init__(self, *, posargs: list[str]) -> None:
        """Start with nothing seen."""
        super().__init__(posargs=posargs)
        self.token_seen: tuple[str, str] | None = None
        self.token_path: Path | None = None

    def run(self, *command: str, **options: object) -> str | None:
        """Record the command; when it is the sync, read the token file it was given.

        Returns:
            What the recording session returns.
        """
        environment = options.get('env')
        if isinstance(environment, dict) and 'AWS_WEB_IDENTITY_TOKEN_FILE' in environment:
            self.token_path = Path(environment['AWS_WEB_IDENTITY_TOKEN_FILE'])
            self.token_seen = (
                environment['AWS_ROLE_ARN'],
                self.token_path.read_text(encoding='utf-8'),
            )
        return super().run(*command, **options)


ROLE_ARN = 'arn:aws:iam::123456789012:role/stand-in-read-role'
OIDC_IDENTITY = 'stand-in-oidc-identity-value'


def test_the_ci_deploy_signs_in_with_the_read_role_by_oidc(from_the_bucket, monkeypatch):
    """The role's ARN and the job's token reach only the sync; the token file is removed after."""
    import noxfile

    monkeypatch.setenv('CIRCLECI', 'true')
    monkeypatch.setenv('PERFORMANCE_READ_ROLE_ARN', ROLE_ARN)
    monkeypatch.setenv('CIRCLE_OIDC_TOKEN_V2', OIDC_IDENTITY)
    session = CapturingSession(posargs=['--no-measure'])

    noxfile.docs_deploy(session)

    sync = (*PERFORMANCE_STORE, 'sync', '--include-placements', '--credentials', 'web-identity')
    assert sync in session.commands
    assert session.token_seen == (ROLE_ARN, OIDC_IDENTITY)
    assert session.token_path is not None
    assert not session.token_path.exists()
    assert not any(ROLE_ARN in message or OIDC_IDENTITY in message for message in session.logs)
    assert not any(ROLE_ARN in ' '.join(command) for command in session.commands)
    others = [
        command
        for command in session.commands
        if (command != sync and command[:3] == PERFORMANCE_STORE) or command == BUILD_THE_DOCS
    ]
    assert others
    assert all(session.environments[command] is None for command in others)


def test_the_ci_deploy_stops_naming_the_read_role_variable_when_it_is_unset(
    from_the_bucket, monkeypatch
):
    """Nothing is synced or built; the message says where to set it, as deploy-site's does."""
    import noxfile

    monkeypatch.setenv('CIRCLECI', 'true')
    monkeypatch.delenv('PERFORMANCE_READ_ROLE_ARN', raising=False)
    monkeypatch.setenv('CIRCLE_OIDC_TOKEN_V2', OIDC_IDENTITY)
    session = RecordingSession(posargs=['--no-measure'])

    with pytest.raises(RuntimeError, match='PERFORMANCE_READ_ROLE_ARN is not set') as refusal:
        noxfile.docs_deploy(session)

    assert 'CircleCI Project Settings' in str(refusal.value)
    assert not any('performance_store' in ' '.join(command) for command in session.commands)


def test_the_ci_deploy_stops_naming_the_oidc_token_when_it_is_missing(from_the_bucket, monkeypatch):
    """A project with OIDC tokens off: the message names the variable and the setting."""
    import noxfile

    monkeypatch.setenv('CIRCLECI', 'true')
    monkeypatch.setenv('PERFORMANCE_READ_ROLE_ARN', ROLE_ARN)
    monkeypatch.delenv('CIRCLE_OIDC_TOKEN_V2', raising=False)
    session = RecordingSession(posargs=['--no-measure'])

    with pytest.raises(RuntimeError, match='CIRCLE_OIDC_TOKEN_V2 is not set'):
        noxfile.docs_deploy(session)


def free_serve_arguments() -> list[str]:
    """Return the arguments serving on a free local port.

    Returns:
        The ``--dev-addr`` arguments.
    """
    return ['--dev-addr', f'127.0.0.1:{free_local_port()}']


def test_docs_serve_syncs_the_rows_and_says_so(from_the_bucket):
    """Logged in: the sync runs before the serve, with the placements; the log names its time."""
    import noxfile

    session = RecordingSession(posargs=free_serve_arguments())
    noxfile.docs_serve(session)

    sync = (
        'uv',
        'run',
        '--locked',
        *PERFORMANCE_STORE,
        'sync',
        '--include-placements',
    )
    assert session.commands[0] == sync
    assert session.commands[1][:4] == ('uv', 'run', '--isolated', '--frozen')
    assert [log for log in session.logs if log.startswith('Performance rows: synced at ')]
    assert from_the_bucket.is_file()


def test_docs_serve_goes_on_when_the_sync_fails(from_the_bucket):
    """Offline or logged out, with an older copy: serve it, and say how old it is."""
    import noxfile

    from_the_bucket.parent.mkdir(parents=True)
    from_the_bucket.touch()
    session = FailingCommandSession(posargs=free_serve_arguments(), failing_word='sync')

    noxfile.docs_serve(session)

    assert session.commands[-1][:4] == ('uv', 'run', '--isolated', '--frozen')
    (note,) = session.logs
    assert note.startswith('Performance rows: the sync failed; using the copy synced at ')


def test_docs_serve_with_no_copy_says_the_page_is_a_placeholder(from_the_bucket):
    """Offline on a fresh checkout: no copy, the placeholder, and it still serves."""
    import noxfile

    session = FailingCommandSession(posargs=free_serve_arguments(), failing_word='sync')

    noxfile.docs_serve(session)

    assert session.commands[-1][:4] == ('uv', 'run', '--isolated', '--frozen')
    assert session.logs == [
        'Performance rows: no synced copy, so the Performance page is a placeholder.'
    ]
    assert not from_the_bucket.exists()


def test_docs_serve_from_git_history_syncs_nothing(mocker):
    """Until the cutover the serve is what it was."""
    import noxfile

    mocker.patch.object(noxfile, '_performance_row_source', return_value='GIT_HISTORY')
    session = RecordingSession(posargs=free_serve_arguments())

    noxfile.docs_serve(session)

    assert len(session.commands) == 1
    assert session.logs == []


# How ``nox -s docs-serve`` runs mkdocs: in a fresh environment of its own from uv.lock, removed
# when it ends (noxfile.docs_serve), on 3.15 as every session but the tests (the owner, 2026-11-18:
# "Migrate docs-serve to 3.15")
DOCS_SERVE_IN_A_FRESH_ENVIRONMENT = (
    'uv',
    'run',
    '--isolated',
    '--frozen',
    '--no-editable',
    '--all-packages',
    '--all-extras',
    '--python',
    '3.15',
)


def free_local_port() -> int:
    """Return a port nothing listens on at 127.0.0.1 (the system's pick, released at once).

    Returns:
        The port.

    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


@pytest.mark.parametrize(
    ('arguments', 'address'),
    [
        ([], ('127.0.0.1', 8000)),
        (['--dev-addr', '127.0.0.1:8001'], ('127.0.0.1', 8001)),
        (['-a', 'localhost:8002'], ('localhost', 8002)),
        (['--dev-addr=192.0.2.1:8003'], ('192.0.2.1', 8003)),
        (['--dirty', '-a', '127.0.0.1:8004', '--dev-addr', '127.0.0.1:8005'], ('127.0.0.1', 8005)),
    ],
)
def test_docs_serve_reads_its_address_as_mkdocs_serve_does(arguments, address):
    """``--dev-addr`` or ``-a``, joined by ``=`` or not, the last one given; else 127.0.0.1:8000."""
    import noxfile

    assert noxfile._docs_serve_address(arguments=arguments) == address


def test_docs_serve_runs_mkdocs_in_a_fresh_environment_of_its_own():
    """Each run has its own environment, so a second run never deletes the first's.

    The session's own venv (``reuse_venv=False``) was recreated by every run, before the
    session's code ran: a second ``docs-serve`` deleted the first's packages in the middle of
    its build (2026-11-13: Material's ``favicon.png`` vanished mid-copy).
    """
    import noxfile

    address = f'127.0.0.1:{free_local_port()}'
    session = RecordingSession(posargs=['--dev-addr', address])

    noxfile.docs_serve(session)

    serve = (*DOCS_SERVE_IN_A_FRESH_ENVIRONMENT, 'mkdocs', 'serve', '--strict')
    assert session.commands == [(*serve, '--config-file', 'zensical.yml', '--dev-addr', address)]
    assert session.environments[session.commands[0]] == {'VIRTUAL_ENV': None}


LISTENER_COMMAND = '/home/someone/.venv/bin/python /home/someone/.venv/bin/server --port 8000'


def expected_holder(*, listing: str, command: str) -> str:
    """Return how the refusal names the listener, on this machine.

    Returns:
        `` (by pid N: COMMAND)`` (``ps``'s command line, else ``lsof``'s short name), or ``''``
        without ``lsof`` or a listener it found.

    """
    if shutil.which('lsof') is None or not listing:
        return ''
    if shutil.which('ps') is not None and command:
        return f' (by pid 71400: {command})'
    return ' (by pid 71400: python3.14)'


@pytest.mark.parametrize(
    ('listing', 'command'),
    [
        ('p71400\ncpython3.14\n', LISTENER_COMMAND),
        ('p71400\ncpython3.14\n', ''),
        ('', ''),
    ],
    ids=['named-by-its-command-line', 'named-by-lsof', 'unnamed'],
)
@pytest.mark.parametrize('held', ['port-the-os-hands-out', 'highest-port'])
def test_docs_serve_refuses_a_taken_address_before_building(listing, command, held, mocker):
    """A taken address stops the session at once, naming who holds it and a free one.

    mkdocs binds its address only after the whole build (about five minutes), so it failed late
    (2026-11-13: ports 8000-8002 all held by Python servers). ``lsof`` finds the listener and
    ``ps`` its command line (``lsof``'s short name was ``python3.14`` for all three); without
    ``lsof``, or when it finds none, the message names only the address.

    The highest port, 65535, is pinned rather than left to the OS, which hands it out about once
    in 16,000 binds: the suggestion search probed 65536 and crashed (2026-11-22, seed 872572785;
    bugs/2026-11-22-free-port-search-leaves-the-port-range.md).
    """
    import noxfile

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if held == 'highest-port':
            port = HIGHEST_PORT
            really_in_use = noxfile._address_in_use
            mocker.patch.object(
                noxfile,
                '_address_in_use',
                side_effect=lambda *, host, port: (
                    port == HIGHEST_PORT or really_in_use(host=host, port=port)
                ),
            )
        else:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            port = listener.getsockname()[1]
        session = RecordingSession(
            posargs=['--dev-addr', f'127.0.0.1:{port}'],
            outputs={'lsof': listing, 'ps': f'{command}\n'},
        )

        with pytest.raises(RuntimeError) as refusal:
            noxfile.docs_serve(session)

    message = str(refusal.value)
    holder = expected_holder(listing=listing, command=command)
    assert message.startswith(f'127.0.0.1:{port} is in use{holder}: ')
    suggestion = re.search(r'nox -s docs-serve -- --dev-addr 127\.0\.0\.1:(\d+)$', message)
    assert suggestion is not None
    assert 1 <= int(suggestion.group(1)) <= HIGHEST_PORT
    assert not any('mkdocs' in command for command in session.commands)


def test_docs_serve_suggests_an_address_that_is_free():
    """The suggested port is one nothing listens on, after the taken one."""
    import noxfile

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        port = listener.getsockname()[1]

        suggested = noxfile._free_port_near(host='127.0.0.1', port=port)

        assert suggested is not None
        assert suggested > port
        assert not noxfile._address_in_use(host='127.0.0.1', port=suggested)
        assert noxfile._address_in_use(host='127.0.0.1', port=port)


def test_docs_serve_suggests_a_port_below_the_highest_when_it_is_taken():
    """With 65535 held, the suggestion is a free port below it, not 65536 (which crashed).

    No listener is needed on 65535: the search starts past it, and probing 65536 raised
    ``OverflowError`` before any bind.
    """
    import noxfile

    suggested = noxfile._free_port_near(host='127.0.0.1', port=HIGHEST_PORT)

    assert suggested is not None
    assert 1 <= suggested < HIGHEST_PORT
    assert not noxfile._address_in_use(host='127.0.0.1', port=suggested)


@pytest.mark.parametrize('port', [1, 1024, 65515, HIGHEST_PORT])
@pytest.mark.parametrize('others_taken', [False, True], ids=['others-free', 'all-taken'])
def test_docs_serve_searches_only_ports_from_1_to_65535(port, others_taken, mocker):
    """Every port probed, and every port suggested, is 1-65535; none free suggests none.

    The invariant for the whole search, at the ports where it meets either end of the range
    (65515 is the last one whose 20 ports above it all exist). ``bind()`` refuses a port outside
    0-65535 with ``OverflowError``, and port 0 means "any port", so neither may be probed.
    """
    import noxfile

    probed: list[int] = []
    held_port = port

    def address_in_use(*, host: str, port: int) -> bool:
        del host
        probed.append(port)
        return others_taken or port == held_port

    mocker.patch.object(noxfile, '_address_in_use', side_effect=address_in_use)

    suggested = noxfile._free_port_near(host='127.0.0.1', port=port)

    assert probed
    assert all(1 <= probe <= HIGHEST_PORT for probe in probed)
    assert port not in probed
    if others_taken:
        assert suggested is None
    else:
        assert suggested is not None
        assert 1 <= suggested <= HIGHEST_PORT
        assert suggested != port


def test_docs_serve_names_no_port_when_none_nearby_is_free(mocker):
    """With every nearby port taken, the refusal says so and names no address to use.

    The old fallback named the port 21 past the taken one, unchecked, which past 65514 is not a
    port at all.
    """
    import noxfile

    mocker.patch.object(noxfile, '_address_in_use', return_value=True)
    mocker.patch.object(noxfile, '_listening_process', return_value=None)
    session = RecordingSession(posargs=['--dev-addr', f'127.0.0.1:{HIGHEST_PORT}'])

    with pytest.raises(RuntimeError) as refusal:
        noxfile.docs_serve(session)

    message = str(refusal.value)
    assert message.startswith(f'127.0.0.1:{HIGHEST_PORT} is in use: ')
    assert '--dev-addr' not in message
    assert 'no free port within 20 of 65535' in message
    assert not any('mkdocs' in command for command in session.commands)


@pytest.mark.parametrize('port_text', ['0', '65536', '70000', 'http'])
def test_docs_serve_refuses_an_address_whose_port_is_not_1_to_65535(port_text):
    """A ``--dev-addr`` port outside 1-65535 is refused by name, before any probe or build.

    Probing 65536 or more raised ``OverflowError``; 0 probed "any port", found it free, and went
    on to the five-minute build.
    """
    import noxfile

    session = RecordingSession(posargs=['--dev-addr', f'127.0.0.1:{port_text}'])

    with pytest.raises(RuntimeError) as refusal:
        noxfile.docs_serve(session)

    assert str(refusal.value) == (
        f'--dev-addr 127.0.0.1:{port_text}: the port must be a number from 1 to 65535'
    )
    assert session.commands == []


def circleci_workflow_job(*, name: str) -> str:
    """Return a job's entry in the build-and-test workflow (its lines, as text).

    Returns:
        The entry, from its ``- name:`` line to the next job's.

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    workflow = configuration[configuration.index('\nworkflows:') :]
    match = re.search(
        rf'^      - {name}:\n(?P<body>(?:        .*\n)+)', workflow, flags=re.MULTILINE
    )
    assert match is not None, f'the workflow has no job {name}'
    return match['body']


DOCS_DEPLOY_LOCK = 'serial-group: << pipeline.project.slug >>/deploy-docs'
SITE_DEPLOY_LOCK = 'serial-group: << pipeline.project.slug >>/deploy-site'


def test_the_docs_deploy_starts_as_soon_as_main_changes_under_its_own_lock():
    """Docs deploy from main only, at once, waiting for no job, one docs deploy at a time.

    The owner, 2026-11-20: "Docs only run after merging to main, so let's actually run it in
    parallel to the other jobs". Weighed against a merge that turns main red publishing a broken
    browser game (as #227's did to the tests): "For now I want faster". Its lock is its own, so
    two quick merges cannot race gh-pages, and a deploy that waited its turn finds main's docs
    already published and stops.
    """
    entry = circleci_workflow_job(name='deploy-docs')

    assert 'requires:' not in entry
    assert 'branches:\n              only: main\n' in entry
    assert DOCS_DEPLOY_LOCK in entry


def test_the_docs_deploy_runs_on_linux_and_leaves_the_macs_to_the_tests():
    """deploy-docs runs in deploy-site's Linux image, never on a Mac.

    The owner, 2026-11-20: the deploy took a Mac that pull requests' macOS jobs waited for
    ("cross-job contention for the mac"). It only builds the docs and the browser games, which
    need no Mac. Its image is the same one's -browsers variant, which adds Chrome for the browser
    games' load check: the owner approved the image and this changed expectation (it was the
    plain cimg/python image) on 2026-12-19. The image is the linux-browsers executor's, which the
    pull requests' browser-load-check job shares (the owner, 2026-12-19).
    """
    linux_image = (
        '    docker:\n      - image: cimg/python:<< pipeline.parameters.PYTHON_VERSION >>\n'
    )
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    job = circleci_job_definition(name='deploy-docs')

    assert 'macos:' not in job
    assert job.startswith('    executor: linux-browsers\n')
    assert configuration['executors']['linux-browsers']['docker'] == [
        {'image': 'cimg/python:<< pipeline.parameters.PYTHON_VERSION >>-browsers'}
    ]
    assert circleci_job_definition(name='deploy-site').startswith(linux_image)


def test_every_browsers_image_runs_on_an_amd64_resource_class():
    """CircleCI's cimg -browsers images are published for amd64 only (2026-12-19, Docker Hub).

    A job on one (deploy-docs, browser-load-check) on an arm resource class would fail at the
    image pull, so every such job names a resource class that is not an arm one (CircleCI's
    Docker classes are amd64 unless named arm.*), itself or through its executor.
    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    executors = configuration.get('executors', {})

    def machine(job: dict[str, Any]) -> dict[str, Any]:
        # An orb's executor (``executor: {name: win/default}``) is not one of this file's
        executor = job.get('executor')
        return {**(executors.get(executor, {}) if isinstance(executor, str) else {}), **job}

    browsers_jobs = {
        name: machine(job)
        for name, job in configuration['jobs'].items()
        if any(
            str(image.get('image', '')).endswith('-browsers')
            for image in machine(job).get('docker', [])
        )
    }

    assert set(browsers_jobs) == {'deploy-docs', 'browser-load-check'}
    for name, job in browsers_jobs.items():
        resource_class = str(job.get('resource_class', ''))
        assert resource_class, name
        assert not resource_class.startswith('arm.'), name


def test_the_docs_deploy_checks_every_browser_game_loads_before_publishing():
    """The browser games load check runs in deploy-docs, after the move to main, before the deploy.

    A game that no longer loads or draws its first frame fails the job before docs-deploy
    publishes anything (scripts/check_browser_games_load.py). The check builds the pygame-ce
    wheel when its cache missed, so its step lets uv replace a stale venv as the deploy's does
    (``test_every_step_that_builds_the_browser_wheel_lets_uv_replace_a_stale_venv``), and runs
    Chrome as a Docker container needs it (``--in-container``: no sandbox, no /dev/shm). The step
    is the check-browser-games-load command, which the pull requests' job runs too.
    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    steps = configuration['jobs']['deploy-docs']['steps']
    commands = [
        step['run'].get('command', '') if isinstance(step, dict) and 'run' in step else ''
        for step in steps
    ]
    deploy = next(
        index for index, command in enumerate(commands) if 'nox -s docs-deploy' in command
    )
    move = next(
        index
        for index, command in enumerate(commands)
        if 'git checkout --quiet --detach' in command
    )

    assert [step for step in steps if 'browser-load-check' in str(step)] == []
    assert steps.count('check-browser-games-load') == 1
    assert (
        move
        < steps.index('checkout-pygame-ce-submodule')
        < steps.index('check-browser-games-load')
        < deploy
    )
    (step,) = configuration['commands']['check-browser-games-load']['steps']
    check = step['run']
    assert 'nox -s browser-load-check -- --in-container' in check['command']
    assert check.get('environment', {}).get('UV_VENV_CLEAR') == '1'


def test_pull_requests_run_the_deploys_browser_check_when_a_browser_input_changes():
    """browser-load-check: deploy-docs' machine and check, in a branch's pipeline (2026-12-19).

    The owner: run the check in pull requests, so it is proven on CircleCI before it can block a
    deploy on main. It runs where the setup configuration's ``browser-load-check`` says ``run``
    (scripts/ci_change_scope.py: a change to a browser bundle's input, never main), beside the
    tests, waiting for none. The machine, the caches and the check are the deploy's own
    definitions (the linux-browsers executor, the shared commands), not copies.
    """
    from scripts import ci_change_scope

    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    job = configuration['jobs']['browser-load-check']
    deploy = configuration['jobs']['deploy-docs']
    shared = [
        'checkout-pygame-ce-submodule',
        'restore-browser-build-caches',
        'check-browser-games-load',
        'save-browser-build-caches',
    ]

    assert configuration['parameters']['browser-load-check'] == {
        'type': 'enum',
        'enum': list(ci_change_scope.BROWSER_LOAD_CHECKS),
        'default': 'run',
    }
    assert job['executor'] == deploy['executor'] == 'linux-browsers'
    assert set(job) == {'executor', 'steps'}
    job_steps = [step_name(step) for step in job['steps']]
    deploy_steps = [step_name(step) for step in deploy['steps']]
    for name in shared:
        assert job_steps.count(name) == deploy_steps.count(name) == 1, name
    assert [step for step in job_steps if step in shared] == shared
    assert job['steps'][0] == 'checkout'
    assert 'install-linux-system-dependencies' in job['steps']
    assert {'install-deps-posix': {'pythons': '<< pipeline.parameters.PYTHON_VERSION >>'}} in job[
        'steps'
    ]
    assert workflow_entries()['browser-load-check'] == {
        'job': 'browser-load-check',
        'filters': 'pipeline.parameters.browser-load-check == "run"',
    }
    # The check's command is written once, in the shared command
    assert (
        CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8').count('nox -s browser-load-check') == 2
    )  # the command's step name and its command line


def step_name(step: str | dict[str, Any]) -> str:
    """Return a job step's command or key: ``checkout``, or a command given parameters.

    Returns:
        The name.

    """
    if isinstance(step, str):
        return step
    ((name, _),) = step.items()
    return name


def test_mains_deploy_never_restores_a_browser_build_a_branch_saved():
    """The deploy on main and the branches' check keep the browser build caches apart.

    Ruled 2026-12-19, on the re-review.

    The deploy publishes the pygame-ce wheel to players. A save never overwrites a key, so with
    shared keys the first branch to build a commit's wheel would supply main's, and whether a
    forked pull request may write the project's caches is a CircleCI project setting this
    repository cannot see. Every key of both cache commands carries the cache owner, and the
    deploy restores and saves ``main``'s, the pull requests' job ``branch``'s.
    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    commands = configuration['commands']
    owners = {
        job: {
            step_name(step): step[step_name(step)]['cache-owner']
            for step in configuration['jobs'][job]['steps']
            if step_name(step) in {'restore-browser-build-caches', 'save-browser-build-caches'}
        }
        for job in ('deploy-docs', 'browser-load-check')
    }
    keys = [
        key
        for name in ('restore-browser-build-caches', 'save-browser-build-caches')
        for step in commands[name]['steps']
        for key in (
            *step.get('restore_cache', {}).get('keys', []),
            step.get('save_cache', {}).get('key'),
        )
        if key
    ]

    assert owners == {
        'deploy-docs': dict.fromkeys(
            ('restore-browser-build-caches', 'save-browser-build-caches'), 'main'
        ),
        'browser-load-check': dict.fromkeys(
            ('restore-browser-build-caches', 'save-browser-build-caches'), 'branch'
        ),
    }
    # Four caches (toolchain, wheel, the fetched runtime files, uv.lock's wheels), each restored
    # and saved
    assert len(keys) == 8
    for key in keys:
        assert key.startswith('<< parameters.cache-owner >>-'), key
    for name in ('restore-browser-build-caches', 'save-browser-build-caches'):
        assert commands[name]['parameters'] == {
            'cache-owner': {'type': 'enum', 'enum': ['main', 'branch']}
        }
    # No other job touches these caches with a key of its own
    text = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    assert text.count('pyodide-toolchain-v2-') == text.count('pygame-ce-pyodide-wheel-v1-') == 2


def test_the_docs_deploy_publishes_mains_latest_commit_once():
    """The deploy moves to main's tip first, and stops when gh-pages already holds it.

    The owner (2026-10-29): pull the latest main right before publishing, so a merge that
    landed meanwhile gets its docs. The move comes before the submodule checkout, so the
    pygame-ce submodule is main's too.
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    job = configuration[configuration.index('\n  deploy-docs:\n') :]
    job = job[: job.index('\nworkflows:\n')]

    submodule = job.index('      - checkout-pygame-ce-submodule\n')
    move = job.index('git checkout --quiet --detach origin/main')
    assert 'git fetch --quiet origin main gh-pages' in job[:move]
    assert move < submodule
    assert move < job.index('nox -s docs-deploy')
    assert 'circleci-agent step halt' in job[move:submodule]
    assert 'git submodule update --init third_party/pygame-ce' in circleci_command_text(
        name='checkout-pygame-ce-submodule'
    )


def test_the_docs_deploy_job_publishes_without_measuring():
    """The CI deploy measures nothing (its machines vary); people's deploys still do."""
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')

    deploys = re.findall(
        r'^\s+nox -s docs-deploy(?P<arguments>.*)$', configuration, flags=re.MULTILINE
    )

    assert deploys == [' -- --no-measure']


def test_the_docs_deploy_job_has_no_performance_context_or_cache_yet():
    """Task 6 (the cutover) adds the context and the cache, once the owner has created the context.

    CircleCI rejects a workflow naming a context that does not exist (the owner, 2026-12-28: only
    circleci-agents exists), and save_cache fails on a path nothing created, so until the pages
    are built from the bucket the job has neither.
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')

    assert 'context:' not in configuration
    assert 'performance-rows' not in circleci_job_definition(name='deploy-docs')


def test_the_docs_deploy_job_names_no_account_bucket_or_role():
    """This file is public: no account number or role ARN, and no step echoes the store's target."""
    definition = circleci_job_definition(name='deploy-docs')

    assert not re.search(r'[0-9]{12}', definition)
    assert 'arn:aws' not in definition
    printing = [
        line
        for line in definition.splitlines()
        if re.match(r'\s*(echo|printf)\b', line) or 'set -x' in line
    ]
    for variable in (
        'GLITCHYGAMES_AWS_ACCOUNT_ID',
        'GLITCHYGAMES_PERFORMANCE_BUCKET',
        'PERFORMANCE_READ_ROLE_ARN',
        'AWS_ROLE_ARN',
    ):
        assert not any(variable in line for line in printing), variable


def test_nox_sessions_always_reinstall_the_project():
    """A reused nox venv gets this checkout's package, not an older build of the same version.

    uv sync --no-editable keeps an installed project whose version is unchanged, so a module
    added since (glitchygames/code_tree.py) was missing from the docs build.
    """
    install = docs_deploy_commands(posargs=['--no-measure'])[0]
    reinstalled = {
        install[index + 1]
        for index, argument in enumerate(install)
        if argument == '--reinstall-package'
    }

    assert install[:2] == ('uv', 'sync')
    assert '--all-packages' in install
    # The engine and every workspace member (src/games/mr-muncher), kept the same way
    assert reinstalled == {
        'glitchygames',
        *(member.distribution for member in workspace_members(project_root=PROJECT_ROOT)),
    }


def test_every_other_sync_installs_the_workspace_members():
    """The Linux test container's sync and direnv's (.envrc) install the members (C4, C5).

    Without --all-packages an exact uv sync uninstalls them: the member's tests, its golden
    replay and the replay-metrics hook would then find no mr-muncher.
    """
    import noxfile

    envrc_syncs = [
        line.split()
        for line in (PROJECT_ROOT / '.envrc').read_text(encoding='utf-8').splitlines()
        if line.strip().startswith('uv sync')
    ]

    assert '--all-packages' in noxfile._LINUX_X11_SYNC.split()
    # taplo comes from pyproject's marker (none on Linux ARM), so amd64 containers have it for the
    # taplo guard; excluding it here made the guard fail there
    assert '--no-install-package' not in noxfile._LINUX_X11_SYNC.split()
    assert envrc_syncs
    assert all('--all-packages' in sync for sync in envrc_syncs)


def test_the_local_aws_settings_file_is_ignored_and_sourced():
    """``.envrc`` ends by sourcing ``.envrc.local``, which git ignores.

    ``.envrc.local`` holds the AWS account ID and the performance bucket's name, which never go
    in a tracked file.
    """
    commands = [
        line.strip()
        for line in (PROJECT_ROOT / '.envrc').read_text(encoding='utf-8').splitlines()
        if line.strip() and not line.strip().startswith('#')
    ]

    ignored = run_command(
        command=['git', 'check-ignore', '--quiet', '.envrc.local'],
        environment=environment_without_git_variables(),
        timeout_seconds=GIT_TIMEOUT_SECONDS,
        working_directory=PROJECT_ROOT,
    )

    assert commands[-1] == 'source_env_if_exists .envrc.local'
    assert ignored.returncode == 0


# The uv commands that sync a nox session's environment (inside a session uv targets it)
UV_SYNCS = frozenset({('uv', 'run'), ('uv', 'sync')})


def test_the_test_session_installs_a_stamped_engine():
    """The nox test session builds its engine with the build stamp: the installed copy names HEAD.

    The installed copy is not editable and has no git checkout; without the stamp it records an
    unknown commit, which measuring refuses (glitchygames/replay/tools/measure.py,
    tests/replay/tools/test_measure.py).
    """
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    commands = session.commands
    # The session's python: a `uv run` after the install would sync the session's environment
    # again (editable), replacing the installed copy it stamps
    stamp_installed_copy = ('python', 'scripts/write_build_stamp.py', '--into', installed)
    install = next(index for index, command in enumerate(commands) if command[:2] == ('uv', 'sync'))
    pytest_run = next(index for index, command in enumerate(commands) if command[0] == 'pytest')

    assert install < commands.index(stamp_installed_copy) < pytest_run
    # Nothing syncs the session's environment again after the install: the suite tests the
    # installed (built) engine, not an editable one
    assert not [
        command for command in commands[install + 1 : pytest_run] if command[:2] in UV_SYNCS
    ]
    # Never the checkout's stamp: a build running alongside keeps its own (BUGS.md #224.47)
    assert not [
        command
        for command in commands
        if 'scripts/write_build_stamp.py' in command and '--into' not in command
    ]


def test_the_test_session_installs_the_dev_extra_that_holds_ansible_core():
    """Every test session gets ansible-playbook from uv.lock's dev extra, CI's only copy.

    Since the separate ``uv tool install`` step went (the owner, 2026-11-19), the Ansible syntax
    checks in tests/test_ansible_ai_service.py run the ansible-playbook beside the session's
    Python, which only the dev extra installs: the session syncs with every extra, and the dev
    extra, as written and as locked, names ansible-core. (Those checks also fail in CI when no
    ansible-playbook is found.)
    """
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    (sync,) = [command for command in session.commands if command[:2] == ('uv', 'sync')]
    project = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    written = project['project']['optional-dependencies']['dev']
    lock = tomllib.loads((PROJECT_ROOT / 'uv.lock').read_text(encoding='utf-8'))
    (engine,) = [package for package in lock['package'] if package['name'] == 'glitchygames']
    locked = engine['optional-dependencies']['dev']

    assert '--all-extras' in sync
    assert [requirement for requirement in written if requirement.startswith('ansible-core')]
    assert 'ansible-core' in {dependency['name'] for dependency in locked}


def test_the_test_session_fails_when_it_cannot_find_its_installed_engine():
    """No package path printed: the session stops rather than run unstamped."""
    import noxfile

    session = RecordingSession(posargs=[])

    with pytest.raises(RuntimeError, match='installed glitchygames'):
        noxfile.test(session)


def test_circleci_runs_3_15_on_every_os():
    """CircleCI's one Python is noxfile.TEST_PYTHONS' one, and every OS runs test-3.15 only.

    Every test step names its session, never a default (the owner: "Be explicit about the 3.14
    testing, too"). Python 3.14 is gone from the tests and CI (the owner, 2026-11-19: "let's get
    rid of Python 3.14 altogether"): no job, parameter or session names it.
    """
    import noxfile

    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    installed = pipeline_parameter_default(name='PYTHON_VERSION').rsplit('.', 1)[0]
    assert (installed,) == noxfile.TEST_PYTHONS
    assert 'default: "3.14' not in configuration
    assert 'test-3.14' not in configuration
    assert noxfile.test.python == list(noxfile.TEST_PYTHONS)
    assert re.search(r'^\s+- nox-test(-windows)?$', configuration, flags=re.MULTILINE) is None
    assert 'default: test-3' not in configuration

    jobs = circleci_job_texts()
    operating_systems = {
        'linux': '      - image: cimg/python:',
        'macos': '    macos:\n',
        'windows': '      name: win/default\n',
    }
    for operating_system, marker in operating_systems.items():
        sessions = {
            session
            for name in workflow_jobs()
            if marker in jobs[name]
            for session in re.findall(
                r'^      - nox-test(?:-windows)?:\n          session: (\S+)$',
                jobs[name],
                flags=re.MULTILINE,
            )
        }
        assert sessions == {f'test-{noxfile.TEST_PYTHONS[-1]}'}, operating_system


# Windows' path limit: 260 characters with the terminating null, so 259 usable (MAX_PATH)
WINDOWS_MAX_PATH = 259
# The longest path a source build met under uv's default cache (CircleCI job 3628, 2026-11-17):
# hidapi 0.15.0 built for Python 3.15, which has no Windows wheel for it, failed with LNK1104 on
# build/temp.win-amd64-cpython-315/Release/<the cache's own path>/hid.cp315-win_amd64.exp, 260
# characters. setuptools repeats the absolute source path inside its build folder, so the cache's
# path counts twice
UV_DEFAULT_WINDOWS_CACHE = r'C:\Users\circleci\AppData\Local\uv\cache'
WINDOWS_SHORT_UV_CACHE = r'C:\uv-cache'


def test_no_parameter_reference_is_escaped():
    r"""Every ``<< ... >>`` is substituted: none follows a backslash, CircleCI's escape for ``<<``.

    A Windows path written ``coverage-data\<< parameters.share >>`` reached PowerShell unreplaced,
    and New-Item refused the path (job 3768, 2026-11-18). A path uses ``/``, which PowerShell takes.
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    escaped = [
        f'{number}: {line.strip()}'
        for number, line in enumerate(configuration.splitlines(), start=1)
        if '\\<<' in line
    ]

    assert escaped == []


def test_every_running_job_that_restores_the_uv_cache_saves_it_last():
    """A job that restores the uv cache saves it as its last step, so each OS's cache is kept.

    Only the 3.14 jobs saved it, so with them off (the owner, 2026-11-18) Linux and Windows saved
    none: the 3.15 jobs save it now (the owner: "Yes, let's move the uv cache").
    """
    jobs = circleci_job_texts()
    restoring = [name for name in workflow_jobs() if '- restore-uv-cache-' in jobs[name]]

    assert set(restoring) >= {
        'test-python-3-15-macos',
        'test-python-3-15-linux',
        'test-python-3-15-windows',
    }
    for name in restoring:
        steps = re.findall(r'^      - ([a-z0-9-]+):?$', jobs[name], flags=re.MULTILINE)
        assert steps[-1].startswith('save-uv-cache-'), (name, steps[-1])


def test_windows_builds_from_source_within_the_path_limit():
    """The Windows job's uv cache is short, cached under that path, and long paths are on.

    The owner chose both (2026-11-17): the short cache brings the build's paths under the limit,
    and long paths are belt and braces (MSVC's linker may not honour them).
    """
    jobs = circleci_job_texts()
    windows_job = jobs['test-python-3-15-windows']
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    save_windows = configuration[
        configuration.index('\n  save-uv-cache-windows:\n') : configuration.index(
            '\n  install-deps-windows:\n'
        )
    ]
    install_windows = configuration[
        configuration.index('\n  install-deps-windows:\n') : configuration.index(
            '\n  nox-test-windows:\n'
        )
    ]

    assert f"      UV_CACHE_DIR: '{WINDOWS_SHORT_UV_CACHE}'\n" in windows_job
    # Every Windows test job builds from source on 3.15 or might, so each has the short cache
    windows_jobs = jobs_that_run_tests(platform_marker=WINDOWS_EXECUTOR_MARKER)
    assert set(windows_jobs) == {'test-python-3-15-windows'}
    for name, job in windows_jobs.items():
        assert f"      UV_CACHE_DIR: '{WINDOWS_SHORT_UV_CACHE}'\n" in job, name
    assert f'            - {WINDOWS_SHORT_UV_CACHE}\n' in save_windows
    assert UV_DEFAULT_WINDOWS_CACHE not in configuration
    assert install_windows.index('LongPathsEnabled') < install_windows.index('uv python install')
    # The failing path, with the short cache in place of the default one, fits
    failing_path_under_short_cache = 260 - 2 * (
        len(UV_DEFAULT_WINDOWS_CACHE) - len(WINDOWS_SHORT_UV_CACHE)
    )
    assert failing_path_under_short_cache <= WINDOWS_MAX_PATH


# What hidapi's source build needs on Linux: Python 3.15 has no manylinux wheel for hidapi 0.15,
# so uv compiles it, its hid extension finding libusb through pkg-config and its hidraw extension
# including libudev.h (CircleCI job 3629: "pkg-config package 'libusb-1.0 >= 1.0.9' not found";
# the Raspberry Pis' playbook installs the same, 2026-11-16 and 2026-11-17)
HIDAPI_SOURCE_BUILD_PACKAGES = frozenset({'pkg-config', 'libusb-1.0-0-dev', 'libudev-dev'})


def test_the_linux_job_installs_what_hidapis_source_build_needs():
    """Its apt step installs pkg-config and libusb's and libudev's headers, beside fontconfig."""
    import noxfile

    packages = noxfile._linux_ci_job_packages(
        configuration=CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    )

    assert HIDAPI_SOURCE_BUILD_PACKAGES | {'fontconfig'} <= set(packages)
    assert 'libusb-dev' not in packages


APT_INSTALL_STEP_NAME = 'Install Linux system dependencies'
APT_CACHE_KEY_PREFIX = 'apt-v2-'
# The file a step writes this ISO week to, whose checksum ends the apt cache's key (git-ignored)
APT_CACHE_WEEK_FILE = 'test-results/apt-cache-week'
# How many times the fallback runs apt-get update before the step fails, and CircleCI's
# no-output limit for a step that sets none: the waits between attempts stay under it
APT_UPDATE_ATTEMPTS = 5
CIRCLECI_DEFAULT_NO_OUTPUT_SECONDS = 600
# The Ubuntu sources file of CircleCI's image (cimg/python:3.15.2, amd64): the step derives
# the main-only sources apt reads from it
UBUNTU_SOURCES = (
    'Types: deb\n'
    'URIs: http://archive.ubuntu.com/ubuntu/\n'
    'Suites: resolute resolute-updates resolute-backports\n'
    'Components: main universe restricted multiverse\n'
    'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n'
    '\n'
    'Types: deb\n'
    'URIs: http://security.ubuntu.com/ubuntu/\n'
    'Suites: resolute-security\n'
    'Components: main universe restricted multiverse\n'
    'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n'
)
# The apt settings file the step writes, and the sources file it points apt at
APT_SETTINGS_PATH = Path('etc/apt/apt.conf.d/80glitchygames-apt-cache')
APT_MAIN_SOURCES_PATH = Path('etc/apt/glitchygames-ubuntu-main.sources')


LINUX_SYSTEM_DEPENDENCIES_COMMAND = 'install-linux-system-dependencies'


def linux_job_steps() -> list[Any]:
    """Return the steps that install the Linux jobs' system packages, parsed.

    They are the reusable command both Linux jobs run (test-python-3-15-linux and deploy-docs:
    ``test_both_linux_jobs_install_their_system_packages_through_one_command``).

    Returns:
        The steps, in order.

    """
    commands = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))['commands']
    steps = commands[LINUX_SYSTEM_DEPENDENCIES_COMMAND]['steps']
    assert isinstance(steps, list)
    return steps


def test_both_linux_jobs_install_their_system_packages_through_one_command():
    """The test job and the docs deploy run one install, so one list, cache and fallback.

    The owner, 2026-11-20, moved deploy-docs to Linux. It needs hidapi's source-build packages
    and rsync (the pygame-ce browser wheel's build script); a second copy of the install step
    would drift from the first (as a second package list once did: CircleCI job 3629).
    """
    import noxfile

    jobs = circleci_jobs()

    for name in ('test-python-3-15-linux', 'deploy-docs', CHECKS_JOB):
        steps = jobs[name]['steps']
        assert isinstance(steps, list)
        assert steps.count(LINUX_SYSTEM_DEPENDENCIES_COMMAND) == 1, name
        # Before uv and Python: hidapi builds from source while the project installs
        python_installed = next(
            index
            for index, step in enumerate(steps)
            if isinstance(step, dict) and 'install-deps-posix' in step
        )
        assert steps.index(LINUX_SYSTEM_DEPENDENCIES_COMMAND) < python_installed, name
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    assert len(re.findall(r'sudo apt-get install -y \S', configuration)) == 1
    assert {'rsync', 'libusb-1.0-0-dev', 'libudev-dev', 'pkg-config'} <= set(
        noxfile._linux_ci_job_packages(configuration=configuration)
    )


def test_the_linux_package_reader_refuses_a_job_that_skips_the_install_command():
    """test-linux-ci would otherwise install packages the job itself never installs."""
    import noxfile

    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    skipped = configuration.replace(f'      - {LINUX_SYSTEM_DEPENDENCIES_COMMAND}\n', '', 1)

    with pytest.raises(ValueError, match=f'does not run {LINUX_SYSTEM_DEPENDENCIES_COMMAND}'):
        noxfile._linux_ci_job_packages(configuration=skipped)


def test_the_linux_package_reader_refuses_a_command_without_an_install_line():
    """An install command with no apt line names nothing to install: refused, not empty."""
    import noxfile

    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    no_line = configuration.replace('sudo apt-get install -y ', 'sudo apt-get install ', 1)

    with pytest.raises(ValueError, match='has no "sudo apt-get install -y" line'):
        noxfile._linux_ci_job_packages(configuration=no_line)


def apt_install_step_index(*, steps: list[Any]) -> int:
    """Return the index of the Linux job's system-package step.

    Returns:
        The index.

    """
    for index, step in enumerate(steps):
        if isinstance(step, dict) and step.get('run', {}).get('name') == APT_INSTALL_STEP_NAME:
            return index
    pytest.fail(f'test-python-3-15-linux has no "{APT_INSTALL_STEP_NAME}" step')


def apt_install_script() -> str:
    """Return the Linux job's system-package step's shell script.

    Returns:
        The script.

    """
    steps = linux_job_steps()
    script = steps[apt_install_step_index(steps=steps)]['run']['command']
    assert isinstance(script, str)
    return script


def apt_cache_steps(*, steps: list[Any], kind: str) -> list[tuple[int, dict]]:
    """Return the Linux job's restore_cache or save_cache steps for the apt cache.

    Returns:
        (index, the step's settings) for each one whose key starts with the apt prefix.

    """
    found = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or kind not in step:
            continue
        settings = step[kind]
        keys = settings.get('keys', [settings.get('key')])
        if any(str(key).startswith(APT_CACHE_KEY_PREFIX) for key in keys):
            found.append((index, settings))
    return found


def test_the_linux_job_restores_its_apt_cache_before_installing_and_saves_it_after():
    """An Ubuntu mirror outage (jobs 3822, 3827) cannot stop a job whose packages are cached.

    The owner, 2026-11-19 ("Yeah, 226"): cache apt's lists and the downloaded packages. One
    restore before the install and one save after it, under the same key.
    """
    steps = linux_job_steps()
    install = apt_install_step_index(steps=steps)
    restores = apt_cache_steps(steps=steps, kind='restore_cache')
    saves = apt_cache_steps(steps=steps, kind='save_cache')

    assert len(restores) == 1
    assert len(saves) == 1
    (restore_index, restore), (save_index, save) = restores[0], saves[0]
    assert restore_index < install < save_index
    assert restore['keys'][0] == save['key']


def test_the_apt_cache_key_turns_over_weekly_and_falls_back_to_the_last_one():
    """CircleCI never overwrites a key: a key that never changed would freeze the first lists.

    Once the mirror dropped a version those lists name, every run would install from the mirror
    and none could save fresher lists (glitchygames-43's review, 2026-11-19). The key ends with
    this ISO week's checksum, written by a step before the restore; the restore falls back to
    the key without it, so a new week starts from last week's cache, and its run saves anew.
    """
    steps = linux_job_steps()
    ((restore_index, restore),) = apt_cache_steps(steps=steps, kind='restore_cache')
    ((_, save),) = apt_cache_steps(steps=steps, kind='save_cache')
    week_file = APT_CACHE_WEEK_FILE
    week_steps = [
        index
        for index, step in enumerate(steps)
        if isinstance(step, dict)
        and f'date +%G-%V > {week_file}' in str(step.get('run', {}).get('command', ''))
    ]

    assert len(week_steps) == 1
    assert week_steps[0] < restore_index
    assert save['key'].endswith(f'-{{{{ checksum "{week_file}" }}}}')
    (current, fallback) = restore['keys']
    assert current == save['key']
    assert fallback != current
    assert current.startswith(fallback)
    assert fallback.endswith('-')


def test_the_apt_cache_key_holds_the_image_the_arch_and_every_installed_package():
    """Changing the packages, the image or the machine's architecture makes a new cache."""
    import noxfile

    steps = linux_job_steps()
    ((_, save),) = apt_cache_steps(steps=steps, kind='save_cache')
    key = save['key']
    packages = noxfile._linux_ci_job_packages(
        configuration=CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    )

    assert '<< pipeline.parameters.PYTHON_VERSION >>' in key
    assert '{{ arch }}' in key
    assert [package for package in packages if package not in key] == []


def test_apt_retries_and_keeps_its_lists_and_packages_in_the_cached_directory():
    """Apt retries a flaky mirror and keeps what the cache saves where the cache saves it."""
    steps = linux_job_steps()
    ((_, save),) = apt_cache_steps(steps=steps, kind='save_cache')
    (cached_directory,) = save['paths']
    script = apt_install_script()
    home_directory = cached_directory.replace('~', '$HOME', 1)

    assert re.search(r'Acquire::Retries \\?"[1-9]\d*\\?"', script)
    assert f'Dir::State::Lists \\"{home_directory}/lists\\"' in script
    assert f'Dir::Cache::Archives \\"{home_directory}/archives\\"' in script
    assert 'Keep-Downloaded-Packages \\"true\\"' in script


def test_the_linux_job_has_exactly_one_install_line():
    """Noxfile's test-linux-ci and these tests read the packages from that one line."""
    script = apt_install_script()

    assert len(re.findall(r'^\s*sudo apt-get install -y \S', script, flags=re.MULTILINE)) == 1


class AptScriptRun(BaseModel):
    """One run of the Linux job's system-package step with stand-ins (run_apt_install_script)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    status: int
    # Each apt-get call's arguments, in order
    calls: tuple[str, ...]
    # Each wait the script slept, in seconds, in order
    sleeps: tuple[float, ...]
    # Each time limit a command ran under (timeout's seconds), in order
    timeouts: tuple[float, ...]
    output: str

    @property
    def commands(self) -> list[str]:
        """Each apt-get call's command (install, update, autoclean), in order."""
        return [call.split()[0] for call in self.calls]


def run_apt_install_script(
    *,
    tmp_path: Path,
    cache_hit: bool,
    mirror_up: bool,
    failed_updates: int = 0,
) -> AptScriptRun:
    """Run the step's script with stand-ins for sudo, apt-get and sleep.

    The stand-in apt-get installs when the cache was restored (cache_hit) or after an update
    that reached the mirror; an install with neither fails, as apt-get does with no lists
    ("Unable to locate package", exit 100). Its update reaches the mirror when mirror_up, after
    the first failed_updates attempts fail. A failed update exits 100 only when given
    ``APT::Update::Error-Mode=any``, as apt 3.2 on the job's image does; without it apt exits 0
    after a failed fetch. sudo runs its command as this user, except that ``tee`` writes into
    tmp_path instead of /etc: every argument under /etc/ is taken under tmp_path, where the
    image's Ubuntu sources file (UBUNTU_SOURCES, amd64's, as CircleCI's machines are) is
    written first. sleep records its seconds and returns at once; timeout records its seconds
    and runs its command.

    Returns:
        AptScriptRun: The script's status, apt's calls, the waits and the output.

    """
    stand_ins = tmp_path / 'bin'
    stand_ins.mkdir()
    calls = tmp_path / 'apt-calls.txt'
    sleeps = tmp_path / 'sleeps.txt'
    timeouts = tmp_path / 'timeouts.txt'
    image_sources = tmp_path / 'etc' / 'apt' / 'sources.list.d' / 'ubuntu.sources'
    image_sources.parent.mkdir(parents=True)
    image_sources.write_text(UBUNTU_SOURCES, encoding='utf-8')
    (stand_ins / 'sudo').write_text(
        '#!/bin/bash\n'
        'arguments=()\n'
        'for argument in "$@"; do\n'
        '  case "$argument" in\n'
        '    /etc/*) argument="$STAND_IN_ROOT$argument"; mkdir -p "$(dirname "$argument")" ;;\n'
        '  esac\n'
        '  arguments+=("$argument")\n'
        'done\n'
        'exec "${arguments[@]}"\n',
        encoding='utf-8',
    )
    (stand_ins / 'timeout').write_text(
        '#!/bin/bash\necho "$1" >> "$TIMEOUTS"\nshift\nexec "$@"\n',
        encoding='utf-8',
    )
    (stand_ins / 'apt-get').write_text(
        '#!/bin/bash\n'
        'echo "$*" >> "$APT_CALLS"\n'
        'if [ "$1" = autoclean ]; then exit 0; fi\n'
        'if [ "$1" = update ]; then\n'
        '  attempts_file="$STAND_IN_ROOT/update-attempts"\n'
        '  attempt=$(( $(cat "$attempts_file" 2>/dev/null || echo 0) + 1 ))\n'
        '  echo "$attempt" > "$attempts_file"\n'
        '  if [ "$MIRROR_UP" = 1 ] && [ "$attempt" -gt "$FAILED_UPDATES" ]; then\n'
        '    touch "$STAND_IN_ROOT/updated"; exit 0\n'
        '  fi\n'
        '  echo "E: Failed to fetch http://archive.ubuntu.com/ubuntu/dists/resolute/InRelease"'
        ' >&2\n'
        '  case "$*" in *APT::Update::Error-Mode=any*) exit 100 ;; esac\n'
        '  exit 0\n'
        'fi\n'
        '[ "$CACHE_HIT" = 1 ] || [ -e "$STAND_IN_ROOT/updated" ] || exit 100\n',
        encoding='utf-8',
    )
    (stand_ins / 'sleep').write_text(
        '#!/bin/bash\necho "$1" >> "$SLEEPS"\n',
        encoding='utf-8',
    )
    for stand_in in stand_ins.iterdir():
        stand_in.chmod(0o755)
    home = tmp_path / 'home'
    home.mkdir()
    result = run_command(
        command=['bash', '-c', apt_install_script()],
        environment={
            # /usr/sbin and /sbin: chown is there on macOS
            'PATH': f'{stand_ins}:/usr/bin:/bin:/usr/sbin:/sbin',
            'HOME': str(home),
            'STAND_IN_ROOT': str(tmp_path),
            'APT_CALLS': str(calls),
            'SLEEPS': str(sleeps),
            'TIMEOUTS': str(timeouts),
            'CACHE_HIT': '1' if cache_hit else '0',
            'MIRROR_UP': '1' if mirror_up else '0',
            'FAILED_UPDATES': str(failed_updates),
        },
        timeout_seconds=60,
        capture_output=OutputCapture.TOGETHER,
    )
    return AptScriptRun(
        status=result.returncode,
        calls=tuple(calls.read_text(encoding='utf-8').splitlines()) if calls.exists() else (),
        sleeps=tuple(float(line) for line in sleeps.read_text(encoding='utf-8').split())
        if sleeps.exists()
        else (),
        timeouts=tuple(float(line) for line in timeouts.read_text(encoding='utf-8').split())
        if timeouts.exists()
        else (),
        output=result.stdout or '',
    )


apt_script_needs_bash = pytest.mark.skipif(
    sys.platform == 'win32' or shutil.which('bash') is None,
    reason="the Linux job's script is bash; its stand-ins are bash scripts",
)


@apt_script_needs_bash
def test_every_run_first_refreshes_from_the_mirror_and_prunes_before_the_save(tmp_path):
    """Each run updates first, so its install takes our packages' newest versions, then prunes.

    The owner, 2026-11-19: "Make the update/upgrade non-fatal if it fails", "But attempt it
    every run", "just do it with the packages we care about": the install line upgrades an
    installed package to the fresh lists' version, so no apt-get upgrade touches the image's
    others. autoclean drops the packages the fresh lists no longer name, before the save.
    """
    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=True, mirror_up=True)

    assert (run.status, run.commands) == (0, ['update', 'install', 'autoclean'])


@apt_script_needs_bash
def test_a_failed_refresh_installs_from_the_cache(tmp_path):
    """The mirror down: the first update fails, is reported, and the cache installs anyway."""
    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=True, mirror_up=False)

    assert (run.status, run.commands) == (0, ['update', 'install'])
    assert 'Refreshing from the mirror failed' in run.output


@apt_script_needs_bash
def test_the_first_refresh_gives_up_within_a_minute_and_never_retries(tmp_path):
    """An outage costs a job at most a minute before the cache installs (the owner, 2026-11-19).

    The first update runs under a time limit with apt's retries off: in the outage of
    2026-11-19 one update kept trying for 7+ minutes.
    """
    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=True, mirror_up=False)

    first_update = next(call for call in run.calls if call.startswith('update'))
    assert 'Acquire::Retries=0' in first_update
    assert len(run.timeouts) == 1
    assert run.timeouts[0] <= 60


@apt_script_needs_bash
def test_apt_reads_only_the_main_component_of_ubuntus_own_sources(tmp_path):
    """Our packages are all in Ubuntu's main: apt fetches nothing else (about 4 MB, not 27).

    The image's Docker, git PPA and git-lfs sources and Ubuntu's other components are left
    out, so neither their outages nor their size reach the step. The main-only file keeps
    each source's URIs, suites and key, so amd64's and arm64's mirrors both work.
    """
    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=True, mirror_up=True)
    settings = (tmp_path / APT_SETTINGS_PATH).read_text(encoding='utf-8')
    main_sources = (tmp_path / APT_MAIN_SOURCES_PATH).read_text(encoding='utf-8')

    assert run.status == 0
    assert f'Dir::Etc::SourceList "/{APT_MAIN_SOURCES_PATH}";' in settings
    assert re.search(r'Dir::Etc::SourceParts "/nonexistent[^"]*";', settings)
    assert main_sources == UBUNTU_SOURCES.replace(
        'Components: main universe restricted multiverse', 'Components: main'
    )


@apt_script_needs_bash
def test_a_failed_cached_install_updates_from_the_mirror_and_installs_again(tmp_path):
    """No cache (a new key) and the mirror up: the first refresh fetches the lists to install."""
    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=False, mirror_up=True)

    assert (run.status, run.commands) == (0, ['update', 'install', 'autoclean'])


@apt_script_needs_bash
def test_no_cache_and_no_mirror_fails_the_step_after_its_last_update(tmp_path):
    """With nothing cached and the mirror down, every update fails, then the step does.

    It never installs from lists it could not fetch, and it says it gave up.
    """
    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=False, mirror_up=False)

    assert run.status != 0
    assert run.commands == ['update', 'install'] + ['update'] * APT_UPDATE_ATTEMPTS
    assert 'giving up' in run.output


@apt_script_needs_bash
def test_the_fallback_outlasts_a_few_failed_updates(tmp_path):
    """The fallback's mirror answering on its third try: the job goes on.

    Job 3840 died on one HTTP 520. The run's first refresh failed too, so its cache could not
    install.
    """
    run = run_apt_install_script(
        tmp_path=tmp_path, cache_hit=False, mirror_up=True, failed_updates=3
    )

    assert run.status == 0
    assert run.commands == [
        'update',
        'install',
        'update',
        'update',
        'update',
        'install',
        'autoclean',
    ]
    assert len(run.sleeps) == 2
    assert run.output.count('apt-get update failed') == 2


@apt_script_needs_bash
def test_every_update_fails_on_a_failed_fetch(tmp_path):
    """apt-get update exits 0 after a failed fetch unless told otherwise: each update says so."""
    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=False, mirror_up=False)

    updates = [call for call in run.calls if call.startswith('update')]
    assert updates
    assert all('APT::Update::Error-Mode=any' in update for update in updates)


@apt_script_needs_bash
def test_the_update_waits_grow_and_stay_under_the_no_output_limit(tmp_path):
    """The waits outlast a 7-minute outage (2026-11-19) yet stay under the step's limit."""
    steps = linux_job_steps()
    install_step = steps[apt_install_step_index(steps=steps)]['run']
    limit_seconds = CIRCLECI_DEFAULT_NO_OUTPUT_SECONDS
    assert 'no_output_timeout' not in install_step

    run = run_apt_install_script(tmp_path=tmp_path, cache_hit=False, mirror_up=False)

    assert len(run.sleeps) == APT_UPDATE_ATTEMPTS - 1
    assert list(run.sleeps) == sorted(run.sleeps)
    assert sum(run.sleeps) > 7 * 60
    assert sum(run.sleeps) < limit_seconds


def test_the_install_line_is_the_one_noxfile_reads():
    """The retry leaves the install line as noxfile's test-linux-ci and these tests read it."""
    import noxfile

    assert noxfile._linux_ci_job_packages(
        configuration=CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    ) == [
        'fontconfig',
        'libudev-dev',
        'libusb-1.0-0-dev',
        'pkg-config',
        'iproute2',
        'lsof',
        'rsync',
    ]


def test_every_linux_job_installs_the_linux_jobs_system_packages():
    """Every Linux test job installs through the one shared command, so a new one can't drift.

    Since CI runs 3.15 only (2026-11-19) the Linux job is the only Linux test job: the test
    guards a second Linux test job added later (another Python, another image). The Linux job
    must be one of the test jobs it finds, so it never passes on an empty list.
    """
    import noxfile

    linux_jobs = jobs_that_run_tests(platform_marker=LINUX_IMAGE_MARKER)

    assert noxfile._CIRCLECI_LINUX_JOB in linux_jobs
    for name, job in linux_jobs.items():
        assert f'      - {LINUX_SYSTEM_DEPENDENCIES_COMMAND}\n' in job, name
        assert 'apt-get install' not in job, name


def test_the_windows_job_runs_a_test_worker_on_every_cpu():
    """Windows medium (4 CPUs, 16 GB) runs 4 xdist workers, not CI's half-the-CPUs default.

    The owner, 2026-11-23: noxfile.py's half-CPU rule in CI (#71, "to avoid resource
    exhaustion", from when the count was the host's CPUs) gave each Windows machine 2 workers.
    The job asks for 4 itself, leaving the rule as it is for every other job; a commit of its
    own, so it can be dropped alone if 4 workers prove flaky.
    """
    job = circleci_job_definition(name='test-python-3-15-windows')

    assert '      name: win/default\n      size: medium\n' in job
    assert '      PYTEST_WORKERS: "4"\n' in job


# Each split test job's machines (parallelism): Linux 6 (the owner, 2026-11-23), Windows 3
MACHINES_PER_TEST_JOB = {'linux': 6, 'windows': 3}


@pytest.mark.parametrize(
    ('platform_marker', 'platform', 'save_command', 'combine_job'),
    [
        (LINUX_IMAGE_MARKER, 'linux', 'save-coverage-share-posix', 'coverage-combine-linux'),
        (
            WINDOWS_EXECUTOR_MARKER,
            'windows',
            'save-coverage-share-windows',
            'coverage-combine-windows',
        ),
    ],
    ids=['linux', 'windows'],
)
def test_every_linux_and_windows_test_job_is_split_and_its_coverage_combined(
    platform_marker, platform, save_command, combine_job
):
    """Each runs on its machines, saves each's coverage, and one combine job applies the rule.

    The owner, 2026-11-18 (one Python ran past the one-hour limit on Linux, jobs 3705, 3707):
    "yes" to two machines a job, and "Do it for windows too"; 2026-11-20: "split Linux, Windows
    by 3 instead of 2"; 2026-11-23: Linux on 6 (Docker costs the same per CPU, so about the same
    credits). tests/circleci_test_split.py picks each machine's share; the combine job holds the
    shares together to 100%.
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    workflow = configuration[configuration.index('\nworkflows:\n') :]
    jobs = jobs_that_run_tests(platform_marker=platform_marker)

    assert set(jobs) == {f'test-python-3-15-{platform}'}
    assert set(jobs) <= set(workflow_jobs())
    for name, job in jobs.items():
        session = re.search(r'session: (?P<session>test-[0-9.]+)\n', job)
        assert session is not None, name
        share = f'{platform}-{session["session"]}'
        assert f'    parallelism: {MACHINES_PER_TEST_JOB[platform]}\n' in job, name
        assert '      GLITCHYGAMES_TEST_SPLIT: "circleci"\n' in job, name
        assert f'      - {save_command}:\n          share: {share}\n' in job, name
        # Saved after the tests ran, so the data is the run's
        assert job.index(f'      - {save_command}:') > job.index('session: test-'), name
        # One combine job for the share, after this job
        python = session['session'].removeprefix('test-')
        combine = (
            f'      - {combine_job}:\n'
            f'          name: {combine_job}-{session["session"].replace(".", "-")}\n'
            f'          share: {share}\n'
            f'          pythons: {PYTHON_PARAMETERS[python]}\n'
            f'          session: coverage-combine-{python}\n'
            f'          requires:\n'
            f'            - {name}\n'
        )
        assert workflow.count(combine) == 1, name
        assert workflow.count(f'          share: {share}\n') == 1, name


# Each Python's pipeline parameter, as a job's install step names it
PYTHON_PARAMETERS = {
    '3.15': '<< pipeline.parameters.PYTHON_VERSION >>',
}
# The Linux and Windows test jobs, each one Python's
ONE_PYTHON_JOBS = {
    'test-python-3-15-linux': '3.15',
    'test-python-3-15-windows': '3.15',
}


def nox_sessions_of(job: str) -> set[str]:
    """Return the nox sessions a job's steps run: its test sessions, timer report and builds.

    Returns:
        The sessions' names.

    """
    sessions = set(re.findall(r'session: (test-[0-9.]+)\n', job))
    if '- nox-timer-report' in job or 'nox -s timer-report' in job:
        sessions.add('timer-report')
    if re.search(r'^      - nox-build(-windows)?$', job, flags=re.MULTILINE):
        sessions.add('build')
    return sessions


@pytest.mark.parametrize(('name', 'python'), ONE_PYTHON_JOBS.items(), ids=list(ONE_PYTHON_JOBS))
def test_a_one_python_job_installs_and_runs_only_its_python(name, python):
    """A 3.15 job's nox runs only 3.15, and a 3.14 job's only 3.14, as each installs only it.

    The owner, 2026-11-18: "Make sure we're only targeting 3.15 with nox in the 3.15 jobs", "Same
    with the commented out 3.14 blocks". The build is 3.15's, so it is in the 3.15 jobs.
    """
    import noxfile

    job = circleci_job_texts()[name]
    pythons_of_session = {
        'timer-report': noxfile.timer_report.python,
        'build': noxfile.build_all.python,
        **{f'test-{version}': [version] for version in PYTHON_PARAMETERS},
    }

    assert re.findall(r'          pythons: (.+)\n', job) == [PYTHON_PARAMETERS[python]]
    sessions = nox_sessions_of(job)
    assert f'test-{python}' in sessions
    assert ('build' in sessions) == (python == '3.15'), name
    for session in sessions:
        assert pythons_of_session[session] == [python], (name, session)


def build_step_command(*, command_name: str) -> str:
    """Return the script of a CircleCI build command's build step.

    Returns:
        The step's ``command`` text.
    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    steps = configuration['commands'][command_name]['steps']
    return next(step['run']['command'] for step in steps if 'run' in step)


# (CIRCLE_NODE_INDEX, CIRCLE_NODE_TOTAL) and whether that machine builds: an unsplit job (the
# macOS job) on its only machine, a split job (Linux, Windows) on its last, never twice
BUILD_MACHINE_LAYOUTS = [
    pytest.param(None, None, True, id='no-split-variables'),
    pytest.param('0', '1', True, id='unsplit'),
    pytest.param('0', '2', False, id='split-first-machine'),
    pytest.param('1', '2', True, id='split-last-machine'),
]


def run_build_step(
    *,
    interpreter: list[str],
    script: str,
    node_index: str | None,
    node_total: str | None,
    home: Path,
) -> str:
    """Run a build step's script with ``nox -s build`` replaced by a marker, as one machine.

    Returns:
        What it printed.
    """
    environment = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'USERPROFILE': str(home)}
    if node_index is not None and node_total is not None:
        environment |= {'CIRCLE_NODE_INDEX': node_index, 'CIRCLE_NODE_TOTAL': node_total}
    completed = run_command(
        command=[*interpreter, script.replace('nox -s build', 'echo BUILDING')],
        environment=environment,
        timeout_seconds=60,
        capture_output=OutputCapture.TOGETHER,
    )
    assert completed.returncode == 0, completed.stdout
    return completed.stdout


@pytest.mark.parametrize(('node_index', 'node_total', 'builds'), BUILD_MACHINE_LAYOUTS)
def test_a_job_builds_on_its_last_machine_only(tmp_path, node_index, node_total, builds):
    """The Linux and macOS build step: machine 1 of a split job, the only machine of the rest.

    The owner, 2026-11-19: "move building the binary and wheel over to machine 1 for windows and
    linux to help balance the build time out" (machine 0 also ran the build after its share of
    the tests: 53 of the Linux job's 60 minutes on 66df986e). The last machine, not machine 1:
    the macOS job is not split, and "machine 1" would never build there.
    """
    printed = run_build_step(
        interpreter=['bash', '-c'],
        script=build_step_command(command_name='nox-build'),
        node_index=node_index,
        node_total=node_total,
        home=tmp_path,
    )

    assert ('BUILDING' in printed) is builds


@pytest.mark.skipif(
    shutil.which('pwsh') is None and shutil.which('powershell') is None,
    reason='PowerShell is not installed here (the Windows job and macOS with pwsh run it)',
)
@pytest.mark.parametrize(('node_index', 'node_total', 'builds'), BUILD_MACHINE_LAYOUTS)
def test_a_windows_job_builds_on_its_last_machine_only(tmp_path, node_index, node_total, builds):
    """The Windows build step, run by PowerShell: as the Linux one (machine 1 of a split job)."""
    powershell = shutil.which('pwsh') or shutil.which('powershell')
    assert powershell is not None
    printed = run_build_step(
        interpreter=[powershell, '-NoProfile', '-NonInteractive', '-Command'],
        script=build_step_command(command_name='nox-build-windows'),
        node_index=node_index,
        node_total=node_total,
        home=tmp_path,
    )

    assert ('BUILDING' in printed) is builds


def test_the_builds_are_on_3_15_once_an_os():
    """Build and build-binary run on 3.15; each OS builds in one running job, on one machine.

    The owner, 2026-11-18: "Switch the builds over to 3.15". A split job runs every step on each
    machine, so its build runs on one machine only (its last:
    ``test_a_job_builds_on_its_last_machine_only``).
    """
    import noxfile

    assert noxfile.PINNED_PYTHONS == ['3.15']
    assert noxfile.build_all.python == noxfile.build_binary.python == ['3.15']
    jobs = circleci_job_texts()
    building = {
        name
        for name in workflow_jobs()
        if re.search(r'^      - nox-build(-windows)?$', jobs[name], flags=re.MULTILINE)
    }
    assert building == {
        'test-python-3-15-macos',
        'test-python-3-15-linux',
        'test-python-3-15-windows',
    }
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    for command in ('nox-build', 'nox-build-windows'):
        steps = configuration.split(f'\n  {command}:\n', 1)[1].split('\n\n', 1)[0]
        assert 'CIRCLE_NODE_INDEX' in steps, command
        assert steps.index('CIRCLE_NODE_INDEX') < steps.index('nox -s build'), command


def test_a_coverage_combine_session_runs_on_each_test_python():
    """coverage-combine-3.14 and -3.15: a split job's data is combined on its own Python."""
    import noxfile

    assert noxfile.coverage_combine.python == list(noxfile.TEST_PYTHONS)


def test_every_session_but_the_tests_is_pinned_to_3_15():
    """Only the test and coverage-combine sessions are one a Python; every other is 3.15's.

    The owner, 2026-11-18: "pin 3.15", "Also upgrade deploy-docs to 3.15". The macOS job and
    deploy-docs, which run those sessions, install 3.15 alone.
    """
    import noxfile

    pinned = {
        name: session.python
        for name, session in vars(noxfile).items()
        if callable(session) and isinstance(getattr(session, 'python', None), list)
    }
    assert pinned, 'no nox session found'
    for name, python in pinned.items():
        expected = (
            list(noxfile.TEST_PYTHONS)
            if getattr(noxfile, name).__name__ in {'test', 'coverage_combine'}
            else noxfile.PINNED_PYTHONS
        )
        assert python == expected, name
    jobs = circleci_job_texts()
    for job in ('test-python-3-15-macos', 'deploy-docs', CHECKS_JOB):
        assert re.findall(r'          pythons: (.+)\n', jobs[job]) == [PYTHON_PARAMETERS['3.15']], (
            job
        )


def test_a_split_share_turns_off_the_coverage_rule_and_names_test_files():
    """Set: its 100% rule off (applied combined) and file names in JUnit (CircleCI's timings)."""
    import noxfile

    arguments = noxfile.split_share_pytest_arguments(
        environment={'GLITCHYGAMES_TEST_SPLIT': 'circleci'}
    )

    assert arguments == ['--cov-fail-under=0', '-o', 'junit_family=xunit1']


def test_an_unsplit_run_adds_no_arguments():
    """Unset (macOS, a local run): pytest's own 100% rule and report stand."""
    import noxfile

    assert noxfile.split_share_pytest_arguments(environment={}) == []


# The test session's order switch, which CircleCI's test jobs set to "roll"
SUITE_ORDER_VARIABLE = 'GLITCHYGAMES_TEST_ORDER'


@pytest.fixture(autouse=True)
def suite_order_record_in_tmp_path(tmp_path, monkeypatch):
    """A test session run here writes its order record under tmp_path, not test-results/."""
    import noxfile

    record = tmp_path / 'test-results' / 'test-order.txt'
    monkeypatch.setattr(noxfile, 'SUITE_ORDER_RECORD', record)
    return record


@pytest.fixture(autouse=True)
def suite_runs_without_caffeinate(monkeypatch):
    """A session's commands are checked as given, on every platform: no caffeinate is found.

    On a Mac each suite run is wrapped in ``caffeinate -i -s`` (noxfile._run_awake), which would
    shift every command these tests read. The stay-awake tests point it at a stand-in.
    """
    import noxfile

    monkeypatch.setattr(noxfile, '_STAY_AWAKE_PROGRAM', 'caffeinate-is-not-found-in-these-tests')


def test_the_suite_order_is_fixed_unless_a_run_asks_for_another():
    """Unset or ``fixed``: the files' own order, nothing rolled, pytest-randomly left blocked."""
    import noxfile

    for environment in ({}, {SUITE_ORDER_VARIABLE: 'fixed'}):
        order = noxfile.choose_suite_order(environment=environment)

        assert order == noxfile.SuiteOrder(seed=None, rolled=False), environment
        assert noxfile.suite_order_pytest_arguments(order=order) == []


def test_a_rolled_order_flips_a_coin_then_draws_a_seed():
    """``roll``: a draw of two picks fixed (0) or shuffled (1); shuffled then draws its seed.

    The owner, 2026-11-20: "roll to decide if we're randomizing or not, and then also roll the
    seed if we are randomizing".
    """
    import noxfile

    for coin, expected_draws, expected in (
        ([0], [2], noxfile.SuiteOrder(seed=None, rolled=True)),
        (
            [1, 4242],
            [2, noxfile.RANDOM_ORDER_SEED_LIMIT],
            noxfile.SuiteOrder(seed=4242, rolled=True),
        ),
    ):
        results = iter(coin)
        draws: list[int] = []

        def draw(limit: int, results=results, draws=draws) -> int:
            draws.append(limit)
            return next(results)

        order = noxfile.choose_suite_order(environment={SUITE_ORDER_VARIABLE: 'roll'}, draw=draw)

        assert order == expected
        assert draws == expected_draws

    shuffled = noxfile.SuiteOrder(seed=4242, rolled=True)
    assert noxfile.suite_order_pytest_arguments(order=shuffled) == [
        '-p',
        'randomly',
        '--randomly-dont-reset-seed',
        '--randomly-seed=4242',
    ]


# A CircleCI machine's identity: its workflow's workspace (kept by a rerun from failed, which
# gets a new workflow ID), its job and its machine index
CIRCLECI_MACHINE = {
    SUITE_ORDER_VARIABLE: 'roll',
    'CIRCLE_WORKFLOW_WORKSPACE_ID': 'workspace-7f3a',
    'CIRCLE_WORKFLOW_ID': 'workspace-7f3a',
    'CIRCLE_JOB': 'test-python-3-15-linux',
    'CIRCLE_NODE_INDEX': '1',
}


def _refuse_to_draw(limit: int) -> int:
    message = f'drew below {limit}: a CircleCI roll comes from the workflow, not a draw'
    raise AssertionError(message)


def test_a_rerun_of_a_circleci_machine_rolls_what_its_first_run_rolled():
    """The roll is a function of the workspace, job and machine: a rerun gets the same order.

    The owner, 2026-11-20 ("Yes"): a rerun from failed keeps CIRCLE_WORKFLOW_WORKSPACE_ID (a
    community report, unverified until a real rerun shows it), so a shuffle-only failure comes
    back on rerun instead of vanishing.
    """
    import noxfile

    first_run = noxfile.choose_suite_order(environment=CIRCLECI_MACHINE, draw=_refuse_to_draw)
    rerun = noxfile.choose_suite_order(
        environment=CIRCLECI_MACHINE | {'CIRCLE_WORKFLOW_ID': 'rerun-90c1'},
        draw=_refuse_to_draw,
    )

    assert (first_run.seed, first_run.rolled) == (rerun.seed, rerun.rolled)
    assert first_run.rolled
    assert first_run.workspace == rerun.workspace == 'workspace-7f3a'
    assert not first_run.rerun
    assert rerun.rerun


def test_each_workflow_and_machine_rolls_its_own_order():
    """New workspaces (new pushes) come up both ways, seeds in range; machines roll apart."""
    import noxfile

    orders = [
        noxfile.choose_suite_order(
            environment=CIRCLECI_MACHINE
            | {'CIRCLE_WORKFLOW_WORKSPACE_ID': f'w{index}', 'CIRCLE_WORKFLOW_ID': f'w{index}'},
            draw=_refuse_to_draw,
        )
        for index in range(200)
    ]
    seeds = [order.seed for order in orders if order.seed is not None]
    machines = {
        noxfile.choose_suite_order(
            environment=CIRCLECI_MACHINE | {'CIRCLE_NODE_INDEX': str(index)},
            draw=_refuse_to_draw,
        )
        for index in range(20)
    } | {
        noxfile.choose_suite_order(
            environment=CIRCLECI_MACHINE | {'CIRCLE_JOB': f'job-{index}'},
            draw=_refuse_to_draw,
        )
        for index in range(20)
    }

    assert 0 < len(seeds) < len(orders)
    assert len(set(seeds)) == len(seeds)
    assert all(0 <= seed < noxfile.RANDOM_ORDER_SEED_LIMIT for seed in seeds)
    assert len(machines) > 2


def test_without_a_circleci_workspace_a_roll_draws_at_random():
    """Unset or empty (a local run): the draw decides, and the order says so."""
    import noxfile

    for workspace in ({}, {'CIRCLE_WORKFLOW_WORKSPACE_ID': ''}):
        environment = {SUITE_ORDER_VARIABLE: 'roll', **workspace}
        order = noxfile.choose_suite_order(environment=environment, draw=lambda limit: 0)

        assert order == noxfile.SuiteOrder(seed=None, rolled=True, workspace=None, rerun=False)
        assert 'at random' in noxfile.describe_suite_order(order=order)


def test_the_order_says_whether_it_is_a_first_run_or_a_rerun():
    """The log line names the workspace and the kind of run, so a rerun's order can be trusted."""
    import noxfile

    first_run = noxfile.choose_suite_order(environment=CIRCLECI_MACHINE)
    rerun = noxfile.choose_suite_order(
        environment=CIRCLECI_MACHINE | {'CIRCLE_WORKFLOW_ID': 'rerun-90c1'}
    )

    assert 'workspace-7f3a' in noxfile.describe_suite_order(order=first_run)
    assert 'first run' in noxfile.describe_suite_order(order=first_run)
    assert 'rerun' in noxfile.describe_suite_order(order=rerun)
    assert 'same roll as its first run' in noxfile.describe_suite_order(order=rerun)


def test_rolling_comes_up_both_ways_with_seeds_in_range():
    """The real draw: over 200 rolls both outcomes appear (a miss is 2**-199), seeds in range."""
    import noxfile

    orders = [
        noxfile.choose_suite_order(environment={SUITE_ORDER_VARIABLE: 'roll'}) for _ in range(200)
    ]
    seeds = [order.seed for order in orders if order.seed is not None]

    assert all(order.rolled for order in orders)
    assert 0 < len(seeds) < len(orders)
    assert all(0 <= seed < noxfile.RANDOM_ORDER_SEED_LIMIT for seed in seeds)


def test_a_seed_replays_that_shuffled_order():
    """A number: that seed, nothing rolled (how a rolled CI run's order is replayed)."""
    import noxfile

    order = noxfile.choose_suite_order(environment={SUITE_ORDER_VARIABLE: '4242'})

    assert order == noxfile.SuiteOrder(seed=4242, rolled=False)


def test_an_unknown_suite_order_stops_the_run():
    """Anything else, or a seed outside pytest-randomly's range, stops rather than guess."""
    import noxfile

    for value in ('shuffle', 'Roll', '-1', str(noxfile.RANDOM_ORDER_SEED_LIMIT), ''):
        with pytest.raises(ValueError, match=SUITE_ORDER_VARIABLE):
            noxfile.choose_suite_order(environment={SUITE_ORDER_VARIABLE: value})


# The marker of a test that times real work against a tolerance (tests/harness.py registers it)
WALL_CLOCK_MARKER = 'wall_clock'


def option_value(command: Sequence[str], option: str) -> str:
    """Return the value after the last ``option`` in a command (pytest's last one wins).

    Returns:
        The value.

    """
    index = len(command) - 1 - list(reversed(command)).index(option)
    return command[index + 1]


@pytest.mark.parametrize('split', [False, True], ids=['one machine', 'a split machine'])
def test_the_test_session_runs_the_wall_clock_tests_alone_after_the_rest(monkeypatch, split):
    """Two pytest runs: every other test in parallel, then the wall_clock tests serially.

    #287's Windows job (5141) ran 4 workers on 4 CPUs, and a timer accuracy test lost its
    deadline to the other workers (19 ms against a 3 ms bound). The owner, 2026-11-23: keep the
    workers, and time real work alone. The second run appends to the first's coverage, so the
    100% rule (off on a split machine) is applied to both; it writes its own JUnit report, and a
    machine whose share holds no wall_clock test (pytest's exit 5) passes.
    """
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    monkeypatch.setenv('PYTEST_WORKERS', '4')
    if split:
        monkeypatch.setenv('GLITCHYGAMES_TEST_SPLIT', 'circleci')
    else:
        monkeypatch.delenv('GLITCHYGAMES_TEST_SPLIT', raising=False)
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    parallel, serial = [command for command in session.commands if command[0] == 'pytest']

    assert option_value(parallel, '-m') == f'not {WALL_CLOCK_MARKER}'
    assert option_value(parallel, '-n') == '4'
    assert '--cov-fail-under=0' in parallel
    assert option_value(serial, '-m') == WALL_CLOCK_MARKER
    assert option_value(serial, '-n') == '0'
    assert '--cov-append' in serial
    assert '--junitxml=test-results/junit-wall-clock.xml' in serial
    assert ('--cov-fail-under=0' in serial) == split
    assert session.options[serial]['success_codes'] == [0, 5]
    # Only the files that hold wall_clock tests are collected by the serial run, none by the other
    assert serial[-len(noxfile.WALL_CLOCK_TEST_FILES) :] == noxfile.WALL_CLOCK_TEST_FILES
    assert not [argument for argument in parallel if argument.endswith('.py')]
    # Both runs take the same order and log level
    for argument in ('--log-cli-level=WARNING',):
        assert (argument in parallel) == (argument in serial)


def test_the_shuffled_pre_push_run_times_the_wall_clock_tests_alone_too():
    """test-random (the pre-push hook) splits the same way: every core, then one process."""
    import noxfile

    session = RecordingSession(posargs=['12345'])
    noxfile.test_random(session)
    parallel, serial = [command for command in session.commands if 'pytest' in command]

    assert option_value(parallel, '-m') == f'not {WALL_CLOCK_MARKER}'
    assert option_value(parallel, '-n') == 'auto'
    assert option_value(serial, '-m') == WALL_CLOCK_MARKER
    assert option_value(serial, '-n') == '0'
    assert '--randomly-seed=12345' in serial
    assert serial[-len(noxfile.WALL_CLOCK_TEST_FILES) :] == noxfile.WALL_CLOCK_TEST_FILES
    assert not [argument for argument in parallel if argument.endswith('.py')]
    assert session.options[serial]['success_codes'] == [0, 5]


def test_the_wall_clock_file_list_is_every_test_file_that_uses_the_marker():
    """noxfile.WALL_CLOCK_TEST_FILES is exactly the test files that use the wall_clock marker.

    The serial run collects only these files, so a test marked in a file missing from the list
    would silently never run, in either run. A marker applied some way the text does not show
    (a conftest adding it to items) is not detected: name it here by hand if one appears.
    """
    import noxfile

    marker_use = re.compile(rf'pytest\.mark\.{WALL_CLOCK_MARKER}\b')
    test_files = sorted(
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in [
            *(PROJECT_ROOT / 'tests').rglob('test_*.py'),
            *(PROJECT_ROOT / 'src').glob('*/*/tests/**/test_*.py'),
        ]
    )
    users = [
        path
        for path in test_files
        if marker_use.search((PROJECT_ROOT / path).read_text(encoding='utf-8'))
    ]

    assert users, 'no test file uses the wall_clock marker: the detection is stale'
    assert list(noxfile.WALL_CLOCK_TEST_FILES) == users


def test_the_test_session_prints_its_order_and_passes_it_to_pytest(monkeypatch):
    """The order is logged before pytest runs, shuffled or fixed, and a shuffle reaches pytest."""
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    monkeypatch.setenv(SUITE_ORDER_VARIABLE, '4242')
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    # Both runs (the parallel one and the wall_clock tests' serial one) take the order
    pytest_runs = [command for command in session.commands if command[0] == 'pytest']

    assert len(pytest_runs) == 2
    for pytest_run in pytest_runs:
        assert '--randomly-seed=4242' in pytest_run
        assert pytest_run[pytest_run.index('randomly') - 1] == '-p'
    assert [log for log in session.logs if 'Test order: shuffled, seed 4242' in log]

    monkeypatch.delenv(SUITE_ORDER_VARIABLE)
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    pytest_runs = [command for command in session.commands if command[0] == 'pytest']

    assert len(pytest_runs) == 2
    for pytest_run in pytest_runs:
        assert not [argument for argument in pytest_run if 'randomly' in argument]
    assert [log for log in session.logs if log.startswith('Test order: fixed')]


def test_the_test_session_writes_its_order_for_the_jobs_artifacts(
    monkeypatch, suite_order_record_in_tmp_path
):
    """test-results/test-order.txt holds the order, seed, workspace and kind of run, before pytest.

    CircleCI uploads test-results/ with ``when: always``, so a failed job's roll is a file beside
    its test-split-junit.txt.
    """
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    for name, value in (CIRCLECI_MACHINE | {'CIRCLE_WORKFLOW_ID': 'rerun-90c1'}).items():
        monkeypatch.setenv(name, value)
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    order = noxfile.choose_suite_order(environment=CIRCLECI_MACHINE)
    record = suite_order_record_in_tmp_path.read_text(encoding='utf-8').splitlines()

    assert record[0] == noxfile.describe_suite_order(
        order=noxfile.choose_suite_order(
            environment=CIRCLECI_MACHINE | {'CIRCLE_WORKFLOW_ID': 'rerun-90c1'}
        )
    )
    assert f'order={"fixed" if order.seed is None else "shuffled"}' in record
    assert f'seed={"" if order.seed is None else order.seed}' in record
    assert 'workspace=workspace-7f3a' in record
    assert 'rerun=yes' in record


def test_a_shuffled_orders_replay_names_the_split_machines_record_of_files_and_tests():
    """A split machine shuffled only its share: the replay names its record's kept lines.

    The record is the one the main run writes (tests/circleci_test_split.py's
    ``split_record_path``), and its kept entries are files and dealt tests
    (tests/test_circleci_test_split.py replays an order from them).
    """
    import noxfile

    from tests.circleci_split_records import KEPT_MARK
    from tests.circleci_test_split import split_record_path

    description = noxfile.describe_suite_order(order=noxfile.SuiteOrder(seed=4242, rolled=False))

    assert split_record_path(junit_report='test-results/junit.xml').as_posix() in description
    assert f'the lines starting "{KEPT_MARK.strip()}"' in description
    assert 'name those files and tests to replay its order' in description


def test_a_failed_test_session_restates_its_order_and_how_to_replay_it(monkeypatch):
    """After a failure (the log's start is 26,000 tests back) the order and replay come again."""
    import noxfile
    from nox.command import CommandFailed

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    monkeypatch.setenv(SUITE_ORDER_VARIABLE, '4242')
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    record = session.run

    def run(*command: str, **options: object) -> str | None:
        if command[0] == 'pytest':
            reason = 'pytest failed'
            raise CommandFailed(reason)
        return record(*command, **options)

    monkeypatch.setattr(session, 'run', run)

    with pytest.raises(RuntimeError) as failure:
        noxfile.test(session)

    message = str(failure.value)
    assert 'Test order: shuffled, seed 4242' in message
    assert f'{SUITE_ORDER_VARIABLE}=4242' in message


def test_every_ci_test_job_rolls_its_suite_order():
    """Each job that runs the suite sets ``roll``, so each machine flips its own coin."""
    jobs = {name: job for name, job in circleci_job_texts().items() if 'session: test-3.15' in job}

    assert set(jobs) == {
        'test-python-3-15-macos',
        'test-python-3-15-linux',
        'test-python-3-15-windows',
        'build-and-test-raspberry-pi-4-4gb-ubuntu',
    }
    for name, job in jobs.items():
        assert f'      {SUITE_ORDER_VARIABLE}: "roll"\n' in job, name


def test_the_combine_session_audits_the_share_records_before_combining(monkeypatch):
    """Every test file and dealt test ran on exactly one machine, checked before the coverage.

    The audit (tests/circleci_split_records.py) reads the machines' share records the
    save-coverage-share-* step put beside their coverage data, with no pytest collection.
    """
    import noxfile

    monkeypatch.chdir(PROJECT_ROOT)
    session = RecordingSession(posargs=['coverage-data/linux-test-3.15'])

    noxfile.coverage_combine(session)

    assert session.commands[1:3] == [
        ('python', '-m', 'tests.circleci_split_records', 'coverage-data/linux-test-3.15'),
        ('coverage', 'combine', '--keep', 'coverage-data/linux-test-3.15'),
    ]
    assert session.commands[0][0] == 'install'


def test_the_combine_session_checks_the_measured_files_before_its_report(monkeypatch):
    """Only the repository's files were measured, checked before ``coverage html`` reads them.

    A test's planted module (its temp folder, on another machine) stopped #346's report with "No
    source for code"; the check names the file and says where to omit it
    (tests/coverage_measured_files.py).
    """
    import noxfile

    monkeypatch.chdir(PROJECT_ROOT)
    session = RecordingSession(posargs=['coverage-data/linux-test-3.15'])

    noxfile.coverage_combine(session)

    assert session.commands[2:5] == [
        ('coverage', 'combine', '--keep', 'coverage-data/linux-test-3.15'),
        ('python', '-m', 'tests.coverage_measured_files', '.coverage'),
        ('coverage', 'html'),
    ]


def test_the_test_session_checks_the_measured_files_after_both_runs(tmp_path, monkeypatch):
    """After the two pytest runs, the measured files are checked: a planted module fails locally.

    The local report reads the planted file where the test left it, so it passes; only this check
    stops it before CI's combine machine does.
    """
    import noxfile

    monkeypatch.chdir(tmp_path)
    (tmp_path / '.coverage').write_bytes(b'')
    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})

    noxfile.test(session)

    check = ('python', '-m', 'tests.coverage_measured_files', '.coverage')
    pytest_runs = [
        index for index, command in enumerate(session.commands) if command[0] == 'pytest'
    ]
    assert len(pytest_runs) == 2
    assert session.commands.index(check) > pytest_runs[-1]


@pytest.mark.parametrize(
    ('command', 'copy'),
    [
        (
            'save-coverage-share-posix',
            (
                'cp test-results/test-split-junit*.txt \\\n'
                '              "coverage-data/<< parameters.share >>/split-records/'
                'node-${CIRCLE_NODE_INDEX}/"\n'
            ),
        ),
        (
            'save-coverage-share-windows',
            '$records = "$share\\split-records\\node-$env:CIRCLE_NODE_INDEX"\n',
        ),
    ],
    ids=['posix', 'windows'],
)
def test_each_split_machine_keeps_its_share_records_beside_its_coverage(command, copy):
    """Both runs' records (test-split-junit*.txt) go to split-records/node-<index>/ in its share.

    Where the audit reads them: every name the test session's two runs give their records
    matches the step's pattern and the audit's.
    """
    import fnmatch

    import noxfile

    from tests.circleci_split_records import RECORD_PATTERN, RECORDS_DIRECTORY_NAME
    from tests.circleci_test_split import split_record_path

    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    steps = configuration.split(f'\n  {command}:\n', 1)[1].split('\n\n', 1)[0]
    addopts = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['tool'][
        'pytest'
    ]['ini_options']['addopts']
    reports = [
        argument.removeprefix('--junitxml=')
        for argument in (*shlex.split(addopts), *noxfile.WALL_CLOCK_SERIAL_PYTEST_ARGUMENTS)
        if argument.startswith('--junitxml=')
    ]
    records = [split_record_path(junit_report=report).name for report in reports]

    assert len(records) == 2
    assert copy in steps
    assert RECORDS_DIRECTORY_NAME == 'split-records'
    assert 'test-split-junit*.txt' in steps
    assert [name for name in records if fnmatch.fnmatch(name, 'test-split-junit*.txt')] == records
    assert [name for name in records if fnmatch.fnmatch(name, RECORD_PATTERN)] == records
    assert steps.index('split-records') < steps.index('persist_to_workspace')


def test_the_combine_session_installs_the_locked_coverage():
    """coverage-combine installs coverage at uv.lock's version, which the lock does pin."""
    import noxfile

    lock = (PROJECT_ROOT / 'uv.lock').read_text(encoding='utf-8')

    version = noxfile.locked_version(package='coverage', lock=lock)

    assert re.fullmatch(r'\d+\.\d+(\.\d+)?', version)


def test_a_package_the_lock_does_not_pin_is_refused():
    """A misspelled name is an error, never an unpinned install."""
    import noxfile

    with pytest.raises(ValueError, match="no package named 'coverge'"):
        noxfile.locked_version(
            package='coverge', lock='[[package]]\nname = "coverage"\nversion = "7.0"\n'
        )


def test_the_macos_job_is_not_split_and_holds_its_own_coverage():
    """The macOS job runs 3.15's suite whole, under the hour, with pytest's own 100% rule."""
    job = circleci_job_texts()['test-python-3-15-macos']

    assert 'parallelism:' not in job
    assert 'GLITCHYGAMES_TEST_SPLIT' not in job
    assert 'save-coverage-share' not in job


def test_random_order_is_off_unless_asked_for():
    """pytest-randomly is blocked in addopts: every ordinary run keeps the files' order.

    Only nox -s test-random and the test session's GLITCHYGAMES_TEST_ORDER (CircleCI's test
    jobs roll it) turn it back on.
    """
    pyproject = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    addopts = shlex.split(pyproject['tool']['pytest']['ini_options']['addopts'])

    assert '-p' in addopts
    assert addopts[addopts.index('-p') + 1] == 'no:randomly'


def test_every_run_logs_at_warning_so_passing_tests_build_no_debug_records():
    """The addopts' live-log level is WARNING, the one every nox and CI run already used.

    pytest lowers the root logger to the live-log level, so at DEBUG every engine debug call in
    a test built and formatted a record nobody read: in one inner-game replay test (Paddle Slap's
    rally beside the zombies' four kids) 136,000 records, about a fifth of the test's time. The
    shuffled pre-push run (test-random) passes the same level itself; a person who wants the
    debug lines asks for them (``--log-cli-level=DEBUG``, or ``PYTEST_LOG_CLI_LEVEL`` for
    nox -s test).
    """
    import noxfile

    pyproject = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    addopts = shlex.split(pyproject['tool']['pytest']['ini_options']['addopts'])
    session = RecordingSession(posargs=['12345'])
    noxfile.test_random(session)
    shuffled_runs = [command for command in session.commands if 'pytest' in command]

    assert [argument for argument in addopts if argument.startswith('--log-cli-level')] == [
        '--log-cli-level=WARNING'
    ]
    assert shuffled_runs
    for command in shuffled_runs:
        assert option_value_after_equals(command, '--log-cli-level') == 'WARNING'


def option_value_after_equals(command: Sequence[str], option: str) -> str:
    """Return the value of the last ``option=value`` in a command (pytest's last one wins).

    Returns:
        The value.

    """
    return [argument for argument in command if argument.startswith(f'{option}=')][-1].split(
        '=', 1
    )[1]


@pytest.mark.parametrize('ci', ['true', None], ids=['in CI', 'locally'])
def test_the_test_session_leaves_the_log_level_to_addopts_unless_asked(monkeypatch, ci):
    """The test session adds a live-log level only from PYTEST_LOG_CLI_LEVEL, in CI or not.

    CI once got WARNING here while addopts said DEBUG; addopts now says WARNING for every run,
    so the session adds nothing of its own, and the variable still re-runs a job with full logs.
    """
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    monkeypatch.delenv('GLITCHYGAMES_TEST_SPLIT', raising=False)
    monkeypatch.delenv('PYTEST_LOG_CLI_LEVEL', raising=False)
    if ci is None:
        monkeypatch.delenv('CI', raising=False)
    else:
        monkeypatch.setenv('CI', ci)
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    runs = [command for command in session.commands if command[0] == 'pytest']

    assert len(runs) == 2
    for command in runs:
        assert not [argument for argument in command if argument.startswith('--log-cli-level')]


def test_the_test_session_logs_at_the_asked_level_in_both_runs(monkeypatch):
    """PYTEST_LOG_CLI_LEVEL=DEBUG re-runs nox -s test with every debug line, in both its runs."""
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    monkeypatch.delenv('GLITCHYGAMES_TEST_SPLIT', raising=False)
    monkeypatch.setenv('PYTEST_LOG_CLI_LEVEL', 'DEBUG')
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    runs = [command for command in session.commands if command[0] == 'pytest']

    assert len(runs) == 2
    for command in runs:
        assert option_value_after_equals(command, '--log-cli-level') == 'DEBUG'


def test_every_run_with_workers_balances_them_by_work_stealing():
    """The addopts give xdist --dist worksteal, read by every run, and nothing chooses another.

    One definition: every pytest in the checkout reads addopts (nox's test and test-random
    sessions, compare-drivers, CircleCI's jobs through PYTEST_WORKERS, the native driver's child
    run), so a worker that runs out of tests takes queued ones from a busy worker. Under the
    default (--dist load) #287's Windows job (5210) left one worker 525 s of work at the end
    and another 7 s.
    """
    pyproject = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    addopts = shlex.split(pyproject['tool']['pytest']['ini_options']['addopts'])

    assert addopts[addopts.index('--dist') + 1] == 'worksteal'
    assert addopts.count('--dist') == 1
    for path in (PROJECT_ROOT / 'noxfile.py', CIRCLECI_CONFIG_PATH):
        text = path.read_text(encoding='utf-8')
        assert not re.search(r"--dist\b(?!path)|'--dist'|\bloadfile\b|\bloadscope\b", text), path


def test_work_stealing_is_accepted_by_a_run_without_workers(pytester):
    """-n 0 (CircleCI's Linux jobs, every wall_clock run) with addopts' --dist runs in process."""
    pytester.makepyfile(test_two='def test_one():\n    pass\n\ndef test_two():\n    pass\n')

    result = pytester.runpytest_inprocess('-p', 'no:randomly', '-n', '0', '--dist', 'worksteal')

    result.assert_outcomes(passed=2)


# How each shuffled run gets its Python: a throwaway environment from uv.lock, never the
# project's .venv, so the push tests every Python whichever one the .venv was synced on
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


def test_the_shuffled_run_reorders_only_on_the_dummy_drivers():
    """Nox -s test-random -- SEED: pytest-randomly back on, that seed, no reseeding, no coverage."""
    import noxfile

    session = RecordingSession(posargs=['12345'])
    noxfile.test_random(session)

    for command in [command for command in session.commands if 'pytest' in command]:
        python_at = len(SHUFFLED_RUN_ENVIRONMENT)
        assert command[:python_at] == SHUFFLED_RUN_ENVIRONMENT
        assert command[python_at + 1 : python_at + 5] == (
            'pytest',
            '-p',
            'randomly',
            '--randomly-dont-reset-seed',
        )
        assert '--randomly-seed=12345' in command
        assert '--no-cov' in command
        assert session.environments[command] == {
            'SDL_VIDEODRIVER': 'dummy',
            'SDL_AUDIODRIVER': 'dummy',
        }


def test_the_shuffled_run_tests_only_the_development_python():
    """One run, on 3.15, the development version: the newest of the Pythons the suite supports.

    The owner, 2026-11-18: "For the pre-commit checks only run python 3.15", "so that we can push
    more quickly. The pipeline can catch 3.14 breakage" (nox -s test and CircleCI still run both).
    """
    import noxfile

    session = RecordingSession(posargs=['12345'])
    noxfile.test_random(session)

    python_at = len(SHUFFLED_RUN_ENVIRONMENT)
    runs = [command for command in session.commands if 'pytest' in command]
    # The parallel run and the wall_clock tests' serial run, both on 3.15, as is the font cache
    # fill before them
    assert [command[python_at] for command in runs] == ['3.15', '3.15']
    assert {command[python_at] for command in session.commands} == {'3.15'}
    assert noxfile.TEST_PYTHONS[-1] == noxfile.SHUFFLED_RUN_PYTHON
    assert '--randomly-seed=12345' in runs[0]


def test_a_shuffled_run_picks_a_new_seed_each_time():
    """Without a seed given, each run draws one, in pytest-randomly's range."""
    import noxfile

    seeds = set()
    for _ in range(3):
        session = RecordingSession(posargs=[])
        noxfile.test_random(session)
        run_seeds = {
            argument.removeprefix('--randomly-seed=')
            for command in session.commands
            for argument in command
            if argument.startswith('--randomly-seed=')
        }
        (seed,) = run_seeds
        seeds.add(int(seed))

    assert all(0 <= seed < noxfile.RANDOM_ORDER_SEED_LIMIT for seed in seeds)
    assert len(seeds) > 1


def test_a_failed_shuffled_run_names_its_seed_and_how_to_replay_it(mocker):
    """The failure says which order failed and gives the one-process command that replays it."""
    import noxfile
    from nox.command import CommandFailed

    session = RecordingSession(posargs=['777'])
    mocker.patch.object(session, 'run', side_effect=CommandFailed('pytest failed'))

    with pytest.raises(RuntimeError) as failure:
        noxfile.test_random(session)

    message = str(failure.value)
    assert 'seed 777' in message
    assert 'Python 3.15' in message
    assert '--python 3.15 pytest' in message
    assert '--randomly-seed=777 -n 0' in message
    assert 'nox -s test-random -- 777' in message


# pre-commit's own run of a hook set in a throwaway repository: a minute is far more than it needs
PRE_COMMIT_TIMEOUT_SECONDS = 60.0
# The hook stages .pre-commit-config.yaml installs (default_install_hook_types): pre-push alone
# from when the owner stopped committing replay-ledger rows (2026-11-22), which was the commit
# stage, until the large-file check (the owner, 2026-12-10) brought the commit stage back
HOOK_STAGES = ('pre-commit', 'pre-push')
# The one hook that sees Markdown: the large-file check (pre-commit's check-added-large-files),
# added after plans/future-work.md grew to 247 MB (2026-12-06), at its pinned release
LARGE_FILES_HOOK_REPOSITORY = 'https://github.com/pre-commit/pre-commit-hooks'
LARGE_FILES_HOOK_RELEASE = 'v6.0.0'
LARGE_FILES_HOOK_NAME = 'check for added large files'


def run_project_hooks_on(*, tmp_path: Path, changed_paths: list[str], stage: str) -> dict[str, str]:
    """Run this project's hooks, as pre-commit decides, on a change to ``changed_paths``.

    The configuration is the project's own with each hook's command swapped for one that does
    nothing (a pygrep that never matches, which pre-commit runs in its own interpreter on every
    platform), so what is checked is pre-commit's choice of which hooks run. A hook from another
    repository (the large-file check) is made a local one with its own name, so nothing is cloned.

    Returns:
        Each hook's name with pre-commit's verdict for it ("Passed": it ran; "Skipped").

    """
    configuration = yaml.safe_load(
        (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    )
    for repository_entry in configuration['repos']:
        if repository_entry['repo'] == LARGE_FILES_HOOK_REPOSITORY:
            repository_entry['repo'] = 'local'
            del repository_entry['rev']
            for hook in repository_entry['hooks']:
                hook['name'] = LARGE_FILES_HOOK_NAME
                del hook['args']
        for hook in repository_entry['hooks']:
            hook['language'] = 'pygrep'
            hook['entry'] = 'a^'
    repository = tmp_path / 'repository'
    repository.mkdir()
    (repository / '.pre-commit-config.yaml').write_text(yaml.safe_dump(configuration))
    for changed_path in changed_paths:
        (repository / changed_path).parent.mkdir(parents=True, exist_ok=True)
        (repository / changed_path).write_text('changed\n', encoding='utf-8')
    git(repository=repository, arguments=['init', '--quiet'])
    git(repository=repository, arguments=['add', '.'])
    # Without the outer hook run's own controls: the suite runs inside the pre-push hook, and a
    # push's SKIP (or another PRE_COMMIT_ variable) would steer this pre-commit run too
    environment = {
        name: value
        for name, value in environment_without_git_variables().items()
        if name != 'SKIP' and not name.startswith('PRE_COMMIT_')
    } | {'PRE_COMMIT_HOME': str(tmp_path / 'pre-commit-home')}

    completed = run_command(
        command=[
            sys.executable,
            '-m',
            'pre_commit',
            'run',
            '--color',
            'never',
            '--hook-stage',
            stage,
            '--files',
            *changed_paths,
        ],
        environment=environment,
        timeout_seconds=PRE_COMMIT_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=repository,
    )

    assert completed.returncode == 0, completed.stdout
    hook_names = [
        hook.get('name', hook['id'])
        for repository_entry in configuration['repos']
        for hook in repository_entry['hooks']
        if stage in hook.get('stages', HOOK_STAGES)
    ]
    verdicts = {}
    for line in (completed.stdout or '').splitlines():
        for name in hook_names:
            if line.startswith(name):
                verdicts[name] = re.findall(r'(Passed|Skipped|Failed)$', line.rstrip())[0]
    assert sorted(verdicts) == sorted(hook_names), completed.stdout
    return verdicts


@pytest.mark.parametrize('stage', HOOK_STAGES)
def test_a_markdown_only_change_runs_no_hook_but_the_large_file_check(tmp_path, stage):
    """A commit or push that changes only Markdown files skips every check and measurement.

    The owner (2026-11-14): skip running checks if only markdown files change; "since we only
    have a markdown change, we don't need to run any code measurements or checks". Markdown
    anywhere: the root's (BUGS.md), the docs' and the plans'. CI still lints the docs and runs
    the suite on every pull request. The large-file check alone still runs (the owner,
    2026-12-10): the file it was added for was Markdown, plans/future-work.md at 247 MB.
    """
    verdicts = run_project_hooks_on(
        tmp_path=tmp_path,
        changed_paths=['BUGS.md', 'docs/architecture/sound.md', 'plans/a-plan.md'],
        stage=stage,
    )

    assert verdicts.pop(LARGE_FILES_HOOK_NAME) == 'Passed', verdicts
    assert set(verdicts.values()) <= {'Skipped'}, verdicts


@pytest.mark.parametrize('stage', HOOK_STAGES)
def test_any_other_change_runs_every_hook(tmp_path, stage):
    """One file that is not Markdown, beside Markdown, and every hook of the stage runs."""
    verdicts = run_project_hooks_on(
        tmp_path=tmp_path, changed_paths=['BUGS.md', 'src/module.py'], stage=stage
    )

    assert set(verdicts.values()) == {'Passed'}, verdicts


def test_the_outer_runs_skip_list_never_reaches_the_hooks_under_test(tmp_path, monkeypatch):
    """A push's own SKIP (SKIP=raspberry-pi-replay-metrics git push) leaves these tests' run alone.

    The suite runs inside the pre-push hook, so this process has the push's environment: once,
    the inner pre-commit took its SKIP and skipped the Pi hook, failing the test above in the
    gate only (2026-11-14). Here every hook's id is in SKIP, and every hook still runs.
    """
    configuration = yaml.safe_load(
        (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    )
    hook_ids = [
        hook['id']
        for repository_entry in configuration['repos']
        for hook in repository_entry['hooks']
    ]
    monkeypatch.setenv('SKIP', ','.join(hook_ids))

    verdicts = run_project_hooks_on(
        tmp_path=tmp_path, changed_paths=['src/module.py'], stage='pre-push'
    )

    assert set(verdicts.values()) == {'Passed'}, verdicts


def large_files_hook_repository() -> dict[str, Any]:
    """Return .pre-commit-config.yaml's entry for pre-commit's own hooks (the large-file check).

    Returns:
        The repository's entry.

    """
    configuration = yaml.safe_load(
        (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    )
    entries = [
        entry for entry in configuration['repos'] if entry['repo'] == LARGE_FILES_HOOK_REPOSITORY
    ]
    assert len(entries) == 1
    return entries[0]


def test_a_commit_or_push_with_a_file_over_5_mb_is_refused():
    """pre-commit's check-added-large-files at 5000 KB, on every staged or pushed file.

    On 2026-12-06 an agent's edit grew plans/future-work.md to 247 MB (a 9-line block repeated
    255,402 times); every local check passed and GitHub refused the push (GH001), so four
    branches' history was rewritten. The owner, 2026-12-10: check at commit time, at 5 MB.
    ``--enforce-all``: that file was modified, not added, and without it the hook checks only
    added files (shown with the hook itself, 2026-12-10: a modified 7.8 MB file passed). It
    sees Markdown (no exclude), and it is pinned to a release.
    """
    import noxfile

    configuration = yaml.safe_load(
        (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    )
    entry = large_files_hook_repository()

    assert entry['rev'] == LARGE_FILES_HOOK_RELEASE
    assert entry['hooks'] == [
        {
            'id': noxfile.LARGE_FILES_HOOK,
            'args': ['--maxkb=5000', '--enforce-all'],
            'stages': list(HOOK_STAGES),
        }
    ]
    assert configuration['default_install_hook_types'] == list(HOOK_STAGES)
    assert 'exclude' not in configuration
    assert 'files' not in configuration


def test_ci_runs_the_large_file_check_on_every_change():
    """The lint session runs it (checks-linux), and so does markdown-checks (Markdown-only).

    The file it was added for was Markdown, and a Markdown-only branch runs markdown-checks
    instead of checks-linux. pre-commit's own run of the configured hook, over every tracked file.
    """
    import noxfile

    session = RecordingSession(posargs=[])

    noxfile._lint_large_files(session)  # ty: ignore[invalid-argument-type]

    assert session.commands == [
        (
            'pre-commit',
            'run',
            noxfile.LARGE_FILES_HOOK,
            '--all-files',
            '--hook-stage',
            'pre-commit',
            '--color',
            'never',
        )
    ]
    assert '_lint_large_files(session)' in inspect.getsource(noxfile.lint_all)
    assert 'nox -s lint-large-files\n' in circleci_job_texts()['markdown-checks']
    assert 'nox-lint' in nox_steps_of(circleci_job_texts()[CHECKS_JOB])


def test_the_pre_push_hooks_run_the_shuffled_suite():
    """Every push shuffles the suite once (the hook, not CI: CI keeps the files' order)."""
    hooks = (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')

    assert 'entry: uv run --all-extras --all-groups --all-packages nox -s test-random' in hooks


# Unset: what the caller set must not make either session check another copy of the service, skip
# uv's sync, or use another project or environment
AI_SERVICE_ENVIRONMENT = dict.fromkeys((
    'VIRTUAL_ENV',
    'PYTHONPATH',
    'UV_NO_EDITABLE',
    'UV_NO_PROJECT',
    'UV_NO_SYNC',
    'UV_PROJECT',
    'UV_PROJECT_ENVIRONMENT',
))


def test_the_ai_service_session_runs_its_own_project_and_coverage_rule(mocker):
    """The service's tests run on its own lock, in its own folder, and fail when none is found.

    In its folder pytest reads the service's settings (its tests, its 100% rule) and writes its
    coverage data there, not over the suite's; only the JUnit report goes to test-results/.
    """
    import noxfile

    mocker.patch.object(noxfile, '_stay_awake_program', return_value=None)
    session = RecordingSession(posargs=[])

    noxfile.test_ai_service(session)

    (command,) = session.commands
    report = PROJECT_ROOT / 'test-results' / 'junit-ai-service.xml'
    assert command == (
        *('uv', 'run', '--directory', 'services/ai-service', '--locked', '--exact'),
        *('--python', *noxfile.PINNED_PYTHONS, 'pytest', f'--junitxml={report}'),
    )
    assert session.environments[command] == AI_SERVICE_ENVIRONMENT
    # No exit status but 0 passes: pytest's 5 is "no tests collected"
    assert session.options[command]['success_codes'] is None
    settings = tomllib.loads(
        (PROJECT_ROOT / 'services/ai-service/pyproject.toml').read_text(encoding='utf-8')
    )['tool']['pytest']['ini_options']
    assert settings['testpaths'] == ['tests']
    assert {'--cov=glitchygames_ai_service', '--cov-fail-under=100'} <= set(
        settings['addopts'].split()
    )


def test_the_pre_push_hooks_and_the_linux_checks_run_the_ai_services_tests():
    """One session for both; CI runs it whatever failed before it, and keeps its JUnit report."""
    hooks = (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    run, results, artifacts = configuration['commands']['nox-test-ai-service']['steps']

    assert 'entry: uv run --all-extras --all-groups --all-packages nox -s test-ai-service' in hooks
    assert 'nox-test-ai-service' in configuration['jobs'][CHECKS_JOB]['steps']
    assert run['run']['command'].splitlines()[-1] == 'nox -s test-ai-service'
    assert run['run']['when'] == 'always'
    report = 'test-results/junit-ai-service.xml'
    assert results == {'store_test_results': {'path': report, 'when': 'always'}}
    assert artifacts['store_artifacts']['path'] == report
    assert artifacts['store_artifacts']['when'] == 'always'


def ai_service_files() -> list[str]:
    """Return the AI service's Python files, as its lint session must name them."""
    project = PROJECT_ROOT / 'services/ai-service'
    files = [
        path.relative_to(project).as_posix()
        for folder in ('src', 'tests')
        for path in sorted((project / folder).rglob('*.py'))
    ]
    assert 'src/glitchygames_ai_service/app.py' in files
    assert 'tests/test_session.py' in files
    return files


def test_the_ai_services_lint_session_gives_every_checker_every_file():
    """On the service's own lock, in its own folder, with nothing of the caller's uv settings."""
    import noxfile

    files = ai_service_files()
    session = RecordingSession(
        posargs=[], outputs={'uv': f'0 errors\nTotal files checked: {len(files)}\n'}
    )

    noxfile.lint_ai_service(session)

    in_the_service = (
        *('uv', 'run', '--directory', 'services/ai-service', '--locked', '--exact'),
        *('--python', *noxfile.PINNED_PYTHONS),
    )
    assert session.commands == [
        (*in_the_service, 'ruff', 'check', '--no-force-exclude', *files),
        (*in_the_service, 'ruff', 'format', '--check', '--no-force-exclude', *files),
        (*in_the_service, 'ty', 'check', '--no-force-exclude', *files),
        (*in_the_service, 'basedpyright', '--stats', *files),
    ]
    for command in session.commands:
        assert session.environments[command] == AI_SERVICE_ENVIRONMENT
        assert session.options[command].get('success_codes') is None


@pytest.mark.parametrize('output', ['0 errors\n', 'Total files checked: 0\n'])
def test_the_ai_services_lint_session_fails_when_basedpyright_checked_too_little(output):
    """Its settings can leave out a file named on the command line, and it then exits 0."""
    import noxfile

    session = RecordingSession(posargs=[], outputs={'uv': output})

    with pytest.raises(RuntimeError, match='did not check all'):
        noxfile.lint_ai_service(session)


@pytest.mark.parametrize('empty', ['src', 'tests'])
def test_the_ai_services_lint_session_fails_without_files(tmp_path, mocker, empty):
    """ruff, ty and basedpyright all exit 0 when there is nothing to check."""
    import noxfile

    for folder in ('src', 'tests'):
        (tmp_path / 'services/ai-service' / folder).mkdir(parents=True)
        if folder != empty:
            (tmp_path / 'services/ai-service' / folder / 'module.py').touch()
    mocker.patch.object(noxfile, '_REPOSITORY', tmp_path)
    session = RecordingSession(posargs=[])

    with pytest.raises(RuntimeError, match=f'services/ai-service/{empty}'):
        noxfile.lint_ai_service(session)

    assert session.commands == []


def locked_type_checker_versions(*, lock: Path) -> dict[str, str]:
    """Return the versions of basedpyright and ty a uv.lock holds."""
    packages = tomllib.loads(lock.read_text(encoding='utf-8'))['package']
    return {
        package['name']: package['version']
        for package in packages
        if package['name'] in {'basedpyright', 'ty'}
    }


def test_the_ai_service_is_type_checked_by_the_repositorys_rules():
    """Its checkers' versions and settings are the repository's, but for the folders they name.

    In its own pyrightconfig.json: basedpyright takes a parent folder's before this project's
    pyproject.toml, and would check the engine.
    """
    project = PROJECT_ROOT / 'services/ai-service'
    versions = locked_type_checker_versions(lock=PROJECT_ROOT / 'uv.lock')
    assert set(versions) == {'basedpyright', 'ty'}
    assert locked_type_checker_versions(lock=project / 'uv.lock') == versions, (
        "Update the other uv.lock to the same versions too: in the repository's folder or in "
        'services/ai-service, uv lock --upgrade-package NAME==VERSION'
    )
    repository, service = (
        parse_jsonc(text=(folder / 'pyrightconfig.json').read_text(encoding='utf-8'))
        for folder in (PROJECT_ROOT, project)
    )
    repository_ty, service_ty = (
        tomllib.loads((folder / 'pyproject.toml').read_text(encoding='utf-8'))['tool']['ty']
        for folder in (PROJECT_ROOT, project)
    )
    (tests_rules,) = (
        environment
        for environment in repository['executionEnvironments']
        if environment['root'] == 'tests'
    )
    # The engine's folders, its stubs, and the constant its own code reads
    for name in ('include', 'exclude', 'stubPath', 'defineConstant', 'executionEnvironments'):
        del repository[name]

    assert service == {
        **repository,
        'include': ['src', 'tests'],
        'executionEnvironments': [
            {'root': 'src'},
            {**tests_rules, 'extraPaths': ['.', 'src']},
        ],
    }
    assert service_ty == {
        'environment': {
            'python-version': repository_ty['environment']['python-version'],
            'root': ['src', '.'],
        },
        'src': {'include': ['src', 'tests']},
        'rules': repository_ty['rules'],
        'terminal': repository_ty['terminal'],
    }


def test_the_pre_push_hooks_and_the_linux_checks_lint_the_ai_service():
    """One session for both, as its tests have."""
    hooks = (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    (run,) = configuration['commands']['nox-lint-ai-service']['steps']

    assert 'entry: uv run --all-extras --all-groups --all-packages nox -s lint-ai-service' in hooks
    assert 'nox-lint-ai-service' in configuration['jobs'][CHECKS_JOB]['steps']
    assert run['run']['command'].splitlines()[-1] == 'nox -s lint-ai-service'


def executable_stand_in(*, directory: Path, name: str) -> str:
    """Write an executable stand-in that ``shutil.which`` finds on this OS (nothing runs it).

    On Windows ``shutil.which`` finds a file only by a PATHEXT extension, so the stand-in is
    ``<name>.bat`` there; elsewhere it is ``name`` with its executable bit set.

    Returns:
        Its path, as ``shutil.which`` returns it.

    Raises:
        AssertionError: When ``shutil.which`` does not find it (the test could prove nothing).

    """
    if sys.platform == 'win32':
        program = directory / f'{name}.bat'
        program.write_text('@echo off\r\n%*\r\n', encoding='utf-8')
    else:
        program = directory / name
        program.write_text('#!/bin/sh\nexec "$@"\n', encoding='utf-8')
        program.chmod(0o755)
    found = shutil.which(str(program))
    if found is None:
        message = f'shutil.which does not find the stand-in {program}'
        raise AssertionError(message)
    return found


@pytest.fixture
def stand_in_caffeinate(tmp_path, monkeypatch) -> str:
    """Point the stay-awake at an executable stand-in for caffeinate.

    Returns:
        The stand-in's path, as ``shutil.which`` finds it.

    """
    import noxfile

    program = executable_stand_in(directory=tmp_path, name='caffeinate')
    monkeypatch.setattr(noxfile, '_STAY_AWAKE_PROGRAM', program)
    return program


@pytest.fixture
def session_environment(tmp_path) -> Path:
    """A session environment's bin folder holding a stand-in pytest.

    Returns:
        The folder.

    """
    bin_path = tmp_path / 'session-environment' / 'bin'
    bin_path.mkdir(parents=True)
    executable_stand_in(directory=bin_path, name='pytest')
    return bin_path


def awake_prefix(*, caffeinate: str) -> tuple[str, ...]:
    """Return what a command run awake on a Mac starts with (noxfile._STAY_AWAKE_SCRIPT).

    Returns:
        The words before the command.

    """
    import noxfile

    return ('sh', '-c', noxfile._STAY_AWAKE_SCRIPT, 'sh', caffeinate)


def test_the_awake_script_execs_the_command_with_caffeinate_waiting_on_it():
    """The shell starts caffeinate -i -s on its own pid, then becomes the command (exec)."""
    import noxfile

    assert noxfile._STAY_AWAKE_SCRIPT == '"$1" -i -s -w "$$" & shift; exec "$@"'


def test_a_suite_run_on_a_mac_runs_under_caffeinate(stand_in_caffeinate, session_environment):
    """On macOS: the venv's own pytest, by its path, through the awake script; options kept."""
    import noxfile

    session = RecordingSession(posargs=[])
    session.bin_paths = [str(session_environment)]
    noxfile._run_awake(
        session,  # ty: ignore[invalid-argument-type]
        'pytest',
        '-x',
        env={'SDL_VIDEODRIVER': 'dummy'},
        success_codes=[0, 5],
        platform='darwin',
    )

    (command,) = session.commands
    venv_pytest = shutil.which('pytest', path=str(session_environment))
    assert command == (*awake_prefix(caffeinate=stand_in_caffeinate), venv_pytest, '-x')
    assert session.options[command] == {
        'env': {'SDL_VIDEODRIVER': 'dummy'},
        'success_codes': [0, 5],
        'external': True,
    }


def test_a_mac_session_whose_environment_lacks_pytest_fails(stand_in_caffeinate, tmp_path):
    """Under caffeinate a venv session never falls back to another pytest on PATH: it fails."""
    import noxfile

    session = RecordingSession(posargs=[])
    session.bin_paths = [str(tmp_path / 'empty-environment' / 'bin')]

    with pytest.raises(RuntimeError, match="pytest is not installed in the session's environment"):
        noxfile._run_awake(
            session,  # ty: ignore[invalid-argument-type]
            'pytest',
            '-x',
            platform='darwin',
        )
    assert session.commands == []


def test_an_external_command_on_a_mac_is_left_to_path(stand_in_caffeinate, session_environment):
    """An external command (``uv``, ``docker``) is found on PATH by the shell, as nox does."""
    import noxfile

    session = RecordingSession(posargs=[])
    session.bin_paths = [str(session_environment)]
    noxfile._run_awake(
        session,  # ty: ignore[invalid-argument-type]
        'uv',
        'run',
        'pytest',
        external=True,
        platform='darwin',
    )

    assert session.commands == [
        (*awake_prefix(caffeinate=stand_in_caffeinate), 'uv', 'run', 'pytest')
    ]


@pytest.mark.parametrize('platform', ['linux', 'win32'])
def test_a_suite_run_elsewhere_is_run_as_given(stand_in_caffeinate, platform):
    """Off macOS (even with a program named caffeinate on PATH): the command, unchanged.

    It must be the session environment's own: nox's ``external='error'`` refuses one found only
    on PATH (nox's default, False, would only warn and run it).
    """
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile._run_awake(
        session,  # ty: ignore[invalid-argument-type]
        'pytest',
        '-x',
        platform=platform,
        success_codes=[0, 5],
    )

    assert session.commands == [('pytest', '-x')]
    assert session.options['pytest', '-x'] == {
        'env': None,
        'success_codes': [0, 5],
        'external': 'error',
    }


@pytest.mark.parametrize('platform', ['linux', 'win32', 'darwin'])
def test_an_external_command_elsewhere_stays_external(platform):
    """``uv`` and ``docker`` (``external=True``) are never held to the session's environment."""
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile._run_awake(
        session,  # ty: ignore[invalid-argument-type]
        'uv',
        'run',
        'pytest',
        external=True,
        platform=platform,
    )

    assert session.commands == [('uv', 'run', 'pytest')]
    assert session.options['uv', 'run', 'pytest']['external'] is True


def test_a_mac_without_caffeinate_runs_the_suite_as_given():
    """On macOS with no caffeinate on PATH (the autouse fixture's name is found nowhere)."""
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile._run_awake(session, 'pytest', platform='darwin')  # ty: ignore[invalid-argument-type]

    assert session.commands == [('pytest',)]
    assert session.options['pytest',] == {'env': None, 'success_codes': None, 'external': 'error'}


def suite_runs_on_a_mac(session: RecordingSession) -> list[tuple[str, ...]]:
    """Return a session's recorded commands that run pytest.

    Returns:
        The commands.

    """
    return [command for command in session.commands if any('pytest' in word for word in command)]


def test_every_suite_session_stays_awake_on_a_mac(
    stand_in_caffeinate, session_environment, monkeypatch
):
    """On a Mac every suite session runs each pytest command through the awake script.

    test, test-random (a pre-push hook), performance-test, test-markdown, and compare-drivers'
    runs (the other pre-push hook).
    """
    import noxfile

    # As on a Mac, wherever this runs (the platform default is bound when noxfile is imported)
    monkeypatch.setattr(
        noxfile, '_run_awake', functools.partial(noxfile._run_awake, platform='darwin')
    )
    monkeypatch.setenv('PYTEST_WORKERS', '4')
    monkeypatch.delenv('GLITCHYGAMES_TEST_SPLIT', raising=False)
    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    prefix = awake_prefix(caffeinate=stand_in_caffeinate)
    sessions: dict[str, RecordingSession] = {}
    for name, session_function in {
        'test': noxfile.test,
        'test-random': noxfile.test_random,
        'performance-test': noxfile.performance_test,
        'test-markdown': noxfile.test_markdown,
    }.items():
        session = RecordingSession(posargs=['12345'], outputs={'python': f'{installed}\n'})
        session.bin_paths = [str(session_environment)]
        session_function(session)
        sessions[name] = session
    comparison = RecordingSession(posargs=[])
    noxfile._run_fingerprinted_tests(
        comparison,  # ty: ignore[invalid-argument-type]
        configuration={'name': 'dummy', 'environment': {}, 'runs_in_linux_container': False},
        directory=Path('runs/dummy-1'),
        arguments=[],
        settings=noxfile._RunSettings(workers='4', fresh_seed_key='a-key'),
    )
    sessions['compare-drivers'] = comparison

    for name, session in sessions.items():
        runs = suite_runs_on_a_mac(session)
        assert runs, name
        assert all(command[: len(prefix)] == prefix for command in runs), name


# Each pytest run in noxfile.py that is not the suite's, with why it need not stay awake
PYTEST_RUNS_LEFT_TO_SLEEP = {
    'infra_test': "the website's own project's tests (seconds), not the suite",
}


def names_holding_pytest(function: ast.FunctionDef) -> set[str]:
    """Return the names a function assigns a value whose code holds the string ``pytest``.

    Returns:
        The names (``shuffled``, in test-random).

    """
    return {
        target.id
        for node in ast.walk(function)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(inner, ast.Constant) and inner.value == 'pytest'
            for inner in ast.walk(node.value)
        )
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def direct_suite_runs(*, source: str) -> tuple[list[str], set[str]]:
    """Find the ``session.run`` calls that run pytest without ``_run_awake``.

    A call runs pytest when an argument is the string ``pytest`` or a starred name the function
    assigned a value holding it.

    Returns:
        Each such call as "function:line", and the functions that call ``_run_awake``.

    """
    direct_runs: list[str] = []
    awake_functions: set[str] = set()
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, ast.FunctionDef):
            continue
        suite_names = names_holding_pytest(function)
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            names_the_suite = any(
                (isinstance(argument, ast.Constant) and argument.value == 'pytest')
                or (
                    isinstance(argument, ast.Starred)
                    and isinstance(argument.value, ast.Name)
                    and argument.value.id in suite_names
                )
                for argument in node.args
            )
            if isinstance(node.func, ast.Name) and node.func.id == '_run_awake':
                awake_functions.add(function.name)
            elif (
                names_the_suite
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'run'
                and function.name not in PYTEST_RUNS_LEFT_TO_SLEEP
            ):
                direct_runs.append(f'{function.name}:{node.lineno}')
    return direct_runs, awake_functions


def test_the_suite_run_scan_sees_a_command_built_under_any_name():
    """A pytest command built in a tuple of any name, then run directly, is found."""
    source = (
        'def session_one(session):\n'
        "    whatever_it_is_called = ('uv', 'run', 'pytest', '-x')\n"
        '    session.run(*whatever_it_is_called, external=True)\n'
        'def session_two(session):\n'
        "    session.run('pytest')\n"
        'def session_three(session):\n'
        "    _run_awake(session, 'pytest')\n"
    )

    assert direct_suite_runs(source=source) == (
        ['session_one:3', 'session_two:5'],
        {'session_three'},
    )


def test_every_pytest_run_in_the_noxfile_stays_awake():
    """No ``session.run`` runs pytest: each goes through ``_run_awake``, but those listed.

    A session added later that runs the suite directly would run it unguarded on a Mac
    (bugs/2026-12-11-a-host-sleep-failed-two-gate-tests.md). The pytest runs of test,
    test-random, compare-drivers, performance-test, test-markdown, test-linux-x11 and
    test-linux-ci are each a ``_run_awake`` call.
    """
    direct_runs, awake_functions = direct_suite_runs(
        source=(PROJECT_ROOT / 'noxfile.py').read_text(encoding='utf-8')
    )

    assert direct_runs == []
    assert {
        'test',
        'test_random',
        'test_markdown',
        'performance_test',
        '_run_fingerprinted_tests',
        '_run_in_linux_x11_container',
        'test_linux_ci',
    } <= awake_functions


def test_every_hook_installs_every_extra_group_and_package():
    """Whichever hook runs first in a new worktree fills its .venv with all uv.lock pins.

    basedpyright reads the repository's .venv whatever environment nox gives it, so a .venv
    with only the dev extra failed static-analysis on mkdocs and cookiecutter imports
    (bugs/2026-11-14-pre-push-fails-in-worktree-synced-with-dev-extra-only.md).
    """
    configuration = yaml.safe_load(
        (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    )
    # The local hooks' commands (another repository's hook, the large-file check, runs in the
    # environment pre-commit makes for it)
    entries = {
        hook['id']: shlex.split(hook['entry'])
        for repository in configuration['repos']
        if repository['repo'] == 'local'
        for hook in repository['hooks']
    }
    uv_runs = {name: words for name, words in entries.items() if words[:2] == ['uv', 'run']}
    every = {'--all-extras', '--all-groups', '--all-packages'}

    assert uv_runs
    missing = {name: every - set(words) for name, words in uv_runs.items()}
    assert {name: flags for name, flags in missing.items() if flags} == {}
    assert [name for name, words in uv_runs.items() if '--extra' in words] == []


@pytest.mark.parametrize(
    ('posargs', 'expected'),
    [
        ([], {}),
        (
            [
                '--drivers',
                'native',
                '--fail-on-difference',
                '--workers',
                'auto',
                '--skip-when-frames-cannot-change',
            ],
            {
                'drivers': 'native',
                'fail_on_difference': True,
                'workers': 'auto',
                'skip_when_frames_cannot_change': True,
            },
        ),
        (
            ['--drivers=dummy,cocoa', '--sound', '--workers=8', 'tests/scenes'],
            {
                'drivers': 'dummy,cocoa',
                'sound': True,
                'workers': '8',
                'selection': ('tests/scenes',),
            },
        ),
    ],
    ids=['nothing', 'the-pre-push-hooks', 'by-hand'],
)
def test_compare_drivers_reads_its_options(posargs, expected):
    """--drivers, --sound, --fail-on-difference and --workers are taken out; the rest selects.

    Without --workers each run has four (the by-hand matrix keeps the machine usable).
    """
    import noxfile

    defaults = noxfile._CompareDriversOptions(
        drivers=None,
        sound=False,
        fail_on_difference=False,
        workers='4',
        skip_when_frames_cannot_change=False,
        selection=(),
    )

    options = noxfile._compare_drivers_arguments(RecordingSession(posargs=posargs))  # ty: ignore[invalid-argument-type]

    assert options == dataclasses.replace(defaults, **expected)


@pytest.mark.parametrize('posargs', [['--workers', 'zero'], ['--workers=0'], ['--workers']])
def test_compare_drivers_refuses_a_worker_count_that_is_not_one(posargs):
    """--workers takes a whole number of at least 1, or auto (every core, as xdist counts)."""
    import noxfile

    with pytest.raises(RuntimeError, match='--workers'):
        noxfile._compare_drivers_arguments(RecordingSession(posargs=posargs))  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize('workers', ['4', 'auto'])
def test_each_comparison_run_has_the_workers_asked_for(workers):
    """The worker count reaches each run's pytest as ``-n``."""
    import noxfile

    session = RecordingSession(posargs=[])

    noxfile._run_fingerprinted_tests(
        session,  # ty: ignore[invalid-argument-type]
        configuration={'name': 'dummy', 'environment': {}, 'runs_in_linux_container': False},
        directory=Path('runs/dummy-1'),
        arguments=[],
        settings=noxfile._RunSettings(workers=workers, fresh_seed_key='a-key'),
    )

    (command,) = session.commands
    assert command[command.index('-n') + 1] == workers


@pytest.mark.parametrize('in_the_container', [False, True], ids=['on the machine', 'in Docker'])
def test_each_comparison_run_has_the_comparisons_fresh_seed_key(in_the_container, mocker):
    """The key reaches each run's pytest, on the machine and in the Linux container alike."""
    import nox
    import noxfile

    container = mocker.patch.object(noxfile, '_run_in_linux_x11_container')
    # nox's own Session, specified: typed as the helper declares it, so no suppression
    session = mocker.create_autospec(nox.Session, instance=True)

    noxfile._run_fingerprinted_tests(
        session,
        configuration={
            'name': 'x11-linux' if in_the_container else 'dummy',
            'environment': {'SDL_VIDEODRIVER': 'x11' if in_the_container else 'dummy'},
            'runs_in_linux_container': in_the_container,
        },
        directory=Path('runs/one'),
        arguments=['tests/scenes'],
        settings=noxfile._RunSettings(workers='4', fresh_seed_key='0123abcd'),
    )

    command = (
        container.call_args.kwargs['command'] if in_the_container else session.run.call_args.args
    )
    assert '--fresh-seed-key=0123abcd' in command
    # Before the caller's selection, which ends the command
    assert command.index('--fresh-seed-key=0123abcd') < command.index('tests/scenes')


def test_every_run_of_one_comparison_shares_a_key_and_the_next_comparison_draws_another(
    mocker, tmp_path
):
    """The dummy runs, the native run and the re-runs get one key; a new comparison a new one.

    So a seeded test's fresh case plays one game in every run of a comparison, and a new game in
    the next (bugs/2026-12-16-driver-comparison-compared-two-different-games.md).
    """
    import nox
    import noxfile

    keys_by_comparison: list[list[str]] = []
    mocker.patch.object(
        noxfile,
        '_plan_driver_configurations',
        return_value=[
            {'name': 'dummy', 'runs_in_linux_container': False, 'environment': {}},
            {'name': 'cocoa', 'runs_in_linux_container': False, 'environment': {}},
        ],
    )
    mocker.patch.object(noxfile, '_prepare_driver_configurations', return_value='dummy')

    def timed_runs(*_arguments, settings, **_options):
        keys_by_comparison[-1].extend([settings.fresh_seed_key] * 3)
        return tmp_path / 'run-seconds.json'

    def rerun(*_arguments, settings, **_options):
        keys_by_comparison[-1].append(settings.fresh_seed_key)

    mocker.patch.object(noxfile, '_run_timed_configurations', side_effect=timed_runs)
    mocker.patch.object(noxfile, '_run_fingerprinted_tests', side_effect=rerun)
    mocker.patch.object(
        noxfile, '_split_audio_failures', return_value=noxfile._DifferingTests(frames=[], audio=[])
    )

    def matrix(*arguments, **_options):
        # The matrix command names the key in its summary; it writes the image request
        keys_by_comparison[-1].extend(
            argument.removeprefix('--fresh-seed-key=')
            for argument in arguments
            if argument.startswith('--fresh-seed-key=')
        )
        (tmp_path / 'image-request.json').write_text(
            '{"positions_by_test": {"t.py::a": [0]}}', encoding='utf-8'
        )
        return ''

    # nox's own Session, specified: typed as the helper declares it, so no suppression
    session = mocker.create_autospec(nox.Session, instance=True)
    session.run.side_effect = matrix
    options = noxfile._CompareDriversOptions(
        drivers=None,
        sound=False,
        fail_on_difference=False,
        workers='1',
        skip_when_frames_cannot_change=False,
        selection=(),
    )

    for _comparison in range(2):
        keys_by_comparison.append([])
        noxfile._compare_driver_configurations(
            session,
            output=tmp_path,
            options=options,
        )

    first, second = keys_by_comparison
    # Three timed runs, the matrix, a re-run per configuration, the matrix again
    assert len(first) == len(second) == 7
    assert len(set(first)) == len(set(second)) == 1
    assert first[0] != second[0]


def test_the_pre_push_comparison_runs_on_every_core():
    """The hook's runs use every core (2026-11-13: 10 minutes instead of 19 at four workers).

    A push is waited for; the by-hand matrix keeps four workers so the machine stays usable.
    """
    hooks = (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')

    assert (
        'entry: uv run --all-extras --all-groups --all-packages nox -s compare-drivers -- '
        '--drivers native '
        '--fail-on-difference --workers auto --skip-when-frames-cannot-change'
    ) in hooks


@pytest.mark.parametrize(
    ('path', 'cannot_change_frames'),
    [
        ('plans/2026-11-13-zensical-migration.md', True),
        ('docs/quality/driver_comparison.md', True),
        ('quality/replay-ledger/abc-row.json', True),
        ('.circleci/config.yml', True),
        ('.circleci/continue_config.yml', True),
        ('.github/workflows/lint.yml', True),
        ('BUGS.md', True),
        ('bugs/2026-11-14-type-gate-never-reads-the-tests.md', True),
        ('CLAUDE.md', True),
        ('src/glitchygames/scenes/__init__.py', False),
        ('tests/test_process.py', False),
        ('scripts/golden_inputs.py', False),
        ('src/games/paddleslap/README.md', False),
        ('uv.lock', False),
        ('pyproject.toml', False),
        ('noxfile.py', False),
        ('conftest.py', False),
    ],
)
def test_only_plans_docs_ledger_rows_ci_bug_files_and_root_markdown_cannot_change_a_frame(
    path, cannot_change_frames
):
    """An allowlist: a path not on it (a new directory included) is compared.

    A frame is what a test presents: the engine, games, apps, demos, tests, the scripts tests
    import, the dependencies and the suite's configuration can change one. Docs a test checks
    (zensical.yml's nav) can fail a test, which test-random catches; never a frame.
    """
    import noxfile

    assert noxfile._path_cannot_change_frames(path=path) is cannot_change_frames


@pytest.mark.parametrize(
    ('from_reference', 'expected_base'),
    [('a' * 40, 'a' * 40), ('0' * 40, 'merge-base-commit')],
    ids=['an-updated-branch', 'a-new-branch'],
)
def test_a_push_names_the_paths_it_changes(mocker, monkeypatch, from_reference, expected_base):
    """The range pre-commit gives a pre-push hook; a new branch's starts where it left main."""
    import noxfile

    monkeypatch.setenv('PRE_COMMIT_FROM_REF', from_reference)
    monkeypatch.setenv('PRE_COMMIT_TO_REF', 'b' * 40)
    host_git = mocker.patch.object(
        noxfile,
        '_host_git',
        side_effect=lambda session, *arguments, **options: (
            'merge-base-commit\n' if arguments[0] == 'merge-base' else 'docs/a.md\nplans/b.md\n'
        ),
    )

    paths = noxfile._pushed_paths(RecordingSession(posargs=[]))  # ty: ignore[invalid-argument-type]

    assert paths == ['docs/a.md', 'plans/b.md']
    assert host_git.call_args_list[-1].args[1:] == ('diff', '--name-only', expected_base, 'b' * 40)


def test_outside_a_push_no_paths_are_known(monkeypatch):
    """By hand (no pre-commit range) the comparison always runs."""
    import noxfile

    monkeypatch.delenv('PRE_COMMIT_FROM_REF', raising=False)
    monkeypatch.delenv('PRE_COMMIT_TO_REF', raising=False)

    assert noxfile._pushed_paths(RecordingSession(posargs=[])) is None  # ty: ignore[invalid-argument-type]


def test_git_failing_to_name_the_paths_means_the_comparison_runs(mocker, monkeypatch):
    """A push whose range git cannot read (no origin/main here) is compared, never skipped."""
    import noxfile
    from nox.command import CommandFailed

    monkeypatch.setenv('PRE_COMMIT_FROM_REF', '0' * 40)
    monkeypatch.setenv('PRE_COMMIT_TO_REF', 'b' * 40)
    mocker.patch.object(noxfile, '_host_git', side_effect=CommandFailed('no origin/main'))

    assert noxfile._pushed_paths(RecordingSession(posargs=[])) is None  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ('paths', 'skipped'),
    [
        (['docs/a.md', 'BUGS.md'], True),
        (['docs/a.md', 'src/glitchygames/process.py'], False),
        ([], True),
        (None, False),
    ],
    ids=['docs-only', 'code-too', 'nothing-changed', 'range-unknown'],
)
def test_the_comparison_is_skipped_only_when_no_pushed_path_can_change_a_frame(
    mocker, paths, skipped
):
    """Skipped for a push of plans or docs alone (#187 ran 19 minutes for none); never unknown."""
    import noxfile

    mocker.patch.object(noxfile, '_pushed_paths', return_value=paths)

    reason = noxfile._why_no_frame_can_change(RecordingSession(posargs=[]))  # ty: ignore[invalid-argument-type]

    assert (reason is not None) is skipped


@pytest.mark.parametrize(
    ('posargs', 'differing', 'fails'),
    [
        (['--fail-on-difference'], ['tests/a.py::test_one'], True),
        (['--fail-on-difference'], [], False),
        ([], ['tests/a.py::test_one'], False),
    ],
    ids=['a-difference-fails', 'agreement-passes', 'by-hand-only-reports'],
)
def test_compare_drivers_fails_on_a_difference_only_when_asked(
    mocker, tmp_path, posargs, differing, fails
):
    """The failure comes after the comparison completed: its report is kept, not set aside."""
    import noxfile

    # Every folder and the lock under tmp_path: never the real test-results
    for name in ('_COMPARE_DRIVERS_OUTPUT', '_COMPARE_DRIVERS_PREVIOUS', '_COMPARE_DRIVERS_FAILED'):
        mocker.patch.object(noxfile, name, tmp_path / name.lower())
    mocker.patch.object(noxfile, '_COMPARE_DRIVERS_LOCK', tmp_path / 'compare-drivers.lock')
    mocker.patch.object(noxfile, '_set_aside_previous_comparison')
    restore = mocker.patch.object(noxfile, '_restore_previous_comparison')
    mocker.patch.object(
        noxfile,
        '_compare_driver_configurations',
        return_value=noxfile._DifferingTests(frames=differing, audio=[]),
    )
    session = RecordingSession(posargs=posargs)

    if fails:
        with pytest.raises(
            RuntimeError, match=r'1 test\(s\) presented different frames'
        ) as failure:
            noxfile.compare_drivers(session)
        assert 'tests/a.py::test_one' in str(failure.value)
        assert 'matrix.md' in str(failure.value)
    else:
        noxfile.compare_drivers(session)
    restore.assert_not_called()


def test_a_second_compare_drivers_is_refused_while_one_runs(mocker, tmp_path):
    """Two at once deleted each other's runs: the second refuses, the first goes on."""
    import noxfile
    from filelock import FileLock

    lock_path = tmp_path / 'compare-drivers.lock'
    compare = mocker.patch.object(
        noxfile,
        '_compare_driver_configurations',
        return_value=noxfile._DifferingTests(frames=[], audio=[]),
    )
    mocker.patch.object(noxfile, '_set_aside_previous_comparison')
    mocker.patch.object(noxfile, '_COMPARE_DRIVERS_LOCK', lock_path)
    mocker.patch.object(noxfile, '_COMPARE_DRIVERS_PREVIOUS', tmp_path / 'previous')

    with FileLock(lock_path), pytest.raises(RuntimeError, match='Another compare-drivers'):
        noxfile.compare_drivers(RecordingSession(posargs=[]))
    compare.assert_not_called()

    # Released by the one that held it: the next comparison runs
    noxfile.compare_drivers(RecordingSession(posargs=[]))
    compare.assert_called_once()


def test_the_pre_push_hooks_compare_the_native_driver_with_dummy():
    """Every push compares the drivers here, and a difference stops it."""
    hooks = (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')

    assert (
        'entry: uv run --all-extras --all-groups --all-packages nox -s compare-drivers -- '
        '--drivers native --fail-on-difference' in hooks
    )


def test_no_type_checking_environment_turns_off_call_checks():
    """Wrong arguments in a test's call into game code are type errors (BUGS.md #250).

    The test environments had reportCallIssue off, so a call with a keyword the function had
    lost (input_mode=, after --axis-deadzone) passed basedpyright and reached CI as a collection
    error. A deliberate wrong call takes a narrow ``# pyright: ignore[reportCallIssue]``.
    """
    config = (PROJECT_ROOT / 'pyrightconfig.json').read_text(encoding='utf-8')

    assert '"reportCallIssue": true' in config
    assert '"reportCallIssue": false' not in config


def test_docs_deploy_publishes_only_from_main():
    """A deploy from a branch would publish its unlanded rows: refused before anything is pushed.

    The check (HEAD is on origin/main) runs before the build; a build only (--build-only) is
    not checked.
    """
    commands = docs_deploy_commands(posargs=['--no-measure'])
    on_main = ('git', 'merge-base', '--is-ancestor', 'HEAD', 'origin/main')

    assert on_main in commands
    assert commands.index(on_main) < commands.index((
        'mkdocs',
        'gh-deploy',
        '--strict',
        '--config-file',
        'zensical.yml',
    ))
    assert on_main not in docs_deploy_commands(posargs=['--build-only'])


def test_the_performance_session_collects_only_the_benchmark_paths():
    """The session gives pytest exactly ``_BENCHMARK_PATHS``, so it collects only benchmarks.

    Benchmarks live in several packages' tests; tests/test_benchmark_paths.py fails if one is
    added outside these paths.
    """
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile.performance_test(session)

    pytest_command = next(command for command in session.commands if command[0] == 'pytest')
    assert '--benchmark-only' in pytest_command
    assert pytest_command[-len(noxfile._BENCHMARK_PATHS) :] == tuple(noxfile._BENCHMARK_PATHS)


def test_the_performance_session_imports_tests_as_the_suite_does():
    """The session clears ``addopts`` but keeps its import mode.

    In pytest's default mode, entering a tests package puts its root at the front of sys.path: the
    first benchmark to run in one was failed for it (CircleCI job 6146).
    """
    import noxfile

    addopts = tomllib.loads((PROJECT_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['tool'][
        'pytest'
    ]['ini_options']['addopts']
    import_modes = [option for option in addopts.split() if option.startswith('--import-mode=')]
    session = RecordingSession(posargs=[])
    noxfile.performance_test(session)

    pytest_command = next(command for command in session.commands if command[0] == 'pytest')
    assert len(import_modes) == 1
    assert import_modes[0] in pytest_command


def test_the_performance_session_shows_error_log_records_live():
    """The session clears ``addopts``, so it must ask for ERROR records itself.

    ``--log-cli-level=WARNING`` comes from pyproject's addopts and is gone under ``-o addopts=``;
    without a live log level a passing benchmark's records are captured and thrown away. The
    steal-immediate benchmark logs an ERROR for each trial whose stealer came a chunk late, so
    that CI's output shows how often the start mute window happens
    (bugs/2026-12-22-the-steal-benchmark-met-the-start-mute-window.md).
    """
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile.performance_test(session)

    pytest_command = next(command for command in session.commands if command[0] == 'pytest')
    assert '--log-cli-level=ERROR' in pytest_command


def test_the_performance_session_saves_no_run_into_the_repository():
    """No benchmark run is saved: ``.benchmarks/`` is tracked, and nothing reads it.

    The owner, 2026-11-23: benchmarks run in CI, but no file they write may get committed.
    """
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile.performance_test(session)

    pytest_command = next(command for command in session.commands if command[0] == 'pytest')
    assert not [
        argument
        for argument in pytest_command
        if argument.startswith(('--benchmark-save', '--benchmark-autosave', '--benchmark-json'))
    ]


def test_the_wheel_build_builds_every_workspace_package(mocker):
    """The wheel build covers the engine and every workspace member, not the root project alone."""
    import noxfile

    session = mocker.Mock()
    noxfile._build_wheel(session)

    session.run.assert_called_once_with(
        'uv', 'build', '--all-packages', '--wheel', '--out-dir', 'dist', external=True
    )


def jobs_that_run_tests(*, platform_marker: str) -> dict[str, str]:
    """Return the jobs on one platform that run a test session, each's text by its name.

    A job on the same image that runs no tests (coverage-combine-linux, -windows) is left out:
    the test jobs' rules (memory limit, system packages, the short uv cache) are about the suite.

    Returns:
        The jobs' texts by name.

    """
    return {
        name: job
        for name, job in circleci_job_texts().items()
        if platform_marker in job and any(command in job for command in TEST_SESSION_COMMANDS)
    }


def circleci_command_text(*, name: str) -> str:
    """Return a reusable command's text under ``commands:``, from its name to the next's.

    Returns:
        The command's lines.

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    commands = configuration[
        configuration.index('\ncommands:\n') : configuration.index('\njobs:\n')
    ]
    start = commands.index(f'\n  {name}:\n')
    following = re.search(r'^  [a-z0-9-]+:$', commands[start + 2 :], flags=re.MULTILINE)
    return commands[start : start + 2 + following.start()] if following else commands[start:]


def circleci_job_texts() -> dict[str, str]:
    """Return each CircleCI job's text by its name, from its name line to the next job's.

    Returns:
        The jobs, in the file's order.

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    jobs = configuration[configuration.index('\njobs:\n') : configuration.index('\nworkflows:\n')]
    starts = list(re.finditer(r'^  (?P<name>[a-z0-9-]+):(?: &\S+)?$', jobs, flags=re.MULTILINE))
    return {
        start['name']: jobs[start.start() : end]
        for start, end in zip(
            starts, [*(match.start() for match in starts[1:]), len(jobs)], strict=True
        )
    }


def workflow_jobs() -> list[str]:
    """Return the jobs the build-and-test workflow runs (commented-out ones left out).

    Returns:
        Their names, in order.

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    workflow = configuration[configuration.index('\n  build-and-test:\n    jobs:\n') :]
    return re.findall(r'^      - (?P<name>[a-z0-9-]+):?$', workflow, flags=re.MULTILINE)


def raspberry_pi_job() -> str:
    """Return the Raspberry Pi 4 job's text in the CircleCI configuration.

    The Pi 5's job is this one merged with its own resource class
    (``test_the_raspberry_pi_5_job_is_the_raspberry_pi_4_job_on_its_own_runner``).

    Returns:
        From its name to the Pi 5 job's comment.

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    job = configuration[configuration.index('\n  build-and-test-raspberry-pi-4-4gb-ubuntu:') :]
    return job[: job.index('\n  # The same job on a Raspberry Pi 5')]


@pytest.mark.parametrize(
    'host',
    [
        'raspberry-pi-4-4gb-ubuntu',
        'raspberry-pi-5-8gb-ubuntu',
        'raspberry-pi-5-16gb-ubuntu',
        'raspberry-pi-5-8gb-raspberry-pi-os',
        'raspberry-pi-5-16gb-raspberry-pi-os',
    ],
)
def test_no_workflow_runs_a_raspberry_pis_job(host):
    """The Pis measure replays when the owner pushes, and take no CI jobs."""
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    workflow = configuration[configuration.index('\nworkflows:\n') :]

    assert f'\n      # - build-and-test-{host}\n' in workflow
    assert f'\n      - build-and-test-{host}\n' not in workflow
    assert f'            - build-and-test-{host}\n' not in workflow


def test_the_raspberry_pi_job_runs_the_tests_serially_on_its_runner():
    """The job runs on the self-hosted machine runner, with no xdist workers to reach its swap."""
    job = raspberry_pi_job()

    assert '    machine: true\n    resource_class: terrysimons/raspberry-pi-4-4gb-ubuntu\n' in job
    assert '      PYTEST_WORKERS: "0"\n' in job
    assert job.index('      - install-deps-posix') < job.index('      - nox-test:\n')


def test_the_raspberry_pi_job_allows_30_minutes_of_silence_per_step():
    """A cold install compiles without printing, past CircleCI's default 10 minutes."""
    job = raspberry_pi_job()

    assert re.search(
        r'- install-deps-posix:\n          pythons: .+\n          no_output_timeout: 30m\n', job
    )
    assert '- nox-timer-report:\n          no_output_timeout: 30m\n' in job
    assert job.count('          no_output_timeout: 30m\n') == 4


def test_the_performance_step_stores_only_the_benchmarks_reports_and_kept_recordings():
    """The benchmarks' files outlive a failure, without storing the suite's files a second time.

    nox-test stores test-results/ before the benchmarks run, so their reports and a failing
    channel-fade benchmark's kept recording are gathered into one folder and stored, pass or fail
    (bugs/2026-12-13-channel-fade-trials-split-at-a-silence-inside-a-trial.md).
    """
    commands = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))['commands']
    steps = commands['nox-performance-test']['steps']
    gather, store = steps[1]['run'], steps[2]['store_artifacts']

    assert 'nox -s performance-test' in steps[0]['run']['command']
    assert gather['when'] == 'always'
    assert 'test-results/channel-fade-*.md test-results/logging-cost.md' in gather['command']
    assert (
        'cp -R test-results/channel-fade-failed test-results/performance-test/'
        in (gather['command'])
    )
    assert store == {
        'path': 'test-results/performance-test',
        'destination': 'test-results-performance-test',
        'when': 'always',
    }


def test_the_raspberry_pi_job_never_runs_the_benchmarks():
    """performance-test runs test_logging_cost.py, whose heavy logs wear the Pi's SD card."""
    steps = raspberry_pi_job().split('    steps:\n')[1]

    assert 'performance' not in steps
    assert 'benchmark' not in steps


def test_the_raspberry_pi_job_needs_no_sudo_and_no_circleci_cache():
    """The runner's user has no sudo, and the uv cache stays on the host, pruned every run."""
    job = raspberry_pi_job()

    assert 'sudo apt-get' not in job
    assert '_cache' not in job
    assert 'uv-cache' not in job
    prune = job[job.index('name: "Prune the uv cache"') :]
    assert 'when: always\n' in prune
    assert 'uv cache prune\n' in prune
    assert '--ci' not in prune


def test_the_raspberry_pi_job_reports_throttling_even_when_the_tests_fail():
    """A failed or slow run on a Pi with no added cooling says whether heat was the reason."""
    job = raspberry_pi_job()
    throttling = job[job.index('name: "Throttling and temperature') :]

    # After the last Python's run, so heat from either run is reported
    assert job.rindex('      - nox-test:\n') < job.index('name: "Throttling and temperature')
    assert 'when: always\n' in throttling
    assert 'vcgencmd get_throttled\n' in throttling


@pytest.mark.parametrize(
    ('system', 'machine', 'has_no_wheel'),
    [
        ('linux', 'aarch64', True),
        ('linux', 'x86_64', False),
        ('darwin', 'arm64', False),
        ('win32', 'AMD64', False),
    ],
)
def test_the_taplo_sessions_skip_only_linux_arm(mocker, system, machine, has_no_wheel):
    """pyproject.toml's marker leaves taplo out on Linux ARM alone, so only there do they skip."""
    import noxfile

    mocker.patch.object(noxfile.sys, 'platform', system)
    mocker.patch.object(noxfile.platform, 'machine', return_value=machine)
    session = mocker.Mock()

    noxfile._format_toml(session)
    noxfile._lint_toml(session)

    assert session.run.call_count == (0 if has_no_wheel else 2)
    assert session.log.call_count == (2 if has_no_wheel else 0)


def test_taplo_leaves_the_worktrees_nested_in_this_checkout_alone():
    """Claude Code's worktrees (.claude/worktrees/<name>/) are other checkouts inside this one.

    Formatted from here, their TOML files were rewritten mid-task: their CRLF sprite fixtures
    lost their line endings, which the fixture exclusions (this checkout's paths) don't cover
    (BUGS.md #271).
    """
    configuration = tomllib.loads((PROJECT_ROOT / '.taplo.toml').read_text(encoding='utf-8'))

    assert '.claude/**' in configuration['exclude']


def installed_taplo() -> str:
    """Return the taplo program, which every platform with a wheel for it must have installed.

    pyproject.toml's marker leaves taplo out on Linux ARM alone (no wheel, and its sdist fails to
    build), and only there do the taplo tests skip. Everywhere else a missing taplo fails them:
    the test sessions install every extra (``noxfile._install_from_lockfile``, so CircleCI's
    macOS, Linux and Windows jobs have it), so a silent skip would hide a broken install.

    Returns:
        The path of the taplo program.

    """
    import noxfile

    taplo = shutil.which('taplo')
    if taplo is not None:
        return taplo
    if noxfile._taplo_has_no_wheel():
        pytest.skip('taplo is not installed: it has no Linux ARM wheel')
    pytest.fail('taplo is not installed, though this platform has a wheel for it (the dev extra)')


@pytest.mark.parametrize(
    ('has_no_wheel', 'expected'), [(True, pytest.skip.Exception), (False, pytest.fail.Exception)]
)
def test_a_missing_taplo_skips_only_where_it_has_no_wheel(mocker, has_no_wheel, expected):
    """Without taplo on the path: a skip on Linux ARM, a failure on every other platform."""
    import noxfile

    mocker.patch.object(shutil, 'which', return_value=None)
    mocker.patch.object(noxfile, '_taplo_has_no_wheel', return_value=has_no_wheel)

    # Both outcomes are caught, so the wrong one fails here instead of skipping the test itself
    with pytest.raises((pytest.skip.Exception, pytest.fail.Exception)) as outcome:
        installed_taplo()

    assert outcome.type is expected


def test_an_installed_taplo_is_returned_on_every_platform(mocker):
    """A taplo on the path is used, whether or not the platform has a wheel for it."""
    import noxfile

    mocker.patch.object(shutil, 'which', return_value='/bin/taplo')
    mocker.patch.object(noxfile, '_taplo_has_no_wheel', return_value=True)

    assert installed_taplo() == '/bin/taplo'


def taplo_check_exit_status(*, folder: Path, files: list[str]) -> int:
    """Write badly formatted TOML files and the project's taplo settings in a folder, check it.

    Only taplo's exit status is read, never its report: under load taplo has printed none of its
    "not properly formatted" lines while still exiting 1
    (bugs/2026-12-19-taplo-drops-its-report-under-load.md). The files are written in text mode,
    so they take the platform's line ends, and taplo is told the same ending (its ``crlf``
    option), so a line ending is never what it objects to.

    Args:
        folder: An empty folder.
        files: The badly formatted files to write, relative to the folder.

    Returns:
        taplo's exit status: 0 when every file it checked is formatted.

    """
    taplo = installed_taplo()
    # Read and written as text, so the copy takes the platform's line ends whatever the checkout's
    (folder / '.taplo.toml').write_text(
        (PROJECT_ROOT / '.taplo.toml').read_text(encoding='utf-8'), encoding='utf-8'
    )
    for name in files:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('a   =   1\n', encoding='utf-8')
    crlf = 'true' if os.linesep == '\r\n' else 'false'
    completed = run_command(
        command=[taplo, 'format', '--check', '--option', f'crlf={crlf}'],
        environment=dict(os.environ),
        timeout_seconds=60,
        capture_output=OutputCapture.TOGETHER,
        working_directory=folder,
    )
    return completed.returncode


def test_taplo_checks_a_badly_formatted_file_outside_the_environments(tmp_path):
    """The control: taplo does check this kind of folder, and fails a badly formatted file."""
    assert taplo_check_exit_status(folder=tmp_path, files=['services/project/checked.toml']) != 0


def test_taplo_leaves_a_nested_projects_environment_alone(tmp_path):
    """A badly formatted TOML file in a nested .venv or .nox is not checked.

    taplo does not follow .gitignore, and services/ai-service/.venv (made by nox -s
    lint-ai-service) holds installed packages' TOML that fails the check: the excludes must match
    at any depth, not only at the root. The folder holds only those files (and the settings), so
    exit status 0 means taplo skipped them; the control test above shows it checks others.
    """
    exit_status = taplo_check_exit_status(
        folder=tmp_path,
        files=[
            'services/project/.venv/lib/package/hidden.toml',
            'services/project/.nox/session/hidden.toml',
        ],
    )

    assert exit_status == 0


SOUND_RENDER_FIXTURE = 'tests/audio/fixtures/engine_sound_renders.toml'


def test_taplo_leaves_the_files_the_engine_writes_alone():
    """Every actual sprite file and the sound render fixture match a taplo exclude pattern.

    The engine is their one writer and tests require its exact bytes; ``taplo format`` stripped the
    blank line from 150 sprite files and expanded the render fixture
    (bugs/2026-12-08-taplo-format-rewrites-engine-written-files.md). A new sprite file outside the
    covered paths fails here, not 212 tests later.
    """
    configuration = tomllib.loads((PROJECT_ROOT / '.taplo.toml').read_text(encoding='utf-8'))
    patterns = configuration['exclude']
    engine_written_files = [
        repository_sprite_file_id(sprite_file) for sprite_file in REPOSITORY_ACTUAL_SPRITE_FILES
    ]
    engine_written_files.append(SOUND_RENDER_FIXTURE)

    left_to_taplo = [
        relative
        for relative in engine_written_files
        if not any(PurePosixPath(relative).full_match(pattern) for pattern in patterns)
    ]

    assert engine_written_files
    assert left_to_taplo == []


def _taplo_leaves_unchanged(*, taplo: str, files: list[str], crlf: bool) -> bool:
    """Say whether ``taplo format --check`` passes the files, run from the repository's root.

    Only its exit status is read (bugs/2026-12-19-taplo-drops-its-report-under-load.md).
    """
    completed = run_command(
        command=[taplo, 'format', '--check', '--option', f'crlf={str(crlf).lower()}', *files],
        environment=dict(os.environ),
        timeout_seconds=120,
        capture_output=OutputCapture.TOGETHER,
        working_directory=PROJECT_ROOT,
    )
    return completed.returncode == 0


class TrackedTomlFiles(BaseModel):
    """The tracked TOML files taplo formats, sorted by what the format hook does to each.

    The hook (``noxfile._format_toml``) runs ``taplo format`` with no options: LF line endings, the
    working tree's files. So a file committed with CRLF is rewritten whatever its content.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    committed_with_crlf: list[str]
    deleted_in_the_working_tree: list[str]
    to_check_with_lf: list[str]
    to_check_with_crlf: list[str]


def tracked_toml_files_taplo_formats(*, repository: Path, patterns: list[str]) -> TrackedTomlFiles:
    """Sort a repository's tracked TOML files outside taplo's excludes by their line endings.

    Read from ``git ls-files --eol`` (the index's line ending and the working tree's, per file),
    never from the files: a tracked file deleted in the working tree has no bytes to read, and the
    index's ending is what was committed, whatever the checkout's ``text=auto`` conversion made of
    it (a Windows checkout has CRLF in the working tree of an LF commit, which is no defect).

    Returns:
        The files: committed with CRLF or mixed endings (the hook rewrites them to LF), deleted
        in the working tree (the hook has nothing to format, so they are left out of the check),
        and the rest to check, with the working tree's own ending so that is never what taplo
        objects to.

    """
    listing = git(repository=repository, arguments=['ls-files', '--eol', '-z', '--', '*.toml'])
    committed_with_crlf: list[str] = []
    deleted: list[str] = []
    with_lf: list[str] = []
    with_crlf: list[str] = []
    for entry in listing.split('\0'):
        if not entry:
            continue
        description, _, relative = entry.partition('\t')
        if any(PurePosixPath(relative).full_match(pattern) for pattern in patterns):
            continue
        index_ending, working_ending = description.split()[:2]
        if working_ending == 'w/':
            deleted.append(relative)
        elif index_ending in {'i/crlf', 'i/mixed'}:
            committed_with_crlf.append(relative)
        elif working_ending == 'w/crlf':
            with_crlf.append(relative)
        else:
            with_lf.append(relative)
    return TrackedTomlFiles(
        committed_with_crlf=committed_with_crlf,
        deleted_in_the_working_tree=deleted,
        to_check_with_lf=with_lf,
        to_check_with_crlf=with_crlf,
    )


def test_the_tracked_toml_files_are_sorted_by_what_the_format_hook_does(tmp_path):
    """CRLF in the commit is a rewrite, a deleted file is left out, working tree endings follow."""
    git(repository=tmp_path, arguments=['init', '--quiet'])
    git(repository=tmp_path, arguments=['config', 'core.autocrlf', 'false'])
    (tmp_path / '.gitattributes').write_text('*.toml -text\n', encoding='utf-8', newline='')
    for name, content in [
        ('lf.toml', b'a = 1\n'),
        ('crlf.toml', b'a = 1\r\n'),
        ('mixed.toml', b'a = 1\r\nb = 2\n'),
        ('deleted.toml', b'a = 1\n'),
        ('excluded.toml', b'a = 1\r\n'),
    ]:
        (tmp_path / name).write_bytes(content)
    git(repository=tmp_path, arguments=['add', '--all'])
    (tmp_path / 'deleted.toml').unlink()

    files = tracked_toml_files_taplo_formats(repository=tmp_path, patterns=['excluded.toml'])

    assert files == TrackedTomlFiles(
        committed_with_crlf=['crlf.toml', 'mixed.toml'],
        deleted_in_the_working_tree=['deleted.toml'],
        to_check_with_lf=['lf.toml'],
        to_check_with_crlf=[],
    )


def test_a_checkout_with_crlf_of_an_lf_commit_is_checked_with_its_own_ending(tmp_path):
    """An LF commit whose working tree has CRLF (a Windows checkout) is judged as it is there."""
    git(repository=tmp_path, arguments=['init', '--quiet'])
    git(repository=tmp_path, arguments=['config', 'core.autocrlf', 'false'])
    (tmp_path / 'file.toml').write_bytes(b'a = 1\n')
    git(repository=tmp_path, arguments=['add', '--all'])
    (tmp_path / 'file.toml').write_bytes(b'a = 1\r\n')

    files = tracked_toml_files_taplo_formats(repository=tmp_path, patterns=[])

    assert files.to_check_with_crlf == ['file.toml']
    assert files.committed_with_crlf == []


def test_taplo_would_rewrite_no_tracked_toml_file_it_formats():
    """Every tracked TOML file outside taplo's excludes is already in taplo's format.

    The format hook (``nox -s format``, pre-push) rewrites any it isn't in. A file written by its
    own writer, whose exact text a test requires, then fails that test, in the gate rather than
    here: the sprite fingerprints did (bugs/2026-12-21-taplo-rewrote-the-sprite-fingerprints.md),
    after the sprite files and the sound render fixture
    (bugs/2026-12-08-taplo-format-rewrites-engine-written-files.md). Judged by what taplo does to
    the committed files, so a new writer's file is caught without anyone listing it: exclude it
    (``.taplo.toml``), or make its writer produce taplo's format. The hook runs ``taplo format``
    with its default, LF, so a file committed with CRLF is rewritten and fails here
    (``tracked_toml_files_taplo_formats``); the rest are checked with the working tree's own line
    ending, so a checkout's line endings are never what taplo objects to. A tracked file deleted
    in the working tree is left out: the hook has nothing to format, and it is not a defect of
    the repository's files.
    """
    taplo = installed_taplo()
    configuration = tomllib.loads((PROJECT_ROOT / '.taplo.toml').read_text(encoding='utf-8'))
    tracked = tracked_toml_files_taplo_formats(
        repository=PROJECT_ROOT, patterns=configuration['exclude']
    )
    by_line_ending = {False: tracked.to_check_with_lf, True: tracked.to_check_with_crlf}

    # One run per line ending; only when one fails is each of its files run alone, to name them
    rewritten = [
        relative
        for crlf, files in by_line_ending.items()
        if files and not _taplo_leaves_unchanged(taplo=taplo, files=files, crlf=crlf)
        for relative in files
        if not _taplo_leaves_unchanged(taplo=taplo, files=[relative], crlf=crlf)
    ]

    assert tracked.to_check_with_lf or tracked.to_check_with_crlf
    assert tracked.committed_with_crlf == []
    assert rewritten == []


# Every Linux job's memory guard limit, in MiB (tests/memory_guard.py; the owner, 2026-11-23)
LINUX_MEMORY_LIMIT_MB = 1500


def test_the_linux_and_raspberry_pi_jobs_set_the_memory_limit():
    """The Linux job (2 GB, serial) stops a run past 1500 MiB, naming the test (memory_guard.py).

    So does the Raspberry Pi's (real hardware, 3.7 GB with its desktop): one limit for every
    Linux job (the owner, 2026-11-19). 1500 from 2026-11-23 (the owner): with every machine
    collecting the whole suite (#286), the Linux machines peaked at 1335, 1226 and 1240 MiB
    (job 5115), too near 1400 for a slab that swings about 120 MiB a run. Since 2026-12-10 each
    machine imports only its own test files and the dealt ones (about 320 MiB less on macOS);
    lowering the limit again waits for CI's peaks, an owner call. The macOS and Windows
    jobs have the memory, and the plugin needs Linux's ``/proc/self/statm`` anyway. The Linux
    job's resource class and worker count stay as they were.
    """
    linux_jobs = jobs_that_run_tests(platform_marker=LINUX_IMAGE_MARKER)

    # Every test job on the Linux image, so a new one can't miss them
    assert set(linux_jobs) == {'test-python-3-15-linux'}
    limit = f'      GLITCHYGAMES_TEST_RSS_LIMIT_MB: "{LINUX_MEMORY_LIMIT_MB}"\n'
    assert limit in raspberry_pi_job()
    for name, job in linux_jobs.items():
        assert limit in job, name
        assert '    resource_class: small\n' in job, name
        assert '      PYTEST_WORKERS: "0"\n' in job, name


class LoggingRecordingSession(RecordingSession):
    """A recording session that also takes the session's log lines and refusals."""

    def log(self, message: str) -> None:
        """Ignore a log line."""

    def error(self, message: str) -> NoReturn:
        """Fail as nox would.

        Raises:
            AssertionError: Always, with the message.

        """
        raise AssertionError(message)


class LinuxCiSession(LoggingRecordingSession):
    """A recording session whose git commands answer as a worktree on branch feature/x would."""

    def __init__(self, *, tmp_path: Path) -> None:
        """Answer from ``tmp_path``: its temporary directory, and the repository's git directory."""
        super().__init__(posargs=[])
        self.tmp_path = tmp_path
        self.answers = {
            ('rev-parse', '--git-common-dir'): f'{tmp_path / "repository.git"}\n',
            ('symbolic-ref', '--quiet', '--short', 'HEAD'): 'feature/x\n',
            ('remote', 'get-url', 'origin'): 'https://example.com/glitchygames.git\n',
            ('ls-files', '--stage'): (
                '100644 1111 0\tREADME.md\n160000 2222 0\tthird_party/pygame-ce\n'
            ),
            ('ls-files', '-z', '--cached', '--others', '--exclude-standard'): (
                'README.md\0third_party/pygame-ce\0deleted.py\0README.md\0'
            ),
            ('rev-parse', 'HEAD'): 'abc123\n',
        }

    def run(self, *command: str, **options: object) -> str | None:  # type: ignore[override]
        """Record the command; answer a git command as the worktree would.

        Returns:
            The git command's output, else None.

        """
        super().run(*command, **options)
        if command[0] == 'git':
            return self.answers[command[1:]]
        return None

    def create_tmp(self) -> str:
        """Return the session's temporary directory.

        Returns:
            Its path.

        """
        return str(self.tmp_path)


def test_the_linux_ci_session_runs_the_linux_job_with_its_memory(tmp_path, monkeypatch):
    """``nox -s test-linux-ci``: the job's amd64 image, 2 GB without swap, 1 CPU, its environment.

    Read from .circleci/continue_config.yml, so a change to the job changes the session too.
    """
    import noxfile

    monkeypatch.setattr(noxfile, '_LINUX_CI_RESULTS', tmp_path / 'linux-ci')
    session = LinuxCiSession(tmp_path=tmp_path)

    noxfile.test_linux_ci(session)

    docker_run = next(command for command in session.commands if command[:2] == ('docker', 'run'))
    python_version = pipeline_parameter_default(name='PYTHON_VERSION')
    assert f'cimg/python:{python_version}' in docker_run
    assert {'--memory=2g', '--memory-swap=2g', '--cpus=1', '--platform=linux/amd64'} <= set(
        docker_run
    )
    environment = {
        docker_run[index + 1] for index, argument in enumerate(docker_run) if argument == '--env'
    }
    assert {
        'PYTEST_WORKERS=0',
        f'GLITCHYGAMES_TEST_RSS_LIMIT_MB={LINUX_MEMORY_LIMIT_MB}',
        'CI=true',
        'CIRCLECI=true',
    } <= environment
    # The job is split across CircleCI's machines; a local run is one machine, the whole suite
    assert not any(variable.startswith('GLITCHYGAMES_TEST_SPLIT=') for variable in environment)
    script = docker_run[-1]
    uv_version = pipeline_parameter_default(name='UV_VERSION')
    nox_version = pipeline_parameter_default(name='NOX_VERSION')
    assert f'https://astral.sh/uv/{uv_version}/install.sh' in script
    assert f'\nuv python install "{python_version}"\n' in script
    # The job's own apt packages, read from it, so the two can't drift
    job_packages = noxfile._linux_ci_job_packages(
        configuration=CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    )
    assert f'sudo apt-get install -y -qq {shlex.join(job_packages)} > /dev/null' in script
    nox_installed = script.index(f'uv tool install "nox[uv]=={nox_version}"')
    runs = [script.index(f'nox -s test-{python} || status=1') for python in noxfile.TEST_PYTHONS]
    assert nox_installed < runs[0]
    assert runs == sorted(runs)
    for python in noxfile.TEST_PYTHONS:
        assert f'cp -r test-results/. /results/test-{python}/' in script
    assert 'uvx' not in script
    assert (tmp_path / 'linux-ci').is_dir()


def test_the_linux_ci_session_copies_what_git_would_commit_from_a_worktree(tmp_path, monkeypatch):
    """Tracked and untracked-not-ignored files only, no submodule; .git from the git directory.

    A worktree's .git names the repository's git directory on this machine, so that directory is
    mounted at its own path and the clone is made from it; HEAD is the worktree's, on its branch.
    """
    import noxfile

    monkeypatch.setattr(noxfile, '_LINUX_CI_RESULTS', tmp_path / 'linux-ci')
    session = LinuxCiSession(tmp_path=tmp_path)

    noxfile.test_linux_ci(session)

    docker_run = next(command for command in session.commands if command[:2] == ('docker', 'run'))
    repository = tmp_path / 'repository.git'
    assert f'{repository}:{repository}:ro' in docker_run
    assert (tmp_path / 'files').read_bytes() == b'README.md\0'
    script = docker_run[-1]
    # Quoted as the noxfile quotes it (a Windows path's backslashes need quotes)
    assert f'git clone --quiet --no-checkout {shlex.quote(str(repository))} ' in script
    assert 'git update-ref refs/heads/feature/x abc123' in script
    assert 'git symbolic-ref HEAD refs/heads/feature/x' in script
    assert 'git remote set-url origin https://example.com/glitchygames.git' in script
    assert '--exclude' not in script


def test_an_environment_line_the_session_cannot_read_is_refused():
    """An unquoted value would be left out of the container without a word: refused instead."""
    import noxfile

    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8').replace(
        '      PYTEST_WORKERS: "0"\n', '      PYTEST_WORKERS: 0\n'
    )

    with pytest.raises(ValueError, match=r"cannot read .*'PYTEST_WORKERS: 0'"):
        noxfile._linux_ci_job_settings(configuration=configuration)


SBOM_PATH = PROJECT_ROOT / 'docs' / 'sbom.cyclonedx.json'


def macos_job() -> str:
    """Return the macOS job's text in the CircleCI configuration.

    Returns:
        From its name to the next job's (the Linux one).

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    return configuration[
        configuration.index('\n  test-python-3-15-macos:\n') : configuration.index(
            '\n  test-python-3-15-linux:\n'
        )
    ]


def test_circleci_pins_the_syft_that_wrote_the_committed_sbom():
    """CI's syft is the one named in docs/sbom.cyclonedx.json: another would write another SBOM."""
    sbom = json.loads(SBOM_PATH.read_text(encoding='utf-8'))
    syft_versions = [
        tool['version']
        for tool in sbom['metadata']['tools']['components']
        if tool['name'] == 'syft'
    ]

    assert syft_versions == [pipeline_parameter_default(name='SYFT_VERSION')]


# The Linux job that runs every check whose answer is the same on every OS (format, lint with
# the docs build, the type checkers, the security scan), beside the test jobs
CHECKS_JOB = 'checks-linux'
LINUX_IMAGE = '    docker:\n      - image: cimg/python:<< pipeline.parameters.PYTHON_VERSION >>\n'
# The release architectures the Linux job's syft and grype are pinned for: CircleCI's Docker
# executors (x86_64) and Linux on ARM
SUPPLY_CHAIN_ARCHITECTURES = ('AMD64', 'ARM64')
# The operating systems pinned too: Linux for CircleCI, Darwin for the Mac development installs
# (scripts/supply_chain_tools.py), each checked against its pinned SHA-256
SUPPLY_CHAIN_OPERATING_SYSTEMS = ('LINUX', 'DARWIN')


def nox_steps_of(job: str) -> list[str]:
    """Return a job's nox steps (the commands named ``nox-...``), in order.

    Returns:
        The steps' command names.

    """
    return re.findall(r'^      - (nox-[a-z-]+):?$', job, flags=re.MULTILINE)


def test_the_macos_job_runs_only_what_is_there_for_a_mac():
    """The macOS job keeps the tests, the timer report, the benchmarks and the build alone.

    The owner, 2026-11-22 (through the coordinator): every non-test check ran on the one macOS
    machine, at 200 credits a minute, one macOS job at a time (job 5021: 1,601 s, 558 of them
    lint). The timer report explains the macOS tests' timings, the benchmarks keep their history
    on one hardware, and the build is the macOS binary.
    """
    job = macos_job()

    assert nox_steps_of(job) == [
        'nox-timer-report',
        'nox-test',
        'nox-performance-test',
        'nox-build',
    ]
    assert 'install-supply-chain-tools' not in job


def test_the_checks_run_on_a_large_linux_container_beside_the_tests():
    """Format, lint (with the docs build), types, the AI service's checks, the security scan: Linux.

    large (4 CPUs, 8 GB): the strict docs build was killed for memory at 4 GB (deploy-docs).
    Beside the tests: it waits for no job, and runs only where the tests do (test-scope all).
    """
    job = circleci_job_definition(name=CHECKS_JOB)

    assert job.startswith(LINUX_IMAGE)
    assert '    resource_class: large\n' in job
    assert nox_steps_of(job) == [
        'nox-format',
        'nox-lint',
        'nox-static-analysis',
        'nox-lint-ai-service',
        'nox-test-ai-service',
        'nox-security-scan',
    ]
    assert job.index('      - install-supply-chain-tools-linux\n') < job.index(
        '      - nox-security-scan\n'
    )
    assert workflow_entries()[CHECKS_JOB] == {
        'job': CHECKS_JOB,
        'filters': TEST_SCOPE_FILTER.format(scope='all'),
    }


def test_the_lint_step_allows_30_minutes_of_silence():
    """The strict docs build inside nox -s lint can go quiet for minutes while graphs generate.

    checks-linux (#285 moved the docs build there) was killed on #261's job 5089: "Too long with
    no output (exceeded 10m0s)" during mkdocs build --strict.
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    step = configuration.split('\n  nox-lint:\n', 1)[1].split('\n\n', 1)[0]

    assert '          no_output_timeout: 30m\n' in step
    assert step.index('no_output_timeout') < step.index('nox -s lint')


def test_the_format_check_changes_no_file(mocker):
    """The format-check session fails on a formatting difference and rewrites nothing.

    CI's "Format check" ran nox -s format, which formats in place and so always passed (found
    2026-11-23): a check never runs a fixer.
    """
    import noxfile

    mocker.patch.object(noxfile, '_taplo_has_no_wheel', return_value=False)
    session = RecordingSession(posargs=[])

    noxfile.format_check(session)

    ruff_formats = [command for command in session.commands if command[:2] == ('ruff', 'format')]
    import_sorts = [command for command in session.commands if command[:2] == ('ruff', 'check')]
    assert ruff_formats
    assert import_sorts
    for command in ruff_formats:
        assert '--check' in command, command
    for command in import_sorts:
        assert command[2:4] == ('--select', 'I'), command
        assert '--fix' not in command, command
    assert ('taplo', 'format', '--check') in session.commands
    assert {command[-1] for command in ruff_formats} == set(noxfile._CODE_DIRS)


def test_ci_checks_the_formatting_without_rewriting_it():
    """CI's format step runs the check session, never the formatter."""
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    step = configuration.split('\n  nox-format:\n', 1)[1].split('\n\n', 1)[0]

    assert step.rstrip().endswith('\n            nox -s format-check')
    assert re.search(r'nox -s format$', configuration, flags=re.MULTILINE) is None


def test_ci_builds_the_docs_once_outside_their_deploy():
    """One strict docs build per pipeline: lint's (job 5021 built them twice, 553 s and 124 s).

    nox -s lint builds the docs (the local pre-push lint hook keeps them), so no job runs
    lint-docs beside it.
    """
    import noxfile

    jobs = circleci_job_texts()
    docs_builds = [
        name
        for name in workflow_jobs()
        if name != 'deploy-docs'
        for step in nox_steps_of(jobs[name])
        if step in {'nox-lint', 'nox-lint-docs'}
    ]

    assert docs_builds == [CHECKS_JOB]
    assert '_lint_docs(session)' in inspect.getsource(noxfile.lint_all)
    assert 'nox-lint-docs' not in CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')


@pytest.mark.parametrize('tool', ['SYFT', 'GRYPE'])
def test_circleci_pins_syft_and_grype_with_checksums(tool):
    """Each is pinned to an exact version and the SHA-256 of each Linux and Darwin tarball."""
    assert re.fullmatch(r'\d+\.\d+\.\d+', pipeline_parameter_default(name=f'{tool}_VERSION'))
    hashes = {
        (operating_system, architecture): pipeline_parameter_default(
            name=f'{tool}_{operating_system}_{architecture}_SHA256'
        )
        for operating_system in SUPPLY_CHAIN_OPERATING_SYSTEMS
        for architecture in SUPPLY_CHAIN_ARCHITECTURES
    }
    for pinned_hash in hashes.values():
        assert re.fullmatch(r'[0-9a-f]{64}', pinned_hash)
    # Four different tarballs: a hash copied from another platform's line would never match
    assert len(set(hashes.values())) == len(hashes)


def test_circleci_installs_syft_and_grype_checked_before_the_security_scan():
    """The pinned releases are checksummed before extraction, and installed before the scan."""
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')

    assert 'https://github.com/anchore/${tool}/releases/download/v${version}/${archive}' in (
        configuration
    )
    assert configuration.index('sha256sum -c -') < configuration.index('tar -xzf')
    for tool in ('SYFT', 'GRYPE'):
        for architecture in SUPPLY_CHAIN_ARCHITECTURES:
            assert f'<< pipeline.parameters.{tool}_LINUX_{architecture}_SHA256 >>' in (
                configuration
            )
    # The Linux install step uses the Linux hashes alone: the Darwin ones are for the Mac's .envrc
    assert (
        '_DARWIN_'
        not in configuration[configuration.index('install-supply-chain-tools-linux:') :].split(
            'nox-security-scan:'
        )[0]
    )
    # No other installer: never the newest release, never an unchecked script
    assert 'install.sh | sh -s' not in configuration
    assert 'raw.githubusercontent.com/anchore' not in configuration


def test_nothing_runs_safety_or_pip_audit():
    """The scanners syft and grype replaced (the owner, 2026-10-28) are run by nothing."""
    import noxfile

    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8').lower()
    hooks = (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8').lower()
    sessions = Path(noxfile.__file__).read_text(encoding='utf-8')

    for text in (configuration, hooks):
        assert 'safety' not in text
        assert 'pip-audit' not in text
    # The nox sessions' commands: never either tool's executable
    assert "'safety'" not in sessions
    assert "'pip-audit'" not in sessions


class SecurityScanSession(LoggingRecordingSession):
    """A recording security-scan session: warnings kept, git and the lock listing answered."""

    def __init__(
        self, *, git_status: str, lock_files: str = '', lock_files_stderr: str = ''
    ) -> None:
        """Answer ``git status --porcelain`` and ``scripts.lock_files`` with these."""
        super().__init__(posargs=[])
        self.git_status = git_status
        self.lock_files = lock_files or lock_listing(['uv.lock'])
        self.lock_files_stderr = lock_files_stderr
        self.warnings: list[str] = []
        self.virtualenv = type(
            'Virtualenv', (), {'location': '/checkout/.nox/security-scan-3-15'}
        )()
        # What `syft version` and `grype version` report: the pins unless a test says otherwise
        self.reported_versions = {
            tool: pipeline_parameter_default(name=f'{tool.upper()}_VERSION')
            for tool in ('syft', 'grype')
        }

    def warn(self, message: str) -> None:
        """Keep a warning."""
        self.warnings.append(message)

    def run(self, *command: str, **options: object) -> str | None:  # type: ignore[override]
        """Record the command; answer git status and the lock file listing.

        Returns:
            The git status output for a git command, the listing for ``scripts.lock_files``,
            else None.

        """
        super().run(*command, **options)
        if command[:4] == PINNED_VERSION_COMMAND:
            return pipeline_parameter_default(name=f'{command[4].upper()}_VERSION') + '\n'
        if command[1:] == ('version',) and command[0] in self.reported_versions:
            version = self.reported_versions[command[0]]
            return f'Application:   {command[0]}\nVersion:       {version}\n'
        if command == LOCK_FILES_COMMAND:
            # As nox does: a silent run captures standard error with standard output unless
            # it is given its own stderr (None: the terminal's)
            stderr_apart = 'stderr' in options and options['stderr'] is None
            return self.lock_files if stderr_apart else self.lock_files_stderr + self.lock_files
        return self.git_status if command[0] == 'git' else None


def tools_on_path(*, mocker, present: set[str]) -> None:
    """Replace noxfile's own ``shutil`` so only ``present`` tools are found on PATH."""
    import noxfile

    mocker.patch.object(
        noxfile,
        'shutil',
        SimpleNamespace(which=lambda name: f'/usr/local/bin/{name}' if name in present else None),
    )


# How security-scan reads a tool's pinned version (scripts/supply_chain_tools.py)
PINNED_VERSION_COMMAND = ('python', '-m', 'scripts.supply_chain_tools', 'pinned')
# What it runs first: each tool's pin, then the tool's own report, before the SBOM is written
VERSION_CHECK_COMMANDS = [
    (*PINNED_VERSION_COMMAND, 'syft'),
    ('syft', 'version'),
    (*PINNED_VERSION_COMMAND, 'grype'),
    ('grype', 'version'),
]
# How security-scan lists every lock file git tracks (scripts/lock_files.py)
LOCK_FILES_COMMAND = ('python', '-m', 'scripts.lock_files')
# security-scan's bandit runs: every check at medium and up, then B101 (assert_used) alone
BANDIT_RUNS = 2
SECURITY_SCAN_COMMANDS = [
    (
        'python',
        '-m',
        'scripts.generate_sbom',
        '--lock',
        'uv.lock',
        '--output',
        'docs/sbom.cyclonedx.json',
    ),
    ('git', 'status', '--porcelain', '--', 'docs/sbom.cyclonedx.json'),
    (
        'grype',
        'sbom:docs/sbom.cyclonedx.json',
        '--fail-on',
        'high',
        '--config',
        '.grype.yaml',
    ),
    (
        'python',
        '-m',
        'scripts.check_licenses',
        '--sbom',
        'docs/sbom.cyclonedx.json',
        '--lock',
        'uv.lock',
    ),
    LOCK_FILES_COMMAND,
]


def test_the_security_scan_runs_bandit_then_the_sbom_grype_and_licenses(mocker, monkeypatch):
    """Bandit (medium and up, then B101 alone), the SBOM from uv.lock, grype on it, its licenses."""
    import noxfile

    tools_on_path(mocker=mocker, present={'syft', 'grype'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(git_status='')

    noxfile.security_scan(session)

    commands = [command for command in session.commands if command[0] != 'uv']
    medium_and_up, asserts_only = commands[:BANDIT_RUNS]
    assert medium_and_up[:5] == ('bandit', '-c', 'pyproject.toml', '-ll', '-ii')
    # An assert outside tests fails at any severity (B101 is low, which -ll would hide)
    assert asserts_only[:5] == ('bandit', '-c', 'pyproject.toml', '-t', 'B101')
    assert '-ll' not in asserts_only
    assert asserts_only[asserts_only.index('-r') + 1 :] == tuple(noxfile._SOURCE_PACKAGE_DIRS)
    assert commands[BANDIT_RUNS:] == [*VERSION_CHECK_COMMANDS, *SECURITY_SCAN_COMMANDS]
    assert session.warnings == []


def test_sbom_drift_fails_the_scan_after_grype_and_the_license_check(mocker, monkeypatch):
    """A regenerated SBOM that differs from the committed one fails, once both scans have run."""
    import noxfile

    tools_on_path(mocker=mocker, present={'syft', 'grype'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(git_status=' M docs/sbom.cyclonedx.json\n')

    with pytest.raises(AssertionError, match='differs from the committed one'):
        noxfile.security_scan(session)

    assert [command for command in session.commands if command[0] != 'uv'][BANDIT_RUNS:] == [
        *VERSION_CHECK_COMMANDS,
        *SECURITY_SCAN_COMMANDS,
    ]
    assert session.warnings == ['SBOM drift: M docs/sbom.cyclonedx.json']


@pytest.mark.parametrize('tool', ['syft', 'grype'])
def test_a_tool_that_is_not_the_pinned_version_refuses_before_the_sbom_is_written(
    mocker, monkeypatch, tool
):
    """A syft or grype other than CircleCI's pin fails naming both versions, writing nothing.

    The bug (2026-12-27): Homebrew's syft 1.58.0 rewrote docs/sbom.cyclonedx.json while CircleCI
    pins 1.57.1, so the committed SBOM named a syft CI never runs.
    """
    import noxfile

    tools_on_path(mocker=mocker, present={'syft', 'grype'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(git_status='')
    pinned = session.reported_versions[tool]
    session.reported_versions[tool] = '9.99.9'

    with pytest.raises(AssertionError) as refusal:
        noxfile.security_scan(session)

    assert str(refusal.value).startswith(f'{tool} on PATH is 9.99.9 but CircleCI pins {pinned}')
    assert 'direnv allow' in str(refusal.value)
    commands = [command for command in session.commands if command[0] != 'uv']
    # Nothing past bandit and the version checks ran: no SBOM was written, nothing scanned
    assert not any('scripts.generate_sbom' in command for command in commands)
    assert 'grype' not in [command[0] for command in commands if command[1:2] != ('version',)]


def test_a_tool_that_reports_no_version_refuses(mocker, monkeypatch):
    """A tool whose output holds no ``Version:`` line is no pinned version."""
    import noxfile

    tools_on_path(mocker=mocker, present={'syft', 'grype'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(git_status='')
    session.reported_versions['syft'] = ''

    with pytest.raises(AssertionError, match='syft on PATH is of no version I can read'):
        noxfile.security_scan(session)


def test_missing_syft_or_grype_is_skipped_locally(mocker, monkeypatch):
    """Locally, bandit still runs and the supply-chain scan is skipped with a warning."""
    import noxfile

    tools_on_path(mocker=mocker, present={'syft'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(git_status='')

    noxfile.security_scan(session)

    assert [command[0] for command in session.commands if command[0] != 'uv'] == [
        'bandit'
    ] * BANDIT_RUNS
    assert len(session.warnings) == 1
    assert session.warnings[0].startswith('grype not found on PATH')


@pytest.mark.parametrize('variable', ['CI', 'CIRCLECI'])
def test_missing_syft_or_grype_fails_in_ci(mocker, monkeypatch, variable):
    """In CI a scan that cannot run is a failure, never a silent pass."""
    import noxfile

    tools_on_path(mocker=mocker, present=set())
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    monkeypatch.setenv(variable, 'true')
    session = SecurityScanSession(git_status='')

    with pytest.raises(AssertionError, match='syft and grype not found on PATH'):
        noxfile.security_scan(session)


def lock_listing(lock_files: list[str]) -> str:
    """Return ``python -m scripts.lock_files``' answer for these lock files.

    Returns:
        Its JSON, each lock with the uv project to sync for it.

    """
    from scripts.lock_files import uv_project_to_sync

    return json.dumps([
        {'lock': lock_file, 'uv_project': uv_project_to_sync(lock_file)} for lock_file in lock_files
    ])


def git_tracked_lock_files(*, repository: Path) -> list[str]:
    """Return every file git tracks in a repository whose name is a lock file's, sorted.

    What a lock file is comes from scripts/lock_files.py's one definition (``is_lock_file``), the
    scan's own, so the scan and this test agree on it; the listing is this test's own
    ``git ls-files``.

    Returns:
        Their repository-relative paths.

    """
    from scripts.lock_files import is_lock_file

    tracked = git(repository=repository, arguments=['ls-files', '-z']).split('\0')
    return sorted(path for path in tracked if path and is_lock_file(PurePosixPath(path)))


def lock_files_not_license_checked(
    *, lock_files: list[str], commands: list[tuple[str, ...]]
) -> list[str]:
    """Return the lock files whose licenses a security-scan run did not check.

    A lock is checked when the run wrote an SBOM from it (scripts.generate_sbom ``--lock``) and
    ran scripts.check_licenses on that SBOM, naming the lock.

    Returns:
        The lock files not checked, in the order given.

    """
    unchecked = []
    for lock_file in lock_files:
        written = sboms_written_from(lock_file=lock_file, commands=commands)
        checked = any(
            command[:3] == ('python', '-m', 'scripts.check_licenses')
            and {'--sbom', '--lock'} <= set(command)
            and option_value(command, '--sbom') in written
            and option_value(command, '--lock') == lock_file
            for command in commands
        )
        if not checked:
            unchecked.append(lock_file)
    return unchecked


def sboms_written_from(*, lock_file: str, commands: list[tuple[str, ...]]) -> set[str]:
    """Return the SBOMs a security-scan run wrote from a lock (scripts.generate_sbom ``--lock``).

    Returns:
        Their ``--output`` paths.

    """
    return {
        option_value(command, '--output')
        for command in commands
        if command[:3] == ('python', '-m', 'scripts.generate_sbom')
        and {'--lock', '--output'} <= set(command)
        and option_value(command, '--lock') == lock_file
    }


def lock_files_not_grype_scanned(
    *, lock_files: list[str], commands: list[tuple[str, ...]]
) -> list[str]:
    """Return the lock files a security-scan run did not scan with grype by .grype.yaml's rules.

    A lock is scanned when grype ran on an SBOM written from it, failing on high and up, with the
    one .grype.yaml (the rules the root lock's scan has).

    Returns:
        The lock files not scanned, in the order given.

    """
    unscanned = []
    for lock_file in lock_files:
        written = sboms_written_from(lock_file=lock_file, commands=commands)
        scanned = any(
            command == ('grype', f'sbom:{sbom}', '--fail-on', 'high', '--config', '.grype.yaml')
            for command in commands
            for sbom in written
        )
        if not scanned:
            unscanned.append(lock_file)
    return unscanned


def security_scan_commands(*, mocker, monkeypatch, lock_files: str) -> list[tuple[str, ...]]:
    """Run security-scan with syft and grype present and the lock listing answered.

    Returns:
        Every command it ran.

    """
    import noxfile

    tools_on_path(mocker=mocker, present={'syft', 'grype'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(git_status='', lock_files=lock_files)
    noxfile.security_scan(session)
    return session.commands


def test_the_security_scan_checks_the_licenses_of_every_lock_file_git_tracks(mocker, monkeypatch):
    """The invariant: every tracked lock file, by git ls-files, is license-checked and scanned.

    The listing the scan acts on is scripts/lock_files.py's own, run on this repository; a lock
    whose licenses are checked is grype-scanned too, by the same .grype.yaml (the owner,
    2026-12-21).
    """
    from scripts.lock_files import tracked_lock_files

    lock_files = git_tracked_lock_files(repository=PROJECT_ROOT)
    # Found on 2026-12-19, when the check covered only the root uv.lock
    assert {
        'uv.lock',
        'infra/uv.lock',
        'services/ai-service/uv.lock',
        'src/quicklook/Package.resolved',
    } <= set(lock_files)
    listing = lock_listing(tracked_lock_files(project_root=PROJECT_ROOT))

    commands = security_scan_commands(mocker=mocker, monkeypatch=monkeypatch, lock_files=listing)

    assert lock_files_not_license_checked(lock_files=lock_files, commands=commands) == []
    assert lock_files_not_grype_scanned(lock_files=lock_files, commands=commands) == []


def test_a_lock_file_planted_in_a_tree_is_checked_and_a_stale_listing_misses_it(
    mocker, monkeypatch, tmp_path: Path
):
    """A lock added anywhere is checked from git's listing; a list kept by hand would miss it."""
    from scripts.lock_files import tracked_lock_files

    git(repository=tmp_path, arguments=['init', '--quiet'])
    planted = ['uv.lock', 'tools/new-project/uv.lock', 'apple/Package.resolved']
    for relative_path in planted:
        (tmp_path / relative_path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative_path).write_text('', encoding='utf-8')
    git(repository=tmp_path, arguments=['add', '--', *planted])
    lock_files = git_tracked_lock_files(repository=tmp_path)
    listing = lock_listing(tracked_lock_files(project_root=tmp_path))

    from_git = security_scan_commands(mocker=mocker, monkeypatch=monkeypatch, lock_files=listing)
    by_hand = security_scan_commands(
        mocker=mocker, monkeypatch=monkeypatch, lock_files=lock_listing(['uv.lock'])
    )

    assert lock_files == sorted(planted)
    assert lock_files_not_license_checked(lock_files=lock_files, commands=from_git) == []
    assert lock_files_not_grype_scanned(lock_files=lock_files, commands=from_git) == []
    assert lock_files_not_license_checked(lock_files=lock_files, commands=by_hand) == [
        'apple/Package.resolved',
        'tools/new-project/uv.lock',
    ]
    assert lock_files_not_grype_scanned(lock_files=lock_files, commands=by_hand) == [
        'apple/Package.resolved',
        'tools/new-project/uv.lock',
    ]


def test_a_lock_license_checked_but_not_grype_scanned_is_found(mocker, monkeypatch):
    """The scanned check finds a lock whose licenses were checked but whose SBOM grype skipped.

    Planted on the scan's own commands: drop the grype run on infra/uv.lock's SBOM.
    """
    commands = security_scan_commands(
        mocker=mocker,
        monkeypatch=monkeypatch,
        lock_files=lock_listing(['infra/uv.lock', 'uv.lock']),
    )
    (infra_sbom,) = sboms_written_from(lock_file='infra/uv.lock', commands=commands)
    without_its_scan = [
        command for command in commands if command[:2] != ('grype', f'sbom:{infra_sbom}')
    ]

    assert (
        lock_files_not_license_checked(lock_files=['infra/uv.lock'], commands=without_its_scan)
        == []
    )
    assert lock_files_not_grype_scanned(lock_files=['infra/uv.lock'], commands=commands) == []
    assert lock_files_not_grype_scanned(
        lock_files=['infra/uv.lock'], commands=without_its_scan
    ) == ['infra/uv.lock']


def test_each_other_lock_is_synced_into_its_own_environment_then_scanned_and_checked(
    mocker, monkeypatch
):
    """A uv lock is synced, written with --environment, grype-scanned and checked; so is Swift's."""
    import noxfile

    commands = security_scan_commands(
        mocker=mocker,
        monkeypatch=monkeypatch,
        lock_files=lock_listing(['infra/uv.lock', 'src/quicklook/Package.resolved', 'uv.lock']),
    )

    folder = Path('/checkout/.nox/security-scan-3-15') / 'lock-files'
    infra_sbom = str(folder / 'infra/uv.lock' / 'sbom.cyclonedx.json')
    infra_environment = str(folder / 'infra/uv.lock' / 'environment')
    quicklook_sbom = str(folder / 'src/quicklook/Package.resolved' / 'sbom.cyclonedx.json')
    sync = (
        *('uv', 'sync', '--frozen', '--all-packages', '--all-extras', '--all-groups'),
        *('--project', 'infra', '--python', *noxfile.PINNED_PYTHONS),
    )
    assert commands[commands.index(LOCK_FILES_COMMAND) + 1 :] == [
        sync,
        (
            *('python', '-m', 'scripts.generate_sbom', '--lock', 'infra/uv.lock'),
            *('--output', infra_sbom, '--environment', infra_environment),
        ),
        ('grype', f'sbom:{infra_sbom}', '--fail-on', 'high', '--config', '.grype.yaml'),
        ('python', '-m', 'scripts.check_licenses', '--sbom', infra_sbom, '--lock', 'infra/uv.lock'),
        (
            *('python', '-m', 'scripts.generate_sbom', '--lock', 'src/quicklook/Package.resolved'),
            *('--output', quicklook_sbom),
        ),
        ('grype', f'sbom:{quicklook_sbom}', '--fail-on', 'high', '--config', '.grype.yaml'),
        (
            *('python', '-m', 'scripts.check_licenses', '--sbom', quicklook_sbom),
            *('--lock', 'src/quicklook/Package.resolved'),
        ),
    ]


def test_the_lock_sync_runs_isolated_into_its_own_environment(mocker, monkeypatch):
    """The caller's uv project variables are dropped; the environment is the lock's own."""
    import noxfile

    tools_on_path(mocker=mocker, present={'syft', 'grype'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(
        git_status='', lock_files=lock_listing(['infra/uv.lock', 'uv.lock'])
    )

    noxfile.security_scan(session)

    [sync] = [command for command in session.commands if command[:2] == ('uv', 'sync')][-1:]
    assert '--project' in sync
    environment = session.environments[sync]
    assert environment == {
        **noxfile._AI_SERVICE_ENVIRONMENT,
        'UV_PROJECT_ENVIRONMENT': str(
            Path('/checkout/.nox/security-scan-3-15')
            / 'lock-files'
            / 'infra/uv.lock'
            / 'environment'
        ),
    }
    assert session.options[sync]['external'] is True


UV_LOCKS_LISTING_COMMAND = "git ls-files --stage -- ':(glob)**/uv.lock' > test-results/uv-locks"
POSIX_UV_CACHE_KEY = 'uv-cache-v3-{{ arch }}-{{ checksum "test-results/uv-locks" }}'


def command_steps(*, configuration: dict[str, Any], name: str) -> list[Any]:
    """Return a reusable command's steps from the parsed CircleCI configuration.

    Returns:
        The steps, as YAML gives them.

    """
    return configuration['commands'][name]['steps']


def step_named(steps: list[Any], *, step: str) -> list[dict[str, Any]]:
    """Return the steps of one kind (``save_cache``, ``restore_cache``, ``run``), their bodies.

    Returns:
        Each such step's mapping, in order.

    """
    return [entry[step] for entry in steps if isinstance(entry, dict) and step in entry]


def test_the_posix_uv_cache_key_covers_every_uv_lock_the_scan_syncs():
    """Both posix uv cache steps key on every tracked uv.lock's blob, not the root's alone.

    security-scan syncs every tracked uv lock (infra/'s, the AI service's) for its license
    check, so a change to any of them must make a new cache. Read step by step: the restore
    command lists the locks before it restores, and the save command's own save_cache step has
    the same key.
    """
    from scripts.lock_files import LockKind, lock_kind, tracked_lock_files

    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    restore_steps = command_steps(configuration=configuration, name='restore-uv-cache-posix')
    save_steps = command_steps(configuration=configuration, name='save-uv-cache-posix')
    first_step = restore_steps[0]

    assert list(first_step) == ['run']
    assert UV_LOCKS_LISTING_COMMAND in first_step['run']['command']
    assert [step['keys'][0] for step in step_named(restore_steps, step='restore_cache')] == [
        POSIX_UV_CACHE_KEY
    ]
    assert [step['key'] for step in step_named(save_steps, step='save_cache')] == [
        POSIX_UV_CACHE_KEY
    ]
    pathspec = shlex.split(UV_LOCKS_LISTING_COMMAND)[4]
    listed = [
        line.split('\t', 1)[1]
        for line in git(
            repository=PROJECT_ROOT, arguments=['ls-files', '--stage', '--', pathspec]
        ).splitlines()
    ]
    assert sorted(listed) == [
        lock_file
        for lock_file in tracked_lock_files(project_root=PROJECT_ROOT)
        if lock_kind(PurePosixPath(lock_file)) is LockKind.UV
    ]


def test_every_job_that_saves_the_posix_uv_cache_restored_it_first():
    """The save's key reads test-results/uv-locks, which only the restore command writes."""
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    saving = 0

    for name, job in configuration['jobs'].items():
        steps = [step if isinstance(step, str) else next(iter(step)) for step in job['steps']]
        if 'save-uv-cache-posix' not in steps:
            continue
        saving += 1
        assert 'restore-uv-cache-posix' in steps, name
        assert steps.index('restore-uv-cache-posix') < steps.index('save-uv-cache-posix'), name

    assert saving


def test_a_warning_on_the_lock_listings_standard_error_is_not_read_as_its_json(mocker, monkeypatch):
    """Standard error goes to the terminal: the scan reads only the listing's JSON."""
    import noxfile

    tools_on_path(mocker=mocker, present={'syft', 'grype'})
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.delenv('CIRCLECI', raising=False)
    session = SecurityScanSession(
        git_status='',
        lock_files=lock_listing(['infra/uv.lock', 'uv.lock']),
        lock_files_stderr='DeprecationWarning: something in an imported package\n',
    )

    noxfile.security_scan(session)

    assert session.options[LOCK_FILES_COMMAND]['stderr'] is None
    assert any(
        option_value(command, '--lock') == 'infra/uv.lock'
        for command in session.commands
        if '--lock' in command
    )


@pytest.mark.parametrize(
    ('listing', 'reason'),
    [
        ('Traceback (most recent call last):', 'Expecting value'),
        ('{"lock": "uv.lock"}', 'not a JSON array'),
        ('[{"lock": 1, "uv_project": null}]', 'an entry without its lock and uv_project'),
        ('[{"lock": "uv.lock", "uv_project": 2}]', 'an entry without its lock and uv_project'),
        ('["uv.lock"]', 'an entry without its lock and uv_project'),
    ],
)
def test_a_lock_listing_that_is_not_its_json_fails_the_scan_showing_it(
    mocker, monkeypatch, listing: str, reason: str
):
    """Garbage fails with the reason and the raw output, never a bare decode error."""
    with pytest.raises(AssertionError) as raised:
        security_scan_commands(mocker=mocker, monkeypatch=monkeypatch, lock_files=listing)

    message = str(raised.value)
    assert 'scripts.lock_files wrote no listing this can read' in message
    assert reason in message
    assert repr(listing) in message


def test_a_lock_listing_without_the_root_lock_fails_the_scan(mocker, monkeypatch):
    """A listing that misses uv.lock is a broken listing, never a pass over what it holds."""
    with pytest.raises(AssertionError, match=r'did not list uv\.lock'):
        security_scan_commands(
            mocker=mocker, monkeypatch=monkeypatch, lock_files=lock_listing(['infra/uv.lock'])
        )


def circleci_job_definition(*, name: str) -> str:
    """Return a job's definition under ``jobs:`` (its lines, as text).

    Returns:
        The definition, from its ``name:`` line to the next job's (or the workflows).

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    jobs = configuration[configuration.index('\njobs:\n') : configuration.index('\nworkflows:')]
    # The body ends at the next line indented less than a job's contents: the next job, or a
    # comment or key at the top level
    match = re.search(
        rf'^  {name}:\n(?P<body>(?:(?:    .*)?\n)+?)(?=^ {{0,2}}\S|\Z)', jobs + '\n', re.MULTILINE
    )
    assert match is not None, f'the configuration has no job {name}'
    return match['body']


# The website's AWS infrastructure tests' job (nox -s infra-test: the CDK stacks, the publisher,
# the deploy settings and the CloudFront redirect function, none reaching AWS). Was test-infra,
# which read as the project's test infrastructure (the owner, 2026-11-23)
WEBSITE_INFRASTRUCTURE_JOB = 'test-website-aws-infrastructure'


def test_no_ci_file_names_the_job_by_its_old_name():
    """The rename is whole: a requires or workflow entry left on test-infra would never run."""
    leftovers = [
        f'{path.relative_to(PROJECT_ROOT)}:{number}'
        for path in sorted((PROJECT_ROOT / '.circleci').rglob('*'))
        if path.is_file()
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), start=1)
        if re.search(r'(?<![\w-])test-infra(?![\w-])', line)
    ]

    assert leftovers == []
    assert WEBSITE_INFRASTRUCTURE_JOB in circleci_job_texts()


def test_the_infra_tests_run_on_every_branch():
    """The website's CDK app and publisher are tested on every branch, like the engine.

    The workflow lists the job bare (``- test-website-aws-infrastructure``, no requires or filters).
    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    workflow = configuration[configuration.index('\nworkflows:') :]

    assert re.search(rf'^      - {WEBSITE_INFRASTRUCTURE_JOB}\n', workflow, flags=re.MULTILINE)
    assert 'nox -s infra-test' in circleci_job_definition(name=WEBSITE_INFRASTRUCTURE_JOB)


def test_the_infra_sessions_node_tests_name_their_files_never_a_folder():
    """``nox -s infra-test`` hands ``node --test`` files or globs that match every test file.

    Node 26 searches a folder named after ``--test``, but Node 24 (CircleCI's ``-node`` image)
    loads it as one module and fails with "Cannot find module" (every
    ``test-website-aws-infrastructure`` run from
    2026-10-28 to 2026-11-20 failed so, while local runs on Node 26 passed). A glob works on
    Node 22, 24 and 26.
    """
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile.infra_test(session)
    node_commands = [command for command in session.commands if command[0] == 'node']
    assert len(node_commands) == 1, session.commands
    node_command = node_commands[0]
    assert node_command[1] == '--test'
    patterns = node_command[2:]

    named: set[Path] = set()
    for pattern in patterns:
        assert not (PROJECT_ROOT / pattern).is_dir(), f'{pattern} is a folder'
        matches = {path for path in PROJECT_ROOT.glob(pattern) if path.is_file()}
        assert matches, f'{pattern} matches no file'
        named |= matches

    test_files = set((PROJECT_ROOT / 'infra' / 'tests' / 'functions').rglob('*.test.mjs'))
    assert test_files, 'infra/tests/functions holds no *.test.mjs: the check is stale'
    assert named == test_files


def test_the_site_deploys_from_main_once_the_infra_tests_pass_and_the_games_are_built():
    """play.glitchy.games publishes from main alone, after its tests and the docs deploy.

    The owner, 2026-11-20: "essentially would like docs and site publish to happen in parallel"
    (it was "after docs publish", 2026-10-28), when the site was ``src/website`` alone and
    needed nothing from deploy-docs. The owner, 2026-12-19: deploy-site waits for deploy-docs
    and reuses its games build, so the games are built once per merge (reversing the side by
    side); test-website-aws-infrastructure still tests the code that publishes.
    """
    entry = circleci_workflow_job(name='deploy-site')

    assert (
        f'requires:\n            - {WEBSITE_INFRASTRUCTURE_JOB}\n            - deploy-docs\n'
        '          filters:'
    ) in entry
    assert 'branches:\n              only: main\n' in entry
    assert SITE_DEPLOY_LOCK in entry
    assert 'nox -s site-publish' in circleci_job_definition(name='deploy-site')


def test_the_docs_deploy_never_waits_for_the_site():
    """The docs keep their own lock and wait for nothing; the site holds its own lock.

    The site waits for the docs (their games); the docs never wait for the site, so a failed
    site publish can't hold the docs back.
    """
    docs_entry = circleci_workflow_job(name='deploy-docs')
    site_entry = circleci_workflow_job(name='deploy-site')

    assert SITE_DEPLOY_LOCK not in docs_entry
    assert DOCS_DEPLOY_LOCK not in site_entry
    assert '- deploy-site\n' not in docs_entry


def deploy_docs_job_text() -> str:
    """Return deploy-docs' job definition, up to the workflows.

    Returns:
        The text.

    """
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')
    job = configuration[configuration.index('\n  deploy-docs:\n') :]
    return job[: job.index('\n  markdown-checks:\n')]


def test_the_docs_deploy_hands_its_games_to_the_site_deploy():
    """deploy-docs persists the games its deploy built, after building them, for deploy-site.

    So the games are built once per merge, in the job that already holds the Pyodide toolchain
    and the wheel's cache.
    """
    job = deploy_docs_job_text()

    deploy = job.index('nox -s docs-deploy -- --no-measure')
    persist = job.index('- persist_to_workspace:', deploy)
    assert job[persist:].startswith(
        '- persist_to_workspace:\n          root: .\n          paths:\n'
        '            - build/browser/site\n'
    )


def test_the_docs_deploy_tells_the_site_deploy_when_it_built_no_games():
    """A docs deploy that stops (main's docs already published) says so in the workspace first.

    The stop ends the job: the note is persisted before it, so deploy-site can tell "no games
    because another deploy built them" from games that went missing.
    """
    job = deploy_docs_job_text()

    note = job.index('echo "$latest" > website-handoff/docs-already-published')
    persist = job.index('            - website-handoff\n')
    halt = job.index('circleci-agent step halt')
    assert note < persist < halt < job.index('nox -s docs-deploy')


def deploy_site_choice_step() -> str:
    """Return deploy-site's step that picks the commit to publish.

    Returns:
        Its text.

    """
    definition = circleci_job_definition(name='deploy-site')
    start = definition.index('name: "Move to main\'s latest commit, which deploy-docs built')
    return definition[start : definition.index('      - restore-uv-cache-posix', start)]


def deploy_site_choice_script() -> str:
    """Return the shell script of deploy-site's choice step, as CircleCI runs it.

    Returns:
        The script, its YAML indentation removed.

    """
    step = deploy_site_choice_step()
    body = step[step.index('command: |\n') + len('command: |\n') :]
    return '\n'.join(line.removeprefix(' ' * 12) for line in body.splitlines()) + '\n'


def run_git(*arguments: str, directory: Path) -> str:
    """Run git in a folder, failing the test on an error.

    Returns:
        Its standard output, stripped.

    """
    completed = run_command(
        command=['git', '-c', 'user.name=t', '-c', 'user.email=t@t.invalid', *arguments],
        environment=dict(os.environ),
        timeout_seconds=60.0,
        capture_output=OutputCapture.APART,
        working_directory=directory,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip()


class LiveCheckAnswer(BaseModel):
    """What the stand-in live check answers: its exit status and what it prints.

    The real one is ``infra/src/glitchy_site/games_site.py`` (unit-tested in
    infra/tests/test_glitchy_site_games_site.py): exit 0 when the live games are the commit's,
    1 with the reason and how to republish on standard error otherwise.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    exit_status: int = 0
    stdout: str = ''
    stderr: str = ''


# The real live check's script, as the step runs it (from the checkout's root)
LIVE_CHECK_SCRIPT = 'infra/src/glitchy_site/games_site.py'


class ChoiceStepRun(BaseModel):
    """What deploy-site's choice step did, run under bash with stand-ins.

    Attributes:
        exit_status: The step's exit status.
        stdout: What it printed.
        stderr: What it printed as errors.
        halted: Whether it asked ``circleci-agent step halt``.
        commits: ``first`` (the pipeline's commit) and ``tip`` (main's latest), by name.
        live_checks: Each live check's arguments (the script, then its options).
        head: The checkout's HEAD after the step.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    exit_status: int
    stdout: str
    stderr: str
    halted: bool
    commits: dict[str, str]
    live_checks: list[str]
    head: str


def run_choice_step(
    tmp_path: Path,
    *,
    games_commit: str | None,
    already_published: str | None,
    live_check: LiveCheckAnswer | None = None,
) -> ChoiceStepRun:
    """Run deploy-site's choice step under bash against a real repository and stand-ins.

    The repository's origin has main at ``first`` then ``tip``; the job starts on ``first``.
    ``circleci-agent`` records its calls. ``python3`` is the real one, but for the live check
    (``LIVE_CHECK_SCRIPT``), which it records and answers with ``live_check``: nothing reaches
    the network (none staged: it fails as a check would that could not read the stamp).

    Args:
        tmp_path: The test's folder.
        games_commit: The commit, by name, the workspace's games were built from (None: none).
        already_published: The commit, by name, deploy-docs found published (None: it built).
        live_check: The live check's answer.

    Returns:
        What the step did.
    """
    real_python = shutil.which('python3')
    assert real_python is not None
    origin = tmp_path / 'origin.git'
    run_git('init', '--quiet', '--bare', str(origin), directory=tmp_path)
    checkout = tmp_path / 'project'
    run_git('clone', '--quiet', str(origin), str(checkout), directory=tmp_path)
    run_git('commit', '--quiet', '--allow-empty', '-m', 'first', directory=checkout)
    commits = {'first': run_git('rev-parse', 'HEAD', directory=checkout)}
    run_git('push', '--quiet', 'origin', 'HEAD:main', directory=checkout)
    run_git('commit', '--quiet', '--allow-empty', '-m', 'tip', directory=checkout)
    run_git('push', '--quiet', 'origin', 'HEAD:main', directory=checkout)
    # The job starts on the commit its pipeline was made for, not main's tip
    run_git('checkout', '--quiet', '--detach', commits['first'], directory=checkout)
    commits['tip'] = run_git('rev-parse', 'origin/main', directory=checkout)
    if games_commit is not None:
        site = checkout / 'build' / 'browser' / 'site'
        site.mkdir(parents=True)
        (site / 'site_build.json').write_text(
            json.dumps({'commit': commits[games_commit], 'games': []}), encoding='utf-8'
        )
    if already_published is not None:
        (checkout / 'website-handoff').mkdir()
        (checkout / 'website-handoff' / 'docs-already-published').write_text(
            commits[already_published] + '\n', encoding='utf-8'
        )
    records = tmp_path / 'records'
    records.mkdir()
    answer = live_check or LiveCheckAnswer(exit_status=1, stderr='no answer staged\n')
    (records / 'answer.out').write_text(answer.stdout, encoding='utf-8')
    (records / 'answer.err').write_text(answer.stderr, encoding='utf-8')
    stand_ins = tmp_path / 'bin'
    stand_ins.mkdir()
    stand_in_scripts = {
        'circleci-agent': f'echo "$@" >> "{records}/halted"\n',
        'python3': (
            f'if [ "$1" = "{LIVE_CHECK_SCRIPT}" ]; then\n'
            f'  echo "$@" >> "{records}/live_checks"\n'
            f'  cat "{records}/answer.out"\n'
            f'  cat "{records}/answer.err" >&2\n'
            f'  exit {answer.exit_status}\n'
            'fi\n'
            f'exec "{real_python}" "$@"\n'
        ),
    }
    for name, body in stand_in_scripts.items():
        stand_in = stand_ins / name
        stand_in.write_text('#!/bin/sh\n' + body, encoding='utf-8')
        stand_in.chmod(0o755)
    script = tmp_path / 'choice.sh'
    script.write_text(deploy_site_choice_script(), encoding='utf-8')
    environment = dict(os.environ)
    environment['PATH'] = os.pathsep.join([str(stand_ins), environment.get('PATH', '')])

    completed = run_command(
        command=['bash', str(script)],
        environment=environment,
        timeout_seconds=60.0,
        capture_output=OutputCapture.APART,
        working_directory=checkout,
    )

    def recorded(name: str) -> list[str]:
        path = records / name
        return path.read_text(encoding='utf-8').splitlines() if path.is_file() else []

    halts = recorded('halted')
    assert halts in ([], ['step halt']), halts
    return ChoiceStepRun(
        exit_status=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        halted=bool(halts),
        commits=commits,
        live_checks=recorded('live_checks'),
        head=run_git('rev-parse', 'HEAD', directory=checkout),
    )


# The decisions deploy-site's choice step makes from the workspace: games of main's tip publish;
# none fail; main moved on (from the games, or from the docs deploy found published) stops,
# successfully, for the newer pipeline to publish
CHOICE_CASES = {
    'games-of-the-tip': ('tip', None, 0, False),
    'no-games': (None, None, 1, False),
    'main-moved-on': ('first', None, 0, True),
    'main-moved-on-after-docs-already-published': (None, 'first', 0, True),
}


@apt_script_needs_bash
@pytest.mark.parametrize(
    ('games_commit', 'already_published', 'exit_status', 'halted'),
    CHOICE_CASES.values(),
    ids=CHOICE_CASES.keys(),
)
def test_the_site_deploys_choice_step_publishes_only_the_tips_games(
    tmp_path, games_commit, already_published, exit_status, halted
):
    """The step itself, run under bash against a real repository and a stand-in agent.

    It is the gate that decides whether the live site is published, so it is run, not only read.
    None of these reads the live site.
    """
    run = run_choice_step(tmp_path, games_commit=games_commit, already_published=already_published)

    assert run.exit_status == exit_status, run.stderr
    assert run.halted is halted
    assert run.live_checks == []
    if exit_status == 0 and not halted:
        assert run.head == run.commits['tip']
        assert f'publishing main at {run.commits["tip"]}' in run.stdout
    if exit_status != 0:
        assert 'No browser games from deploy-docs' in run.stderr


@apt_script_needs_bash
def test_docs_already_published_stops_green_when_the_live_check_passes(tmp_path):
    """The live games are the commit whose docs are published: nothing to do, stop green.

    The owner, 2026-12-19: before stopping as "already published", check the live stamp (over
    plain HTTPS, no AWS) names that commit. The step asks the live check about main's tip.
    """
    run = run_choice_step(
        tmp_path,
        games_commit=None,
        already_published='tip',
        live_check=LiveCheckAnswer(stdout="The live games are the tip's: nothing to publish\n"),
    )

    assert run.exit_status == 0, run.stderr
    assert run.halted
    assert run.live_checks == [f'{LIVE_CHECK_SCRIPT} --commit {run.commits["tip"]}']
    assert 'nothing to publish' in run.stdout
    assert run.head == run.commits['first']


@apt_script_needs_bash
def test_docs_already_published_fails_when_the_live_check_fails(tmp_path):
    """The live check fails (any reason): the job fails with its message, and never halts."""
    message = "The live site is not the tip's: the live games are the first's.\nTo republish: ...\n"
    run = run_choice_step(
        tmp_path,
        games_commit=None,
        already_published='tip',
        live_check=LiveCheckAnswer(exit_status=1, stderr=message),
    )

    assert run.exit_status == 1
    assert not run.halted
    assert run.live_checks == [f'{LIVE_CHECK_SCRIPT} --commit {run.commits["tip"]}']
    assert message in run.stderr


def test_the_live_check_the_step_runs_is_the_real_one():
    """The script the step names exists, and is the module with the live check's command."""
    script = PROJECT_ROOT / LIVE_CHECK_SCRIPT
    text = script.read_text(encoding='utf-8')

    assert f'python3 {LIVE_CHECK_SCRIPT} --commit "$published"' in deploy_site_choice_step()
    assert "if __name__ == '__main__':\n    sys.exit(main())" in text
    assert 'def live_games_problem(' in text


def test_the_live_check_loads_as_a_plain_file_with_no_project_installed():
    """Run the real file by path, as the step does, isolated (-I): it loads and parses its options.

    Without --commit it stops at the usage error (exit 2) before any read, so nothing reaches
    the network. -I keeps the file's own folder and the user's site off the path, so it loads
    on the standard library alone, as the image's python3 runs it before any project is set up.
    """
    completed = run_command(
        command=[sys.executable, '-I', LIVE_CHECK_SCRIPT],
        # -I ignores PYTHONPATH and the like, so this environment adds nothing to its path
        environment=dict(os.environ),
        timeout_seconds=60.0,
        capture_output=OutputCapture.APART,
        working_directory=PROJECT_ROOT,
    )

    assert completed.returncode == 2, completed.stderr
    assert '--commit' in completed.stderr
    assert not completed.stdout


def test_the_site_deploy_takes_the_games_from_the_workspace_and_fails_without_them():
    """deploy-site attaches deploy-docs' workspace; games missing from it fail the job.

    Not a stop: a missing stamp means the games went missing, and the site would lose /games/.
    """
    definition = circleci_job_definition(name='deploy-site')
    step = deploy_site_choice_step()

    assert definition.index('- attach_workspace:\n          at: .\n') < definition.index(step)
    missing = step.index('if [ ! -f "$stamp" ]; then')
    assert 'stamp=build/browser/site/site_build.json' in step[:missing]
    assert 'exit 1' in step[missing : step.index('fi', missing)]


def test_the_site_deploy_stops_when_another_pipeline_publishes():
    """Main moved on since deploy-docs started: stop, successfully, for the newer pipeline.

    That holds whether deploy-docs built the games or found the docs published. When the docs
    are main's latest and already published, the job stops only after the live games' stamp
    names that commit (the owner, 2026-12-19); the runs above prove each answer.
    """
    step = deploy_site_choice_step()

    for condition in (
        'if [ "$published" != "$latest" ]; then',
        'if [ "$built" != "$latest" ]; then',
    ):
        start = step.index(condition)
        block = step[start : step.index(' fi\n', start)]
        assert 'circleci-agent step halt' in block
        assert 'exit 0' in block
    already = step[step.index('if [ -f website-handoff/docs-already-published ]; then') :]
    already = already[: already.index('\n            fi\n')]
    assert f'python3 {LIVE_CHECK_SCRIPT} --commit' in already
    # Under set -e the check's failure ends the step before the halt
    assert already.index('--commit') < already.index(
        'circleci-agent step halt', already.index('--commit')
    )


def test_the_site_deploy_uses_oidc_not_stored_keys():
    """The deploy assumes its role with CircleCI's OIDC token: no AWS keys anywhere in CI."""
    definition = circleci_job_definition(name='deploy-site')
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')

    assert 'CIRCLE_OIDC_TOKEN_V2' in definition
    assert 'AWS_WEB_IDENTITY_TOKEN_FILE' in definition
    assert 'AWS_ROLE_ARN' in definition
    assert 'AWS_ACCESS_KEY_ID' not in configuration
    assert 'AWS_SECRET_ACCESS_KEY' not in configuration


def test_the_site_deploy_role_arn_stays_out_of_the_repository():
    """The role's ARN names the AWS account, so it lives in CircleCI's project settings.

    The owner (2026-10-28): "Make SITE_DEPLOY_ROLE_ARN private." The job reads the project
    environment variable and refuses to run without it; the public configuration holds neither
    a pipeline parameter for it nor any ARN.
    """
    definition = circleci_job_definition(name='deploy-site')
    configuration = CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8')

    assert 'pipeline.parameters.SITE_DEPLOY_ROLE_ARN' not in configuration
    assert not re.search(r'^  SITE_DEPLOY_ROLE_ARN:', configuration, flags=re.MULTILINE)
    assert 'arn:aws:' not in configuration
    assert '"${SITE_DEPLOY_ROLE_ARN:-}"' in definition
    assert 'Project Settings > Environment Variables' in definition


# The jobs a docs-only change leaves out: every job that runs the suite, and the jobs combining
# their coverage (the owner, 2026-11-20, via the coordinator)
TEST_SCOPE_ALL_JOBS = {
    'test-python-3-15-macos',
    'test-python-3-15-linux',
    'test-python-3-15-windows',
    'coverage-combine-linux-test-3-15',
    'coverage-combine-windows-test-3-15',
    # Of its checks only the strict docs build reads Markdown, and markdown-checks runs that build
    CHECKS_JOB,
}
TEST_SCOPE_FILTER = 'pipeline.parameters.test-scope == "{scope}"'


def workflow_entries() -> dict[str, dict[str, Any]]:
    """Return the build-and-test workflow's jobs by their names, each with its settings.

    Returns:
        Each entry's settings (empty for a bare job name), by the name it runs under.

    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    entries: dict[str, dict[str, Any]] = {}
    for entry in configuration['workflows']['build-and-test']['jobs']:
        if isinstance(entry, str):
            entries[entry] = {}
            continue
        ((job, settings),) = entry.items()
        entries[settings.get('name', job)] = {'job': job, **settings}
    return entries


def test_the_setup_configuration_only_chooses_what_runs():
    """config.yml is a setup configuration: one small job reads the change and continues.

    It checks out, fetches main, runs scripts/ci_change_scope.py (Python's standard library only,
    so nothing is installed) and continues with continue_config.yml and the parameters it wrote.
    Its image is the pipeline's Python's, cimg/python carrying the curl and jq the continuation
    needs.
    """
    from scripts import ci_change_scope

    setup = yaml.safe_load(CIRCLECI_SETUP_PATH.read_text(encoding='utf-8'))
    text = CIRCLECI_SETUP_PATH.read_text(encoding='utf-8')

    assert setup['setup'] is True
    assert setup['orbs'] == {'continuation': 'circleci/continuation@2.0.1'}
    assert list(setup['workflows']) == ['choose-what-runs']
    assert setup['workflows']['choose-what-runs']['jobs'] == ['choose-what-runs']
    (job,) = setup['jobs'].values()
    image = f'cimg/python:{pipeline_parameter_default(name="PYTHON_VERSION")}'
    assert job['docker'] == [{'image': image}]
    assert job['resource_class'] == 'small'
    steps = job['steps']
    assert steps[0] == 'checkout'
    choose = steps[1]['run']['command']
    assert 'git fetch --quiet origin main' in choose
    # git writes the change where the script reads it, and the script writes the parameters
    # where the continuation reads them
    listed = re.search(r'git diff --name-only --no-renames "\$base" HEAD > (?P<file>\S+)', choose)
    run = re.search(
        r'python3 scripts/ci_change_scope\.py --paths (?P<paths>\S+) \\\n'
        r'\s+--output (?P<output>\S+)',
        choose,
    )
    assert listed is not None
    assert run is not None
    assert run['paths'] == listed['file']
    parameters_file = run['output']
    assert steps[2] == {
        'continuation/continue': {
            'configuration_path': '.circleci/continue_config.yml',
            'parameters': parameters_file,
        }
    }
    assert len(steps) == 3
    # Nothing installed before the choice: no uv, no nox, no pip
    assert not re.findall(r'\b(uv|nox|pip)\b', text.split('jobs:', 1)[1])
    assert ci_change_scope.TEST_SCOPES == ('all', 'markdown')


def test_the_test_scope_parameter_defaults_to_running_everything():
    """continue_config.yml's test-scope: the script's two scopes, ``all`` unless it says else."""
    from scripts import ci_change_scope

    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))

    assert configuration['parameters']['test-scope'] == {
        'type': 'enum',
        'enum': list(ci_change_scope.TEST_SCOPES),
        'default': 'all',
    }


def test_a_docs_only_pipeline_leaves_out_the_test_jobs_and_checks_and_nothing_else():
    """The test, coverage and checks jobs run on ``all`` only, the Markdown checks on ``markdown``.

    Every other job (the infrastructure tests, the deploys on main) has no test-scope filter, and
    every job that runs a test session is among those left out, so a test job added later can't
    run on a docs-only change unseen. The workflow keeps its name: build-and-test is the check
    main's ruleset requires, so a docs-only pull request can still merge.
    """
    entries = workflow_entries()
    jobs = circleci_job_texts()
    scoped = {
        name: settings['filters']
        for name, settings in entries.items()
        if 'test-scope' in str(settings.get('filters', ''))
    }

    assert scoped == {
        **dict.fromkeys(TEST_SCOPE_ALL_JOBS, TEST_SCOPE_FILTER.format(scope='all')),
        'markdown-checks': TEST_SCOPE_FILTER.format(scope='markdown'),
    }
    for name, settings in entries.items():
        job = jobs[settings.get('job', name)]
        if any(command in job for command in TEST_SESSION_COMMANDS):
            assert name in TEST_SCOPE_ALL_JOBS, name


def test_the_markdown_checks_build_the_docs_and_run_the_tests_that_read_markdown():
    """One Linux machine: the strict docs build and the Markdown-reading tests (test-markdown)."""
    job = circleci_job_texts()['markdown-checks']

    assert LINUX_IMAGE_MARKER in job
    assert 'nox -s lint-docs' in job
    assert 'nox -s test-markdown' in job
    assert 'parallelism' not in job


def _reads_markdown(*, path: Path) -> bool:
    """Tell whether a test file names a Markdown file in its code (not its docstrings).

    A string in the code ending ``.md``, or a ``*.md`` pattern: how a test reads a Markdown file
    or a folder of them. Comments and docstrings don't count.

    Returns:
        True if the file names one.

    """
    tree = ast.parse(path.read_text(encoding='utf-8'))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and re.search(r'(\.md$|\*\.md)', node.value) is not None
        for node in ast.walk(tree)
    )


def _test_files_naming_markdown() -> list[str]:
    """Return every test file that names a Markdown file in its code, sorted.

    Returns:
        The paths, relative to the repository, POSIX-style.

    """
    test_files = sorted(
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in [
            *(PROJECT_ROOT / 'tests').rglob('test_*.py'),
            *(PROJECT_ROOT / 'src').glob('*/*/tests/**/test_*.py'),
        ]
    )
    return [path for path in test_files if _reads_markdown(path=PROJECT_ROOT / path)]


def test_the_markdown_test_list_is_every_test_file_that_reads_markdown():
    """noxfile.MARKDOWN_TEST_FILES: the test files that name a Markdown file, less unread names.

    The owner, 2026-11-20: docs-only pull requests still run the tests that read Markdown, from
    an explicit list kept honest. A test reading Markdown some other way (a folder listed with
    no ``.md`` in its code) is not detected: name it here by hand if one appears. A test that
    names a Markdown file but reads none of the repository's (a report it writes, a path quoted
    in a reason: noxfile.MARKDOWN_NAMED_BUT_NOT_READ_TEST_FILES) is not run by a docs-only change
    (the owner, 2026-11-24: #295's markdown-checks job ran the channel-fade audio test, job 5335).
    """
    import noxfile

    readers = [
        path
        for path in _test_files_naming_markdown()
        if path not in noxfile.MARKDOWN_NAMED_BUT_NOT_READ_TEST_FILES
    ]

    assert readers, 'no test file names a Markdown file: the detection is stale'
    assert list(noxfile.MARKDOWN_TEST_FILES) == readers


def test_each_unread_markdown_name_is_still_there_and_says_why_it_is_left_out():
    """Each exception names a Markdown file (else it is stale), gives its reason, and isn't run."""
    import noxfile

    naming = _test_files_naming_markdown()

    assert noxfile.MARKDOWN_NAMED_BUT_NOT_READ_TEST_FILES, 'no exception left: remove the mechanism'
    for path, reason in noxfile.MARKDOWN_NAMED_BUT_NOT_READ_TEST_FILES.items():
        assert path in naming, f'{path} no longer names a Markdown file: remove its exception'
        assert reason.strip(), f'{path} is left out with no reason'
        assert path not in noxfile.MARKDOWN_TEST_FILES


def test_the_markdown_test_session_runs_the_list_without_the_coverage_rule():
    """Nox -s test-markdown: the listed files only, in their order, on the dummy drivers.

    A part of the suite can't reach the 100% coverage rule, so coverage is off; the order stays
    the files' own (no rolled order: the change touched no code).
    """
    import noxfile

    installed = '.nox/test-markdown/lib/python3.15/site-packages/glitchygames'
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test_markdown(session)
    (pytest_run,) = [command for command in session.commands if command[0] == 'pytest']

    assert pytest_run[1 : 1 + len(noxfile.MARKDOWN_TEST_FILES)] == noxfile.MARKDOWN_TEST_FILES
    assert '--no-cov' in pytest_run
    assert '--dummy-only' in pytest_run
    assert not [argument for argument in pytest_run if 'randomly' in argument]


def test_every_step_that_builds_the_browser_wheel_lets_uv_replace_a_stale_venv():
    """Each step running nox -s docs-deploy sets UV_VENV_CLEAR=1 (the browser wheel's build).

    The build (third_party/pygame-ce/buildconfig/glitchygames/build_pyodide_wheel.sh) runs
    ``uv venv`` on its cached toolchain folder when the cached venv's python doesn't run, and uv
    0.13.9 then asks "A virtual environment already exists ... replace it? [y/n]" on the step's
    terminal, which no one answers: deploy-docs hung until the step's 60-minute no-output limit
    (jobs 4431, 4443). Closing stdin doesn't stop it (uv reads the answer from the terminal;
    tried 2026-11-21); UV_VENV_CLEAR=1 replaces the venv without asking. The script's own fix
    (``uv venv --clear``) is a submodule change, recorded in plans/future-work.md.
    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    builds = [
        (name, step['run'])
        for name, job in configuration['jobs'].items()
        for step in job.get('steps', [])
        if isinstance(step, dict)
        and isinstance(step.get('run'), dict)
        and 'nox -s docs-deploy' in step['run'].get('command', '')
    ]

    assert [name for name, _ in builds] == ['deploy-docs']
    for name, run in builds:
        assert run.get('environment', {}).get('UV_VENV_CLEAR') == '1', name


# The command that refuses a checkout not on main (docs-deploy and site-publish share it)
ON_MAIN_CHECK = ('git', 'merge-base', '--is-ancestor', 'HEAD', 'origin/main')


# The commit ``git rev-parse HEAD`` names in the site-publish sessions below
PUBLISHED_COMMIT = 'c' * 40


def site_publish_session(*, posargs: list[str], git_status: str = '') -> RecordingSession:
    """Run ``nox -s site-publish`` with these arguments against a recording session.

    Args:
        posargs: The session's arguments.
        git_status: What ``git status --porcelain`` prints for the source (empty: clean).

    Returns:
        The session, holding the commands it ran.

    """
    import noxfile

    session = RecordingSession(
        posargs=posargs,
        outputs={'git': git_status, 'git rev-parse': f'{PUBLISHED_COMMIT}\n'},
    )
    noxfile.site_publish(session)
    return session


def publish_command(session: RecordingSession) -> tuple[str, ...]:
    """Return the session's ``glitchy_site.publish`` command.

    Returns:
        The command.

    """
    (command,) = [command for command in session.commands if 'glitchy_site.publish' in command]
    return command


def test_the_site_publishes_only_a_clean_checkout_on_main():
    """A publish checks HEAD is on origin/main and the source is committed, before uploading.

    The site's deploy has its own lock now, beside the docs' (the owner, 2026-11-20), so a
    branch or an edited checkout must not reach play.glitchy.games, as docs-deploy refuses one.
    """
    session = site_publish_session(posargs=[])

    publish_at = session.commands.index(publish_command(session))
    assert ON_MAIN_CHECK in session.commands[:publish_at]
    assert ('git', 'status', '--porcelain', '--', 'src/website') in session.commands[:publish_at]


def test_the_site_refuses_to_publish_uncommitted_changes():
    """An edited file in the source stops the publish before anything is uploaded."""
    import noxfile

    session = RecordingSession(posargs=[], outputs={'git': ' M src/website/index.html\n'})

    with pytest.raises(RuntimeError, match='uncommitted'):
        noxfile.site_publish(session)

    assert not [command for command in session.commands if 'glitchy_site.publish' in command]


@pytest.mark.parametrize('flag', ['--dry-run', '--allow-unmerged'])
def test_a_dry_run_or_a_preview_publishes_without_the_main_check(flag):
    """--dry-run changes nothing, and --allow-unmerged is the deliberate local preview."""
    session = site_publish_session(posargs=[flag], git_status=' M src/website/index.html\n')

    assert ON_MAIN_CHECK not in session.commands
    assert '--allow-unmerged' not in publish_command(session)
    assert ('--dry-run' in publish_command(session)) is (flag == '--dry-run')


def test_the_site_publishes_the_website_with_this_commits_games_by_default():
    """With no arguments: src/website, the games at games/, checked against HEAD.

    The publisher (glitchy_site.publish) refuses games not built from the commit it is given,
    so the session gives it HEAD, read before the publish; the deploy-site job hands it the games
    deploy-docs built (build/browser/site).
    """
    session = site_publish_session(posargs=[])

    command = publish_command(session)
    arguments = command[command.index('glitchy_site.publish') + 1 :]
    assert arguments == (
        '--source',
        'src/website',
        '--games',
        'build/browser/site',
        '--commit',
        PUBLISHED_COMMIT,
    )
    head_at = session.commands.index(('git', 'rev-parse', 'HEAD'))
    assert head_at < session.commands.index(command)


def test_the_site_publishes_without_games_only_when_told():
    """--without-games publishes the source alone (deleting any games the bucket holds)."""
    session = site_publish_session(posargs=['--without-games'])

    command = publish_command(session)
    assert '--without-games' in command
    assert '--games' not in command
    assert '--commit' not in command
    assert ('git', 'rev-parse', 'HEAD') not in session.commands


def test_the_site_publish_gives_its_own_games_folder_the_head_commit_too():
    """Another games folder is still checked against HEAD, never a commit typed by hand."""
    command = publish_command(site_publish_session(posargs=['--games', 'elsewhere']))

    assert command[command.index('--games') + 1] == 'elsewhere'
    assert command.count('--games') == 1
    assert command[command.index('--commit') + 1] == PUBLISHED_COMMIT


@pytest.mark.parametrize(
    ('posargs', 'expected'),
    [
        pytest.param(
            ['--games=elsewhere'],
            ('--source', 'src/website', '--games', 'elsewhere', '--commit', PUBLISHED_COMMIT),
            id='games',
        ),
        pytest.param(
            ['--source=other', '--without-games'],
            ('--source', 'other', '--without-games'),
            id='source',
        ),
    ],
)
def test_the_site_publish_reads_the_equals_forms_as_the_spaced_ones(posargs, expected):
    """``--games=DIR`` is the folder typed, not overridden by the default (argparse keeps the last).

    The uncommitted-changes check reads ``--source=DIR``'s folder too.
    """
    session = site_publish_session(posargs=posargs)

    command = publish_command(session)
    assert command[command.index('glitchy_site.publish') + 1 :] == expected
    source = expected[expected.index('--source') + 1]
    assert ('git', 'status', '--porcelain', '--', source) in session.commands


def test_the_site_publish_refuses_a_commit_typed_by_hand_in_the_equals_form():
    """``--commit=SHA`` is refused as ``--commit SHA`` is."""
    import noxfile

    session = RecordingSession(posargs=[f'--commit={"a" * 40}'])

    with pytest.raises(RuntimeError, match='--commit'):
        noxfile.site_publish(session)

    assert not [command for command in session.commands if 'glitchy_site.publish' in command]


def test_the_site_publish_refuses_a_commit_typed_by_hand():
    """--commit is HEAD, read by the session: a typed one could pass games built elsewhere."""
    import noxfile

    session = RecordingSession(posargs=['--commit', 'a' * 40])

    with pytest.raises(RuntimeError, match='--commit'):
        noxfile.site_publish(session)

    assert not [command for command in session.commands if 'glitchy_site.publish' in command]


def test_the_docs_deploy_shares_the_on_main_check():
    """docs-deploy refuses a checkout off main with the same command as site-publish."""
    assert ON_MAIN_CHECK in docs_deploy_commands(posargs=['--no-measure'])
    assert ON_MAIN_CHECK not in docs_deploy_commands(posargs=['--build-only', '--no-measure'])


def test_the_site_deploy_publishes_mains_latest_commit():
    """The deploy moves to main's tip before publishing, so an older pipeline cannot win.

    With its own lock (the owner, 2026-11-20), a site deploy from an older pipeline could
    otherwise finish after a newer one and put the older site back. The tip is the commit
    deploy-docs built the games from, or the deploy stops
    (``test_the_site_deploy_stops_when_another_pipeline_publishes``).
    """
    definition = circleci_job_definition(name='deploy-site')

    latest = definition.index('latest=$(git rev-parse origin/main)')
    move = definition.index('git checkout --quiet --detach "$latest"')
    assert 'git fetch --quiet origin main' in definition[:latest]
    publish = definition.index('            nox -s site-publish\n')
    assert definition.index('- checkout') < latest < move < publish


def test_the_site_deploy_names_a_missing_oidc_token():
    """No OIDC token fails with what is missing, not bash's "unbound variable"."""
    definition = circleci_job_definition(name='deploy-site')

    assert 'oidc_token="${CIRCLE_OIDC_TOKEN_V2:-}"' in definition
    assert 'CIRCLE_OIDC_TOKEN_V2 is not set' in definition
    assert '"$CIRCLE_OIDC_TOKEN_V2"' not in definition


# --- the font cache the tests read (decision 14 of
# plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md, Task 18): filled before the tests,
# kept by CircleCI, read-only to the suite

FONT_CACHE_FILL = ('glitchygames', 'font-cache-fill')
# What the save's key is the checksum of: what the folder holds after a fill that succeeded
FONT_CACHE_MANIFEST = '.cache/font-cache-manifest.txt'
# The jobs on the owner's self-hosted runners keep no CircleCI cache (storage and network use
# credits: the Raspberry Pi job's comment); their folder is on the host, outside the checkout
SELF_HOSTED_RUNNER_MARKER = 'resource_class: terrysimons/'
# The nox sessions that run pytest but read no engine font, each with why: every other session
# that runs pytest must fill the font cache first (noxfile.FONT_CACHE_FILLING_SESSIONS)
PYTEST_SESSIONS_READING_NO_ENGINE_FONTS = {
    'infra-test': "tests the website's AWS infrastructure (infra/tests): no engine, no font",
    'test-ai-service': 'tests the local AI service (services/ai-service): no engine, no font',
}
# A nox session's Python suffix (test-3.15 is the test session on 3.15)
NOX_PYTHON_SUFFIX = re.compile(r'-\d+\.\d+$')


def job_steps(*, text: str) -> list[str]:
    """Return a job's steps (commands and built-in steps), in order.

    Returns:
        Their names.

    """
    return re.findall(r'^      - ([a-z0-9_-]+):?$', text, flags=re.MULTILINE)


def font_cache_commands() -> dict[str, list[dict[str, Any]]]:
    """Return the restore-font-cache-* and save-font-cache-* commands' steps, by command name.

    Returns:
        Each command's steps.

    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    return {
        name: command['steps']
        for name, command in configuration['commands'].items()
        if 'font-cache' in name
    }


def nox_sessions_a_step_runs(*, step: object, commands: dict[str, Any]) -> set[str]:
    """Return the nox sessions a CircleCI step runs, by name without their Python.

    A ``run`` step's command, or a reusable command's ``run`` steps with the step's ``session``
    parameter put in (``nox -s << parameters.session >>``).

    Returns:
        The sessions' names.

    """
    if not isinstance(step, dict):
        return set()
    ((name, parameters),) = step.items()
    if name == 'run':
        texts = [parameters if isinstance(parameters, str) else parameters['command']]
    elif name in commands:
        session = (parameters or {}).get('session', '') if isinstance(parameters, dict) else ''
        texts = [
            inner['run']['command'].replace('<< parameters.session >>', session)
            for inner in commands[name]['steps']
            if isinstance(inner, dict) and 'run' in inner and isinstance(inner['run'], dict)
        ]
    else:
        return set()
    return {
        NOX_PYTHON_SUFFIX.sub('', found)
        for text in texts
        for found in re.findall(r'nox -s (\S+)', text)
    }


def font_reading_jobs() -> dict[str, list[tuple[str, set[str]]]]:
    """Return each CircleCI job that runs a font-reading nox session, with its steps.

    Found by what its steps run (``noxfile.FONT_CACHE_FILLING_SESSIONS``), not by step names.

    Returns:
        Each such job's steps: the step's name and the font-reading sessions it runs.

    """
    import noxfile

    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    commands = configuration['commands']
    jobs: dict[str, list[tuple[str, set[str]]]] = {}
    for job_name, job in configuration['jobs'].items():
        steps = [
            (
                step if isinstance(step, str) else next(iter(step)),
                nox_sessions_a_step_runs(step=step, commands=commands)
                & set(noxfile.FONT_CACHE_FILLING_SESSIONS),
            )
            for step in job['steps']
        ]
        if any(sessions for _name, sessions in steps):
            jobs[job_name] = steps
    return jobs


def test_the_font_reading_jobs_are_found_by_what_they_run():
    """The three test jobs, the Markdown checks and the Raspberry Pi jobs all run one."""
    jobs = font_reading_jobs()

    assert set(jobs) >= {
        'test-python-3-15-macos',
        'test-python-3-15-linux',
        'test-python-3-15-windows',
        'markdown-checks',
        'build-and-test-raspberry-pi-4-4gb-ubuntu',
    }


def test_every_job_reading_fonts_restores_the_font_cache_first_and_saves_it_after():
    """Every CircleCI job running a font-reading session starts from the kept folder.

    Restored, then filled (``nox -s font-cache``) and saved right after, before the tests, so the
    save depends on the fill, never on the tests. Found by what its steps run, so a new job, or a
    session moved to another step, is held too.
    A self-hosted runner's job (the Raspberry Pis) keeps no CircleCI cache, by the owner's rule
    for those jobs: its folder is on the host (the next test).
    """
    texts = circleci_job_texts()
    for name, steps in font_reading_jobs().items():
        names = [step for step, _sessions in steps]
        if SELF_HOSTED_RUNNER_MARKER in texts[name]:
            assert not [step for step in names if 'font-cache' in step], name
            continue
        first_reading = next(index for index, (_step, found) in enumerate(steps) if found)
        (restore,) = [index for index, step in enumerate(names) if step.startswith('restore-font')]
        (fill,) = [index for index, step in enumerate(names) if step.startswith('fill-font')]
        (save,) = [index for index, step in enumerate(names) if step.startswith('save-font')]
        # The save follows the fill directly, before the tests: it depends on the fill alone
        assert restore < fill < save < first_reading, (name, names)
        assert save == fill + 1, (name, names)
        system = names[restore].removeprefix('restore-')
        assert names[fill].removeprefix('fill-') == names[save].removeprefix('save-') == system


def test_the_raspberry_pi_jobs_keep_their_font_cache_on_the_host():
    """No CircleCI cache there: the folder is outside the checkout, so it survives every run."""
    import noxfile

    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    texts = circleci_job_texts()
    pi_jobs = [name for name in font_reading_jobs() if SELF_HOSTED_RUNNER_MARKER in texts[name]]

    assert pi_jobs
    for name in pi_jobs:
        folder = configuration['jobs'][name]['environment'][FILLED_FONT_CACHE_FOLDER_VARIABLE]
        assert folder.startswith('~/'), name
        resolved = noxfile.filled_font_cache_folder(
            environment={FILLED_FONT_CACHE_FOLDER_VARIABLE: folder}
        )
        assert not resolved.is_relative_to(PROJECT_ROOT), name


def test_the_font_cache_is_saved_under_what_the_fill_left_and_restored_from_the_newest():
    """The save's key is the manifest's checksum, written just before; the restore takes a prefix.

    The manifest (``nox -s font-cache-manifest``) names the fill tool's version and every file the
    folder holds, so anything that changes what the fill downloads saves a new cache; the restore
    takes the newest under the prefix. The save runs only when every step before it succeeded
    (no ``when: always``): a failed fill fails the test session, so a partial folder is never
    saved under a key.
    """
    import noxfile

    commands = font_cache_commands()

    assert set(commands) == {
        f'{action}-font-cache-{system}'
        for action in ('restore', 'fill', 'save')
        for system in ('posix', 'windows')
    }
    assert noxfile.FILLED_FONT_CACHE_MANIFEST.as_posix() == FONT_CACHE_MANIFEST
    for system in ('posix', 'windows'):
        (fill,) = commands[f'fill-font-cache-{system}']
        assert re.search(r'^\s*nox -s font-cache$', fill['run']['command'], re.MULTILINE), system
        assert 'when' not in fill['run'], system
        (restore,) = commands[f'restore-font-cache-{system}']
        manifest, save = commands[f'save-font-cache-{system}']
        (prefix,) = restore['restore_cache']['keys']

        assert prefix.endswith('-'), system
        assert 'nox -s font-cache-manifest' in manifest['run']['command'], system
        assert 'when' not in manifest['run'], system
        assert save['save_cache']['key'] == f'{prefix}{{{{ checksum "{FONT_CACHE_MANIFEST}" }}}}'
        assert 'when' not in save['save_cache'], system


def test_the_kept_folder_is_the_one_the_test_sessions_fill_and_the_harness_reads():
    """One folder everywhere: noxfile's, the harness's and CircleCI's saved path; git ignores it."""
    import noxfile

    from tests.filled_font_cache_folder import DEFAULT_FILLED_FONT_CACHE_FOLDER

    commands = font_cache_commands()
    saved = {
        path
        for system in ('posix', 'windows')
        for step in commands[f'save-font-cache-{system}']
        if 'save_cache' in step
        for path in step['save_cache']['paths']
    }

    assert Path('.cache', 'font-cache') == noxfile.DEFAULT_FILLED_FONT_CACHE_FOLDER
    assert noxfile.DEFAULT_FILLED_FONT_CACHE_FOLDER == DEFAULT_FILLED_FONT_CACHE_FOLDER
    assert saved == {noxfile.DEFAULT_FILLED_FONT_CACHE_FOLDER.as_posix()}
    ignored = git(
        repository=PROJECT_ROOT,
        arguments=[
            'check-ignore',
            f'{noxfile.DEFAULT_FILLED_FONT_CACHE_FOLDER.as_posix()}/fonts/a',
            FONT_CACHE_MANIFEST,
        ],
    )
    assert len(ignored.split()) == 2


ABSOLUTE_FOLDER = Path(PROJECT_ROOT.anchor) / 'srv' / 'font-cache'


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('', PROJECT_ROOT / '.cache' / 'font-cache'),
        ('.cache/elsewhere', PROJECT_ROOT / '.cache' / 'elsewhere'),
        (
            '~/.cache/glitchygames-filled-font-cache',
            Path.home() / '.cache' / 'glitchygames-filled-font-cache',
        ),
        # Absolute on this OS: a rooted path without a drive is drive-relative on Windows
        (str(ABSOLUTE_FOLDER), ABSOLUTE_FOLDER),
    ],
    ids=['unset', 'relative', 'home', 'absolute'],
)
def test_the_folder_variable_has_one_reader(value, expected):
    """One reader: unset is the repository's folder; ``~`` is home; a relative path, the root's."""
    from tests.filled_font_cache_folder import (
        FILLED_FONT_CACHE_FOLDER_VARIABLE,
        filled_font_cache_folder,
    )

    environment = {FILLED_FONT_CACHE_FOLDER_VARIABLE: value} if value else {}

    assert filled_font_cache_folder(environment=environment) == expected


def test_the_noxfile_and_the_harness_share_the_folders_reader():
    """One reader, no copy to drift: the noxfile loads its file, and the harness imports it.

    The noxfile loads it from its file because nox puts no repository folder on sys.path.
    """
    import noxfile

    import tests.filled_font_cache
    import tests.filled_font_cache_folder

    reader_file = Path(tests.filled_font_cache_folder.__file__).resolve()

    reader = noxfile._FILLED_FONT_CACHE_FOLDER_READER
    assert reader.__file__ is not None
    assert Path(reader.__file__).resolve() == reader_file
    assert noxfile.filled_font_cache_folder is reader.filled_font_cache_folder
    assert (
        tests.filled_font_cache.filled_font_cache_folder
        is tests.filled_font_cache_folder.filled_font_cache_folder
    )
    assert 'def filled_font_cache_folder' not in Path(noxfile.__file__).read_text(encoding='utf-8')


def test_the_fill_goes_into_the_folder_the_variable_names(monkeypatch, tmp_path):
    """A session's fill and the root it gives the fill follow the variable (the Pi jobs')."""
    import noxfile

    monkeypatch.setenv(FILLED_FONT_CACHE_FOLDER_VARIABLE, str(tmp_path / 'fonts-here'))
    session = RecordingSession(posargs=[])

    noxfile.font_cache(session)

    environment = session.environments[*GLITCHYGAMES_IN_THE_PROJECT, 'font-cache-fill']
    assert isinstance(environment, dict)
    assert environment['GLITCHYGAMES_FONT_CACHE_ROOT'] == str(tmp_path / 'fonts-here')


def write_fill_tool(*, project_root: Path, text: str) -> None:
    """Write a stand-in fill tool's sources under a project root."""
    import noxfile

    for source in noxfile.FONT_CACHE_FILL_TOOL_SOURCES:
        path = project_root / source
        target = path if path.suffix else path / 'font_cache.py'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')


def add_files(*, folder: Path, names: tuple[str, ...]) -> None:
    """Add the named files to a folder."""
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding='utf-8')


def test_the_manifest_names_the_fill_tool_then_every_file_the_folder_holds(tmp_path):
    """``fill-tool <digest>``, then each file in the folder, sorted, ``/``-separated."""
    import noxfile

    write_fill_tool(project_root=tmp_path, text='FILL = 1\n')
    folder = tmp_path / 'font-cache'
    add_files(folder=folder, names=('fonts/b/2.ttf', 'fonts/a/1.ttf', 'artifacts/x/NOTICE'))

    lines = noxfile.font_cache_manifest_lines(folder=folder, project_root=tmp_path)

    assert lines[0].startswith('fill-tool ')
    assert lines[1:] == ['artifacts/x/NOTICE', 'fonts/a/1.ttf', 'fonts/b/2.ttf']


def test_what_the_fill_downloads_or_a_new_fill_tool_changes_the_manifest(tmp_path):
    """A face the fill added, or a changed fill tool, makes a new key.

    A new declaration, a new recording or a new pin adds a file: the cache is never stuck on a
    folder that lacks what the fill now downloads.
    """
    import noxfile

    write_fill_tool(project_root=tmp_path, text='FILL = 1\n')
    folder = tmp_path / 'font-cache'
    add_files(folder=folder, names=('fonts/a/1.ttf',))
    first = noxfile.font_cache_manifest_lines(folder=folder, project_root=tmp_path)
    add_files(folder=folder, names=('fonts/c/3-new.ttf',))
    with_a_new_face = noxfile.font_cache_manifest_lines(folder=folder, project_root=tmp_path)
    write_fill_tool(project_root=tmp_path, text='FILL = 2\n')
    with_a_new_tool = noxfile.font_cache_manifest_lines(folder=folder, project_root=tmp_path)

    assert with_a_new_face != first
    assert with_a_new_tool[0] != with_a_new_face[0]
    assert with_a_new_tool[1:] == with_a_new_face[1:]


def test_the_fill_tools_sources_are_the_repositorys():
    """Each named source exists and holds code: a moved module would drop out of the key."""
    import noxfile

    for source in noxfile.FONT_CACHE_FILL_TOOL_SOURCES:
        path = PROJECT_ROOT / source
        assert path.is_file() or list(path.glob('*.py')), source


def test_the_manifest_session_writes_the_manifest_of_the_filled_folder(
    monkeypatch, mocker, tmp_path
):
    """``nox -s font-cache-manifest``: CircleCI's step before the save."""
    import noxfile

    folder = tmp_path / 'font-cache'
    add_files(folder=folder, names=('fonts/a/1.ttf',))
    monkeypatch.setenv(FILLED_FONT_CACHE_FOLDER_VARIABLE, str(folder))
    manifest = tmp_path / 'repository' / '.cache' / 'font-cache-manifest.txt'
    mocker.patch.object(noxfile, 'FILLED_FONT_CACHE_MANIFEST', manifest)

    noxfile.font_cache_manifest(RecordingSession(posargs=[]))

    assert manifest.read_text(encoding='utf-8').splitlines() == noxfile.font_cache_manifest_lines(
        folder=folder, project_root=PROJECT_ROOT
    )


def test_the_manifest_session_fails_with_no_filled_folder(monkeypatch, mocker, tmp_path):
    """No folder, no manifest: the step fails, and CircleCI saves nothing after it."""
    import noxfile

    monkeypatch.setenv(FILLED_FONT_CACHE_FOLDER_VARIABLE, str(tmp_path / 'absent'))
    manifest = tmp_path / 'font-cache-manifest.txt'
    mocker.patch.object(noxfile, 'FILLED_FONT_CACHE_MANIFEST', manifest)

    with pytest.raises(RuntimeError, match='No filled font cache'):
        noxfile.font_cache_manifest(RecordingSession(posargs=[]))

    assert not manifest.exists()


def nox_function_names_reached(*, function_name: str) -> set[str]:
    """Return the noxfile's functions a function names, and theirs, transitively (itself too).

    Returns:
        Their names.

    """
    import noxfile

    module = ast.parse(Path(noxfile.__file__).read_text(encoding='utf-8'))
    functions = {node.name: node for node in module.body if isinstance(node, ast.FunctionDef)}
    reached: set[str] = set()
    pending = [function_name]
    while pending:
        name = pending.pop()
        if name in reached or name not in functions:
            continue
        reached.add(name)
        pending.extend(node.id for node in ast.walk(functions[name]) if isinstance(node, ast.Name))
    return reached


def runs_pytest(*, function_name: str) -> bool:
    """Tell whether a noxfile function, or one it reaches, names the ``pytest`` command.

    Returns:
        True when one holds a string that is ``pytest`` or a shell line running it.

    """
    import noxfile

    module = ast.parse(Path(noxfile.__file__).read_text(encoding='utf-8'))
    functions = {node.name: node for node in module.body if isinstance(node, ast.FunctionDef)}
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and re.search(r'(^|\s)pytest(\s|$)', node.value)
        for name in nox_function_names_reached(function_name=function_name)
        for node in ast.walk(functions[name])
    )


def nox_session_function_names() -> dict[str, str]:
    """Return each nox session's function name, by the session's name, from the noxfile's source.

    Returns:
        The function names (a session is its decorator's ``name``, else its function's name).

    """
    import noxfile

    module = ast.parse(Path(noxfile.__file__).read_text(encoding='utf-8'))
    sessions: dict[str, str] = {}
    for node in module.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            call = decorator if isinstance(decorator, ast.Call) else None
            target = call.func if call is not None else decorator
            if ast.unparse(target) != 'nox.session':
                continue
            names = [
                keyword.value.value
                for keyword in (call.keywords if call is not None else [])
                if keyword.arg == 'name' and isinstance(keyword.value, ast.Constant)
            ]
            sessions[str(names[0]) if names else node.name] = node.name
    return sessions


def test_every_nox_session_that_runs_pytest_fills_the_font_cache():
    """Found by what each session runs: one running pytest fills first, or reads no engine font."""
    import nox.registry
    import noxfile

    sessions = nox_session_function_names()
    running_pytest = {
        name for name, function_name in sessions.items() if runs_pytest(function_name=function_name)
    }

    assert set(sessions) == set(nox.registry.get())

    assert running_pytest >= {'test', 'test-random', 'test-markdown', 'performance-test'}
    assert running_pytest == set(noxfile.FONT_CACHE_FILLING_SESSIONS) | set(
        PYTEST_SESSIONS_READING_NO_ENGINE_FONTS
    )


def test_the_markdown_tests_fill_the_font_cache_first():
    """test-markdown, a docs-only change's tests, reads the fonts as the test session does."""
    import noxfile

    installed = '.nox/test-markdown/lib/python3.15/site-packages/glitchygames'
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test_markdown(session)
    first_test = next(
        index for index, command in enumerate(session.commands) if command[0] == 'pytest'
    )

    assert_filled_before(session=session, fill=FONT_CACHE_FILL, first_test=first_test)


def test_the_linux_x11_container_fills_the_font_cache_before_its_tests(mocker):
    """The container's default command fills the mounted checkout's folder, then runs pytest."""
    import noxfile

    mocker.patch.object(noxfile, '_start_pulseaudio', return_value=False)
    container = mocker.patch.object(noxfile, '_run_in_linux_x11_container')

    noxfile.test_linux_x11(RecordingSession(posargs=[]))

    (shell_line,) = container.call_args.kwargs['command'][2:]
    fill = shell_line.index('glitchygames font-cache-fill')
    assert 'GLITCHYGAMES_FONT_CACHE_ROOT="$PWD/.cache/font-cache"' in shell_line[:fill]
    assert fill < shell_line.index('uv run pytest')


def filled_font_cache_environment() -> dict[str, str]:
    """The fill's environment in a test session: the root is the kept folder, absolute.

    Returns:
        The variables the fill command is given.

    """
    import noxfile

    return {
        'GLITCHYGAMES_FONT_CACHE_ROOT': str(
            noxfile.filled_font_cache_folder(environment=os.environ)
        )
    }


def assert_filled_before(*, session: RecordingSession, fill: tuple[str, ...], first_test: int):
    """Assert the fill ran once, into the kept folder, before the command at ``first_test``."""
    fills = [index for index, command in enumerate(session.commands) if command == fill]

    assert len(fills) == 1, session.commands
    assert fills[0] < first_test
    environment = session.environments[fill]
    assert isinstance(environment, dict)
    assert {
        name: value for name, value in environment.items() if name.startswith('GLITCHYGAMES_')
    } == filled_font_cache_environment()


def test_the_test_session_fills_the_font_cache_first():
    """In its own environment (the installed engine), before either pytest run."""
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    session = RecordingSession(posargs=[], outputs={'python': f'{installed}\n'})
    noxfile.test(session)
    first_test = next(
        index for index, command in enumerate(session.commands) if command[0] == 'pytest'
    )

    assert_filled_before(session=session, fill=FONT_CACHE_FILL, first_test=first_test)


class FailingFillSession(RecordingSession):
    """A session whose font cache fill fails, as offline with a face to download."""

    def run(self, *command: str, **options: object) -> str | None:
        """Record the command; fail the fill as nox does a command that exits non-zero.

        Returns:
            What ``RecordingSession.run`` returns.

        Raises:
            CommandFailed: For the fill.

        """
        from nox.command import CommandFailed

        output = super().run(*command, **options)
        if command[-2:] == FONT_CACHE_FILL:
            raise CommandFailed
        return output


def test_a_failed_fill_still_runs_the_tests_then_fails_the_session_naming_it():
    """A failed fill fails the session, never a pass on a cache that was not filled.

    The tests still run (those needing a downloaded face fail naming the fill), then the session
    fails, saying the fill failed.
    """
    import noxfile

    installed = '.nox/test-3-15/lib/python3.15/site-packages/glitchygames'
    session = FailingFillSession(posargs=[], outputs={'python': f'{installed}\n'})

    with pytest.raises(RuntimeError, match='font-cache-fill'):
        noxfile.test(session)

    assert len([command for command in session.commands if command[0] == 'pytest']) == 2


def test_the_shuffled_pre_push_run_fills_the_font_cache_first():
    """test-random fills in its own throwaway environment, as it runs the suite."""
    import noxfile

    session = RecordingSession(posargs=['12345'])
    noxfile.test_random(session)
    fill = (*noxfile.SHUFFLED_RUN_ENVIRONMENT, noxfile.SHUFFLED_RUN_PYTHON, *FONT_CACHE_FILL)
    first_test = next(
        index for index, command in enumerate(session.commands) if 'pytest' in command
    )

    assert_filled_before(session=session, fill=fill, first_test=first_test)


def test_the_benchmarks_fill_the_font_cache_first():
    """performance-test runs tests under the harness too."""
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile.performance_test(session)
    first_test = next(
        index for index, command in enumerate(session.commands) if command[0] == 'pytest'
    )

    assert_filled_before(session=session, fill=FONT_CACHE_FILL, first_test=first_test)


def test_compare_drivers_fills_the_font_cache_before_its_runs(mocker, tmp_path):
    """Its runs use the project's environment (``uv run``), so the fill does too."""
    import noxfile

    for name in ('_COMPARE_DRIVERS_OUTPUT', '_COMPARE_DRIVERS_PREVIOUS', '_COMPARE_DRIVERS_FAILED'):
        mocker.patch.object(noxfile, name, tmp_path / name.lower())
    mocker.patch.object(noxfile, '_COMPARE_DRIVERS_LOCK', tmp_path / 'compare-drivers.lock')
    mocker.patch.object(noxfile, '_set_aside_previous_comparison')
    session = RecordingSession(posargs=[])

    def compare(*_arguments: object, **_options: object) -> object:
        session.commands.append(('the comparison',))
        return noxfile._DifferingTests(frames=[], audio=[])

    mocker.patch.object(noxfile, '_compare_driver_configurations', side_effect=compare)
    noxfile.compare_drivers(session)
    fill = (*GLITCHYGAMES_IN_THE_PROJECT, 'font-cache-fill')

    assert_filled_before(
        session=session, fill=fill, first_test=session.commands.index(('the comparison',))
    )


@pytest.mark.parametrize(
    ('session_name', 'posargs', 'measuring'),
    [
        ('replay_metrics', [], (*GLITCHYGAMES_IN_THE_PROJECT, 'measure')),
        (
            'docs_deploy',
            ['--build-only'],
            (*GLITCHYGAMES_IN_THE_PROJECT, 'measure', '--skip-dirty'),
        ),
        (
            'measure_staged',
            [],
            ('uv', 'run', '--locked', 'python', '-m', 'scripts.measure_staged_replays'),
        ),
    ],
)
def test_the_sessions_that_measure_goldens_fill_the_font_cache_first(
    session_name, posargs, measuring
):
    """A replay never downloads: the fonts its recordings name are filled before measuring.

    Into the root the measurement reads (the variable as the caller has it), in the project's
    environment, as the measurement runs.
    """
    import noxfile

    sessions = {
        'replay_metrics': noxfile.replay_metrics,
        'docs_deploy': noxfile.docs_deploy,
        'measure_staged': noxfile.measure_staged,
    }
    session = RecordingSession(posargs=posargs)
    sessions[session_name](session)
    fill = (*GLITCHYGAMES_IN_THE_PROJECT, 'font-cache-fill')

    assert session.commands.index(fill) < session.commands.index(measuring)
    environment = session.environments[fill]
    assert isinstance(environment, dict)
    assert 'GLITCHYGAMES_FONT_CACHE_ROOT' not in environment


def test_measure_staged_hands_its_arguments_to_the_script():
    """``nox -s measure-staged -- --no-upload`` (the Pi clone's run) reaches the script."""
    import noxfile

    session = RecordingSession(posargs=['--no-upload'])

    noxfile.measure_staged(session)

    assert session.commands[-1] == (
        'uv',
        'run',
        '--locked',
        'python',
        '-m',
        'scripts.measure_staged_replays',
        '--no-upload',
    )


def test_performance_upload_runs_the_stores_upload():
    """``nox -s performance-upload`` is the store's upload command, with the lock checked."""
    import noxfile

    session = RecordingSession(posargs=[])

    noxfile.performance_upload(session)

    assert session.commands == [
        ('uv', 'run', '--locked', 'python', '-m', 'scripts.performance_store', 'upload')
    ]


def test_a_docs_deploy_that_measures_nothing_fills_nothing(mocker, tmp_path):
    """CircleCI's deploy (``--no-measure``) replays nothing."""
    pending_ledger(mocker=mocker, tmp_path=tmp_path, text=None)
    mocker.patch('noxfile._require_head_on_origin_main')

    commands = docs_deploy_commands(posargs=['--no-measure'])

    assert (*GLITCHYGAMES_IN_THE_PROJECT, 'font-cache-fill') not in commands


def test_the_font_cache_session_fills_the_kept_folder():
    """``nox -s font-cache``: a developer's fill before a plain ``pytest``."""
    import noxfile

    session = RecordingSession(posargs=[])
    noxfile.font_cache(session)
    fill = (*GLITCHYGAMES_IN_THE_PROJECT, 'font-cache-fill')

    assert session.commands == [fill]
    environment = session.environments[fill]
    assert isinstance(environment, dict)
    folder = noxfile.filled_font_cache_folder(environment=os.environ)
    assert environment['GLITCHYGAMES_FONT_CACHE_ROOT'] == str(folder)


# The pre-push hooks' nox sessions that run no engine test and replay no golden, each with why:
# every other hook session must fill the font cache first (the gate's sessions, carry 1 of Task 18)
PRE_PUSH_SESSIONS_READING_NO_FONTS = {
    'format': 'formats code and TOML files',
    'lint': 'lints code, docs, YAML, TOML, dependencies and dead code',
    'lint-ci-config': "validates CircleCI's configuration",
    'static-analysis': 'runs the type checkers',
    'security-scan': 'scans for vulnerabilities and licenses',
    'code-complexity': 'measures code complexity',
    'lint-ai-service': "runs the local AI service's linter and type checkers",
    'test-ai-service': 'tests the local AI service, which has no engine and no font',
}
PRE_PUSH_FONT_CACHE_FILLING_SESSIONS = {
    'test-random': 'test_random',
    'compare-drivers': 'compare_drivers',
}


def test_every_pre_push_session_that_runs_tests_fills_the_font_cache():
    """Each hook's session either reads no font or is one whose fill is tested above.

    Only the local hooks run nox sessions; a hook from another repository (the large-file
    check) runs that repository's own code and reads no font.
    """
    configuration = yaml.safe_load(
        (PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    )
    sessions = {
        found[1]
        for repository in configuration['repos']
        if repository['repo'] == 'local'
        for hook in repository['hooks']
        if (found := re.search(r'nox -s (\S+)', hook['entry'])) is not None
    }

    assert sessions == set(PRE_PUSH_SESSIONS_READING_NO_FONTS) | set(
        PRE_PUSH_FONT_CACHE_FILLING_SESSIONS
    )


# What basedpyright prints when it empties its caches under heap pressure (pyright's
# Program._handleMemoryHighUsage), as a 2048 MB run printed it (2026-12-11)
BASEDPYRIGHT_CACHE_EMPTIED_LINE = (
    'Emptying type cache to avoid heap overflow. Used 1951MB out of 2240MB.\n'
)
BASEDPYRIGHT_CLEAN_SUMMARY = '0 errors, 0 warnings, 0 notes\nCompleted in 55.252sec\n'
BASEDPYRIGHT_FALSE_ERROR = (
    '/project/tests/test_import_load_probe.py:11:8 - error: Import "importlib.util" is not'
    ' accessed (reportUnusedImport)\n1 error, 0 warnings, 0 notes\n'
)


@pytest.fixture(autouse=True)
def basedpyright_output_record_in_tmp_path(tmp_path, monkeypatch):
    """A basedpyright step run here keeps its output under tmp_path, not test-results/."""
    import noxfile

    record = tmp_path / 'test-results' / 'basedpyright-output.txt'
    monkeypatch.setattr(noxfile, 'BASEDPYRIGHT_OUTPUT_RECORD', record)
    return record


def run_basedpyright_session(
    *, output: str, failing: bool = False
) -> tuple[RecordingSession, tuple[str, ...]]:
    """Run the static-analysis sessions' basedpyright step on a recording session.

    Args:
        output: What basedpyright prints.
        failing: Whether basedpyright exits non-zero.

    Returns:
        The session, and the one command it ran (a failing step raises instead).

    """
    import noxfile

    session = RecordingSession(
        posargs=[],
        outputs={'basedpyright': output},
        failing_programs=frozenset({'basedpyright'}) if failing else frozenset(),
    )
    noxfile._static_analysis_basedpyright(session)  # ty: ignore[invalid-argument-type]
    (command,) = session.commands
    return session, command


def test_basedpyright_runs_verbose_with_a_fixed_heap(monkeypatch):
    """The gate runs basedpyright with a 6144 MB Node heap, whatever the machine's memory.

    Node sizes its heap from the machine's memory (about 2240 MB in CI's 8 GiB container),
    under the 3.4 GB the project needs; ``--verbose`` prints the cache emptyings the session
    checks for (bugs/2026-12-11-basedpyright-false-unused-import-under-heap-pressure.md).
    """
    monkeypatch.delenv('NODE_OPTIONS', raising=False)

    session, command = run_basedpyright_session(output=BASEDPYRIGHT_CLEAN_SUMMARY)

    assert command == ('basedpyright', '--verbose')
    assert session.environments[command] == {'NODE_OPTIONS': '--max-old-space-size=6144'}


def test_basedpyright_keeps_the_callers_node_options(monkeypatch):
    """NODE_OPTIONS already set is kept, the heap size added after it (so the gate's wins)."""
    monkeypatch.setenv('NODE_OPTIONS', '--enable-source-maps --max-old-space-size=1024')

    session, command = run_basedpyright_session(output=BASEDPYRIGHT_CLEAN_SUMMARY)

    assert session.environments[command] == {
        'NODE_OPTIONS': '--enable-source-maps --max-old-space-size=1024 --max-old-space-size=6144'
    }


def test_a_clean_basedpyright_run_passes_and_shows_its_output(capsys):
    """No cache emptying and exit 0: the session passes and prints what basedpyright printed."""
    run_basedpyright_session(output=BASEDPYRIGHT_CLEAN_SUMMARY)

    assert BASEDPYRIGHT_CLEAN_SUMMARY in capsys.readouterr().out


def test_a_basedpyright_run_that_emptied_its_cache_fails(capsys):
    """An emptying fails the session even when basedpyright passed, naming the heap as cause.

    A verdict reached after an emptying can't be trusted: it may hold false errors (2 runs in 6
    at CI's heap) or miss real ones. The output is still shown.
    """
    output = BASEDPYRIGHT_CACHE_EMPTIED_LINE + BASEDPYRIGHT_CLEAN_SUMMARY

    with pytest.raises(RuntimeError, match=r'emptied its type cache 1 time.*heap') as failure:
        run_basedpyright_session(output=output)

    assert output in capsys.readouterr().out
    assert 'BASEDPYRIGHT_HEAP_MEGABYTES' in str(failure.value)


def test_the_cache_emptied_failure_names_both_reasons_basedpyright_empties_it():
    """The heap near its limit (raise the heap) or the type cache past its entry limit (it won't).

    pyright empties its caches for either (Program._handleMemoryHighUsage), printing the same
    line, so a message blaming only the heap would send the reader to raise it in vain.
    """
    with pytest.raises(RuntimeError) as failure:
        run_basedpyright_session(output=BASEDPYRIGHT_CACHE_EMPTIED_LINE)

    message = str(failure.value)
    assert 'BASEDPYRIGHT_HEAP_MEGABYTES' in message
    assert '15.1 million entries' in message
    assert 'more heap does not help' in message


def test_a_diagnostic_quoting_the_cache_emptied_line_does_not_fail_the_session():
    """Only a line that starts with the marker is an emptying, not a message quoting it."""
    quoting = (
        '/project/noxfile.py:3:1 - warning: Type "Literal[\'Emptying type cache to avoid heap'
        ' overflow.\']" is not assignable (reportIncompatibleMethodOverride)\n'
    )

    run_basedpyright_session(output=quoting + BASEDPYRIGHT_CLEAN_SUMMARY)


def test_basedpyright_output_is_kept_in_a_named_file(basedpyright_output_record_in_tmp_path):
    """The output is kept under test-results/ as it runs, and the failure says where.

    So a hang or a killed run leaves evidence, which a temporary file would not.
    """
    output = BASEDPYRIGHT_CACHE_EMPTIED_LINE + BASEDPYRIGHT_CLEAN_SUMMARY

    with pytest.raises(RuntimeError) as failure:
        run_basedpyright_session(output=output)

    record = basedpyright_output_record_in_tmp_path
    assert record.read_text(encoding='utf-8') == output
    assert str(record) in str(failure.value)


class NotUtf8OutputSession(RecordingSession):
    """A session whose basedpyright prints a byte that is not UTF-8 (a path on Windows)."""

    def run(self, *command: str, **options: object) -> str | None:
        """Record the command, writing a line with a byte that is not UTF-8 into ``stdout=``.

        Returns:
            What ``RecordingSession.run`` returns.

        """
        stdout = options.get('stdout')
        if isinstance(stdout, io.TextIOWrapper):
            stdout.buffer.write(b'/project/caf\xe9.py\n' + BASEDPYRIGHT_CLEAN_SUMMARY.encode())
            stdout.buffer.flush()
        return super().run(*command, **options)


def test_basedpyright_output_that_is_not_utf8_still_gives_the_verdict(capsys):
    """A byte that is not UTF-8 reads as a replacement character, never a decode error."""
    import noxfile

    session = NotUtf8OutputSession(posargs=[])

    noxfile._static_analysis_basedpyright(session)  # ty: ignore[invalid-argument-type]

    assert '/project/caf\ufffd.py' in capsys.readouterr().out


def test_a_failing_basedpyright_run_that_emptied_its_cache_names_the_heap(capsys):
    """The flake itself (a false error after an emptying) fails with the heap as its cause."""
    output = BASEDPYRIGHT_CACHE_EMPTIED_LINE * 2 + BASEDPYRIGHT_FALSE_ERROR

    with pytest.raises(RuntimeError, match=r'emptied its type cache 2 times.*heap'):
        run_basedpyright_session(output=output, failing=True)

    assert output in capsys.readouterr().out


def test_a_failing_basedpyright_run_without_an_emptying_fails_as_before(capsys):
    """Real errors with no emptying fail the session as nox fails a command, output shown."""
    from nox.command import CommandFailed

    with pytest.raises(CommandFailed):
        run_basedpyright_session(output=BASEDPYRIGHT_FALSE_ERROR, failing=True)

    assert BASEDPYRIGHT_FALSE_ERROR in capsys.readouterr().out


def browser_cache_steps(*, command: str, step: str) -> list[dict[str, Any]]:
    """Return a browser build cache command's restore_cache or save_cache steps' settings.

    Returns:
        Each step's settings (its key or keys, and for a save its paths).
    """
    configuration = yaml.safe_load(CIRCLECI_CONFIG_PATH.read_text(encoding='utf-8'))
    return [entry[step] for entry in configuration['commands'][command]['steps'] if step in entry]


def browser_runtime_cache_key(*, steps: list[dict[str, Any]]) -> str:
    """Return the key of the step caching the fetched PyScript and Pyodide files.

    Returns:
        The key, of a save's ``key`` or of a restore's first of ``keys``.
    """
    keys = [step['key'] if 'key' in step else step['keys'][0] for step in steps]
    (key,) = (key for key in keys if 'browser-runtime-files' in key)
    return key


def test_the_browser_runtime_cache_key_follows_the_pins():
    """A changed pin changes the key, so the files fetched for the old pins are never reused.

    The fetched PyScript, Pyodide and package files are cached under a key that is the checksum
    of scripts/browser_runtime_pins.py, the one file holding every pin (the builder takes its
    pins from it): the save and the restore name the same key, so a pin change makes a new key
    and a miss, never an old pin's files kept under an unchanged key (a save never overwrites
    one, so the new files would be refetched on every run).
    """
    pins_path = Path(inspect.getsourcefile(browser_runtime_pins) or '')
    assert pins_path == PROJECT_ROOT / 'scripts' / 'browser_runtime_pins.py'
    assert build_browser_bundle.PYSCRIPT_FILES is browser_runtime_pins.PYSCRIPT_FILES
    assert build_browser_bundle.PYODIDE_PACKAGE_FILES is browser_runtime_pins.PYODIDE_PACKAGE_FILES
    restore = browser_cache_steps(command='restore-browser-build-caches', step='restore_cache')
    save = browser_cache_steps(command='save-browser-build-caches', step='save_cache')

    restore_key = browser_runtime_cache_key(steps=restore)
    save_key = browser_runtime_cache_key(steps=save)

    assert restore_key == save_key
    assert restore_key.endswith('{{ checksum "scripts/browser_runtime_pins.py" }}')
    # The owner prefix keeps main's deploy from restoring what a branch saved (the command's note)
    assert restore_key.startswith('<< parameters.cache-owner >>-')


def test_the_browser_caches_hold_the_folders_the_build_fetches_into():
    """Each folder the build keeps fetched files in is cached, under the key of its own pins."""
    save = browser_cache_steps(command='save-browser-build-caches', step='save_cache')
    paths_by_key = {step['key']: step['paths'] for step in save}
    home = Path.home()

    def cached(*, folder: Path) -> str:
        return '~/' + folder.relative_to(home).as_posix()

    (runtime_paths,) = (
        paths for key, paths in paths_by_key.items() if 'browser-runtime-files' in key
    )
    (wheel_key,) = (key for key in paths_by_key if 'browser-locked-wheels' in key)

    assert sorted(runtime_paths) == sorted([
        cached(folder=build_browser_bundle.PYSCRIPT_CACHE),
        cached(folder=build_browser_bundle.PYODIDE_PACKAGE_CACHE),
    ])
    assert paths_by_key[wheel_key] == [cached(folder=build_browser_bundle.LOCKED_WHEEL_CACHE)]
    # The wheels come from uv.lock's pins, so a lock change (a new wheel) is a new key
    assert wheel_key.endswith('{{ checksum "uv.lock" }}')
    restore = browser_cache_steps(command='restore-browser-build-caches', step='restore_cache')
    assert wheel_key in [step['keys'][0] for step in restore]


def test_every_job_that_builds_browser_bundles_restores_and_saves_the_browser_caches():
    """deploy-docs and browser-load-check build bundles: both use the one restore and save pair."""
    jobs = circleci_jobs()
    for name in ('deploy-docs', 'browser-load-check'):
        steps = json.dumps(jobs[name]['steps'])
        assert 'restore-browser-build-caches' in steps, name
        assert 'save-browser-build-caches' in steps, name


def test_the_toolchain_cache_holds_only_the_toolchain_not_the_fetched_files():
    """The 2 GB cache is the build script's venv and xbuildenv: the fetched files have their own.

    PyScript's and Pyodide's files and the wheels have caches keyed on their pins; saved again
    inside the toolchain cache they would be stored twice and restored stale under its key.
    """
    save = browser_cache_steps(command='save-browser-build-caches', step='save_cache')
    (toolchain_paths,) = (step['paths'] for step in save if 'pyodide-toolchain' in step['key'])
    home = Path.home()
    fetch_folders = {
        '~/' + cache.relative_to(home).as_posix()
        for cache in (
            build_browser_bundle.PYSCRIPT_CACHE,
            build_browser_bundle.PYODIDE_PACKAGE_CACHE,
            build_browser_bundle.LOCKED_WHEEL_CACHE,
        )
    }
    root = '~/' + build_browser_bundle.FETCH_CACHE.relative_to(home).as_posix()

    assert sorted(toolchain_paths) == [f'{root}/venv', f'{root}/xbuildenv']
    assert not fetch_folders & set(toolchain_paths)
