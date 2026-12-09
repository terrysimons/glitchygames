"""Every font license text and notice a catalog pins is kept byte for byte by git.

A catalog pins each license text and required artifact by SHA-256 and size, and the engine hashes
the file's raw bytes (``font_licenses.verify_artifact``). The repository's ``* text=auto`` gives a
Windows checkout CRLF line ends, which would change those bytes, so each pinned path must be
``-text`` in ``.gitattributes`` (Task 14 review, the owner, 2026-12-07). This checks every
committed font catalog's pinned paths, and the paths the catalog tool writes new artifacts to
(``licenses/<family>/`` beside a catalog), with ``git check-attr``, and that the bytes git
holds for each pinned file (the index, what a commit and so a fresh clone get) are the pinned
bytes: a working tree can match its pins while git stores other line ends (eleven core OFL.txt
files did until this check, 2026-12-07). And the license policy runs on every game's catalog,
not only the engine's (``tests/fonts/test_font_catalog.py`` checks the engine's entry by entry).
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    HTTPS_PREFIX,
    BundledSource,
    load_catalog,
)
from glitchygames.fonts.font_licenses import license_problems
from glitchygames.process import OutputCapture, run_command

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GIT_TIMEOUT_SECONDS = 60
FIXTURE_CATALOG = PROJECT_ROOT / 'tests' / 'fonts' / 'fixtures' / 'catalog.toml'
# Where the catalog tool commits a downloaded artifact: licenses/<family-slug>/<file> beside the
# engine's catalog or a game's (a game package's fonts/ folder)
TOOL_WRITTEN_PATHS = (
    'src/glitchygames/fonts/licenses/some-family/NOTICE',
    'src/glitchygames/fonts/licenses/some-family/COPYRIGHT.md',
    'src/games/some-game/src/some_game/fonts/licenses/some-family/LICENSE',
)


def source_catalogs(*, project_root: Path) -> list[Path]:
    """Every font catalog under a project's src/: each ``catalog.toml`` in a ``fonts`` folder.

    Returns:
        list[Path]: The catalogs, sorted.
    """
    source_root = project_root / 'src'
    return sorted(
        path
        for path in source_root.rglob('catalog.toml')
        if 'fonts' in path.relative_to(source_root).parts
    )


def font_catalogs() -> list[Path]:
    """Every committed font catalog: each ``catalog.toml`` in a ``fonts`` folder, and the fixtures'.

    Returns:
        list[Path]: The catalogs.
    """
    return sorted([*source_catalogs(project_root=PROJECT_ROOT), FIXTURE_CATALOG])


def pinned_license_paths() -> list[str]:
    """Every license text and committed artifact the font catalogs pin, from the repository root.

    Returns:
        list[str]: The paths, sorted, each once.
    """
    paths: set[str] = set()
    for catalog_path in font_catalogs():
        catalog = load_catalog(path=catalog_path)
        for entry in catalog.fonts:
            origins = [entry.license.text]
            origins.extend(
                artifact.origin for artifact in entry.required_artifacts if not artifact.is_fetched
            )
            paths.update(
                (catalog.directory / origin).resolve().relative_to(PROJECT_ROOT).as_posix()
                for origin in origins
                if not origin.startswith(HTTPS_PREFIX)
            )
    return sorted(paths)


def paths_git_may_rewrite(*, paths: list[str]) -> list[str]:
    """Name the paths whose ``text`` attribute is not unset (git may change their line ends).

    Args:
        paths: Paths from the repository root (they need not exist).

    Returns:
        list[str]: Each path with its attribute, for those not ``-text``.
    """
    completed = run_command(
        command=['git', 'check-attr', '-z', 'text', '--', *paths],
        environment=os.environ,
        working_directory=PROJECT_ROOT,
        capture_output=OutputCapture.APART,
        timeout_seconds=GIT_TIMEOUT_SECONDS,
    )
    assert completed.returncode == 0, completed.stderr
    fields = completed.stdout.split('\0')
    answers = zip(fields[0::3], fields[2::3], strict=False)
    return [f'{path}: text {value}' for path, value in answers if path and value != 'unset']


def test_the_catalogs_pin_license_paths() -> None:
    """Not vacuous: the engine's, the probe's and the fixtures' license texts are all found."""
    paths = pinned_license_paths()

    assert 'src/glitchygames/fonts/bitstream_vera/COPYRIGHT.TXT' in paths
    assert 'src/glitchygames/fonts/licenses/noto-sans/OFL.txt' in paths
    assert 'src/glitchygames/fonts/licenses/noto-sans-thai/LICENSE' in paths
    assert 'src/glitchygames/fonts/probe/OFL.txt' in paths
    assert 'tests/fonts/fixtures/noto-sans-thai/OFL.txt' in paths


