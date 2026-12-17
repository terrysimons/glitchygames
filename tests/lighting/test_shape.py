"""Tests for the height field and the named shape strategies."""

from __future__ import annotations

import math

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.lighting.maps import AlbedoMap
from glitchygames.lighting.regions import label_regions
from glitchygames.lighting.shape import (
    DEFAULT_SHAPE_STRATEGY,
    SHAPE_STRATEGIES,
    CylinderParameters,
    DistanceBevelParameters,
    DomeParameters,
    FlatParameters,
    HeightField,
    RegionStepsParameters,
    compute_shape,
    region_edge_distance,
)
from glitchygames.testing import regressed_seeds

# Linear colors by index; -1 in a grid is a transparent pixel.
PALETTE = (
    (0.8, 0.1, 0.1),
    (0.1, 0.8, 0.1),
    (0.1, 0.1, 0.8),
    (0.5, 0.5, 0.5),
)


def albedo_from_grid(grid: np.ndarray) -> AlbedoMap:
    """Build an albedo from a grid of palette indices, -1 transparent.

    Returns:
        AlbedoMap: The albedo.

    """
    opaque = grid >= 0
    color = np.zeros((*grid.shape, 3), dtype=np.float64)
    color[opaque] = np.array(PALETTE, dtype=np.float64)[grid[opaque]]
    alpha = np.where(opaque, 255, 0).astype(np.uint8)
    return AlbedoMap(color=color, alpha=alpha, opaque=opaque)


def shape_of(*, grid: np.ndarray, name: str, parameters: pydantic.BaseModel) -> HeightField:
    """Run one shape strategy on a grid.

    Returns:
        HeightField: The strategy's height field.

    """
    albedo = albedo_from_grid(grid)
    return compute_shape(
        name=name, albedo=albedo, regions=label_regions(albedo=albedo), parameters=parameters
    )


def solid(height: int, width: int, *, index: int = 0, border: int = 0) -> np.ndarray:
    """A solid rectangle of one color, ringed by `border` transparent pixels.

    Returns:
        np.ndarray: The grid.

    """
    grid = np.full((height + 2 * border, width + 2 * border), -1, dtype=np.int64)
    grid[border : border + height, border : border + width] = index
    return grid


# Seeds kept as regression vectors; the 'random' case draws a new seed on every run
SAVED_SEEDS = (0, 1, 2, 3)


def brute_force_region_edge_distance(*, labels: np.ndarray) -> np.ndarray:
    """Find each sprite pixel's distance to the nearest pixel of another label, checking them all.

    The frame is ringed by outside pixels (label -1), so the border counts as another region.

    Returns:
        np.ndarray: The distances, float64, zero outside the sprite.

    """
    height, width = labels.shape
    padded = np.full((height + 2, width + 2), -1, dtype=np.int64)
    padded[1:-1, 1:-1] = labels
    distances = np.zeros((height, width), dtype=np.float64)
    for row, column in np.argwhere(labels >= 0):
        others = np.argwhere(padded != labels[row, column])
        squared = ((others - (row + 1, column + 1)) ** 2).sum(axis=1)
        distances[row, column] = math.sqrt(int(squared.min()))
    return distances


SHAPES_WITH_FLATNESS = (
    ('distance-bevel', DistanceBevelParameters),
    ('dome', DomeParameters),
    ('cylinder', CylinderParameters),
)
EVERY_SHAPE = (
    ('distance-bevel', DistanceBevelParameters()),
    ('dome', DomeParameters()),
    ('cylinder', CylinderParameters()),
    ('cylinder', CylinderParameters(axis='horizontal')),
    ('flat', FlatParameters()),
    ('region-steps', RegionStepsParameters()),
)


def test_the_registry_lists_the_five_shapes_with_the_bevel_first():
    """The five shapes are registered, distance-bevel first and the default."""
    assert SHAPE_STRATEGIES.names() == (
        'distance-bevel',
        'dome',
        'cylinder',
        'flat',
        'region-steps',
    )
    assert DEFAULT_SHAPE_STRATEGY == 'distance-bevel'
    assert SHAPE_STRATEGIES.get(name='dome').parameters is DomeParameters


