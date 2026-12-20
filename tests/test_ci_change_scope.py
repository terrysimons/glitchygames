"""Tests for scripts/ci_change_scope.py: which tests a CircleCI pipeline runs for a change.

A change whose every path is Markdown (the pre-commit hooks' own definition) skips the test jobs
and runs the Markdown checks instead; anything else, main, or a change it can't read runs
everything (the owner, 2026-11-20, via the coordinator: docs-only PRs skip the test jobs).
"""

from __future__ import annotations

import ast
import inspect
import json
import os
import re
import shlex
import sys
import tomllib
from pathlib import Path

import pytest
import yaml
from scripts import ci_change_scope

from glitchygames.process import OutputCapture, run_command
from tests.ledger_repositories import PROJECT_ROOT, git

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# Changes of Markdown only: plans, bugs, the docs' prose, the rules, the root files, a member's
MARKDOWN_PATHS = (
    'plans/future-work.md',
    'bugs/2026-11-20-a-bug.md',
    'docs/architecture/sound.md',
    '.claude/rules/website.md',
    'CLAUDE.md',
    'BUGS.md',
    'src/apps/bitmappy/BITMAPPY_ARCHITECTURE.md',
)
# Paths that run everything: code, tests, CI, the noxfile, the project's settings and lock, a
# docs file that isn't Markdown (an image, a script, the site's configuration), near misses
OTHER_PATHS = (
    'src/glitchygames/engine/__init__.py',
    'tests/test_claude_md.py',
    '.circleci/config.yml',
    '.circleci/continue_config.yml',
    'noxfile.py',
    'pyproject.toml',
    'uv.lock',
    '.pre-commit-config.yaml',
    'docs/images/arcade.png',
    'docs/javascripts/extra.js',
    'docs/includes/abbreviations.md.bak',
    'zensical.yml',
    'scripts/ci_change_scope.py',
    'README.markdown',
    'docs/NOTES.MD',
)


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway repository: a main branch with code and docs, and a branch checked out."""
    for name in [name for name in os.environ if name.startswith('GIT_')]:
        monkeypatch.delenv(name)
    root = tmp_path / 'repository'
    root.mkdir()
    git(repository=root, arguments=['init', '--quiet', '--initial-branch=main'])
    (root / 'engine.py').write_text('VALUE = 1\n', encoding='utf-8')
    (root / 'notes.md').write_text('# Notes\n', encoding='utf-8')
    git(repository=root, arguments=['add', '.'])
    git(repository=root, arguments=['commit', '--quiet', '-m', 'main'])
    git(repository=root, arguments=['switch', '--quiet', '-c', 'feature'])
    return root


def test_a_markdown_only_change_skips_the_test_jobs():
    """Every path Markdown, on a branch: the Markdown checks only."""
    for paths in ([path] for path in MARKDOWN_PATHS):
        assert ci_change_scope.choose_test_scope(branch='feature', paths=paths) == 'markdown'
    assert (
        ci_change_scope.choose_test_scope(branch='feature', paths=list(MARKDOWN_PATHS))
        == 'markdown'
    )


def test_any_other_path_runs_everything():
    """One path that isn't Markdown, alone or among Markdown, runs every test job."""
    for path in OTHER_PATHS:
        assert ci_change_scope.choose_test_scope(branch='feature', paths=[path]) == 'all', path
        assert (
            ci_change_scope.choose_test_scope(branch='feature', paths=[*MARKDOWN_PATHS, path])
            == 'all'
        ), path


# Markdown files that are pinned package data: a font license artifact committed beside its
# face (R5's place for Noto's COPYRIGHT.md), whose SHA-256 the catalog pins
PINNED_FONT_LICENSE_MARKDOWN_PATHS = (
    'src/glitchygames/fonts/licenses/noto-sans/COPYRIGHT.md',
    'src/games/paddleslap/src/paddleslap/fonts/licenses/some-face/README.md',
)


