"""QuickLook's golden frames regenerate from the golden sprites themselves, byte for byte.

The Swift tests (src/quicklook/Tests/SpriteCoreTests/GoldenFrameTests.swift) compare SpriteCore's
frames with the engine's, stored as Golden/<stem>.json beside Golden/<stem>.toml. The README's
regeneration command reads the golden sprites in place (never the games' live sprites, which have
been redrawn since), so a loader change redraws exactly the same art. This test runs the tool's
own JSON writer over every golden sprite and holds it to the committed JSON.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import MappingProxyType

import pytest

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
