"""QuickLook's golden frames regenerate from the golden sprites themselves, byte for byte.

The Swift tests (src/quicklook/Tests/SpriteCoreTests/GoldenFrameTests.swift) compare SpriteCore's
frames with the engine's, stored as Golden/<stem>.json beside Golden/<stem>.toml. The README's
regeneration command reads the golden sprites in place (never the games' live sprites, which have
been redrawn since), so a loader change redraws exactly the same art. This test runs the tool's
own JSON writer over every golden sprite and holds it to the committed JSON.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import MappingProxyType

import pytest

from glitchygames import process

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIRECTORY = REPOSITORY_ROOT / 'src/quicklook/Tests/SpriteCoreTests/Golden'
DUMP_TOOL = REPOSITORY_ROOT / 'src/quicklook/tools/dump_engine_frames.py'
GOLDEN_SPRITES = sorted(GOLDEN_DIRECTORY.glob('*.toml'))


def load_dump_tool():
    """Return the dump tool's module (a script in QuickLook's tools, not an installed package).

    Returns:
        The module.

    """
    specification = importlib.util.spec_from_file_location('dump_engine_frames', DUMP_TOOL)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def test_every_golden_sprite_has_its_json():
    """Each golden sprite has a committed JSON beside it, and each JSON has its sprite."""
    sprite_stems = {path.stem for path in GOLDEN_SPRITES}
    json_stems = {path.stem for path in GOLDEN_DIRECTORY.glob('*.json')}
    assert sprite_stems
    assert sprite_stems == json_stems


# The edge-case sprites whose rows the loader repairs (a warning each), and how many repairs
REPAIRED_ROWS = MappingProxyType({
    'ragged-animated.toml': 1,
    'ragged-static.toml': 1,
    'rows-edge-cases.toml': 8,
    'rows-static-pyramid.toml': 1,
})
GOLDEN_SPRITE_CASES = tuple(
    pytest.param(
        path,
        marks=pytest.mark.expected_log(
            'WARNING',
            'game.sprites.animated',
            'pixel rows repaired',
            count=REPAIRED_ROWS[path.name],
        ),
    )
    if path.name in REPAIRED_ROWS
    else path
    for path in GOLDEN_SPRITES
)


@pytest.mark.parametrize('golden_sprite', GOLDEN_SPRITE_CASES, ids=lambda path: path.name)
def test_a_golden_regenerates_from_its_own_sprite(golden_sprite):
    """The tool's JSON for the golden sprite equals the committed JSON, byte for byte."""
    # The test harness provides the display the static-sprite path's convert() needs
    dump_tool = load_dump_tool()

    regenerated = dump_tool.golden_json_text(sprite_path=golden_sprite)
    committed = golden_sprite.with_suffix('.json').read_text()

    first_difference = next(
        (
            index
            for index, (new, old) in enumerate(zip(regenerated, committed, strict=False))
            if new != old
        ),
        min(len(regenerated), len(committed)),
    )
    assert regenerated == committed, (
        f'{golden_sprite.name}: first difference at character {first_difference}: '
        f'{regenerated[first_difference - 80 : first_difference + 40]!r} against '
        f'{committed[first_difference - 80 : first_difference + 40]!r}'
    )


ATTRIBUTE_BY_NAME_CALLS = frozenset({'getattr', 'setattr', 'hasattr', 'delattr'})


def private_reads_in(*, source: str) -> list[str]:
    """Return a line for each way the source reaches a private name of an object.

    Counts a private attribute (``sprite._animations``), ``getattr``/``setattr``/``hasattr``/
    ``delattr`` with a private name as a string constant, and any ``vars()`` call (which walks
    the attributes as a dictionary).

    Returns:
        The lines, sorted (empty when the source reaches none).

    """
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Attribute)
            and node.attr.startswith('_')
            and not node.attr.startswith('__')
        ):
            found.append(f'line {node.lineno}: .{node.attr}')
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == 'vars':
                found.append(f'line {node.lineno}: vars()')
            if node.func.id in ATTRIBUTE_BY_NAME_CALLS:
                found.extend(
                    f'line {node.lineno}: {node.func.id}(..., {argument.value!r})'
                    for argument in node.args[1:2]
                    if isinstance(argument, ast.Constant)
                    and isinstance(argument.value, str)
                    and argument.value.startswith('_')
                    and not argument.value.startswith('__')
                )
    return sorted(found)


