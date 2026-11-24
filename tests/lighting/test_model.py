"""Tests for the light model: each light's contribution in linear light, and the named models."""

from __future__ import annotations

import math

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.lighting.color import srgb_to_linear
from glitchygames.lighting.lights import (
    DEFAULT_LIGHT_SET,
    AmbientLight,
    DirectionalLight,
    SpriteSpaceLights,
    SpriteSpacePointLight,
    lights_for_sprite,
)
from glitchygames.lighting.maps import AlbedoMap
from glitchygames.lighting.materials import MaterialMaps, MaterialParameters, material_maps
from glitchygames.lighting.model import (
    DEFAULT_LIGHT_MODEL,
    LIGHT_MODELS,
    LightContributions,
    LightingInputs,
    LightingParameters,
    ToonParameters,
    light_contributions,
)
from glitchygames.lighting.normals import (
    DEFAULT_NORMAL_STRATEGY,
    NormalMap,
    NormalParameters,
    compute_normals,
)
from glitchygames.lighting.regions import label_regions
from glitchygames.lighting.shape import (
    DEFAULT_SHAPE_STRATEGY,
    DistanceBevelParameters,
    HeightField,
    compute_shape,
)

FACES_VIEWER = (0.0, 0.0, 1.0)
NO_AMBIENT = AmbientLight(intensity=0.0)
NO_SPECULAR = LightingParameters(specular_enabled=False)


def flat_albedo(*, rows: int, columns: int, value: float = 0.5, alpha: int = 255) -> AlbedoMap:
    """An albedo of one gray, every pixel at one alpha.

    Returns:
        AlbedoMap: The albedo.

    """
    return AlbedoMap(
        color=np.full((rows, columns, 3), value),
        alpha=np.full((rows, columns), alpha, dtype=np.uint8),
        opaque=np.full((rows, columns), alpha > 0),
    )


def uniform_normals(
    *, rows: int, columns: int, normal: tuple[float, float, float] = FACES_VIEWER
) -> NormalMap:
    """Every pixel facing one way.

    Returns:
        NormalMap: The normals.

    """
    vector = np.array(normal, dtype=np.float64)
    return NormalMap(normals=np.tile(vector / np.linalg.norm(vector), (rows, columns, 1)))


def plain_materials(
    *, rows: int, columns: int, specular_strength: float = 0.0, shininess: float = 24.0
) -> MaterialMaps:
    """Materials with one specular setting and nothing glowing.

    Returns:
        MaterialMaps: The maps.

    """
    return MaterialMaps(
        specular_strength=np.full((rows, columns), specular_strength),
        shininess=np.full((rows, columns), shininess),
        emissive=np.zeros((rows, columns), dtype=np.bool_),
    )


def point(
    *, x: float, y: float, height: float, intensity: float = 1.0, minimum_distance: float = 4.0
) -> SpriteSpacePointLight:
    """A white point light in sprite space.

    Returns:
        SpriteSpacePointLight: The light.

    """
    return SpriteSpacePointLight(
        x=x,
        y=y,
        height=height,
        color=(255, 255, 255),
        intensity=intensity,
        minimum_distance=minimum_distance,
    )


def lit(
    *,
    albedo: AlbedoMap,
    normals: NormalMap,
    lights: SpriteSpaceLights,
    materials: MaterialMaps | None = None,
    model_and_parameters: tuple[str, pydantic.BaseModel] = (DEFAULT_LIGHT_MODEL, NO_SPECULAR),
) -> LightContributions:
    """Run the light model (lambert without highlights unless given), with plain materials.

    Returns:
        LightContributions: The contributions.

    """
    rows, columns = albedo.alpha.shape
    inputs = LightingInputs(
        albedo=albedo,
        normals=normals,
        materials=materials or plain_materials(rows=rows, columns=columns),
        lights=lights,
    )
    return light_contributions(
        inputs=inputs,
        model=model_and_parameters[0],
        parameters=model_and_parameters[1],
    )


def only(
    *,
    points: tuple[SpriteSpacePointLight, ...] = (),
    directionals: tuple[DirectionalLight, ...] = (),
    ambient: AmbientLight = NO_AMBIENT,
    size: tuple[int, int] = (1, 1),
) -> SpriteSpaceLights:
    """Sprite-space lights for a sprite of a size (width, height), no ambient unless given.

    Returns:
        SpriteSpaceLights: The lights.

    """
    return SpriteSpaceLights(
        points=points,
        directionals=directionals,
        ambient=ambient,
        sprite_width=size[0],
        sprite_height=size[1],
    )


