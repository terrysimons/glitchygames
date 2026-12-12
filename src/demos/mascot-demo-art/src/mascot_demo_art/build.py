"""Rebuild owls' sprite files: ``uv run python -m mascot_demo_art.build OWL [OWL ...]``.

Each owl's file is written to the demo's ``src/mascot_demo/sprites/<owl>.toml`` in the repository
checkout (``demo_files``), unless ``--output`` names another file (one owl only). ``--only
MODULE`` builds the owl's idle plus just that module, for trying out one module; it needs
``--output``, so a partial owl never replaces the demo's file. ``--sheet`` also renders each owl's
character sheet to the demo's ``sheets/<owl>-sheet.png`` (this needs pygame's dummy display; the
build alone needs none).
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from glitchygames.exit_codes import ExitCode
from mascot_demo_art.demo_files import (
    DemoNotFoundError,
    demo_directory,
    sheets_directory,
    sprites_directory,
)
from mascot_demo_art.owl_sprite import OwlCharacter, OwlSpriteError, sprite_text

if TYPE_CHECKING:
    from collections.abc import Sequence

OWLS_PACKAGE: Final = 'mascot_demo_art.owls'
SHEET_SCALE: Final = 4


class UnknownOwlError(LookupError):
    """No owl of that name: ``owls/`` holds no package (or no ``character`` module) for it."""


def load_character(*, stem: str) -> OwlCharacter:
    """Return an owl's ``OwlCharacter`` (``CHARACTER`` in its package's ``character``).

    Args:
        stem: The owl's file stem (``hertz``).

    Returns:
        The owl.

    Raises:
        UnknownOwlError: If ``owls/`` holds no such owl.
        ModuleNotFoundError: If a module the owl's own code imports is missing: re-raised as it
            is, so a broken dependency is never reported as a missing owl.
        OwlSpriteError: If the owl's package defines no ``CHARACTER``.

    """
    owl_package = f'{OWLS_PACKAGE}.{stem}'
    try:
        package = importlib.import_module(f'{owl_package}.character')
    except ModuleNotFoundError as error:
        if error.name not in {owl_package, f'{owl_package}.character'}:
            raise
        message = f'no owl named {stem}'
        raise UnknownOwlError(message) from error
    character: object = getattr(package, 'CHARACTER', None)
    if not isinstance(character, OwlCharacter):
        message = f'{package.__name__} defines no CHARACTER (an OwlCharacter)'
        raise OwlSpriteError(message)
    return character


def parse_arguments(*, arguments: Sequence[str]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        arguments: The arguments after the program name.

    Returns:
        The parsed arguments.

    """
    parser = argparse.ArgumentParser(
        prog='python -m mascot_demo_art.build',
        description="Rebuild owls' sprite files from their drawing code.",
    )
    parser.add_argument('owls', nargs='+', metavar='OWL', help='owl file stems (hertz)')
    parser.add_argument('--output', type=Path, help='write here (one owl only)')
    parser.add_argument('--only', metavar='MODULE', help='build idle plus just this module')
    parser.add_argument('--sheet', action='store_true', help='also render the character sheet')
    parsed = parser.parse_args(arguments)
    if parsed.output is not None and len(parsed.owls) != 1:
        parser.error('--output takes one owl')
    if parsed.only is not None and parsed.output is None:
        parser.error("--only needs --output: a partial owl never replaces the demo's file")
    return parsed


def main(arguments: Sequence[str] | None = None) -> int:
    """Rebuild each named owl's sprite file (and its sheet, with ``--sheet``).

    Args:
        arguments: The command line after the program name (None: ``sys.argv``'s).

    Returns:
        The exit code.

    """
    parsed = parse_arguments(arguments=sys.argv[1:] if arguments is None else arguments)
    try:
        demo = demo_directory()
    except DemoNotFoundError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.MISSING_INPUT
    for stem in parsed.owls:
        try:
            character = load_character(stem=stem)
            if parsed.only is not None and parsed.only not in character.module_names():
                modules = character.module_names()
                sys.stderr.write(f'{stem}: no module {parsed.only!r} ({modules})\n')
                return ExitCode.OPTIONS_REFUSED
            text = sprite_text(character=character, only=parsed.only)
        except UnknownOwlError as error:
            sys.stderr.write(f'{error}\n')
            return ExitCode.MISSING_INPUT
        except OwlSpriteError as error:
            # An owl package with no CHARACTER, or frames its sprite file cannot hold
            sys.stderr.write(f'{stem}: {error}\n')
            return ExitCode.UNUSABLE_INPUT
        output: Path = parsed.output or sprites_directory(demo=demo) / f'{stem}.toml'
        output.write_text(text, encoding='utf-8')
        sys.stdout.write(f'wrote {output}\n')
        if parsed.sheet:
            from mascot_demo_art.sheet import render_character_sheet

            sheet = sheets_directory(demo=demo) / f'{stem}-sheet.png'
            render_character_sheet(sprite_path=output, output_path=sheet, scale=SHEET_SCALE)
            sys.stdout.write(f'wrote {sheet}\n')
    return ExitCode.SUCCESS


if __name__ == '__main__':
    raise SystemExit(main())
