"""The owl generators rebuild the demo's sprite files byte for byte, and the build's own rules.

Each owl's drawing code (``mascot_demo_art/owls/<owl>/``) is built by the shared build,
``mascot_demo_art.build``, in this process, and its file must equal the one the demo ships
(``src/demos/mascot-demo/src/mascot_demo/sprites/<owl>.toml``). The build opens no display. The
command line itself, run as ``python -m``, is tested in test_mascot_demo_art_entry_points.py.
"""

from __future__ import annotations

import ast
import difflib
import importlib
import shutil
from pathlib import Path

import pygame
import pytest

from glitchygames.exit_codes import ExitCode
from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH
from glitchygames.sprites.sprite_toml import parse_sprite_toml
from mascot_demo_art import add_owls_to_demo, build, demo_files, roster, sheet
from mascot_demo_art.owl_sprite import (
    BRIEF_CHARACTERS,
    FIGURE_SIZE,
    MAXIMUM_COLORS,
    RESERVABLE_CHARACTERS,
    TRANSPARENCY_KEY,
    DrawingModule,
    OwlCharacter,
    OwlFrame,
    OwlSpriteError,
    animation_order,
    collect_animations,
    reserved_module_glyphs,
    sprite_document,
)

# src/demos/mascot-demo-art/tests/ -> the repository, the demo, its sprites, and the art code
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
DEMO_DIRECTORY = REPOSITORY_ROOT / 'src' / 'demos' / 'mascot-demo'
SPRITES_DIRECTORY = DEMO_DIRECTORY / 'src' / 'mascot_demo' / 'sprites'
OWLS_DIRECTORY = Path(__file__).resolve().parents[1] / 'src' / 'mascot_demo_art' / 'owls'
# Every owl, one package each in owls/ (a test below keeps this list and the packages equal)
OWLS = (
    'argent',
    'athanor',
    'augur',
    'bramble',
    'byte',
    'cantrip',
    'cinder',
    'diode',
    'farad',
    'ferro',
    'fuse',
    'glamour',
    'grimwire',
    'henry',
    'hertz',
    'hex',
    'joule',
    'kelvin',
    'lich',
    'nixie',
    'nyx',
    'ogham',
    'ohm',
    'patch',
    'puca',
    'qubit',
    'relay',
    'retort',
    'strix',
    'tempest',
    'triode',
    'watt',
    'wyrd',
)
# An owl whose emotes_a module adds five emotes, for the --only tests
MODULAR_OWL = 'hertz'
# The demo's animations: idle, walk and fly in eight directions, and ten emotes
IDLE_ANIMATION_COUNT = 8
EMOTES_A_ANIMATION_COUNT = 5


def first_difference(*, built: str, committed: str) -> str:
    """Return the first lines where two sprite files differ, as a unified diff ('' if equal).

    Returns:
        The diff's first lines.

    """
    diff = difflib.unified_diff(
        committed.splitlines(), built.splitlines(), 'committed', 'built', lineterm='', n=1
    )
    return '\n'.join(list(diff)[:12])


@pytest.mark.parametrize('owl', OWLS)
def test_each_owl_rebuilds_its_sprite_file_byte_for_byte(owl, tmp_path, run_art_tool):
    """An unchanged owl's build writes exactly the file the demo ships."""
    built_path = tmp_path / f'{owl}.toml'

    exit_code, output = run_art_tool(build.main, owl, '--output', str(built_path))

    assert exit_code == ExitCode.SUCCESS, output
    assert output == f'wrote {built_path}\n'
    committed_path = SPRITES_DIRECTORY / f'{owl}.toml'
    # Compared as bytes, reported as the first differing lines (not two 250 KB byte strings)
    identical = built_path.read_bytes() == committed_path.read_bytes()
    assert identical, first_difference(
        built=built_path.read_text(encoding='utf-8'),
        committed=committed_path.read_text(encoding='utf-8'),
    )


@pytest.mark.parametrize('owl', OWLS)
def test_each_owl_writes_magenta_only_as_the_engines_key_glyph(owl):
    """Every owl's key is the engine's key glyph, the one glyph its file maps to magenta."""
    character = build.load_character(stem=owl)
    committed_path = SPRITES_DIRECTORY / f'{owl}.toml'
    document = parse_sprite_toml(
        text=committed_path.read_text(encoding='utf-8'), source_name=str(committed_path)
    )

    magenta_glyphs = [
        glyph
        for glyph, color in document['colors'].items()
        if (color['red'], color['green'], color['blue']) == (255, 0, 255)
    ]

    assert character.transparency_key == TRANSPARENCY_KEY_GLYPH
    assert magenta_glyphs == [TRANSPARENCY_KEY_GLYPH]


def test_the_brief_holds_the_engines_key_and_reserves_neither_it_nor_the_old_key():
    """The brief's 64 are '.', the letters, the digits and the key; '@' (the old key) is in none."""
    assert TRANSPARENCY_KEY == TRANSPARENCY_KEY_GLYPH
    assert len(BRIEF_CHARACTERS) == MAXIMUM_COLORS
    assert TRANSPARENCY_KEY in BRIEF_CHARACTERS
    assert set(RESERVABLE_CHARACTERS) == BRIEF_CHARACTERS - {'.', TRANSPARENCY_KEY}
    assert '@' not in BRIEF_CHARACTERS
    # A palette holding all but the last 24 leaves the 24 the modules reserve at the list's end
    last_characters = RESERVABLE_CHARACTERS[-3 * 8 :]
    palette = dict.fromkeys(RESERVABLE_CHARACTERS.removesuffix(last_characters), ())
    reserved = ''.join(reserved_module_glyphs(palette=palette).values())
    assert reserved == last_characters
    assert '@' not in reserved


def test_the_owl_list_is_every_owl_package():
    """OWLS names every owl package in owls/, so every owl is always checked."""
    packages = {path.parent.name for path in OWLS_DIRECTORY.glob('*/__init__.py')}

    assert packages, f'no owl package in {OWLS_DIRECTORY}: the scan is stale'
    assert set(OWLS) == packages


