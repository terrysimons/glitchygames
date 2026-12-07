"""Every font license text and notice a catalog pins is kept byte for byte by git.

A catalog pins each license text and required artifact by SHA-256 and size, and the engine hashes
the file's raw bytes (``font_licenses.verify_artifact``). The repository's ``* text=auto`` gives a
Windows checkout CRLF line ends, which would change those bytes, so each pinned path must be
``-text`` in ``.gitattributes`` (Task 14 review, the owner, 2026-12-07). This checks every
committed font catalog's pinned paths, and the paths the catalog tool writes new artifacts to
(``licenses/<family>/`` beside a catalog), with ``git check-attr``, and that the bytes git
holds for each pinned file (the index, what a commit and so a fresh clone get) are the pinned
bytes: a working tree can match its pins while git stores other line ends (eleven core OFL.txt
files did until this check, 2026-12-07).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from glitchygames.fonts.catalog import HTTPS_PREFIX, BundledSource, load_catalog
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


def font_catalogs() -> list[Path]:
    """Every committed font catalog: each ``catalog.toml`` in a ``fonts`` folder, and the fixtures'.

    Returns:
        list[Path]: The catalogs.
    """
    source_root = PROJECT_ROOT / 'src'
    found = [
        path
        for path in source_root.rglob('catalog.toml')
        if 'fonts' in path.relative_to(source_root).parts
    ]
    return sorted([*found, FIXTURE_CATALOG])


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
    assert 'src/glitchygames/fonts/core/noto-sans/OFL.txt' in paths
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
    """The check can fail: a license beside a core face with no matching pattern is named."""
    planted = 'src/glitchygames/fonts/core/noto-sans/NOTICE'

    assert paths_git_may_rewrite(paths=[planted, 'src/glitchygames/fonts/core/lexend/OFL.txt']) == [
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

    assert len(pinned) > 50
    assert not_as_pinned == []
    assert held_otherwise == []
