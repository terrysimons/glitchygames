"""Tests for the normal map and the named normal strategies."""

from __future__ import annotations

import inspect

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.lighting.normals import (
    DEFAULT_NORMAL_STRATEGY,
    NORMAL_STRATEGIES,
    NormalMap,
    NormalParameters,
    compute_normals,
    flipped,
)
from glitchygames.lighting.shape import HeightField

FACES_VIEWER = np.array([0.0, 0.0, 1.0])


def height_field(*, heights: np.ndarray) -> HeightField:
    """Wrap heights in a height field.

    Returns:
        HeightField: The field.

    """
    return HeightField(height=heights.astype(np.float64))


def tilted_plane(*, slope_x: float, slope_y: float, size: int = 9) -> HeightField:
    """A plane rising slope_x per column and slope_y per row.

    Returns:
        HeightField: The plane.

    """
    rows, columns = np.mgrid[0:size, 0:size].astype(np.float64)
    return height_field(heights=slope_x * columns + slope_y * rows)


def normals_of(*, name: str, height: HeightField, parameters: pydantic.BaseModel) -> NormalMap:
    """Run a normal strategy with every pixel opaque.

    Returns:
        NormalMap: The normals.

    """
    return compute_normals(
        name=name,
        height=height,
        parameters=parameters,
        opaque=np.ones(height.height.shape, dtype=np.bool_),
    )


@pytest.mark.parametrize('name', ['central-differences', 'sobel'])
def test_a_rising_ramp_tilts_its_normals_toward_the_low_side(name: str) -> None:
    """Heights rising to the right lean the normals left (negative x), with no y lean."""
    normals = normals_of(
        name=name, height=tilted_plane(slope_x=1.0, slope_y=0.0), parameters=NormalParameters()
    ).normals
    interior = normals[2:-2, 2:-2]
    assert (interior[..., 0] < 0.0).all()
    assert np.allclose(interior[..., 1], 0.0)
    assert (interior[..., 2] > 0.0).all()


@pytest.mark.parametrize('name', ['central-differences', 'sobel'])
def test_a_ramp_down_the_rows_leans_the_normals_up_the_image(name: str) -> None:
    """Heights rising down the image lean the normals toward negative y."""
    normals = normals_of(
        name=name, height=tilted_plane(slope_x=0.0, slope_y=1.0), parameters=NormalParameters()
    ).normals
    assert (normals[2:-2, 2:-2, 1] < 0.0).all()


@pytest.mark.parametrize('name', ['central-differences', 'sobel'])
def test_flat_ground_faces_the_viewer(name: str) -> None:
    """Zero heights give (0, 0, 1) everywhere."""
    normals = normals_of(
        name=name, height=height_field(heights=np.zeros((4, 5))), parameters=NormalParameters()
    ).normals
    assert np.array_equal(normals, np.broadcast_to(FACES_VIEWER, (4, 5, 3)))


@pytest.mark.parametrize('name', ['central-differences', 'sobel'])
def test_normals_are_unit_length(name: str) -> None:
    """Every normal has length 1, on a lumpy field and with strength."""
    heights = np.random.default_rng(seed=7).uniform(0.0, 5.0, size=(12, 10))
    normals = normals_of(
        name=name,
        height=height_field(heights=heights),
        parameters=NormalParameters(strength=2.5),
    ).normals
    assert np.allclose(np.linalg.norm(normals, axis=2), 1.0)
    assert normals.dtype == np.float64


@pytest.mark.parametrize('name', ['central-differences', 'sobel'])
def test_strength_zero_faces_the_viewer(name: str) -> None:
    """Strength 0 removes the gradient entirely."""
    normals = normals_of(
        name=name,
        height=tilted_plane(slope_x=1.0, slope_y=2.0),
        parameters=NormalParameters(strength=0.0),
    ).normals
    assert np.array_equal(normals, np.broadcast_to(FACES_VIEWER, normals.shape))


def test_strength_steepens_the_lean() -> None:
    """A larger strength leans the same slope further."""
    plane = tilted_plane(slope_x=0.5, slope_y=0.0)
    gentle = normals_of(
        name='sobel', height=plane, parameters=NormalParameters(strength=1.0)
    ).normals
    steep = normals_of(
        name='sobel', height=plane, parameters=NormalParameters(strength=3.0)
    ).normals
    assert steep[4, 4, 0] < gentle[4, 4, 0] < 0.0