def test_the_roster_names_every_owl_and_gives_its_shown_name():
    """Every owl is in the demo's Tab order once; an owl the roster lacks is refused by name."""
    stems = [stem for stem, _shown in roster.ROSTER]

    assert sorted(stems) == sorted(OWLS)
    assert roster.display_name(stem='puca') == 'Púca'
    with pytest.raises(KeyError, match="'nosuchowl' is not in the roster"):
        roster.display_name(stem='nosuchowl')


def test_a_one_pixel_change_shows_as_a_difference():
    """The comparison sees one changed pixel and names its line."""
    committed = (SPRITES_DIRECTORY / f'{MODULAR_OWL}.toml').read_text(encoding='utf-8')
    first_row = committed.index('pixels = """\n') + len('pixels = """\n')
    replacement = 'o' if committed[first_row] != 'o' else '@'
    changed = committed[:first_row] + replacement + committed[first_row + 1 :]

    difference = first_difference(built=changed, committed=committed)

    assert changed != committed
    assert f'+{replacement}' in difference


def test_only_builds_idle_and_the_one_module(tmp_path, run_art_tool):
    """--only builds the owl's idle plus just the module it names."""
    built_path = tmp_path / 'partial.toml'

    exit_code, output = run_art_tool(
        build.main, MODULAR_OWL, '--only', 'emotes_a', '--output', str(built_path)
    )

    assert exit_code == ExitCode.SUCCESS, output
    document = parse_sprite_toml(
        text=built_path.read_text(encoding='utf-8'), source_name=str(built_path)
    )
    namespaces = [animation['namespace'] for animation in document['animation']]
    assert len(namespaces) == IDLE_ANIMATION_COUNT + EMOTES_A_ANIMATION_COUNT
    assert all(namespace.startswith(('idle_', 'emote_')) for namespace in namespaces)


def test_only_without_an_output_and_an_output_for_two_owls_are_refused(run_art_tool):
    """--only never replaces the demo's file, and --output takes one owl: nothing is written."""
    committed = (SPRITES_DIRECTORY / f'{MODULAR_OWL}.toml').read_bytes()

    only_code, only_output = run_art_tool(build.main, MODULAR_OWL, '--only', 'emotes_a')
    two_code, two_output = run_art_tool(
        build.main, MODULAR_OWL, 'nixie', '--output', 'two-owls.toml'
    )

    assert only_code == ExitCode.ARGUMENT_PARSER_ERROR, only_output
    assert '--only needs --output' in only_output
    assert two_code == ExitCode.ARGUMENT_PARSER_ERROR, two_output
    assert '--output takes one owl' in two_output
    assert (SPRITES_DIRECTORY / f'{MODULAR_OWL}.toml').read_bytes() == committed
    assert not (REPOSITORY_ROOT / 'two-owls.toml').exists()


def test_only_naming_a_module_the_owl_lacks_is_refused(tmp_path, run_art_tool):
    """--only with a module the owl does not have names the owl's modules; nothing written."""
    built_path = tmp_path / 'partial.toml'

    exit_code, output = run_art_tool(
        build.main, MODULAR_OWL, '--only', 'swimming', '--output', str(built_path)
    )

    assert exit_code == ExitCode.OPTIONS_REFUSED, output
    assert "hertz: no module 'swimming' (('locomotion', 'emotes_a', 'emotes_b'))" in output
    assert not built_path.exists()


def test_an_owl_that_does_not_exist_is_named_not_a_traceback(tmp_path, run_art_tool):
    """A stem with no package in owls/ is reported as no owl of that name, nothing written."""
    built_path = tmp_path / 'nosuchowl.toml'

    exit_code, output = run_art_tool(build.main, 'nosuchowl', '--output', str(built_path))

    assert exit_code == ExitCode.MISSING_INPUT, output
    assert output == 'no owl named nosuchowl\n'
    assert not built_path.exists()


# An owl package whose character module imports a module nothing installs
MISSING_DEPENDENCY_CHARACTER = 'import no_such_dependency\n'
# An owl package whose character module defines no CHARACTER
NO_CHARACTER = 'NAME = "nameless"\n'
# An owl whose only frame is 31 pixels wide, so its sprite file cannot hold it
NARROW_FRAME_CHARACTER = """
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, DrawingModule, OwlCharacter, OwlFrame

CHARACTER = OwlCharacter(
    stem='narrow',
    frame=OwlFrame(width=32, height=32),
    palette={TRANSPARENCY_KEY: (255, 0, 255, 255)},
    transparency_key=TRANSPARENCY_KEY,
    modules=(
        DrawingModule(
            name='idle', animations=lambda: [('idle_s', 0.5, [[TRANSPARENCY_KEY * 31] * 32])]
        ),
    ),
)
"""


def test_a_missing_dependency_of_an_owl_is_raised_not_reported_as_a_missing_owl(
    planted_owls, plant
):
    """A module the owl's own code imports that is missing propagates; it is not "no owl"."""
    plant(folder=planted_owls, name='broken', modules={'character': MISSING_DEPENDENCY_CHARACTER})

    with pytest.raises(ModuleNotFoundError) as raised:
        build.load_character(stem='broken')

    assert raised.value.name == 'no_such_dependency'


