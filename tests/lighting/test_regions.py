"""Tests for albedo, color regions and the read-only stage maps."""

from __future__ import annotations

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.lighting.color import linear_to_srgb, srgb_to_linear
from glitchygames.lighting.maps import AlbedoMap, albedo_from_surface
from glitchygames.lighting.normals import NormalMap
from glitchygames.lighting.regions import RegionMap, label_regions
from glitchygames.lighting.shape import HeightField

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
MAGENTA = (255, 0, 255)


def surface_from_rows(rows: list[list[tuple[int, int, int, int]]]) -> pygame.Surface:
    """Build a per-pixel-alpha surface from rows of RGBA tuples.

    Returns:
        pygame.Surface: The surface.

    """
    surface = pygame.Surface((len(rows[0]), len(rows)), pygame.SRCALPHA, 32)
    for y, row in enumerate(rows):
        for x, pixel in enumerate(row):
            surface.set_at((x, y), pixel)
    return surface


def opaque(color: tuple[int, int, int]) -> tuple[int, int, int, int]:
    """Return a color with full alpha.

    Returns:
        tuple[int, int, int, int]: RGBA.

    """
    return (*color, 255)


def test_two_touching_colors_are_two_regions():
    """Two touching colors make two regions."""
    surface = surface_from_rows([[opaque(RED), opaque(GREEN)]])

    regions = label_regions(albedo=albedo_from_surface(surface=surface))

    assert regions.labels.tolist() == [[0, 1]]
    assert regions.colors == (RED, GREEN)
    assert regions.areas == (1, 1)


def test_one_color_split_by_another_is_two_regions():
    """Same color separated by another, and touching only diagonally, is two regions."""
    red, green = opaque(RED), opaque(GREEN)
    surface = surface_from_rows([[red, green], [green, red]])

    regions = label_regions(albedo=albedo_from_surface(surface=surface))

    assert regions.labels.tolist() == [[0, 1], [2, 3]]
    assert regions.colors == (RED, GREEN, GREEN, RED)


def test_a_region_spans_rows_and_columns():
    """A connected run of one color is a single region with its area."""
    red, green = opaque(RED), opaque(GREEN)
    surface = surface_from_rows([[red, red, green], [green, red, green]])

    regions = label_regions(albedo=albedo_from_surface(surface=surface))

    assert regions.labels.tolist() == [[0, 0, 1], [2, 0, 1]]
    assert regions.areas == (3, 2, 1)


def test_labels_follow_row_major_first_pixels():
    """Labels are numbered by each region's first pixel in row-major order."""
    blue, red = opaque(BLUE), opaque(RED)
    surface = surface_from_rows([[blue, red, blue], [blue, red, blue]])

    regions = label_regions(albedo=albedo_from_surface(surface=surface))

    assert regions.labels.tolist() == [[0, 1, 2], [0, 1, 2]]
    assert regions.colors[0] == BLUE


def test_the_key_and_alpha_zero_are_outside():
    """Alpha zero and colorkey pixels get label -1 and are not opaque."""
    surface = surface_from_rows([[opaque(RED), (9, 9, 9, 0)]])
    keyed = pygame.Surface((2, 1))
    keyed.fill(MAGENTA)
    keyed.set_at((0, 0), RED)
    keyed.set_colorkey(MAGENTA)

    for source in (surface, keyed):
        albedo = albedo_from_surface(surface=source)
        regions = label_regions(albedo=albedo)
        assert regions.labels.tolist() == [[0, -1]]
        assert albedo.opaque.tolist() == [[True, False]]
        assert albedo.alpha.tolist() == [[255, 0]]
        assert regions.areas == (1,)


def test_albedo_round_trips_through_as_surface():
    """An opaque frame's as_surface equals the input pixels."""
    pixels = [[opaque((12, 200, 77)), opaque((255, 255, 255))], [opaque((0, 0, 0)), opaque(RED)]]
    surface = surface_from_rows(pixels)

    rebuilt = albedo_from_surface(surface=surface).as_surface()

    assert rebuilt.get_size() == surface.get_size()
    for y, row in enumerate(pixels):
        for x, pixel in enumerate(row):
            assert tuple(rebuilt.get_at((x, y))) == pixel


