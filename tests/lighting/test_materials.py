"""Tests for the material stage and the glow a game declares per sprite file and class."""

from __future__ import annotations

import pathlib
from typing import TYPE_CHECKING, cast

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.engine_context import EngineContext
from glitchygames.lighting.color import srgb_to_linear
from glitchygames.lighting.maps import AlbedoMap
from glitchygames.lighting.materials import (
    MaterialMaps,
    MaterialParameters,
    glow_declarations,
    material_maps,
    material_parameters_for,
    set_emissive,
)
from glitchygames.lighting.parameters import ParameterLayer
from glitchygames.lighting.regions import RegionMap, label_regions
from glitchygames.sprites import AnimatedSprite, BitmappySprite

if TYPE_CHECKING:
    from pathlib import Path

# sRGB colors as a sprite file writes them; -1 in a grid is a transparent pixel
EYE_YELLOW = (250, 210, 40)
FEATHER_BROWN = (120, 80, 50)
BEAK_ORANGE = (230, 120, 30)
PALETTE = (EYE_YELLOW, FEATHER_BROWN, BEAK_ORANGE)

OWL_TEXT = """\
[sprite]
name = "owl"
pixels = \"\"\"
#.
\"\"\"

[colors."#"]
red = 250
green = 210
blue = 40

[colors."."]
red = 120
green = 80
blue = 50
"""


class Owl(AnimatedSprite):
    """A sprite class a game might declare glow for."""


class Lantern(AnimatedSprite):
    """Another sprite class, loaded from the same file as an owl."""


def regions_from_grid(grid: list[list[int]]) -> RegionMap:
    """Label the regions of a grid of palette indices, -1 transparent.

    Returns:
        RegionMap: The regions.

    """
    indices = np.array(grid)
    opaque = indices >= 0
    color = np.zeros((*indices.shape, 3), dtype=np.float64)
    srgb = np.array(PALETTE, dtype=np.float64) / 255.0
    color[opaque] = srgb_to_linear(values=srgb)[indices[opaque]]
    alpha = np.where(opaque, 255, 0).astype(np.uint8)
    return label_regions(albedo=AlbedoMap(color=color, alpha=alpha, opaque=opaque))


def loaded_sprite(*, sprite_class: type[AnimatedSprite], source_name: str) -> AnimatedSprite:
    """Load the owl text into a sprite of a class, by a source name.

    Returns:
        AnimatedSprite: The loaded sprite.

    """
    sprite = sprite_class()
    sprite.load_text(text=OWL_TEXT, source_name=source_name)
    return sprite


def plain_maps(*, rows: int = 1, columns: int = 2) -> dict[str, np.ndarray]:
    """Return valid material map arrays, none shiny or glowing.

    Returns:
        dict[str, np.ndarray]: The three maps by field name.

    """
    return {
        'specular_strength': np.zeros((rows, columns), dtype=np.float64),
        'shininess': np.full((rows, columns), 24.0),
        'emissive': np.zeros((rows, columns), dtype=np.bool_),
    }


def test_glowing_colors_mark_their_pixels_emissive():
    """Exactly the pixels of a glowing color are emissive; transparent pixels never are."""
    regions = regions_from_grid([[0, 1, -1], [2, 0, 1]])

    maps = material_maps(
        regions=regions, parameters=MaterialParameters(emissive_colors=(EYE_YELLOW, BEAK_ORANGE))
    )

    assert maps.emissive.tolist() == [[True, False, False], [True, True, False]]


def test_specular_defaults_to_none():
    """With default parameters nothing is shiny or glows; shininess is the default exponent."""
    regions = regions_from_grid([[0, 1], [-1, 2]])

    maps = material_maps(regions=regions, parameters=MaterialParameters())

    assert MaterialParameters().specular_strength == 0.0
    assert not maps.specular_strength.any()
    assert not maps.emissive.any()
    assert np.all(maps.shininess == MaterialParameters().shininess)


def test_specular_strength_covers_the_sprite_only():
    """A specular strength applies to every sprite pixel and to none outside it."""
    regions = regions_from_grid([[0, -1], [1, 2]])

    maps = material_maps(
        regions=regions, parameters=MaterialParameters(specular_strength=0.5, shininess=8.0)
    )

    assert maps.specular_strength.tolist() == [[0.5, 0.0], [0.5, 0.5]]
    assert maps.shininess.tolist() == [[8.0, 8.0], [8.0, 8.0]]