def disc_albedo(*, size: int, radius: float) -> AlbedoMap:
    """A one-color disc, transparent outside.

    Returns:
        AlbedoMap: The albedo.

    """
    rows, columns = np.mgrid[0:size, 0:size].astype(np.float64) + 0.5
    inside = np.hypot(columns - size / 2.0, rows - size / 2.0) <= radius
    color = np.where(inside[:, :, None], np.full((size, size, 3), 0.5), 0.0)
    alpha = np.where(inside, 255, 0).astype(np.uint8)
    return AlbedoMap(color=color, alpha=alpha, opaque=inside)


# ---- Point light falloff ---------------------------------------------------------------------


def test_doubling_a_point_lights_distance_quarters_it() -> None:
    """A pixel facing a light in its plane, at 8 then 16 pixels (past the clamp), gets a quarter."""
    albedo = flat_albedo(rows=1, columns=1)
    facing_right = uniform_normals(rows=1, columns=1, normal=(1.0, 0.0, 0.0))

    def light_at(distance: float) -> float:
        lights = only(points=(point(x=0.5 + distance, y=0.5, height=0.0),))
        return float(lit(albedo=albedo, normals=facing_right, lights=lights).total[0, 0, 0])

    near, far = light_at(distance=8.0), light_at(distance=16.0)
    assert near > 0.0
    assert far == pytest.approx(near / 4.0, rel=1e-12)


def test_a_point_lights_highlight_falls_off_with_it() -> None:
    """On a black pixel (highlight only), doubling the light's distance quarters the highlight."""
    albedo = flat_albedo(rows=1, columns=1, value=0.0)
    facing_right = uniform_normals(rows=1, columns=1, normal=(1.0, 0.0, 0.0))
    materials = plain_materials(rows=1, columns=1, specular_strength=1.0, shininess=2.0)

    def highlight_at(distance: float) -> float:
        lights = only(points=(point(x=0.5 + distance, y=0.5, height=0.0),))
        contributions = lit(
            albedo=albedo,
            normals=facing_right,
            materials=materials,
            lights=lights,
            model_and_parameters=(DEFAULT_LIGHT_MODEL, LightingParameters()),
        )
        return float(contributions.total[0, 0, 0])

    near, far = highlight_at(distance=8.0), highlight_at(distance=16.0)
    assert near > 0.0
    assert far == pytest.approx(near / 4.0, rel=1e-12)


def test_a_light_at_its_own_height_over_a_flat_pixel_gives_its_intensity() -> None:
    """The falloff is scaled so a light directly above at its height gives exactly intensity."""
    albedo = flat_albedo(rows=1, columns=1, value=0.5)
    lights = only(points=(point(x=0.5, y=0.5, height=48.0, intensity=0.75),))

    total = lit(albedo=albedo, normals=uniform_normals(rows=1, columns=1), lights=lights).total

    assert total[0, 0] == pytest.approx([0.5 * 0.75] * 3, rel=1e-12)


def test_a_light_at_a_pixel_stays_finite() -> None:
    """A point light at a pixel's own position, in the plane: the clamp keeps every value finite."""
    albedo = flat_albedo(rows=3, columns=3)
    # The 3x3 sprite's center is the middle pixel's center, so the quantized light stays on it
    lights = only(points=(point(x=1.5, y=1.5, height=0.0, intensity=5.0),), size=(3, 3))

    for name in LIGHT_MODELS.names():
        parameters = ToonParameters() if name == 'toon' else LightingParameters()
        contributions = lit(
            albedo=albedo,
            normals=uniform_normals(rows=3, columns=3),
            materials=plain_materials(rows=3, columns=3, specular_strength=1.0),
            lights=lights,
            model_and_parameters=(name, parameters),
        )
        assert np.isfinite(contributions.total).all()
        assert all(np.isfinite(share).all() for share in contributions.contributions)


