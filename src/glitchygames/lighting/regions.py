"""Color regions: 4-connected runs of one exact color among a sprite's opaque pixels.

Labeling is a union-find over the image. Numpy builds the equality masks between neighbors and a
Python loop merges them; measured cost is recorded in `label_regions`.
"""

from __future__ import annotations

import functools
from typing import Self

import numpy as np
import pydantic
import pygame

from glitchygames.lighting.color import linear_to_srgb
from glitchygames.lighting.maps import (
    AlbedoMap,
    NumpyArray,
    StageMap,
    fingerprint_arrays,
    frozen_copy,
)

_BYTE_MAXIMUM = 255.0
_OUTSIDE = -1
# Multipliers that spread consecutive labels across the color cube for the false-color picture.
_FALSE_COLOR_MULTIPLIERS = (67, 131, 197)


class RegionMap(StageMap):
    """Region labels per pixel (-1 outside the sprite), each region's color and area."""

    labels: np.ndarray
    colors: tuple[tuple[int, int, int], ...]
    areas: tuple[int, ...]

    @pydantic.field_validator('labels', mode='after')
    @classmethod
    def _check_labels(cls, value: NumpyArray) -> np.ndarray:
        """Require int32 (H, W); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return frozen_copy(array=value, dtype=np.int32, dimensions=2, name='labels')

    @pydantic.model_validator(mode='after')
    def _check_region_counts(self) -> Self:
        """Require one color and one area per region (the highest label plus one).

        Returns:
            Self: This map.

        Raises:
            ValueError: If the counts disagree with the labels.

        """
        region_count = int(self.labels.max()) + 1 if self.labels.size else 0
        if len(self.colors) != region_count or len(self.areas) != region_count:
            message = (
                f'labels name {region_count} regions but there are {len(self.colors)} colors '
                f'and {len(self.areas)} areas'
            )
            raise ValueError(message)
        return self

    @pydantic.computed_field
    @functools.cached_property
    def fingerprint(self) -> str:
        """A hash of the labels, colors and areas, usable as a cache key.

        Returns:
            str: The SHA-256 hex digest.

        """
        return fingerprint_arrays(
            self.labels,
            np.array(self.colors, dtype=np.int64),
            np.array(self.areas, dtype=np.int64),
        )

    def as_surface(self) -> pygame.Surface:
        """Render the regions in deterministic false color; outside pixels are transparent.

        Returns:
            pygame.Surface: A per-pixel-alpha surface of the same size.

        """
        height, width = self.labels.shape
        multipliers = np.array(_FALSE_COLOR_MULTIPLIERS, dtype=np.int64)
        palette = (
            (np.arange(len(self.areas), dtype=np.int64)[:, None] + 1) * multipliers
        ) % 200 + 55
        inside = self.labels >= 0
        rgb = np.zeros((height, width, 3), dtype=np.uint8)
        rgb[inside] = palette[self.labels[inside]]
        surface = pygame.Surface((width, height), pygame.SRCALPHA, 32)
        pygame.surfarray.pixels3d(surface)[:] = rgb.transpose(1, 0, 2)
        pygame.surfarray.pixels_alpha(surface)[:] = np.where(inside, 255, 0).astype(np.uint8).T
        return surface


def _find(*, parents: list[int], index: int) -> int:
    """Find a set's root, compressing the path.

    Returns:
        int: The root index.

    """
    root = index
    while parents[root] != root:
        root = parents[root]
    while parents[index] != root:
        parents[index], index = root, parents[index]
    return root


def _union_equal_neighbors(*, albedo: AlbedoMap) -> list[int]:
    """Union each opaque pixel with its right and lower neighbors of exactly the same color.

    Returns:
        list[int]: The union-find parent of every pixel, indexed row * width + column.

    """
    height, width = albedo.alpha.shape
    opaque = albedo.opaque
    color = albedo.color
    same_right = np.zeros((height, width), dtype=bool)
    same_below = np.zeros((height, width), dtype=bool)
    same_right[:, :-1] = (
        opaque[:, :-1] & opaque[:, 1:] & np.all(color[:, :-1] == color[:, 1:], axis=2)
    )
    same_below[:-1, :] = (
        opaque[:-1, :] & opaque[1:, :] & np.all(color[:-1, :] == color[1:, :], axis=2)
    )
    parents = list(range(height * width))
    for row, column in zip(*np.nonzero(same_right), strict=True):
        index = int(row) * width + int(column)
        parents[_find(parents=parents, index=index + 1)] = _find(parents=parents, index=index)
    for row, column in zip(*np.nonzero(same_below), strict=True):
        index = int(row) * width + int(column)
        parents[_find(parents=parents, index=index + width)] = _find(parents=parents, index=index)
    return parents


def label_regions(*, albedo: AlbedoMap) -> RegionMap:
    """Label 4-connected runs of one exact color among opaque pixels.

    Labels are assigned in row-major order of each region's first pixel. Cost: a Python loop over
    the pixels, measured at about 0.06 s for a noisy 256x256 frame (60,000 regions, worst case).

    Args:
        albedo (AlbedoMap): The sprite's albedo.

    Returns:
        RegionMap: Labels, per-region sRGB colors and pixel areas.

    """
    height, width = albedo.alpha.shape
    opaque = albedo.opaque
    parents = _union_equal_neighbors(albedo=albedo)

    labels = np.full((height, width), _OUTSIDE, dtype=np.int32)
    label_of_root: dict[int, int] = {}
    srgb = np.rint(linear_to_srgb(values=albedo.color) * _BYTE_MAXIMUM).astype(np.int64)
    colors: list[tuple[int, int, int]] = []
    areas: list[int] = []
    for row, column in zip(*np.nonzero(opaque), strict=True):
        root = _find(parents=parents, index=int(row) * width + int(column))
        if root not in label_of_root:
            label_of_root[root] = len(colors)
            red, green, blue = (int(channel) for channel in srgb[row, column])
            colors.append((red, green, blue))
            areas.append(0)
        label = label_of_root[root]
        labels[row, column] = label
        areas[label] += 1
    return RegionMap(labels=labels, colors=tuple(colors), areas=tuple(areas))