def test_the_parameter_defaults_are_the_plan_values():
    """Each parameter model's defaults are the values the plan names."""
    bevel = DistanceBevelParameters()
    assert (bevel.bevel_width, bevel.region_edge_weight) == (3.0, 0.35)
    assert (bevel.smoothing_passes, bevel.flatness) == (1, 0.0)
    assert DomeParameters().flatness == 0.0
    assert (CylinderParameters().axis, CylinderParameters().flatness) == ('vertical', 0.0)
    assert RegionStepsParameters().step_height == 1.0
    assert FlatParameters().model_dump() == {}


def test_the_bevel_rises_inward_and_is_capped_at_its_width():
    """A large solid square: the interior is higher than the rim and never above bevel_width."""
    parameters = DistanceBevelParameters()
    height = shape_of(grid=solid(15, 15, border=1), name='distance-bevel', parameters=parameters)

    assert height.height[8, 8] > height.height[1, 8]
    assert height.height[8, 8] > height.height[2, 8] > height.height[1, 8]
    assert height.height.max() <= parameters.bevel_width
    assert height.height[8, 8] == pytest.approx(parameters.bevel_width)


def test_the_bevel_dips_at_region_edges():
    """With region_edge_weight above 0, the seam between two colors sits lower than either side."""
    grid = solid(15, 21)
    grid[:, 10] = 1
    parameters = DistanceBevelParameters(smoothing_passes=0)

    height = shape_of(grid=grid, name='distance-bevel', parameters=parameters)
    without_regions = shape_of(
        grid=grid,
        name='distance-bevel',
        parameters=DistanceBevelParameters(smoothing_passes=0, region_edge_weight=0.0),
    )

    assert height.height[7, 10] < height.height[7, 5]
    assert without_regions.height[7, 10] == without_regions.height[7, 9]


def test_bevel_smoothing_averages_only_over_the_sprite():
    """A smoothing pass keeps the outside at zero and leaves a constant sprite constant."""
    grid = solid(1, 6, border=2)

    height = shape_of(
        grid=grid,
        name='distance-bevel',
        parameters=DistanceBevelParameters(smoothing_passes=3),
    )

    assert (height.height[grid < 0] == 0).all()
    np.testing.assert_array_equal(height.height[grid >= 0], np.ones(6))


def test_the_dome_is_highest_at_the_center():
    """A dome over a square peaks at its center and falls toward its edges."""
    height = shape_of(grid=solid(9, 9, border=2), name='dome', parameters=DomeParameters())

    center = height.height[6, 6]
    assert center == height.height.max()
    assert center > height.height[6, 3] > 0
    assert center == pytest.approx(4.5)


def test_the_dome_follows_the_sprites_bounding_ellipse():
    """The dome spans the opaque pixels' bounding box, wherever the sprite sits in the frame."""
    grid = np.full((12, 12), -1, dtype=np.int64)
    grid[2:7, 4:11] = 0

    height = shape_of(grid=grid, name='dome', parameters=DomeParameters())

    peak = np.unravel_index(np.argmax(height.height), height.height.shape)
    assert peak == (4, 7)
    assert (height.height[grid < 0] == 0).all()


@pytest.mark.parametrize(('axis', 'along'), [('vertical', 0), ('horizontal', 1)])
def test_the_cylinder_is_constant_along_its_axis(axis: str, along: int):
    """A cylinder's height does not change along its axis and does change across it."""
    height = shape_of(
        grid=solid(7, 9),
        name='cylinder',
        parameters=CylinderParameters.model_validate({'axis': axis}),
    ).height

    spread_along = np.ptp(height, axis=along)
    spread_across = np.ptp(height, axis=1 - along)
    np.testing.assert_array_equal(spread_along, np.zeros_like(spread_along))
    assert (spread_across > 0).all()


def test_flat_is_zero_everywhere():
    """The flat shape is zero at every pixel, so every normal faces the viewer."""
    height = shape_of(grid=solid(5, 4, border=1), name='flat', parameters=FlatParameters())

    np.testing.assert_array_equal(height.height, np.zeros((7, 6)))


