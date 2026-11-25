"""Normals: surface normals worked out from a height field's slopes.

Each method is a named strategy in `NORMAL_STRATEGIES` taking `NormalParameters`. A normal is
(-strength * dh/dx, -strength * dh/dy, 1) scaled to unit length, with x to the right and y down
the image (the pixel grid's own axes). Heights rising to the right lean the normal left, toward
the low side; flat ground faces the viewer at (0, 0, 1).

- `central-differences` (the default): the slope at a pixel is half the difference of its two
  neighbors along each axis.
- `sobel`: the 3x3 Sobel kernels (weights 1-2-1 across, differences along), divided by 8, so a
  plane's slope comes out the same as central differences while noise is smoothed across rows.

Both read neighbors past the border as copies of the border pixel (edge replication).
"""

from __future__ import annotations

import enum
import functools
from typing import TYPE_CHECKING, Protocol

import numpy as np
import pydantic
import pygame

from glitchygames.lighting.maps import NumpyArray, StageMap, fingerprint_arrays, frozen_copy
from glitchygames.lighting.strategies import RegisteredStrategy, StrategyRegistry

if TYPE_CHECKING:
    from glitchygames.lighting.shape import HeightField

_BYTE_MAXIMUM = 255.0
_NORMAL_CHANNELS = 3
_UNIT_LENGTH_TOLERANCE = 1e-9
DEFAULT_NORMAL_STRATEGY = 'central-differences'


class VectorComponent(enum.IntEnum):
    """A vector's component index on an array's last axis: x right, y down, z toward the viewer."""

    X = 0
    Y = 1
    Z = 2


