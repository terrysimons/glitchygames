r"""Add fonts to the engine's font catalog, computing each file's hash, size and scripts.

The catalog (``src/glitchygames/fonts/catalog.toml``) is written only through this tool, with
tomlkit so the file's comments survive. The tool measures the font file itself (SHA-256, byte
count, covered scripts), validates the new entry through the catalog models, refuses an id that
already exists, and re-loads the catalog after writing to prove it still parses.
``refresh-scripts`` sets existing entries' ``scripts`` to what their bundled files cover now
(after ``SCRIPT_CHARACTERS`` gains a script, a face that has it must declare it).

Usage:
    uv run python -m scripts.font_catalog add --font-path FILE --id ID --family NAME \\
        --weight 400 --kind readable --spdx OFL-1.1 --license-text DIR/OFL.txt \\
        --bundled DIR/File.ttf [--fontsource ID:VERSION:SUBSET:WEIGHT:STYLE] \\
        [--github REPOSITORY:TAG:ASSET] [--reserved-font-name NAME] [--review TEXT]
    uv run python -m scripts.font_catalog refresh-scripts [--catalog PATH] [--id ID]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import get_args

import pygame
import tomlkit
from pydantic import BaseModel, ConfigDict
from tomlkit.items import AoT

from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    BundledSource,
    FontEntry,
    FontKind,
    FontSource,
    FontsourceSource,
    GithubSource,
    LicenseArtifact,
    load_catalog,
)
from glitchygames.fonts.scripts import covered_scripts

FONTSOURCE_FIELD_COUNT = 5
GITHUB_FIELD_COUNT = 3


def _entry_document(*, entry: FontEntry) -> str:
    """Render an entry as the catalog's ``[[font]]`` TOML text.

    Args:
        entry: The validated entry.

    Returns:
        str: The TOML text, keys in the catalog's layout order.
    """
    license_fields: dict[str, str] = {'spdx': entry.license.spdx, 'text': entry.license.text}
    if entry.license.reserved_font_name is not None:
        license_fields['reserved_font_name'] = entry.license.reserved_font_name
    if entry.license.review is not None:
        license_fields['review'] = entry.license.review
    font: dict[str, object] = {
        'id': entry.id,
        'family': entry.family,
        'weight': entry.weight,
        'italic': entry.italic,
        'kinds': sorted(entry.kinds),
    }
    if entry.grid is not None:
        font['grid'] = entry.grid
    font['scripts'] = sorted(entry.scripts)

    # tomlkit emits a dict's sub-tables after its arrays of tables, so each table is dumped on
    # its own under a header written here, which keeps the catalog's layout (license first).
    parts = ['[[font]]\n', tomlkit.dumps(font), '\n[font.license]\n', tomlkit.dumps(license_fields)]
    for artifact in entry.required_artifacts:
        parts.extend(['\n[[font.required_artifacts]]\n', tomlkit.dumps(artifact.model_dump())])
    for file in entry.files:
        file_fields = {'format': file.format, 'sha256': file.sha256, 'bytes': file.bytes}
        parts.extend(['\n[[font.files]]\n', tomlkit.dumps(file_fields)])
        for source in file.sources:
            parts.extend(['\n[[font.files.sources]]\n', tomlkit.dumps(source.model_dump())])
    return ''.join(parts)


class NewFontEntry(BaseModel):
    """What a person supplies for a new catalog entry; the tool measures the rest.

    Attributes:
        font_id: The new entry's id.
        family: The family name.
        weight: The numeric CSS weight.
        italic: Whether the face is italic.
        kinds: What the face is good for.
        grid: The pixel grid size, for pixel faces.
        spdx: The SPDX license identifier.
        license_text: A path relative to the catalog folder, or a URL.
        reserved_font_name: The OFL Reserved Font Name, if any.
        review: The owner's review note for a restricted license, if any (the license rule:
            a restricted license is flagged for the owner, and the decision is recorded here).
        sources: Where the file can be obtained, in order.
        required_artifacts: The license artifacts to record (Task 14 derives them; until then
            they are given), written under ``[[font.required_artifacts]]``.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    family: str
    weight: int
    italic: bool
    kinds: Sequence[str]
    grid: int | None
    spdx: str
    license_text: str
    reserved_font_name: str | None
    review: str | None
    sources: Sequence[FontSource]
    required_artifacts: Sequence[LicenseArtifact] = ()