def test_two_lights_add() -> None:
    """Two lights together give the sum of each alone, highlights included."""
    rows, columns = 5, 6
    albedo = flat_albedo(rows=rows, columns=columns)
    normals = uniform_normals(rows=rows, columns=columns, normal=(0.3, -0.2, 1.0))
    materials = plain_materials(rows=rows, columns=columns, specular_strength=0.5)
    first = point(x=-3.0, y=2.0, height=6.0)
    second = DirectionalLight(direction=(-1.0, 0.5, -1.0), color=(255, 128, 0))

    def total_of(lights: SpriteSpaceLights) -> np.ndarray:
        return lit(
            albedo=albedo,
            normals=normals,
            materials=materials,
            lights=lights,
            model_and_parameters=(DEFAULT_LIGHT_MODEL, LightingParameters()),
        ).total

    together = total_of(only(points=(first,), directionals=(second,)))
    assert together == pytest.approx(
        total_of(only(points=(first,))) + total_of(only(directionals=(second,))), rel=1e-12
    )


def test_a_light_to_the_right_of_a_ramp_facing_right_lights_it_more() -> None:
    """A surface falling to the right faces right: a light on its right lights it more."""
    rows = np.mgrid[0:9, 0:9][1].astype(np.float64)
    falling_right = HeightField(height=9.0 - rows)
    normals = compute_normals(
        name=DEFAULT_NORMAL_STRATEGY,
        height=falling_right,
        parameters=NormalParameters(),
        opaque=np.ones((9, 9), dtype=np.bool_),
    )
    albedo = flat_albedo(rows=9, columns=9)

    def center_with_light_at(x: float) -> float:
        lights = only(points=(point(x=x, y=4.5, height=4.0),))
        return float(lit(albedo=albedo, normals=normals, lights=lights).total[4, 4, 0])

    assert center_with_light_at(x=4.5 + 10.0) > center_with_light_at(x=4.5 - 10.0)


# ---- The full chain --------------------------------------------------------------------------


def test_a_disc_lit_from_the_upper_left_has_a_lighter_upper_left_rim() -> None:
    """From a flat disc through the default shape and normals, the default sun lights it."""
    size, radius = 24, 10.0
    albedo = disc_albedo(size=size, radius=radius)
    regions = label_regions(albedo=albedo)
    height = compute_shape(
        name=DEFAULT_SHAPE_STRATEGY,
        albedo=albedo,
        regions=regions,
        parameters=DistanceBevelParameters(),
    )
    normals = compute_normals(
        name=DEFAULT_NORMAL_STRATEGY,
        height=height,
        parameters=NormalParameters(),
        opaque=albedo.opaque,
    )
    lights = lights_for_sprite(
        light_set=DEFAULT_LIGHT_SET,
        sprite_world_x=0.0,
        sprite_world_y=0.0,
        scale=1,
        sprite_size=(size, size),
    )

    inputs = LightingInputs(
        albedo=albedo,
        normals=normals,
        materials=material_maps(regions=regions, parameters=MaterialParameters()),
        lights=lights,
    )
    total = light_contributions(
        inputs=inputs,
        model=DEFAULT_LIGHT_MODEL,
        parameters=LightingParameters(),
    ).total

    # The outermost opaque pixels on the diagonal through the center
    diagonal = [index for index in range(size) if albedo.opaque[index, index]]
    upper_left, lower_right = diagonal[0], diagonal[-1]
    assert upper_left + lower_right == size - 1
    assert total[upper_left, upper_left, 0] > total[lower_right, lower_right, 0]
    # ... and along the middle row and column, the left and top rims beat the right and bottom
    middle = size // 2
    row_inside = np.flatnonzero(albedo.opaque[middle])
    column_inside = np.flatnonzero(albedo.opaque[:, middle])
    assert total[middle, row_inside[0], 0] > total[middle, row_inside[-1], 0]
    assert total[column_inside[0], middle, 0] > total[column_inside[-1], middle, 0]


def test_the_default_sun_lights_a_flat_pixel_by_its_cosine() -> None:
    """A flat pixel under the default sun takes its quantized n . l, plus the ambient floor.

    The default sun's elevation, asin(1 / sqrt(3)) (6.27 steps of 2 pi / 64), lights from 6 steps;
    the ambient 0.15 from 5/32.
    """
    albedo = flat_albedo(rows=1, columns=1, value=0.5)
    total = lit(
        albedo=albedo,
        normals=uniform_normals(rows=1, columns=1),
        lights=only(directionals=(DirectionalLight(),), ambient=AmbientLight()),
    ).total

    cosine = math.sin(6 * 2.0 * math.pi / 64)
    assert math.asin(1.0 / math.sqrt(3.0)) / (2.0 * math.pi / 64) == pytest.approx(6.27, abs=0.01)
    assert total[0, 0] == pytest.approx([0.5 * (5 / 32 + cosine)] * 3, rel=1e-12)