def test_a_sprite_with_no_pixels_has_empty_maps():
    """A fully transparent sprite has no regions and no emissive pixels."""
    regions = regions_from_grid([[-1, -1]])

    maps = material_maps(
        regions=regions, parameters=MaterialParameters(emissive_colors=(EYE_YELLOW,))
    )

    assert maps.emissive.tolist() == [[False, False]]


@pytest.mark.parametrize(
    'values',
    [
        {'specular_strength': -0.1},
        {'specular_strength': float('nan')},
        {'shininess': 0.0},
        {'shininess': float('inf')},
        {'emissive_colors': ((256, 0, 0),)},
        {'emissive_colors': ((0, -1, 0),)},
        {'emissive_colors': ((0, 0),)},
        {'glow': True},
    ],
)
def test_material_parameters_refuse_impossible_values(values):
    """Negative or non-finite strengths, channels outside 0-255 and unknown fields are refused."""
    with pytest.raises(pydantic.ValidationError):
        MaterialParameters.model_validate(values)


def test_material_maps_are_read_only_copies():
    """The maps copy the caller's arrays and cannot be written."""
    arrays = plain_maps()

    maps = MaterialMaps(**arrays)
    arrays['specular_strength'][0, 0] = 1.0

    assert maps.specular_strength[0, 0] == 0.0
    with pytest.raises(ValueError, match='read-only'):
        maps.emissive[0, 0] = True


@pytest.mark.parametrize(
    ('field', 'value', 'message'),
    [
        ('specular_strength', np.zeros((1, 2), dtype=np.float32), 'float64'),
        ('shininess', np.zeros((1, 2, 1)), 'dimensions'),
        ('emissive', np.zeros((1, 2), dtype=np.uint8), 'bool'),
        ('emissive', np.zeros((2, 1), dtype=np.bool_), 'share one height and width'),
    ],
)
def test_material_maps_refuse_wrong_arrays(field, value, message):
    """A wrong dtype, rank or shape is refused, naming the problem."""
    with pytest.raises(pydantic.ValidationError, match=message):
        MaterialMaps(**{**plain_maps(), field: value})


def test_the_fingerprint_follows_every_map():
    """Equal maps hash equal; changing any one of the three changes the hash."""
    maps = MaterialMaps(**plain_maps())
    shiny = plain_maps()
    shiny['specular_strength'][0, 1] = 0.25
    sharper = plain_maps()
    sharper['shininess'][0, 0] = 64.0
    glowing = plain_maps()
    glowing['emissive'][0, 0] = True

    fingerprints = {MaterialMaps(**changed).fingerprint for changed in (shiny, sharper, glowing)}

    assert MaterialMaps(**plain_maps()).fingerprint == maps.fingerprint
    assert len(fingerprints) == 3
    assert maps.fingerprint not in fingerprints


def test_a_copy_is_revalidated():
    """model_copy checks the changed map, so a wrong one is refused."""
    maps = MaterialMaps(**plain_maps())

    with pytest.raises(pydantic.ValidationError, match='share one height and width'):
        maps.model_copy(update={'emissive': np.zeros((3, 3), dtype=np.bool_)})


def test_the_picture_shows_glow_in_white_over_specular_in_grays():
    """Emissive pixels are white; the rest are their specular strength in gray, clipped to 1."""
    arrays = plain_maps(rows=1, columns=4)
    arrays['specular_strength'][0] = [0.0, 0.5, 2.0, 0.0]
    arrays['emissive'][0, 3] = True

    surface = MaterialMaps(**arrays).as_surface()

    assert surface.get_size() == (4, 1)
    assert [tuple(surface.get_at((column, 0))) for column in range(4)] == [
        (0, 0, 0, 255),
        (128, 128, 128, 255),
        (255, 255, 255, 255),
        (255, 255, 255, 255),
    ]
    assert isinstance(surface, pygame.Surface)