def test_the_tool_reads_no_private_attribute_of_anything_else():
    """The tool reaches a sprite only through its public API, as the one shared walk does.

    A private attribute (``sprite._animations``) is the tool walking the sprite's insides by its
    own copy of the walk, which drifts from ``glitchygames.testing.sprite_fingerprints``.
    """
    assert private_reads_in(source=DUMP_TOOL.read_text(encoding='utf-8')) == []


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('sprite._loop_flags', ['line 1: ._loop_flags']),
        ('getattr(sprite, "_loop_flags")', ["line 1: getattr(..., '_loop_flags')"]),
        ('getattr(sprite, "_loop_flags", None)', ["line 1: getattr(..., '_loop_flags')"]),
        ('setattr(sprite, "_loop_flags", {})', ["line 1: setattr(..., '_loop_flags')"]),
        ('hasattr(sprite, "_loop_flags")', ["line 1: hasattr(..., '_loop_flags')"]),
        ('delattr(sprite, "_loop_flags")', ["line 1: delattr(..., '_loop_flags')"]),
        ('vars(sprite)', ['line 1: vars()']),
        ('getattr(sprite, "animation_order")', []),
        ('sprite.__class__', []),
    ],
)
def test_the_guard_sees_every_way_to_a_private_name(source, expected):
    """The guard flags dictionary and by-name reaches too, and nothing public."""
    assert private_reads_in(source=source) == expected


def test_an_animation_namespace_repeated_in_a_file_is_dumped_once_where_it_first_appears(
    tmp_path,
):
    """``jump, idle, jump``: the dump lists jump then idle, each once, with their loop flags.

    The sprite's animation order repeats a namespace once per table; the engine keeps one
    animation per name, so the golden data must list each name once, in first-seen order.
    """
    sprite_path = tmp_path / 'repeated.toml'
    sprite_path.write_text(
        """
[[animation]]
namespace = "jump"
loop = true

[[animation.frame]]
pixels = "a"

[[animation]]
namespace = "idle"
loop = false

[[animation.frame]]
pixels = "b"

[[animation]]
namespace = "jump"
loop = true

[[animation.frame]]
pixels = "b"

[colors."a"]
red = 1
green = 2
blue = 3

[colors."b"]
red = 4
green = 5
blue = 6
""",
        encoding='utf-8',
    )

    dumped = json.loads(load_dump_tool().golden_json_text(sprite_path=sprite_path))

    assert [(animation['name'], animation['loop']) for animation in dumped['animations']] == [
        ('jump', True),
        ('idle', False),
    ]


def run_dump_tool(*, out: Path, sprite: Path):
    """Run the tool as a command (headless), as the README's regeneration does.

    Returns:
        The finished process, its output captured.

    """
    return process.run_command(
        command=[sys.executable, str(DUMP_TOOL), '--out', str(out), str(sprite)],
        environment={**os.environ, 'SDL_VIDEODRIVER': 'dummy'},
        timeout_seconds=120,
        capture_output=process.OutputCapture.APART,
    )


def test_the_tool_exits_zero_and_writes_the_golden_json(tmp_path):
    """Run as a command, the tool exits 0 and writes the committed JSON beside the sprite copy."""
    golden_sprite = GOLDEN_DIRECTORY / 'small_heart.toml'

    completed = run_dump_tool(out=tmp_path, sprite=golden_sprite)

    assert completed.returncode == 0, completed.stderr
    assert (tmp_path / 'small_heart.json').read_text() == golden_sprite.with_suffix(
        '.json'
    ).read_text()


def test_the_tool_exits_non_zero_for_a_sprite_the_engine_refuses(tmp_path):
    """A file the loader refuses is a failure: a non-zero exit, and no JSON written for it."""
    refused = tmp_path / 'refused.toml'
    refused.write_text('this is not a sprite = [', encoding='utf-8')

    completed = run_dump_tool(out=tmp_path / 'out', sprite=refused)

    assert completed.returncode != 0
    assert not (tmp_path / 'out' / 'refused.json').exists()


ICON_TOOL = REPOSITORY_ROOT / 'src/quicklook/tools/make_app_icon.py'
# Every macOS app icon slot: five sizes at two scales, and the catalog that lists them
ICON_FILE_COUNT = 10


def load_icon_tool():
    """Return the icon tool's module (a script in QuickLook's tools, not an installed package).

    Returns:
        The module.

    """
    specification = importlib.util.spec_from_file_location('make_app_icon', ICON_TOOL)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@pytest.mark.draws_frames
@pytest.mark.black_frame_expected(reason='the tool sets its own 1x1 display mode')
@pytest.mark.parametrize(
    'sprite_name', ['small_heart.toml', 'player.toml'], ids=['still', 'animated']
)
def test_the_icon_tool_writes_the_icon_set_for_a_sprite(sprite_name, tmp_path, mocker):
    """Run in process (a child adds no coverage): every icon size and Contents.json are written.

    The tool reads the sprite's first animation through the sprite's public ``animation_order``
    and ``animation_data``: it read private fields once, and broke when one was removed.
    """
    icon_set = tmp_path / 'AppIcon.appiconset'
    mocker.patch.object(
        sys, 'argv', ['make_app_icon.py', str(GOLDEN_DIRECTORY / sprite_name), str(icon_set)]
    )
    # The tool ends with pygame.quit(), which would take the test harness's display with it
    mocker.patch('pygame.quit')

    load_icon_tool().main()

    contents = json.loads((icon_set / 'Contents.json').read_text())
    assert len(contents['images']) == ICON_FILE_COUNT
    for image in contents['images']:
        assert (icon_set / image['filename']).stat().st_size > 0