def test_albedo_color_is_linear_and_shaped_height_width():
    """Albedo color is (H, W, 3) float64 linear light."""
    albedo = albedo_from_surface(surface=surface_from_rows([[opaque((128, 128, 128))] * 3] * 2))

    assert albedo.color.shape == (2, 3, 3)
    assert albedo.color.dtype == np.float64
    assert albedo.color[0, 0, 0] == pytest.approx(0.2158605, abs=1e-6)


def test_srgb_curve_round_trips_and_has_known_points():
    """The sRGB curve inverts itself and matches known values on both branches."""
    values = np.linspace(0.0, 1.0, 101)

    assert linear_to_srgb(values=srgb_to_linear(values=values)) == pytest.approx(values, abs=1e-9)
    assert srgb_to_linear(values=np.array([0.02, 1.0])) == pytest.approx([0.02 / 12.92, 1.0])


def test_srgb_round_trips_every_byte():
    """Every 8-bit channel value decodes and encodes back to itself once rounded."""
    codes = np.arange(256, dtype=np.float64)

    encoded = linear_to_srgb(values=srgb_to_linear(values=codes / 255.0)) * 255.0

    assert np.array_equal(np.rint(encoded), codes)


def test_maps_are_read_only():
    """Writing into a map's arrays raises ValueError, and the maps are frozen."""
    albedo = albedo_from_surface(surface=surface_from_rows([[opaque(RED)]]))
    regions = label_regions(albedo=albedo)

    for array in (albedo.color, albedo.alpha, albedo.opaque, regions.labels):
        with pytest.raises(ValueError, match='read-only'):
            array[...] = 0
    with pytest.raises(ValueError, match='frozen'):
        albedo.alpha = albedo.alpha


def test_fingerprints_follow_content():
    """Equal content gives equal fingerprints; different content differs."""
    first = albedo_from_surface(surface=surface_from_rows([[opaque(RED)]]))
    same = albedo_from_surface(surface=surface_from_rows([[opaque(RED)]]))
    other = albedo_from_surface(surface=surface_from_rows([[opaque(GREEN)]]))

    assert first.fingerprint == same.fingerprint != other.fingerprint
    assert label_regions(albedo=first).fingerprint == label_regions(albedo=same).fingerprint
    assert label_regions(albedo=first).fingerprint


def test_region_picture_is_deterministic_false_color():
    """The region picture colors each label alike every time, with outside transparent."""
    surface = surface_from_rows([[opaque(RED), opaque(GREEN), (0, 0, 0, 0)]])
    regions = label_regions(albedo=albedo_from_surface(surface=surface))

    first, second = regions.as_surface(), regions.as_surface()

    assert pygame.image.tobytes(first, 'RGBA') == pygame.image.tobytes(second, 'RGBA')
    assert tuple(first.get_at((0, 0))) != tuple(first.get_at((1, 0)))
    assert first.get_at((2, 0)).a == 0
    assert first.get_at((0, 0)).a == 255


def test_a_large_block_is_one_region():
    """A 4x4 block of one color, ringed by another, is exactly two regions."""
    red, green = opaque(RED), opaque(GREEN)
    rows = [[green] * 6] + [[green, *[red] * 4, green] for _ in range(4)] + [[green] * 6]

    regions = label_regions(albedo=albedo_from_surface(surface=surface_from_rows(rows)))

    assert regions.areas == (6 + 8 + 6, 16)


def test_recoloring_keeps_the_labels_but_changes_the_region_fingerprint():
    """A recolored sprite with the same partition must not share a cache key."""
    original = label_regions(
        albedo=albedo_from_surface(surface=surface_from_rows([[opaque(RED), opaque(GREEN)]]))
    )
    recolored = label_regions(
        albedo=albedo_from_surface(surface=surface_from_rows([[opaque(RED), opaque(BLUE)]]))
    )

    assert original.labels.tolist() == recolored.labels.tolist()
    assert original.fingerprint != recolored.fingerprint


def test_areas_change_the_region_fingerprint():
    """The fingerprint covers areas as well as labels and colors."""
    regions = label_regions(
        albedo=albedo_from_surface(surface=surface_from_rows([[opaque(RED), opaque(GREEN)]]))
    )

    assert regions.model_copy(update={'areas': (2, 1)}).fingerprint != regions.fingerprint