class NormalMap(StageMap):
    """Unit surface normals (H, W, 3), x right, y down, z toward the viewer."""

    normals: np.ndarray

    @pydantic.field_validator('normals', mode='after')
    @classmethod
    def _check_normals(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (H, W, 3) of unit-length vectors; keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        Raises:
            ValueError: If the last axis is not 3 or any normal is not unit length.

        """
        copied = frozen_copy(array=value, dtype=np.float64, dimensions=3, name='normals')
        if copied.shape[2] != _NORMAL_CHANNELS:
            message = f'normals must have {_NORMAL_CHANNELS} channels'
            raise ValueError(message)
        lengths = np.linalg.norm(copied, axis=2)
        if not np.all(np.abs(lengths - 1.0) <= _UNIT_LENGTH_TOLERANCE):
            message = 'normals must be finite and of unit length'
            raise ValueError(message)
        return copied

    @pydantic.computed_field
    @functools.cached_property
    def fingerprint(self) -> str:
        """A hash of the normals, usable as a cache key.

        Returns:
            str: The SHA-256 hex digest.

        """
        return fingerprint_arrays(self.normals)

    def as_surface(self) -> pygame.Surface:
        """Render the normals in the usual RGB encoding, (n + 1) / 2 * 255, fully opaque.

        Returns:
            pygame.Surface: A per-pixel-alpha surface of the same size.

        """
        rows, columns, _ = self.normals.shape
        colors = np.rint((self.normals + 1.0) / 2.0 * _BYTE_MAXIMUM).astype(np.uint8)
        surface = pygame.Surface((columns, rows), pygame.SRCALPHA, 32)
        pygame.surfarray.pixels3d(surface)[:] = colors.transpose(1, 0, 2)
        pygame.surfarray.pixels_alpha(surface)[:] = 255
        return surface


class NormalFunction(Protocol):
    """A normal strategy: a height field and the strategy's parameters to a normal map."""

    def __call__(self, *, height: HeightField, parameters: pydantic.BaseModel) -> NormalMap:
        """Work out the normals.

        Returns:
            NormalMap: The normals.

        """
        ...


class NormalParameters(pydantic.BaseModel):
    """How steeply slopes lean the normals: the gradient is multiplied by `strength`."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    strength: float = pydantic.Field(default=1.0, ge=0.0, allow_inf_nan=False)


def _parameters_as(*, parameters: pydantic.BaseModel) -> NormalParameters:
    """Narrow a strategy's parameters to `NormalParameters`.

    Returns:
        NormalParameters: The same parameters, typed.

    Raises:
        TypeError: If the parameters are another model.

    """
    if not isinstance(parameters, NormalParameters):
        message = f'this normal method takes NormalParameters, not {type(parameters).__name__}'
        raise TypeError(message)
    return parameters


def _normals_from_gradient(
    *, gradient_x: np.ndarray, gradient_y: np.ndarray, strength: float
) -> NormalMap:
    """Turn height gradients into unit normals.

    Returns:
        NormalMap: (-strength * gx, -strength * gy, 1), normalized.

    """
    vectors = np.stack(
        (-strength * gradient_x, -strength * gradient_y, np.ones_like(gradient_x)), axis=2
    )
    return NormalMap(normals=vectors / np.linalg.norm(vectors, axis=2, keepdims=True))


def central_differences(*, height: HeightField, parameters: pydantic.BaseModel) -> NormalMap:
    """Slopes as half the difference of the two neighbors along each axis.

    Returns:
        NormalMap: The normals.

    """
    settings = _parameters_as(parameters=parameters)
    padded = np.pad(height.height, 1, mode='edge')
    gradient_x = (padded[1:-1, 2:] - padded[1:-1, :-2]) / 2.0
    gradient_y = (padded[2:, 1:-1] - padded[:-2, 1:-1]) / 2.0
    return _normals_from_gradient(
        gradient_x=gradient_x, gradient_y=gradient_y, strength=settings.strength
    )


def sobel(*, height: HeightField, parameters: pydantic.BaseModel) -> NormalMap:
    """Slopes from the 3x3 Sobel kernels, divided by 8 so a plane's slope is unchanged.

    Returns:
        NormalMap: The normals.

    """
    settings = _parameters_as(parameters=parameters)
    padded = np.pad(height.height, 1, mode='edge')
    top_left, top, top_right = padded[:-2, :-2], padded[:-2, 1:-1], padded[:-2, 2:]
    left, right = padded[1:-1, :-2], padded[1:-1, 2:]
    bottom_left, bottom, bottom_right = padded[2:, :-2], padded[2:, 1:-1], padded[2:, 2:]
    gradient_x = (
        top_right + 2.0 * right + bottom_right - top_left - 2.0 * left - bottom_left
    ) / 8.0
    gradient_y = (
        bottom_left + 2.0 * bottom + bottom_right - top_left - 2.0 * top - top_right
    ) / 8.0
    return _normals_from_gradient(
        gradient_x=gradient_x, gradient_y=gradient_y, strength=settings.strength
    )


# Built whole in one call, so the registry is frozen from import on (see strategies.py).
NORMAL_STRATEGIES: StrategyRegistry[NormalFunction] = StrategyRegistry(
    strategies=(
        RegisteredStrategy(
            name='central-differences', parameters=NormalParameters, function=central_differences
        ),
        RegisteredStrategy(name='sobel', parameters=NormalParameters, function=sobel),
    )
)


def compute_normals(
    *,
    name: str,
    height: HeightField,
    parameters: pydantic.BaseModel,
    opaque: np.ndarray,
) -> NormalMap:
    """Run the named normal strategy on a height field.

    Slopes are read from the heights as given, which are zero outside the sprite, so a sprite pixel
    bordering the outside takes its slope from those zeros and leans at the silhouette edge. That
    is intended: it is what makes the rim catch light. Pixels outside the sprite face the viewer.

    Args:
        name (str): The strategy's name in `NORMAL_STRATEGIES`.
        height (HeightField): The heights.
        parameters (pydantic.BaseModel): The strategy's parameters.
        opaque (np.ndarray): The sprite's opaque mask (required); pixels outside it are set to
            face the viewer, (0, 0, 1), whatever their neighbors do.

    Returns:
        NormalMap: The normals.

    Raises:
        ValueError: If the mask is not a bool array or its shape differs from the height field's.

    """
    if opaque.dtype != np.bool_:
        message = 'opaque must be a bool numpy array'
        raise ValueError(message)
    if opaque.shape != height.height.shape:
        message = 'opaque and height must have the same height and width'
        raise ValueError(message)
    normal_map = NORMAL_STRATEGIES.get(name=name).function(height=height, parameters=parameters)
    normals = np.where(opaque[:, :, None], normal_map.normals, np.array([0.0, 0.0, 1.0]))
    return NormalMap(normals=normals)


def flipped(*, normals: NormalMap) -> NormalMap:
    """Mirror a normal map left to right and negate x: a sprite drawn flipped.

    Returns:
        NormalMap: A new map; the given one is not changed.

    """
    mirrored = normals.normals[:, ::-1].copy()
    mirrored[:, :, 0] = -mirrored[:, :, 0]
    return NormalMap(normals=mirrored)