def test_an_owl_package_without_a_character_or_with_a_bad_frame_is_reported(
    planted_owls, plant, tmp_path, run_art_tool
):
    """No CHARACTER, or a frame the sprite file cannot hold, is named; nothing is written."""
    plant(folder=planted_owls, name='nameless', modules={'character': NO_CHARACTER})
    plant(folder=planted_owls, name='narrow', modules={'character': NARROW_FRAME_CHARACTER})
    built_path = tmp_path / 'built.toml'

    nameless_code, nameless_output = run_art_tool(
        build.main, 'nameless', '--output', str(built_path)
    )
    narrow_code, narrow_output = run_art_tool(build.main, 'narrow', '--output', str(built_path))

    assert nameless_code == ExitCode.UNUSABLE_INPUT, nameless_output
    assert nameless_output == (
        'nameless: mascot_demo_art.owls.nameless.character defines no CHARACTER (an OwlCharacter)\n'
    )
    assert narrow_code == ExitCode.UNUSABLE_INPUT, narrow_output
    assert narrow_output == 'narrow: idle_s frame 0: not 32x32\n'
    assert not built_path.exists()


def make_demo_checkout(*, root: Path) -> Path:
    """Make a checkout holding only the demo's marker, sprite folder and sheet folder.

    Returns:
        The demo's directory in it.

    """
    demo = root / demo_files.DEMO_RELATIVE_PATH
    (demo / demo_files.SPRITES_RELATIVE_PATH).mkdir(parents=True)
    (demo / demo_files.SHEETS_RELATIVE_PATH).mkdir()
    (demo / demo_files.DEMO_MARKER).write_text('', encoding='utf-8')
    return demo


def test_a_build_with_sheet_writes_the_demos_sprite_file_and_its_sheet(
    tmp_path, monkeypatch, run_art_tool
):
    """Without --output the file goes to the checkout's sprites; --sheet draws the owl's sheet.

    Run in a stand-in checkout (the demo's folders only), so the repository is never written.
    The sheet is the one the sheet tool draws from the shipped file, compared pixel for pixel
    (its PNG bytes depend on the zlib that compressed it).
    """
    demo = make_demo_checkout(root=tmp_path / 'checkout')
    monkeypatch.chdir(demo / 'src')
    reference = tmp_path / 'reference.png'

    exit_code, output = run_art_tool(build.main, MODULAR_OWL, '--sheet')
    monkeypatch.chdir(REPOSITORY_ROOT)
    reference_code, reference_output = run_art_tool(
        sheet.main, MODULAR_OWL, '--output', str(reference)
    )

    assert exit_code == ExitCode.SUCCESS, output
    assert reference_code == ExitCode.SUCCESS, reference_output
    built = demo_files.sprites_directory(demo=demo) / f'{MODULAR_OWL}.toml'
    drawn = demo_files.sheets_directory(demo=demo) / f'{MODULAR_OWL}-sheet.png'
    assert f'wrote {built}\n' in output
    assert f'wrote {drawn}\n' in output
    assert built.read_bytes() == (SPRITES_DIRECTORY / f'{MODULAR_OWL}.toml').read_bytes()
    # Compared as a boolean: a failure names the test, not two multi-megabyte byte strings
    same_sheet = read_png(drawn) == read_png(reference)
    assert same_sheet, f'{drawn} is not the sheet the sheet tool draws'


def read_png(path: Path) -> tuple[tuple[int, int], bytes]:
    """Return a PNG's size and its pixels as RGBA bytes.

    Returns:
        (width, height) and the pixels.

    """
    image = pygame.image.load(str(path))
    return image.get_size(), pygame.image.tobytes(image, 'RGBA')


def test_the_demo_is_found_from_anywhere_inside_the_checkout_and_nowhere_else(tmp_path):
    """From the root or any folder below it the demo is the checkout's; outside, it is refused."""
    demo = make_demo_checkout(root=tmp_path / 'checkout')
    below = demo / demo_files.SPRITES_RELATIVE_PATH
    outside = tmp_path / 'elsewhere'
    outside.mkdir()

    assert demo_files.demo_directory() == DEMO_DIRECTORY
    assert demo_files.demo_directory(start=tmp_path / 'checkout') == demo.resolve()
    assert demo_files.demo_directory(start=below) == demo.resolve()
    with pytest.raises(demo_files.DemoNotFoundError, match='run the art tools from inside'):
        demo_files.demo_directory(start=outside)


def test_a_folder_named_like_the_demo_without_its_marker_is_not_the_demo(tmp_path):
    """The demo's directory needs its pyproject.toml: an empty src/demos/mascot-demo is not it."""
    (tmp_path / demo_files.DEMO_RELATIVE_PATH).mkdir(parents=True)

    with pytest.raises(demo_files.DemoNotFoundError):
        demo_files.demo_directory(start=tmp_path)


def test_the_tools_outside_any_checkout_are_refused_by_name(tmp_path, monkeypatch, run_art_tool):
    """Run outside the repository, the build and add_owls_to_demo exit 66, writing nothing."""
    # First: no checkout above tmp_path, or the tools would find it and write the real demo's files
    with pytest.raises(demo_files.DemoNotFoundError):
        demo_files.demo_directory(start=tmp_path)
    monkeypatch.chdir(tmp_path)

    build_code, build_output = run_art_tool(build.main, MODULAR_OWL)
    add_code, add_output = run_art_tool(lambda _arguments: add_owls_to_demo.main())

    assert build_code == ExitCode.MISSING_INPUT, build_output
    assert 'run the art tools from inside the glitchygames repository' in build_output
    assert add_code == ExitCode.MISSING_INPUT, add_output
    assert 'run the art tools from inside the glitchygames repository' in add_output
    assert list(tmp_path.iterdir()) == []


# The four files add_owls_to_demo rewrites, below the demo's directory
OWL_LIST_FILES = (
    Path('src', 'mascot_demo', 'game.py'),
    Path('tests', 'test_mascot_demo.py'),
    Path('tests', 'test_mascot_demo_package_data.py'),
    Path('tests', 'test_mascot_demo_wheel.py'),
)


def copy_demo_owl_lists(*, destination: Path, owls: list[str]) -> None:
    """Copy the four owl-list files into ``destination`` and give it a sprite file per owl.

    The sprite files are empty: the tool reads only their names.

    """
    for relative in OWL_LIST_FILES:
        (destination / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DEMO_DIRECTORY / relative, destination / relative)
    sprites = destination / 'src' / 'mascot_demo' / 'sprites'
    sprites.mkdir(parents=True)
    for owl in owls:
        (sprites / f'{owl}.toml').write_text('', encoding='utf-8')


