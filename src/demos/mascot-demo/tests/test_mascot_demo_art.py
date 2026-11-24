"""The owl generators rebuild the demo's sprite files byte for byte.

Each owl's drawing code (``src/mascot_demo_art/owls/<owl>/``) is built
by the shared build, ``python -m mascot_demo_art.build``, in a child process on the dummy
SDL drivers (the build itself opens no display), and its file must equal the one the demo ships.
The art code is not in the wheel (nor in the coverage gate's sources), so a non-editable
install has no ``mascot_demo_art``: the child runs from the demo's ``src/`` folder, which
``python -m`` puts first on its path.
"""

from __future__ import annotations

import ast
import difflib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command
from glitchygames.sprites.sprite_toml import parse_sprite_toml

# src/demos/mascot-demo/tests/ -> the demo's src/, its sprites and its art code
DEMO_SOURCE_DIRECTORY = Path(__file__).resolve().parents[1] / 'src'
SPRITES_DIRECTORY = DEMO_SOURCE_DIRECTORY / 'mascot_demo' / 'sprites'
OWLS_DIRECTORY = DEMO_SOURCE_DIRECTORY / 'mascot_demo_art' / 'owls'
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
# A build takes about half a second; allow for a cold start on a loaded machine
BUILD_TIMEOUT_SECONDS = 120.0
# The demo's animations: idle, walk and fly in eight directions, and ten emotes
IDLE_ANIMATION_COUNT = 8
EMOTES_A_ANIMATION_COUNT = 5