def test_region_steps_depend_only_on_a_pixels_own_region():
    """Changing the regions around one region leaves that region's heights unchanged."""
    first = solid(9, 9, index=1)
    first[2:7, 2:7] = 0
    second = solid(9, 9, index=2)
    second[2:7, 2:7] = 0
    second[0:2, :] = 3
    second[8, 8] = -1

    first_height = shape_of(grid=first, name='region-steps', parameters=RegionStepsParameters())
    second_height = shape_of(grid=second, name='region-steps', parameters=RegionStepsParameters())

    inner = first == 0
    np.testing.assert_array_equal(first_height.height[inner], second_height.height[inner])
    assert first_height.height[4, 4] > first_height.height[2, 2]


def test_region_edge_distance_is_exact_when_a_region_wraps_around_another():
    """A ring region's distances ignore the region inside its bounding box."""
    grid = solid(9, 9)
    grid[3:6, 3:6] = 1
    albedo = albedo_from_grid(grid)

    distances = region_edge_distance(regions=label_regions(albedo=albedo))

    ring = grid == 0
    np.testing.assert_array_equal(
        distances[ring], brute_force_region_edge_distance(labels=np.where(ring, 0, 1))[ring]
    )
    assert distances[4, 1] == 2.0


@pytest.mark.parametrize('seed', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
def test_region_edge_distance_matches_a_brute_force_reference(seed: int | str, request):
    """Random blocky sprites match the brute-force distance to another region exactly."""
    actual_seed = regressed_seeds.resolve_seed(
        seed, node=request.node, saved_in='in SAVED_SEEDS (test_shape.py)', bits=32
    )
    generator = np.random.default_rng(actual_seed)
    for _ in range(4):
        blocks = generator.integers(-1, len(PALETTE), size=(5, 6))
        grid = np.kron(blocks, np.ones((3, 3), dtype=np.int64))
        regions = label_regions(albedo=albedo_from_grid(grid))

        np.testing.assert_array_equal(
            region_edge_distance(regions=regions),
            brute_force_region_edge_distance(labels=regions.labels.astype(np.int64)),
            err_msg=f'seed {actual_seed}',
        )


def diagonal_stripes(*, size: int, stripe_width: int) -> np.ndarray:
    """A square of diagonal stripes cycling through the palette.

    Returns:
        np.ndarray: The grid.

    """
    rows, columns = np.indices((size, size))
    return ((rows + columns) // stripe_width) % len(PALETTE)


def random_blocks(*, size: int, block: int, seed: int) -> np.ndarray:
    """A square of random palette blocks of one block size.

    Returns:
        np.ndarray: The grid.

    """
    blocks = np.random.default_rng(seed).integers(0, len(PALETTE), size=(size // block + 1,) * 2)
    return np.kron(blocks, np.ones((block, block), dtype=np.int64))[:size, :size]


@pytest.mark.parametrize(
    'grid',
    [
        pytest.param(diagonal_stripes(size=40, stripe_width=4), id='diagonal-stripes'),
        pytest.param(random_blocks(size=40, block=3, seed=0), id='3x3-blocks'),
    ],
)
def test_region_edge_distance_is_exact_on_stripes_and_small_blocks(grid: np.ndarray):
    """Diagonal stripes (wide bounding boxes) and many 3x3 blocks match the brute force exactly."""
    regions = label_regions(albedo=albedo_from_grid(grid))

    np.testing.assert_array_equal(
        region_edge_distance(regions=regions),
        brute_force_region_edge_distance(labels=regions.labels.astype(np.int64)),
    )


def test_touching_regions_whose_colors_round_alike_stay_apart():
    """Two touching regions whose linear colors round to one sRGB byte get exact distances.

    Grouping must follow labels: the regions' rounded sRGB colors are equal here.
    """
    color = np.full((6, 8, 3), 0.5, dtype=np.float64)
    color[:, 4:] += 1e-9
    opaque = np.ones((6, 8), dtype=bool)
    albedo = AlbedoMap(color=color, alpha=np.full((6, 8), 255, dtype=np.uint8), opaque=opaque)
    regions = label_regions(albedo=albedo)

    assert len(regions.areas) == 2
    assert regions.colors[0] == regions.colors[1]
    np.testing.assert_array_equal(
        region_edge_distance(regions=regions),
        brute_force_region_edge_distance(labels=regions.labels.astype(np.int64)),
    )


def test_region_steps_scale_with_the_step_height():
    """Doubling step_height doubles every height; each plate's top is step_height."""
    grid = solid(9, 9)

    single = shape_of(grid=grid, name='region-steps', parameters=RegionStepsParameters())
    double = shape_of(
        grid=grid, name='region-steps', parameters=RegionStepsParameters(step_height=2.0)
    )

    np.testing.assert_allclose(double.height, 2.0 * single.height)
    assert single.height.max() == pytest.approx(1.0)
    # The rim is three pixels wide: the edge pixel stands at a third, the next at two thirds.
    assert single.height[0, 4] == pytest.approx(1.0 / 3.0)
    assert single.height[1, 4] == pytest.approx(2.0 / 3.0)


@pytest.mark.parametrize(('name', 'parameters_model'), SHAPES_WITH_FLATNESS)
def test_flatness_one_is_flat(name: str, parameters_model: type[pydantic.BaseModel]):
    """Flatness 1 makes every shape that has it flat."""
    parameters = parameters_model.model_validate({'flatness': 1.0})

    height = shape_of(grid=solid(9, 7, border=1), name=name, parameters=parameters)

    np.testing.assert_array_equal(height.height, np.zeros((11, 9)))


@pytest.mark.parametrize(('name', 'parameters_model'), SHAPES_WITH_FLATNESS)
def test_half_flatness_halves_the_height(name: str, parameters_model: type[pydantic.BaseModel]):
    """Flatness scales the height by (1 - flatness)."""
    full = shape_of(grid=solid(9, 7), name=name, parameters=parameters_model())
    half = shape_of(
        grid=solid(9, 7), name=name, parameters=parameters_model.model_validate({'flatness': 0.5})
    )

    np.testing.assert_allclose(half.height, 0.5 * full.height)


@pytest.mark.parametrize(('name', 'parameters'), EVERY_SHAPE)
def test_a_one_pixel_sprite_has_a_defined_height(name: str, parameters: pydantic.BaseModel):
    """A 1x1 sprite gets a finite, non-negative height under every shape."""
    for grid in (solid(1, 1), solid(1, 1, border=2)):
        height = shape_of(grid=grid, name=name, parameters=parameters).height

        assert np.isfinite(height).all()
        assert (height >= 0).all()
        assert height.shape == grid.shape


def curves_along_a_strip(*, name: str, parameters: pydantic.BaseModel, vertical: bool) -> bool:
    """Say whether a shape curves along the length of a one-pixel-wide strip.

    Returns:
        bool: True for the dome, and for a cylinder lying across the strip.

    """
    if name == 'dome':
        return True
    if isinstance(parameters, CylinderParameters):
        return (parameters.axis == 'vertical') != vertical
    return False


@pytest.mark.parametrize(('name', 'parameters'), EVERY_SHAPE)
def test_a_one_pixel_wide_sprite_has_a_defined_height(name: str, parameters: pydantic.BaseModel):
    """A one-pixel-wide sprite gets a finite height, constant along it unless the shape curves."""
    for grid, vertical in ((solid(7, 1, border=1), True), (solid(1, 7, border=1), False)):
        height = shape_of(grid=grid, name=name, parameters=parameters).height

        assert np.isfinite(height).all()
        if not curves_along_a_strip(name=name, parameters=parameters, vertical=vertical):
            assert np.ptp(height[grid >= 0]) == 0


@pytest.mark.parametrize(('name', 'parameters'), EVERY_SHAPE)
def test_a_fully_transparent_frame_is_flat(name: str, parameters: pydantic.BaseModel):
    """No opaque pixels: every shape returns zero everywhere, with no division by zero."""
    with np.errstate(all='raise'):
        height = shape_of(grid=np.full((4, 5), -1), name=name, parameters=parameters)

    np.testing.assert_array_equal(height.height, np.zeros((4, 5)))


@pytest.mark.parametrize(('name', 'parameters'), EVERY_SHAPE)
def test_every_shape_is_zero_outside_the_sprite(name: str, parameters: pydantic.BaseModel):
    """Transparent pixels have height zero under every shape."""
    grid = solid(6, 5, border=2)
    grid[4, 4] = -1

    height = shape_of(grid=grid, name=name, parameters=parameters)

    assert (height.height[grid < 0] == 0).all()


def test_a_strategy_given_the_wrong_parameters_says_which_it_needs():
    """Passing another strategy's parameter model raises TypeError naming the right one."""
    with pytest.raises(TypeError, match='DomeParameters'):
        shape_of(grid=solid(3, 3), name='dome', parameters=FlatParameters())


def test_albedo_and_regions_of_different_sizes_are_rejected():
    """The albedo and region map must describe the same frame."""
    albedo = albedo_from_grid(solid(3, 3))
    regions = label_regions(albedo=albedo_from_grid(solid(3, 4)))

    with pytest.raises(ValueError, match='same height and width'):
        compute_shape(name='flat', albedo=albedo, regions=regions, parameters=FlatParameters())


def test_a_region_map_from_another_frame_is_rejected():
    """Regions whose sprite pixels differ from the albedo's opaque pixels are refused."""
    albedo = albedo_from_grid(solid(3, 3))
    other_frame = np.array([[0, 0, -1], [0, 0, 0], [0, 0, 0]])
    regions = label_regions(albedo=albedo_from_grid(other_frame))

    with pytest.raises(ValueError, match='opaque'):
        compute_shape(name='flat', albedo=albedo, regions=regions, parameters=FlatParameters())


@pytest.mark.parametrize(
    ('model', 'values'),
    [
        (DistanceBevelParameters, {'bevel_width': 0.0}),
        (DistanceBevelParameters, {'region_edge_weight': 1.5}),
        (DistanceBevelParameters, {'smoothing_passes': -1}),
        (DistanceBevelParameters, {'flatness': -0.1}),
        (DomeParameters, {'flatness': 2.0}),
        (CylinderParameters, {'axis': 'diagonal'}),
        (RegionStepsParameters, {'step_height': -1.0}),
        (FlatParameters, {'anything': 1}),
    ],
)
def test_parameters_out_of_range_are_refused(model: type[pydantic.BaseModel], values: dict):
    """Each parameter model refuses values outside its range and unknown fields."""
    with pytest.raises(pydantic.ValidationError):
        model.model_validate(values)


def test_the_height_field_is_read_only_float64_and_finite():
    """A height field keeps a read-only float64 copy and refuses non-finite heights."""
    source = np.ones((2, 2))
    field = HeightField(height=source)

    source[0, 0] = 9.0
    assert field.height[0, 0] == 1.0
    with pytest.raises(ValueError, match='read-only'):
        field.height[...] = 0
    with pytest.raises(pydantic.ValidationError, match='float64'):
        HeightField(height=np.ones((2, 2), dtype=np.float32))
    with pytest.raises(pydantic.ValidationError, match='finite'):
        HeightField(height=np.array([[np.nan]]))


def test_the_height_fingerprint_follows_content():
    """Equal heights give equal fingerprints; different heights differ."""
    first = HeightField(height=np.ones((2, 2)))
    same = HeightField(height=np.ones((2, 2)))
    other = HeightField(height=np.zeros((2, 2)))

    assert first.fingerprint == same.fingerprint != other.fingerprint


def test_the_height_picture_is_grays_normalized_to_the_maximum():
    """The tallest pixel draws white, zero draws black, half the maximum draws mid gray."""
    surface = HeightField(height=np.array([[0.0, 1.0, 2.0]])).as_surface()

    assert surface.get_size() == (3, 1)
    assert tuple(surface.get_at((0, 0))) == (0, 0, 0, 255)
    assert tuple(surface.get_at((1, 0))) == (128, 128, 128, 255)
    assert tuple(surface.get_at((2, 0))) == (255, 255, 255, 255)
    assert isinstance(surface, pygame.Surface)


def test_an_all_zero_height_picture_is_black():
    """A flat field (maximum zero) draws black without dividing by zero."""
    with np.errstate(all='raise'):
        surface = HeightField(height=np.zeros((2, 2))).as_surface()

    assert tuple(surface.get_at((1, 1))) == (0, 0, 0, 255)


def test_shapes_are_deterministic():
    """The same input gives byte-identical heights twice."""
    grid = solid(11, 8, border=1)
    grid[3:6, 2:5] = 1

    first = shape_of(grid=grid, name='distance-bevel', parameters=DistanceBevelParameters())
    second = shape_of(grid=grid, name='distance-bevel', parameters=DistanceBevelParameters())

    assert first.height.tobytes() == second.height.tobytes()