# ---- Glow and alpha --------------------------------------------------------------------------


def test_glowing_pixels_ignore_the_light() -> None:
    """Emissive pixels take their albedo unchanged, in the dark and under a bright light."""
    albedo = AlbedoMap(
        color=np.array([[[0.9, 0.6, 0.1], [0.9, 0.6, 0.1]]]),
        alpha=np.full((1, 2), 255, dtype=np.uint8),
        opaque=np.ones((1, 2), dtype=np.bool_),
    )
    materials = MaterialMaps(
        specular_strength=np.ones((1, 2)),
        shininess=np.full((1, 2), 8.0),
        emissive=np.array([[True, False]]),
    )

    for lights in (
        only(),
        only(points=(point(x=1.0, y=0.5, height=2.0, intensity=8.0),), ambient=AmbientLight()),
    ):
        contributions = lit(
            albedo=albedo,
            normals=uniform_normals(rows=1, columns=2),
            materials=materials,
            lights=lights,
            model_and_parameters=(DEFAULT_LIGHT_MODEL, LightingParameters()),
        )
        assert contributions.total[0, 0] == pytest.approx(albedo.color[0, 0], abs=0.0)
        assert all((share[0, 0] == 0.0).all() for share in contributions.contributions)
    # The pixel beside it, not glowing, is lit
    assert not np.allclose(contributions.total[0, 1], albedo.color[0, 1])


def test_alpha_is_never_changed() -> None:
    """An alpha-77 pixel is lit like an opaque one; alpha is neither read nor in the output."""
    lights = only(points=(point(x=0.5, y=0.5, height=6.0),), ambient=AmbientLight())
    misty = flat_albedo(rows=1, columns=1, alpha=77)
    opaque = flat_albedo(rows=1, columns=1, alpha=255)
    alpha_before = misty.alpha.copy()

    misty_lit = lit(albedo=misty, normals=uniform_normals(rows=1, columns=1), lights=lights)
    opaque_lit = lit(albedo=opaque, normals=uniform_normals(rows=1, columns=1), lights=lights)

    assert (misty_lit.total > 0.0).all()
    assert misty_lit.fingerprint == opaque_lit.fingerprint
    assert np.array_equal(misty.alpha, alpha_before)
    assert 'alpha' not in LightContributions.model_fields
    assert misty_lit.total.shape == (1, 1, 3)


# ---- The named models ------------------------------------------------------------------------


def sphere_normals(*, size: int) -> NormalMap:
    """Normals of a hemisphere filling the frame (flat outside it), covering every n . l.

    Returns:
        NormalMap: The normals.

    """
    rows, columns = np.mgrid[0:size, 0:size].astype(np.float64) + 0.5
    x = (columns - size / 2.0) / (size / 2.0)
    y = (rows - size / 2.0) / (size / 2.0)
    inside = x * x + y * y < 1.0
    z = np.sqrt(np.where(inside, 1.0 - x * x - y * y, 1.0))
    vectors = np.where(inside[:, :, None], np.stack((x, y, z), axis=2), [0.0, 0.0, 1.0])
    return NormalMap(normals=vectors / np.linalg.norm(vectors, axis=2, keepdims=True))


def test_toon_has_only_its_steps() -> None:
    """Toon bands the diffuse light: with 3 steps every pixel takes 0, 0.5 or 1, and all three."""
    size = 32
    albedo = flat_albedo(rows=size, columns=size, value=1.0)
    lights = only(directionals=(DirectionalLight(direction=(1.0, 0.0, 0.0)),))

    total = lit(
        albedo=albedo,
        normals=sphere_normals(size=size),
        lights=lights,
        model_and_parameters=('toon', ToonParameters(steps=3, specular_enabled=False)),
    ).total

    assert set(np.unique(total).tolist()) == {0.0, 0.5, 1.0}