@pytest.fixture(params=['alpha_zero', 'colorkey'])
def fully_transparent_surface(request: pytest.FixtureRequest) -> pygame.Surface:
    """Build an all-alpha-zero frame and an all-colorkey frame, 3 wide and 2 high.

    Returns:
        pygame.Surface: One of the two frames.

    """
    if request.param == 'alpha_zero':
        return surface_from_rows([[(1, 2, 3, 0)] * 3] * 2)
    keyed = pygame.Surface((3, 2))
    keyed.fill(MAGENTA)
    keyed.set_colorkey(MAGENTA)
    return keyed


def test_a_fully_transparent_frame_has_no_regions(fully_transparent_surface):
    """Nothing opaque means no regions, and every map still renders."""
    albedo = albedo_from_surface(surface=fully_transparent_surface)
    regions = label_regions(albedo=albedo)

    assert not albedo.opaque.any()
    assert (regions.labels == -1).all()
    assert regions.labels.shape == (2, 3)
    assert regions.areas == ()
    assert regions.colors == ()
    assert albedo.as_surface().get_size() == (3, 2)
    picture = regions.as_surface()
    assert picture.get_size() == (3, 2)
    assert picture.get_at((0, 0)).a == 0


def test_partial_alpha_survives_albedo_and_as_surface():
    """A pixel with alpha 77 keeps its alpha and color exactly."""
    surface = surface_from_rows([[(12, 200, 77, 77), (0, 0, 0, 0)]])

    albedo = albedo_from_surface(surface=surface)
    rebuilt = albedo.as_surface()

    assert albedo.alpha.tolist() == [[77, 0]]
    assert albedo.opaque.tolist() == [[True, False]]
    assert tuple(rebuilt.get_at((0, 0))) == (12, 200, 77, 77)


def assert_partition_is_exact(*, surface: pygame.Surface) -> None:
    """Check labels partition exactly the opaque pixels and areas add up."""
    albedo = albedo_from_surface(surface=surface)
    regions = label_regions(albedo=albedo)
    labels = regions.labels

    assert ((labels >= 0) == albedo.opaque).all()
    assert sum(regions.areas) == int(albedo.opaque.sum())
    assert len(regions.colors) == len(regions.areas)
    for label, area in enumerate(regions.areas):
        assert int((labels == label).sum()) == area
    if len(regions.areas):
        assert sorted(set(labels[albedo.opaque].tolist())) == list(range(len(regions.areas)))
        first_pixels = [
            int(np.argmax(labels.ravel() == label)) for label in range(len(regions.areas))
        ]
        assert first_pixels == sorted(first_pixels)


def test_labels_partition_exactly_the_opaque_pixels():
    """Labels cover exactly the opaque pixels, for a U shape and random frames."""
    red, green, clear = opaque(RED), opaque(GREEN), (0, 0, 0, 0)
    # The U's first pixel (top-left arm) is joined to the right arm only through the bottom row.
    u_shape = [
        [red, green, red],
        [red, green, red],
        [red, red, red],
        [clear, clear, clear],
    ]
    assert_partition_is_exact(surface=surface_from_rows(u_shape))
    assert label_regions(
        albedo=albedo_from_surface(surface=surface_from_rows(u_shape))
    ).labels.tolist() == [[0, 1, 0], [0, 1, 0], [0, 0, 0], [-1, -1, -1]]

    generator = np.random.default_rng(0)
    palette = [opaque(RED), opaque(GREEN), (0, 0, 0, 0)]
    for _ in range(20):
        picks = generator.integers(0, 3, size=(6, 7))
        assert_partition_is_exact(
            surface=surface_from_rows([[palette[pick] for pick in row] for row in picks])
        )