def literal_strings(*, source: str, name: str) -> list[str]:
    """Return the strings of the tuple or list literal assigned to ``name``.

    For ``SPRITE_WHEEL_PATHS`` (a generator over ``for name in (...)``) the iterated tuple's.

    Returns:
        The strings, in order.

    Raises:
        LookupError: If the module assigns no such name.

    """
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
        if not any(isinstance(target, ast.Name) and target.id == name for target in targets):
            continue
        value = node.value
        if value is None:
            continue  # an annotation with no value assigns nothing
        if isinstance(value, ast.Call):
            (generator,) = value.args
            assert isinstance(generator, ast.GeneratorExp)
            value = generator.generators[0].iter
        return list(ast.literal_eval(value))
    message = f'no assignment to {name}'
    raise LookupError(message)


def run_add_owls(*, demo: Path, run_art_tool) -> tuple[int, str]:
    """Run add_owls_to_demo in this process against a copy of the demo.

    Returns:
        The exit code and the output.

    """
    return run_art_tool(lambda _arguments: add_owls_to_demo.main(demo=demo))


@pytest.mark.parametrize('line_end', ['\n', '\r\n'], ids=['lf', 'crlf-as-a-windows-checkout'])
def test_add_owls_to_demo_lists_the_present_owls_in_roster_order(tmp_path, run_art_tool, line_end):
    """Four owls' sprite files: each list names those four in Tab order, nothing else changes.

    A Windows checkout's files end lines with CRLF (``* text=auto``); read as text, they say the
    same as an LF checkout's.
    """
    real_files = {relative: (DEMO_DIRECTORY / relative).read_bytes() for relative in OWL_LIST_FILES}
    copy_demo_owl_lists(destination=tmp_path, owls=['puca', 'byte', 'hertz', 'nixie'])
    for relative in OWL_LIST_FILES:
        copied = tmp_path / relative
        # LF first: a Windows checkout's copies already end lines with CRLF
        lines = copied.read_bytes().replace(b'\r\n', b'\n')
        copied.write_bytes(lines.replace(b'\n', line_end.encode('ascii')))
    originals = {
        relative: (tmp_path / relative).read_text(encoding='utf-8') for relative in OWL_LIST_FILES
    }

    exit_code, output = run_add_owls(demo=tmp_path, run_art_tool=run_art_tool)

    assert exit_code == ExitCode.SUCCESS, output
    assert output == '4 owls in the demo: Nixie, Hertz, Byte, Púca\n'
    rewritten = {
        relative: (tmp_path / relative).read_text(encoding='utf-8') for relative in OWL_LIST_FILES
    }
    stems = ['nixie', 'hertz', 'byte', 'puca']
    game, demo_test, package_data_test, wheel_test = OWL_LIST_FILES
    assert literal_strings(source=rewritten[game], name='OWL_FILES') == [
        f'{stem}.toml' for stem in stems
    ]
    assert literal_strings(source=rewritten[demo_test], name='OWL_NAMES') == [
        'Nixie',
        'Hertz',
        'Byte',
        'Púca',
    ]
    assert literal_strings(source=rewritten[package_data_test], name='OWL_SPRITE_FILE_NAMES') == [
        f'{stem}.toml' for stem in stems
    ]
    assert literal_strings(source=rewritten[wheel_test], name='SPRITE_WHEEL_PATHS') == stems
    # Only the lists changed: the text before each list is the original's
    for relative, marker in zip(
        OWL_LIST_FILES,
        ('OWL_FILES:', 'OWL_NAMES =', 'OWL_SPRITE_FILE_NAMES =', 'for name in ('),
        strict=True,
    ):
        original = originals[relative]
        assert rewritten[relative].startswith(original.split(marker)[0] + marker), relative
    # The repository's own files were never written
    for relative, content in real_files.items():
        assert (DEMO_DIRECTORY / relative).read_bytes() == content, relative


def test_add_owls_to_demo_refuses_a_sprite_file_for_an_owl_not_in_the_roster(
    tmp_path, run_art_tool
):
    """An unknown owl's sprite file is named and no list is rewritten."""
    copy_demo_owl_lists(destination=tmp_path, owls=['hertz', 'nosuchowl'])
    before = {relative: (tmp_path / relative).read_bytes() for relative in OWL_LIST_FILES}

    exit_code, output = run_add_owls(demo=tmp_path, run_art_tool=run_art_tool)

    assert exit_code == ExitCode.UNUSABLE_INPUT, output
    assert output == "sprite files not in ROSTER: ['nosuchowl']\n"
    assert {relative: (tmp_path / relative).read_bytes() for relative in OWL_LIST_FILES} == before


def test_add_owls_to_demo_refuses_a_list_that_is_not_where_it_expects(tmp_path, run_art_tool):
    """A demo whose game.py lost its OWL_FILES list is named; that file is left as it was."""
    copy_demo_owl_lists(destination=tmp_path, owls=['hertz'])
    game = tmp_path / OWL_LIST_FILES[0]
    game.write_text('"""A game with no owl list."""\n', encoding='utf-8')

    exit_code, output = run_add_owls(demo=tmp_path, run_art_tool=run_art_tool)

    assert exit_code == ExitCode.UNUSABLE_INPUT, output
    assert f'{game}: pattern not found: OWL_FILES' in output
    assert game.read_text(encoding='utf-8') == '"""A game with no owl list."""\n'