def test_every_pinned_license_path_is_kept_byte_for_byte() -> None:
    """Each pinned license text and artifact is ``-text`` in ``.gitattributes``."""
    assert paths_git_may_rewrite(paths=pinned_license_paths()) == []


def test_the_paths_the_catalog_tool_writes_are_kept_byte_for_byte() -> None:
    """A new artifact under licenses/ (the engine's or a game's) is ``-text`` before it exists."""
    assert paths_git_may_rewrite(paths=list(TOOL_WRITTEN_PATHS)) == []


def test_an_unmarked_path_is_reported() -> None:
    """The check can fail: a license beside a font with no matching pattern is named."""
    planted = 'src/glitchygames/fonts/probe/NOTICE'

    assert paths_git_may_rewrite(paths=[planted, 'src/glitchygames/fonts/probe/OFL.txt']) == [
        f'{planted}: text auto'
    ]


def pinned_files() -> list[tuple[str, str, int]]:
    """Every file the font catalogs pin and the repository holds: path, SHA-256 and size.

    Returns:
        list[tuple[str, str, int]]: Bundled font files and committed artifacts, sorted.
    """
    pinned: set[tuple[str, str, int]] = set()
    for catalog_path in font_catalogs():
        catalog = load_catalog(path=catalog_path)
        for entry in catalog.fonts:
            items = [
                (artifact.origin, artifact.sha256, artifact.bytes)
                for artifact in entry.required_artifacts
                if not artifact.is_fetched
            ]
            items.extend(
                (source.path, font_file.sha256, font_file.bytes)
                for font_file in entry.files
                for source in font_file.sources
                if isinstance(source, BundledSource)
            )
            pinned.update(
                (
                    (catalog.directory / origin).resolve().relative_to(PROJECT_ROOT).as_posix(),
                    sha256,
                    size,
                )
                for origin, sha256, size in items
            )
    return sorted(pinned)


