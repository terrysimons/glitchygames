"""Shape: a height field for a sprite, worked out from its silhouette and color regions.

Each shape is a named strategy in `SHAPE_STRATEGIES` with its own frozen parameter model. Heights
are in pixel units (a height of 3 is three pixels above the sprite's plane) and zero outside the
sprite, so the normal stage can turn their slopes into normals.

- `distance-bevel` (the default): the Zombies-style bevel (`art/shading.py`) made general. A pixel
  rises with its distance to the silhouette, capped at `bevel_width`, blended with its distance to
  its color region's edge, then smoothed.
- `dome`: a hemisphere over the sprite's bounding ellipse.
- `cylinder`: a half cylinder whose axis runs vertically or horizontally through the sprite.
- `flat`: zero everywhere, for signs, bricks and paper: every normal faces the viewer.
- `region-steps`: each color region a raised plate, beveled by its own edges only.

Measured 2026-11-23 on an Apple-silicon Mac (Python 3.15.1, numpy 2.5.5, median of 5-20 runs),
`distance-bevel` with its defaults on a disc sprite of four color bands: 64x64 about 6 ms; 256x256
about 40 ms. The region term costs one full-frame distance transform per group of the region
coloring (about 12 ms each at 256x256; groups are few: two to five in these cases), plus a Python
loop over the regions and their adjacencies. The whole bevel at 256x256: diagonal 4-pixel stripes
(128 regions) about 38 ms; random 3x3 blocks (3,948 regions) about 78 ms; 16-color noise (57,561
regions, the worst case) about 0.12 s.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Literal, Protocol

import numpy as np
import pydantic
import pygame

from glitchygames.lighting.distance import euclidean_distance_transform
from glitchygames.lighting.maps import NumpyArray, StageMap, fingerprint_arrays, frozen_copy
from glitchygames.lighting.strategies import RegisteredStrategy, StrategyRegistry

if TYPE_CHECKING:
    from glitchygames.lighting.maps import AlbedoMap
    from glitchygames.lighting.regions import RegionMap

_BYTE_MAXIMUM = 255.0
# How far the bevel reaches by default, in pixels.
DEFAULT_BEVEL_WIDTH = 3.0
# How wide each region-steps plate's sloped rim is, in pixels. Fixed for now: whether the AI layer
# may steer the rim (and per-region plate heights) is a later question for the owner.
_REGION_STEPS_RIM_WIDTH = 3.0
DEFAULT_SHAPE_STRATEGY = 'distance-bevel'


class HeightField(StageMap):
    """Each pixel's height above the sprite's plane, in pixels (H, W), zero outside the sprite."""

    height: np.ndarray

    @pydantic.field_validator('height', mode='after')
    @classmethod
    def _check_height(cls, value: NumpyArray) -> np.ndarray:
        """Require finite float64 (H, W); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        Raises:
            ValueError: If any height is infinite or not a number.

        """
        copied = frozen_copy(array=value, dtype=np.float64, dimensions=2, name='height')
        if not np.isfinite(copied).all():
            message = 'height must be finite everywhere'
            raise ValueError(message)
        return copied

    @pydantic.computed_field
    @functools.cached_property
    def fingerprint(self) -> str:
        """A hash of the heights, usable as a cache key.

        Returns:
            str: The SHA-256 hex digest.

        """
        return fingerprint_arrays(self.height)

    def as_surface(self) -> pygame.Surface:
        """Render the heights as opaque grays, white at the field's maximum, black at zero.

        Returns:
            pygame.Surface: A per-pixel-alpha surface of the same size, alpha 255 everywhere.

        """
        rows, columns = self.height.shape
        maximum = float(self.height.max()) if self.height.size else 0.0
        if maximum > 0.0:
            scaled = np.clip(self.height, 0.0, None) / maximum * _BYTE_MAXIMUM
            grays = np.rint(scaled).astype(np.uint8)
        else:
            grays = np.zeros((rows, columns), dtype=np.uint8)
        surface = pygame.Surface((columns, rows), pygame.SRCALPHA, 32)
        pygame.surfarray.pixels3d(surface)[:] = np.repeat(grays.T[:, :, None], 3, axis=2)
        pygame.surfarray.pixels_alpha(surface)[:] = 255
        return surface


class ShapeFunction(Protocol):
    """A shape strategy: an albedo, its regions and the strategy's parameters to a height field."""

    def __call__(
        self, *, albedo: AlbedoMap, regions: RegionMap, parameters: pydantic.BaseModel
    ) -> HeightField:
        """Work out the height field.

        Returns:
            HeightField: The heights.

        """
        ...