def test_add_owls_to_demo_left_alone_keeps_the_repositorys_lists_as_they_are(
    tmp_path, run_art_tool
):
    """Run on a copy of the whole demo's lists and sprites, it changes nothing: they agree now."""
    copy_demo_owl_lists(
        destination=tmp_path, owls=[path.stem for path in SPRITES_DIRECTORY.glob('*.toml')]
    )
    before = {
        relative: (tmp_path / relative).read_text(encoding='utf-8') for relative in OWL_LIST_FILES
    }

    exit_code, output = run_add_owls(demo=tmp_path, run_art_tool=run_art_tool)

    assert exit_code == ExitCode.SUCCESS, output
    assert output.startswith(f'{len(OWLS)} owls in the demo: Nixie, Grimwire,')
    after = {
        relative: (tmp_path / relative).read_text(encoding='utf-8') for relative in OWL_LIST_FILES
    }
    # The tool writes each list on one line; ruff format (run afterwards) splits them again, so
    # compare the lists' strings, not the text
    for relative, name in zip(
        OWL_LIST_FILES,
        ('OWL_FILES', 'OWL_NAMES', 'OWL_SPRITE_FILE_NAMES', 'SPRITE_WHEEL_PATHS'),
        strict=True,
    ):
        assert literal_strings(source=after[relative], name=name) == literal_strings(
            source=before[relative], name=name
        ), relative


# The palette the cases draw with: the key (the engine's glyph, which sorts after every ordinary
# glyph), a digit, the period, a body color, a translucent shadow, and '#', a character outside
# the brief's
OPTION_CASE_PALETTE = {
    TRANSPARENCY_KEY: (255, 0, 255, 255),
    '1': (200, 40, 40, 255),
    '.': (10, 10, 10, 255),
    'a': (120, 90, 60, 255),
    'z': (0, 0, 0, 96),
    '#': (250, 250, 250, 255),
}
FRAME_PIXELS = 32
# The frame of the made-up owls here: the figure's square, padded by nothing
SQUARE_FRAME = OwlFrame(width=FRAME_PIXELS, height=FRAME_PIXELS)
# A pixel on each side of a frame, and one well inside it
EDGE_PIXELS = {
    'top': (5, 0),
    'bottom': (5, FRAME_PIXELS - 1),
    'left': (0, 5),
    'right': (FRAME_PIXELS - 1, 5),
}
INSIDE_PIXEL = (10, 10)


def option_frame(*, pixels: dict[tuple[int, int], str]) -> list[str]:
    """Return a 32-by-32 frame of the key with the given pixels drawn.

    Returns:
        The frame's rows.

    """
    rows = [[TRANSPARENCY_KEY] * FRAME_PIXELS for _ in range(FRAME_PIXELS)]
    for (x, y), glyph in pixels.items():
        rows[y][x] = glyph
    return [''.join(row) for row in rows]


def build_option_case(
    *,
    animations: list[tuple[str, float, list[list[str]]]],
    allowed_except: str | None = None,
    flight_border: str | None = None,
    key_first: bool = False,
) -> dict[str, object]:
    """Build a sprite document from one case and return its colors and namespaces.

    Args:
        animations: (namespace, frame interval, frames).
        allowed_except: None: no allowed_characters; else BRIEF_CHARACTERS less these.
        flight_border: None: no flight_border_characters; else these characters.
        key_first: transparency_key_first.

    Returns:
        ``{'colors': [...], 'namespaces': [...]}``, or ``{'refused': message}``.

    """
    character = OwlCharacter(
        stem='diode',
        frame=SQUARE_FRAME,
        palette=OPTION_CASE_PALETTE,
        transparency_key=TRANSPARENCY_KEY,
        modules=(DrawingModule(name='idle', animations=lambda: animations),),
        allowed_characters=(
            None if allowed_except is None else BRIEF_CHARACTERS - set(allowed_except)
        ),
        flight_border_characters=None if flight_border is None else frozenset(flight_border),
        transparency_key_first=key_first,
    )
    try:
        document = sprite_document(character=character)
    except OwlSpriteError as error:
        return {'refused': str(error)}
    return {
        'colors': list(document['colors']),
        'namespaces': [animation['namespace'] for animation in document['animation']],
    }


def test_the_key_goes_first_only_when_the_owl_asks_for_it():
    """transparency_key_first puts the key before a digit; off, every color is sorted (key last)."""
    animations = [('idle_s', 0.5, [option_frame(pixels={(3, 3): '1', INSIDE_PIXEL: 'a'})])]

    key_first = build_option_case(animations=animations, key_first=True)
    sorted_colors = build_option_case(animations=animations, key_first=False)

    assert key_first['colors'] == [TRANSPARENCY_KEY, '1', 'a']
    assert sorted_colors['colors'] == ['1', 'a', TRANSPARENCY_KEY]


def test_the_key_is_written_even_when_no_frame_uses_it():
    """Both orders hold the key when every pixel is drawn (the engine needs the key's color)."""
    full_frame = ['a' * FRAME_PIXELS] * FRAME_PIXELS
    animations = [('idle_s', 0.5, [full_frame])]

    for key_first, expected in (
        (True, [TRANSPARENCY_KEY, 'a']),
        (False, ['a', TRANSPARENCY_KEY]),
    ):
        result = build_option_case(animations=animations, key_first=key_first)

        assert result['colors'] == expected, key_first


def test_allowed_characters_refuses_a_character_outside_the_set_and_names_it():
    """With the brief less ".", a frame drawing "." is refused and named; without it, it builds."""
    with_period = [('idle_s', 0.5, [option_frame(pixels={INSIDE_PIXEL: '.', (3, 3): 'a'})])]
    without_period = [('idle_s', 0.5, [option_frame(pixels={(3, 3): 'a'})])]

    refused = build_option_case(animations=with_period, allowed_except='.')
    accepted = build_option_case(animations=without_period, allowed_except='.')

    assert refused == {'refused': "diode: characters it does not allow: ['.']"}
    assert accepted['colors'] == ['a', TRANSPARENCY_KEY]