def test_a_sprite_keeps_the_source_name_it_was_loaded_by():
    """The source name a glow is keyed by is the one the load was given."""
    sprite = loaded_sprite(sprite_class=Owl, source_name='owls/barn.toml')

    assert sprite.source_name == 'owls/barn.toml'


def test_the_glow_records_the_game_layer():
    """A glow set by the game is the sprite's emissive colors, recorded as set by the game."""
    set_emissive(sprite_class=Owl, source_name='owls/barn.toml', colors=[EYE_YELLOW])

    parameters = material_parameters_for(
        sprite=loaded_sprite(sprite_class=Owl, source_name='owls/barn.toml')
    )

    assert parameters.resolve().emissive_colors == (EYE_YELLOW,)
    assert parameters.sources() == {'emissive_colors': ParameterLayer.GAME}


def test_a_glow_set_on_another_layer_is_recorded_there():
    """The layer a glow is set on is the layer its source records."""
    set_emissive(
        sprite_class=Owl, source_name='owls/barn.toml', colors=[EYE_YELLOW], layer=ParameterLayer.AI
    )

    parameters = material_parameters_for(
        sprite=loaded_sprite(sprite_class=Owl, source_name='owls/barn.toml')
    )

    assert parameters.sources() == {'emissive_colors': ParameterLayer.AI}


def test_a_glow_set_for_one_file_does_not_reach_another():
    """Glow declared for one file and class leaves other files and other classes unlit."""
    set_emissive(sprite_class=Owl, source_name='owls/barn.toml', colors=[EYE_YELLOW])

    other_file = material_parameters_for(
        sprite=loaded_sprite(sprite_class=Owl, source_name='owls/snowy.toml')
    )
    other_class = material_parameters_for(
        sprite=loaded_sprite(sprite_class=Lantern, source_name='owls/barn.toml')
    )

    assert other_file.resolve().emissive_colors == ()
    assert other_file.sources() == {}
    assert other_class.resolve().emissive_colors == ()
    assert other_class.sources() == {}


class Enemy(AnimatedSprite):
    """A game's base enemy class."""


class Boss(Enemy):
    """A subclass of Enemy, loaded from the same file."""


class Glowing(AnimatedSprite):
    """A second base class, for a sprite class with two declared bases."""


class GlowingBoss(Boss, Glowing):
    """Bases in method resolution order: Boss, Enemy, Glowing."""


def glow_of(*, sprite_class: type[AnimatedSprite]) -> tuple[tuple[int, int, int], ...]:
    """Return the emissive colors a sprite of a class loaded from enemy.toml gets.

    Returns:
        tuple[tuple[int, int, int], ...]: The resolved emissive colors.

    """
    sprite = loaded_sprite(sprite_class=sprite_class, source_name='enemy.toml')
    return material_parameters_for(sprite=sprite).resolve().emissive_colors


def test_a_subclass_gets_its_parents_glow():
    """Glow declared for a class reaches its subclasses loading the same file."""
    set_emissive(sprite_class=Enemy, source_name='enemy.toml', colors=[EYE_YELLOW])

    assert glow_of(sprite_class=Boss) == (EYE_YELLOW,)


def test_a_subclass_declaration_overrides_its_parents_for_the_subclass_only():
    """A declaration for Boss beats Enemy's for Boss, in either order; Enemy keeps its own."""
    set_emissive(sprite_class=Boss, source_name='enemy.toml', colors=[BEAK_ORANGE])
    set_emissive(sprite_class=Enemy, source_name='enemy.toml', colors=[EYE_YELLOW])

    assert glow_of(sprite_class=Boss) == (BEAK_ORANGE,)
    assert glow_of(sprite_class=Enemy) == (EYE_YELLOW,)


def test_an_unrelated_class_gets_no_glow():
    """Neither a parent nor a sibling class takes a class's glow."""
    set_emissive(sprite_class=Boss, source_name='enemy.toml', colors=[EYE_YELLOW])

    assert glow_of(sprite_class=Enemy) == ()
    assert glow_of(sprite_class=Glowing) == ()