def test_central_difference_slope_is_exact_on_a_plane() -> None:
    """On a plane of slope 1 the interior normal is (-1, 0, 1) / sqrt(2)."""
    normals = normals_of(
        name='central-differences',
        height=tilted_plane(slope_x=1.0, slope_y=0.0),
        parameters=NormalParameters(),
    ).normals
    assert np.allclose(normals[4, 4], np.array([-1.0, 0.0, 1.0]) / np.sqrt(2.0))


def test_sobel_and_central_agree_on_a_plane() -> None:
    """Both methods give the same normal on a tilted plane's interior."""
    plane = tilted_plane(slope_x=0.75, slope_y=-0.4)
    central = normals_of(
        name='central-differences', height=plane, parameters=NormalParameters()
    ).normals
    sobel = normals_of(name='sobel', height=plane, parameters=NormalParameters()).normals
    assert np.allclose(central[2:-2, 2:-2], sobel[2:-2, 2:-2])


def test_the_methods_differ_on_a_spike() -> None:
    """Sobel smooths across rows; central differences do not (they are distinct methods)."""
    heights = np.zeros((7, 7))
    heights[3, 4] = 4.0
    spike = height_field(heights=heights)
    central = normals_of(
        name='central-differences', height=spike, parameters=NormalParameters()
    ).normals
    sobel = normals_of(name='sobel', height=spike, parameters=NormalParameters()).normals
    assert not np.allclose(central, sobel)
    assert np.array_equal(central[0, 0], FACES_VIEWER)


def test_the_opaque_mask_flattens_outside_pixels() -> None:
    """Pixels outside the sprite face the viewer even beside a slope."""
    heights = np.zeros((5, 5))
    heights[:, 2:] = np.arange(3.0)
    opaque = np.zeros((5, 5), dtype=np.bool_)
    opaque[:, 2:] = True
    normals = compute_normals(
        name='central-differences',
        height=height_field(heights=heights),
        parameters=NormalParameters(),
        opaque=opaque,
    ).normals
    assert np.array_equal(normals[:, :2], np.broadcast_to(FACES_VIEWER, (5, 2, 3)))
    assert (normals[:, 3, 0] < 0.0).all()


def test_the_opaque_mask_is_required() -> None:
    """The mask is a required keyword with no default, never silently slanted outside pixels.

    Read from the signature: a call leaving it out is a type error the checkers refuse, and a
    TypeError at run time.
    """
    opaque = inspect.signature(compute_normals).parameters['opaque']

    assert opaque.kind is inspect.Parameter.KEYWORD_ONLY
    assert opaque.default is inspect.Parameter.empty


def test_the_opaque_mask_must_match_the_height_field() -> None:
    """A mask of another size is refused."""
    with pytest.raises(ValueError, match='same height and width'):
        compute_normals(
            name='sobel',
            height=height_field(heights=np.zeros((3, 3))),
            parameters=NormalParameters(),
            opaque=np.ones((2, 3), dtype=np.bool_),
        )


def test_flipping_mirrors_and_negates_x() -> None:
    """A flipped map is the image mirrored with x negated; the original is kept."""
    original = normals_of(
        name='sobel', height=tilted_plane(slope_x=1.0, slope_y=0.5), parameters=NormalParameters()
    )
    before = original.normals.copy()
    result = flipped(normals=original)
    assert np.array_equal(original.normals, before)
    assert np.allclose(result.normals[:, :, 0], -before[:, ::-1, 0])
    assert np.allclose(result.normals[:, :, 1:], before[:, ::-1, 1:])
    assert np.allclose(np.linalg.norm(result.normals, axis=2), 1.0)
    assert np.array_equal(flipped(normals=result).normals, before)


def test_the_default_strategy_is_central_differences() -> None:
    """The default name is registered and is central-differences."""
    assert DEFAULT_NORMAL_STRATEGY == 'central-differences'
    assert NORMAL_STRATEGIES.get(name=DEFAULT_NORMAL_STRATEGY).name == 'central-differences'
    assert {strategy.name for strategy in NORMAL_STRATEGIES.strategies} == {
        'central-differences',
        'sobel',
    }