def test_no_allowed_characters_accepts_every_palette_character():
    """allowed_characters None (the default) accepts a character the brief's set lacks ('#')."""
    animations = [('idle_s', 0.5, [option_frame(pixels={INSIDE_PIXEL: '#', (3, 3): '.'})])]

    result = build_option_case(animations=animations)

    assert result['colors'] == ['#', '.', TRANSPARENCY_KEY]


def test_the_brief_characters_accept_the_period_digits_and_letters():
    """With the whole brief allowed (Cantrip), frames drawing '.', '1', 'a' and 'z' build."""
    pixels = {INSIDE_PIXEL: 'z', (3, 3): '.', (4, 4): '1', (5, 5): 'a'}
    animations = [('idle_s', 0.5, [option_frame(pixels=pixels)])]

    result = build_option_case(animations=animations, allowed_except='')

    assert result['colors'] == ['.', '1', 'a', 'z', TRANSPARENCY_KEY]


@pytest.mark.parametrize('side', sorted(EDGE_PIXELS))
def test_a_flight_frame_with_a_body_pixel_on_any_side_is_refused(side):
    """With a flight border set, a fly frame drawing a body color on the edge is refused."""
    still = option_frame(pixels={INSIDE_PIXEL: 'a'})
    touching = option_frame(pixels={INSIDE_PIXEL: 'a', EDGE_PIXELS[side]: 'a'})
    animations = [('fly_e', 0.2, [still, touching])]

    result = build_option_case(animations=animations, flight_border=TRANSPARENCY_KEY + 'z')

    assert result == {'refused': 'fly_e frame 1: touches the canvas edge'}


def test_a_flight_frame_touching_the_edge_only_with_border_characters_is_accepted():
    """The key and the shadow glyphs may sit on a fly frame's edge; the build goes through."""
    shadow_on_every_side = option_frame(
        pixels={INSIDE_PIXEL: 'a', **dict.fromkeys(EDGE_PIXELS.values(), 'z')}
    )
    animations = [('fly_e', 0.2, [shadow_on_every_side])]

    result = build_option_case(animations=animations, flight_border=TRANSPARENCY_KEY + 'z')

    assert result['namespaces'] == ['fly_e']


def test_the_flight_border_checks_only_flight_frames():
    """A walk or idle frame with a body pixel on the edge is never checked."""
    touching = option_frame(pixels={EDGE_PIXELS['left']: 'a'})
    animations = [('walk_e', 0.2, [touching]), ('idle_s', 0.5, [touching])]

    result = build_option_case(animations=animations, flight_border=TRANSPARENCY_KEY + 'z')

    assert result['namespaces'] == ['idle_s', 'walk_e']


def test_no_flight_border_accepts_a_flight_frame_on_the_edge():
    """flight_border_characters None (the default): a fly frame may touch every side."""
    touching = option_frame(pixels=dict.fromkeys(EDGE_PIXELS.values(), 'a'))
    animations = [('fly_e', 0.2, [touching])]

    result = build_option_case(animations=animations)

    assert result['namespaces'] == ['fly_e']


def one_module_owl(
    *,
    palette: dict[str, tuple[int, int, int, int]] | None = None,
    animations: list[tuple[str, float, list[list[str]]]] | None = None,
    extension: dict[str, tuple[int, ...]] | None = None,
    reserved: str | None = None,
    frame: OwlFrame = SQUARE_FRAME,
) -> OwlCharacter:
    """Return an owl of one module: by default one 32x32 idle frame of the key, nothing added.

    Returns:
        The owl.

    """
    frames = animations or [('idle_s', 0.5, [option_frame(pixels={})])]
    return OwlCharacter(
        stem='diode',
        frame=frame,
        palette=palette or {TRANSPARENCY_KEY: (255, 0, 255, 255)},
        transparency_key=TRANSPARENCY_KEY,
        modules=(
            DrawingModule(
                name='idle',
                animations=lambda: frames,
                palette_extension=extension or {},
                reserved_characters=reserved,
            ),
        ),
    )


def test_a_module_color_is_added_with_its_alpha_or_opaque():
    """A three-channel color is opaque; a four-channel one keeps its alpha."""
    owl = one_module_owl(extension={'a': (1, 2, 3), 'b': (4, 5, 6, 7)})

    _animations, palette = collect_animations(character=owl)

    assert palette['a'] == (1, 2, 3, 255)
    assert palette['b'] == (4, 5, 6, 7)


@pytest.mark.parametrize(
    ('extension', 'reserved', 'refusal'),
    [
        (
            {TRANSPARENCY_KEY: (1, 2, 3)},
            None,
            f'idle: {TRANSPARENCY_KEY!r} is already in the palette',
        ),
        ({'b': (1, 2, 3)}, 'a', "idle: 'b' is not reserved for it (a)"),
        ({'a': (1, 2)}, None, '(1, 2): a color has three or four channels'),
    ],
)
def test_a_module_color_the_palette_cannot_take_is_refused(extension, reserved, refusal):
    """A character taken, one not reserved for the module, or a color of two channels."""
    owl = one_module_owl(extension=extension, reserved=reserved)

    with pytest.raises(OwlSpriteError) as refused:
        collect_animations(character=owl)

    assert str(refused.value) == refusal


@pytest.mark.parametrize(
    ('animations', 'refusal'),
    [
        ([('idle_s', 0.5, [])], 'idle_s: no frames'),
        ([('idle_s', 0.5, [[TRANSPARENCY_KEY * 32] * 31])], 'idle_s frame 0: not 32x32'),
        (
            [('idle_s', 0.5, [option_frame(pixels={INSIDE_PIXEL: 'q'})])],
            "characters not in the palette: ['q']",
        ),
        ([('swim_s', 0.5, [option_frame(pixels={})])], 'swim_s: no animation the demo plays'),
    ],
)
def test_frames_the_sprite_file_cannot_hold_are_refused(animations, refusal):
    """No frames, a frame not 32 by 32, a glyph the palette lacks, an animation the demo lacks."""
    with pytest.raises(OwlSpriteError) as refused:
        sprite_document(character=one_module_owl(animations=animations))

    assert str(refused.value) == refusal


