"""Rewrite the demo's owl lists to match the owls whose sprite files it holds.

    uv run python -m mascot_demo_art.add_owls_to_demo

``python -m mascot_demo_art.build OWL`` writes an owl's sprite file into the demo; this
then lists every owl the demo holds, in ROSTER's order (the demo's Tab order, whichever owl
finished first), in the four lists that name them: OWL_FILES (game.py, file names only),
OWL_NAMES (test_mascot_demo.py), OWL_SPRITE_FILE_NAMES (the package data test) and the names in
SPRITE_WHEEL_PATHS (the wheel test). Run ruff format on the demo afterwards.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Final

from glitchygames.exit_codes import ExitCode
from mascot_demo_art.roster import ROSTER

# src/demos/mascot-demo/src/mascot_demo_art/ -> the demo
DEMO_DIRECTORY: Final = Path(__file__).resolve().parents[2]
# Where the demo keeps its sprite files, below the demo's directory
SPRITES_RELATIVE_PATH: Final = Path('src', 'mascot_demo', 'sprites')


class OwlListError(ValueError):
    """A list the tool rewrites is not where it expects, or the demo holds an unknown owl."""


def replace_once(*, path: Path, pattern: str, replacement: str) -> None:
    """Replace the one match of a pattern in a file.

    Args:
        path: The file.
        pattern: The regular expression (``.`` matches newlines).
        replacement: Its replacement.

    Raises:
        OwlListError: If the pattern is not in the file.

    """
    text = path.read_text(encoding='utf-8')
    new_text, count = re.subn(pattern, replacement, text, count=1, flags=re.DOTALL)
    if count != 1:
        message = f'{path}: pattern not found: {pattern}'
        raise OwlListError(message)
    path.write_text(new_text, encoding='utf-8')


def present_owls(*, demo_directory: Path) -> list[tuple[str, str]]:
    """Return the owls the demo holds a sprite file for, in ROSTER's order.

    Args:
        demo_directory: The demo (``src/demos/mascot-demo``, or a copy of it).

    Returns:
        (file stem, name shown) for each.

    Raises:
        OwlListError: If the demo holds a sprite file for an owl not in ROSTER.

    """
    stems = {path.stem for path in (demo_directory / SPRITES_RELATIVE_PATH).glob('*.toml')}
    unknown = stems - {stem for stem, _ in ROSTER}
    if unknown:
        message = f'sprite files not in ROSTER: {sorted(unknown)}'
        raise OwlListError(message)
    return [(stem, shown) for stem, shown in ROSTER if stem in stems]


def rewrite_owl_lists(*, demo_directory: Path, present: list[tuple[str, str]]) -> None:
    """Rewrite the four lists that name the demo's owls.

    Args:
        demo_directory: The demo whose files are rewritten (``src/demos/mascot-demo``, or a copy).
        present: (file stem, name shown) of each owl, in the demo's order.

    """
    owl_files = ''.join(f"    '{stem}.toml',\n" for stem, _shown in present)
    replace_once(
        path=demo_directory / 'src' / 'mascot_demo' / 'game.py',
        pattern=r'OWL_FILES: Final\[tuple\[.*?\]\] = \(\n.*?\n\)\n',
        replacement=f'OWL_FILES: Final[tuple[str, ...]] = (\n{owl_files})\n',
    )
    names = ', '.join(f"'{shown}'" for _stem, shown in present)
    replace_once(
        path=demo_directory / 'tests' / 'test_mascot_demo.py',
        pattern=r'OWL_NAMES = \(.*?\)\n',
        replacement=f'OWL_NAMES = ({names},)\n',
    )
    files = ', '.join(f"'{stem}.toml'" for stem, _shown in present)
    replace_once(
        path=demo_directory / 'tests' / 'test_mascot_demo_package_data.py',
        pattern=r'OWL_SPRITE_FILE_NAMES = \[.*?\]\n',
        replacement=f'OWL_SPRITE_FILE_NAMES = [{files},]\n',
    )
    stems = ', '.join(f"'{stem}'" for stem, _shown in present)
    replace_once(
        path=demo_directory / 'tests' / 'test_mascot_demo_wheel.py',
        pattern=r'for name in \(.*?\)\n\)',
        replacement=f'for name in ({stems},)\n)',
    )


def main(*, demo_directory: Path = DEMO_DIRECTORY) -> int:
    """List every owl the demo holds in its four owl lists.

    Args:
        demo_directory: The demo to rewrite (the repository's; a test passes a copy).

    Returns:
        The exit code.

    """
    try:
        present = present_owls(demo_directory=demo_directory)
        rewrite_owl_lists(demo_directory=demo_directory, present=present)
    except OwlListError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.UNUSABLE_INPUT
    shown_names = ', '.join(shown for _stem, shown in present)
    sys.stdout.write(f'{len(present)} owls in the demo: {shown_names}\n')
    return ExitCode.SUCCESS


if __name__ == '__main__':
    raise SystemExit(main())
