"""Choose which tests a CircleCI pipeline runs: every test job, or only the Markdown checks.

It also chooses whether a branch's pipeline runs the browser games' load check
(``browser-load-check``: ``run`` or ``skip``; ``choose_browser_load_check``). The owner approved
it in pull requests on 2026-12-19, so the check is proven on CircleCI before deploy-docs, which
runs it before every publish on main, can block a deploy. It runs when the change touches
anything a browser bundle or the check is built from (``BROWSER_PATH_PATTERNS``), and is skipped
for the rest (tests, docs, plans, other scripts, the infrastructure, the AI service). Main skips
the pull-request job, because deploy-docs checks there; so does a Markdown-only change.

A change whose every path is Markdown (``MARKDOWN_PATTERN``, each local pre-commit hook's own
``exclude``: a Markdown-only change runs no hook but the large-file check) leaves out the test
jobs and checks-linux and runs the Markdown checks instead: the strict docs build, the large-file
check and the tests that read Markdown (the owner, 2026-11-20, via the coordinator: a plan-only
pull request waited hours for the single macOS queue). A font license artifact named ``.md`` is
package data, never Markdown here (``PINNED_FONT_LICENSE_PATTERN``). Main always runs
everything, as does a pipeline with no branch (a tag) or a change this can't read.

CircleCI's setup configuration (.circleci/config.yml) runs this before anything is installed, so
it uses Python's standard library only and runs nothing itself: the setup step lists the change
with git (every path that differs between the branch and its merge-base with origin/main, both
sides of a rename, ``--no-renames``, so code renamed to ``.md`` runs everything) into a file, or
leaves no file when git can't tell, and this reads it and writes the ``test-scope`` parameter the
continuation passes to .circleci/continue_config.yml::

    python3 scripts/ci_change_scope.py --paths CHANGED_PATHS_FILE --output PARAMETERS_FILE

Tests: tests/test_ci_change_scope.py; the configuration's side: tests/test_ci_config.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

# A Markdown path: .pre-commit-config.yaml's exclude, the one definition (a test holds them equal)
MARKDOWN_PATTERN: Final = r'\.md$'
# A font license artifact committed beside its face (the licenses/ folder beside any catalog
# under a fonts folder: fonts/licenses/, the probe's fonts/probe/licenses/, the fixtures'):
# package data whose SHA-256 the catalog pins, so a change to one runs every test job even when it
# is named .md. The hooks still skip it, as they skip all Markdown: a hook rewriting its bytes
# would break its pin.
PINNED_FONT_LICENSE_PATTERN: Final = r'(^|/)fonts/(.+/)?licenses/'
TEST_SCOPE_ALL: Final = 'all'
TEST_SCOPE_MARKDOWN: Final = 'markdown'
# continue_config.yml's test-scope values, in its enum's order
TEST_SCOPES: Final = (TEST_SCOPE_ALL, TEST_SCOPE_MARKDOWN)
# The branch whose every pipeline runs everything (merges, and the deploys after them)
ALWAYS_TESTED_BRANCH: Final = 'main'
# What a browser bundle or the load check is built from (scripts/build_browser_bundle.py's
# inputs; tests/test_ci_change_scope.py holds every one of them to these): the engine package,
# the games' and apps' members (the bundled packages and their pyproject.toml), the browser
# shell, the pygame-ce submodule (its pointer, and .gitmodules), the lock (the download client's
# wheels, every version), the project's settings, the bundle, measurement and check scripts and
# the scripts modules they import (browser_runtime_pins holds the pinned runtime files,
# workspace_packages finds the members, git_checkout lists their files), the nox session, and
# the CI job itself
BROWSER_PATH_PATTERNS: Final = (
    r'^src/glitchygames/',
    r'^src/games/',
    r'^src/apps/',
    r'^browser/',
    r'^third_party/pygame-ce(/|$)',
    r'^\.gitmodules$',
    r'^uv\.lock$',
    r'^pyproject\.toml$',
    r'^noxfile\.py$',
    r'^\.circleci/',
    r'^scripts/build_browser_bundle\.py$',
    r'^scripts/browser_runtime_pins\.py$',
    r'^scripts/measure_browser_frames\.py$',
    r'^scripts/frame_phase_probe\.py$',
    r'^scripts/machine_load\.py$',
    r'^scripts/check_browser_games_load\.py$',
    r'^scripts/workspace_packages\.py$',
    r'^scripts/git_checkout\.py$',
)
BROWSER_LOAD_CHECK_RUN: Final = 'run'
BROWSER_LOAD_CHECK_SKIP: Final = 'skip'
# continue_config.yml's browser-load-check values, in its enum's order
BROWSER_LOAD_CHECKS: Final = (BROWSER_LOAD_CHECK_RUN, BROWSER_LOAD_CHECK_SKIP)


def changes_only_markdown(*, paths: Sequence[str]) -> bool:
    """Tell whether a change holds Markdown only.

    Args:
        paths: The changed paths, as git names them.

    Returns:
        True when there is at least one path and every one is Markdown that is not a pinned font
        license artifact (``PINNED_FONT_LICENSE_PATTERN``).

    """
    return bool(paths) and all(
        re.search(MARKDOWN_PATTERN, path) and not re.search(PINNED_FONT_LICENSE_PATTERN, path)
        for path in paths
    )


def choose_test_scope(*, branch: str | None, paths: Sequence[str] | None) -> str:
    """Choose the pipeline's test scope.

    Args:
        branch: The pipeline's branch (``CIRCLE_BRANCH``), or None or empty for a tag.
        paths: The changed paths, or None when they couldn't be read.

    Returns:
        ``markdown`` for a branch other than main whose change is Markdown only, else ``all``.

    """
    if not branch or branch == ALWAYS_TESTED_BRANCH or paths is None:
        return TEST_SCOPE_ALL
    return TEST_SCOPE_MARKDOWN if changes_only_markdown(paths=paths) else TEST_SCOPE_ALL


def changes_a_browser_build(*, paths: Sequence[str]) -> bool:
    """Tell whether a change touches what a browser bundle or the load check is built from.

    Args:
        paths: The changed paths, as git names them.

    Returns:
        True when any path matches ``BROWSER_PATH_PATTERNS``.

    """
    return any(re.search(pattern, path) for path in paths for pattern in BROWSER_PATH_PATTERNS)


def choose_browser_load_check(*, branch: str | None, paths: Sequence[str] | None) -> str:
    """Choose whether the pipeline runs the pull-request job of the browser games' load check.

    Args:
        branch: The pipeline's branch (``CIRCLE_BRANCH``), or None or empty for a tag.
        paths: The changed paths, or None when they couldn't be read.

    Returns:
        ``skip`` on main (deploy-docs runs the check before it publishes) and for a change
        whose test scope is ``markdown``; otherwise ``run`` when the change touches a browser
        build's input, or when there is no branch or no changed path to tell from, else
        ``skip``.

    """
    if branch == ALWAYS_TESTED_BRANCH:
        return BROWSER_LOAD_CHECK_SKIP
    if choose_test_scope(branch=branch, paths=paths) == TEST_SCOPE_MARKDOWN:
        return BROWSER_LOAD_CHECK_SKIP
    if not branch or not paths or changes_a_browser_build(paths=paths):
        return BROWSER_LOAD_CHECK_RUN
    return BROWSER_LOAD_CHECK_SKIP


def read_changed_paths(*, paths_file: Path) -> list[str] | None:
    """Read the change the setup step listed: one path a line.

    Args:
        paths_file: The list git wrote (``git diff --name-only --no-renames``).

    Returns:
        The paths, sorted; None when there is no list (git couldn't tell).

    """
    if not paths_file.is_file():
        return None
    return sorted(line for line in paths_file.read_text(encoding='utf-8').splitlines() if line)


def main(argv: Sequence[str] | None = None) -> int:
    """Write the pipeline's parameters for the continuation and print the choice.

    Args:
        argv: The arguments (``--paths``, ``--output``), or None for the command line's.

    Returns:
        0: the parameters are written whatever the choices.

    """
    parser = argparse.ArgumentParser(description='Choose which tests a CircleCI pipeline runs.')
    parser.add_argument('--paths', type=Path, required=True, help="git's list of changed paths")
    parser.add_argument('--output', type=Path, required=True, help='the parameters JSON file')
    arguments = parser.parse_args(argv)
    branch = os.environ.get('CIRCLE_BRANCH')
    paths = read_changed_paths(paths_file=arguments.paths)
    scope = choose_test_scope(branch=branch, paths=paths)
    browser_load_check = choose_browser_load_check(branch=branch, paths=paths)
    arguments.output.write_text(
        json.dumps({'test-scope': scope, 'browser-load-check': browser_load_check}) + '\n',
        encoding='utf-8',
    )
    if paths is None:
        changed = f'no list of changed paths ({arguments.paths}): git could not tell'
    else:
        changed = f'{len(paths)} changed path(s): ' + ', '.join(paths)
    sys.stdout.write(f'Test scope: {scope} (branch {branch or "none"}; {changed})\n')
    sys.stdout.write(f'Browser load check: {browser_load_check}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