def add_entry(*, catalog_path: Path, font_path: Path, new_entry: NewFontEntry) -> FontEntry:
    """Measure a font file and append its entry to a catalog.

    Args:
        catalog_path: The catalog TOML file.
        font_path: The font file to measure.
        new_entry: The entry's id, family, license and sources.

    Returns:
        FontEntry: The entry that was written.

    Raises:
        ValueError: If the id already exists or the candidate catalog fails validation.
    """
    font_bytes = font_path.read_bytes()
    entry = FontEntry.model_validate({
        'id': new_entry.font_id,
        'family': new_entry.family,
        'weight': new_entry.weight,
        'italic': new_entry.italic,
        'kinds': list(new_entry.kinds),
        'grid': new_entry.grid,
        'scripts': sorted(covered_scripts(font_path=font_path)),
        'license': {
            'spdx': new_entry.spdx,
            'text': new_entry.license_text,
            'reserved_font_name': new_entry.reserved_font_name,
            'review': new_entry.review,
        },
        'required_artifacts': [artifact.model_dump() for artifact in new_entry.required_artifacts],
        'files': [
            {
                'format': font_path.suffix.removeprefix('.').lower(),
                'sha256': hashlib.sha256(font_bytes).hexdigest(),
                'bytes': len(font_bytes),
                'sources': [source.model_dump() for source in new_entry.sources],
            },
        ],
    })

    existing_text = catalog_path.read_text(encoding='utf-8')
    if load_catalog(path=catalog_path).entry(font_id=new_entry.font_id) is not None:
        message = f'font id {new_entry.font_id!r} already exists in {catalog_path}'
        raise ValueError(message)

    # Appending text keeps every existing comment and byte of the file as it was. The candidate
    # is validated in a temporary file beside the catalog, then moved over it in one step, so a
    # candidate that fails validation never reaches the catalog.
    separator = '' if not existing_text.strip() else '\n'
    candidate_text = existing_text.rstrip('\n') + '\n' + separator + _entry_document(entry=entry)
    candidate_path = catalog_path.with_name(f'{catalog_path.name}.candidate')
    candidate_path.write_text(candidate_text, encoding='utf-8')
    try:
        load_catalog(path=candidate_path)
        candidate_path.replace(catalog_path)
    finally:
        candidate_path.unlink(missing_ok=True)
    return entry


