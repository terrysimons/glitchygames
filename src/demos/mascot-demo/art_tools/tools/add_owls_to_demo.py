"""Copy every finished owl into the Mascot demo and rewrite the demo's owl lists to match.

    uv run python ~/Documents/lucid-circuit-mascots/tools/add_owls_to_demo.py REPOSITORY [NAME ...]

An owl is finished when characters/<name>/<name>.toml and <name>-sheet.png exist. Each copy's
[sprite] name is set to the owl's display name (ROSTER), which the demo shows as it is. With names,
only those are copied (plus whatever the demo already has); without, every finished owl is.
The demo's Tab order is ROSTER's order, whichever owl finished first. The four lists rewritten:
OWL_FILES (game.py, file names only), OWL_NAMES (test_mascot_demo.py), OWL_SPRITE_FILE_NAMES (package data test)
and the names in SPRITE_WHEEL_PATHS (wheel test). Run ruff format on the demo afterwards.
"""

import os
import re
import shutil
import sys
from pathlib import Path

# Each copy is loaded and written by the engine itself, so it is in the canonical form the engine
# saves (every frame naming its namespace, the version header): the repository's round-trip test
# (tests/test_workspace_sprite_files.py, test_save_keeps_the_parsed_document) requires that
os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
import pygame  # noqa: E402

from glitchygames.display_mode import set_display_mode  # noqa: E402
from glitchygames.sprites.sprite_text import sprite_from_text, sprite_to_text  # noqa: E402

CHARACTERS = Path(__file__).resolve().parent.parent / 'characters'
# (file stem, name shown), in the demo's Tab order: the first five, then brief 3's roster
ROSTER = (
    ('nixie', 'Nixie'),
    ('grimwire', 'Grimwire'),
    ('triode', 'Triode'),
    ('ohm', 'Ohm'),
    ('hertz', 'Hertz'),
    ('kelvin', 'Kelvin'),
    ('henry', 'Henry'),
    ('watt', 'Watt'),
    ('farad', 'Farad'),
    ('joule', 'Joule'),
    ('diode', 'Diode'),
    ('relay', 'Relay'),
    ('fuse', 'Fuse'),
    ('patch', 'Patch'),
    ('hex', 'Hex'),
    ('qubit', 'Qubit'),
    ('ferro', 'Ferro'),
    ('byte', 'Byte'),
    ('retort', 'Retort'),
    ('argent', 'Argent'),
    ('athanor', 'Athanor'),
    ('augur', 'Augur'),
    ('nyx', 'Nyx'),
    ('cantrip', 'Cantrip'),
    ('wyrd', 'Wyrd'),
    ('cinder', 'Cinder'),
    ('bramble', 'Bramble'),
    ('tempest', 'Tempest'),
    ('lich', 'Lich'),
    ('strix', 'Strix'),
    ('glamour', 'Glamour'),
    ('puca', 'Púca'),
    ('ogham', 'Ogham'),
)


def replace_once(path, pattern, replacement):
    text = path.read_text()
    new_text, count = re.subn(pattern, replacement, text, count=1, flags=re.DOTALL)
    if count != 1:
        raise SystemExit(f'{path}: pattern not found: {pattern}')
    path.write_text(new_text)


def main():
    pygame.init()
    set_display_mode(size=(96, 64))
    repository = Path(sys.argv[1]).resolve()
    wanted = set(sys.argv[2:])
    demo = repository / 'src' / 'demos' / 'mascot-demo'
    sprites = demo / 'src' / 'mascot_demo' / 'sprites'
    sheets = demo / 'sheets'
    for stem, shown in ROSTER:
        source = CHARACTERS / stem
        if wanted and stem not in wanted:
            continue
        toml, sheet = source / f'{stem}.toml', source / f'{stem}-sheet.png'
        if toml.exists() and sheet.exists():
            text = toml.read_bytes().decode('utf-8')
            named, count = re.subn(
                r'(?m)^name = ".*"$', f'name = "{shown}"', text, count=1
            )
            if count != 1:
                raise SystemExit(f'{toml}: no [sprite] name line')
            # 8-bit+ (the NES's 64-color master palette): the default profile, and what every
            # owl holds (the owner, 2026-11-23)
            named, count = re.subn(r'(?m)^profile = ".*"$', 'profile = "8-bit+"', named, count=1)
            if count != 1:
                raise SystemExit(f'{toml}: no [sprite] profile line')
            canonical = sprite_to_text(sprite=sprite_from_text(text=named, source_name=str(toml)))
            (sprites / toml.name).write_bytes(canonical.encode('utf-8'))
            shutil.copyfile(sheet, sheets / sheet.name)
    present = [(stem, shown) for stem, shown in ROSTER if (sprites / f'{stem}.toml').exists()]
    unknown = {path.stem for path in sprites.glob('*.toml')} - {stem for stem, _ in ROSTER}
    if unknown:
        raise SystemExit(f'sprite files not in ROSTER: {sorted(unknown)}')

    owl_files = ''.join(f"    '{stem}.toml',\n" for stem, _shown in present)
    replace_once(
        demo / 'src' / 'mascot_demo' / 'game.py',
        r'OWL_FILES: Final\[tuple\[.*?\]\] = \(\n.*?\n\)\n',
        f'OWL_FILES: Final[tuple[str, ...]] = (\n{owl_files})\n',
    )
    names = ', '.join(f"'{shown}'" for _stem, shown in present)
    replace_once(demo / 'tests' / 'test_mascot_demo.py', r'OWL_NAMES = \(.*?\)\n', f'OWL_NAMES = ({names},)\n')
    files = ', '.join(f"'{stem}.toml'" for stem, _shown in present)
    replace_once(
        demo / 'tests' / 'test_mascot_demo_package_data.py',
        r'OWL_SPRITE_FILE_NAMES = \[.*?\]\n',
        f'OWL_SPRITE_FILE_NAMES = [{files},]\n',
    )
    stems = ', '.join(f"'{stem}'" for stem, _shown in present)
    replace_once(
        demo / 'tests' / 'test_mascot_demo_wheel.py',
        r"for name in \(.*?\)\n\)",
        f'for name in ({stems},)\n)',
    )
    print(f'{len(present)} owls in the demo: {", ".join(shown for _stem, shown in present)}')


if __name__ == '__main__':
    main()
