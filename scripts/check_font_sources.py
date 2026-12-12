"""Fetch every remote source of every font catalog and compare its bytes with the catalog's pin.

A development check, run by hand (``nox -s font-sources``), never in the pre-push gate or CI:
it uses the network, and a host's answer can change without any change here. Each remote source
of each catalog file (Fontsource, a GitHub release asset, a release archive's member, a plain
URL) is fetched on its own, as if it were the file's only source, through
``glitchygames.fonts.fetch`` (so a zip is checked against its ``asset_sha256`` before its member
against the file's pin); each
license artifact whose origin is a URL is fetched and checked too. One line per source:

    ok   <font id> <url>
    FAIL <font id> <url>: <reason>

then a count. Bundled files and committed artifacts are checked offline by the catalog tests.

Usage:
    uv run python -m scripts.check_font_sources [--catalog PATH ...]

With no ``--catalog``, every ``catalog.toml`` in a ``fonts`` folder under ``src/`` (the engine's
catalog, its probe's, and any game's own) is checked.

Exit codes: ``ExitCode.SUCCESS`` when every source matches its pin (or there is none);
``ExitCode.UNUSABLE_INPUT`` when a source fails or a catalog cannot be read;
``ExitCode.SERVICE_UNAVAILABLE`` when downloads are forbidden (``GLITCHYGAMES_FONT_DOWNLOADS``).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.catalog import BundledSource, download_url, load_catalog
from glitchygames.fonts.downloads import FontDownloadsDisabledError
from glitchygames.fonts.fetch import fetch_artifact, fetch_file, font_client
from glitchygames.fonts.fetch_results import FetchFailure

if TYPE_CHECKING:
    from collections.abc import Sequence

    import httpx2

    from glitchygames.fonts.catalog import FontCatalog
    from glitchygames.fonts.fetch import FontClient
    from glitchygames.fonts.fetch_results import FetchedFile

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
FONTS_FOLDER_NAME: Final[str] = 'fonts'
CATALOG_FILE_NAME: Final[str] = 'catalog.toml'


class SourceCheck(BaseModel):
    """One remote source's check.

    Attributes:
        font_id: The face the source belongs to.
        url: The URL fetched.
        problem: Why its bytes are not the pinned ones, or None when they are.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    url: str
    problem: str | None


def project_font_catalogs(*, project_root: Path = PROJECT_ROOT) -> list[Path]:
    """Find every font catalog under the project's ``src/``.

    Args:
        project_root: The repository's root.

    Returns:
        list[Path]: Each ``catalog.toml`` with a ``fonts`` folder in its path, sorted.
    """
    source_root = project_root / 'src'
    return sorted(
        path
        for path in source_root.rglob(CATALOG_FILE_NAME)
        if FONTS_FOLDER_NAME in path.relative_to(source_root).parts
    )


def _ignore_progress(bytes_received_delta: int) -> None:
    """Show no progress: the check prints one line per source when it is done."""
    del bytes_received_delta


def _problem(*, result: FetchedFile | FetchFailure) -> str | None:
    """Give a fetch's failure reasons, or None for verified bytes.

    Returns:
        str | None: The reasons joined, or None.
    """
    if isinstance(result, FetchFailure):
        return '; '.join(result.reasons)
    return None


async def check_catalog(*, catalog: FontCatalog, client: FontClient) -> list[SourceCheck]:
    """Fetch each remote source and URL artifact of a catalog alone and compare it with its pin.

    Args:
        catalog: The catalog.
        client: A font client (``font_client``).

    Returns:
        list[SourceCheck]: One check per source and URL artifact, in catalog order.
    """
    checks: list[SourceCheck] = []
    for entry in catalog.fonts:
        for font_file in entry.files:
            for source in font_file.sources:
                if isinstance(source, BundledSource):
                    continue
                result = await fetch_file(
                    entry=entry,
                    file=font_file.model_copy(update={'sources': (source,)}),
                    client=client,
                    progress=_ignore_progress,
                )
                checks.append(
                    SourceCheck(
                        font_id=entry.id,
                        url=download_url(source=source, file_format=font_file.format),
                        problem=_problem(result=result),
                    )
                )
        for artifact in entry.required_artifacts:
            if not artifact.is_fetched:
                continue
            result = await fetch_artifact(
                entry=entry, artifact=artifact, client=client, progress=_ignore_progress
            )
            checks.append(
                SourceCheck(font_id=entry.id, url=artifact.origin, problem=_problem(result=result))
            )
    return checks


async def _check_catalogs(
    *, catalogs: Sequence[FontCatalog], transport: httpx2.AsyncBaseTransport | None
) -> list[SourceCheck]:
    """Check every catalog with one client.

    Returns:
        list[SourceCheck]: Every check, catalog by catalog.
    """
    checks: list[SourceCheck] = []
    async with font_client(transport=transport) as client:
        for catalog in catalogs:
            checks.extend(await check_catalog(catalog=catalog, client=client))
    return checks


def main(
    argv: Sequence[str] | None = None, *, transport: httpx2.AsyncBaseTransport | None = None
) -> int:
    """Run the check.

    Args:
        argv: The arguments, or None for ``sys.argv``.
        transport: The transport downloads use (a test's host doubles), or None for the network.

    Returns:
        int: The exit code (see the module docstring).
    """
    parser = argparse.ArgumentParser(
        prog='check_font_sources', description=(__doc__ or '').split('\n')[0]
    )
    parser.add_argument(
        '--catalog',
        dest='catalogs',
        action='append',
        type=Path,
        help='a catalog to check (repeatable; default: every font catalog under src/)',
    )
    options = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    paths: list[Path] = options.catalogs or project_font_catalogs()
    try:
        catalogs = [load_catalog(path=path) for path in paths]
    except (OSError, ValueError) as error:
        sys.stderr.write(f'check_font_sources: {error}\n')
        return ExitCode.UNUSABLE_INPUT
    try:
        checks = asyncio.run(_check_catalogs(catalogs=catalogs, transport=transport))
    except FontDownloadsDisabledError as error:
        sys.stderr.write(f'check_font_sources: {error}\n')
        return ExitCode.SERVICE_UNAVAILABLE
    for check in checks:
        if check.problem is None:
            sys.stdout.write(f'ok   {check.font_id} {check.url}\n')
        else:
            sys.stdout.write(f'FAIL {check.font_id} {check.url}: {check.problem}\n')
    matching = sum(check.problem is None for check in checks)
    sys.stdout.write(f'{matching} of {len(checks)} remote sources match their pins\n')
    return ExitCode.SUCCESS if matching == len(checks) else ExitCode.UNUSABLE_INPUT


if __name__ == '__main__':
    raise SystemExit(main())