def test_maps_copy_and_validate_their_arrays():
    """Maps hold copies of the caller's arrays and refuse wrong dtypes, ranks and shapes."""
    color = np.zeros((2, 2, 3))
    alpha = np.full((2, 2), 255, dtype=np.uint8)
    flags = np.ones((2, 2), dtype=bool)
    albedo = AlbedoMap(color=color, alpha=alpha, opaque=flags)

    assert color.flags.writeable
    assert alpha.flags.writeable
    color[0, 0, 0] = 1.0
    assert albedo.color[0, 0, 0] == 0.0

    labels = np.zeros((2, 2), dtype=np.int32)
    assert RegionMap(labels=labels, colors=((0, 0, 0),), areas=(4,)).labels is not labels

    bad_arguments = [
        {'color': color.astype(np.float32), 'alpha': alpha, 'opaque': flags},
        {'color': color, 'alpha': alpha.astype(np.int64), 'opaque': flags},
        {'color': color, 'alpha': alpha, 'opaque': flags.astype(np.uint8)},
        {'color': color[0], 'alpha': alpha, 'opaque': flags},
        {'color': np.zeros((2, 2, 4)), 'alpha': alpha, 'opaque': flags},
        {'color': color, 'alpha': alpha[:1], 'opaque': flags},
        {'color': [[0.0]], 'alpha': alpha, 'opaque': flags},
        {'color': color, 'alpha': alpha},
    ]
    for arguments in bad_arguments:
        with pytest.raises(pydantic.ValidationError):
            AlbedoMap.model_validate(arguments)
    with pytest.raises(pydantic.ValidationError):
        RegionMap(labels=labels.astype(np.int64), colors=(), areas=())
    with pytest.raises(pydantic.ValidationError):
        RegionMap.model_validate({'colors': (), 'areas': ()})


def test_a_copy_with_new_arrays_is_revalidated_refingerprinted_and_frozen():
    """model_copy(update=...) cannot carry a stale fingerprint or leave arrays writable."""
    regions = label_regions(
        albedo=albedo_from_surface(surface=surface_from_rows([[opaque(RED), opaque(GREEN)]]))
    )
    new_labels = np.array([[0, 0]], dtype=np.int32)

    changed = regions.model_copy(update={'labels': new_labels, 'colors': (RED,), 'areas': (2,)})

    assert changed.fingerprint != regions.fingerprint
    assert not changed.labels.flags.writeable
    assert new_labels.flags.writeable
    with pytest.raises(pydantic.ValidationError):
        regions.model_copy(update={'labels': new_labels.astype(np.int64)})
    albedo = albedo_from_surface(surface=surface_from_rows([[opaque(RED)]]))
    brighter = albedo.model_copy(update={'color': np.ones((1, 1, 3))}, deep=True)
    assert brighter.fingerprint != albedo.fingerprint
    assert not brighter.color.flags.writeable
    assert albedo.model_copy().fingerprint == albedo.fingerprint


def test_region_counts_must_match_the_labels():
    """Colors and areas must each have one entry per region (highest label plus one)."""
    labels = np.array([[0, 1, -1]], dtype=np.int32)

    RegionMap(labels=labels, colors=(RED, GREEN), areas=(1, 1))
    for colors, areas in [((RED,), (1, 1)), ((RED, GREEN), (1,)), ((RED, GREEN, BLUE), (1, 1, 1))]:
        with pytest.raises(pydantic.ValidationError, match='regions'):
            RegionMap(labels=labels, colors=colors, areas=areas)


def _albedo_with_zero(*, zero: float) -> AlbedoMap:
    color = np.full((2, 2, 3), 0.5, dtype=np.float64)
    color[0, 0] = zero
    return AlbedoMap(
        color=color, alpha=np.full((2, 2), 255, dtype=np.uint8), opaque=np.ones((2, 2), dtype=bool)
    )


def _height_with_zero(*, zero: float) -> HeightField:
    height = np.full((2, 2), 1.0, dtype=np.float64)
    height[0, 0] = zero
    return HeightField(height=height)


def _normals_with_zero(*, zero: float) -> NormalMap:
    normals = np.zeros((2, 2, 3), dtype=np.float64)
    normals[..., 2] = 1.0
    normals[0, 0, 0] = zero
    return NormalMap(normals=normals)


@pytest.mark.parametrize(
    'build', [_albedo_with_zero, _height_with_zero, _normals_with_zero], ids=lambda f: f.__name__
)
def test_equal_float_values_give_equal_fingerprints_whatever_the_sign_of_zero(build):
    """Conservation: every float stage map hashes -0.0 and +0.0 alike, as they compare equal."""
    negative, positive = build(zero=-0.0), build(zero=0.0)
    assert negative.fingerprint == positive.fingerprint