@pytest.mark.parametrize(
    ('model', 'parameters', 'cosine', 'expected'),
    [
        ('lambert', NO_SPECULAR, 0.6, 0.6),
        ('lambert', NO_SPECULAR, -0.6, 0.0),
        ('half-lambert', NO_SPECULAR, 0.6, (0.6 * 0.5 + 0.5) ** 2),
        ('half-lambert', NO_SPECULAR, -0.6, (-0.6 * 0.5 + 0.5) ** 2),
        ('toon', ToonParameters(steps=4, specular_enabled=False), 0.6, 2.0 / 3.0),
        ('toon', ToonParameters(steps=4, specular_enabled=False), 1.0, 1.0),
        ('toon', ToonParameters(steps=4, specular_enabled=False), -0.2, 0.0),
    ],
)
def test_each_model_turns_the_cosine_into_its_share(
    model: str, parameters: pydantic.BaseModel, cosine: float, expected: float
) -> None:
    """Each model maps n . l by its formula (white light, white albedo)."""
    sine = math.sqrt(1.0 - cosine * cosine)
    # A sun traveling straight into the screen; the normal tilted to make n . l = cosine
    lights = only(directionals=(DirectionalLight(direction=(0.0, 0.0, -1.0)),))
    normals = uniform_normals(rows=1, columns=1, normal=(sine, 0.0, cosine))

    total = lit(
        albedo=flat_albedo(rows=1, columns=1, value=1.0),
        normals=normals,
        lights=lights,
        model_and_parameters=(model, parameters),
    ).total

    assert total[0, 0] == pytest.approx([expected] * 3, rel=1e-12, abs=1e-15)


def test_the_highlight_peaks_where_the_half_vector_meets_the_normal() -> None:
    """With the light straight at the viewer, a flat pixel's highlight is the full strength."""
    lights = only(directionals=(DirectionalLight(direction=(0.0, 0.0, -1.0), intensity=0.5),))
    materials = plain_materials(rows=1, columns=1, specular_strength=0.25, shininess=16.0)
    albedo = flat_albedo(rows=1, columns=1, value=0.4)

    def total_with(parameters: LightingParameters) -> np.ndarray:
        return lit(
            albedo=albedo,
            normals=uniform_normals(rows=1, columns=1),
            materials=materials,
            lights=lights,
            model_and_parameters=(DEFAULT_LIGHT_MODEL, parameters),
        ).total

    with_highlight = total_with(LightingParameters(specular_enabled=True))
    without = total_with(LightingParameters(specular_enabled=False))
    assert without[0, 0] == pytest.approx([0.4 * 0.5] * 3)
    assert with_highlight[0, 0] - without[0, 0] == pytest.approx([0.5 * 0.25] * 3)


def test_a_surface_facing_away_shows_no_highlight() -> None:
    """Where n . l is not positive there is no highlight, whatever n . h is."""
    lights = only(directionals=(DirectionalLight(direction=(1.0, 0.0, 0.0)),))
    materials = plain_materials(rows=1, columns=1, specular_strength=1.0, shininess=1.0)

    total = lit(
        albedo=flat_albedo(rows=1, columns=1),
        normals=uniform_normals(rows=1, columns=1, normal=(0.0, 0.0, 1.0)),
        materials=materials,
        lights=lights,
        model_and_parameters=(DEFAULT_LIGHT_MODEL, LightingParameters()),
    ).total

    assert (total == 0.0).all()


def test_a_light_colors_its_share_in_linear_light() -> None:
    """A light's sRGB color is decoded to linear light before it multiplies the albedo."""
    lights = only(ambient=AmbientLight(color=(128, 64, 255), intensity=1.0))

    total = lit(
        albedo=flat_albedo(rows=1, columns=1, value=1.0),
        normals=uniform_normals(rows=1, columns=1),
        lights=lights,
    ).total

    expected = srgb_to_linear(values=np.array([128, 64, 255]) / 255.0)
    assert total[0, 0] == pytest.approx(expected, rel=1e-12)


def test_the_registry_holds_the_three_models_with_lambert_first() -> None:
    """Lambert (the default), half-lambert and toon, toon with its own parameters."""
    assert LIGHT_MODELS.names() == ('lambert', 'half-lambert', 'toon')
    assert DEFAULT_LIGHT_MODEL == 'lambert'
    assert LIGHT_MODELS.get(name='lambert').parameters is LightingParameters
    assert LIGHT_MODELS.get(name='half-lambert').parameters is LightingParameters
    assert LIGHT_MODELS.get(name='toon').parameters is ToonParameters
    assert issubclass(ToonParameters, LightingParameters)


def test_toon_needs_at_least_two_steps() -> None:
    """One step would be a single flat band."""
    with pytest.raises(pydantic.ValidationError):
        ToonParameters(steps=1)