def test_a_pinned_font_license_in_markdown_runs_everything():
    """A license artifact is package data with a pinned hash, not docs: every test job runs.

    Named ``.md``, it read as a Markdown-only change, so CI skipped the test jobs and the pin
    check with them.
    """
    for path in PINNED_FONT_LICENSE_MARKDOWN_PATHS:
        assert ci_change_scope.choose_test_scope(branch='feature', paths=[path]) == 'all', path
        assert (
            ci_change_scope.choose_test_scope(branch='feature', paths=[*MARKDOWN_PATHS, path])
            == 'all'
        ), path


def pinned_license_paths(*, catalog: Path) -> list[str]:
    """Return the committed license files a font catalog pins, from the repository.

    Every ``text`` and committed artifact ``origin`` (not an https URL), relative to the catalog.

    Returns:
        Their paths, as git names them.

    """
    found: list[str] = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {'text', 'origin'} and isinstance(item, str) and '://' not in item:
                    found.append((catalog.parent / item).relative_to(PROJECT_ROOT).as_posix())
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(tomllib.loads(catalog.read_text(encoding='utf-8')))
    return found


def font_catalogs() -> list[Path]:
    """Return every committed font catalog: the engine's, the probe's, the fixtures', a game's.

    Returns:
        Their paths.

    """
    listed = git(repository=PROJECT_ROOT, arguments=['ls-files', '--', ':(glob)**/catalog.toml'])
    return [PROJECT_ROOT / path for path in listed.split()]


def test_every_license_a_catalog_pins_or_its_tool_writes_is_never_markdown_only():
    """Found from the catalogs, not from the pattern: each license folder's files run everything.

    For every committed catalog: each license file in its ``licenses/`` folder (what the catalog
    tool writes, ``scripts/font_catalog.py``), each one it pins there, and where the tool would
    write a new Markdown artifact. The probe catalog's folder is ``fonts/probe/licenses/``.
    """
    from scripts.font_catalog import LICENSES_FOLDER

    catalogs = font_catalogs()
    assert PROJECT_ROOT / 'src/glitchygames/fonts/probe/catalog.toml' in catalogs
    paths: list[str] = []
    for catalog in catalogs:
        licenses = catalog.parent / LICENSES_FOLDER
        paths.append((licenses / 'a-family' / 'COPYRIGHT.md').relative_to(PROJECT_ROOT).as_posix())
        paths.extend(
            file.relative_to(PROJECT_ROOT).as_posix()
            for file in licenses.rglob('*')
            if file.is_file()
        )
        paths.extend(
            path
            for path in pinned_license_paths(catalog=catalog)
            if path.startswith(licenses.relative_to(PROJECT_ROOT).as_posix() + '/')
        )

    assert len(paths) > len(catalogs)
    for path in paths:
        assert re.search(ci_change_scope.PINNED_FONT_LICENSE_PATTERN, path), path
        markdown = path.rsplit('.', maxsplit=1)[0] + '.md'
        assert ci_change_scope.choose_test_scope(branch='feature', paths=[markdown]) == 'all'


# Changes a browser bundle or the load check is built from (BROWSER_PATH_PATTERNS)
BROWSER_PATHS = (
    'src/glitchygames/engine/__init__.py',
    'src/games/brave-adventurer/src/brave_adventurer/scene.py',
    'src/games/paddleslap/pyproject.toml',
    'src/apps/bitmappy/src/bitmappy/resources/sprites/owl.toml',
    'browser/index.html',
    'browser/browser_boot.py',
    'third_party/pygame-ce',
    '.gitmodules',
    'uv.lock',
    'pyproject.toml',
    'noxfile.py',
    '.circleci/continue_config.yml',
    'scripts/build_browser_bundle.py',
    'scripts/measure_browser_frames.py',
    'scripts/frame_phase_probe.py',
    'scripts/check_browser_games_load.py',
)
# Changes no bundle holds and the check does not run: tests, other scripts, the infrastructure,
# the AI service, the demos, docs that are not Markdown, quality records
NON_BROWSER_PATHS = (
    'tests/test_claude_md.py',
    'conftest.py',
    'scripts/ci_change_scope.py',
    'scripts/record_scripted_session.py',
    'infra/src/glitchy_site/deploy_role_stack.py',
    'services/ai-service/pyproject.toml',
    'ansible/ai_service.yml',
    'src/demos/dt-demo/src/dt_demo/__init__.py',
    'src/website/index.html',
    'docs/images/arcade.png',
    'quality/replay-ledger/pending.jsonl',
    'zensical.yml',
)