class DistanceBevelParameters(pydantic.BaseModel):
    """The bevel: how far it reaches, how much region edges dip, smoothing and flatness."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    bevel_width: float = pydantic.Field(default=DEFAULT_BEVEL_WIDTH, gt=0.0)
    region_edge_weight: float = pydantic.Field(default=0.35, ge=0.0, le=1.0)
    smoothing_passes: int = pydantic.Field(default=1, ge=0)
    flatness: float = pydantic.Field(default=0.0, ge=0.0, le=1.0)


class DomeParameters(pydantic.BaseModel):
    """The dome: only its flatness."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    flatness: float = pydantic.Field(default=0.0, ge=0.0, le=1.0)


class CylinderParameters(pydantic.BaseModel):
    """The cylinder: which way its axis runs, and its flatness."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    axis: Literal['vertical', 'horizontal'] = 'vertical'
    flatness: float = pydantic.Field(default=0.0, ge=0.0, le=1.0)


class FlatParameters(pydantic.BaseModel):
    """The flat shape takes nothing."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')


class RegionStepsParameters(pydantic.BaseModel):
    """The region plates: how high each plate's top stands."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    step_height: float = pydantic.Field(default=1.0, ge=0.0)


def _parameters_as[ModelT: pydantic.BaseModel](
    *, parameters: pydantic.BaseModel, model: type[ModelT]
) -> ModelT:
    """Narrow a strategy's parameters to the model it takes.

    Returns:
        ModelT: The same parameters, typed.

    Raises:
        TypeError: If the parameters are another model.

    """
    if not isinstance(parameters, model):
        message = f'this shape takes {model.__name__}, not {type(parameters).__name__}'
        raise TypeError(message)
    return parameters


def _region_adjacency(*, labels: np.ndarray, region_count: int) -> list[list[int]]:
    """List each region's 4-adjacent regions, in ascending label order.

    Returns:
        list[list[int]]: Per label, the labels of the regions that touch it.

    """
    left, right = labels[:, :-1], labels[:, 1:]
    top, bottom = labels[:-1, :], labels[1:, :]
    across = (left != right) & (left >= 0) & (right >= 0)
    down = (top != bottom) & (top >= 0) & (bottom >= 0)
    # Each touching pair both ways round, so every region lists every neighbor.
    firsts = np.concatenate((left[across], top[down], right[across], bottom[down]))
    seconds = np.concatenate((right[across], bottom[down], left[across], top[down]))
    # One whole number per pair (first * count + second): a flat unique is much faster than rows.
    codes = np.unique(firsts.astype(np.int64) * region_count + seconds.astype(np.int64))
    neighbors: list[list[int]] = [[] for _ in range(region_count)]
    regions_of_pairs: list[int] = (codes // region_count).tolist()
    neighbors_of_pairs: list[int] = (codes % region_count).tolist()
    for region, neighbor in zip(regions_of_pairs, neighbors_of_pairs, strict=True):
        neighbors[region].append(neighbor)
    return neighbors


def _region_groups(*, labels: np.ndarray, region_count: int) -> np.ndarray:
    """Color the region adjacency graph greedily, so no two touching regions share a group.

    Regions are taken in label order and each gets the smallest group none of its neighbors
    holds, so the grouping is deterministic.

    Returns:
        np.ndarray: int64 group of each label.

    """
    neighbors = _region_adjacency(labels=labels, region_count=region_count)
    groups = np.full(region_count, -1, dtype=np.int64)
    for region in range(region_count):
        taken = {int(groups[neighbor]) for neighbor in neighbors[region]}
        group = 0
        while group in taken:
            group += 1
        groups[region] = group
    return groups


def region_edge_distance(*, regions: RegionMap) -> np.ndarray:
    """Find each sprite pixel's exact distance to the nearest pixel outside its own region.

    A pixel next to another region, transparency or the frame's border is at distance 1.

    The regions are grouped so that no two 4-adjacent regions share a group (a greedy coloring of
    the adjacency graph on labels, never on colors), and one distance transform runs per group
    with the group's pixels as inside. That is exact: from a pixel in region R, the nearest pixel q
    outside R has a 4-neighbor one step closer, which must be in R, so q is in a region touching R,
    or transparent, or past the border: outside R's group either way. So the result for R depends
    on R alone.

    Args:
        regions (RegionMap): The sprite's color regions.

    Returns:
        np.ndarray: float64 distances (H, W), zero outside the sprite.

    """
    labels = regions.labels
    inside = labels >= 0
    distances = np.zeros(labels.shape, dtype=np.float64)
    if not inside.any():
        return distances
    groups = _region_groups(labels=labels, region_count=len(regions.areas))
    group_of_pixel = np.where(inside, groups[np.maximum(labels, 0)], -1)
    for group in range(int(groups.max()) + 1):
        in_group = group_of_pixel == group
        distances[in_group] = euclidean_distance_transform(inside=in_group)[in_group]
    return distances


def _smooth_over_sprite(*, height: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """Average each sprite pixel with its 3x3 neighbors that are also in the sprite.

    Outside pixels neither count toward the average nor change: they stay zero.

    Returns:
        np.ndarray: The smoothed heights.

    """
    rows, columns = height.shape
    padded_height = np.pad(np.where(inside, height, 0.0), 1)
    padded_inside = np.pad(inside, 1).astype(np.float64)
    sums = np.zeros((rows, columns), dtype=np.float64)
    counts = np.zeros((rows, columns), dtype=np.float64)
    for row_offset in range(3):
        for column_offset in range(3):
            sums += padded_height[
                row_offset : row_offset + rows, column_offset : column_offset + columns
            ]
            counts += padded_inside[
                row_offset : row_offset + rows, column_offset : column_offset + columns
            ]
    return np.divide(sums, counts, out=np.zeros_like(sums), where=inside)


def distance_bevel(
    *, albedo: AlbedoMap, regions: RegionMap, parameters: pydantic.BaseModel
) -> HeightField:
    """Bevel the sprite: higher with distance from the silhouette and, weakly, from region edges.

    Height is min(distance to the silhouette, bevel_width) blended with min(distance to the region
    edge, bevel_width) by region_edge_weight, smoothed by smoothing_passes 3x3 box passes over the
    sprite, then scaled by (1 - flatness).

    Returns:
        HeightField: The heights.

    """
    settings = _parameters_as(parameters=parameters, model=DistanceBevelParameters)
    inside = albedo.opaque
    silhouette = np.minimum(euclidean_distance_transform(inside=inside), settings.bevel_width)
    region = np.minimum(region_edge_distance(regions=regions), settings.bevel_width)
    weight = settings.region_edge_weight
    height = (1.0 - weight) * silhouette + weight * region
    for _ in range(settings.smoothing_passes):
        height = _smooth_over_sprite(height=height, inside=inside)
    return HeightField(height=height * (1.0 - settings.flatness))


def _bounding_extent(*, occupied: np.ndarray) -> tuple[float, float]:
    """Find the center and half-extent of the occupied indices along one axis.

    Returns:
        tuple[float, float]: The center (between pixel centers) and half the span in pixels.

    """
    indices = np.nonzero(occupied)[0]
    first, last = int(indices[0]), int(indices[-1])
    return (first + last) / 2.0, (last - first + 1) / 2.0


def _curved_height(
    *, inside: np.ndarray, use_rows: bool, use_columns: bool, flatness: float
) -> HeightField:
    """A quarter-ellipse profile over the sprite's bounding box, along the chosen axes.

    With both axes, a hemisphere over the bounding ellipse (a dome); with one, a half cylinder
    whose height varies across that axis only. The peak height is the smaller half-extent used.

    Returns:
        HeightField: The heights, zero outside the sprite.

    """
    rows, columns = inside.shape
    if not inside.any():
        return HeightField(height=np.zeros((rows, columns), dtype=np.float64))
    squared = np.zeros((rows, columns), dtype=np.float64)
    half_extents: list[float] = []
    if use_rows:
        center, half_extent = _bounding_extent(occupied=inside.any(axis=1))
        squared += (((np.arange(rows, dtype=np.float64) - center) / half_extent) ** 2)[:, None]
        half_extents.append(half_extent)
    if use_columns:
        center, half_extent = _bounding_extent(occupied=inside.any(axis=0))
        squared += (((np.arange(columns, dtype=np.float64) - center) / half_extent) ** 2)[None, :]
        half_extents.append(half_extent)
    profile = min(half_extents) * np.sqrt(np.clip(1.0 - squared, 0.0, None))
    return HeightField(height=np.where(inside, profile, 0.0) * (1.0 - flatness))


def dome(*, albedo: AlbedoMap, regions: RegionMap, parameters: pydantic.BaseModel) -> HeightField:
    """A hemisphere over the sprite's bounding ellipse, scaled by (1 - flatness).

    Returns:
        HeightField: The heights.

    """
    del regions
    settings = _parameters_as(parameters=parameters, model=DomeParameters)
    return _curved_height(
        inside=albedo.opaque, use_rows=True, use_columns=True, flatness=settings.flatness
    )


def cylinder(
    *, albedo: AlbedoMap, regions: RegionMap, parameters: pydantic.BaseModel
) -> HeightField:
    """A half cylinder along the sprite, constant along its axis, scaled by (1 - flatness).

    Returns:
        HeightField: The heights.

    """
    del regions
    settings = _parameters_as(parameters=parameters, model=CylinderParameters)
    vertical = settings.axis == 'vertical'
    return _curved_height(
        inside=albedo.opaque,
        use_rows=not vertical,
        use_columns=vertical,
        flatness=settings.flatness,
    )


def flat(*, albedo: AlbedoMap, regions: RegionMap, parameters: pydantic.BaseModel) -> HeightField:
    """Zero everywhere: every normal faces the viewer.

    Returns:
        HeightField: The heights.

    """
    del regions
    _parameters_as(parameters=parameters, model=FlatParameters)
    return HeightField(height=np.zeros(albedo.opaque.shape, dtype=np.float64))


def region_steps(
    *, albedo: AlbedoMap, regions: RegionMap, parameters: pydantic.BaseModel
) -> HeightField:
    """Each region a plate: step_height on top, sloping down over a rim at its own edges.

    Height is step_height * min(distance to the region's edge, _REGION_STEPS_RIM_WIDTH) /
    _REGION_STEPS_RIM_WIDTH, so a pixel's height depends on its own region alone.

    Returns:
        HeightField: The heights.

    """
    del albedo
    settings = _parameters_as(parameters=parameters, model=RegionStepsParameters)
    rim = np.minimum(region_edge_distance(regions=regions), _REGION_STEPS_RIM_WIDTH)
    return HeightField(height=settings.step_height * rim / _REGION_STEPS_RIM_WIDTH)


# Built whole in one call, so the registry is frozen from import on (see strategies.py).
SHAPE_STRATEGIES: StrategyRegistry[ShapeFunction] = StrategyRegistry(
    strategies=(
        RegisteredStrategy(
            name='distance-bevel', parameters=DistanceBevelParameters, function=distance_bevel
        ),
        RegisteredStrategy(name='dome', parameters=DomeParameters, function=dome),
        RegisteredStrategy(name='cylinder', parameters=CylinderParameters, function=cylinder),
        RegisteredStrategy(name='flat', parameters=FlatParameters, function=flat),
        RegisteredStrategy(
            name='region-steps', parameters=RegionStepsParameters, function=region_steps
        ),
    )
)


def compute_shape(
    *, name: str, albedo: AlbedoMap, regions: RegionMap, parameters: pydantic.BaseModel
) -> HeightField:
    """Run the named shape strategy on a sprite's albedo and regions.

    Args:
        name (str): The strategy's name in `SHAPE_STRATEGIES`.
        albedo (AlbedoMap): The sprite's albedo.
        regions (RegionMap): Its color regions, from the same frame.
        parameters (pydantic.BaseModel): The strategy's parameters.

    Returns:
        HeightField: The heights.

    Raises:
        ValueError: If the albedo and regions differ in height or width, or the regions' sprite
            pixels are not the albedo's opaque pixels (a region map from another frame).

    """
    if albedo.opaque.shape != regions.labels.shape:
        message = 'albedo and regions must have the same height and width'
        raise ValueError(message)
    if not np.array_equal(regions.labels >= 0, albedo.opaque):
        message = "the regions' sprite pixels must be the albedo's opaque pixels"
        raise ValueError(message)
    function = SHAPE_STRATEGIES.get(name=name).function
    return function(albedo=albedo, regions=regions, parameters=parameters)