def _git_lines(*, command: list[str]) -> list[str]:
    """Run a git command in the repository and give its output's lines.

    Returns:
        list[str]: The lines.
    """
    completed = run_command(
        command=command,
        environment=os.environ,
        working_directory=PROJECT_ROOT,
        capture_output=OutputCapture.APART,
        timeout_seconds=GIT_TIMEOUT_SECONDS,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.splitlines()


def test_git_holds_every_pinned_file_with_its_pinned_bytes() -> None:
    """The index holds each bundled font and committed artifact exactly as the catalog pins it.

    The working tree's file must have the pinned hash, and the index's object must be that file's
    raw bytes (``git hash-object --no-filters``, so no line-end conversion), compared by object
    id: the output stays hex text, so no line end of the file is ever decoded here.
    """
    pinned = pinned_files()
    paths = [path for path, _sha256, _size in pinned]
    not_as_pinned = [
        path
        for path, sha256, size in pinned
        if (content := (PROJECT_ROOT / path).read_bytes())
        and (hashlib.sha256(content).hexdigest(), len(content)) != (sha256, size)
    ]
    raw_ids = _git_lines(command=['git', 'hash-object', '--no-filters', '--', *paths])
    index_ids = {
        line.split('\t', maxsplit=1)[1]: line.split()[1]
        for line in _git_lines(command=['git', 'ls-files', '--stage', '--', *paths])
    }
    held_otherwise = [
        path for path, raw_id in zip(paths, raw_ids, strict=True) if index_ids.get(path) != raw_id
    ]

    # A floor, so an empty walk never passes (49 files since the RFN faces' name-table
    # COPYRIGHT.txt files went, 2026-12-08)
    assert len(pinned) > 40
    assert not_as_pinned == []
    assert held_otherwise == []


# --- the license policy on every game's catalog (Task 19 review, Important 4)

BRAVE_FONTS_FOLDER = (
    PROJECT_ROOT / 'src' / 'games' / 'brave-adventurer' / 'src' / 'brave_adventurer_core' / 'fonts'
)


def license_problems_of_every_catalog_but_the_engines(*, project_root: Path) -> list[str]:
    """Run the license check on each catalog under a project's src/ other than the engine's.

    The rest are the games' own catalogs (and the probe's): a game's face must meet the same
    policy, its license accepted and its license text and committed artifacts present and hashing
    to their pins (the global constraint: the catalog test fails a face with neither license text
    nor an allowed license).

    Returns:
        list[str]: Every problem, each naming its entry; empty when all are fine.
    """
    problems: list[str] = []
    for catalog_path in source_catalogs(project_root=project_root):
        if catalog_path == ENGINE_CATALOG_PATH:
            continue
        catalog = load_catalog(path=catalog_path)
        for entry in catalog.fonts:
            problems.extend(license_problems(entry=entry, catalog=catalog))
    return problems


def test_every_game_catalogs_licenses_have_no_problems() -> None:
    """Each game catalog's entries (Brave's Tiny5 among them) pass the license check."""
    game_entries = {
        (catalog_path.parent.parent.name, entry.id)
        for catalog_path in source_catalogs(project_root=PROJECT_ROOT)
        if catalog_path != ENGINE_CATALOG_PATH
        for entry in load_catalog(path=catalog_path).fonts
    }
    # The check has real work: a game's own entry is found
    assert ('brave_adventurer_core', 'tiny5-regular') in game_entries

    assert license_problems_of_every_catalog_but_the_engines(project_root=PROJECT_ROOT) == []


def planted_game_project(*, root: Path) -> Path:
    """Copy Brave's catalog folder (catalog and license artifacts) into a planted game.

    Returns:
        Path: The planted game's fonts folder.
    """
    fonts_folder = root / 'src' / 'games' / 'planted' / 'src' / 'planted_game' / 'fonts'
    shutil.copytree(BRAVE_FONTS_FOLDER, fonts_folder)
    return fonts_folder


def test_the_game_catalog_check_passes_a_planted_copy_of_braves_catalog(tmp_path: Path) -> None:
    """The planted copy is found and is clean, so each failure below is its one change."""
    planted_game_project(root=tmp_path)

    assert len(source_catalogs(project_root=tmp_path)) == 1
    assert license_problems_of_every_catalog_but_the_engines(project_root=tmp_path) == []


def test_the_game_catalog_check_fails_a_restricted_license(tmp_path: Path) -> None:
    """Planted defect: a game entry whose license is not accepted and has no review note."""
    catalog_path = planted_game_project(root=tmp_path) / 'catalog.toml'
    text = catalog_path.read_text(encoding='utf-8')
    catalog_path.write_text(
        text.replace('spdx = "OFL-1.1"', 'spdx = "LicenseRef-Proprietary"'), encoding='utf-8'
    )

    problems = license_problems_of_every_catalog_but_the_engines(project_root=tmp_path)

    assert problems == [
        "tiny5-regular: license 'LicenseRef-Proprietary' is not accepted and has no review note"
    ]


def test_the_game_catalog_check_fails_one_changed_byte_of_a_license_text(tmp_path: Path) -> None:
    """Planted defect: a game's committed LICENSE no longer hashes to its pin."""
    license_path = planted_game_project(root=tmp_path) / 'licenses' / 'tiny5' / 'LICENSE'
    content = bytearray(license_path.read_bytes())
    content[0] ^= 0x01
    license_path.write_bytes(bytes(content))

    problems = license_problems_of_every_catalog_but_the_engines(project_root=tmp_path)

    assert problems
    assert all(problem.startswith('tiny5-regular:') for problem in problems)
    assert any('LICENSE' in problem for problem in problems)