def imported_module_names(*, path: Path) -> list[str]:
    """Return every absolute module name a Python file imports, anywhere in it.

    ``import a.b`` gives ``a.b``; ``from a import b`` gives ``a`` and ``a.b`` (``b`` may be a
    module or a name). Relative imports are left out.

    Returns:
        The names, in the file's order.

    """
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            names.extend([node.module, *(f'{node.module}.{alias.name}' for alias in node.names)])
    return names


def scripts_module_file(*, name: str) -> Path | None:
    """Return the file of a ``scripts`` module (a module file or a package's ``__init__.py``).

    Returns:
        The file, or None when the name is not a module of ``scripts``.

    """
    parts = name.split('.')
    if parts[0] != 'scripts' or len(parts) < 2:
        return None
    candidate = PROJECT_ROOT.joinpath('scripts', *parts[1:])
    for path in (candidate.with_suffix('.py'), candidate / '__init__.py'):
        if path.is_file():
            return path.resolve()
    return None


def scripts_imported_from(*, entry_files: list[Path]) -> list[Path]:
    """Return the entry files and every ``scripts`` module they import, followed transitively.

    Read from each file's import statements anywhere in it (a function's, a ``TYPE_CHECKING``
    block's too: ``imported_module_names``).

    Returns:
        The files, sorted.

    """
    found: set[Path] = set()
    pending = [path.resolve() for path in entry_files]
    while pending:
        path = pending.pop()
        if path in found:
            continue
        found.add(path)
        for name in imported_module_names(path=path):
            imported = scripts_module_file(name=name)
            if imported is not None:
                pending.append(imported)
    return sorted(found)