@pytest.mark.parametrize(
    ('model', 'parameters'),
    [('toon', LightingParameters()), ('lambert', NormalParameters())],
)
def test_a_model_refuses_another_models_parameters(
    model: str, parameters: pydantic.BaseModel
) -> None:
    """Parameters must be the model's own model (or a subclass)."""
    with pytest.raises(TypeError, match='model takes'):
        lit(
            albedo=flat_albedo(rows=1, columns=1),
            normals=uniform_normals(rows=1, columns=1),
            lights=only(),
            model_and_parameters=(model, parameters),
        )


def test_toon_called_directly_refuses_other_parameters() -> None:
    """The toon function itself checks its parameters."""
    toon = LIGHT_MODELS.get(name='toon').function
    with pytest.raises(TypeError, match='ToonParameters'):
        toon(cosine=np.zeros(1), parameters=LightingParameters())


def test_an_unknown_model_is_refused() -> None:
    """A name not in the registry raises KeyError listing the known ones."""
    with pytest.raises(KeyError, match='half-lambert'):
        lit(
            albedo=flat_albedo(rows=1, columns=1),
            normals=uniform_normals(rows=1, columns=1),
            lights=only(),
            model_and_parameters=('phong', NO_SPECULAR),
        )


def test_the_inputs_are_frozen() -> None:
    """A sprite's lighting inputs cannot be changed after they are built."""
    inputs = LightingInputs(
        albedo=flat_albedo(rows=1, columns=1),
        normals=uniform_normals(rows=1, columns=1),
        materials=plain_materials(rows=1, columns=1),
        lights=only(),
    )

    with pytest.raises(pydantic.ValidationError, match='frozen'):
        inputs.lights = only(ambient=AmbientLight())  # ty: ignore[invalid-assignment]


def test_maps_of_different_sizes_are_refused() -> None:
    """Albedo, normals and materials must share one height and width."""
    with pytest.raises(pydantic.ValidationError, match='share one height and width'):
        lit(
            albedo=flat_albedo(rows=2, columns=2),
            normals=uniform_normals(rows=2, columns=3),
            materials=plain_materials(rows=2, columns=2),
            lights=only(),
        )


# ---- The contributions map -------------------------------------------------------------------


def test_contributions_come_in_the_fixed_order_and_sum_to_the_total() -> None:
    """Ambient, the directionals, then the points; total is the emission plus every share."""
    rows, columns = 4, 4
    albedo = flat_albedo(rows=rows, columns=columns)
    materials = MaterialMaps(
        specular_strength=np.full((rows, columns), 0.3),
        shininess=np.full((rows, columns), 12.0),
        emissive=np.eye(rows, dtype=np.bool_),
    )
    lights = only(
        points=(point(x=0.0, y=0.0, height=3.0), point(x=4.0, y=4.0, height=1.0)),
        directionals=(DirectionalLight(),),
        ambient=AmbientLight(),
    )

    contributions = lit(
        albedo=albedo,
        normals=uniform_normals(rows=rows, columns=columns, normal=(0.2, 0.1, 1.0)),
        materials=materials,
        lights=lights,
        model_and_parameters=(DEFAULT_LIGHT_MODEL, LightingParameters()),
    )

    assert contributions.labels == ('ambient', 'directional 0', 'point 0', 'point 1')
    summed = contributions.emission + sum(contributions.contributions)
    assert contributions.total == pytest.approx(summed, rel=1e-12)
    assert contributions.emission[0, 0] == pytest.approx(albedo.color[0, 0])
    assert (contributions.emission[0, 1] == 0.0).all()


def test_the_contributions_are_read_only_and_fingerprinted() -> None:
    """Every array is frozen; the fingerprint follows the contents."""
    contributions = lit(
        albedo=flat_albedo(rows=2, columns=2),
        normals=uniform_normals(rows=2, columns=2),
        lights=only(ambient=AmbientLight()),
    )
    brighter = lit(
        albedo=flat_albedo(rows=2, columns=2),
        normals=uniform_normals(rows=2, columns=2),
        lights=only(ambient=AmbientLight(intensity=0.5)),
    )

    with pytest.raises(ValueError, match='read-only'):
        contributions.total[0, 0, 0] = 1.0
    with pytest.raises(ValueError, match='read-only'):
        contributions.contributions[0][0, 0, 0] = 1.0
    assert contributions.fingerprint != brighter.fingerprint