class ScriptsChange(BaseModel):
    """One entry whose declared scripts ``refresh_scripts`` corrected.

    Attributes:
        font_id: The entry's id.
        before: The scripts it declared, sorted.
        after: The scripts its bundled files cover, sorted (what it declares now).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_id: str
    before: tuple[str, ...]
    after: tuple[str, ...]


def refresh_scripts(*, catalog_path: Path, font_id: str | None) -> list[ScriptsChange]:
    """Set each entry's ``scripts`` to the scripts its bundled files cover.

    An entry with no bundled file has nothing to measure and is left as written. The catalog is
    edited through tomlkit (every comment and other value kept), validated in a candidate file
    and moved over the catalog in one step; a catalog with nothing to correct is not rewritten.

    Args:
        catalog_path: The catalog TOML file.
        font_id: The one entry to refresh (any case), or None for every entry.

    Returns:
        list[ScriptsChange]: The entries changed, in catalog order.

    Raises:
        ValueError: If ``font_id`` names no entry, or the candidate catalog fails validation.
    """
    catalog = load_catalog(path=catalog_path)
    if font_id is not None and catalog.entry(font_id=font_id) is None:
        message = f'font id {font_id!r} is not in {catalog_path}'
        raise ValueError(message)
    document = tomlkit.parse(catalog_path.read_text(encoding='utf-8'))
    # load_catalog accepted the file, so without an array of font tables it has no entry
    font_tables = document.item('font') if 'font' in document else None
    if not isinstance(font_tables, AoT):
        return []
    changes: list[ScriptsChange] = []
    for entry, font_table in zip(catalog.fonts, font_tables.body, strict=True):
        if font_id is not None and entry.id.lower() != font_id.lower():
            continue
        bundled_paths = [
            path
            for path in (catalog.bundled_path(file=font_file) for font_file in entry.files)
            if path is not None
        ]
        if not bundled_paths:
            continue
        covered_scripts_set: set[str] = set()
        for path in bundled_paths:
            covered_scripts_set |= covered_scripts(font_path=path)
        covered = sorted(covered_scripts_set)
        if covered != sorted(entry.scripts):
            font_table['scripts'] = covered
            changes.append(
                ScriptsChange(
                    font_id=entry.id, before=tuple(sorted(entry.scripts)), after=tuple(covered)
                )
            )
    if changes:
        candidate_path = catalog_path.with_name(f'{catalog_path.name}.candidate')
        candidate_path.write_text(tomlkit.dumps(document), encoding='utf-8')
        try:
            load_catalog(path=candidate_path)
            candidate_path.replace(catalog_path)
        finally:
            candidate_path.unlink(missing_ok=True)
    return changes


def _split_fields(*, text: str, count: int, option: str) -> list[str]:
    """Split a colon-separated command-line value into exactly ``count`` fields.

    The last field may itself contain colons only if ``count`` allows; the split keeps the
    first ``count - 1`` colons, so a trailing asset name may hold more.

    Args:
        text: The command-line value.
        count: The number of fields expected.
        option: The option name, for the error message.

    Returns:
        list[str]: The fields.

    Raises:
        ValueError: If the value has fewer than ``count`` fields.
    """
    fields = text.split(':', count - 1)
    if len(fields) != count:
        message = f'{option} takes {count} colon-separated fields, got {text!r}'
        raise ValueError(message)
    return fields


def parse_fontsource(*, text: str) -> FontsourceSource:
    """Parse ``ID:VERSION:SUBSET:WEIGHT:STYLE``.

    Args:
        text: The command-line value.

    Returns:
        FontsourceSource: The source.
    """
    font_id, version, subset, weight, style = _split_fields(
        text=text, count=FONTSOURCE_FIELD_COUNT, option='--fontsource'
    )
    return FontsourceSource.model_validate({
        'kind': 'fontsource',
        'font_id': font_id,
        'version': version,
        'subset': subset,
        'weight': int(weight),
        'style': style,
    })


def parse_github(*, text: str) -> GithubSource:
    """Parse ``REPOSITORY:TAG:ASSET``.

    Args:
        text: The command-line value.

    Returns:
        GithubSource: The source.
    """
    repository, tag, asset = _split_fields(text=text, count=GITHUB_FIELD_COUNT, option='--github')
    return GithubSource.model_validate({
        'kind': 'github',
        'repository': repository,
        'tag': tag,
        'asset': asset,
    })


def _parse_bundled(value: str) -> FontSource:
    """Parse ``--bundled PATH`` (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        FontSource: The bundled source.
    """
    return BundledSource(kind='bundled', path=value)


def _parse_fontsource_value(value: str) -> FontSource:
    """Parse ``--fontsource``'s value (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        FontSource: The Fontsource source.
    """
    return parse_fontsource(text=value)


def _parse_github_value(value: str) -> FontSource:
    """Parse ``--github``'s value (argparse ``type=``).

    Args:
        value: The command-line value.

    Returns:
        FontSource: The GitHub source.
    """
    return parse_github(text=value)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        argparse.ArgumentParser: The parser, with ``add`` and ``refresh-scripts`` subcommands.
    """
    parser = argparse.ArgumentParser(
        prog='font_catalog', description=(__doc__ or '').split('\n')[0]
    )
    subcommands = parser.add_subparsers(dest='command', required=True)
    add = subcommands.add_parser('add', help='Measure a font file and add its catalog entry.')
    add.add_argument('--catalog', type=Path, default=ENGINE_CATALOG_PATH)
    add.add_argument('--font-path', type=Path, required=True)
    add.add_argument('--id', dest='font_id', required=True)
    add.add_argument('--family', required=True)
    add.add_argument('--weight', type=int, default=400)
    add.add_argument('--italic', action='store_true')
    add.add_argument(
        '--kind', dest='kinds', action='append', required=True, choices=get_args(FontKind)
    )
    add.add_argument('--grid', type=int)
    add.add_argument('--spdx', required=True)
    add.add_argument('--license-text', required=True)
    add.add_argument('--reserved-font-name')
    add.add_argument(
        '--review',
        metavar='TEXT',
        help="the owner's review of a restricted license (stored as the license's review)",
    )
    add.add_argument(
        '--bundled',
        dest='sources',
        action='append',
        type=_parse_bundled,
        metavar='PATH',
    )
    add.add_argument(
        '--fontsource',
        dest='sources',
        action='append',
        type=_parse_fontsource_value,
        metavar='ID:VERSION:SUBSET:WEIGHT:STYLE',
    )
    add.add_argument(
        '--github',
        dest='sources',
        action='append',
        type=_parse_github_value,
        metavar='REPOSITORY:TAG:ASSET',
    )
    refresh = subcommands.add_parser(
        'refresh-scripts',
        help="Set entries' scripts to what their bundled files cover now.",
    )
    refresh.add_argument('--catalog', type=Path, default=ENGINE_CATALOG_PATH)
    refresh.add_argument(
        '--id', dest='font_id', help='refresh only this entry (default: every entry)'
    )
    return parser


def _run_refresh_scripts(*, catalog_path: Path, font_id: str | None) -> int:
    """Run ``refresh-scripts`` and report each changed entry on a line.

    Returns:
        int: ``ExitCode.SUCCESS``, or ``ExitCode.UNUSABLE_INPUT`` when refused.
    """
    try:
        changes = refresh_scripts(catalog_path=catalog_path, font_id=font_id)
    except (ValueError, OSError, pygame.error) as error:
        sys.stderr.write(f'font_catalog: {error}\n')
        return ExitCode.UNUSABLE_INPUT
    if not changes:
        sys.stdout.write('no entry changed\n')
    for change in changes:
        sys.stdout.write(
            f'{change.font_id}: {" ".join(change.before)} -> {" ".join(change.after)}\n'
        )
    return ExitCode.SUCCESS


def main(argv: Sequence[str] | None = None) -> int:
    """Run the tool.

    Args:
        argv: The arguments, or None for ``sys.argv``.

    Returns:
        int: ``ExitCode.SUCCESS``, or ``ExitCode.UNUSABLE_INPUT`` when the entry is refused (a
            duplicate id, an invalid entry, a font file that cannot be read or opened, a catalog
            that cannot be read or written, an id ``refresh-scripts`` cannot find).
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    options = parser.parse_args(arguments)
    if options.command == 'refresh-scripts':
        return _run_refresh_scripts(catalog_path=options.catalog, font_id=options.font_id)
    sources = options.sources
    if not sources:
        parser.error('give at least one of --bundled, --fontsource, --github')
    try:
        entry = add_entry(
            catalog_path=options.catalog,
            font_path=options.font_path,
            new_entry=NewFontEntry(
                font_id=options.font_id,
                family=options.family,
                weight=options.weight,
                italic=options.italic,
                kinds=options.kinds,
                grid=options.grid,
                spdx=options.spdx,
                license_text=options.license_text,
                reserved_font_name=options.reserved_font_name,
                review=options.review,
                sources=sources,
            ),
        )
    except (ValueError, OSError, pygame.error) as error:
        sys.stderr.write(f'font_catalog: {error}\n')
        return ExitCode.UNUSABLE_INPUT
    sys.stdout.write(f'added {entry.id} ({entry.files[0].bytes} bytes)\n')
    return ExitCode.SUCCESS


if __name__ == '__main__':
    raise SystemExit(main())