@pytest.mark.parametrize('declaration_order', [(Glowing, Enemy), (Enemy, Glowing)])
def test_the_nearest_class_in_the_method_resolution_order_wins(declaration_order):
    """With two matching bases, the one first in the MRO wins, whatever order they were set in."""
    colors = {Enemy: BEAK_ORANGE, Glowing: EYE_YELLOW}
    for sprite_class in declaration_order:
        set_emissive(
            sprite_class=sprite_class, source_name='enemy.toml', colors=[colors[sprite_class]]
        )

    assert glow_of(sprite_class=GlowingBoss) == (BEAK_ORANGE,)


def test_a_later_glow_replaces_the_earlier_one_whole():
    """Setting glow again replaces it; the earlier declarations object is left unchanged."""
    set_emissive(sprite_class=Owl, source_name='owls/barn.toml', colors=[EYE_YELLOW])
    set_emissive(sprite_class=Lantern, source_name='lantern.toml', colors=[BEAK_ORANGE])
    before = glow_declarations()

    set_emissive(sprite_class=Owl, source_name='owls/barn.toml', colors=[BEAK_ORANGE, BEAK_ORANGE])

    assert [declaration.colors for declaration in before] == [(EYE_YELLOW,), (BEAK_ORANGE,)]
    assert [
        (declaration.sprite_class, declaration.colors) for declaration in glow_declarations()
    ] == [(Lantern, (BEAK_ORANGE,)), (Owl, (BEAK_ORANGE,))]


def test_a_glow_color_out_of_range_is_refused():
    """A channel outside 0-255 is refused when the glow is set, and nothing is recorded."""
    with pytest.raises(pydantic.ValidationError):
        set_emissive(sprite_class=Owl, source_name='owls/barn.toml', colors=[(256, 0, 0)])

    assert glow_declarations() == ()


def test_glow_is_declared_only_for_animated_sprite_classes():
    """A class that is not an AnimatedSprite, or no class at all, is refused; nothing recorded."""
    for not_a_sprite_class in (pygame.sprite.Sprite, Owl()):
        with pytest.raises(pydantic.ValidationError, match='sprite_class'):
            set_emissive(
                sprite_class=cast('type[AnimatedSprite]', not_a_sprite_class),
                source_name='a.toml',
                colors=[],
            )

    assert glow_declarations() == ()


SPELLINGS = ('relative', 'dot-relative', 'absolute')
# A sprite file with the .toml extension, and one without (the loader reads that as TOML too)
FILE_NAMES = ('owl.toml', 'owl')


def spelled(*, spelling: str, directory: Path, file_name: str) -> str:
    """Spell a file's name in sprites/ one way, from the working directory `directory`.

    Returns:
        str: The name.

    """
    return {
        'relative': f'sprites/{file_name}',
        'dot-relative': f'./sprites/{file_name}',
        'absolute': str(directory / 'sprites' / file_name),
    }[spelling]


