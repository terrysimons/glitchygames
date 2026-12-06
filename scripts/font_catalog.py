r"""Add fonts to the engine's font catalog, computing each file's hash, size and scripts.

The catalog (``src/glitchygames/fonts/catalog.toml``) is written only through this tool, with
tomlkit so the file's comments survive. The tool measures the font file itself (SHA-256, byte
count, covered scripts), validates the new entry through the catalog models, refuses an id that
already exists, and re-loads the catalog after writing to prove it still parses.

Usage:
    uv run python -m scripts.font_catalog add --font-path FILE --id ID --family NAME \\
        --weight 400 --kind readable --spdx OFL-1.1 --license-text DIR/OFL.txt \\
        --bundled DIR/File.ttf [--fontsource ID:VERSION:SUBSET:WEIGHT:STYLE] \\
        [--github REPOSITORY:TAG:ASSET]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import get_args, override

import pygame.freetype
import tomlkit
from pydantic import BaseModel, ConfigDict

from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    BundledSource,
    FontEntry,
    FontKind,
    FontSource,
    FontsourceSource,
    GithubSource,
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
        sources: Where the file can be obtained, in order.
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
    sources: Sequence[FontSource]


def add_entry(*, catalog_path: Path, font_path: Path, new_entry: NewFontEntry) -> FontEntry:
    """Measure a font file and append its entry to a catalog.

    Args:
        catalog_path: The catalog TOML file.
        font_path: The font file to measure.
        new_entry: The entry's id, family, license and sources.

    Returns:
        FontEntry: The entry that was written.

    Raises:
        ValueError: If the id already exists in the catalog.
    """
    if not pygame.freetype.get_init():
        pygame.freetype.init()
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
        },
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

    # Appending text keeps every existing comment and byte of the file as it was.
    separator = '' if not existing_text.strip() else '\n'
    catalog_path.write_text(
        existing_text.rstrip('\n') + '\n' + separator + _entry_document(entry=entry),
        encoding='utf-8',
    )

    # Prove the written file still parses and validates (raises if not).
    load_catalog(path=catalog_path)
    return entry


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
    """Parse ``--bundled PATH``.

    Args:
        value: The command-line value.

    Returns:
        FontSource: The bundled source.
    """
    return BundledSource(kind='bundled', path=value)


def _parse_fontsource_value(value: str) -> FontSource:
    """Parse ``--fontsource``'s value.

    Args:
        value: The command-line value.

    Returns:
        FontSource: The Fontsource source.
    """
    return parse_fontsource(text=value)


def _parse_github_value(value: str) -> FontSource:
    """Parse ``--github``'s value.

    Args:
        value: The command-line value.

    Returns:
        FontSource: The GitHub source.
    """
    return parse_github(text=value)


class _AppendSource(argparse.Action):
    """Append a parsed source to one shared list, so sources keep their command-line order."""

    def __init__(
        self,
        option_strings: Sequence[str],
        dest: str,
        *,
        parse: Callable[[str], FontSource],
        metavar: str,
    ) -> None:
        """Remember how to parse this option's value.

        Args:
            option_strings: The option's flags.
            dest: The shared list's attribute name.
            parse: Turns the command-line value into a source.
            metavar: The value's placeholder in the help text.
        """
        super().__init__(option_strings, dest, metavar=metavar)
        self._parse = parse

    @override
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[str] | None,
        option_string: str | None = None,
    ) -> None:
        """Parse the value and append it to the shared list.

        Args:
            parser: The parser, used to report a malformed value.
            namespace: Where the shared list lives.
            values: The command-line value.
            option_string: The flag that was given.
        """
        try:
            source = self._parse(str(values))
        except ValueError as error:
            parser.error(f'{option_string}: {error}')
        sources = list(getattr(namespace, self.dest, None) or [])
        sources.append(source)
        setattr(namespace, self.dest, sources)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        argparse.ArgumentParser: The parser, with an ``add`` subcommand.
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
        '--bundled',
        dest='sources',
        action=_AppendSource,
        parse=_parse_bundled,
        metavar='PATH',
    )
    add.add_argument(
        '--fontsource',
        dest='sources',
        action=_AppendSource,
        parse=_parse_fontsource_value,
        metavar='ID:VERSION:SUBSET:WEIGHT:STYLE',
    )
    add.add_argument(
        '--github',
        dest='sources',
        action=_AppendSource,
        parse=_parse_github_value,
        metavar='REPOSITORY:TAG:ASSET',
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the tool.

    Args:
        argv: The arguments, or None for ``sys.argv``.

    Returns:
        int: The exit status, 0 on success.
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    options = parser.parse_args(arguments)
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
                sources=sources,
            ),
        )
    except ValueError as error:
        parser.exit(status=1, message=f'font_catalog: {error}\n')
    sys.stdout.write(f'added {entry.id} ({entry.files[0].bytes} bytes)\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