class TestBrowserLoadCheck:
    """The pull-request job of the browser load check (the owner, 2026-12-19): run or skip."""

    def test_a_change_to_a_browser_builds_input_runs_it(self):
        for path in BROWSER_PATHS:
            assert ci_change_scope.choose_browser_load_check(branch='feature', paths=[path]) == (
                'run'
            ), path
            assert (
                ci_change_scope.choose_browser_load_check(
                    branch='feature', paths=[*NON_BROWSER_PATHS, path]
                )
                == 'run'
            ), path

    def test_a_change_to_nothing_a_bundle_holds_skips_it(self):
        for path in NON_BROWSER_PATHS:
            assert ci_change_scope.choose_browser_load_check(branch='feature', paths=[path]) == (
                'skip'
            ), path
        assert (
            ci_change_scope.choose_browser_load_check(
                branch='feature', paths=list(NON_BROWSER_PATHS)
            )
            == 'skip'
        )

    def test_a_markdown_only_change_skips_it(self):
        """Docs-only, even a member's README: the Markdown checks run, the browser check doesn't."""
        markdown = [*MARKDOWN_PATHS, 'src/games/paddleslap/README.md']

        assert ci_change_scope.choose_test_scope(branch='feature', paths=markdown) == 'markdown'
        assert ci_change_scope.choose_browser_load_check(branch='feature', paths=markdown) == (
            'skip'
        )

    def test_main_skips_it_as_deploy_docs_checks_there(self):
        assert (
            ci_change_scope.choose_browser_load_check(branch='main', paths=list(BROWSER_PATHS))
            == 'skip'
        )
        assert ci_change_scope.choose_browser_load_check(branch='main', paths=None) == 'skip'

    def test_a_change_it_cannot_read_runs_it(self):
        """No list of paths, or no branch (a tag): it can't tell, so it checks."""
        assert ci_change_scope.choose_browser_load_check(branch='feature', paths=None) == 'run'
        assert ci_change_scope.choose_browser_load_check(branch=None, paths=['tests/a.py']) == (
            'run'
        )
        assert ci_change_scope.choose_browser_load_check(branch='feature', paths=[]) == 'run'

    def test_every_input_the_bundle_builder_reads_runs_it(self):
        """Found from the builder and the check, not from the patterns: each input selects it.

        Three kinds, each derived:

        - every module of ``scripts`` the four entry scripts (the builder, the check, the
          measurement, the probe) import, followed through the modules they import in turn
          (``scripts_imported_from``: their ``import`` statements, wherever they are in the file);
        - every absolute ``Path`` constant of the builder's inside the repository (the engine
          package, the browser shell, the pygame-ce submodule, the lock): a file by its path, a
          directory by a file in it, the submodule also by its own path, as git lists it. The
          repository root is left out (everything is in it), as are paths outside it (a cache)
          and relative ones (joined to another);
        - every package of every game the site holds (``GAMES``' members, found as the builder
          finds them) with its member's pyproject.toml.

        A new helper module the builder imports, a new path constant of the builder's, or a game
        in a new place fails here until ``BROWSER_PATH_PATTERNS`` names it. Not seen: a file the
        builder reads through a path built at run time from something other than these.
        """
        from scripts import build_browser_bundle

        root = PROJECT_ROOT.resolve()

        def relative(path: Path) -> str:
            return path.resolve().relative_to(root).as_posix()

        modules = scripts_imported_from(
            entry_files=[
                root / 'scripts' / f'{name}.py'
                for name in (
                    'build_browser_bundle',
                    'check_browser_games_load',
                    'measure_browser_frames',
                    'frame_phase_probe',
                )
            ]
        )
        inputs = [relative(module) for module in modules]
        constants = [
            value
            for _, value in inspect.getmembers(
                build_browser_bundle, lambda value: isinstance(value, Path)
            )
            if value.is_absolute()
            and value.resolve() != root
            and value.resolve().is_relative_to(root)
        ]
        for constant in constants:
            # git lists a file, or a submodule (a gitlink, mode 160000) by its own path, but
            # never a directory: a directory counts by a file in it
            staged = git(
                repository=PROJECT_ROOT, arguments=['ls-files', '--stage', '--', relative(constant)]
            )
            if not constant.is_dir() or staged.startswith('160000 '):
                inputs.append(relative(constant))
            if constant.is_dir():
                inputs.append(f'{relative(constant)}/a_file.py')
        for specification in build_browser_bundle.GAMES.values():
            for package in specification.member_packages:
                package_directory = build_browser_bundle.member_package_directory(
                    import_package=package
                )
                inputs.append(relative(package_directory / '__init__.py'))
                member = next(
                    parent
                    for parent in package_directory.parents
                    if (parent / 'pyproject.toml').is_file()
                )
                inputs.append(relative(member / 'pyproject.toml'))

        assert {'scripts/workspace_packages.py', 'scripts/git_checkout.py'} <= set(inputs)
        assert {'uv.lock', 'browser/a_file.py', 'third_party/pygame-ce'} <= set(inputs)
        assert len(modules) >= 6
        for path in inputs:
            assert ci_change_scope.changes_a_browser_build(paths=[path]), path

    def test_the_noxfile_session_and_ci_job_run_it(self):
        """The check's own session and the job that runs it are inputs too."""
        assert ci_change_scope.changes_a_browser_build(paths=['noxfile.py'])
        assert ci_change_scope.changes_a_browser_build(paths=['.circleci/continue_config.yml'])
        assert ci_change_scope.changes_a_browser_build(paths=['.circleci/config.yml'])


def test_the_setup_step_runs_the_browser_check_for_an_engine_change(repository, tmp_path):
    """The step, as CircleCI runs it, chooses the browser check for a browser input's change."""
    engine = repository / 'src' / 'glitchygames' / 'engine.py'
    engine.parent.mkdir(parents=True)
    engine.write_text('VALUE = 1\n', encoding='utf-8')
    git(repository=repository, arguments=['add', '.'])
    git(repository=repository, arguments=['commit', '--quiet', '-m', 'engine'])

    printed, parameters = _run_the_setup_step(repository=repository, files_directory=tmp_path)

    assert parameters == {'test-scope': 'all', 'browser-load-check': 'run'}
    assert 'Browser load check: run' in printed