@pytest.mark.parametrize('file_name', FILE_NAMES)
@pytest.mark.parametrize('declared_spelling', SPELLINGS)
@pytest.mark.parametrize('loaded_spelling', SPELLINGS)
def test_every_spelling_of_one_file_matches(
    tmp_path, monkeypatch, file_name, declared_spelling, loaded_spelling
):
    """A glow declared under one spelling of a file's path lights a sprite loaded by another."""
    (tmp_path / 'sprites').mkdir()
    (tmp_path / 'sprites' / file_name).write_text(OWL_TEXT, encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    set_emissive(
        sprite_class=Owl,
        source_name=spelled(spelling=declared_spelling, directory=tmp_path, file_name=file_name),
        colors=[EYE_YELLOW],
    )

    loaded_name = spelled(spelling=loaded_spelling, directory=tmp_path, file_name=file_name)
    sprite = Owl(loaded_name)

    assert sprite.source_name == loaded_name
    assert material_parameters_for(sprite=sprite).resolve().emissive_colors == (EYE_YELLOW,)


def test_a_declaration_made_before_its_file_exists_matches(tmp_path, monkeypatch):
    """A relative declaration resolves when made, so the file may be written afterwards."""
    monkeypatch.chdir(tmp_path)
    set_emissive(sprite_class=Owl, source_name='sprites/owl', colors=[EYE_YELLOW])
    (tmp_path / 'sprites').mkdir()
    (tmp_path / 'sprites' / 'owl').write_text(OWL_TEXT, encoding='utf-8')

    sprite = Owl(str(tmp_path / 'sprites' / 'owl'))

    assert material_parameters_for(sprite=sprite).resolve().emissive_colors == (EYE_YELLOW,)


def test_matching_makes_no_filesystem_call(tmp_path, mocker):
    """Matching compares strings: no path is resolved per call, for file or text sprites."""
    sprite_file = tmp_path / 'owl'
    sprite_file.write_text(OWL_TEXT, encoding='utf-8')
    set_emissive(sprite_class=Owl, source_name=str(sprite_file), colors=[EYE_YELLOW])
    from_file = Owl(str(sprite_file))
    from_text = loaded_sprite(sprite_class=Owl, source_name='#3')
    resolves = mocker.spy(pathlib.Path, 'resolve')

    file_glow = material_parameters_for(sprite=from_file).resolve().emissive_colors
    text_glow = material_parameters_for(sprite=from_text).resolve().emissive_colors

    assert (file_glow, text_glow) == ((EYE_YELLOW,), ())
    assert resolves.call_count == 0


def test_two_different_files_never_match(tmp_path, monkeypatch):
    """Glow declared for one file does not light a sprite from a file of the same base name."""
    for folder in ('barn', 'snowy'):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / 'owl.toml').write_text(OWL_TEXT, encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    set_emissive(sprite_class=Owl, source_name='barn/owl.toml', colors=[EYE_YELLOW])

    parameters = material_parameters_for(sprite=Owl(str(tmp_path / 'snowy' / 'owl.toml')))

    assert parameters.resolve().emissive_colors == ()


@pytest.mark.parametrize(
    ('declared', 'loaded', 'glows'),
    [
        ('#3', '#3', True),
        ('#3', ' #3', False),
        ("spawned sprite 'owl'", "spawned sprite 'owl'", True),
        ("spawned sprite 'owl'", "spawned sprite 'Owl'", False),
        ('owl from the console', './owl from the console', False),
        ('owls/barn.toml', './owls/barn.toml', False),
        ('owls/barn.toml', 'owls/barn.toml', True),
    ],
)
def test_a_name_that_is_not_a_file_matches_only_exactly(declared, loaded, glows):
    """A sprite whose text came from no file (console, spawn, AI) matches its name as written."""
    set_emissive(sprite_class=Owl, source_name=declared, colors=[EYE_YELLOW])

    parameters = material_parameters_for(sprite=loaded_sprite(sprite_class=Owl, source_name=loaded))

    assert (parameters.resolve().emissive_colors == (EYE_YELLOW,)) is glows


def test_a_bitmappy_sprite_never_glows():
    """A BitmappySprite keeps no source name, so no declaration reaches it (a documented limit)."""
    set_emissive(sprite_class=Owl, source_name='<data>', colors=[EYE_YELLOW])

    parameters = material_parameters_for(sprite=BitmappySprite(x=0, y=0, width=2, height=1))

    assert parameters.resolve().emissive_colors == ()
    assert parameters.sources() == {}


def test_glow_set_in_one_engine_context_is_absent_in_another():
    """Each running game keeps its own glow: a declaration in one context is not in another."""
    first = EngineContext(name='first')
    with first.active():
        set_emissive(sprite_class=Owl, source_name='owls/barn.toml', colors=[EYE_YELLOW])
        sprite = loaded_sprite(sprite_class=Owl, source_name='owls/barn.toml')
        inside = material_parameters_for(sprite=sprite).resolve().emissive_colors

    assert inside == (EYE_YELLOW,)
    assert material_parameters_for(sprite=sprite).resolve().emissive_colors == ()


def test_the_declared_glow_lights_the_sprite_pixels_of_its_color():
    """End to end: a declared glow color makes that color's pixels emissive."""
    set_emissive(sprite_class=Owl, source_name='owls/barn.toml', colors=[EYE_YELLOW])
    parameters = material_parameters_for(
        sprite=loaded_sprite(sprite_class=Owl, source_name='owls/barn.toml')
    ).resolve()

    maps = material_maps(regions=regions_from_grid([[0, 1]]), parameters=parameters)

    assert maps.emissive.tolist() == [[True, False]]