def test_a_frame_of_another_size_than_the_owls_frame_is_refused():
    """The owl's ``frame`` is the one size: a 32x32 frame from an owl of 34x36 is refused."""
    owl = one_module_owl(frame=OwlFrame(width=34, height=36))

    with pytest.raises(OwlSpriteError) as refused:
        sprite_document(character=owl)

    assert str(refused.value) == 'idle_s frame 0: not 34x36'


def test_an_owls_frame_holds_its_figure_at_its_center():
    """A 50x48 frame pads the figure's 32-pixel square by 9 across and 8 down, on both sides."""
    frame = OwlFrame(width=50, height=48)

    assert (frame.figure_left, frame.figure_top) == (9, 8)
    # In the drawing code's coordinates (the figure 0..31), as a canvas covers it
    assert frame.bounds() == (-9, 41, -8, 40)
    low_x, high_x, low_y, high_y = frame.bounds()
    assert (high_x - low_x, high_y - low_y) == (50, 48)
    # The figure's square is at the center: as much frame on each side of it
    assert -low_x == high_x - FIGURE_SIZE
    assert -low_y == high_y - FIGURE_SIZE


@pytest.mark.parametrize(('width', 'height'), [(31, 32), (32, 30), (33, 32), (32, 35)], ids=str)
def test_a_frame_smaller_than_the_figure_or_of_an_odd_side_is_refused(width, height):
    """An odd side has no whole-pixel center for the figure; a side under 32 cannot hold it."""
    with pytest.raises(ValueError, match='OwlFrame'):
        OwlFrame(width=width, height=height)


# Every owl's frame, (width, height): each holds everything its owl draws in every frame of
# every animation, measured with triage clip --margin and padded evenly around the figure so
# nothing touches the frame's edge (the owner, 2026-11-23 and 2026-11-24)
OWL_FRAMES = {
    'argent': (40, 42),
    'athanor': (40, 42),
    'augur': (34, 32),
    'bramble': (36, 40),
    'byte': (32, 32),
    'cantrip': (32, 40),
    'cinder': (40, 46),
    'diode': (34, 38),
    'farad': (32, 42),
    'ferro': (36, 48),
    'fuse': (36, 36),
    'glamour': (38, 42),
    'grimwire': (38, 40),
    'henry': (32, 38),
    'hertz': (40, 40),
    'hex': (36, 42),
    'joule': (32, 36),
    'kelvin': (36, 36),
    'lich': (36, 40),
    'nixie': (40, 46),
    'nyx': (36, 42),
    'ogham': (40, 44),
    'ohm': (42, 34),
    'patch': (36, 36),
    'puca': (38, 46),
    'qubit': (38, 32),
    'relay': (40, 42),
    'retort': (32, 34),
    'strix': (40, 44),
    'tempest': (42, 36),
    'triode': (40, 44),
    'watt': (36, 38),
    'wyrd': (50, 48),
}


def test_the_demo_draws_the_figure_the_art_draws():
    """The demo's ``FIGURE_SIZE`` (its own copy: the demo never imports the art) is the art's.

    The demo centers every owl's frame and scales and places the name by the figure, so the two
    must agree; read from the demo's source, as the art never imports the demo either.
    """
    source = (DEMO_DIRECTORY / 'src' / 'mascot_demo' / 'game.py').read_text(encoding='utf-8')
    (value,) = [
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == 'FIGURE_SIZE'
        and node.value is not None
    ]

    assert ast.literal_eval(value) == FIGURE_SIZE


def test_the_frame_table_names_every_owl():
    """OWL_FRAMES covers the owls, so the test below checks each one's frame."""
    assert sorted(OWL_FRAMES) == sorted(OWLS)


@pytest.mark.parametrize('owl', OWLS)
def test_each_owls_frame_comes_from_one_place(owl):
    """The owl's ``FRAME``: its character, its canvas settings (if any) and its sprite file agree.

    The build refuses a frame of another size, so a canvas made over another frame fails the
    rebuild; here the declared size is pinned, and the shipped file's frames are that size.
    """
    character = build.load_character(stem=owl)
    width, height = OWL_FRAMES[owl]

    assert (character.frame.width, character.frame.height) == (width, height)
    # Every FRAME and CANVAS_SETTINGS in the owl's modules is the character's own frame
    frames_found = []
    for path in sorted((OWLS_DIRECTORY / owl).glob('*.py')):
        owl_module = importlib.import_module(f'mascot_demo_art.owls.{owl}.{path.stem}')
        settings = getattr(owl_module, 'CANVAS_SETTINGS', None)
        frames_found += [
            getattr(owl_module, 'FRAME', None),
            None if settings is None else settings.frame,
        ]
    declared = [frame for frame in frames_found if frame is not None]
    assert declared
    assert all(frame is character.frame for frame in declared)
    document = parse_sprite_toml(
        text=(SPRITES_DIRECTORY / f'{owl}.toml').read_text(encoding='utf-8'),
        source_name=f'{owl}.toml',
    )
    sizes = {
        (len(rows[0]), len(rows))
        for animation in document['animation']
        for frame in animation['frame']
        for rows in [frame['pixels'].split()]
    }
    assert sizes == {(width, height)}


