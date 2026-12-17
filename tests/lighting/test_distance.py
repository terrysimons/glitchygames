"""Tests for the exact Euclidean distance transform."""

from __future__ import annotations

import math

import numpy as np
import pytest

from glitchygames.lighting.distance import euclidean_distance_transform
from glitchygames.testing import regressed_seeds

# Seeds kept as regression vectors; the 'random' case draws a new seed on every run
SAVED_SEEDS = (0, 1, 2, 3, 4, 5, 6, 7)


def brute_force_distances(*, inside: np.ndarray) -> np.ndarray:
    """Find each inside pixel's distance to the nearest outside pixel by checking them all.

    The image border counts as outside: the mask is ringed by a row and column of outside pixels.

    Returns:
        np.ndarray: The distances, float64, zero on outside pixels.

    """
    height, width = inside.shape
    padded = np.zeros((height + 2, width + 2), dtype=bool)
    padded[1:-1, 1:-1] = inside
    outside_points = np.argwhere(~padded)
    distances = np.zeros((height, width), dtype=np.float64)
    for row, column in np.argwhere(inside):
        squared = ((outside_points - (row + 1, column + 1)) ** 2).sum(axis=1)
        distances[row, column] = math.sqrt(int(squared.min()))
    return distances


def test_a_single_inside_pixel_is_one_from_the_edge():
    """A lone inside pixel is at distance 1; every outside pixel is at 0."""
    inside = np.zeros((3, 3), dtype=bool)
    inside[1, 1] = True

    distances = euclidean_distance_transform(inside=inside)

    expected = np.zeros((3, 3))
    expected[1, 1] = 1.0
    np.testing.assert_array_equal(distances, expected)
    assert distances.dtype == np.float64


def test_the_center_of_a_square_matches_the_exact_distance():
    """The center of a full 9x9 square is 5 from the border, which counts as outside."""
    distances = euclidean_distance_transform(inside=np.ones((9, 9), dtype=bool))

    assert distances[4, 4] == 5.0
    assert distances[0, 0] == 1.0
    assert distances[1, 1] == 2.0


@pytest.mark.parametrize('seed', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
def test_distances_match_a_brute_force_reference(seed: int | str, request):
    """Random masks of several sizes and densities match the brute-force reference exactly."""
    actual_seed = regressed_seeds.resolve_seed(
        seed, node=request.node, saved_in='in SAVED_SEEDS (test_distance.py)', bits=32
    )
    generator = np.random.default_rng(actual_seed)
    for _ in range(6):
        height, width = (int(size) for size in generator.integers(1, 24, size=2))
        density = float(generator.uniform(0.3, 0.95))
        inside = generator.random((height, width)) < density

        distances = euclidean_distance_transform(inside=inside)

        np.testing.assert_array_equal(
            distances,
            brute_force_distances(inside=inside),
            err_msg=f'seed {actual_seed}, mask {height}x{width}',
        )


def test_an_empty_mask_is_all_zero():
    """A mask with no inside pixels (a fully transparent frame) is zero everywhere."""
    distances = euclidean_distance_transform(inside=np.zeros((5, 7), dtype=bool))

    np.testing.assert_array_equal(distances, np.zeros((5, 7)))
    assert np.isfinite(distances).all()


def test_a_zero_size_mask_gives_a_zero_size_result():
    """A mask with no pixels at all gives an empty float64 result of the same shape."""
    distances = euclidean_distance_transform(inside=np.zeros((0, 4), dtype=bool))

    assert distances.shape == (0, 4)
    assert distances.dtype == np.float64


def test_a_one_pixel_wide_strip_is_one_everywhere():
    """Every pixel of a one-pixel-wide strip touches the border, so all are at distance 1."""
    for shape in ((1, 9), (9, 1), (1, 1)):
        distances = euclidean_distance_transform(inside=np.ones(shape, dtype=bool))
        np.testing.assert_array_equal(distances, np.ones(shape))


def test_the_input_mask_is_left_alone():
    """The transform does not write into the caller's mask."""
    inside = np.ones((4, 4), dtype=bool)
    inside.flags.writeable = False

    euclidean_distance_transform(inside=inside)

    assert inside.all()


@pytest.mark.parametrize(
    ('mask', 'message'),
    [
        (np.ones((3, 3), dtype=np.uint8), 'bool'),
        (np.ones(3, dtype=bool), '2 dimensions'),
        (np.ones((2, 2, 2), dtype=bool), '2 dimensions'),
    ],
)
def test_a_mask_that_is_not_two_dimensional_bool_is_rejected(mask: np.ndarray, message: str):
    """Only a 2D bool mask is accepted."""
    with pytest.raises(ValueError, match=message):
        euclidean_distance_transform(inside=mask)