def test_a_strategy_refuses_another_strategy_s_parameters() -> None:
    """Parameters of another model are refused."""

    class Other(pydantic.BaseModel):
        pass

    with pytest.raises(TypeError, match='NormalParameters'):
        normals_of(name='sobel', height=height_field(heights=np.zeros((3, 3))), parameters=Other())


def test_parameters_reject_negative_strength_and_extras() -> None:
    """Strength is non-negative and unknown fields are refused."""
    with pytest.raises(pydantic.ValidationError):
        NormalParameters(strength=-1.0)
    with pytest.raises(pydantic.ValidationError):
        NormalParameters.model_validate({'unknown': 1.0})


def test_normal_map_validates_its_array() -> None:
    """Wrong dtype, rank, channel count and non-unit or non-finite normals are refused."""
    good = np.broadcast_to(FACES_VIEWER, (2, 2, 3)).copy()
    with pytest.raises(ValueError, match='float64'):
        NormalMap(normals=good.astype(np.float32))
    with pytest.raises(ValueError, match='3 dimensions'):
        NormalMap(normals=good[0])
    with pytest.raises(ValueError, match='3 channels'):
        NormalMap(normals=np.zeros((2, 2, 2)))
    with pytest.raises(ValueError, match='unit length'):
        NormalMap(normals=good * 2.0)
    bad = good.copy()
    bad[0, 0, 0] = np.nan
    with pytest.raises(ValueError, match='unit length'):
        NormalMap(normals=bad)


def test_normal_map_is_read_only_and_fingerprinted() -> None:
    """The array is a read-only copy; equal contents share a fingerprint, different ones do not."""
    source = np.broadcast_to(FACES_VIEWER, (2, 2, 3)).copy()
    first = NormalMap(normals=source)
    source[0, 0] = [1.0, 0.0, 0.0]
    assert np.array_equal(first.normals[0, 0], FACES_VIEWER)
    assert not first.normals.flags.writeable
    second = NormalMap(normals=np.broadcast_to(FACES_VIEWER, (2, 2, 3)).copy())
    assert first.fingerprint == second.fingerprint
    assert NormalMap(normals=source).fingerprint != first.fingerprint


def test_as_surface_encodes_normals_as_rgb() -> None:
    """(0, 0, 1) is (128, 128, 255) and (-1, 0, 0) is (0, 128, 128)-ish: (n + 1) / 2 * 255."""
    normals = np.broadcast_to(FACES_VIEWER, (2, 3, 3)).copy()
    normals[0, 0] = [-1.0, 0.0, 0.0]
    surface = NormalMap(normals=normals).as_surface()
    assert surface.get_size() == (3, 2)
    assert tuple(surface.get_at((0, 0))) == (0, 128, 128, 255)
    assert tuple(surface.get_at((2, 1))) == (128, 128, 255, 255)
    assert isinstance(surface, pygame.Surface)


def test_a_flat_map_and_its_flip_have_equal_fingerprints() -> None:
    """Flipping flat normals negates zeros; equal values must still hash equal."""
    flat_map = normals_of(
        name='central-differences',
        height=height_field(heights=np.zeros((3, 3))),
        parameters=NormalParameters(),
    )
    mirrored = flipped(normals=flat_map)
    assert np.array_equal(flat_map.normals, mirrored.normals)
    assert flat_map.fingerprint == mirrored.fingerprint


@pytest.mark.parametrize('name', ['central-differences', 'sobel'])
def test_strength_zero_normals_hold_no_negative_zeros(name: str) -> None:
    """Strength 0 multiplies gradients by zero; the results must not carry a sign."""
    normals = normals_of(
        name=name,
        height=tilted_plane(slope_x=1.0, slope_y=2.0),
        parameters=NormalParameters(strength=0.0),
    ).normals
    assert not np.signbit(normals[normals == 0.0]).any()


def test_the_opaque_mask_must_be_bool() -> None:
    """A mask of another dtype is refused, as AlbedoMap.opaque refuses it."""
    with pytest.raises(ValueError, match='bool'):
        compute_normals(
            name='sobel',
            height=height_field(heights=np.zeros((3, 3))),
            parameters=NormalParameters(),
            opaque=np.ones((3, 3), dtype=np.uint8),
        )