def test_more_colors_than_the_profile_allows_are_refused():
    """65 colors (the key and 64 more) is one more than 8-bit+ holds."""
    glyphs = [
        chr(code)
        for code in range(ord('!'), ord('!') + MAXIMUM_COLORS + 8)
        if chr(code) not in '"\\'
    ]
    glyphs = glyphs[:MAXIMUM_COLORS]
    palette = {TRANSPARENCY_KEY: (255, 0, 255, 255)} | {
        glyph: (index, 0, 0, 255) for index, glyph in enumerate(glyphs)
    }
    pixels = {(index % 32, index // 32): glyph for index, glyph in enumerate(glyphs)}
    owl = one_module_owl(
        palette=palette, animations=[('idle_s', 0.5, [option_frame(pixels=pixels)])]
    )

    with pytest.raises(OwlSpriteError) as refused:
        sprite_document(character=owl)

    assert str(refused.value) == f'diode: {MAXIMUM_COLORS + 1} colors (limit {MAXIMUM_COLORS})'


def test_the_animations_go_in_the_demos_order_whatever_order_drawn():
    """Movements by direction (idle, walk, fly), then the emotes in their order."""
    names = ['emote_idea', 'fly_s', 'emote_happy', 'walk_sw', 'idle_n', 'idle_s']

    assert sorted(names, key=lambda name: animation_order(namespace=name)) == [
        'idle_s',
        'idle_n',
        'walk_sw',
        'fly_s',
        'emote_happy',
        'emote_idea',
    ]


def test_each_extending_module_reserves_eight_characters_the_palette_leaves_free():
    """Three modules, eight characters each, none the palette holds, in the brief's order."""
    reserved = reserved_module_glyphs(palette={'a': (), 'A': (), '1': ()})

    assert reserved == {
        'locomotion': 'bBcCdDeE',
        'emotes_a': 'fFgGhHiI',
        'emotes_b': 'jJkKlLmM',
    }


# Ogham's chest (s) and back (n) carry the letters onn, gort, ailm, muin in ogham strokes, bottom
# to top: two strokes across the stem, two slanted, one across, one slanted. From the raw helper
# art_tools/characters/ogham/check_strokes.py (#346, "the owl generator scripts"), which this
# check replaces.
OGHAM_LETTERS = [('cross', 2), ('slant', 2), ('cross', 1), ('slant', 1)]
OGHAM_STEM_GLYPH = 'd'
OGHAM_STROKE_GLYPHS = 'cC'
OGHAM_LETTERED_ANIMATIONS = ('idle_s', 'idle_n', 'walk_s', 'walk_n')
# Strokes of one letter are this many rows apart; letters are further apart
OGHAM_STROKE_PITCH = 2


def decode_ogham(rows: list[str]) -> list[tuple[str, int]]:
    """Return a frame's strokes read up the stem, as letters of (kind, stroke count).

    The stem is the column holding the most stem glyphs. A stroke is ``cross`` (five stroke
    pixels centered on the stem, a vowel) or ``slant`` (three pixels down-right through the
    stem, a muin-group letter, with nothing two to its left).

    Returns:
        The letters, bottom to top.

    """
    stem_pixels: dict[int, int] = {}
    for row in rows:
        for x, glyph in enumerate(row):
            if glyph == OGHAM_STEM_GLYPH:
                stem_pixels[x] = stem_pixels.get(x, 0) + 1
    stem = max(stem_pixels, key=lambda x: stem_pixels[x])
    strokes_cells = {
        (x, y)
        for y, row in enumerate(rows)
        for x, glyph in enumerate(row)
        if glyph in OGHAM_STROKE_GLYPHS
    }
    strokes: list[tuple[int, str]] = []
    for y in range(len(rows) - 1, -1, -1):
        if all((stem + step, y) in strokes_cells for step in range(-2, 3)):
            strokes.append((y, 'cross'))
        elif (
            all((stem + step, y + step) in strokes_cells for step in (-1, 0, 1))
            and (stem - 2, y) not in strokes_cells
        ):
            strokes.append((y, 'slant'))
    letters: list[tuple[str, int]] = []
    previous_row: int | None = None
    for row, kind in strokes:
        same_letter = (
            previous_row is not None
            and previous_row - row == OGHAM_STROKE_PITCH
            and letters[-1][0] == kind
        )
        if same_letter:
            letters[-1] = (kind, letters[-1][1] + 1)
        else:
            letters.append((kind, 1))
        previous_row = row
    return letters


def test_oghams_chest_and_back_spell_onn_gort_ailm_muin_in_every_frame():
    """Every idle and walk frame facing s and n carries the four letters, bottom to top."""
    document = parse_sprite_toml(
        text=(SPRITES_DIRECTORY / 'ogham.toml').read_text(encoding='utf-8'),
        source_name='ogham.toml',
    )
    frames = {
        animation['namespace']: [frame['pixels'].split() for frame in animation['frame']]
        for animation in document['animation']
    }

    wrong = {
        f'{name} frame {index}': decode_ogham(rows)
        for name in OGHAM_LETTERED_ANIMATIONS
        for index, rows in enumerate(frames[name])
        if decode_ogham(rows) != OGHAM_LETTERS
    }

    assert all(frames[name] for name in OGHAM_LETTERED_ANIMATIONS)
    assert wrong == {}


def test_the_ogham_decoder_reads_a_planted_stroke_and_counts_it():
    """A cross stroke added two rows above the first letter's makes it three strokes (``U``)."""
    document = parse_sprite_toml(
        text=(SPRITES_DIRECTORY / 'ogham.toml').read_text(encoding='utf-8'),
        source_name='ogham.toml',
    )
    rows = next(
        animation['frame'][0]['pixels'].split()
        for animation in document['animation']
        if animation['namespace'] == 'idle_s'
    )
    stem = max(range(len(rows[0])), key=lambda x: sum(row[x] == OGHAM_STEM_GLYPH for row in rows))
    lowest_cross = next(
        y
        for y in range(len(rows) - 1, -1, -1)
        if all(rows[y][stem + step] in OGHAM_STROKE_GLYPHS for step in range(-2, 3))
    )
    # onn's two strokes are two rows apart; a third goes two rows below the lowest
    planted_row = lowest_cross + OGHAM_STROKE_PITCH
    planted = list(rows)
    line = planted[planted_row]
    planted[planted_row] = line[: stem - 2] + 'c' * 5 + line[stem + 3 :]

    assert decode_ogham(rows) == OGHAM_LETTERS
    assert decode_ogham(planted)[0] == ('cross', 3)