def test_main_and_unknown_changes_run_everything():
    """Main always runs everything; so does no branch (a tag), no paths, or paths unread."""
    markdown = list(MARKDOWN_PATHS)

    assert ci_change_scope.choose_test_scope(branch='main', paths=markdown) == 'all'
    assert ci_change_scope.choose_test_scope(branch=None, paths=markdown) == 'all'
    assert ci_change_scope.choose_test_scope(branch='', paths=markdown) == 'all'
    assert ci_change_scope.choose_test_scope(branch='feature', paths=[]) == 'all'
    assert ci_change_scope.choose_test_scope(branch='feature', paths=None) == 'all'


def test_the_definition_is_the_pre_commit_hooks_own():
    """The hooks' ``exclude`` (a Markdown-only change runs no hook) is this script's pattern.

    One definition: .pre-commit-config.yaml names the pattern, and the script decides with the
    same one, so a path the hooks treat as Markdown is the one CI treats as Markdown.

    The pattern is each local hook's own ``exclude`` (the large-file check, from pre-commit's
    own repository, sees Markdown too: the owner, 2026-12-10), so every local hook must name it.
    """
    hooks = yaml.safe_load((PROJECT_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8'))
    excludes = {
        hook['id']: hook.get('exclude')
        for repository in hooks['repos']
        if repository['repo'] == 'local'
        for hook in repository['hooks']
    }

    assert excludes
    assert set(excludes.values()) == {ci_change_scope.MARKDOWN_PATTERN}, excludes
    for path in (*MARKDOWN_PATHS, *OTHER_PATHS):
        hooks_skip = re.search(ci_change_scope.MARKDOWN_PATTERN, path) is not None
        assert hooks_skip == ci_change_scope.changes_only_markdown(paths=[path]), path


def _bash_path(path: Path) -> str:
    """A path as bash reads it in a script: forward slashes, quoted.

    Git Bash on Windows takes ``C:/...``, but an unquoted Windows path loses its backslashes
    to bash (CircleCI job 4618), and a space would split it in two.

    Returns:
        The path, ready to paste into the setup step's text.

    """
    return shlex.quote(path.as_posix())


def _setup_step_command(*, files_directory: Path) -> tuple[str, Path]:
    """.circleci/config.yml's choosing step, as this checkout runs it.

    Everything but the fetch (the repository's main stands in for origin/main), with this
    checkout's script and the test's Python in place of ``python3 scripts/...``, and its two
    files (the changed paths, the parameters) in files_directory. Every path pasted in goes
    through ``_bash_path``.

    Returns:
        The step's script, for ``bash -c``, and where it writes the parameters.

    """
    setup = yaml.safe_load((PROJECT_ROOT / '.circleci' / 'config.yml').read_text(encoding='utf-8'))
    (job,) = setup['jobs'].values()
    command = '\n'.join(
        line for line in job['steps'][1]['run']['command'].splitlines() if 'git fetch' not in line
    )
    command = command.replace(
        'python3 scripts/ci_change_scope.py',
        f'{_bash_path(Path(sys.executable))} '
        f'{_bash_path(PROJECT_ROOT / "scripts" / "ci_change_scope.py")}',
    )
    files = re.search(r'--paths (?P<paths>\S+) \\\n\s+--output (?P<output>\S+)', command)
    assert files is not None, command
    for name in ('paths', 'output'):
        command = command.replace(files[name], _bash_path(files_directory / Path(files[name]).name))
    return command, files_directory / Path(files['output']).name


def _run_the_setup_step(*, repository: Path, files_directory: Path) -> tuple[str, dict[str, str]]:
    """Run the choosing step in a repository, as CircleCI runs it.

    Returns:
        What the step printed, and the parameters it wrote.

    """
    command, output = _setup_step_command(files_directory=files_directory)
    git(repository=repository, arguments=['update-ref', 'refs/remotes/origin/main', 'main'])
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith('GIT_')
    } | {'CIRCLE_BRANCH': 'feature'}
    completed = run_command(
        command=['bash', '-c', command],
        environment=environment,
        timeout_seconds=60.0,
        capture_output=OutputCapture.TOGETHER,
        working_directory=repository,
    )
    assert completed.returncode == 0, completed.stdout
    parameters = json.loads(output.read_text(encoding='utf-8'))
    return completed.stdout or '', parameters


def test_the_setup_step_reads_the_branchs_change_since_it_left_main(repository, tmp_path):
    """Markdown changed since the merge-base: markdown, and the step names the path."""
    (repository / 'notes.md').write_text('# Notes, revised\n', encoding='utf-8')
    git(repository=repository, arguments=['commit', '--quiet', '-am', 'notes'])

    printed, parameters = _run_the_setup_step(repository=repository, files_directory=tmp_path)

    assert parameters == {'test-scope': 'markdown', 'browser-load-check': 'skip'}
    assert 'Test scope: markdown' in printed
    assert 'notes.md' in printed


def test_the_setup_step_runs_everything_for_a_code_change(repository, tmp_path):
    """Code changed alongside Markdown: all."""
    (repository / 'notes.md').write_text('# Notes, revised\n', encoding='utf-8')
    (repository / 'engine.py').write_text('VALUE = 2\n', encoding='utf-8')
    git(repository=repository, arguments=['commit', '--quiet', '-am', 'both'])

    _, parameters = _run_the_setup_step(repository=repository, files_directory=tmp_path)

    assert parameters == {'test-scope': 'all', 'browser-load-check': 'skip'}


def test_a_code_file_renamed_to_markdown_runs_everything(repository, tmp_path):
    """Both sides of a rename are listed, so renaming code to .md is not a Markdown-only change."""
    git(repository=repository, arguments=['mv', 'engine.py', 'engine.md'])
    git(repository=repository, arguments=['commit', '--quiet', '-m', 'rename'])

    printed, parameters = _run_the_setup_step(repository=repository, files_directory=tmp_path)

    assert parameters == {'test-scope': 'all', 'browser-load-check': 'skip'}
    assert 'engine.md, engine.py' in printed


def test_the_setup_step_takes_paths_bash_would_otherwise_split_or_unescape(repository, tmp_path):
    """Its files under a path with a space and a backslash: the step still writes them.

    Windows' paths reached bash unquoted and lost their backslashes (CircleCI job 4618); this
    checks the same substitution on any platform. On Windows the backslash separates two
    folders, as in the paths that broke; elsewhere it is part of one folder's name.
    """
    (repository / 'notes.md').write_text('# Notes, revised\n', encoding='utf-8')
    git(repository=repository, arguments=['commit', '--quiet', '-am', 'notes'])
    files_directory = tmp_path / 'step files\\here'
    # Two folders on Windows (CircleCI job 4698: WinError 3 without parents=True)
    files_directory.mkdir(parents=True)

    _, parameters = _run_the_setup_step(repository=repository, files_directory=files_directory)

    assert parameters == {'test-scope': 'markdown', 'browser-load-check': 'skip'}
    assert (files_directory / 'changed-paths.txt').read_text(encoding='utf-8') == 'notes.md\n'


def test_no_list_of_changed_paths_runs_everything(tmp_path, monkeypatch, capsys):
    """No list (git found no merge-base): all, and the script says why."""
    monkeypatch.setenv('CIRCLE_BRANCH', 'feature')
    output = tmp_path / 'parameters.json'

    exit_code = ci_change_scope.main([
        '--paths',
        str(tmp_path / 'missing.txt'),
        '--output',
        str(output),
    ])

    assert exit_code == 0
    assert json.loads(output.read_text(encoding='utf-8')) == {
        'test-scope': 'all',
        'browser-load-check': 'run',
    }
    assert 'git could not tell' in capsys.readouterr().out