def test_as_surface_renders_one_lights_share_in_srgb() -> None:
    """A share renders opaque, encoded to sRGB and clipped; a missing index raises."""
    contributions = lit(
        albedo=flat_albedo(rows=2, columns=3, value=1.0),
        normals=uniform_normals(rows=2, columns=3),
        lights=only(
            directionals=(DirectionalLight(direction=(0.0, 0.0, -1.0), intensity=3.0),),
            ambient=AmbientLight(color=(128, 128, 128), intensity=1.0),
        ),
    )

    ambient_surface = contributions.as_surface(0)
    sun_surface = contributions.as_surface(1)

    assert ambient_surface.get_size() == (3, 2)
    assert tuple(ambient_surface.get_at((2, 1))) == (128, 128, 128, 255)
    assert tuple(sun_surface.get_at((0, 0))) == (255, 255, 255, 255)
    assert isinstance(sun_surface, pygame.Surface)
    with pytest.raises(IndexError, match='no contribution at index 2'):
        contributions.as_surface(2)
    with pytest.raises(IndexError):
        contributions.as_surface(-1)


@pytest.mark.parametrize(
    ('changes', 'message'),
    [
        ({'contributions': ()}, 'at least the ambient light'),
        ({'labels': ('ambient', 'extra')}, 'one label per contribution'),
        ({'total': np.zeros((2, 3, 3))}, 'share one shape'),
        ({'emission': np.zeros((2, 2, 4))}, 'channels'),
        ({'total': np.zeros((2, 2, 3), dtype=np.float32)}, 'float64'),
    ],
)
def test_contributions_refuse_inconsistent_arrays(changes: dict[str, object], message: str) -> None:
    """Empty contributions, a label count off, mismatched shapes or a bad array raise."""
    zeros = np.zeros((2, 2, 3))
    values: dict[str, object] = {
        'contributions': (zeros,),
        'labels': ('ambient',),
        'emission': zeros,
        'total': zeros,
        **changes,
    }

    with pytest.raises(pydantic.ValidationError, match=message):
        LightContributions.model_validate(values)


# ---- Lighting from the quantized lights ------------------------------------------------------


def test_lights_with_one_key_give_identical_contributions() -> None:
    """Two light sets a sub-step apart light byte for byte alike."""
    albedo = flat_albedo(rows=6, columns=6)
    normals = uniform_normals(rows=6, columns=6, normal=(0.2, -0.3, 1.0))
    materials = plain_materials(rows=6, columns=6, specular_strength=0.4)
    first = only(points=(point(x=20.0, y=-4.0, height=9.0),), size=(6, 6))
    second = only(points=(point(x=20.04, y=-4.03, height=9.1, intensity=1.01),), size=(6, 6))
    assert first.key() == second.key()

    def contributions_of(lights: SpriteSpaceLights) -> LightContributions:
        return lit(
            albedo=albedo,
            normals=normals,
            materials=materials,
            lights=lights,
            model_and_parameters=(DEFAULT_LIGHT_MODEL, LightingParameters()),
        )

    first_lit, second_lit = contributions_of(first), contributions_of(second)
    assert first_lit.total.tobytes() == second_lit.total.tobytes()
    assert first_lit.fingerprint == second_lit.fingerprint


def test_moving_within_a_band_changes_nothing_and_across_one_changes_the_result() -> None:
    """A light nudged within its distance band lights alike; past the band's edge it does not."""
    albedo = flat_albedo(rows=1, columns=1)

    def total_at(distance: float) -> bytes:
        lights = only(points=(point(x=0.5 + distance, y=0.5, height=2.0),))
        return lit(
            albedo=albedo, normals=uniform_normals(rows=1, columns=1), lights=lights
        ).total.tobytes()

    # Band 12 (around 8 pixels) runs from 2 ** 2.875 (7.34) to 2 ** 3.125 (8.72)
    assert total_at(distance=7.5) == total_at(distance=8.5)
    assert total_at(distance=8.5) != total_at(distance=8.8)


def test_lambert_refuses_toon_parameters() -> None:
    """A model takes exactly its own parameter model, not a subclass of it."""
    with pytest.raises(TypeError, match='model takes LightingParameters, not ToonParameters'):
        lit(
            albedo=flat_albedo(rows=1, columns=1),
            normals=uniform_normals(rows=1, columns=1),
            lights=only(),
            model_and_parameters=('lambert', ToonParameters()),
        )