def run_build(*arguments: str) -> tuple[int, str]:
    """Run the shared build in a child process on the dummy SDL drivers.

    Returns:
        The child's exit code and its output (standard output and error together).

    """
    environment = {**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'}
    # python -m must put the working directory (the demo's src/) on the child's path
    environment.pop('PYTHONSAFEPATH', None)
    completed = run_command(
        command=[sys.executable, '-m', 'mascot_demo_art.build', *arguments],
        environment=environment,
        timeout_seconds=BUILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=DEMO_SOURCE_DIRECTORY,
    )
    return completed.returncode, completed.stdout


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
def test_each_owl_rebuilds_its_sprite_file_byte_for_byte(owl, tmp_path):
    """An unchanged owl's build writes exactly the file the demo ships."""
    built_path = tmp_path / f'{owl}.toml'

    exit_code, output = run_build(owl, '--output', str(built_path))

    assert exit_code == ExitCode.SUCCESS, output
    committed_path = SPRITES_DIRECTORY / f'{owl}.toml'
    # Compared as bytes, reported as the first differing lines (not two 250 KB byte strings)
    identical = built_path.read_bytes() == committed_path.read_bytes()
    assert identical, first_difference(
        built=built_path.read_text(encoding='utf-8'),
        committed=committed_path.read_text(encoding='utf-8'),
    )


def test_the_owl_list_is_every_owl_package():
    """OWLS names every owl package in owls/, so every owl is always checked."""
    packages = {path.parent.name for path in OWLS_DIRECTORY.glob('*/__init__.py')}

    assert packages, f'no owl package in {OWLS_DIRECTORY}: the scan is stale'
    assert set(OWLS) == packages


def test_a_one_pixel_change_shows_as_a_difference():
    """The comparison sees one changed pixel and names its line."""
    committed = (SPRITES_DIRECTORY / f'{MODULAR_OWL}.toml').read_text(encoding='utf-8')
    first_row = committed.index('pixels = """\n') + len('pixels = """\n')
    replacement = 'o' if committed[first_row] != 'o' else '@'
    changed = committed[:first_row] + replacement + committed[first_row + 1 :]

    difference = first_difference(built=changed, committed=committed)

    assert changed != committed
    assert f'+{replacement}' in difference


def test_only_builds_idle_and_the_one_module(tmp_path):
    """--only builds the owl's idle plus just the module it names."""
    built_path = tmp_path / 'partial.toml'

    exit_code, output = run_build(MODULAR_OWL, '--only', 'emotes_a', '--output', str(built_path))

    assert exit_code == ExitCode.SUCCESS, output
    document = parse_sprite_toml(
        text=built_path.read_text(encoding='utf-8'), source_name=str(built_path)
    )
    namespaces = [animation['namespace'] for animation in document['animation']]
    assert len(namespaces) == IDLE_ANIMATION_COUNT + EMOTES_A_ANIMATION_COUNT
    assert all(namespace.startswith(('idle_', 'emote_')) for namespace in namespaces)


def test_only_without_an_output_is_refused():
    """--only never replaces the demo's file: without --output it is refused, nothing written."""
    committed = (SPRITES_DIRECTORY / f'{MODULAR_OWL}.toml').read_bytes()

    exit_code, output = run_build(MODULAR_OWL, '--only', 'emotes_a')

    assert exit_code == ExitCode.ARGUMENT_PARSER_ERROR, output
    assert '--only needs --output' in output
    assert (SPRITES_DIRECTORY / f'{MODULAR_OWL}.toml').read_bytes() == committed


def test_an_owl_that_does_not_exist_is_named_not_a_traceback(tmp_path):
    """A stem with no package in owls/ is reported as no owl of that name, nothing written."""
    built_path = tmp_path / 'nosuchowl.toml'

    exit_code, output = run_build('nosuchowl', '--output', str(built_path))

    assert exit_code == ExitCode.MISSING_INPUT, output
    assert 'no owl named nosuchowl' in output
    assert 'Traceback' not in output
    assert not built_path.exists()


# The four files add_owls_to_demo rewrites, below the demo's directory
OWL_LIST_FILES = (
    Path('src', 'mascot_demo', 'game.py'),
    Path('tests', 'test_mascot_demo.py'),
    Path('tests', 'test_mascot_demo_package_data.py'),
    Path('tests', 'test_mascot_demo_wheel.py'),
)
# Runs add_owls_to_demo against the demo copy in argv[1] and prints its exit code
ADD_OWLS_CHILD = """
import sys
from pathlib import Path

from mascot_demo_art.add_owls_to_demo import main

print('exit', int(main(demo_directory=Path(sys.argv[1]))))
"""


def run_add_owls(*, demo_copy: Path) -> tuple[int, str]:
    """Run add_owls_to_demo in a child process against a copy of the demo.

    Returns:
        The child's exit code and its output.

    """
    environment = {**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'}
    environment.pop('PYTHONSAFEPATH', None)
    completed = run_command(
        command=[sys.executable, '-c', ADD_OWLS_CHILD, str(demo_copy)],
        environment=environment,
        timeout_seconds=BUILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=DEMO_SOURCE_DIRECTORY,
    )
    return completed.returncode, completed.stdout


def copy_demo_owl_lists(*, destination: Path, owls: list[str]) -> None:
    """Copy the four owl-list files into ``destination`` and give it a sprite file per owl.

    The sprite files are empty: the tool reads only their names.

    """
    demo_directory = DEMO_SOURCE_DIRECTORY.parent
    for relative in OWL_LIST_FILES:
        (destination / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(demo_directory / relative, destination / relative)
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
        targets = [node.target] if isinstance(node, ast.AnnAssign) else getattr(node, 'targets', [])
        if not any(isinstance(target, ast.Name) and target.id == name for target in targets):
            continue
        value = node.value
        if isinstance(value, ast.Call):
            (generator,) = value.args
            assert isinstance(generator, ast.GeneratorExp)
            value = generator.generators[0].iter
        return list(ast.literal_eval(value))
    message = f'no assignment to {name}'
    raise LookupError(message)


def test_add_owls_to_demo_lists_the_present_owls_in_roster_order(tmp_path):
    """Four owls' sprite files: each list names those four in Tab order, nothing else changes."""
    demo_directory = DEMO_SOURCE_DIRECTORY.parent
    real_files = {relative: (demo_directory / relative).read_bytes() for relative in OWL_LIST_FILES}
    copy_demo_owl_lists(destination=tmp_path, owls=['puca', 'byte', 'hertz', 'nixie'])

    exit_code, output = run_add_owls(demo_copy=tmp_path)

    assert exit_code == ExitCode.SUCCESS, output
    assert f'exit {int(ExitCode.SUCCESS)}' in output
    assert '4 owls in the demo: Nixie, Hertz, Byte, Púca' in output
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
        original = real_files[relative].decode('utf-8')
        assert rewritten[relative].startswith(original.split(marker)[0] + marker), relative
    # The repository's own files were never written
    for relative, content in real_files.items():
        assert (demo_directory / relative).read_bytes() == content, relative


def test_add_owls_to_demo_refuses_a_sprite_file_for_an_owl_not_in_the_roster(tmp_path):
    """An unknown owl's sprite file is named and no list is rewritten."""
    copy_demo_owl_lists(destination=tmp_path, owls=['hertz', 'nosuchowl'])
    before = {relative: (tmp_path / relative).read_bytes() for relative in OWL_LIST_FILES}

    exit_code, output = run_add_owls(demo_copy=tmp_path)

    assert exit_code == ExitCode.SUCCESS, output
    assert f'exit {int(ExitCode.UNUSABLE_INPUT)}' in output
    assert "sprite files not in ROSTER: ['nosuchowl']" in output
    assert {relative: (tmp_path / relative).read_bytes() for relative in OWL_LIST_FILES} == before


# The owl options' tests build a small sprite document in a child (as the builds run, since a
# non-editable install has no art code). The child reads a case as JSON: the palette, the
# animations and the three OwlCharacter options; it prints the document's color characters and
# namespaces, or the refusal. "allowed" is None, or the brief's characters less some.
SPRITE_DOCUMENT_CHILD = """
import json, sys
from mascot_demo_art.owl_sprite import (
    BRIEF_CHARACTERS, DrawingModule, OwlCharacter, OwlSpriteError, sprite_document,
)
case = json.loads(sys.argv[1])
animations = [(namespace, interval, frames) for namespace, interval, frames in case['animations']]
allowed = case['allowed']
border = case['flight_border']
character = OwlCharacter(
    stem='diode',
    palette={name: tuple(color) for name, color in case['palette'].items()},
    transparency_key='@',
    modules=(DrawingModule(name='idle', animations=lambda: animations),),
    allowed_characters=None if allowed is None else BRIEF_CHARACTERS - set(allowed['except']),
    flight_border_characters=None if border is None else frozenset(border),
    transparency_key_first=case['key_first'],
)
try:
    document = sprite_document(character=character)
except OwlSpriteError as error:
    print(json.dumps({'refused': str(error)}))
else:
    print(json.dumps({
        'colors': list(document['colors']),
        'namespaces': [animation['namespace'] for animation in document['animation']],
    }))
"""
# The palette the cases draw with: the key, a digit (sorts before '@'), the period, a body color
# a translucent shadow, and '#', a character outside the brief's
OPTION_CASE_PALETTE = {
    '@': (255, 0, 255, 255),
    '1': (200, 40, 40, 255),
    '.': (10, 10, 10, 255),
    'a': (120, 90, 60, 255),
    'z': (0, 0, 0, 96),
    '#': (250, 250, 250, 255),
}
FRAME_PIXELS = 32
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
    rows = [['@'] * FRAME_PIXELS for _ in range(FRAME_PIXELS)]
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
    """Build a sprite document from one case in a child and return what it printed.

    Args:
        animations: (namespace, frame interval, frames).
        allowed_except: None: no allowed_characters; else BRIEF_CHARACTERS less these.
        flight_border: None: no flight_border_characters; else these characters.
        key_first: transparency_key_first.

    Returns:
        ``{'colors': [...], 'namespaces': [...]}``, or ``{'refused': message}``.

    """
    case = {
        'palette': OPTION_CASE_PALETTE,
        'animations': animations,
        'allowed': None if allowed_except is None else {'except': allowed_except},
        'flight_border': flight_border,
        'key_first': key_first,
    }
    environment = {**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'}
    environment.pop('PYTHONSAFEPATH', None)
    completed = run_command(
        command=[sys.executable, '-c', SPRITE_DOCUMENT_CHILD, json.dumps(case)],
        environment=environment,
        timeout_seconds=BUILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
        working_directory=DEMO_SOURCE_DIRECTORY,
    )
    assert completed.returncode == ExitCode.SUCCESS, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_the_key_goes_first_only_when_the_owl_asks_for_it():
    """transparency_key_first puts '@' before a digit; off, every color is sorted ('1' < '@')."""
    animations = [('idle_s', 0.5, [option_frame(pixels={(3, 3): '1', INSIDE_PIXEL: 'a'})])]

    key_first = build_option_case(animations=animations, key_first=True)
    sorted_colors = build_option_case(animations=animations, key_first=False)

    assert key_first['colors'] == ['@', '1', 'a']
    assert sorted_colors['colors'] == ['1', '@', 'a']


def test_the_key_is_written_even_when_no_frame_uses_it():
    """Both orders hold the key when every pixel is drawn (the engine needs the key's color)."""
    full_frame = ['a' * FRAME_PIXELS] * FRAME_PIXELS
    animations = [('idle_s', 0.5, [full_frame])]

    for key_first in (True, False):
        result = build_option_case(animations=animations, key_first=key_first)

        assert result['colors'] == ['@', 'a'], key_first


def test_allowed_characters_refuses_a_character_outside_the_set_and_names_it():
    """With the brief less ".", a frame drawing "." is refused and named; without it, it builds."""
    with_period = [('idle_s', 0.5, [option_frame(pixels={INSIDE_PIXEL: '.', (3, 3): 'a'})])]
    without_period = [('idle_s', 0.5, [option_frame(pixels={(3, 3): 'a'})])]

    refused = build_option_case(animations=with_period, allowed_except='.')
    accepted = build_option_case(animations=without_period, allowed_except='.')

    assert refused == {'refused': "diode: characters it does not allow: ['.']"}
    assert accepted['colors'] == ['@', 'a']


def test_no_allowed_characters_accepts_every_palette_character():
    """allowed_characters None (the default) accepts a character the brief's set lacks ('#')."""
    animations = [('idle_s', 0.5, [option_frame(pixels={INSIDE_PIXEL: '#', (3, 3): '.'})])]

    result = build_option_case(animations=animations)

    assert result['colors'] == ['#', '.', '@']


def test_the_brief_characters_accept_the_period_digits_and_letters():
    """With the whole brief allowed (Cantrip), frames drawing '.', '1', 'a' and 'z' build."""
    pixels = {INSIDE_PIXEL: 'z', (3, 3): '.', (4, 4): '1', (5, 5): 'a'}
    animations = [('idle_s', 0.5, [option_frame(pixels=pixels)])]

    result = build_option_case(animations=animations, allowed_except='')

    assert result['colors'] == ['.', '1', '@', 'a', 'z']


@pytest.mark.parametrize('side', sorted(EDGE_PIXELS))
def test_a_flight_frame_with_a_body_pixel_on_any_side_is_refused(side):
    """With a flight border set, a fly frame drawing a body color on the edge is refused."""
    still = option_frame(pixels={INSIDE_PIXEL: 'a'})
    touching = option_frame(pixels={INSIDE_PIXEL: 'a', EDGE_PIXELS[side]: 'a'})
    animations = [('fly_e', 0.2, [still, touching])]

    result = build_option_case(animations=animations, flight_border='@z')

    assert result == {'refused': 'fly_e frame 1: touches the canvas edge'}


def test_a_flight_frame_touching_the_edge_only_with_border_characters_is_accepted():
    """The key and the shadow glyphs may sit on a fly frame's edge; the build goes through."""
    shadow_on_every_side = option_frame(
        pixels={INSIDE_PIXEL: 'a', **dict.fromkeys(EDGE_PIXELS.values(), 'z')}
    )
    animations = [('fly_e', 0.2, [shadow_on_every_side])]

    result = build_option_case(animations=animations, flight_border='@z')

    assert result['namespaces'] == ['fly_e']


def test_the_flight_border_checks_only_flight_frames():
    """A walk or idle frame with a body pixel on the edge is never checked."""
    touching = option_frame(pixels={EDGE_PIXELS['left']: 'a'})
    animations = [('walk_e', 0.2, [touching]), ('idle_s', 0.5, [touching])]

    result = build_option_case(animations=animations, flight_border='@z')

    assert result['namespaces'] == ['idle_s', 'walk_e']


def test_no_flight_border_accepts_a_flight_frame_on_the_edge():
    """flight_border_characters None (the default): a fly frame may touch every side."""
    touching = option_frame(pixels=dict.fromkeys(EDGE_PIXELS.values(), 'a'))
    animations = [('fly_e', 0.2, [touching])]

    result = build_option_case(animations=animations)

    assert result['namespaces'] == ['fly_e']


# Ogham's chest (s) and back (n) carry the letters onn, gort, ailm, muin in ogham strokes, bottom
# to top: two strokes across the stem, two slanted, one across, one slanted. From the raw helper
# art_tools/characters/ogham/check_strokes.py (commit 051a80f16), which this check replaces.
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
